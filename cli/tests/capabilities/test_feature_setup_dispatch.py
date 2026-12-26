"""The feature engine: what each facet receives, what it records, and how activations retire."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from unittest.mock import Mock

import pytest

from agentworks.capabilities.feature import Feature, FeatureEmission
from agentworks.capabilities.feature.kinds import FeatureEntry
from agentworks.capabilities.feature.setup import (
    FeatureInvocation,
    FeatureRetirement,
    UserFeatureInvocation,
    VMFeatureInvocation,
    WorkspaceFeatureInvocation,
)
from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
from agentworks.env.entry import EnvEntry, SecretEnvEntry
from agentworks.env.identity import LAUNCH_IDENTITY_ENV, ResourceContext
from agentworks.env.merge import EmittedEnv
from agentworks.errors import ConfigError, ExternalError, StateError
from agentworks.execution.envelope import MAX_STRING_BYTES
from agentworks.feature_setup.emission import accepted_emission
from agentworks.feature_setup.inputs import FeatureInputs
from agentworks.feature_setup.model import MAX_EMITTED_HINTS, MAX_HINT_BYTES, FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import read_feature_setup, write_feature_setup
from agentworks.origin import Origin
from agentworks.owner_setup.lifecycle import OwnerSetupPlan, withdraw_outdated_emissions
from agentworks.owner_setup.outcomes import Redactor, SetupFailure
from agentworks.resources.graph import DisabledMark
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.secrets.base import SecretDecl
from tests.feature_fixtures import DoubleConfig, DoubleFeature, doubles, operations
from tests.nested_locks_support import run_feature_setup_held
from tests.secret_target_support import authored_target
from tests.vm_access_support import Admin, RecordingVMAccess

if TYPE_CHECKING:
    from agentworks.db import Database
    from agentworks.feature_setup.model import FeatureComponent

__all__ = ["doubles"]

_COMPONENTS = ["vm", "admin", "agent", "workspace"]
_VALUES = {
    "scope-secret": "scope-private",
    "token-secret": "token-private",
    "env-secret": "env-private",
    # A secret whose value is a valid env name.
    "name-secret": "SECRET_AS_NAME",
}


def _activations(**configs: dict[str, Any]) -> dict[str, CapabilityConfig]:
    return {name: CapabilityConfig.model_validate(config) for name, config in configs.items()}


def _env(**values: Any) -> dict[str, EnvEntry]:
    return {key: EnvEntry.model_validate(value) for key, value in values.items()}


def _registry(*, disabled: bool = False) -> Registry:
    """A finalized registry holding the double's row, disabled as a turned-off plugin leaves it when asked."""
    registry = Registry.empty()
    origin = Origin.built_in(source="fixture")
    registry.add("harness-integration", "shell", HarnessIntegrationEntry("shell", origin), origin)
    registry.add("feature", "double", FeatureEntry("double", origin), origin)
    registry.add("secret", "scope-secret", SecretDecl(name="scope-secret", description="Scope env secret"), origin)
    marks = {("feature", "double"): DisabledMark(reason="fixture", source="fixture")} if disabled else {}
    registry.finalize(enablement_sources=[lambda resources: marks])
    return registry


