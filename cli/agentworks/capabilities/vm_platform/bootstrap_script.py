"""Create-time bootstrap script generation, its runner and its output parsing.

Generates a self-contained bash script that a vm-platform runs during
``create()`` on a fresh VM, either through a provider-side payload or
through :func:`run_bootstrap` over its root channel. The script uses
structured markers in stdout so the platform can drive logging and console
output.

The script runs once per VM. A backend that runs its payload again on every
boot (Lima's provisioners, GCE's ``startup-script``) carries it inside
:func:`run_once_script`, so a later boot never rewrites what the operator or
initialization changed since (the admin's shell rc files, a replaced key in
``authorized_keys``, package configuration).

Markers:
  ##STEP## <name>       - step boundary
  ##SUCCESS## <msg>     - step succeeded
  ##WARN## <msg>        - non-fatal warning
  ##ERROR## <msg>       - fatal error
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.capabilities.vm_platform.cloud_init import PROVISIONING_PACKAGES
from agentworks.capabilities.vm_platform.skel import BASHRC, ZSHRC
from agentworks.capabilities.vm_platform.sudoers import admin_sudoers_script
from agentworks.errors import ProvisioningError
from agentworks.execution import root_script
from agentworks.vms.system_layout import SSH_PRESERVE_KEYS_PATH, SVE_NOSVE_GRUB_PATH

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.capabilities.vm_platform.base import BootstrapProgress
    from agentworks.execution.root_script import RawRun

# Canonical cloud-init drop-in that stops host-key regeneration on stop/start.
# By default cloud-init may delete and regenerate /etc/ssh/ssh_host_* on some
# boot events, which makes SSH clients reject the connection with a changed
# host key. This drop-in is written here during create-time bootstrap and reconciled during
# Phase B (initializer._preserve_ssh_host_keys), so VMs provisioned before it
# existed get repaired on `vm reinit`. Its path is vms.system_layout's.
SSH_PRESERVE_KEYS_LINES = ("ssh_deletekeys: false", "ssh_genkeytypes: []")
SSH_PRESERVE_KEYS_CONTENT = "".join(f"{line}\n" for line in SSH_PRESERVE_KEYS_LINES)

# Generic "a bootstrap step needs a reboot to take effect" sentinel. A step
# that cannot finish without a restart touches this path; the lima platform
# probes it after create and restarts the instance once (see
# LimaPlatform._restart_sentinel_present), why-agnostically. Currently only
# the Apple-vz SVE mask writes it. It lives on tmpfs, so the restart clears
# it. Shared so the writers and the probe cannot drift apart.
REBOOT_SENTINEL_PATH = "/run/agentworks-reboot-required"

# grub drop-in that disables SVE at the kernel cmdline on Apple Virtualization
# guests (see the "Mask SVE" step below for the why). Shared by the create-time
# bootstrap step and the Phase B reconcile step (initializer._apply_sve_mask),
# which repairs VMs provisioned before the mask existed, so the two writers
# cannot drift. The GRUB_CMDLINE_LINUX line references the shell var by name;
# both writers keep it literal (quoted heredoc in bash, shlex.quote over SSH).
# Its path is vms.system_layout's.
SVE_NOSVE_GRUB_LINES = (
    "# agentworks: Apple Virtualization advertises SVE the guest cannot run.",
    'GRUB_CMDLINE_LINUX="$GRUB_CMDLINE_LINUX arm64.nosve"',
)
SVE_NOSVE_GRUB_CONTENT = "".join(f"{line}\n" for line in SVE_NOSVE_GRUB_LINES)

# The cpuinfo half of the Apple-vz SVE gate, shared by both writers. Matches
# SVE or SVE2 as whole words: SVE2 implies SVE, so a guest advertising SVE
# alone is the same unusable-HWCAP trap; -w keeps the SVE2-only sub-features
# (sveaes, svesha3, ...) from matching on their own.
SVE_CPUINFO_GREP = "grep -qiwE 'sve|sve2' /proc/cpuinfo"
SVE_APPLE_VZ_GREP = "grep -qi 'apple virtualization' /sys/class/dmi/id/product_name"

SCRIPT_TEMPLATE = """\
#!/bin/bash
set -euo pipefail

