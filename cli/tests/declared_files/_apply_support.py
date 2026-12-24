"""A modeled guest for the files step's tests, and plans to apply on it.

:class:`ModeledGuest` answers the file program's ``observe``, ``write_if``,
``remove_if`` and ``read`` requests from a table of path states, as root sees them,
applying each write and removal to that table, so a test can set what is on
the VM (root's files, a bind-mounted alias, a failing write) that a local
filesystem cannot show. Every request is recorded on its access, in order.
"""

from __future__ import annotations

import hashlib
import itertools
import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from agentworks.capabilities.secret_backend import BackendResolved
from agentworks.capabilities.secret_backend.env_var import _EnvVarClient
from agentworks.declared_files.apply import AppliedComponent
from agentworks.declared_files.entry import FileEntry, declared_mode
from agentworks.declared_files.prepare import FilesPlan, PlannedFile, PreparedFiles
from agentworks.execution import file_program
from agentworks.execution import files as file_client
from agentworks.execution.requests import Bytes, Command, PythonProgram
from agentworks.execution.results import Completed, Result
from tests.vm_access_support import Admin, Agent, RecordingVMAccess

if TYPE_CHECKING:
    from collections.abc import Callable

    import pytest

    from agentworks.capabilities.secret_backend import BackendResolution, SecretLookupRequest
    from agentworks.declared_files.record import FilesComponent
    from agentworks.execution.files import Files
    from tests.vm_access_support import Call

DECLARER = ("vm-template", "default")
ROOT_UID = 0
ADMIN_UID = 1000
WORKSPACE_GID = 2001


def plan(component: FilesComponent, entries: dict[str, dict[str, str]]) -> FilesPlan:
    """A plan of ``entries``, each a raw ``text``, ``secret`` or ``source`` declaration, from one layer."""
    files = {}
    for key, raw in entries.items():
        entry = FileEntry.model_validate(raw)
        files[key] = PlannedFile(declared_mode(component, entry), DECLARER, entry.root)
    return FilesPlan(component, files)


def name_selected_identifiers(monkeypatch: pytest.MonkeyPatch, selected: dict[str, str]) -> None:
    """Have the env-var backend name what it read each secret in ``selected`` from, as a tag lookup's backend does."""
    resolve = _EnvVarClient.resolve

    def naming(self: _EnvVarClient, requests: tuple[SecretLookupRequest, ...]) -> dict[str, BackendResolution]:
        return {
            name: BackendResolved(result.value, selected.get(name)) if isinstance(result, BackendResolved) else result
            for name, result in resolve(self, requests).items()
        }

    monkeypatch.setattr(_EnvVarClient, "resolve", naming)


def applying_no_files(step: Callable[..., object]) -> Callable[..., AppliedComponent]:
    """A stand-in for ``create_agent_on_vm`` that runs ``step`` and reports no declared file applied."""

    def run(*args: object, **kwargs: object) -> AppliedComponent:
        step(*args, **kwargs)
        return AppliedComponent.nothing()

    return run


