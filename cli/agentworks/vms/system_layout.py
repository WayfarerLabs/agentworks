"""What core setup keeps and writes on every VM outside the account homes, as absolute paths.

:data:`SETUP_WRITTEN` is the set a declared VM file may not be, hold, or lie
inside (``declared_files.paths``). A writer of one file imports its path from
here, so the set cannot drift from what that writer writes. The trees in
:data:`AGENTWORKS_TREES` are listed whole instead: the modules writing beneath
them spell their own paths, a guest program among them that imports nothing.
:data:`ACCOUNT_DATABASES` are written by the shadow tools (``useradd``,
``groupadd``, ``usermod``), which import nothing; they are listed by hand.
:data:`SKELETON_SOURCES` is not written by setup; the VM key rules read it.
This module imports nothing, so any writer can use it, the bootstrap script
renderer included.
"""

AGENTWORKS_TREES = ("/opt/agentworks", "/var/lib/agentworks", "/run/agentworks")
"""The trees Agentworks keeps on the VM: published artifacts and the restricted tmux config
(``artifacts.publication``, ``sessions.tmux``), detached launches (``execution.detached_program``),
what a feature keeps about its own installs (``plugins.azure.feature``) and the tmux socket roots
(``sessions.tmux``)."""

AGENTWORKS_IDENTITY_PROFILE_PATH = "/etc/profile.d/agentworks-identity.sh"
"""The login-shell fragment with the VM-stable identity vars (``vms.initializer.shell_env``)."""

AGENTWORKS_ZPROFILE_PATH = "/etc/zsh/zprofile"
"""zsh's system profile, which gets the identity block, since zsh skips ``/etc/profile.d``."""

SKEL_DIR = "/etc/skel"
"""The skeleton directory ``useradd -m`` copies into every new account."""

SKEL_BASHRC_PATH = f"{SKEL_DIR}/.bashrc"
"""The bash rc seed, rewritten each run (``vms.initializer.shell_env._write_skel_seeds``)."""

SKEL_ZSHRC_PATH = f"{SKEL_DIR}/.zshrc"
"""The zsh rc seed, rewritten each run (``vms.initializer.shell_env._write_skel_seeds``)."""

SKELETON_SOURCES = (SKEL_DIR, "/usr/etc/skel")
"""Every directory ``useradd -m`` copies into a new account: ``/etc/skel`` and shadow's
``USRSKELDIR`` default, which Debian's ``useradd`` copies too. The new account owns each
copy, so a root-only file placed beneath one would leave its scope."""

SSH_PRESERVE_KEYS_PATH = "/etc/cloud/cloud.cfg.d/99-preserve-ssh-keys.cfg"
"""The cloud-init drop-in that keeps the SSH host keys across stop and start, written by the
bootstrap script and reconciled each run (``vms.initializer.ssh_keys._preserve_ssh_host_keys``)."""

SVE_NOSVE_GRUB_PATH = "/etc/default/grub.d/99-agentworks-nosve.cfg"
"""The GRUB drop-in masking SVE on Apple Virtualization guests, written by the bootstrap script
and rewritten during reinit (``vms.initializer.ssh_keys._apply_sve_mask``)."""

REBOOT_SENTINEL_PATH = "/run/agentworks-reboot-required"
"""The sentinel a bootstrap step that needs a restart touches (currently only the Apple-vz SVE
mask). A platform probes it after create and restarts the instance once, whatever step set it
(``capabilities.vm_platform.lima``); it lives on tmpfs, so the restart clears it."""

HARDENING_SYSCTL_PATH = "/etc/sysctl.d/99-agentworks.conf"
"""The sysctl hardening baseline, rewritten each run (``vms.hardening``)."""

HARDENING_FSTAB_PATH = "/etc/fstab"
"""The mount table: core edits ``/proc``'s ``hidepid`` in place (``vms.hardening``) and the
bootstrap script appends a swap line, so it is shared and never a declared file's."""

APT_SOURCES_DIR = "/etc/apt/sources.list.d"
"""Where each selected apt source's list is published (``vms.initializer.packages``)."""