class Case:
    """One owner component with its scope env, run through the engine."""

    def __init__(self, db: Database, component: FeatureComponent) -> None:
        self.db = db
        self.component = component
        self.kind = "vm" if component in ("vm", "admin") else component
        self.vm = db.get_vm("box") or db.insert_vm("box", site="local", hostname="box", admin_username="admin")
        self.access = RecordingVMAccess([], Admin())
        self.context = ResourceContext(vm_name="box", platform="fixture", site="local", user="worker")
        self.target = authored_target(vm=_env(SCOPE="scope-value", SCOPE_SECRET={"secret": "scope-secret"}))
        self.failures: list[SetupFailure] = []
        self.ancestors = EmittedEnv()

    def inputs(self, activations: dict[str, CapabilityConfig]) -> FeatureInputs:
        return FeatureInputs(self.kind, "owner", self.component, activations, self.target)  # type: ignore[arg-type]

    def run(
        self, activations: dict[str, CapabilityConfig], *, buffered: bool = False, registry: Any = None
    ) -> FeatureSetupState:
        inputs = self.inputs(activations)
        common: dict[str, Any] = {
            "vm": self.vm,
            "access": self.access,
            "files": self.access.files(),
            # The engine composes each entry's environment itself.
            "environment": {},
            "redactor": Redactor(_VALUES.values()),
        }
        invocation: FeatureInvocation
        if inputs.facet == "vm":
            invocation = VMFeatureInvocation(**common)
        elif inputs.facet == "workspace":
            invocation = WorkspaceFeatureInvocation(
                **common, workspace_name="owner", root="/work/owner", linux_group="workspace"
            )
        else:
            invocation = UserFeatureInvocation(**common, username="worker", home="/home/worker")
        return run_feature_setup_held(
            self.db,
            Mock() if registry is None else registry,
            inputs,
            invocation,
            admin_files=self.access.files(),
            values=_VALUES,
            context=self.context,
            ancestors=self.ancestors,
            operation="fixture-setup",
            failures=self.failures,
            buffered=buffered,
        )

    def withdraw(self, activations: dict[str, CapabilityConfig]) -> None:
        """What an owning reinit does with ``activations`` under its lock, before its files step."""
        plan = OwnerSetupPlan(self.kind, "owner", self.component, self.inputs(activations), None)  # type: ignore[arg-type]
        withdraw_outdated_emissions(self.db, _registry(), (plan,), operation="fixture-setup")

    def records(self) -> tuple[FeatureRecord, ...]:
        return read_feature_setup(self.db, self.kind, "owner").of(self.component)  # type: ignore[arg-type]


@pytest.fixture
def case(db: Database, doubles: type[DoubleFeature], component: FeatureComponent) -> Case:
    return Case(db, component)


@pytest.mark.parametrize("component", _COMPONENTS)
def test_each_facet_runs_its_own_operation_with_its_owner_identity(case: Case, component: str) -> None:
    case.run(_activations(double={}))
    (observed,) = DoubleFeature.observed
    facet = {"vm": "vm", "admin": "user", "agent": "user", "workspace": "workspace"}[component]
    assert observed.operation == f"{facet}_init" and observed.owner == (case.kind, "owner")
    expected = {"vm": VMFeatureInvocation, "user": UserFeatureInvocation, "workspace": WorkspaceFeatureInvocation}
    assert type(observed.invocation) is expected[facet]
    (record,) = case.records()
    assert record.complete and not record.pending_retirement
    assert case.failures == []


@pytest.mark.parametrize("component", ["agent"])
def test_scope_env_private_env_and_secrets_reach_only_their_own_invocation(case: Case) -> None:
    case.run(
        _activations(
            double={
                "token": "token-secret",
                "env": {
                    "PRIVATE": {"secret": "env-secret"},
                    "HOME_DIR": "${agw:user_home_dir}/x",
                    "SCOPE": "shadow",
                    "AGENTWORKS_VM": "forged",
                },
            },
            second={},
        )
    )
    first, second = (cast("FeatureInvocation", item.invocation) for item in DoubleFeature.observed)

    # Both inherit the scope env, with core's identity values.
    for invocation in (first, second):
        assert invocation.environment["SCOPE"] == "scope-value"
        assert invocation.environment["SCOPE_SECRET"] == "scope-private"
        assert invocation.environment["AGENTWORKS_VM"] == "box"

    # Private env is rendered beside the scope env and no request forwards it by default.
    assert first.private_environment == {"PRIVATE": "env-private", "HOME_DIR": "/home/worker/x", "SCOPE": "shadow"}
    assert first.request_environment() == dict(first.environment)
    assert "env-private" not in first.request_environment().values()
    assert first.request_environment({"TOKEN": first.private_environment["PRIVATE"]})["TOKEN"] == "env-private"
    assert second.private_environment == {}

    # Each invocation holds only its own activation's secrets.
    assert first.secrets == {"token-secret": "token-private", "env-secret": "env-private"}
    assert second.secrets == {}
    # A value narrowed out of ``secrets`` is still redacted.
    assert "scope-private" not in second.redactor.sanitize("leaked scope-private")


