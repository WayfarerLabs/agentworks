"""Declared files in ``vm create`` and ``vm reinit``: prepared before the lock, refused early, redacted in the log.

The commands run on the real config, registry and resolver; the platform,
Phase A and initialization are fakes, as in
``test_create_reinit_orchestrated.py``, so a test sees what each command hands
initialization. Phase B's own files steps are covered in
``test_phase_b_driver.py``.
"""

from __future__ import annotations

import contextlib
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.capabilities.vm_platform import ProvisionResult
from agentworks.capabilities.vm_platform.lima import LimaPlatform
from agentworks.db import ProvisioningStatus
from agentworks.debian import DebianRelease
from agentworks.errors import ConfigError, SecretUnavailableError
from agentworks.execution.results import Completed, Result
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from agentworks.vms import manager as vm_manager
from tests.conftest import (
    ManifestDoc,
    fake_installed_programs,
    isolate_home,
    pin_wsl2_unsupported,
    seed_vm_trust,
)
from tests.declared_files._apply_support import name_selected_identifiers
from tests.orchestrated_fixtures import write_operator_config

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.declared_files.prepare import PreparedFiles
    from tests.vm_access_support import AccessRecorder

SECRET = "tool-secret-value"
VM_TEMPLATE = ManifestDoc(
    "vm-template",
    "default",
    {"files": {"/etc/tool/token": {"secret": "tool-token"}, "/etc/tool/config": {"text": "on\n"}}},
)
ADMIN_TEMPLATE = ManifestDoc("admin-template", "default", {"files": {".config/tool/settings": {"text": "x\n"}}})


@pytest.fixture
def make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Config]:
    isolate_home(monkeypatch, tmp_path / "home")
    monkeypatch.setenv("AW_SECRET_TAILSCALE_AUTH_KEY", "tskey-test")
    monkeypatch.setenv("AW_SECRET_TOOL_TOKEN", SECRET)
    fake_installed_programs(monkeypatch, lambda name: f"/usr/bin/{name}")
    pin_wsl2_unsupported(monkeypatch)
    monkeypatch.setattr(vm_manager, "verify_tailscale_available", lambda: None)

    def _make(*manifests: ManifestDoc) -> Config:
        return write_operator_config(tmp_path, manifests=manifests)

    return _make


