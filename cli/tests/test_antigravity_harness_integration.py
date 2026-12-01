"""Exact binding, native SQLite recovery, process controls and callback isolation."""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from agentworks.artifacts.application import SessionArtifactContext
from agentworks.artifacts.model import ArtifactInputs
from agentworks.capabilities.base import RunContext
from agentworks.capabilities.harness_integration import HarnessLaunchIntent
from agentworks.errors import ConfigError, StateError
from agentworks.execution.requests import Bytes
from agentworks.execution.results import Completed, Result
from agentworks.plugins.antigravity.conversation_probe import INSPECTION, resumable_conversation
from agentworks.plugins.antigravity.harness_integration import AntigravityConfig, AntigravityIntegration
from agentworks.plugins.antigravity.recorder import support_path
from agentworks.schema import merge_model
from tests.conftest import requires_posix_shell
from tests.vm_access_support import Admin, RecordingVMAccess, command_check_access, presence_check

_SESSION = "e1bec3d6-1cec-4c4c-8418-23ae07929548"
_OLD_RUN = "e0774134-08ae-4e2e-8785-a8c8fa2c1b90"
_NEW_RUN = "af4eb8eb-abdd-434e-9bb9-317586b4f878"
_CID = "b1b0696f-e5c1-49ec-9220-e1a6f854f478"
_OTHER = "7ba9b829-878e-446e-9b53-e340e8c4e9f2"


@pytest.fixture
def native() -> SimpleNamespace:
    namespace: dict[str, Any] = {}
    exec(INSPECTION, namespace)
    return SimpleNamespace(**namespace)


def _database(home: Path, cid: str = _CID) -> Path:
    root = home / ".gemini/antigravity-cli/conversations"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{cid}.db"
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE trajectory_meta (trajectory_id TEXT PRIMARY KEY, cascade_id TEXT)")
        database.execute("INSERT INTO trajectory_meta VALUES (?, ?)", (_OTHER, cid))
    return path


def _inspect(
    native: SimpleNamespace, home: Path, *, run: str | None = _OLD_RUN, cached: str | None = None
) -> dict[str, object]:
    return cast(
        "dict[str, object]",
        native.inspect_conversation(
            {"home": str(home), "session_uuid": _SESSION, "run_id": run, "conversation_id": cached}, str(home)
        ),
    )


def _record_path(home: Path, run: str = _OLD_RUN) -> Path:
    return home / ".agentworks/antigravity" / _SESSION / run / "binding.json"


@requires_posix_shell
def test_recorded_id_wins_over_cached_id_and_nested_child(native: SimpleNamespace, tmp_path: Path) -> None:
    native.prepare(str(tmp_path), _SESSION, _OLD_RUN)
    native.record(
        str(tmp_path), _SESSION, _OLD_RUN, json.dumps({"conversation_id": _CID, "child": {"conversation_id": _OTHER}})
    )
    _database(tmp_path)
    assert _inspect(native, tmp_path, cached=_OTHER) == {"status": "present", "conversation_id": _CID}
    assert stat.S_IMODE(_record_path(tmp_path).stat().st_mode) == 0o600
    assert stat.S_IMODE(_record_path(tmp_path).parent.stat().st_mode) == 0o700


@requires_posix_shell
@pytest.mark.parametrize("prepared", [False, True])
def test_failed_spawn_or_empty_initial_record_retains_cached_identity(
    native: SimpleNamespace, tmp_path: Path, prepared: bool
) -> None:
    if prepared:
        native.prepare(str(tmp_path), _SESSION, _OLD_RUN)
    _database(tmp_path)
    assert _inspect(native, tmp_path, cached=_CID)["status"] == "present"


@requires_posix_shell
@pytest.mark.parametrize("content", [b"{", b"{}", b'{"version":1,"version":1}', b"null", b"[]"])
def test_malformed_record_never_falls_back_to_cached_id(
    native: SimpleNamespace, tmp_path: Path, content: bytes
) -> None:
    native.prepare(str(tmp_path), _SESSION, _OLD_RUN)
    _record_path(tmp_path).write_bytes(content)
    _database(tmp_path)
    assert _inspect(native, tmp_path, cached=_CID)["status"] == "invalid"