@pytest.mark.parametrize("component", ["agent"])
def test_a_reserved_name_in_private_env_resolves_no_secret_and_renders_no_template(case: Case) -> None:
    reserved = {"AGENTWORKS_A": {"secret": "never-resolved"}, "AGENTWORKS_B": "${agw:session_name}"}
    activations = _activations(double={"env": {**reserved, "KEPT": "x"}})
    inputs = case.inputs(activations)
    assert [decl.name for decl in inputs.secret_declarations(_registry())] == ["scope-secret"]
    inputs.validate_context(_registry(), {"vm_name": "box"})
    case.run(activations)
    (observed,) = DoubleFeature.observed
    assert cast("FeatureInvocation", observed.invocation).private_environment == {"KEPT": "x"}
    assert case.failures == []


@pytest.mark.parametrize("component", ["agent"])
def test_no_private_value_reaches_applied_state(case: Case, db: Database) -> None:
    case.run(
        _activations(
            double={
                "token": "token-secret",
                "label": "kept",
                "env": {"A": "literal-private", "B": {"secret": "env-secret"}},
            }
        )
    )
    (record,) = case.records()
    assert record.config == DoubleConfig(token="token-secret", label="kept").model_dump(
        mode="json", exclude={"env", "files"}
    )
    stored = "".join(str(item.payload.value) for item in db.instance_state.get_applied_slices("agent", "owner"))
    assert "literal-private" not in stored and "env-private" not in stored and "token-private" not in stored


@pytest.mark.parametrize("component", ["agent"])
def test_features_run_in_declaration_order_and_records_follow_it(case: Case) -> None:
    case.run(_activations(second={}, double={}))
    assert operations() == [("second", "user_init"), ("double", "user_init")]
    assert [record.feature for record in case.records()] == ["second", "double"]
    DoubleFeature.observed.clear()
    case.run(_activations(double={}, second={}))
    assert operations() == [("double", "user_init"), ("second", "user_init")]
    assert [record.feature for record in case.records()] == ["double", "second"]


@pytest.mark.parametrize("component", ["vm", "agent"])
def test_reinit_converges_on_the_same_record(case: Case) -> None:
    first = case.run(_activations(double={"label": "a"}))
    second = case.run(_activations(double={"label": "a"}))
    assert first == second and len(DoubleFeature.observed) == 2
    case.run(_activations(double={"label": "b"}))
    assert case.records()[0].config["label"] == "b"


@pytest.mark.parametrize("component", ["agent"])
def test_an_init_receives_the_config_that_last_completed(case: Case) -> None:
    case.run(_activations(double={"label": "a", "env": {"A": "x"}}))
    case.run(_activations(double={"label": "b", "fail": "refused"}))
    assert case.records()[0].config["label"] == "a" and not case.records()[0].complete
    case.run(_activations(double={"label": "b"}))
    priors = [cast("FeatureInvocation", item.invocation).prior_config for item in DoubleFeature.observed]
    assert priors == [None, DoubleConfig(label="a"), DoubleConfig(label="a")]
    assert case.records()[0].config["label"] == "b" and case.records()[0].complete


@pytest.mark.parametrize("component", ["agent"])
def test_a_retirement_after_a_failed_change_receives_the_config_that_last_completed(case: Case) -> None:
    case.run(_activations(double={"label": "a"}))
    case.run(_activations(double={"label": "b", "fail": "refused"}))
    case.failures.clear()
    case.run({})
    retirement = cast("FeatureRetirement", DoubleFeature.observed[-1].invocation)
    assert DoubleFeature.observed[-1].operation == "user_retire"
    assert retirement.prior_config == DoubleConfig(label="a")
    assert case.records() == () and case.failures == []


@pytest.mark.parametrize("component", _COMPONENTS)
@pytest.mark.parametrize("problem", ["unknown-field", "unimplemented", "unresolved-secret"])
def test_every_activation_is_bound_before_the_first_runs(case: Case, problem: str, monkeypatch) -> None:
    bad: dict[str, Any] = {"unknown": 1} if problem == "unknown-field" else {}
    if problem == "unimplemented":
        monkeypatch.setattr(DoubleFeature, "implements", classmethod(lambda cls, facet: cls.name != "second"))
    if problem == "unresolved-secret":
        bad = {"token": "never-resolved"}
    with pytest.raises((ConfigError, StateError)):
        case.run(_activations(double={}, second=bad))
    assert DoubleFeature.observed == [] and case.records() == () and case.failures == []
    assert case.access.requests() == []