VM_USER={admin_username}
SSH_PUBLIC_KEY={ssh_public_key}
PROVISIONING_PACKAGES={provisioning_packages}
VM_HOSTNAME={vm_hostname}
SWAP_GB={swap}

# -- Step 1: Ensure user --
# Force a per-user private primary group regardless of the base image's
# USERGROUPS_ENAB setting. This is load-bearing for the 0750 admin home
# tightened in Phase B: 0750 is only admin-private if the group half grants
# access to nobody but the admin. On an image where new users land in a shared
# primary group (e.g. `users`, GID 100), a bare `useradd` plus 0750 would grant
# every agent in that group read+execute on the admin home. We create the group
# explicitly with `groupadd -f` (exits 0 if it already exists) and assign it as
# the primary group with `useradd -g`, rather than `useradd -U`: under
# `set -euo pipefail`, `useradd -U` aborts the entire bootstrap if a group named
# $VM_USER already exists (a partial prior run, or a template whose username
# collides with a system group), whereas `groupadd -f` is idempotent. The
# Phase B `id -gn` guard warns if an already-existing admin (created before this
# step, or on an odd image) still has a shared primary group.
echo "##STEP## Ensure user"
if id "$VM_USER" >/dev/null 2>&1; then
    echo "##SUCCESS## user $VM_USER already exists"
else
    groupadd -f "$VM_USER"
    useradd -m -g "$VM_USER" -s /bin/bash "$VM_USER"
    echo "##SUCCESS## user $VM_USER created"
fi
usermod -aG sudo "$VM_USER"
HOME_DIR="/home/$VM_USER"

# -- Step 1b: Default shell rc seeds for admin's home --
# One-time copy: the script runs once per VM (run_once_script gates the
# backends that rerun it on boot). Init / reinit also writes the same seeds
# to /etc/skel so future ``useradd -m`` (i.e. new agents) inherit them
# automatically. Operators who later install their own dotfiles win:
# agentworks never writes shell rc files into a user's home again.
echo "##STEP## Default shell rc seeds"
cat > "$HOME_DIR/.bashrc" <<'AGW_BASHRC_EOF'
{bashrc_content}AGW_BASHRC_EOF
cat > "$HOME_DIR/.zshrc" <<'AGW_ZSHRC_EOF'
{zshrc_content}AGW_ZSHRC_EOF
chown "$VM_USER:$VM_USER" "$HOME_DIR/.bashrc" "$HOME_DIR/.zshrc"
chmod 644 "$HOME_DIR/.bashrc" "$HOME_DIR/.zshrc"
echo "##SUCCESS## shell rc seeds installed"

# -- Step 2: Provisioning packages --
echo "##STEP## Provisioning packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
timeout 600 apt-get dist-upgrade -y -qq -o Dpkg::Options::="--force-confnew"
# shellcheck disable=SC2086
apt-get install -y -qq -o Dpkg::Options::="--force-confnew" $PROVISIONING_PACKAGES
echo "##SUCCESS## provisioning packages installed"

# sudo and visudo are supplied by the provisioning packages above.
echo "##STEP## Admin sudo grant"
(
{admin_sudoers_script})
echo "##SUCCESS## admin sudo grant installed"

# -- Step 2b: Preserve SSH host keys across reboots --
# By default, cloud-init may delete and regenerate SSH host keys on certain
# boot events (e.g., VM stop/start). This causes SSH clients to reject the
# connection due to a changed host key. Tell cloud-init to preserve existing keys.
# The same drop-in is reconciled during Phase B (initializer._preserve_ssh_host_keys)
# so VMs created before this step existed get repaired on `vm reinit`.
echo "##STEP## Preserve SSH host keys"
mkdir -p /etc/cloud/cloud.cfg.d
cat > {ssh_preserve_path} <<'CLOUDCFG'
{ssh_preserve_content}CLOUDCFG
echo "##SUCCESS## SSH host key preservation configured"

