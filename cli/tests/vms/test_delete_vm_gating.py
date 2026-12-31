"""VM deletion keeps the existing binding-failure local retirement path.

The real registry/resolver boundary runs against fake provider operations.
Selected corrupt-name tests prebind before injecting their invalid inventory so
local artifact cleanup remains exercised independently of boundary validation.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest

from agentworks.db import DesiredRuntimeState as Target
from agentworks.db import VMStatus
from agentworks.errors import AuthorizationError, ConfigError, StateError, UserAbort
from agentworks.execution import trust
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.vms import manager as vm_manager
from tests._azure_platform_support import _RESOURCE_ID, _authorization_denied, _install_fakes
from tests.conftest import ManifestDoc, requires_symlinks, seed_vm_trust
from tests.orchestrated_fixtures import write_operator_config

if TYPE_CHECKING:
    from collections.abc import Iterator

    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from tests.conftest import CapturedOutput


@pytest.fixture(autouse=True)
def _no_ssh_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: None)


def _seed(db: Database, *, site: str = "proxmox", target: Target = Target.STOPPED) -> None:
    """A VM with a tailnet address; stopped intent by default (delete never gates on it; hold tests pass `target`)."""
    db.insert_vm("dvm", site=site, hostname="dvm")
    db.update_vm_tailscale("dvm", "100.64.0.3")
    db.set_vm_desired_runtime_state(
        "dvm", target, expected_vm_uuid=next(vm.vm_uuid for vm in db.list_vms() if vm.name == "dvm")
    )


def _fake_backend(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """Fake the platform's backend ops with call counters; the delete
    choreography above them runs for real."""
    counts = {"status": 0, "delete": 0}

    # Core deletion must not request power observations or activate the guest.
    def _status(self: ProxmoxPlatform, row: VMRow, ctx: object) -> VMStatus:
        counts["status"] += 1
        return VMStatus.STOPPED

    def _delete(self: ProxmoxPlatform, row: VMRow, ctx: object) -> None:
        counts["delete"] += 1

    monkeypatch.setattr(ProxmoxPlatform, "status", _status)
    monkeypatch.setattr(ProxmoxPlatform, "delete", _delete)
    return counts


def _finish_hints(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """Record whether each how-to-finish hint was built for a VM already logged out (so with the rekey aside)."""
    from agentworks.vms.manager import power

    recorded: list[bool] = []
    build = power._finish_delete_hint

    def record(vm: VMRow, *, fix: str, logged_out: bool) -> str:
        recorded.append(logged_out)
        return build(vm, fix=fix, logged_out=logged_out)

    monkeypatch.setattr(power, "_finish_delete_hint", record)
    return recorded


def _not_logged_out_warnings(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record the VM each not-logged-out warning names."""
    from agentworks.vms.manager import power

    named: list[str] = []
    warn = power._warn_not_logged_out

    def record(vm: VMRow, reason: str) -> None:
        named.append(vm.name)
        warn(vm, reason)

    monkeypatch.setattr(power, "_warn_not_logged_out", record)
    return named