@pytest.mark.parametrize("component", ["agent"])
def test_a_fresh_owner_buffers_its_records(case: Case) -> None:
    state = case.run(_activations(double={}), buffered=True)
    assert [record.feature for record in state.records] == ["double"] and state.records[0].complete
    assert case.records() == ()


@pytest.mark.parametrize("component", ["agent"])
def test_reported_incomplete_setup_is_recorded_without_failing(case: Case) -> None:
    case.run(_activations(double={"incomplete": "needs token-private attention"}))
    (record,) = case.records()
    assert not record.complete and len(record.incomplete_reasons) == 1
    assert "token-private" not in record.incomplete_reasons[0]
    assert case.failures == []
    # The next attempt starts from no reasons.
    case.run(_activations(double={}))
    assert case.records()[0].complete and case.records()[0].incomplete_reasons == ()


# -- Emitted env --------------------------------------------------------------


def _environments() -> dict[str, dict[str, str]]:
    """The scope env each observed operation received, by feature."""
    return {
        item.feature: dict(cast("FeatureInvocation", item.invocation).environment) for item in DoubleFeature.observed
    }


@pytest.mark.parametrize("component", _COMPONENTS)
def test_emitted_env_is_stored_and_reaches_only_the_features_declared_after(case: Case) -> None:
    case.run(_activations(double={"emit_env": {"FROM_FIRST": "one"}}, second={"emit_env": {"FROM_SECOND": "two"}}))
    first, second = case.records()
    assert first.complete and first.emitted_env == {"FROM_FIRST": "one"}
    assert second.emitted_env == {"FROM_SECOND": "two"}
    seen = _environments()
    assert seen["second"]["FROM_FIRST"] == "one"
    assert "FROM_FIRST" not in seen["double"]

    # An identical run behaves alike: the first never sees what the second emitted last time.
    DoubleFeature.observed.clear()
    case.run(_activations(double={"emit_env": {"FROM_FIRST": "one"}}, second={"emit_env": {"FROM_SECOND": "two"}}))
    assert "FROM_SECOND" not in _environments()["double"]


@pytest.mark.parametrize("component", ["admin", "agent", "workspace"])
def test_env_emitted_on_the_vm_reaches_an_inner_owners_features_until_one_emits_the_name(case: Case) -> None:
    case.ancestors = EmittedEnv(vm={"OUTER": "from-vm"})
    case.run(_activations(double={"emit_env": {"OUTER": "inner"}}, second={}))
    seen = _environments()
    assert seen["double"]["OUTER"] == "from-vm"
    assert seen["second"]["OUTER"] == "inner"


@pytest.mark.parametrize("component", _COMPONENTS)
def test_authored_env_beats_emitted_env_of_its_own_scope_and_loses_to_an_inner_scopes(case: Case) -> None:
    case.run(_activations(double={"emit_env": {"SCOPE": "emitted", "SCOPE_SECRET": "emitted"}}, second={}))
    later = _environments()["second"]
    # The case authors both names on the VM, one as a literal and one as a secret.
    expected = ("scope-value", "scope-private") if case.component == "vm" else ("emitted", "emitted")
    assert (later["SCOPE"], later["SCOPE_SECRET"]) == expected


@pytest.mark.parametrize("component", ["agent"])
def test_a_failed_run_keeps_the_last_emission_for_later_features_and_readers(case: Case) -> None:
    case.run(_activations(double={"emit_env": {"NAME": "kept"}}, second={}))
    DoubleFeature.observed.clear()
    case.run(_activations(double={"emit_env": {"NAME": "new"}, "fail": "refused"}, second={}))
    first, _ = case.records()
    assert not first.complete and first.emitted_env == {"NAME": "kept"}
    assert _environments()["second"]["NAME"] == "kept"