@pytest.fixture
def logged_redactions(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """The redactions of each operation log a command opens."""
    logged: list[tuple[str, ...]] = []

    class _Log:
        display_path = "vm.log"
        has_warnings = False
        warnings: list[str] = []

        def __init__(self, vm_name: str, stem: str, *, redactions: tuple[str, ...] = (), path: None = None) -> None:
            logged.append(redactions)

        def step(self, name: str) -> None:
            pass

        def record(self, request: object, result: object) -> None:
            pass

        def close(self) -> None:
            pass

    monkeypatch.setattr("agentworks.execution.oplog.OperationLogFile", _Log)
    return logged


def _initialized(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The keyword arguments of each initialization the command runs, which runs nothing."""
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(vm_manager, "run_initialization", lambda *args, **kwargs: calls.append(kwargs))
    return calls


def _create(db: Database, config: Config, monkeypatch: pytest.MonkeyPatch, **options: str) -> None:
    def phase_a(db_: Database, config_: object, vm_name: str, *args: object, **kwargs: object) -> tuple[object, ...]:
        db_.update_vm_provisioning_status(vm_name, ProvisioningStatus.COMPLETE)
        return SimpleNamespace(), "/home/agentworks", cast("DebianRelease", kwargs["expected_release"])

    provisioned = ProvisionResult(tailnet_address="100.64.0.7")
    monkeypatch.setattr(LimaPlatform, "create", lambda self, request, ctx: provisioned)
    monkeypatch.setattr(vm_manager, "bootstrap_vm", phase_a)
    vm_manager.create_vm(db, config, name="box", interaction=TtyInteractionPolicy.REFUSE, **options)


def _seed_reinit(db: Database, monkeypatch: pytest.MonkeyPatch, recorder: AccessRecorder) -> None:
    """A provisioned VM ``box`` whose base checks pass, reached through a gate that holds it active."""

    @contextlib.contextmanager
    def hold(self: LimaPlatform, vm: object, *, config: object | None = None):  # noqa: ANN202
        yield

    db.insert_vm("box", site="lima-local", hostname="box")
    db.update_vm_tailscale("box", "100.64.0.9")
    db.update_vm_provisioning_status("box", ProvisioningStatus.COMPLETE)
    seed_vm_trust("box")
    monkeypatch.setattr(vm_manager, "_is_tailscale_reachable", lambda host: True)
    monkeypatch.setattr(LimaPlatform, "vm_active", hold)
    _pass_base_checks(recorder)


def _pass_base_checks(recorder: AccessRecorder) -> None:
    """Answer the next reinit's base checks of ``box``: the release, the script, then the sudo check."""
    recorder.access(vm_name="box").run_outcomes = [
        Result(Completed(0), b'ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n'),
        Result(Completed(0), b"AGW-CHECK-END\n"),
        Result(Completed(0), b"0\n"),
    ]


def _contents(call: dict[str, Any], component: str) -> dict[str, bytes]:
    prepared = cast("PreparedFiles", call[f"declared_{component}_files"])
    return prepared.contents(call["setup_values"])


@pytest.mark.parametrize("command", ["create", "reinit"])
def test_each_component_s_files_reach_initialization_with_their_secrets_redacted_in_the_log(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    logged_redactions: list[tuple[str, ...]],
    vm_access_recorder: AccessRecorder,
    command: str,
) -> None:
    config = make_config(
        VM_TEMPLATE,
        ManifestDoc(
            "admin-template",
            "default",
            {"files": {".config/tool/settings": {"text": "x\n"}, ".config/tool/token": {"secret": "tool-token"}}},
        ),
    )
    name_selected_identifiers(monkeypatch, {"tool-token": "tool--20261211"})
    initialized = _initialized(monkeypatch)

    if command == "create":
        _create(db, config, monkeypatch)
    else:
        _seed_reinit(db, monkeypatch, vm_access_recorder)
        vm_manager.reinit_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    [call] = initialized
    assert _contents(call, "vm") == {"/etc/tool/token": SECRET.encode(), "/etc/tool/config": b"on\n"}
    assert _contents(call, "admin") == {".config/tool/settings": b"x\n", ".config/tool/token": SECRET.encode()}
    assert call["declared_vm_files"].selected_identifiers == {"tool-token": "tool--20261211"}
    assert call["declared_admin_files"].selected_identifiers == {"tool-token": "tool--20261211"}
    [redactions] = logged_redactions
    assert SECRET in redactions


def test_reinit_refuses_an_unresolvable_file_secret_before_it_reaches_the_vm(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    monkeypatch.delenv("AW_SECRET_TOOL_TOKEN")
    config = make_config(VM_TEMPLATE)
    _seed_reinit(db, monkeypatch, vm_access_recorder)
    initialized = _initialized(monkeypatch)

    with pytest.raises(SecretUnavailableError):
        vm_manager.reinit_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    assert initialized == []
    assert vm_access_recorder.requests("run") == []


@pytest.mark.parametrize(
    ("template", "options"),
    [
        (VM_TEMPLATE, {"spec": '{"files": {"/etc/tool/config/extra": {"text": "y\\n"}}}'}),
        (ADMIN_TEMPLATE, {"admin_spec": '{"files": {".config/tool": {"text": "y\\n"}}}'}),
    ],
    ids=["vm", "admin"],
)
def test_create_refuses_nesting_files_before_it_prompts_resolves_or_reaches_a_vm(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
    template: ManifestDoc,
    options: dict[str, str],
) -> None:
    config = make_config(template)
    monkeypatch.setattr(vm_manager, "_resolve_system_slug", lambda db: pytest.fail("the system slug was prompted"))
    monkeypatch.setattr(Resolver, "resolve", lambda self: pytest.fail("a secret was resolved"))
    monkeypatch.setattr(LimaPlatform, "create", lambda *args, **kwargs: pytest.fail("the platform was reached"))

    with pytest.raises(ConfigError):
        _create(db, config, monkeypatch, **options)

    assert db.get_vm("box") is None
    assert vm_access_recorder.operations == []


def test_reinit_takes_the_same_lock_with_files_declared(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    from agentworks.vms.nodes import LiveVMNode

    requests: list[object] = []
    locked = LiveVMNode.locked

    def record(self: LiveVMNode, request: object) -> contextlib.AbstractContextManager[object]:
        requests.append(request)
        return locked(self, request)  # type: ignore[arg-type]

    monkeypatch.setattr(LiveVMNode, "locked", record)
    _initialized(monkeypatch)
    _seed_reinit(db, monkeypatch, vm_access_recorder)
    for config in (make_config(), make_config(VM_TEMPLATE, ADMIN_TEMPLATE)):
        _pass_base_checks(vm_access_recorder)
        vm_manager.reinit_vm(db, config, "box", interaction=TtyInteractionPolicy.REFUSE)

    # Each reinit takes its gate's set, then the VM's exclusive.
    assert len(requests) == 4
    assert requests[2:] == requests[:2]