def no_files(component: FilesComponent) -> PreparedFiles:
    """A component's prepared files with nothing declared."""
    return PreparedFiles(FilesPlan(component, {}), {})


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class ModeledGuest:
    """Path states as root observes them, keyed by guest path, with the names ``observe`` resolves.

    A file state is ``{"kind": "file", "data", "mode", "uid", "gid",
    "identity"}``; any other is ``{"kind": <kind>}``. ``reaches`` lists the
    forbidden places a path's way reaches by identity. ``primary_groups`` is
    each account's primary gid, which ``observe`` resolves when no group is
    named. ``failures`` maps an operation and path to the exit status its request ends with, nothing
    changed. ``git`` answers the workspace's ignore check.
    """

    states: dict[str, dict[str, Any]] = field(default_factory=dict)
    reaches: dict[str, list[str]] = field(default_factory=dict)
    users: dict[str, int] = field(default_factory=lambda: {"root": ROOT_UID, "admin": ADMIN_UID, "agt-a1": 1001})
    groups: dict[str, int] = field(default_factory=lambda: {"root": 0, "ws-team": WORKSPACE_GID})
    primary_groups: dict[str, int] = field(default_factory=lambda: {"root": 0, "admin": ADMIN_UID, "agt-a1": 1001})
    failures: dict[tuple[str, str], int] = field(default_factory=dict)
    git: Result | BaseException = field(default_factory=lambda: Result(Completed(1)))
    calls: list[Call] = field(default_factory=list)
    _inodes: itertools.count[int] = field(default_factory=lambda: itertools.count(100))

    def file(self, path: str, data: bytes, *, mode: int, uid: int = ROOT_UID, gid: int = 0) -> tuple[int, int, int]:
        """Place a regular file at ``path`` and return its identity."""
        identity = (2049, next(self._inodes), 1_000_000 + len(self.calls))
        self.states[path] = {"kind": "file", "data": data, "mode": mode, "uid": uid, "gid": gid, "identity": identity}
        return identity

    def files(self, identity: Admin | Agent | None = None) -> Files:
        """``Files`` as ``identity`` (the admin by default) over this guest, sharing its call list."""
        access = RecordingVMAccess(self.calls, identity or Admin())
        access.answer = self.answer
        return access.files()

    def operations(self, *names: str) -> list[tuple[str, dict[str, Any]]]:
        """Each file program request with one of ``names``, as its operation and its full parameters, in order."""
        found = []
        for call in self.calls:
            request = call.request
            if isinstance(request, PythonProgram) and request.args[0] in names:
                found.append((request.args[0], request_parameters(request)[0]))
        return found

    def answer(self, call: Call) -> Result | BaseException | None:
        request = call.request
        if isinstance(request, Command) and request.argv[0] == "git":
            return self.git
        if not isinstance(request, PythonProgram) or request.source != file_client.program_source():
            return None
        operation = request.args[0]
        params, data = request_parameters(request)
        if operation == "observe":
            return self._observe(params)
        status = self.failures.get((operation, params["path"]))
        if status is not None:
            return Result(Completed(status))
        if operation == "write_if":
            return self._write_if(params, data, elevated=request.elevated, as_admin=isinstance(call.identity, Admin))
        if operation == "remove_if":
            return self._remove_if(params)
        if operation == "read":
            current = self.states.get(params["path"])
            if current is None:
                return Result(Completed(file_program.EXIT_ABSENT))
            return Result(Completed(0), current["data"])
        raise AssertionError(f"the files step does not send {operation}")

    def _observe(self, params: dict[str, Any]) -> Result:
        forbidden = params["forbidden"]
        reply = {
            "uid": self.users.get(params["owner"]) if params["owner"] is not None else None,
            "gid": (
                self.groups.get(params["group"])
                if params["group"] is not None
                else self.primary_groups.get(params["owner"])
                if params["owner"] in self.users
                else None
            ),
            "paths": [self._state(path, forbidden) for path in params["paths"]],
        }
        return Result(Completed(0), json.dumps(reply).encode() + b"\n")

    def _state(self, path: str, forbidden: list[str]) -> dict[str, Any]:
        state = dict(self.states.get(path, {"kind": "absent"}))
        if state["kind"] == "file":
            state["digest"] = digest(state.pop("data"))
            state["identity"] = list(state["identity"])
        state["reaches"] = [forbidden.index(place) for place in self.reaches.get(path, ()) if place in forbidden]
        return state

    def _write_if(self, params: dict[str, Any], data: bytes, *, elevated: bool, as_admin: bool) -> Result:
        path = params["path"]
        current = self.states.get(path)
        observed = digest(current["data"]) if current is not None and current["kind"] == "file" else None
        if observed != params["expected"]:
            return Result(Completed(2))
        uid = ROOT_UID if elevated else (ADMIN_UID if as_admin else 1001)
        group = params["group"]
        gid = uid if group is None else group if isinstance(group, int) else self.groups[group]
        identity = self.file(path, data, mode=params["mode"], uid=uid, gid=gid)
        return Result(Completed(0), json.dumps(list(identity)).encode() + b"\n")

    def _remove_if(self, params: dict[str, Any]) -> Result:
        current = self.states.get(params["path"])
        if current is None or current["kind"] != "file":
            return Result(Completed(2))
        if params["identity"] is not None:
            holds = list(current["identity"]) == params["identity"]
        else:
            holds = digest(current["data"]) == params["expected"]
        if not holds:
            return Result(Completed(2))
        del self.states[params["path"]]
        return Result(Completed(0))


def request_parameters(request: PythonProgram) -> tuple[dict[str, Any], bytes]:
    """A request's parameters, its sealed ones from stdin's first line merged in, and the data after that line."""
    params: dict[str, Any] = json.loads(request.args[1])
    stdin = request.stdin.data if isinstance(request.stdin, Bytes) else b""
    if not stdin:
        return params, b""
    sealed, _, data = stdin.partition(b"\n")
    return {**params, **json.loads(sealed)}, data
