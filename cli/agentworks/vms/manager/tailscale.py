"""Tailscale around a VM's power state: the reachability fast path, the wait after a start, delete's logout."""

from __future__ import annotations

import subprocess
from functools import partial
from typing import TYPE_CHECKING

from agentworks import network_latency, output
from agentworks.capabilities.vm_platform.base import offers_native_shell
from agentworks.errors import ConnectivityError, UserAbort
from agentworks.programs import resolve_program

from ._helpers import _require_vm

if TYPE_CHECKING:
    from agentworks.capabilities.base import RunContext
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.vms.initializer.steps import InitLog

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


def _tailscale_status_check(platform: VMPlatform, vm_name: str) -> str:
    """How to look at the VM's Tailscale state without its tailnet address, from the platform's own knowledge.

    The native shell where the platform offers one, else the platform's own
    word on a way in; where the platform's channel itself goes through the
    guest's sshd, a way in that does not use it.
    """
    if offers_native_shell(platform):
        check = f"Check 'tailscale status' on the VM through 'agw vm shell --platform {vm_name}'."
    else:
        check = f"Check 'tailscale status' on the VM. {platform.native_shell_unavailable_hint or ''}".rstrip()
    if platform.recovery_needs_guest_sshd:
        check += (
            " This platform's channel goes through the VM's SSH server: if that does not answer, the VM needs a way "
            "in that does not use it, such as a cloud provider's serial console."
        )
    return check


def rekeyed_unknown_outcome_hint(platform: VMPlatform, vm_name: str) -> str:
    """The way forward from a rekey whose script failed or whose outcome is unknown: look before acting.

    The node may still be on its old tailnet, logged out, or joined to the
    new one, and the script may still be running, so no rejoin, recovery or
    reinit is prescribed until the VM's actual Tailscale state is known.
    """
    return (
        "Do not run the rekey again: its script failed or its outcome is unknown, so the node may still be on its "
        "old tailnet, logged out, or joined, and the script may still be running. Let it settle and look before "
        f"changing anything: 'agw vm logs {vm_name}' shows what the operation log recorded. "
        f"{_tailscale_status_check(platform, vm_name)}"
    )


def rekeyed_unwritten_address_hint(vm_name: str, address: str, *, accept_routes: bool, wait_for_share: bool) -> str:
    """The way forward from a rekey whose node joined at ``address``, which the state database did not record.

    ``vm recover`` reads the address again and records it, and rejoins only
    a node that needs a login, which this one did not; ``vm reinit`` then
    applies the route setting, which recover does not. The failure came
    before ``--wait-for-share``'s pause, so sharing back comes first.
    """
    reinit = f"agw vm reinit {vm_name}" + ("" if accept_routes else " --no-accept-routes")
    run = (
        "Share the VM back to your tailnet (the rekey stopped before its pause), then run" if wait_for_share else "Run"
    )
    return (
        f"Do not run the rekey again, which would spend another auth key: the node joined at {address}, but that "
        f"address was not recorded. {run} 'agw vm recover {vm_name}', which "
        f"reads and records the address (it rejoins only a node that needs a login), then finish with '{reinit}', "
        "which applies the route setting."
    )


def rekeyed_unread_address_hint(
    platform: VMPlatform, vm_name: str, *, accept_routes: bool, key_option: str | None, wait_for_share: bool
) -> str:
    """The way forward from a rekey whose script succeeded but whose new address could not be read.

    The rekey gives it to every failure after its script succeeded and
    before the new address was read: reads that ran out
    followed by a logout that succeeded, failed or has no outcome, a read
    whose channel could not reach the VM, with no logout at all, and a
    provider's own error at a read. So the node may be logged out or
    healthy, and running the rekey with the same key again would spend
    another auth key. ``key_option`` is the rekey's own key choice
    (``--secret NAME`` or ``--prompt``), or ``None`` for the template's key.
    ``vm recover`` records the address of a node that has one and rejoins
    only one that needs a login, with the template's key, so after the
    template's key it is safe either way; ``vm reinit`` then applies the
    route setting, which recover does not. A chosen key may be for another
    tailnet, where recover's rejoin would be wrong, so that branch looks
    first and rekeys only a logged-out node. Recover waits for the VM over
    the tailnet, and the rekey stopped before ``--wait-for-share``'s pause;
    a logged-out node's rejoin is a new login that an earlier share does not
    cover, so with that option the share is part of the recover step: as
    soon as the node has joined, whether it already had or recover joins it,
    and before the reinit.
    """
    reinit = f"agw vm reinit {vm_name}" + ("" if accept_routes else " --no-accept-routes")
    share = (
        "; while it runs, share the VM back to your tailnet as soon as the node has joined, since recover waits for "
        "it there and the rekey stopped before its pause"
        if wait_for_share
        else ""
    )
    recover = (
        f"run 'agw vm recover {vm_name}', which records the node's address and rejoins it with the template's auth "
        f"key only if it needs a login{share}. Then run '{reinit}', which applies the route setting."
    )
    if key_option is None:
        return f"Do not run the rekey again, which would spend another auth key: {recover}"
    return (
        f"{_tailscale_status_check(platform, vm_name)} If the node is logged out and this rekey's key ({key_option}) "
        f"is for another tailnet, run 'agw vm rekey {vm_name}' again with a key for that tailnet ({key_option} with "
        f"the same key only if it is reusable: a single-use key is spent) and every other option you gave. Otherwise "
        f"{recover}"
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


def _tailscale_logout(vm: VMRow, platform: VMPlatform, ctx: RunContext, *, log: InitLog) -> str | None:
    """Log the VM's node out of the tailnet over its root channel, best effort.

    Returns ``None`` once the node has logged out, or why it was not, for
    ``vm delete`` to report once its delete's outcome is known. An error that
    ends here goes to ``log``, since the reason only sums it up. Nothing is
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
    except Exception as error:
        log.exception(error)
        status = VMStatus.UNKNOWN
    if status in (VMStatus.STOPPED, VMStatus.DEALLOCATED):
        return f"VM '{vm.name}' is {status.value}"
    output.info("Logging out of Tailscale...")
    try:
        result = log_out(partial(platform.run_as_root, vm, ctx), log=log.record)
    except UserAbort:
        raise
    except TrustMissing:
        return f"the host key of VM '{vm.name}' was never recorded, so its logout could not be trusted"
    except Exception as error:
        log.exception(error)
        return f"its logout could not be confirmed ({error})"
    if result.status == 0:
        output.info(f"VM '{vm.name}' logged out of Tailscale")
        return None
    if result.status is None:
        return "its logout could not be confirmed"
    return f"'tailscale logout' exited with status {result.status}"
