"""Thin REST client for the Proxmox VE API.

Uses stdlib urllib.request, with no external dependencies. Authentication
is via PVEAPIToken (token ID + secret), not session cookies.
"""

from __future__ import annotations

import http.client
import json
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from agentworks.errors import ProvisioningError

ERROR_BODY_LIMIT_BYTES = 4096
"""How much of an error response's body is read: enough for Proxmox's JSON errors, and it bounds every message."""

REQUEST_TIMEOUT_SECONDS = 30.0
"""The socket timeout of a request whose caller passes none, so an API that stops answering fails the call.

It bounds the connection and each wait for the answer. Unlike ssh's
``ConnectTimeout`` (``ssh_process.connect_timeout``), which bounds a whole
phase of several round trips and so takes the network-latency allowance, it
takes none: a socket timeout restarts with every read, so a slow link's
latency never accumulates against it. The calls that wait on long work
(clone, start, stop, delete) return a task UPID at once and
``wait_for_task`` polls it, so no single request needs longer. A call with a
budget of its own gives each request what remains of it when that is less:
the identity check (``identity.find_guest``) when ``status`` or a root
script bounds it, and the guest agent. ``status``'s own bound takes the
allowance, so this cap still limits each socket wait within it, not the
whole response.
"""


def _error_body(error: urllib.error.HTTPError) -> str:
    """An error response's body as text, or what of it could be read: callers branch on the HTTP code."""
    if not error.fp:
        return ""
    try:
        return error.read(ERROR_BODY_LIMIT_BYTES).decode("utf-8", errors="replace")
    except (OSError, http.client.HTTPException):
        return ""


class ProxmoxAPIError(ProvisioningError):
    """A Proxmox API call failed.

    ``code`` carries the HTTP status when the failure was an HTTP error
    (``None`` for a non-HTTP failure), so callers can distinguish an
    auth rejection (401/403) from other failures without parsing the
    message, and ``body`` the start of the error response's body, for the
    one caller that reads Proxmox's error detail (:meth:`ProxmoxAPI.vmid_in_use`)."""

    code: int | None = None
    body: str = ""


_QGA_BOOLEAN_FIELDS = ("exited", "out-truncated", "err-truncated")
_QGA_COMPLETION_FIELDS = {
    "exitcode",
    "signal",
    "out-data",
    "err-data",
    "out-truncated",
    "err-truncated",
}


class _InvalidQGAExecStatus(ProxmoxAPIError):
    """A QGA exec-status response violates the provider contract."""


class _TruncatedQGAOutput(_InvalidQGAExecStatus):
    """A QGA exec-status reports the command exited but cut its output short."""


def _invalid_qga_exec_status(reason: str, *, node: str, vmid: int, pid: int) -> _InvalidQGAExecStatus:
    return _InvalidQGAExecStatus(
        f"Proxmox guest-agent exec-status for VMID {vmid} on node '{node}' (PID {pid}) {reason}"
    )


def _validate_qga_exec_status(
    status: dict[str, object],
    *,
    node: str,
    vmid: int,
    pid: int,
) -> dict[str, object]:
    """Normalize exact wire booleans and validate one QGA status shape."""
    normalized = dict(status)
    for field in _QGA_BOOLEAN_FIELDS:
        if field not in normalized:
            continue
        value = normalized[field]
        if type(value) is bool:
            continue
        if type(value) is int and value in (0, 1):
            normalized[field] = bool(value)
            continue
        raise _invalid_qga_exec_status(f"has an invalid {field} field", node=node, vmid=vmid, pid=pid)

    exited = normalized.get("exited")
    if type(exited) is not bool:
        raise _invalid_qga_exec_status("has an invalid exited field", node=node, vmid=vmid, pid=pid)
    if not exited:
        if _QGA_COMPLETION_FIELDS.intersection(normalized):
            raise _invalid_qga_exec_status("reports completion data before exit", node=node, vmid=vmid, pid=pid)
        return normalized

    has_exitcode = "exitcode" in normalized
    has_signal = "signal" in normalized
    if has_exitcode == has_signal:
        raise _invalid_qga_exec_status("has an invalid exit status", node=node, vmid=vmid, pid=pid)
    if has_exitcode:
        exitcode = normalized["exitcode"]
        if type(exitcode) is not int or exitcode < 0:
            raise _invalid_qga_exec_status("has an invalid exit status", node=node, vmid=vmid, pid=pid)
    else:
        signal = normalized["signal"]
        if type(signal) is not int or signal <= 0:
            raise _invalid_qga_exec_status("has an invalid exit status", node=node, vmid=vmid, pid=pid)

    stdout = normalized.get("out-data", "")
    stderr = normalized.get("err-data", "")
    if not isinstance(stdout, str) or not isinstance(stderr, str):
        raise _invalid_qga_exec_status("has invalid output fields", node=node, vmid=vmid, pid=pid)

    out_truncated = normalized.get("out-truncated", False)
    err_truncated = normalized.get("err-truncated", False)
    if type(out_truncated) is not bool or type(err_truncated) is not bool:
        raise _invalid_qga_exec_status("has invalid truncation fields", node=node, vmid=vmid, pid=pid)
    if out_truncated or err_truncated:
        raise _TruncatedQGAOutput(
            f"Proxmox guest-agent exec-status for VMID {vmid} on node '{node}' (PID {pid}) reports truncated output"
        )
    return normalized