@requires_posix_shell
@pytest.mark.parametrize("change", ["wrong-run", "wrong-session", "missing-id", "invalid-id"])
def test_record_ownership_and_identity_are_validated(native: SimpleNamespace, tmp_path: Path, change: str) -> None:
    native.prepare(str(tmp_path), _SESSION, _OLD_RUN)
    path = _record_path(tmp_path)
    value = json.loads(path.read_bytes())
    if change == "wrong-run":
        value["run_id"] = _NEW_RUN
    elif change == "wrong-session":
        value["session_uuid"] = _OTHER
    elif change == "missing-id":
        del value["conversation_id"]
    else:
        value["conversation_id"] = "../foreign"
    path.write_text(json.dumps(value))
    _database(tmp_path)
    assert _inspect(native, tmp_path, cached=_CID)["status"] == "invalid"


@requires_posix_shell
@pytest.mark.parametrize("failure", ["corrupt", "wrong-id", "multiple", "schema", "symlink"])
def test_exact_database_must_be_readable_structurally_valid_and_match_identity(
    native: SimpleNamespace, tmp_path: Path, failure: str
) -> None:
    path = _database(tmp_path)
    if failure == "corrupt":
        path.write_bytes(b"not a SQLite database")
    elif failure == "symlink":
        path.unlink()
        path.symlink_to(_database(tmp_path, _OTHER))
    else:
        with sqlite3.connect(path) as database:
            if failure == "wrong-id":
                database.execute("UPDATE trajectory_meta SET cascade_id=?", (_OTHER,))
            elif failure == "multiple":
                database.execute("INSERT INTO trajectory_meta VALUES (?, ?)", (_CID, _CID))
            else:
                database.execute("DROP TABLE trajectory_meta")
    assert _inspect(native, tmp_path, run=None, cached=_CID)["status"] == "invalid"


@requires_posix_shell
def test_native_wal_state_is_visible_to_exact_read_only_probe(native: SimpleNamespace, tmp_path: Path) -> None:
    path = _database(tmp_path)
    with sqlite3.connect(path) as database:
        assert database.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        database.execute("UPDATE trajectory_meta SET cascade_id=?", (_OTHER,))
        database.commit()
        assert _inspect(native, tmp_path, run=None, cached=_CID)["status"] == "invalid"
        database.execute("UPDATE trajectory_meta SET cascade_id=?", (_CID,))
        database.commit()
        assert _inspect(native, tmp_path, run=None, cached=_CID)["status"] == "present"


@requires_posix_shell
def test_unreadable_state_is_not_absence(
    native: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(*args: object, **kwargs: object) -> None:
        raise PermissionError

    monkeypatch.setitem(native.inspect_conversation.__globals__, "directory", unreadable)
    assert _inspect(native, tmp_path, cached=_CID)["status"] == "unreadable"


@requires_posix_shell
def test_home_mismatch_is_not_absence(native: SimpleNamespace, tmp_path: Path) -> None:
    request = {"home": str(tmp_path), "session_uuid": _SESSION, "run_id": None, "conversation_id": None}
    assert native.inspect_conversation(request, "/another/home")["status"] == "home-mismatch"


@requires_posix_shell
def test_pruning_is_session_scoped_and_stale_callback_cannot_recreate_run(
    native: SimpleNamespace, tmp_path: Path
) -> None:
    native.prepare(str(tmp_path), _SESSION, _OLD_RUN)
    native.record(str(tmp_path), _SESSION, _OLD_RUN, json.dumps({"conversation_id": _CID}))
    native.prepare(str(tmp_path), _OTHER, _OLD_RUN)
    unknown = _record_path(tmp_path).parent.parent / "operator-note"
    unknown.write_text("keep")
    native.prepare(str(tmp_path), _SESSION, _NEW_RUN)
    assert not _record_path(tmp_path).parent.exists()
    with pytest.raises(FileNotFoundError):
        native.record(str(tmp_path), _SESSION, _OLD_RUN, json.dumps({"conversation_id": _OTHER}))
    assert json.loads(_record_path(tmp_path, _NEW_RUN).read_bytes())["conversation_id"] is None
    assert (tmp_path / ".agentworks/antigravity" / _OTHER / _OLD_RUN / "binding.json").exists()
    assert unknown.read_text() == "keep"


@requires_posix_shell
def test_unknown_files_protect_old_run_from_pruning(native: SimpleNamespace, tmp_path: Path) -> None:
    native.prepare(str(tmp_path), _SESSION, _OLD_RUN)
    (_record_path(tmp_path).parent / "operator-note").write_text("keep")
    native.prepare(str(tmp_path), _SESSION, _NEW_RUN)
    assert _record_path(tmp_path).exists()


@requires_posix_shell
@pytest.mark.parametrize("enabled", [False, True])
def test_title_receives_identical_json_even_when_recording_fails(
    native: SimpleNamespace, tmp_path: Path, capfd: pytest.CaptureFixture[str], enabled: bool
) -> None:
    target = tmp_path / "title-input"
    settings = tmp_path / ".gemini/antigravity-cli/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        json.dumps({"title": {"enabled": enabled, "command": f"cat > {shlex.quote(str(target))}; printf TITLE"}})
    )
    payload = json.dumps({"conversation_id": _CID, "nested": {"value": 'space " quote'}}, indent=2).encode()
    native.callback(str(tmp_path), _SESSION, _OLD_RUN, payload)
    output = capfd.readouterr()
    assert output.out == ("TITLE" if enabled else "")
    assert target.exists() is enabled
    if enabled:
        assert target.read_bytes() == payload


