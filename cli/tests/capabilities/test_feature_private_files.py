"""An activation's private files: on the VM while its operation runs, gone however it ends, and never recorded.

The guest is this machine: the file program and the removal really run, with
the root redirected to the test's own directory. Only what core asks for as
root is modeled, since the tests cannot chown.
"""

from __future__ import annotations

import json
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from agentworks.agents.template import AgentTemplate
from agentworks.capabilities.activations import merge_activation_layer
from agentworks.capabilities.feature import FeatureEmission, FeatureFacetConfig
from agentworks.capabilities.feature.kinds import FEATURE_ACTIVATIONS
from agentworks.capabilities.feature.setup import (
    FeatureInvocation,
    SessionFeatureInvocation,
    UserFeatureInvocation,
    VMFeatureInvocation,
    WorkspaceFeatureInvocation,
)
from agentworks.env.identity import ResourceContext
from agentworks.env.merge import EmittedEnv
from agentworks.errors import ExternalError, StateError, UserAbort
from agentworks.execution import cancellation
from agentworks.execution.access import Admin, Agent
from agentworks.execution.file_program import EXIT_CONFLICT, EXIT_DENIED
from agentworks.execution.requests import Bytes, Command, PythonProgram
from agentworks.execution.results import Completed, Result
from agentworks.feature_setup.inputs import COMPONENT_FACET, FeatureInputs
from agentworks.feature_setup.session import run_session_features
from agentworks.feature_setup.state import read_feature_setup
from agentworks.owner_setup.outcomes import Redactor, SetupFailure
from agentworks.schema import CapabilityConfig
from tests.feature_fixtures import DoubleFeature, doubles, operations
from tests.nested_locks_support import run_feature_setup_held
from tests.secret_target_support import authored_target
from tests.vm_access_support import RecordingVMAccess, run_file_program_locally

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.db import Database
    from agentworks.feature_setup.model import FeatureRecord
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import Call

__all__ = ["doubles"]

pytestmark = pytest.mark.usefixtures("doubles")

_VALUES = {"key-secret": "key-private", "other-secret": "other-private", "binary-secret": "binary-private\udcff"}
_FILES = {
    "files": {
        "key": {"secret": "key-secret"},
        "settings.toml": {"text": "region = 1\n", "mode": "0640"},
    }
}
_COMPONENTS = ["vm", "admin", "agent", "workspace", "session"]


@dataclass
class Seen:
    """One private file as it was while the facet ran."""

    path: Path
    content: bytes
    mode: int
    directory_mode: int


@dataclass
class Run:
    """One component's features run over a guest that is this machine."""

    db: Database
    root: Path
    component: str = "agent"
    calls: list[Call] = field(default_factory=list)
    seen: list[dict[str, Seen]] = field(default_factory=list)
    failures: list[SetupFailure] = field(default_factory=list)
    behavior: Callable[[], None] = lambda: None
    refuse: Callable[[Call], Result | None] = lambda call: None

    def __post_init__(self) -> None:
        self.vm = self.db.insert_vm("box", site="local", hostname="box", admin_username="admin")

    @property
    def username(self) -> str:
        return "worker" if self.component in ("agent", "session") else "admin"

    def access(self, identity: Admin | Agent) -> RecordingVMAccess:
        access = RecordingVMAccess(self.calls, identity)
        access.answer = self.answer
        return access

    def answer(self, call: Call) -> Result | None:
        refused = self.refuse(call)
        if refused is not None:
            return refused
        request = call.request
        if isinstance(request, Command):
            assert request.argv[:3] == ("rm", "-rf", "--") and not request.elevated
            subprocess.run(request.argv, check=True)
            return Result(Completed(0))
        if isinstance(request, PythonProgram) and request.elevated:
            params = json.loads(request.args[1])
            Path(params["path"]).mkdir(parents=True, exist_ok=True)
            Path(params["path"]).chmod(params["mode"])
            return Result(Completed(0))
        return run_file_program_locally(call)

    def left_behind(self) -> list[Path]:
        """What is in the user's directory of private files."""
        directory = self.root / self.username
        return sorted(directory.iterdir()) if directory.exists() else []

    def rooted(self) -> list[tuple[str, str | None, int]]:
        """The path, owner and mode of each directory asked for as root."""
        asked = [json.loads(call.request.args[1]) for call in self.calls if call.request.elevated]
        return [(item["path"], item["owner"], item["mode"]) for item in asked]

    def __call__(self, **configs: dict[str, Any]) -> None:
        activations = {name: CapabilityConfig.model_validate(config) for name, config in configs.items()}
        admin = self.access(Admin())
        access = self.access(Agent("worker", "worker")) if self.username == "worker" else admin
        common: dict[str, Any] = {
            "vm": self.vm,
            "access": access,
            "files": access.files(),
            "environment": {},
            "redactor": Redactor(_VALUES.values()),
        }
        context = ResourceContext(vm_name="box", platform="fixture", site="local", user=self.username)
        workspace = {"workspace_name": "owner", "root": "/work/owner"}
        user = {"username": self.username, "home": f"/home/{self.username}"}
        if self.component == "session":
            features = tuple(
                {"double": DoubleFeature}[name]("owner", config.config, facet="session", owner_kind="session")
                for name, config in activations.items()
            )
            run_session_features(
                features,
                SessionFeatureInvocation(**common, **user, **workspace, session_name="owner"),
                admin_files=admin.files(),
                values=_VALUES,
                context=context,
                authored=(),
            )
            return
        component = cast("Any", self.component)
        invocation: FeatureInvocation
        match COMPONENT_FACET[component]:
            case "vm":
                invocation = VMFeatureInvocation(**common)
            case "workspace":
                invocation = WorkspaceFeatureInvocation(**common, **workspace, linux_group="workspace")
            case _:
                invocation = UserFeatureInvocation(**common, **user)
        run_feature_setup_held(
            self.db,
            Mock(),
            FeatureInputs(self.kind, "owner", component, activations, authored_target(vm={})),
            invocation,
            admin_files=admin.files(),
            values=_VALUES,
            context=context,
            ancestors=EmittedEnv(),
            operation="fixture",
            failures=self.failures,
        )

    @property
    def kind(self) -> Any:
        return "vm" if self.component in ("vm", "admin") else self.component

    def records(self) -> tuple[FeatureRecord, ...]:
        return read_feature_setup(self.db, self.kind, "owner").records


