"""Tailscale around a VM's power state: the reachability fast path, the wait after a start, delete's logout."""

from __future__ import annotations

import subprocess
from functools import partial
from typing import TYPE_CHECKING

from agentworks import network_latency, output
from agentworks.errors import ConnectivityError, UserAbort
from agentworks.programs import resolve_program

from ._helpers import _require_vm

if TYPE_CHECKING:
    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.config import Config
    from agentworks.db import Database, VMRow

# Guards the missing-tailscale-binary warning to once per process: the
# power-state fast path calls _is_tailscale_reachable on every gated
# command, so an unguarded warn would repeat the same line all run long.
#
# Read and written through the package object (``agentworks.vms.manager``),
# not as a bare module global: tests monkeypatch
# ``agentworks.vms.manager._warned_tailscale_missing`` directly, and a bare
# ``global`` reference here would only ever see THIS module's copy, never
# the package attribute the test patched. The value below is this flag's
# canonical definition (and the package's initial re-exported value); every
# read/write after import goes through ``agentworks.vms.manager``.
_warned_tailscale_missing = False


def _is_tailscale_reachable(tailscale_host: str) -> bool:
    """Quick check whether a Tailscale IP is still reachable.

    Returns False (the degraded answer, which sends the caller down the
    slower cloud-power-state path) on both a ping timeout and a missing
    ``tailscale`` binary. The binary being absent is a setup problem, not
    a transient one: it silently buys a cloud round trip on every gated
    command, so it warns once per process to name the cause rather than
    degrading in silence.
    """
    import agentworks.vms.manager as _mgr

    try:
        result = subprocess.run(
            [resolve_program("tailscale"), "ping", "--timeout=5s", "-c=1", tailscale_host],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        return result.returncode == 0
    except subprocess.TimeoutExpired:
        return False
    except FileNotFoundError:
        if not _mgr._warned_tailscale_missing:
            _mgr._warned_tailscale_missing = True
            output.warn(
                "tailscale binary not found on PATH; VM power-state checks "
                "will fall back to slower cloud API calls. Install tailscale "
                "(or add it to PATH) to speed them up."
            )
        return False


class VMNotAnswering(ConnectivityError):
    """A running VM did not answer over SSH after a start, or has no tailnet address to answer at.

    With no address, the hint is :func:`no_address_hint`: ``agw vm recover``
    repairs what a start cannot, such as a removed or expired Tailscale node.
    With one, it is :func:`unanswered_hint`: a slow or blocked path from this
    machine fails the wait exactly as a missing node or a broken guest does,
    so the hint has the operator tell them apart with ``tailscale ping``
    before choosing the network-latency allowance or recovery. A caller whose
    retry would be wrong passes its own ``hint``, as rekey does
    (:func:`rekeyed_recorded_hint`).
    """

    def __init__(self, vm_name: str, address: str | None, *, hint: str | None = None) -> None:
        super().__init__(
            f"VM '{vm_name}' is running but did not answer over SSH at {address}"
            if address
            else f"VM '{vm_name}' is running but has no tailnet address recorded",
            entity_kind="vm",
            entity_name=vm_name,
            hint=hint or (unanswered_hint(vm_name, address) if address else no_address_hint(vm_name)),
        )


def no_address_hint(vm_name: str) -> str:
    """:class:`VMNotAnswering`'s hint for a VM with no tailnet address: recovery joins it again."""
    return f"Run 'agw vm recover {vm_name}'."


def unanswered_hint(vm_name: str, address: str) -> str:
    """:class:`VMNotAnswering`'s hint for a VM that has an address and never answered at it."""
    return (
        f"Check the path with 'tailscale ping {address}'. If it answers, the link from this machine may be slow: "
        f"retry with {network_latency.VARIABLE} set to the extra seconds it needs, such as 30. If it does not "
        f"answer, or more time does not help, run 'agw vm recover {vm_name}', which rejoins a removed or expired "
        "Tailscale node and repairs the guest's SSH."
    )


def rekeyed_recorded_hint(vm_name: str, address: str, *, accept_routes: bool) -> str:
    """The way forward from a rekey that failed after recording its new address: never the rekey again.

    :class:`VMNotAnswering`'s hint after a rekey, and the hint a request that
    did not complete then gets in place of its own, which is about that one
    request. Only the wait and the route setting were left. Every branch
    ends with ``vm reinit``, which re-runs the VM's initialization
    (idempotent, with no auth key) and so applies the route setting;
    ``vm recover`` does not. It does not re-check the node name, which the
    join already requested. Running the rekey again would spend another auth
    key.
    """
    reinit = f"agw vm reinit {vm_name}" + ("" if accept_routes else " --no-accept-routes")
    return (
        f"The new address {address} is recorded; do not run the rekey again, which would spend another auth key. "
        f"Check it with 'tailscale ping {address}'. If it does not answer, share the VM back to your tailnet if it "
        f"joined another one, or run 'agw vm recover {vm_name}'. Then finish with '{reinit}' (with "
        f"{network_latency.VARIABLE} set if the link is slow), which re-runs the VM's initialization without an "
        "auth key and applies the route setting."
    )


def rekeyed_unknown_outcome_hint(vm_name: str) -> str:
    """The way forward from a rekey whose script failed or whose outcome is unknown: look before acting.

    The node may still be on its old tailnet, logged out, or joined to the
    new one, and the script may still be running, so no rejoin, recovery or
    reinit is prescribed until the VM's actual Tailscale state is known.
    ``vm shell --platform`` reaches the VM without its Tailscale where the
    platform offers a shell; Proxmox offers none, so its web UI's serial
    console is named instead.
    """
    return (
        "Do not run the rekey again: its script failed or its outcome is unknown, so the node may still be on its "
        "old tailnet, logged out, or joined, and the script may still be running. Let it settle, then inspect "
        f"before changing anything: 'agw vm logs {vm_name}' for the script's output, and 'tailscale status' on the "
        f"VM through its platform ('agw vm shell --platform {vm_name}' where the platform offers one; on Proxmox, "
        "the serial console in its web UI)."
    )


def rekeyed_unwritten_address_hint(vm_name: str, address: str, *, accept_routes: bool) -> str:
    """The way forward from a rekey whose node joined and reported ``address``, which could not be recorded.

    ``vm recover`` reads the address again and records it, and rejoins only
    a node that needs a login, which this one did not; ``vm reinit`` then
    applies the route setting, which recover does not.
    """
    reinit = f"agw vm reinit {vm_name}" + ("" if accept_routes else " --no-accept-routes")
    return (
        f"Do not run the rekey again, which would spend another auth key: the node joined at {address}, but that "
        f"address was not recorded. Run 'agw vm recover {vm_name}', which reads and records the address (it "
        f"rejoins only a node that needs a login), then finish with '{reinit}', which applies the route setting."
    )


def rekeyed_unread_address_hint(vm_name: str, *, accept_routes: bool, key_option: str | None) -> str:
    """The way forward from a rekey whose script succeeded but whose new address could not be read.

    When its reads run out, ``settle_tailnet_address`` logs the node out, so
    it needs a rejoin, and running the rekey with the same key again would
    spend another auth key. ``key_option`` is the rekey's own key
    choice (``--secret NAME`` or ``--prompt``), or ``None`` for the
    template's key. ``vm recover`` rejoins with the template's key, so it
    leads back to the intended tailnet only when the rekey's key is for the
    template's tailnet; ``vm reinit`` then applies the route setting, which
    recover does not. A chosen key may or may not be for that tailnet (it can
    be the template's own key, typed or named), so both ways are given: for
    another tailnet, a rekey with a key for it, which applies the route
    setting itself when it completes.
    """
    reinit = f"agw vm reinit {vm_name}" + ("" if accept_routes else " --no-accept-routes")
    if key_option is None:
        return (
            "Do not run the rekey again, which would spend another auth key: run "
            f"'agw vm recover {vm_name}', which rejoins the node with the template's auth key through the "
            f"platform's own channel, then finish with '{reinit}', which applies the route setting."
        )
    return (
        f"'agw vm recover {vm_name}' rejoins with the template's auth key, not the one this rekey used "
        f"({key_option}). If that key is for another tailnet, recover would put the VM back on the template's: "
        f"instead run 'agw vm rekey {vm_name}' again with a key for the intended tailnet ({key_option} with the "
        "same key only if it is reusable: a single-use key is spent) and every other option you gave, then check "
        f"'tailscale status' on the VM. If it is for the template's tailnet, run 'agw vm recover {vm_name}', "
        f"then '{reinit}', which applies the route setting."
    )


def _await_tailnet(db: Database, config: Config, vm: VMRow, *, already_running: bool) -> None:
    """Wait for a VM that was just started, or was running already, to answer over SSH.

    Re-reads the row for its address and waits with ``reachability.wait`` as
    the admin. A VM that does not answer, or has no address, raises
    :class:`VMNotAnswering`. The wait's own raises (a changed host key, a
    refused key, a VM without python3) propagate with their hints.
    """
    import agentworks.execution as execution
    from agentworks.execution import reachability
    from agentworks.execution.access import Admin

    current = _require_vm(db, vm.name)
    address = current.tailscale_host
    if address:
        wording = reachability.Wording.VERIFY if already_running else reachability.Wording.RECONNECT
        if reachability.wait(execution.vm_access(current, config, Admin()), wording=wording):
            return
    raise VMNotAnswering(vm.name, address)


def _tailscale_logout(vm: VMRow, platform: VMPlatform, ctx: RunContext) -> str | None:
    """Log the VM's node out of the tailnet over its root channel, best effort.

    Returns ``None`` once the node has logged out, or why it was not, for
    ``vm delete`` to report once its delete's outcome is known. Nothing is
    checked over SSH, since the VM is going away. A VM the platform reports
    stopped or deallocated is not asked: no channel reaches it, and a cloud's
    would wait two minutes to find that out (a WSL2 distro the caller's hold
    has booted reports running). A status the platform refuses with a
    ``StateError`` means it cannot confirm the guest is this VM's, so nothing
    is sent to it: a promise to every platform, whichever ones refuse today
    (Proxmox does, for a VMID another guest now holds). A cloud VM whose
    host key was never recorded refuses inside ``run_as_root``, before any
    route opens: an impostor could report a logout that never happened.
    """
    from agentworks.capabilities.vm_platform.tailscale_join import log_out
    from agentworks.db import VMStatus
    from agentworks.errors import StateError
    from agentworks.execution.errors import TrustMissing

    try:
        status = platform.status(vm, ctx)
    except UserAbort:
        raise
    except StateError as refusal:
        return str(refusal)
    except Exception:
        status = VMStatus.UNKNOWN
    if status in (VMStatus.STOPPED, VMStatus.DEALLOCATED):
        return f"VM '{vm.name}' is {status.value}"
    output.info("Logging out of Tailscale...")
    try:
        # Delete keeps no operation log.
        result = log_out(partial(platform.run_as_root, vm, ctx), log=None)
    except UserAbort:
        raise
    except TrustMissing:
        return f"the host key of VM '{vm.name}' was never recorded, so its logout could not be trusted"
    except Exception as error:
        return f"its logout could not be confirmed ({error})"
    if result.status == 0:
        output.info(f"VM '{vm.name}' logged out of Tailscale")
        return None
    if result.status is None:
        return "its logout could not be confirmed"
    return f"'tailscale logout' exited with status {result.status}"