# -- Step 3: SSH public key --
# A first run that failed part way runs again from the top on the next boot
# under run_once_script, so the key install is idempotent: append only when
# the exact line is not already present. grep -qxF matches the whole line as
# a fixed string; 2>/dev/null and the || cover the first run, where
# authorized_keys does not exist yet.
# The install is skipped when SSH_PUBLIC_KEY is empty: a platform that installs
# the key out of band (EC2 via the cloud-init users block, to avoid embedding
# the key literal a second time in its size-capped user-data) passes an empty
# key here so it appears exactly once in the payload. Every other platform
# passes the real key and this step runs unchanged.
echo "##STEP## SSH public key"
if [ -n "$SSH_PUBLIC_KEY" ]; then
    HOME_DIR="/home/$VM_USER"
    mkdir -p "$HOME_DIR/.ssh"
    grep -qxF "$SSH_PUBLIC_KEY" "$HOME_DIR/.ssh/authorized_keys" 2>/dev/null \
        || echo "$SSH_PUBLIC_KEY" >> "$HOME_DIR/.ssh/authorized_keys"
    chown -R "$VM_USER:$VM_USER" "$HOME_DIR/.ssh"
    chmod 700 "$HOME_DIR/.ssh"
    chmod 600 "$HOME_DIR/.ssh/authorized_keys"
    echo "##SUCCESS## SSH key installed"
else
    echo "##SUCCESS## SSH key provisioned out of band"
fi

# -- Step 4: Swap file --
# Each part resumes on its own, so a run cut short anywhere in this step
# finishes it on the next run, and an existing /swapfile is never replaced.
# /swapfile appears only once it is a complete swap area: it is built under
# /swapfile.agentworks-partial, flushed and renamed into place, and a partial
# one from an earlier run is removed and started again. That name is
# Agentworks' own in a root-only directory, so a file or link there is an
# earlier build's; a directory there fails the removal and stops the bootstrap.
# An existing /swapfile that is not a swap area, or a link to nothing, stops
# the bootstrap rather than being overwritten. Activation and the fstab line
# are each checked before they are done, so neither repeats.
echo "##STEP## Swap file"
if [ "$SWAP_GB" -gt 0 ]; then
    if [ -L /swapfile ] && [ ! -e /swapfile ]; then
        echo "##ERROR## /swapfile is a link to nothing; create the VM from an image without one, or with swap 0"
        exit 1
    elif [ -e /swapfile ]; then
        if ! grep -q '^/swapfile ' /proc/swaps \
            && [ "$(blkid -p -s TYPE -o value /swapfile 2>/dev/null || true)" != swap ]; then
            echo "##ERROR## /swapfile is not a swap area; create the VM from an image without one, or with swap 0"
            exit 1
        fi
        SWAP_DONE="swap file already exists"
    else
        SWAP_MB=$((SWAP_GB * 1024))
        rm -f /swapfile.agentworks-partial
        fallocate -l "${{SWAP_MB}}M" /swapfile.agentworks-partial
        chmod 600 /swapfile.agentworks-partial
        mkswap /swapfile.agentworks-partial
        sync
        mv /swapfile.agentworks-partial /swapfile
        SWAP_DONE="${{SWAP_GB}} GiB swap file created"
    fi
    grep -q '^/swapfile ' /proc/swaps || swapon /swapfile
    grep -q '^/swapfile[[:space:]]' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
    echo "##SUCCESS## $SWAP_DONE"
else
    echo "##SUCCESS## swap disabled"
fi

# -- Step 5: Set hostname --
echo "##STEP## Hostname"
hostnamectl set-hostname "$VM_HOSTNAME" 2>/dev/null || hostname "$VM_HOSTNAME"
echo "##SUCCESS## hostname set to $VM_HOSTNAME"