@pytest.fixture
def run(db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> Run:
    root = tmp_path / "feature-files"
    monkeypatch.setattr("agentworks.feature_setup.private_files.PRIVATE_FILES_ROOT", str(root))
    result = Run(db, root, getattr(request, "param", "agent"))
    init = DoubleFeature._init

    def observing(self: DoubleFeature, operation: str, invocation: FeatureInvocation) -> FeatureEmission:
        result.seen.append({name: _look(Path(path)) for name, path in invocation.private_files.items()})
        result.behavior()
        return init(self, operation, invocation)

    monkeypatch.setattr(DoubleFeature, "_init", observing)
    return result


def _look(path: Path) -> Seen:
    return Seen(path, path.read_bytes(), stat.S_IMODE(path.stat().st_mode), stat.S_IMODE(path.parent.stat().st_mode))


def _raising(error: BaseException) -> Callable[[], None]:
    def behavior() -> None:
        raise error

    return behavior


@pytest.mark.parametrize("run", _COMPONENTS, indirect=True)
def test_the_files_are_there_while_the_facet_runs_and_gone_after_it(run: Run) -> None:
    run(double=_FILES)

    (seen,) = run.seen
    assert {name: (item.content, item.mode) for name, item in seen.items()} == {
        "key": (b"key-private", 0o600),
        "settings.toml": (b"region = 1\n", 0o640),
    }
    # Both are in one directory of this run's own, in the directory of the user the facet runs as.
    (directory,) = {item.path.parent for item in seen.values()}
    assert directory.parent == run.root / run.username
    assert {item.directory_mode for item in seen.values()} == {0o700}
    assert run.left_behind() == []
    assert run.failures == []

    # Only the user's directory and its parent are asked for as root, and only on the admin's access.
    assert run.rooted() == [(str(run.root), "root", 0o755), (str(run.root / run.username), run.username, 0o700)]
    assert all(isinstance(call.identity, Admin) for call in run.calls if call.request.elevated)
    own = [call.identity for call in run.calls if not call.request.elevated]
    assert set(own) == {Agent("worker", "worker") if run.username == "worker" else Admin()}

    # No value is in an argument, which the operation log would record.
    arguments = [getattr(call.request, "args", ()) or call.request.argv for call in run.calls]
    assert not any(value in str(arguments) for value in (*_VALUES.values(), "region"))


@pytest.mark.parametrize("run", ["agent"], indirect=True)
def test_applied_state_holds_nothing_of_the_files(run: Run) -> None:
    run(double={**_FILES, "label": "kept"})
    (record,) = run.records()
    assert record.complete and record.config["label"] == "kept"
    assert "files" not in record.config and "env" not in record.config
    stored = str([item.payload.value for item in run.db.instance_state.get_applied_slices("agent", "owner")])
    assert not any(value in stored for value in ("key-private", "key-secret", "settings.toml", "region"))


@pytest.mark.parametrize("run", ["agent", "session"], indirect=True)
@pytest.mark.parametrize(
    "error", [ExternalError("refused"), RuntimeError("defect"), KeyboardInterrupt(), UserAbort("stopped")], ids=repr
)
def test_the_files_are_gone_however_the_facet_fails(run: Run, error: BaseException) -> None:
    run.behavior = _raising(error)
    if run.component == "agent" and isinstance(error, ExternalError):
        # A recoverable failure of one feature lets the next one run, with files of its own.
        run(double=_FILES, second=_FILES)
        assert [failure.entry for failure in run.failures] == ["double", "second"]
        assert run.seen[0]["key"].path.parent != run.seen[1]["key"].path.parent
    else:
        with pytest.raises(type(error)) as raised:
            run(double=_FILES)
        assert raised.value is error
    assert run.seen[0]["key"].content == b"key-private"
    assert run.left_behind() == []


def test_a_canceled_operation_still_removes_the_files(run: Run) -> None:
    """A batch cancels an operation by its event, after which a request that is not shielded is refused."""
    event = Event()

    def cancel() -> None:
        event.set()
        cancellation.checkpoint()

    def refusing(call: Call) -> Result | None:
        cancellation.checkpoint()
        return None

    run.behavior, run.refuse = cancel, refusing
    with cancellation.bind(event), pytest.raises(UserAbort):
        run(double=_FILES)
    assert run.seen and run.left_behind() == []


def _is_removal(call: Call) -> bool:
    return isinstance(call.request, Command)


@pytest.mark.parametrize("outcome", [None, ExternalError("refused"), KeyboardInterrupt()], ids=repr)
def test_a_failed_removal_warns_with_the_path_and_leaves_the_outcome(
    run: Run, captured_output: CapturedOutput, outcome: BaseException | None
) -> None:
    run.refuse = lambda call: Result(Completed(1)) if _is_removal(call) else None
    if outcome is not None:
        run.behavior = _raising(outcome)
    if isinstance(outcome, KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            run(double=_FILES)
    else:
        run(double=_FILES)
        assert [record.complete for record in run.records()] == [outcome is None]
        assert len(run.failures) == (0 if outcome is None else 1)
        assert all("refused" in failure.reason for failure in run.failures)
    (left,) = run.left_behind()
    assert len([warning for warning in captured_output.warnings if str(left) in warning]) == 1


@pytest.mark.parametrize("outcome", [None, ExternalError("refused")], ids=repr)
def test_an_interrupt_during_the_removal_warns_and_propagates(
    run: Run, captured_output: CapturedOutput, outcome: BaseException | None
) -> None:
    def interrupted(call: Call) -> Result | None:
        if _is_removal(call):
            raise KeyboardInterrupt
        return None

    run.refuse = interrupted
    if outcome is not None:
        run.behavior = _raising(outcome)
    with pytest.raises(KeyboardInterrupt):
        run(double=_FILES)
    (left,) = run.left_behind()
    assert len([warning for warning in captured_output.warnings if str(left) in warning]) == 1


def test_the_warning_for_a_failed_removal_redacts_secrets(run: Run, captured_output: CapturedOutput) -> None:
    def failing(call: Call) -> Result | None:
        if _is_removal(call):
            raise ExternalError("rm said key-private")
        return None

    run.refuse = failing
    run(double=_FILES)
    (warning,) = [item for item in captured_output.warnings if str(run.root) in item]
    assert "rm said" in warning and "key-private" not in warning


def test_a_write_that_runs_after_the_removal_leaves_nothing(run: Run, file_lock_path: Path) -> None:
    """The guest program holds its input while it waits for the file lock, which the removal does not take."""
    import fcntl

    delivered: list[subprocess.Popen[bytes]] = []

    def interrupt_a_waiting_write(call: Call) -> Result | None:
        request = call.request
        if not isinstance(request, PythonProgram) or request.args[0] != "write_if":
            return None
        fcntl.flock(lock, fcntl.LOCK_EX)
        program = subprocess.Popen(
            [sys.executable, "-I", "-S", "-c", request.source, *request.args], stdin=subprocess.PIPE
        )
        assert isinstance(request.stdin, Bytes) and program.stdin is not None
        program.stdin.write(request.stdin.data)
        program.stdin.close()
        delivered.append(program)
        raise KeyboardInterrupt

    run.refuse = interrupt_a_waiting_write
    with file_lock_path.open("w") as lock:
        with pytest.raises(KeyboardInterrupt):
            run(double=_FILES)
        (program,) = delivered
        assert program.poll() is None and run.left_behind() == []
    # Closing the lock file released it.
    assert program.wait(timeout=60) == EXIT_CONFLICT
    assert run.left_behind() == []


@pytest.mark.parametrize("run", ["agent", "session"], indirect=True)
def test_a_secret_with_no_utf8_encoding_fails_its_activation_without_its_value(run: Run) -> None:
    config = {"files": {"blob": {"secret": "binary-secret"}}}
    if run.component == "agent":
        run(double=config, second=_FILES)
        assert operations() == [("second", "user_init")]
        (failure,) = run.failures
        assert failure.entry == "double" and "'blob'" in failure.reason
        assert "binary-private" not in f"{failure.reason} {failure.hint}"
    else:
        with pytest.raises(StateError) as raised:
            run(double=config)
        assert "'blob'" in str(raised.value) and "binary-private" not in str(raised.value)
        assert raised.value.__cause__ is None and raised.value.__context__ is None
        assert run.calls == []


def test_text_with_no_utf8_encoding_is_refused_without_the_codecs_error() -> None:
    with pytest.raises(ValidationError) as refused:
        FeatureFacetConfig.model_validate({"files": {"blob": {"text": "private\udcff"}}})
    causes = [item["ctx"]["error"] for item in refused.value.errors() if "error" in item.get("ctx", {})]
    assert causes and not any(isinstance(cause, UnicodeError) or cause.__context__ for cause in causes)


def test_a_file_that_cannot_be_written_fails_its_entry_before_the_facet_runs(run: Run) -> None:
    written: list[Call] = []

    def refuse_the_second(call: Call) -> Result | None:
        if isinstance(call.request, PythonProgram) and call.request.args[0] == "write_if":
            written.append(call)
            if len(written) == 2:
                return Result(Completed(EXIT_DENIED))
        return None

    run.refuse = refuse_the_second
    run(double=_FILES, second={})
    assert operations() == [("second", "user_init")]
    assert [failure.entry for failure in run.failures] == ["double"]
    assert run.left_behind() == []


def test_each_run_creates_the_users_directory_again(run: Run) -> None:
    """``/run`` is empty after a boot, so what an earlier run created cannot be relied on."""
    run(double=_FILES)
    shutil.rmtree(run.root)
    run(double=_FILES)
    assert len(run.seen) == 2 and run.failures == []
    assert run.seen[0]["key"].path != run.seen[1]["key"].path


@pytest.mark.parametrize("run", _COMPONENTS, indirect=True)
def test_an_activation_without_files_asks_the_vm_nothing(run: Run) -> None:
    run(double={"label": "x"})
    assert run.seen == [{}] and run.calls == []


def test_a_retirement_receives_no_files(run: Run) -> None:
    run(double=_FILES)
    run.calls.clear()
    run()
    assert operations()[-1] == ("double", "user_retire")
    assert not hasattr(DoubleFeature.observed[-1].invocation, "private_files")
    assert run.calls == [] and run.records() == ()


@pytest.mark.parametrize(
    "name", ["", ".", "..", "a/b", "/abs", "../up", "back\\slash", "new\nline", "nul\0", "x" * 256], ids=repr
)
def test_a_name_that_is_not_one_path_component_is_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        FeatureFacetConfig.model_validate({"files": {name: {"text": "x"}}})


@pytest.mark.parametrize(
    "entry",
    [
        {"source": "file::~/key"},
        {"text": "x", "secret": "key-secret"},
        {"secret": "key-secret", "mode": "0644"},
        {"text": "x", "mode": 600},
    ],
    ids=["source", "two-contents", "readable-secret", "unquoted-mode"],
)
def test_an_entry_is_literal_text_or_an_owner_only_secret(entry: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        FeatureFacetConfig.model_validate({"files": {"key": entry}})


def test_layers_merge_files_by_name_and_replace_a_whole_entry() -> None:
    merged, _ = merge_activation_layer(
        AgentTemplate,
        {"features": {"double": {"files": {"keep": {"text": "a"}, "swap": {"text": "b", "mode": "0400"}}}}},
        {"features": {"double": {"files": {"swap": {"secret": "key-secret"}}}}},
        facet="user",
        fields=(FEATURE_ACTIVATIONS,),
    )
    config = cast("dict[str, CapabilityConfig]", merged["features"])["double"].config
    files = FeatureFacetConfig.model_validate(config).files
    assert {name: entry.model_dump(exclude_none=True) for name, entry in files.items()} == {
        "keep": {"text": "a"},
        "swap": {"secret": "key-secret"},
    }
    # A file's secret joins the activation's own, so the operation resolves it at its one boundary.
    assert DoubleFeature("agent", config, facet="user", owner_kind="agent").secret_names() == ("key-secret",)