@pytest.mark.parametrize("component", ["agent"])
def test_a_success_that_reports_incomplete_still_replaces_the_emission(case: Case) -> None:
    case.run(_activations(double={"emit_env": {"NAME": "old", "GONE": "x"}}))
    case.run(_activations(double={"emit_env": {"NAME": "new"}, "incomplete": "half done"}))
    (record,) = case.records()
    assert not record.complete and record.emitted_env == {"NAME": "new"}


@pytest.mark.parametrize("component", ["agent"])
def test_a_later_feature_wins_a_shared_name_and_the_operation_warns(case: Case, captured_output: Any) -> None:
    case.run(_activations(double={"emit_env": {"NAME": "first"}}, second={"emit_env": {"NAME": "second"}}))
    state = read_feature_setup(case.db, "agent", "owner")
    assert state.emitted_env("agent") == {"NAME": "second"}
    assert state.emitters("agent")["NAME"].feature == "second"
    assert len(captured_output.warnings) == 1
    # An identical run repeats nothing: the standing collision is what env show reports.
    case.run(_activations(double={"emit_env": {"NAME": "first"}}, second={"emit_env": {"NAME": "second"}}))
    assert len(captured_output.warnings) == 1
    # Reversing the declaration order changes the winner, which is news again.
    case.run(_activations(second={"emit_env": {"NAME": "second"}}, double={"emit_env": {"NAME": "first"}}))
    assert len(captured_output.warnings) == 2