# -- Step 5b: Mask broken SVE on Apple Virtualization guests --
# Apple's Virtualization.framework advertises SVE/SVE2 in the guest HWCAP
# that the guest cannot actually execute; the first SVE instruction traps
# as SIGILL (seen in OpenSSL, and therefore git-over-https and Python
# cryptography). Match either feature as a whole word: SVE2 implies SVE, so
# a guest advertising SVE alone is the same trap and must mask too, while
# -w keeps the SVE2-only sub-features (sveaes, svesha3, ...) from matching
# on their own. Disable SVE at the kernel cmdline via a grub drop-in so
# no library selects an SVE routine. This needs a reboot to take effect,
# and rebooting inside a provision step is unreliable (lima-vm/lima#4867),
# so the platform restarts the instance from the host when it sees the
# sentinel dropped below. Self-gated: a no-op on every non-Apple host.
# The same drop-in is reconciled during Phase B (initializer._apply_sve_mask)
# so VMs provisioned before this step existed get repaired on `vm reinit`.
echo "##STEP## Mask SVE"
if {sve_apple_vz_grep} 2>/dev/null \
    && {sve_cpuinfo_grep} 2>/dev/null; then
    mkdir -p /etc/default/grub.d
    cat > {sve_grub_path} <<'AGW_NOSVE_EOF'
{sve_grub_content}AGW_NOSVE_EOF
    if update-grub >/dev/null 2>&1; then
        if grep -qw arm64.nosve /proc/cmdline; then
            echo "##SUCCESS## SVE already masked (arm64.nosve active)"
        else
            touch {reboot_sentinel}
            echo "##SUCCESS## SVE masked via arm64.nosve (restart pending)"
        fi
    else
        echo "##WARN## update-grub failed; SVE not masked"
    fi
else
    echo "##SUCCESS## SVE mask not needed"
fi

# -- Step 6: Install Tailscale --
# tailscaled is configured by its Debian package's systemd unit, which reads
# /etc/default/tailscaled for the FLAGS env var. We leave both at their
# package defaults across all platforms (Lima, Azure, Proxmox, WSL2) so
# tailscaled runs in kernel-tun mode -- modern WSL2 kernels (5.10+) ship
# /dev/net/tun, just like every other Debian-based VM we target.
#
# If WSL2 ever needs userspace networking (e.g. a stripped kernel without
# tun): drop a systemd unit override that appends to FLAGS, e.g.:
#   /etc/systemd/system/tailscaled.service.d/10-userspace.conf
#     [Service]
#     Environment="FLAGS=--tun=userspace-networking"
# Do NOT overwrite /etc/default/tailscaled -- it sets PORT too, and an
# empty PORT makes tailscaled refuse to start with INVALIDARGUMENT.
echo "##STEP## Tailscale install"
if command -v tailscale >/dev/null 2>&1; then
    echo "##SUCCESS## tailscale already installed"
else
    curl -fsSL https://tailscale.com/install.sh | sh
    echo "##SUCCESS## tailscale installed"
fi
"""


def generate_bootstrap_script(
    *,
    admin_username: str,
    ssh_public_key: str,
    provisioning_packages: list[str],
    hostname: str,
    swap: int,
) -> str:
    """Generate the create-time bootstrap script with parameters baked in.

    The script holds no secret, so a provider may retain it. It installs
    Tailscale and stops there: every platform joins afterwards through its
    root channel (``tailscale_join``), the only script that carries the key.

    ``swap`` (GiB, 0 to disable) is required rather than defaulted: the
    vm-template layer resolves it and every caller has the resolved value
    to hand, so a default here would be a second declaration of the
    system default, free to disagree with the first. It did: this
    parameter defaulted to 0 while ``ResolvedVMTemplate.swap`` is 4.
    """
    return SCRIPT_TEMPLATE.format(
        admin_username=shlex.quote(admin_username),
        ssh_public_key=shlex.quote(ssh_public_key),
        provisioning_packages=shlex.quote(" ".join(provisioning_packages)),
        admin_sudoers_script=admin_sudoers_script(admin_username),
        vm_hostname=shlex.quote(hostname),
        swap=swap,
        ssh_preserve_path=SSH_PRESERVE_KEYS_PATH,
        ssh_preserve_content=SSH_PRESERVE_KEYS_CONTENT,
        reboot_sentinel=REBOOT_SENTINEL_PATH,
        sve_apple_vz_grep=SVE_APPLE_VZ_GREP,
        sve_cpuinfo_grep=SVE_CPUINFO_GREP,
        sve_grub_path=SVE_NOSVE_GRUB_PATH,
        sve_grub_content=SVE_NOSVE_GRUB_CONTENT,
        bashrc_content=BASHRC,
        zshrc_content=ZSHRC,
    )


_RUN_ONCE_DELIMITER = "AGW_RUN_ONCE_EOF"


def run_once_marker(stem: str) -> str:
    """The success marker :func:`run_once_script` keeps beside ``stem``."""
    return f"{stem}.complete"


def run_once_script(bootstrap_script: str, *, stem: str) -> str:
    """Wrap ``bootstrap_script`` for a backend that runs its payload on every boot, so it runs once.

    The wrapper checks the marker (:func:`run_once_marker`) before any
    mutation and exits 0 when it is there. Otherwise it writes the bootstrap
    to ``<stem>.sh``, runs it, and moves the marker into place only once the
    bootstrap exits 0, so a failed or interrupted first run leaves no marker
    and runs again on the next boot. It creates ``stem``'s directory. A
    bootstrap with a line equal to the wrapper's heredoc delimiter, which
    would end the copy early, raises ``ValueError``.
    """
    if _RUN_ONCE_DELIMITER in bootstrap_script.splitlines():
        raise ValueError(f"the bootstrap holds a line equal to the wrapper's delimiter {_RUN_ONCE_DELIMITER}")
    marker = run_once_marker(stem)
    script_path = f"{stem}.sh"
    return f"""\