def test_non_enum_policy_deletes_nothing(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid caller policy is refused before resolution or provider mutation."""
    _seed(db)
    counts = _fake_backend(monkeypatch)
    synced: list[object] = []
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *a, **k: synced.append(a))

    with pytest.raises(StateError):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction="refuse")  # type: ignore[arg-type]

    assert db.get_vm("dvm") is not None
    assert synced == []
    assert counts["delete"] == 0
    assert resolve_counter == []


def test_delete_never_gates(
    db: Database,
    make_config,  # noqa: ANN001
    resolve_counter: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """An operator-stopped VM deletes cleanly: no gate, no StateError,
    no status probe, no start. The union still resolves, exactly once,
    at the boundary (the site's config secret feeds the backend
    delete): the delete-shaped mirror of the gate-prompt parity carry,
    whose gate burst is exactly absent."""
    _seed(db)
    counts = _fake_backend(monkeypatch)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *a, **k: None)
    monkeypatch.setattr(
        "agentworks.vms.manager.boundary.require_vm_ssh_boundary",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("delete requested SSH proof")),
    )

    vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert counts["status"] == 0
    assert counts["delete"] == 1
    assert resolve_counter == [["proxmox-token"]]
    assert db.get_vm("dvm") is None


def test_whole_vm_delete_logs_out_then_deletes_without_tearing_down_sessions(
    db: Database, make_config, monkeypatch, tmp_path
):
    from agentworks.db import SessionMode
    from agentworks.sessions import manager as session_manager

    config = make_config(f'\n[paths]\nvscode_workspaces = "{(tmp_path / "vscode").as_posix()}"\n')
    _seed(db)
    db.insert_agent("agent", "dvm", "agt-agent")
    db.insert_workspace("ws1", "/srv/ws1", "dvm", "ws-ws1")
    db.insert_session("s1", "ws1", "default", SessionMode.ADMIN)
    counts = _fake_backend(monkeypatch)
    guest_calls = []
    events: list[str] = []

    def unexpected(*args, **kwargs):
        guest_calls.append(args)
        raise AssertionError("VM deletion must not tear down workloads over SSH")

    def logout(*args, **kwargs):
        events.append("logout")

    real_delete = ProxmoxPlatform.delete

    def delete(self, row, ctx):
        events.append("delete")
        real_delete(self, row, ctx)

    monkeypatch.setattr(vm_manager, "_tailscale_logout", logout)
    monkeypatch.setattr(ProxmoxPlatform, "delete", delete)
    monkeypatch.setattr(session_manager, "ensure_pids_batch", unexpected)
    monkeypatch.setattr(session_manager, "_teardown_session", unexpected)
    monkeypatch.setattr("agentworks.execution.vm_access", unexpected)

    vm_manager.delete_vm(db, config, "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert guest_calls == []
    assert events == ["logout", "delete"]
    assert counts["delete"] == 1
    assert db.get_vm("dvm") is None
    assert db.get_agent("agent") is None
    assert db.get_workspace("ws1") is None
    assert db.get_session("s1") is None


def _bind_before_corrupt_inventory(db: Database, config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.vms.manager.boundary import _live_vm_boundary

    vm = db.get_vm("dvm")
    assert vm is not None
    bound = _live_vm_boundary(db, config, vm, interaction=TtyInteractionPolicy.REFUSE)
    monkeypatch.setattr("agentworks.vms.manager.power._live_vm_boundary", lambda *args, **kwargs: bound)


def test_delete_leaves_the_vms_logs_beside_its_own(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    from agentworks.execution import oplog

    monkeypatch.setattr(oplog, "LOG_DIR", tmp_path / "logs")
    _seed(db)
    created = oplog.OperationLogFile("dvm", "vm-create")
    created.close()
    _fake_backend(monkeypatch)

    vm_manager.delete_vm(db, make_config(), "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert oplog.vm_logs("dvm", stem="vm-create") == [created.path]
    assert len(oplog.vm_logs("dvm", stem="vm-delete")) == 1


@pytest.mark.parametrize("force", [False, True])
def test_a_failed_backend_delete_is_in_the_delete_log_without_its_secrets(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
    force: bool,
) -> None:
    """The log holds the failure whether it stops the delete or ``--force`` carries on past it."""
    from agentworks.errors import ExternalError
    from agentworks.execution import oplog
    from agentworks.secrets.redaction import remember_resolved, remembering_resolved_secrets

    monkeypatch.setattr(oplog, "LOG_DIR", tmp_path / "logs")
    _seed(db)
    _fake_backend(monkeypatch)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *a, **k: None)

    def refuse(self: ProxmoxPlatform, row: VMRow, ctx: object) -> None:
        raise ExternalError("backend refused hunter2-token")

    monkeypatch.setattr(ProxmoxPlatform, "delete", refuse)

    outcome = contextlib.nullcontext() if force else pytest.raises(ExternalError)
    with remembering_resolved_secrets(), outcome:
        remember_resolved("hunter2-token")
        vm_manager.delete_vm(db, make_config(), "dvm", force=force, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    [kept] = oplog.vm_logs("dvm")
    text = kept.read_text(encoding="utf-8")
    assert "ExternalError" in text
    assert "hunter2-token" not in text


def test_a_failed_vm_still_names_its_create_log_after_a_failed_delete(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.db import ProvisioningStatus
    from agentworks.execution import oplog

    monkeypatch.setattr(oplog, "LOG_DIR", tmp_path / "logs")
    _seed(db)
    db.update_vm_provisioning_status("dvm", ProvisioningStatus.FAILED)
    oplog.LOG_DIR.mkdir()
    created = oplog.LOG_DIR / "dvm-20260101T090000Z-vm-create.log"
    created.write_text("")
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *a, **k: None)
    _failing_backend_delete(monkeypatch, _fake_backend(monkeypatch))
    with pytest.raises(AuthorizationError):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert oplog.vm_logs("dvm")[0] != created

    vm = db.get_vm("dvm")
    assert vm is not None
    with pytest.raises(StateError) as refused:
        vm_manager._guard_incomplete_vm(vm)
    assert created.name in str(refused.value)


def test_delete_removes_only_its_workspace_artifacts(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    db.insert_workspace("first", "/srv/first", "dvm", "ws-first")
    db.insert_workspace("legacy--name", "/srv/legacy", "dvm", "ws-legacy")
    db.insert_workspace("missing", "/srv/missing", "dvm", "ws-missing")
    db.insert_vm("other", site="proxmox", hostname="other")
    db.insert_workspace("untouched", "/srv/untouched", "other", "ws-untouched")
    vscode_dir = tmp_path / "vscode"
    vscode_dir.mkdir()
    target_artifact = vscode_dir / "first.code-workspace"
    target_artifact.write_text("target")
    legacy_artifact = vscode_dir / "legacy--name.code-workspace"
    legacy_artifact.write_text("legacy")
    other_artifact = vscode_dir / "untouched.code-workspace"
    other_artifact.write_text("other")
    config = make_config(f'\n[paths]\nvscode_workspaces = "{vscode_dir.as_posix()}"\n')
    _fake_backend(monkeypatch)

    vm_manager.delete_vm(db, config, "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert not target_artifact.exists()
    assert not legacy_artifact.exists()
    assert other_artifact.read_text() == "other"
    assert db.get_vm("dvm") is None
    assert db.get_workspace("untouched") is not None


def test_delete_skips_workspace_artifacts_outside_the_managed_directory(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    # A direct DB insert models legacy or corrupt persisted state that bypassed
    # the workspace manager's write-time name validation.
    vscode_dir = tmp_path / "vscode"
    vscode_dir.mkdir()
    sentinel = tmp_path / "sentinel.code-workspace"
    sentinel.write_text("outside")
    config = make_config(f'\n[paths]\nvscode_workspaces = "{vscode_dir.as_posix()}"\n')
    _fake_backend(monkeypatch)
    _bind_before_corrupt_inventory(db, config, monkeypatch)
    db.insert_workspace("../sentinel", "/srv/corrupt", "dvm", "ws-corrupt")

    vm_manager.delete_vm(db, config, "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert sentinel.read_text() == "outside"
    assert captured_output.warnings
    assert db.get_vm("dvm") is None


@requires_symlinks
def test_delete_unlinks_an_in_directory_symlink_without_touching_its_referent(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    db.insert_workspace("linked", "/srv/linked", "dvm", "ws-linked")
    vscode_dir = tmp_path / "vscode"
    vscode_dir.mkdir()
    referent = tmp_path / "outside.code-workspace"
    referent.write_text("outside")
    artifact = vscode_dir / "linked.code-workspace"
    artifact.symlink_to(referent)
    config = make_config(f'\n[paths]\nvscode_workspaces = "{vscode_dir.as_posix()}"\n')
    _fake_backend(monkeypatch)

    vm_manager.delete_vm(db, config, "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert not artifact.is_symlink()
    assert referent.read_text() == "outside"
    assert db.get_vm("dvm") is None


@requires_symlinks
def test_delete_skips_a_trailing_separator_through_a_directory_symlink(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    vscode_dir = tmp_path / "vscode"
    vscode_dir.mkdir()
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside_artifact = outside_dir / ".code-workspace"
    outside_artifact.write_text("outside")
    directory_link = vscode_dir / "link"
    directory_link.symlink_to(outside_dir, target_is_directory=True)
    config = make_config(f'\n[paths]\nvscode_workspaces = "{vscode_dir.as_posix()}"\n')
    _fake_backend(monkeypatch)
    _bind_before_corrupt_inventory(db, config, monkeypatch)
    db.insert_workspace("link/", "/srv/corrupt", "dvm", "ws-corrupt")

    vm_manager.delete_vm(db, config, "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert outside_artifact.read_text() == "outside"
    assert directory_link.is_symlink()
    assert db.get_vm("dvm") is None
    assert captured_output.warnings


@pytest.mark.parametrize(
    "stored_name_template",
    [
        pytest.param("../vscode/untouched", id="reentry"),
        pytest.param("{vscode_dir}/untouched", id="absolute"),
        pytest.param("./untouched", id="dot-prefix"),
        pytest.param("Untouched", id="case-fold"),
    ],
)
def test_delete_skips_a_name_alias_targeting_another_vm_artifact(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
    stored_name_template: str,
) -> None:
    _seed(db)
    vscode_dir = tmp_path / "vscode"
    vscode_dir.mkdir()
    stored_name = stored_name_template.format(vscode_dir=vscode_dir)
    db.insert_vm("other", site="proxmox", hostname="other")
    db.insert_workspace("untouched", "/srv/untouched", "other", "ws-untouched")
    other_artifact = vscode_dir / "untouched.code-workspace"
    other_artifact.write_text("other")
    config = make_config(f'\n[paths]\nvscode_workspaces = "{vscode_dir.as_posix()}"\n')
    _fake_backend(monkeypatch)
    _bind_before_corrupt_inventory(db, config, monkeypatch)
    db.insert_workspace(stored_name, "/srv/corrupt", "dvm", "ws-corrupt")
    # This is inert for lowercase cases and models a case-insensitive host for
    # the uppercase case deterministically on Linux CI.
    real_unlink = Path.unlink

    def _case_insensitive_unlink(path: Path, *, missing_ok: bool = False) -> None:
        real_unlink(path.with_name(path.name.casefold()), missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", _case_insensitive_unlink)

    vm_manager.delete_vm(db, config, "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert other_artifact.read_text() == "other"
    assert db.get_workspace("untouched") is not None
    assert db.get_vm("dvm") is None
    assert captured_output.warnings


def test_stranded_site_warns_and_removes_local_row_and_children(
    db: Database, make_config, resolve_counter, captured_output: CapturedOutput, tmp_path: Path
):
    config = make_config(f'\n[paths]\nvscode_workspaces = "{(tmp_path / "vscode").as_posix()}"\n')
    _seed(db, site="gone")
    db.insert_workspace("kept", "/srv/kept", "dvm", "ws-kept")
    config.paths.vscode_workspaces.mkdir()
    artifact = config.paths.vscode_workspaces / "kept.code-workspace"
    artifact.write_text("fixture generated workspace")

    vm_manager.delete_vm(db, config, "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert db.get_workspace("kept") is None
    assert not artifact.exists()
    assert resolve_counter == []
    assert captured_output.warnings


def _failing_backend_delete(monkeypatch: pytest.MonkeyPatch, counts: dict[str, int]) -> AuthorizationError:
    """Make the platform's backend delete raise the typed error azure's
    #329 verification gate raises (the backend VM survived the teardown
    attempt), returning the instance so tests can assert identity."""
    error = AuthorizationError("Azure refused to delete VM 'dvm'")

    def _refused(self: ProxmoxPlatform, row: VMRow, ctx: object) -> None:
        counts["delete"] += 1
        raise error

    monkeypatch.setattr(ProxmoxPlatform, "delete", _refused)
    return error


def test_a_vm_replaced_before_the_lock_is_refused(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A VM deleted and recreated under the same name before the lock is not the VM delete confirmed."""
    from agentworks import native_locks as locking

    _seed(db)
    counts = _fake_backend(monkeypatch)
    real_lock = locking.native_locks
    replacements = []

    @contextlib.contextmanager
    def lock_after_a_replacement(*args: object, **kwargs: object) -> Iterator[object]:
        db.delete_vm("dvm")
        _seed(db)
        replacements.append(db.get_vm("dvm"))
        with real_lock(*args, **kwargs) as held:  # type: ignore[arg-type]
            yield held

    monkeypatch.setattr(locking, "native_locks", lock_after_a_replacement)

    with pytest.raises(StateError) as raised:
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert raised.value.entity_name == "dvm"
    assert counts == {"status": 0, "delete": 0}
    assert db.get_vm("dvm") == replacements[0]