@pytest.mark.parametrize("component", ["agent"])
def test_a_shared_name_is_warned_of_even_when_the_operation_then_aborts(
    case: Case, captured_output: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agentworks.feature_setup import dispatch
    from agentworks.feature_setup.state import write_feature_setup as stored

    def store_then_abort(db: Any, kind: str, name: str, state: Any, **kwargs: Any) -> None:
        stored(db, kind, name, state, **kwargs)
        if sum("NAME" in record.emitted_env for record in state.records) == 2:
            raise RuntimeError("aborted after the collision was stored")

    activations = _activations(double={"emit_env": {"NAME": "first"}}, second={"emit_env": {"NAME": "second"}})
    monkeypatch.setattr(dispatch, "write_feature_setup", store_then_abort)
    with pytest.raises(RuntimeError):
        case.run(activations)
    assert len(captured_output.warnings) == 1
    # The next run finds the collision already standing, so the aborted one had to be the one to say it.
    monkeypatch.setattr(dispatch, "write_feature_setup", stored)
    case.run(activations)
    assert len(captured_output.warnings) == 1


@pytest.mark.parametrize("component", ["agent"])
@pytest.mark.parametrize(
    "emission",
    [
        {"emit_env": {"TOKEN": "token-private"}},
        {"env": {"PRIVATE": {"secret": "name-secret"}}, "emit_env": {"SECRET_AS_NAME": "value"}},
        {"emit_env": {"AGENTWORKS_VM": "forged"}},
        {"emit_env": {"_AGW_RUN_ID": "forged"}},
        {"emit_env": {"NOT A NAME": "value"}},
        {"emit_env": {"NUL": "a\0b"}},
        {"emit_env": {"BIG": "x" * (MAX_STRING_BYTES + 1)}},
        {"emit_hints": {"Not A Name": "text"}},
        {"emit_hints": {"note": "  \n"}},
        {"emit_hints": {"note": "a\0b"}},
        {"emit_hints": {"note": "x" * (MAX_HINT_BYTES + 1)}},
        {"emit_hints": {"token-private": "text"}},
        {"emit_hints": {"note": "token-private"}},
        {"emit_hints": {f"note-{index}": "text" for index in range(MAX_EMITTED_HINTS + 1)}},
    ],
    ids=[
        "secret-value",
        "secret-name",
        "identity-name",
        "launch-name",
        "bad-name",
        "nul",
        "oversized",
        "hint-name",
        "blank-hint",
        "nul-hint",
        "oversized-hint",
        "secret-hint-name",
        "secret-hint-text",
        "too-many-hints",
    ],
)
def test_an_emission_core_cannot_accept_fails_its_entry_and_stores_nothing(case: Case, emission: dict) -> None:
    case.run(_activations(double={"emit_env": {"NAME": "kept"}, "emit_hints": {"kept": "text"}}, second={}))
    case.run(_activations(double={"token": "token-secret", **emission}, second={}))
    first, second = case.records()
    assert not first.complete
    # Nothing of the refused emission was stored, and what the record held is kept.
    assert (first.emitted_env, first.emitted_hints) == ({"NAME": "kept"}, {"kept": "text"})
    assert second.complete
    assert [(failure.kind, failure.entry) for failure in case.failures] == [("feature", "double")]


@pytest.mark.parametrize("component", ["agent"])
def test_emitted_hints_are_stored_as_captured_text_and_replaced_by_each_success(case: Case) -> None:
    case.run(_activations(double={"emit_hints": {"note": "line one\r\nline two", "gone": "x"}}))
    assert case.records()[0].emitted_hints == {"note": "line one\nline two", "gone": "x"}
    case.run(_activations(double={"emit_hints": {"note": "new"}}))
    assert case.records()[0].emitted_hints == {"note": "new"}


@pytest.mark.parametrize("component", _COMPONENTS)
def test_an_activation_may_name_a_secret_its_config_names_and_a_workspaces_none(case: Case, component: str) -> None:
    naming = {
        "token": "token-secret",
        "emit_secrets": {"TOKEN": "token-secret"},
    }
    case.run(_activations(double=naming, second={}))
    first, second = case.records()
    environment = cast("Any", DoubleFeature.observed[-1].invocation).environment
    if component == "workspace":
        # Nothing runs a workspace facet again, so a name it stored could never be replaced.
        assert not first.complete and first.emitted_env == {} and "TOKEN" not in environment
        return
    assert first.complete and second.complete
    assert first.emitted_env == {"TOKEN": SecretEnvEntry(secret="token-secret")}
    # The next feature sees the value, and is not handed the secret as its own.
    assert environment["TOKEN"] == "token-private"


@pytest.mark.parametrize("component", ["agent"])
@pytest.mark.parametrize("private", ["env", "files"])
def test_an_emission_may_not_name_a_secret_given_only_as_a_private_input(case: Case, private: str) -> None:
    given = {private: {"PRIVATE": {"secret": "env-secret"}}, "emit_secrets": {"NAME": "env-secret"}}
    case.run(_activations(double=given))
    (record,) = case.records()
    assert not record.complete and record.emitted_env == {}
    # Naming the same secret in a config field is the operator's choice to share it.
    case.run(_activations(double={**given, "token": "env-secret"}))
    (record,) = case.records()
    assert record.complete and record.emitted_env == {"NAME": SecretEnvEntry(secret="env-secret")}


@pytest.mark.parametrize("component", ["agent"])
@pytest.mark.parametrize("named", ["scope-secret", "undeclared", "token-private"])
def test_a_secret_the_activation_was_not_given_is_refused_without_quoting_what_was_named(
    case: Case, named: str
) -> None:
    case.run(_activations(double={"token": "token-secret", "emit_secrets": {"NAME": named}}))
    (record,) = case.records()
    assert not record.complete and record.emitted_env == {}
    (failure,) = case.failures
    assert named not in str(failure)


@pytest.mark.parametrize("component", ["agent"])
def test_a_value_the_operator_also_keeps_as_another_secret_is_accepted(case: Case) -> None:
    case.run(_activations(double={"token": "token-secret", "emit_env": {"NAME": "scope-private"}}))
    assert case.records()[0].emitted_env == {"NAME": "scope-private"}


@pytest.mark.parametrize("env", [{"NAME": 1}, {1: "value"}, ["NAME"]])
def test_an_emission_that_is_not_text_by_name_is_refused(env: Any) -> None:
    with pytest.raises(StateError):
        accepted_emission(FeatureEmission(env=env), (), nameable=())
    with pytest.raises(StateError):
        accepted_emission(FeatureEmission(hints=env), (), nameable=())


@pytest.mark.parametrize("name", ["NOT A NAME", "AGENTWORKS_VM", min(LAUNCH_IDENTITY_ENV), "SECRET_AS_NAME"])
def test_an_entry_that_names_a_secret_is_held_to_the_same_env_names(name: str) -> None:
    emission = FeatureEmission(env={name: SecretEnvEntry(secret="token-secret")})
    with pytest.raises(StateError):
        accepted_emission(emission, _VALUES.values(), nameable=("token-secret",))


@pytest.mark.parametrize("component", ["agent"])
def test_a_value_that_only_contains_a_secret_is_the_authors_contract_not_refused(case: Case) -> None:
    case.run(_activations(double={"emit_env": {"NAME": "prefix-token-private"}}))
    assert case.records()[0].complete


# -- What is withdrawn before the files step ----------------------------------

_KEPT = {"kept.conf": {"text": "one\n"}}
_MOVED = {"kept.conf": {"text": "two\n"}}
_EMISSION: dict[str, Any] = {"emit_env": {"NAME": "first"}, "emit_hints": {"note": "first"}}


@pytest.mark.parametrize("component", ["agent"])
@pytest.mark.parametrize(
    ("before", "after", "withdrawn"),
    [
        ({"keep": _KEPT}, {"keep": _KEPT}, False),
        ({"keep": _KEPT}, {"keep": _KEPT, "env": {"PRIVATE": "new"}, "files": {"key": {"text": "new"}}}, False),
        ({"keep": _KEPT}, {"keep": _MOVED}, True),
        ({"keep": _KEPT}, {"keep": _KEPT, "label": "changed"}, True),
        ({"keep": _KEPT}, {}, True),
        ({}, {"keep": _KEPT}, True),
        ({}, {"label": "changed"}, False),
        ({}, None, True),
    ],
    ids=[
        "unchanged",
        "private-inputs-changed",
        "file-changed",
        "other-field-changed",
        "file-dropped",
        "file-added",
        "never-kept-files",
        "activation-dropped",
    ],
)
def test_an_emission_a_changed_file_can_outdate_is_withdrawn_and_only_success_restores_it(
    case: Case, monkeypatch, before: dict[str, Any], after: dict[str, Any] | None, withdrawn: bool
) -> None:
    case.run(_activations(double={**before, **_EMISSION}, second=_EMISSION))
    recorded = case.records()
    desired = _activations(**({} if after is None else {"double": {**after, **_EMISSION}}), second=_EMISSION)

    case.withdraw(desired)

    first, second = case.records()
    assert second == recorded[1], "another feature's record stands"
    if withdrawn:
        assert not first.complete and (first.emitted_env, first.emitted_hints) == ({}, {})
    else:
        assert first == recorded[0]
    assert first.config == recorded[0].config
    if after is None:
        return

    with monkeypatch.context() as patch:
        # Failing from outside the config, as a rotated secret that is refused does.
        patch.setattr(DoubleFeature, "_init", Mock(side_effect=ExternalError("refused")))
        case.run(desired)
    assert case.records()[0].emitted_env == ({} if withdrawn else {"NAME": "first"})
    case.run(desired)
    assert case.records()[0].complete and case.records()[0].emitted_env == {"NAME": "first"}


@pytest.mark.parametrize("component", ["agent"])
def test_an_emission_whose_recorded_config_no_longer_validates_is_withdrawn(case: Case) -> None:
    # What it kept at the scope cannot be told, so its emission is not trusted.
    stored = FeatureRecord(component="agent", feature="double", config={"gone": 1}, emitted_env={"NAME": "old"})
    write_feature_setup(case.db, "agent", "owner", FeatureSetupState(records=(stored,)), operation="fixture")
    case.withdraw(_activations(double={}))
    assert case.records()[0].emitted_env == {}


# -- Retirement ---------------------------------------------------------------


@pytest.mark.parametrize("component", ["vm", "admin", "agent"])
def test_a_dropped_activation_retires_after_desired_features_with_its_applied_config(case: Case) -> None:
    case.run(_activations(double={"label": "applied", "token": "token-secret", "env": {"A": "x"}}, second={}))
    DoubleFeature.observed.clear()
    case.run(_activations(second={}))
    facet = "vm" if case.component == "vm" else "user"
    assert operations() == [("second", f"{facet}_init"), ("double", f"{facet}_retire")]
    retirement = cast("FeatureRetirement", DoubleFeature.observed[1].invocation)
    assert retirement.prior_config == DoubleConfig(label="applied", token="token-secret")
    # A retirement inherits the scope env and receives no secrets.
    assert retirement.environment["SCOPE"] == "scope-value" and retirement.secrets == {}
    assert [record.feature for record in case.records()] == ["second"]
    assert case.failures == []


@pytest.mark.parametrize("component", ["agent"])
def test_dropped_activations_retire_in_their_prior_order(case: Case) -> None:
    case.run(_activations(second={}, double={}))
    DoubleFeature.observed.clear()
    case.run({})
    assert operations() == [("second", "user_retire"), ("double", "user_retire")]
    assert case.records() == ()


@pytest.mark.parametrize("component", ["agent"])
def test_a_failed_retirement_stays_pending_and_is_retried(case: Case) -> None:
    case.run(_activations(double={"fail": "cannot undo token-private"}))
    assert [failure.entry for failure in case.failures] == ["double"]
    case.failures.clear()
    case.run({})
    (record,) = case.records()
    assert record.pending_retirement and not record.complete
    assert "token-private" not in " ".join(record.incomplete_reasons)
    assert [(failure.kind, failure.entry) for failure in case.failures] == [("feature", "double")]
    DoubleFeature.observed.clear()
    case.run({})
    assert operations() == [("double", "user_retire")]


@pytest.mark.parametrize("component", ["agent"])
def test_a_retirement_that_stays_pending_no_longer_emits(case: Case) -> None:
    emitting = {"emit_env": {"NAME": "value"}, "emit_hints": {"note": "text"}, "incomplete": "cannot finish"}
    case.run(_activations(double=emitting, second={}))
    assert case.records()[0].emitted_env == {"NAME": "value"}
    DoubleFeature.observed.clear()
    case.run(_activations(second={}))
    _, retiring = case.records()
    assert retiring.pending_retirement and retiring.emitted_env == {} and retiring.emitted_hints == {}
    # The emission ended before the retire operation ran, and the desired feature ran without it.
    assert all("NAME" not in environment for environment in _environments().values())


@pytest.mark.parametrize("component", ["agent"])
@pytest.mark.parametrize("obstacle", ["disabled", "config", "no-retire"])
def test_a_retirement_that_cannot_run_stays_pending_without_failing(
    case: Case, obstacle: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    case.run(_activations(double={"label": "applied"}))
    DoubleFeature.observed.clear()
    registry = None
    if obstacle == "disabled":
        # A registry whose feature row is disabled, as a plugin the operator turned off leaves it.
        registry = _registry(disabled=True)
    elif obstacle == "no-retire":
        # A later version of the feature that dropped its user facet.
        for operation in ("user_init", "user_retire"):
            monkeypatch.setattr(DoubleFeature, operation, getattr(Feature, operation))
    else:
        stored = read_feature_setup(case.db, "agent", "owner").records[0]
        write_feature_setup(
            case.db,
            "agent",
            "owner",
            FeatureSetupState(records=(stored.model_copy(update={"config": {"no_longer_a_field": True}}),)),
            operation="fixture",
        )
    case.run({}, registry=registry)
    (record,) = case.records()
    assert record.pending_retirement and record.incomplete_reasons
    assert DoubleFeature.observed == [] and case.failures == []


@pytest.mark.parametrize("component", ["workspace"])
def test_a_workspace_activation_is_never_retired(case: Case) -> None:
    case.run(_activations(double={}))
    DoubleFeature.observed.clear()
    case.run({})
    assert DoubleFeature.observed == [] and [record.feature for record in case.records()] == ["double"]


@pytest.mark.parametrize("component", ["vm"])
def test_one_owners_components_keep_separate_records(case: Case, db: Database) -> None:
    case.run(_activations(double={"label": "vm"}))
    admin = Case(db, "admin")
    admin.run(_activations(double={"label": "admin"}))
    assert [(r.component, r.config["label"]) for r in read_feature_setup(db, "vm", "owner").records] == [
        ("vm", "vm"),
        ("admin", "admin"),
    ]
    admin.run({})
    assert [r.component for r in read_feature_setup(db, "vm", "owner").records] == ["vm"]