#!/bin/bash
set -euo pipefail

MARKER={marker}
if test -f "$MARKER"; then
    exit 0
fi

install -d -m 0755 "$(dirname "$MARKER")"
BOOTSTRAP={script_path}
cat > "$BOOTSTRAP" <<'{_RUN_ONCE_DELIMITER}'
{bootstrap_script.rstrip()}
{_RUN_ONCE_DELIMITER}
chmod 0700 "$BOOTSTRAP"
"$BOOTSTRAP"

MARKER_TMP=$(mktemp "$MARKER.tmp.XXXXXX")
trap 'rm -f "${{MARKER_TMP:-}}"' EXIT
chmod 0644 "$MARKER_TMP"
mv -f "$MARKER_TMP" "$MARKER"
MARKER_TMP=
"""


@dataclass
class StepResult:
    name: str
    success_msg: str | None = None
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def parse_bootstrap_steps(stdout: str) -> list[StepResult]:
    """The steps a bootstrap reported through its structured markers, in order."""
    steps: list[StepResult] = []
    for line in stdout.splitlines():
        if line.startswith("##STEP## "):
            steps.append(StepResult(name=line[9:]))
        elif not steps:
            continue
        elif line.startswith("##SUCCESS## "):
            steps[-1].success_msg = line[12:]
        elif line.startswith("##WARN## "):
            steps[-1].warnings.append(line[9:])
        elif line.startswith("##ERROR## "):
            steps[-1].error = line[10:]
    return steps


def run_bootstrap(
    run_as_root: Callable[[bytes, float], RawRun],
    *,
    admin_username: str,
    ssh_public_key: str,
    hostname: str,
    swap: int,
    deadline: float,
    progress: BootstrapProgress,
) -> None:
    """Run the generated bootstrap as root once through ``run_as_root``, raising unless it exits 0.

    For a platform with no provider-side payload (WSL2, Proxmox): the script
    holds no secret, so it travels on the channel's stdin like any root
    script. The run is recorded in ``progress``, the create's log, under a
    ``Bootstrap`` step: its outcome, both streams and the channel's own
    output. Each step the script reports then goes to the console and to the
    log. Nothing here retries or persists VM state.
    """
    script = generate_bootstrap_script(
        admin_username=admin_username,
        ssh_public_key=ssh_public_key,
        provisioning_packages=PROVISIONING_PACKAGES,
        hostname=hostname,
        swap=swap,
    )
    output.detail("Running bootstrap script...")
    progress.step("Bootstrap")
    result = root_script.run(run_as_root, script, deadline=deadline, log=progress.record)
    stdout = result.stdout.decode("utf-8", errors="replace")

    for step in parse_bootstrap_steps(stdout):
        progress.step(step.name)
        if step.success_msg:
            output.detail(f"{step.name}: {step.success_msg}")
            progress.output(step.success_msg)
        for warning in step.warnings:
            output.warn(warning)
            progress.warning(warning)
        if step.error:
            output.warn(f"Error: {step.error}")
            progress.log_error(step.error)

    if result.status is None:
        raise ProvisioningError("the outcome of the bootstrap script is unknown")
    if result.status != 0:
        raise ProvisioningError(f"the bootstrap script failed (exit {result.status})")