def _vmid_exists(body: str) -> bool:
    """Whether an error body is Proxmox's ``vmid`` parameter error for a VMID that is taken."""
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError:
        return False
    errors = parsed.get("errors") if isinstance(parsed, dict) else None
    detail = errors.get("vmid") if isinstance(errors, dict) else None
    return isinstance(detail, str) and "already exists" in detail


class ProxmoxAPI:
    """Minimal Proxmox VE REST client."""

    def __init__(
        self,
        api_url: str,
        token_id: str,
        token_secret: str,
        verify_ssl: bool = True,
    ) -> None:
        # Strip trailing slash for consistent URL building
        self._base = api_url.rstrip("/") + "/api2/json"
        self._auth = f"PVEAPIToken={token_id}={token_secret}"
        self._ssl_ctx: ssl.SSLContext | None = None
        if not verify_ssl:
            self._ssl_ctx = ssl.create_default_context()
            self._ssl_ctx.check_hostname = False
            self._ssl_ctx.verify_mode = ssl.CERT_NONE

    # -- Low-level request -----------------------------------------------------

    def _request(
        self,
        method: str,
        path: str,
        data: dict[str, Any] | None = None,
        *,
        json_body: bool = False,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> Any:
        """Send an API request and return the parsed JSON ``data`` field.

        Args:
            json_body: If True, send data as JSON (required for guest agent
                       endpoints). Otherwise use form-urlencoded.
            timeout: The socket timeout in seconds, for the connection and
                     for each read of the answer.
        """
        url = f"{self._base}{path}"

        body: bytes | None = None
        content_type = "application/x-www-form-urlencoded"
        if data is not None:
            if json_body:
                body = json.dumps(data).encode()
                content_type = "application/json"
            else:
                body = urllib.parse.urlencode(data).encode()

        req = urllib.request.Request(url, data=body, method=method)
        req.add_header("Authorization", self._auth)
        if body is not None:
            req.add_header("Content-Type", content_type)

        try:
            with urllib.request.urlopen(req, context=self._ssl_ctx, timeout=timeout) as resp:
                resp_body = resp.read().decode()
        except urllib.error.HTTPError as e:
            error_body = _error_body(e)
            err = ProxmoxAPIError(f"Proxmox API {method} {path} failed ({e.code}): {error_body}")
            err.code = e.code
            err.body = error_body
            raise err from e
        except (OSError, UnicodeError, http.client.HTTPException) as e:
            raise ProxmoxAPIError(f"Proxmox API {method} {path} failed: {e}") from e

        if not resp_body:
            return None
        try:
            parsed = json.loads(resp_body)
        except json.JSONDecodeError as e:
            raise ProxmoxAPIError(f"Proxmox API {method} {path} returned invalid JSON") from e
        if not isinstance(parsed, dict) or "data" not in parsed:
            raise ProxmoxAPIError(f"Proxmox API {method} {path} returned a malformed response")
        return parsed["data"]

    # -- Cluster ---------------------------------------------------------------

    def next_id(self) -> int:
        """Get the next available VMID."""
        result = self._request("GET", "/cluster/nextid")
        return int(result)

    def vmid_in_use(self, vmid: int, *, timeout: float = REQUEST_TIMEOUT_SECONDS) -> bool:
        """Whether any guest in the cluster holds ``vmid``, asked of ``/cluster/nextid``.

        Any valid token may ask, whatever its ACLs, so it also sees guests the
        token cannot audit. A 200 echoing the VMID means nothing holds it; a
        400 whose ``vmid`` error says the VM already exists means something
        does. Any other answer raises, since it shows neither.
        """
        try:
            result = self._request("GET", f"/cluster/nextid?vmid={vmid}", timeout=timeout)
        except ProxmoxAPIError as error:
            if error.code == 400 and _vmid_exists(error.body):
                return True
            raise
        if str(result) != str(vmid):
            raise ProxmoxAPIError(f"Proxmox API GET /cluster/nextid?vmid={vmid} returned a different VMID")
        return False

    # -- VM operations ---------------------------------------------------------

    def list_vms(self, node: str) -> list[dict[str, Any]]:
        """List the VMs on a node (GET /nodes/{node}/qemu)."""
        result = self._request("GET", f"/nodes/{node}/qemu")
        if not isinstance(result, list):
            raise ProxmoxAPIError(f"Proxmox API GET /nodes/{node}/qemu returned a malformed listing")
        return result

    def clone_vm(
        self,
        node: str,
        template_vmid: int,
        newid: int,
        name: str,
        *,
        storage: str | None = None,
        pool: str | None = None,
        full: bool = True,
    ) -> str:
        """Clone a VM template. Returns the task UPID."""
        params: dict[str, Any] = {
            "newid": newid,
            "name": name,
            "full": int(full),
        }
        if storage:
            params["storage"] = storage
        if pool:
            params["pool"] = pool
        result = self._request("POST", f"/nodes/{node}/qemu/{template_vmid}/clone", params)
        return str(result)

    def configure_vm(self, node: str, vmid: int, **params: Any) -> None:
        """Update VM configuration."""
        self._request("PUT", f"/nodes/{node}/qemu/{vmid}/config", params)

    def resize_disk(self, node: str, vmid: int, disk: str, size: str) -> str | None:
        """Resize a VM disk (e.g. disk='scsi0', size='+20G'). Returns the task UPID, or ``None`` with no task."""
        result = self._request(
            "PUT",
            f"/nodes/{node}/qemu/{vmid}/resize",
            {"disk": disk, "size": size},
        )
        return None if result is None else str(result)

    def start_vm(self, node: str, vmid: int) -> str:
        """Start a VM. Returns the task UPID."""
        result = self._request("POST", f"/nodes/{node}/qemu/{vmid}/status/start")
        return str(result)

    def stop_vm(self, node: str, vmid: int) -> str:
        """Stop a VM. Returns the task UPID."""
        result = self._request("POST", f"/nodes/{node}/qemu/{vmid}/status/stop")
        return str(result)

    def delete_vm(self, node: str, vmid: int) -> str:
        """Delete a VM. Returns the task UPID."""
        result = self._request("DELETE", f"/nodes/{node}/qemu/{vmid}")
        return str(result)

    def vm_status(self, node: str, vmid: int, *, timeout: float = REQUEST_TIMEOUT_SECONDS) -> dict[str, Any]:
        """Get current VM status."""
        path = f"/nodes/{node}/qemu/{vmid}/status/current"
        result = self._request("GET", path, timeout=timeout)
        if not isinstance(result, dict):
            raise ProxmoxAPIError(f"Proxmox API GET {path} returned a malformed status")
        return result

    # -- Tasks -----------------------------------------------------------------

    def stop_task(self, node: str, upid: str) -> None:
        """Stop a running task (DELETE /nodes/{node}/tasks/{upid}).

        Used by create's rollback to cancel an in-flight clone so the
        target VMID unlocks in seconds instead of after the full clone."""
        encoded_upid = urllib.parse.quote(upid, safe="")
        self._request("DELETE", f"/nodes/{node}/tasks/{encoded_upid}")

    def wait_for_task(
        self,
        node: str,
        upid: str,
        *,
        timeout: int = 300,
        poll_interval: float = 2.0,
    ) -> None:
        """Poll a task until it completes or times out."""
        encoded_upid = urllib.parse.quote(upid, safe="")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = self._request("GET", f"/nodes/{node}/tasks/{encoded_upid}/status")
            if result and result.get("status") == "stopped":
                if result.get("exitstatus") != "OK":
                    raise ProxmoxAPIError(f"Task failed: {result.get('exitstatus')}")
                return
            time.sleep(poll_interval)
        raise ProxmoxAPIError(f"Task timed out after {timeout}s: {upid}")

    # -- Guest agent -----------------------------------------------------------

    def guest_agent_ping(self, node: str, vmid: int, *, timeout: float = REQUEST_TIMEOUT_SECONDS) -> None:
        """Ask the VM's guest agent to answer; raises ``ProxmoxAPIError`` while it does not."""
        self._request("POST", f"/nodes/{node}/qemu/{vmid}/agent/ping", timeout=timeout)

    def guest_agent_exec(
        self,
        node: str,
        vmid: int,
        *,
        command: list[str],
        input_data: str | None = None,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> int:
        """Dispatch one QGA command and return its provider PID."""
        payload: dict[str, Any] = {"command": command}
        if input_data is not None:
            payload["input-data"] = input_data
        result = self._request(
            "POST",
            f"/nodes/{node}/qemu/{vmid}/agent/exec",
            payload,
            json_body=True,
            timeout=timeout,
        )
        if not isinstance(result, dict) or type(result.get("pid")) is not int:
            raise ProxmoxAPIError("Proxmox guest-agent exec returned a malformed response")
        return int(result["pid"])

    def guest_agent_exec_status(
        self,
        node: str,
        vmid: int,
        *,
        pid: int,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        """Read one QGA command's current status."""
        result = self._request(
            "GET",
            f"/nodes/{node}/qemu/{vmid}/agent/exec-status?pid={pid}",
            timeout=timeout,
        )
        if not isinstance(result, dict):
            raise _invalid_qga_exec_status("returned a malformed response", node=node, vmid=vmid, pid=pid)
        return _validate_qga_exec_status(result, node=node, vmid=vmid, pid=pid)
