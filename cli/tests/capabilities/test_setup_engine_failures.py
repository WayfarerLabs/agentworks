"""The failure boundary both setup engines share, run against each."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock

import pytest

from agentworks.artifacts.application import ArtifactApplication
from agentworks.artifacts.model import ArtifactInputs
from agentworks.artifacts.routing import RoutingResult
from agentworks.capabilities.feature import FeatureEmission
from agentworks.capabilities.feature.setup import UserFeatureInvocation
from agentworks.capabilities.harness_integration.setup import UserSetupInvocation
from agentworks.env.identity import ResourceContext
from agentworks.env.merge import EmittedEnv
from agentworks.errors import StateError
from agentworks.feature_setup.inputs import FeatureInputs
from agentworks.feature_setup.state import read_feature_setup
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.state import read_native_setup
from agentworks.owner_setup.outcomes import (
    RECOVERABLE_SETUP_ERRORS,
    Redactor,
    SetupFailure,
    describe_setup_failures,
)
from agentworks.plugins import Plugin, seated_plugin
from agentworks.schema import CapabilityConfig
from tests.nested_locks_support import run_feature_setup_held, run_setup_held
from tests.plugins._fixtures import ConformingFeature, ConformingHarnessIntegration
from tests.secret_target_support import authored_target
from tests.vm_access_support import Admin, RecordingVMAccess

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from agentworks.capabilities.facet_invocation import FacetInvocation
    from agentworks.db import Database

_SECRET = "resolved-private"
_ACTIVATIONS = {"first": CapabilityConfig(), "second": CapabilityConfig()}

type Behavior = Callable[[FacetInvocation], None]


@dataclass
class Engine:
    """One setup engine running two entries of an agent: ``first`` does what the test says, ``second`` succeeds."""

    kind: str
    execute: Callable[[Behavior, list[SetupFailure], Callable[[str], None]], None]
    completion: Callable[[], dict[str, bool]]
    ran: list[str] = field(default_factory=list)
    failures: list[SetupFailure] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def run(self, behavior: Behavior) -> None:
        self.execute(behavior, self.failures, self.warnings.append)


def _nothing(invocation: FacetInvocation) -> None:
    """The behavior of an entry that succeeds."""


def _common(db: Database) -> dict[str, Any]:
    vm = db.insert_vm("box", site="local", hostname="box")
    access = RecordingVMAccess([], Admin())
    return {
        "vm": vm,
        "access": access,
        "files": access.files(),
        "redactor": Redactor((_SECRET,)),
        "username": "worker",
        "home": "/home/worker",
    }


def _harness_engine(db: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    behaviors: dict[str, Behavior] = {}
    engine: Engine

    def setup(self: Any, invocation: UserSetupInvocation) -> ArtifactApplication:
        engine.ran.append(self.name)
        behaviors.get(self.name, _nothing)(invocation)
        return ArtifactApplication()

    entries = tuple(
        type(name, (ConformingHarnessIntegration,), {"name": name, "description": "fixture", "user_init": setup})
        for name in _ACTIVATIONS
    )
    monkeypatch.setattr("agentworks.harness_setup.dispatch.destination_id", lambda *args, **kwargs: "a" * 64)
    monkeypatch.setattr("agentworks.harness_setup.dispatch.ensure_harness_integration_enabled", lambda *args: None)
    monkeypatch.setattr("agentworks.artifacts.routing.setup_artifacts", lambda *args: RoutingResult(ArtifactInputs()))
    inputs = SetupInputs("agent", "owner", "agent", _ACTIVATIONS, authored_target(vm={}))
    invocation = UserSetupInvocation(**_common(db), prior=None, checkpoint=Mock())

    def execute(behavior: Behavior, failures: list[SetupFailure], warn: Callable[[str], None]) -> None:
        behaviors["first"] = behavior
        run_setup_held(db, Mock(), inputs, invocation, operation="fixture", failures=failures, log_warning=warn)

    def completion() -> dict[str, bool]:
        return {record.integration: record.complete for record in read_native_setup(db, "agent", "owner").records}

    engine = Engine("harness-integration", execute, completion)
    with seated_plugin(Plugin(name="failure-fixture", capabilities={"harness-integration": entries})):
        yield engine


def _feature_engine(db: Database) -> Iterator[Engine]:
    behaviors: dict[str, Behavior] = {}
    engine: Engine

    def setup(self: Any, invocation: UserFeatureInvocation) -> FeatureEmission:
        engine.ran.append(self.name)
        behaviors.get(self.name, _nothing)(invocation)
        return FeatureEmission()

    entries = tuple(
        type(
            name,
            (ConformingFeature,),
            {"name": name, "description": "fixture", "user_init": setup, "user_retire": lambda self, invocation: None},
        )
        for name in _ACTIVATIONS
    )
    inputs = FeatureInputs("agent", "owner", "agent", _ACTIVATIONS, authored_target(vm={}))
    invocation = UserFeatureInvocation(**_common(db))
    context = ResourceContext(vm_name="box", platform="fixture", site="local", user="worker")

    def execute(behavior: Behavior, failures: list[SetupFailure], warn: Callable[[str], None]) -> None:
        behaviors["first"] = behavior
        run_feature_setup_held(
            db,
            Mock(),
            inputs,
            invocation,
            admin_files=invocation.files,
            values={},
            context=context,
            ancestors=EmittedEnv(),
            operation="fixture",
            failures=failures,
            log_warning=warn,
        )

    def completion() -> dict[str, bool]:
        return {record.feature: record.complete for record in read_feature_setup(db, "agent", "owner").records}

    engine = Engine("feature", execute, completion)
    with seated_plugin(Plugin(name="failure-fixture", capabilities={"feature": entries})):
        yield engine


@pytest.fixture(params=["harness-integration", "feature"])
def engine(request: pytest.FixtureRequest, db: Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    yield from (_harness_engine(db, monkeypatch) if request.param == "harness-integration" else _feature_engine(db))


def _raise(error: Exception) -> Behavior:
    def behavior(invocation: FacetInvocation) -> None:
        raise error

    return behavior


@pytest.mark.parametrize("error_type", RECOVERABLE_SETUP_ERRORS)
def test_a_recoverable_error_fails_its_entry_and_lets_the_next_run(engine: Engine, error_type: type[Exception]) -> None:
    engine.run(_raise(error_type(f"tool said {_SECRET}")))
    assert engine.ran == ["first", "second"]
    assert engine.completion() == {"first": False, "second": True}
    (failure,) = engine.failures
    assert (failure.owner_kind, failure.owner_name, failure.facet) == ("agent", "owner", "user")
    assert (failure.kind, failure.entry) == (engine.kind, "first")
    assert _SECRET not in failure.reason and _SECRET not in (failure.hint or "")
    assert len(engine.warnings) == 1 and _SECRET not in engine.warnings[0]


@pytest.mark.parametrize("error_type", [RuntimeError, KeyboardInterrupt])
def test_any_other_error_aborts_the_operation(engine: Engine, error_type: type[BaseException]) -> None:
    with pytest.raises(error_type):
        engine.run(_raise(error_type("unexpected")))  # type: ignore[arg-type]
    assert engine.ran == ["first"] and engine.failures == []


def test_cores_own_failure_inside_an_entry_aborts_as_itself(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    broken = StateError("the terminal went away")

    def warn(message: str) -> None:
        raise broken

    monkeypatch.setattr("agentworks.output.warn", warn)
    with pytest.raises(StateError) as raised:
        engine.run(lambda invocation: invocation.report_incomplete("cannot converge"))
    assert raised.value is broken
    assert engine.ran == ["first"] and engine.failures == []


def test_an_entry_can_report_incomplete_setup_without_failing(engine: Engine) -> None:
    engine.run(lambda invocation: invocation.report_incomplete(f"conflict near {_SECRET}"))
    assert engine.ran == ["first", "second"] and engine.failures == []
    assert engine.completion() == {"first": False, "second": True}


def test_rendered_failures_tell_a_feature_from_an_integration_of_the_same_name() -> None:
    def rendered(kind: str) -> str:
        return describe_setup_failures([SetupFailure("agent", "owner", "user", kind, "azure", "refused")])

    assert rendered("feature") != rendered("harness-integration")