MISE_GPG_KEY_PATH = "/etc/apt/keyrings/mise-archive-keyring.asc"
"""mise's apt signing key (``vms.initializer.packages``)."""

MISE_SOURCE_FILE = "/etc/apt/sources.list.d/mise.list"
"""mise's apt source (``vms.initializer.packages``)."""

TAILSCALED_DROPIN_DIR = "/etc/systemd/system/tailscaled.service.d"
"""tailscaled's unit drop-in directory (``vms.tailscale_dns``)."""

TAILSCALED_DROPIN_PATH = f"{TAILSCALED_DROPIN_DIR}/10-after-network-online.conf"
"""tailscaled's unit drop-in, made to match each run (``vms.tailscale_dns``)."""

PASSWD_PATH = "/etc/passwd"
"""The account database, which account creation and removal rewrite (``useradd``, ``usermod``, ``userdel``)."""

GROUP_PATH = "/etc/group"
"""The group database, which group and account changes rewrite (``groupadd``, ``useradd -U``, ``usermod -aG``)."""

SHADOW_PATH = "/etc/shadow"
"""The account password database, which account creation and removal rewrite."""

GSHADOW_PATH = "/etc/gshadow"
"""The group password database, which group and account changes rewrite."""

SUBUID_PATH = "/etc/subuid"
"""The subordinate uid ranges, which account creation and removal rewrite."""

SUBGID_PATH = "/etc/subgid"
"""The subordinate gid ranges, which account creation and removal rewrite."""

ACCOUNT_DATABASES = (PASSWD_PATH, GROUP_PATH, SHADOW_PATH, GSHADOW_PATH, SUBUID_PATH, SUBGID_PATH)
"""The account and group databases the shadow tools rewrite as setup adds, changes and removes accounts."""

RETIRED_SUDOERS_FRAGMENTS = (
    "/etc/sudoers.d/50-agentworks-env-keep",
    "/etc/sudoers.d/51-agentworks-console-setenv",
    "/etc/sudoers.d/50-agentworks-env-keep.tmp",
    "/etc/sudoers.d/51-agentworks-console-setenv.tmp",
)
"""The sudoers fragments earlier releases installed, and the staging names their installer used.

Initialization removes them all each run (``vms.initializer.shell_env``). sudo
skips a name with a ``.`` in it, so a staging file an interrupted install left
was never read, but it is ours to clear.
"""

RETIRED_SSHD_ACCEPT_ENV_PATH = "/etc/ssh/sshd_config.d/50-agentworks-accept-env.conf"
"""The retired sshd ``AcceptEnv`` fragment, which initialization removes each run."""

RETIRED_SSHD_ACCEPT_ENV_RELOAD_PENDING_PATH = "/etc/ssh/agentworks-accept-env.reload-pending"
"""Where the retired fragment is moved until sshd has reloaded without it, outside sshd's ``Include`` directory."""

SETUP_WRITTEN = (
    *AGENTWORKS_TREES,
    AGENTWORKS_IDENTITY_PROFILE_PATH,
    AGENTWORKS_ZPROFILE_PATH,
    SKEL_BASHRC_PATH,
    SKEL_ZSHRC_PATH,
    SSH_PRESERVE_KEYS_PATH,
    SVE_NOSVE_GRUB_PATH,
    REBOOT_SENTINEL_PATH,
    HARDENING_SYSCTL_PATH,
    HARDENING_FSTAB_PATH,
    MISE_GPG_KEY_PATH,
    MISE_SOURCE_FILE,
    TAILSCALED_DROPIN_PATH,
    *ACCOUNT_DATABASES,
    *RETIRED_SUDOERS_FRAGMENTS,
    RETIRED_SSHD_ACCEPT_ENV_PATH,
    RETIRED_SSHD_ACCEPT_ENV_RELOAD_PENDING_PATH,
)
"""Every path core setup rewrites or removes on the VM without consulting a ``files`` record,
and the trees Agentworks keeps there. A path a later change starts rewriting belongs here."""