def _integration(
    home: str = "/home/test", *, config: dict[str, object] | None = None, state: dict[str, object] | None = None
) -> AntigravityIntegration:
    return AntigravityIntegration(
        "antigravity",
        config or {},
        session_name="s1",
        vm_name="box",
        workspace_name="ws1",
        workspace_path="/srv/ws1",
        target=None,
        admin=True,
        state={} if state is None else state,
        artifact_context=SessionArtifactContext(
            inputs=ArtifactInputs(), home=home, directory=home + "/artifacts", session_uuid=_SESSION, run_id=_NEW_RUN
        ),
    )


def _target(outcome: str = "present", *, identity: str | None = _CID) -> RecordingVMAccess:
    access = RecordingVMAccess([], Admin())
    access.default_outcome = Result(
        Completed(0),
        b"\nAGW_ANTIGRAVITY_STATE=" + json.dumps({"status": outcome, "conversation_id": identity}).encode(),
    )
    return access


def _argv(command: str) -> list[str]:
    inner = shlex.split(shlex.split(command)[2])
    return inner[inner.index("agy") + 1 :]


@pytest.fixture
def installations(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    installed: list[str] = []
    monkeypatch.setattr(
        "agentworks.plugins.antigravity.harness_integration.install_recorder",
        lambda access, *, home: installed.append(home),
    )
    return installed


@pytest.mark.parametrize("intent", list(HarnessLaunchIntent))
def test_launch_intents_preserve_process_controls_and_only_fresh_startup(
    intent: HarnessLaunchIntent, installations: list[str]
) -> None:
    state: dict[str, object] = {"home": "/home/test", "recording_run_id": _OLD_RUN, "conversation_id": _CID}
    integration = _integration(
        config={
            "model": "future-model",
            "reasoning_effort": "future-effort",
            "mode": "",
            "sandbox": False,
            "dangerously_skip_permissions": True,
            "agent": "reviewer",
            "initial_prompt": "first prompt",
        },
        state=state,
    )
    target = _target("absent", identity=None) if intent.starts_fresh else _target()
    result = integration.start(RunContext(admin_access=target), intent=intent)
    argv = _argv(result.command)
    assert "--model=future-model" in argv
    assert "--effort=future-effort" in argv
    assert "--mode=" in argv
    assert "--sandbox=false" in argv
    assert "--dangerously-skip-permissions" in argv
    assert "--agent=reviewer" in argv
    assert ("--conversation" in argv) is not intent.starts_fresh
    assert ("--prompt-interactive" in argv) is intent.starts_fresh
    assert len(target.requests()) == 1
    assert state["conversation_id"] == (None if intent.starts_fresh else _CID)
    assert state["recording_run_id"] == _NEW_RUN
    assert installations == ["/home/test"]


@pytest.mark.parametrize("outcome", ["absent", "unreadable", "invalid", "home-mismatch", "future-status"])
def test_strict_resume_refuses_before_support_install_or_state_mutation(outcome: str, installations: list[str]) -> None:
    state: dict[str, object] = {"home": "/home/test", "recording_run_id": _OLD_RUN, "conversation_id": _CID}
    before = state.copy()
    with pytest.raises(StateError):
        _integration(state=state).start(
            RunContext(admin_access=_target(outcome)), intent=HarnessLaunchIntent.RESUME_ONLY
        )
    assert state == before
    assert installations == []


@pytest.mark.parametrize("outcome", ["invalid", "unreadable"])
def test_resume_or_new_does_not_turn_probe_errors_into_fresh_launch(outcome: str, installations: list[str]) -> None:
    with pytest.raises(StateError):
        _integration().start(RunContext(admin_access=_target(outcome)))
    assert installations == []


def test_resume_or_new_allows_confirmed_absence(installations: list[str]) -> None:
    state: dict[str, object] = {}
    result = _integration(state=state).start(RunContext(admin_access=_target("absent", identity=None)))
    assert "--conversation" not in _argv(result.command)
    assert state["conversation_id"] is None


@pytest.mark.parametrize("intent", [HarnessLaunchIntent.CREATE, HarnessLaunchIntent.FORCE_NEW])
def test_fresh_launch_discards_corrupt_prior_binding(intent: HarnessLaunchIntent, installations: list[str]) -> None:
    state: dict[str, object] = {"home": "/old/home", "recording_run_id": "bad", "conversation_id": "bad"}
    target = _target("absent", identity=None)
    _integration(state=state).start(RunContext(admin_access=target), intent=intent)
    assert len(target.requests()) == 1
    request = target.requests()[0]
    assert isinstance(request.stdin, Bytes)
    assert json.loads(request.stdin.data)["run_id"] is None
    assert state == {"home": "/home/test", "recording_run_id": _NEW_RUN, "conversation_id": None}


def test_changed_home_cannot_adopt_cached_binding(installations: list[str]) -> None:
    state: dict[str, object] = {"home": "/old/home", "recording_run_id": _OLD_RUN, "conversation_id": _CID}
    before = state.copy()
    with pytest.raises(StateError):
        _integration(state=state).start(RunContext(admin_access=_target()))
    assert state == before
    assert installations == []


def test_fresh_home_mismatch_refuses_before_installation_or_state_mutation(installations: list[str]) -> None:
    state: dict[str, object] = {"home": "/old/home", "recording_run_id": "bad"}
    before = state.copy()
    with pytest.raises(StateError):
        _integration(state=state).start(
            RunContext(admin_access=_target("home-mismatch")), intent=HarnessLaunchIntent.FORCE_NEW
        )
    assert state == before
    assert installations == []


@pytest.mark.parametrize(
    "flag",
    [
        "--conversation=x",
        "--resume",
        "-rvalue",
        "-c",
        "--continue=true",
        "--settings=x",
        "--print",
        "-pvalue",
        "--prompt-interactive=x",
        "--remote-agent=x",
        "--project=x",
        "--",
    ],
)
def test_escape_hatch_cannot_replace_identity_or_launch_contract(flag: str) -> None:
    with pytest.raises(ConfigError):
        _integration(config={"extra_args": [flag]})


@pytest.mark.parametrize(
    "arguments",
    [
        ["-settings={}"],
        ["-settings", "{}"],
        ["-help"],
        ["-version"],
        ["-new-project"],
        ["-remote-agent=other"],
    ],
)
def test_escape_hatch_reserves_native_single_dash_long_controls(arguments: list[str]) -> None:
    with pytest.raises(ConfigError):
        _integration(config={"extra_args": arguments})


@pytest.mark.parametrize("command", ["acp", "models", "plugins", "help"])
def test_escape_hatch_cannot_select_a_native_subcommand(command: str) -> None:
    with pytest.raises(ConfigError):
        _integration(config={"extra_args": [command]})


@pytest.mark.parametrize("flag", ["--help", "-h", "--version"])
def test_escape_hatch_cannot_replace_the_workload_with_diagnostics(flag: str) -> None:
    with pytest.raises(ConfigError):
        _integration(config={"extra_args": [flag]})


def test_subcommand_named_values_remain_available_via_equals(installations: list[str]) -> None:
    integration = _integration(
        config={"extra_args": ["--future=models", "--future-option", "future-value", "-future-option=literal"]}
    )
    command = integration.start(
        RunContext(admin_access=_target("absent", identity=None)), intent=HarnessLaunchIntent.CREATE
    )
    argv = _argv(command.command)
    assert "--future=models" in argv
    assert "-future-option=literal" in argv
    assert argv[argv.index("--future-option") + 1] == "future-value"


def test_configuration_keeps_choice_sets_open_and_replacement_inheritance() -> None:
    config = AntigravityConfig(model="future", reasoning_effort="future", mode="future", sandbox=True)
    assert config.model == "future"
    raw, _ = merge_model(AntigravityConfig, {"extra_args": ["--parent"]}, {"extra_args": []})
    assert cast("dict[str, object]", raw)["extra_args"] == []


def test_extra_args_interpolate_but_managed_fields_remain_literal(installations: list[str]) -> None:
    value = "a project's $(touch /never) ${agw:workspace_dir}"
    integration = _integration(config={"model": value, "extra_args": ["--add-dir", "${agw:workspace_dir}"]})
    integration.prepare_context({"workspace_dir": value}, intent=HarnessLaunchIntent.CREATE)
    argv = _argv(
        integration.start(
            RunContext(admin_access=_target("absent", identity=None)), intent=HarnessLaunchIntent.CREATE
        ).command
    )
    assert "--model=" + value in argv
    assert argv[argv.index("--add-dir") + 1] == value


@requires_posix_shell
def test_generated_shell_keeps_operator_values_literal(tmp_path: Path, installations: list[str]) -> None:
    home = tmp_path / "a user's $home"
    helper = Path(support_path(str(home)))
    helper.parent.mkdir(parents=True)
    helper.write_text("raise SystemExit(0)\n")
    binary = tmp_path / "bin"
    binary.mkdir()
    output = tmp_path / "argv.json"
    executable = binary / "agy"
    executable.write_text(
        "#!/usr/bin/python3\nimport json, pathlib, sys\n"
        f"pathlib.Path({str(output)!r}).write_text(json.dumps(sys.argv[1:]))\n"
    )
    executable.chmod(0o755)
    canary = tmp_path / "unexpected"
    literal = f"$(touch {canary}) `touch {canary}`;\na'b $variable"
    integration = _integration(
        str(home), config={"model": literal, "initial_prompt": literal, "extra_args": ["--add-dir", literal]}
    )
    command = integration.start(
        RunContext(admin_access=_target("absent", identity=None)), intent=HarnessLaunchIntent.CREATE
    ).command
    outcome = subprocess.run(
        ["sh", "-c", command],
        env={**os.environ, "PATH": str(binary) + os.pathsep + os.environ.get("PATH", "")},
        check=False,
    )
    assert outcome.returncode == 0
    argv = json.loads(output.read_text())
    assert "--model=" + literal in argv
    assert argv[argv.index("--add-dir") + 1] == literal
    assert argv[argv.index("--prompt-interactive") + 1] == literal
    assert not canary.exists()


def test_readiness_checks_cli_and_python_on_actual_target() -> None:
    target = command_check_access()
    _integration()._probe_target(target)
    assert [presence_check(request) for request in target.requests()] == ["agy", "/usr/bin/python3"]


@pytest.mark.parametrize(
    "output",
    [
        b"",
        b"{}",
        b"AGW_ANTIGRAVITY_STATE={}\nAGW_ANTIGRAVITY_STATE={}\n",
        b'AGW_ANTIGRAVITY_STATE={"status":"present","conversation_id":"bad"}',
    ],
)
def test_external_probe_output_is_an_unambiguous_boundary(output: bytes) -> None:
    access = _target()
    access.default_outcome = Result(Completed(0), output)
    with pytest.raises(StateError):
        resumable_conversation(
            access, home="/home/test", session_uuid=_SESSION, run_id=None, conversation_id=None, environment={}
        )