def test_backend_delete_failure_keeps_the_row(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """#329: without --force the backend delete is the one step delete_vm
    must NOT treat as best-effort. A platform delete that raises (it could
    not remove the backend VM) aborts the command and keeps the row, so the
    operator can fix the cause and retry; dropping it would orphan the
    surviving VM with nothing left to target it."""
    _seed(db)
    counts = _fake_backend(monkeypatch)
    error = _failing_backend_delete(monkeypatch, counts)
    hints = _finish_hints(monkeypatch)

    with pytest.raises(AuthorizationError) as exc:
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert exc.value is error
    assert counts["delete"] == 1
    assert db.get_vm("dvm") is not None
    assert "agw vm delete dvm --force" in (exc.value.hint or "")
    assert hints == [False]  # the node was not logged out (the fake reports it stopped)


def test_force_removes_the_row_past_a_backend_delete_failure(
    db: Database,
    tmp_path: Path,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """Whoever forces a delete wants the VM gone: the children and the row go, and the backend is named."""
    _seed(db)
    db.update_vm_platform_metadata("dvm", {"vmid": "100", "node": "pve1"})
    seed_vm_trust("dvm")
    db.insert_workspace("kept", "/srv/kept", "dvm", "ws-kept")
    counts = _fake_backend(monkeypatch)
    _failing_backend_delete(monkeypatch, counts)

    vm_manager.delete_vm(db, make_config(), "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert counts["delete"] == 1
    assert db.get_vm("dvm") is None
    assert db.get_workspace("kept") is None
    assert not trust.has_record("dvm")
    assert any("'100'" in warning for warning in captured_output.warnings)


def test_user_abort_at_boundary_prompt_aborts_the_delete(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """Ctrl-C at the boundary's secret prompt (inside the one resolve
    pass) aborts the whole delete rather than orphaning the backend VM
    behind a warn."""
    _seed(db)
    _fake_backend(monkeypatch)

    def _abort(*a: object, **k: object) -> None:
        raise UserAbort("cancelled at prompt")

    monkeypatch.setattr("agentworks.secrets.resolve.resolve_batch", _abort)

    with pytest.raises(UserAbort):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is not None


def test_user_abort_during_backend_delete_retains_the_row(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """A backend abort retains the row rather than turning into local cleanup."""
    _seed(db)
    config = make_config()
    counts = _fake_backend(monkeypatch)

    def _aborting_delete(self: ProxmoxPlatform, row: VMRow, ctx: object) -> None:
        counts["delete"] += 1
        raise UserAbort("cancelled mid-op")

    monkeypatch.setattr(ProxmoxPlatform, "delete", _aborting_delete)

    with pytest.raises(UserAbort):
        vm_manager.delete_vm(db, config, "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert counts["delete"] == 1
    assert db.get_vm("dvm") is not None


def test_azure_rbac_delete_failure_keeps_the_row_end_to_end(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """The #329 seam composed end to end for azure: the RBAC-refused
    backend delete surfaces through the platform's REAL verification
    gate (``verify_vm_deleted``) and the real manager delete path as
    the typed ``AuthorizationError``, aborting the command with the
    row kept. Real config (azure plugin enabled, its ``[azure]`` site
    section), registry, resolver, and boundary; only the Azure SDK is
    faked. The suites above fake ``platform.delete`` wholesale and
    ``test_azure_delete_verify.py`` stops at the platform, so this is
    the one pin proving the two halves meet."""
    config = write_operator_config(
        tmp_path,
        '[plugins]\nsystem = ["azure"]\n',
        manifests=[
            ManifestDoc(
                "vm-site",
                "azure",
                {
                    "platform": {
                        "name": "azure-vm",
                        "subscription_id": "sub-A",
                        "resource_group": "rg1",
                        "region": "eastus",
                        "auth": {"mode": "ambient"},
                    }
                },
            )
        ],
    )
    # Provider deletion needs no guest execution target.
    db.insert_vm("vm1", site="azure", hostname="vm1")
    db.update_vm_platform_metadata("vm1", {"resource_id": _RESOURCE_ID})
    fakes = _install_fakes(monkeypatch)  # the probe serves the VM back: it survived
    fakes.compute.virtual_machines.delete_error = _authorization_denied()

    with pytest.raises(AuthorizationError) as exc:
        vm_manager.delete_vm(db, config, "vm1", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert "AuthorizationFailed" in str(exc.value)
    assert exc.value.hint is not None
    assert "Contributor" in exc.value.hint
    assert db.get_vm("vm1") is not None


# -- A row a killed create left, with no platform metadata ---------------------
# The platform refuses it like any delete it cannot complete, and --force removes the row.


def _proxmox_status_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fake only the status read: the REAL ``ProxmoxPlatform.delete`` refuses a row with no VMID before any API call."""
    monkeypatch.setattr(ProxmoxPlatform, "status", lambda self, row, ctx: VMStatus.STOPPED)


def test_a_row_with_no_platform_metadata_is_refused_without_force(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """A create killed before its platform returned leaves a pending row with no metadata; delete names --force."""
    _seed(db)
    seed_vm_trust("dvm")
    _proxmox_status_only(monkeypatch)

    with pytest.raises(StateError) as caught:
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert "--force" in (caught.value.hint or "")
    assert db.get_vm("dvm") is not None
    assert trust.has_record("dvm")


def test_force_removes_a_row_with_no_platform_metadata_and_warns_its_backend_may_remain(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    seed_vm_trust("dvm")
    _proxmox_status_only(monkeypatch)

    vm_manager.delete_vm(db, make_config(), "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert not trust.has_record("dvm")
    warned = "\n".join(captured_output.warnings)
    assert "'dvm'" in warned
    assert "vm-site 'proxmox'" in warned


def test_force_removes_an_azure_row_with_no_resource_id_without_claiming_its_resources(
    db: Database,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    """Azure used to drop such a row as deleted; now it refuses, and --force removes the row touching nothing."""
    config = write_operator_config(
        tmp_path,
        '[plugins]\nsystem = ["azure"]\n',
        manifests=[
            ManifestDoc(
                "vm-site",
                "azure",
                {
                    "platform": {
                        "name": "azure-vm",
                        "subscription_id": "sub-A",
                        "resource_group": "rg1",
                        "region": "eastus",
                        "auth": {"mode": "ambient"},
                    }
                },
            )
        ],
    )
    db.insert_vm("vm1", site="azure", hostname="vm1")
    fakes = _install_fakes(monkeypatch)

    with pytest.raises(StateError):
        vm_manager.delete_vm(db, config, "vm1", yes=True, interaction=TtyInteractionPolicy.REFUSE)
    assert db.get_vm("vm1") is not None

    vm_manager.delete_vm(db, config, "vm1", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("vm1") is None
    assert fakes.events == []
    assert captured_output.warnings


def test_force_still_requires_confirmation(
    db: Database, make_config, resolve_counter, monkeypatch, captured_output: CapturedOutput
):
    _seed(db)
    db.insert_agent("only-agent", "dvm", "agt-only-agent")
    counts = _fake_backend(monkeypatch)
    captured_output.confirm_response = False

    with pytest.raises(UserAbort):
        vm_manager.delete_vm(db, make_config(), "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is not None
    assert db.get_agent("only-agent") is not None
    assert counts["delete"] == 0
    assert resolve_counter == []


def test_agent_without_workspace_still_requires_cascade_opt_in(db: Database, make_config, monkeypatch):
    _seed(db)
    db.insert_agent("only-agent", "dvm", "agt-only-agent")
    counts = _fake_backend(monkeypatch)

    with pytest.raises(StateError):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is not None
    assert db.get_agent("only-agent") is not None
    assert counts["delete"] == 0


def test_a_delete_refused_after_the_logout_keeps_the_row_and_says_how_to_finish(db: Database, make_config, monkeypatch):
    _seed(db, target=Target.ON_DEMAND)
    counts = _fake_backend(monkeypatch)
    failure = _failing_backend_delete(monkeypatch, counts)
    calls = []
    monkeypatch.setattr(
        ProxmoxPlatform, "vm_active", lambda self, row, *, config=None: calls.append("hold") or contextlib.nullcontext()
    )
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *args, **kwargs: calls.append("logout"))
    hints = _finish_hints(monkeypatch)

    with pytest.raises(AuthorizationError) as caught:
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value is failure
    assert calls == ["hold", "logout"]
    assert hints == [True]
    assert db.get_vm("dvm") is not None


def test_a_hold_that_fails_on_release_keeps_the_logouts_own_result(
    db: Database, make_config, monkeypatch, captured_output: CapturedOutput
):
    """The node was logged out, so the delete's warning must not say otherwise, nor drop the rekey aside."""
    _seed(db, target=Target.ON_DEMAND)
    counts = _fake_backend(monkeypatch)
    _failing_backend_delete(monkeypatch, counts)

    released = []

    @contextlib.contextmanager
    def release_fails(self, row, *, config=None):
        yield
        released.append(row.name)
        raise RuntimeError("the distro would not stop")

    monkeypatch.setattr(ProxmoxPlatform, "vm_active", release_fails)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *args, **kwargs: None)
    hints = _finish_hints(monkeypatch)
    warned = _not_logged_out_warnings(monkeypatch)

    with pytest.raises(AuthorizationError):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert released == ["dvm"]
    assert hints == [True]
    assert warned == []


@pytest.mark.parametrize("not_logged_out", [None, "the VM is stopped"])
def test_a_vm_with_stopped_intent_is_logged_out_without_a_hold(
    db: Database, make_config, monkeypatch, captured_output: CapturedOutput, not_logged_out: str | None
):
    """A hold could boot a VM whose intent is stopped, so delete holds nothing; the logout still runs and reports."""
    _seed(db, target=Target.STOPPED)
    _fake_backend(monkeypatch)
    calls = []
    monkeypatch.setattr(
        ProxmoxPlatform, "vm_active", lambda self, row, *, config=None: calls.append("hold") or contextlib.nullcontext()
    )
    monkeypatch.setattr(
        vm_manager, "_tailscale_logout", lambda *args, **kwargs: calls.append("logout") or not_logged_out
    )
    warned = _not_logged_out_warnings(monkeypatch)

    vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert calls == ["logout"]
    assert warned == ([] if not_logged_out is None else ["dvm"])
    assert db.get_vm("dvm") is None


@pytest.mark.parametrize("failure", [ConfigError("site could not bind"), RuntimeError("unexpected boundary failure")])
def test_binding_failure_refuses_without_force_naming_the_backend(
    db: Database, make_config, monkeypatch, failure, captured_output: CapturedOutput
):
    """Material 7 of #866's round two: an unset token is no proof the VM is gone, so the row stays."""
    _seed(db)
    db.update_vm_platform_metadata("dvm", {"vmid": "100", "node": "pve1"})
    seed_vm_trust("dvm")
    counts = _fake_backend(monkeypatch)

    def refuse(*args, **kwargs):
        raise failure

    monkeypatch.setattr("agentworks.vms.manager.power._live_vm_boundary", refuse)
    with pytest.raises(StateError) as caught:
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert caught.value.__cause__ is failure
    assert "'100'" in (caught.value.hint or "")
    assert "--force" in (caught.value.hint or "")
    assert db.get_vm("dvm") is not None
    assert trust.has_record("dvm")
    assert counts["delete"] == 0


@pytest.mark.parametrize("failure", [ConfigError("site could not bind"), RuntimeError("unexpected boundary failure")])
def test_binding_failure_with_force_retires_local_resources_and_says_the_backend_stays(
    db: Database, make_config, monkeypatch, failure, tmp_path, captured_output: CapturedOutput
):
    config = make_config(f'\n[paths]\nvscode_workspaces = "{(tmp_path / "vscode").as_posix()}"\n')
    _seed(db)
    db.insert_workspace("kept", "/srv/kept", "dvm", "ws-kept")
    config.paths.vscode_workspaces.mkdir()
    artifact = config.paths.vscode_workspaces / "kept.code-workspace"
    artifact.write_text("fixture generated workspace")
    counts = _fake_backend(monkeypatch)
    synced = []
    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", lambda *args, **kwargs: synced.append(args))

    def refuse(*args, **kwargs):
        raise failure

    monkeypatch.setattr("agentworks.vms.manager.power._live_vm_boundary", refuse)
    db.update_vm_platform_metadata("dvm", {"vmid": "100", "node": "pve1"})
    vm_manager.delete_vm(db, config, "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert db.get_workspace("kept") is None
    assert not artifact.exists()
    assert counts["delete"] == 0
    assert len(synced) == 1
    assert any("'100'" in warning for warning in captured_output.warnings)


def test_a_delete_refused_after_a_failed_logout_names_no_rekey(db: Database, make_config, monkeypatch):
    _seed(db)
    counts = _fake_backend(monkeypatch)
    _failing_backend_delete(monkeypatch, counts)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *args, **kwargs: "its logout could not be confirmed")
    hints = _finish_hints(monkeypatch)

    with pytest.raises(AuthorizationError):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert hints == [False]


def test_a_forced_delete_past_a_binding_failure_does_not_log_out(
    db: Database, make_config, monkeypatch, captured_output: CapturedOutput
):
    _seed(db)
    monkeypatch.setattr(
        "agentworks.vms.manager.power._live_vm_boundary",
        lambda *args, **kwargs: (_ for _ in ()).throw(ConfigError("site could not bind")),
    )
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *args, **kwargs: pytest.fail("logged out"))
    warned = _not_logged_out_warnings(monkeypatch)

    vm_manager.delete_vm(db, make_config(), "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert warned == ["dvm"]


def test_a_binding_failure_is_logged_even_when_the_forced_delete_then_refuses(
    db: Database, make_config, monkeypatch, tmp_path, captured_output: CapturedOutput
):
    from agentworks.errors import StateConflictError
    from agentworks.execution import oplog

    monkeypatch.setattr(oplog, "LOG_DIR", tmp_path / "logs")
    _seed(db)

    def refuse(*args, **kwargs):
        db.insert_workspace("late", "/srv/late", "dvm", "ws-late")
        raise ConfigError("site could not bind")

    monkeypatch.setattr("agentworks.vms.manager.power._live_vm_boundary", refuse)
    with pytest.raises(StateConflictError):
        vm_manager.delete_vm(db, make_config(), "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    [log] = oplog.vm_logs("dvm")
    text = log.read_text(encoding="utf-8")
    assert "ConfigError" in text
    assert "StateConflictError" in text


def test_a_logged_out_vm_is_not_named_for_removal_from_the_tailnet(
    db: Database, make_config, monkeypatch, captured_output: CapturedOutput
):
    _seed(db)
    _fake_backend(monkeypatch)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *args, **kwargs: None)

    vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert captured_output.warnings == []


# -- The host-key record goes whenever the row goes ---------------------------


def test_delete_removes_the_host_key_record_after_the_backend_delete(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    seed_vm_trust("dvm")
    seed_vm_trust("other")
    counts = _fake_backend(monkeypatch)

    vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert counts["delete"] == 1
    assert db.get_vm("dvm") is None
    assert not trust.has_record("dvm")
    assert trust.has_record("other")


def test_delete_removes_the_host_key_record_when_backend_cleanup_was_skipped(
    db: Database,
    make_config,  # noqa: ANN001
    captured_output: CapturedOutput,
) -> None:
    _seed(db, site="gone")
    seed_vm_trust("dvm")

    vm_manager.delete_vm(db, make_config(), "dvm", force=True, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert not trust.has_record("dvm")


def test_backend_delete_failure_keeps_the_host_key_record(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    seed_vm_trust("dvm")
    counts = _fake_backend(monkeypatch)
    _failing_backend_delete(monkeypatch, counts)

    with pytest.raises(AuthorizationError):
        vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is not None
    assert trust.has_record("dvm")


def test_delete_removes_the_host_key_record_and_only_warns_when_the_ssh_config_rebuild_fails(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    _seed(db)
    seed_vm_trust("dvm")
    _fake_backend(monkeypatch)

    def _boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("read-only home")

    monkeypatch.setattr("agentworks.ssh_config.sync_ssh_config", _boom)

    vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert db.get_vm("dvm") is None
    assert not trust.has_record("dvm")
    assert any("read-only home" in warning for warning in captured_output.warnings)


def test_delete_resolves_its_secrets_with_nothing_locked(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentworks.native_locks import native_locks
    from agentworks.native_locks.rows import vm_exclusive
    from agentworks.secrets.resolver import Resolver

    _seed(db)
    _fake_backend(monkeypatch)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *a, **k: None)
    resolve = Resolver.resolve
    resolved_unlocked: list[bool] = []

    def resolve_checking_the_lock(self: Resolver) -> None:
        with native_locks(db.path, vm_exclusive("dvm")):
            resolved_unlocked.append(True)
        resolve(self)

    monkeypatch.setattr(Resolver, "resolve", resolve_checking_the_lock)

    vm_manager.delete_vm(db, make_config(), "dvm", yes=True, interaction=TtyInteractionPolicy.REFUSE)

    assert resolved_unlocked == [True]
    assert db.get_vm("dvm") is None


def test_a_child_added_after_the_confirmation_refuses_the_delete(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The confirmation counted no children; one created before the lock is not what the operator confirmed."""
    from agentworks.errors import StateConflictError

    _seed(db)
    counts = _fake_backend(monkeypatch)

    def confirm_then_a_workspace_appears(message: str, default: bool = False) -> bool:
        db.insert_workspace("late", "/srv/late", "dvm", "ws-late")
        return True

    monkeypatch.setattr("agentworks.output.confirm", confirm_then_a_workspace_appears)

    with pytest.raises(StateConflictError):
        vm_manager.delete_vm(db, make_config(), "dvm", force=True, interaction=TtyInteractionPolicy.REFUSE)

    assert counts["delete"] == 0
    assert db.get_vm("dvm") is not None
    assert db.get_workspace("late") is not None


def test_delete_logout_warning_uses_vm_and_recorded_address_not_backend_name(
    db, make_config, monkeypatch, captured_output
):
    token = uuid4().hex[:8]
    name, backend = f"vm-{token}", f"backend-{token}"
    address = f"100.64.12.{int(token, 16) % 250 + 1}"
    db.insert_vm(name, site="proxmox", hostname=backend)
    db.update_vm_tailscale(name, address)
    _fake_backend(monkeypatch)
    monkeypatch.setattr(vm_manager, "_tailscale_logout", lambda *args, **kwargs: "test-logout-outcome-unknown")

    vm_manager.delete_vm(db, make_config(), name, yes=True, interaction=TtyInteractionPolicy.REFUSE)

    [warning] = [message for message in captured_output.warnings if address in message]
    assert name in warning
    assert backend not in warning
    assert db.get_vm(name) is None
