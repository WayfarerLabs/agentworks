"""Ordered feature setup with retirement, recorded as it goes.

This loop deliberately repeats the harness engine's rules
(``agentworks.harness_setup.dispatch.run_setup``) at a smaller size rather
than sharing a skeleton with it: bind before the first mutation, a
provisional record per entry, retire in prior order, and buffered records
on a fresh owner until its row commits. The harness loop interleaves
artifact routing with those rules at every phase. What the two share
outright is in ``agentworks.owner_setup.outcomes``.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, cast

from agentworks import output
from agentworks.capabilities.feature import feature_for
from agentworks.capabilities.feature.base import RETIRED_FEATURE_FACETS, Feature
from agentworks.capabilities.feature.setup import (
    FeatureInvocation,
    UserFeatureInvocation,
    UserFeatureRetirement,
    VMFeatureInvocation,
    VMFeatureRetirement,
    WorkspaceFeatureInvocation,
)
from agentworks.errors import AgentworksError, ConfigError, StateError
from agentworks.feature_setup.emission import accepted_emission
from agentworks.feature_setup.inputs import applied_config
from agentworks.feature_setup.model import EMITTED_SCOPE, FeatureRecord, FeatureSetupState
from agentworks.feature_setup.private_files import private_files_on_vm
from agentworks.feature_setup.state import read_feature_setup, write_feature_setup
from agentworks.owner_setup.outcomes import (
    RECOVERABLE_SETUP_ERRORS,
    SetupFailure,
    SetupInfrastructureFailure,
    collect_setup_failure,
    setup_repair_hint,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import BaseModel

    from agentworks.db import Database
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedEnv, EmittedValue
    from agentworks.execution.files import Files
    from agentworks.feature_setup.inputs import FeatureInputs
    from agentworks.native_locks import LockRequest, NativeLockSet
    from agentworks.resources.registry import Registry

_KIND = "feature"


def feature_setup_request(invocation: FeatureInvocation) -> LockRequest:
    """The lock an owner's feature setup needs: its account, its workspace, or for the VM facet the vm."""
    from agentworks.native_locks import LockRequest, account_entity, vm_entity, workspace_entity

    vm = invocation.vm.name
    if isinstance(invocation, UserFeatureInvocation):
        return LockRequest(exclusive=(account_entity(vm, invocation.username),))
    if isinstance(invocation, WorkspaceFeatureInvocation):
        return LockRequest(exclusive=(workspace_entity(vm, invocation.workspace_name),))
    return LockRequest(exclusive=(vm_entity(vm),))


def run_feature_setup(
    db: Database,
    registry: Registry,
    inputs: FeatureInputs,
    invocation: FeatureInvocation,
    *,
    admin_files: Files,
    values: Mapping[str, str],
    context: ResourceContext,
    ancestors: EmittedEnv,
    operation: str,
    failures: list[SetupFailure],
    buffered: bool = False,
    held: NativeLockSet,
    log_warning: Callable[[str], None] | None = None,
) -> FeatureSetupState:
    """Run desired features in declaration order, then retire dropped ones in their prior order.

    ``invocation`` carries what every entry of this component shares: its
    execution, redactor and identity. Each entry receives a copy with its
    own private env and files, its own secrets from ``values``, its own
    incomplete-setup report, and its own ``environment``, which replaces
    the invocation's: the scope env composed with what features emitted.
    ``ancestors`` is the env emitted at the scopes outside this one. At
    this scope an entry sees the env of the features declared before it,
    this run's from one that succeeded and the one its record still holds
    from one that failed, and never a later feature's from an earlier run, so two
    identical runs behave alike. A retirement sees every desired
    feature's. ``admin_files`` is the VM admin's access, which only creates
    the directory private files go in. ``log_warning`` writes to the
    operation log, which records each failed feature's reason.

    A fresh owner's caller passes ``buffered`` and commits the returned
    state with its owner row; an existing owner's records are written as
    each entry settles. A recoverable failure of one entry is recorded,
    joins ``failures`` and leaves the others to run; core's own failures
    inside an entry and anything else abort.

    Setup runs under its owner's lock (:func:`feature_setup_request`), in
    the caller's ``held`` set, which must cover it; it acquires nothing.
    """
    expected = {"vm": VMFeatureInvocation, "user": UserFeatureInvocation, "workspace": WorkspaceFeatureInvocation}
    facet = inputs.facet
    if not isinstance(invocation, expected[facet]):
        raise StateError("feature setup invocation does not match its facet")
    held.require(feature_setup_request(invocation), database_path=db.path)
    remediation = setup_repair_hint(inputs.component, inputs.name)
    owner = f"{inputs.component}/{inputs.name}"

    # Validate and bind the complete activation map before its first mutation.
    bound = inputs.bind(registry)
    for feature in bound.values():
        if any(name not in values for name in feature.secret_names()):
            raise StateError("feature setup received an unresolved config secret")
    private = {name: inputs.private_environment(name, feature, values, context) for name, feature in bound.items()}

    state = read_feature_setup(db, inputs.kind, inputs.name)
    prior = {record.feature: record for record in state.of(inputs.component)}
    retiring = [name for name in prior if name not in bound] if facet in RETIRED_FEATURE_FACETS else []
    if not bound and not retiring:
        return state
    others = tuple(record for record in state.records if record.component != inputs.component)
    # This component's records are rewritten in declaration order, with retirements after them.
    order = (*bound, *retiring)
    mine = {name: prior[name] for name in order if name in prior}

    def settle(name: str, record: FeatureRecord | None) -> None:
        """Record one entry's new evidence, or with ``None`` forget the entry."""
        nonlocal state
        if record is None:
            mine.pop(name, None)
        else:
            mine[name] = record
        state = FeatureSetupState(records=(*others, *(mine[item] for item in order if item in mine)))
        if not buffered:
            write_feature_setup(db, inputs.kind, inputs.name, state, operation=operation)

    def reporter(name: str) -> Callable[[str], None]:
        def report_incomplete(reason: str) -> None:
            if not isinstance(reason, str) or not reason.strip():
                raise StateError("feature returned an invalid incomplete-setup reason")
            current = mine[name]
            try:
                reason = invocation.redactor.sanitize(reason) or "Feature reported incomplete setup."
                if reason not in current.incomplete_reasons:
                    settle(
                        name,
                        current.model_copy(update={"incomplete_reasons": (*current.incomplete_reasons, reason)}),
                    )
                output.warn(f"Feature setup for {owner} via {name}: {reason.rstrip('.')}. {remediation}")
            except Exception as error:
                raise SetupInfrastructureFailure(error) from error

        return report_incomplete

    def fail(name: str, error: AgentworksError, *, retirement: bool) -> None:
        def record(reason: str) -> None:
            current = mine[name]
            settle(
                name,
                current.model_copy(
                    update={
                        "complete": False,
                        "pending_retirement": retirement,
                        "incomplete_reasons": (*current.incomplete_reasons, reason),
                    }
                ),
            )

        collect_setup_failure(
            failures,
            error,
            owner_kind=inputs.kind,
            owner_name=inputs.name,
            facet=facet,
            kind=_KIND,
            entry=name,
            repair=remediation,
            redactor=invocation.redactor,
            record=record,
            log_warning=log_warning,
        )

    def environment(earlier: tuple[str, ...]) -> dict[str, str]:
        """The scope env for an entry that runs after ``earlier``, the desired features declared before it."""
        own = {key: value for item in earlier for key, value in mine[item].emitted_env.items()}
        emitted = ancestors.with_scope(EMITTED_SCOPE[inputs.component], own, owner=(inputs.kind, inputs.name))
        return inputs.environment(values, context, emitted)

    try:
        for position, (name, feature) in enumerate(bound.items()):
            previous = prior.get(name)
            attempted = applied_config(feature.config)
            # Until this attempt completes, an existing record keeps the config it holds, and its emission
            # less any secret name the activation has dropped. A failed init undoes what it added, so they
            # still describe what is on the VM. An init that succeeded and then returned an emission core
            # refuses is recorded the same way, although its own effect may be on the VM: the next
            # successful run replaces both.
            # An emission that a changed scope file may have outdated is already withdrawn from the
            # record (``owner_setup.lifecycle.withdraw_outdated_emissions``).
            settle(
                name,
                FeatureRecord(
                    component=inputs.component,
                    feature=name,
                    config=attempted if previous is None else previous.config,
                    emitted_env={} if previous is None else _kept_env(previous, feature),
                    emitted_hints={} if previous is None else previous.emitted_hints,
                ),
            )
            call = replace(
                invocation,
                environment=environment(tuple(bound)[:position]),
                report_incomplete=reporter(name),
                secrets={secret: values[secret] for secret in feature.secret_names()},
                private_environment=private[name],
                prior_config=None if previous is None else inputs.recorded_config(type(feature), previous),
            )
            try:
                with private_files_on_vm(feature, call, admin_files=admin_files) as paths:
                    emission = _run_init(feature, replace(call, private_files=paths))
                emitted = accepted_emission(
                    emission,
                    call.secrets.values(),
                    # Nothing runs a workspace facet again, so a secret it named could never be replaced.
                    nameable=() if facet == "workspace" else feature.shareable_secret_names(),
                )
            except SetupInfrastructureFailure as error:
                raise error.original from None
            except RECOVERABLE_SETUP_ERRORS as error:
                fail(name, error, retirement=False)
                continue
            current = mine[name]
            settle(
                name,
                current.model_copy(
                    update={
                        "complete": not current.incomplete_reasons,
                        "config": attempted,
                        "emitted_env": emitted.env,
                        "emitted_hints": emitted.hints,
                    }
                ),
            )
    finally:
        # Also when a later entry aborts the operation: an unbuffered run has already stored what
        # settled, so the next run would find the collision standing and never mention it.
        _warn_of_changed_shared_names(owner, tuple(prior.values()), tuple(mine[name] for name in bound if name in mine))

    retirement_environment = environment(tuple(bound)) if retiring else {}

    for name in retiring:
        previous = prior[name]
        # Its emission ends before the retire operation runs, so one that stays pending never keeps emitting.
        settle(
            name,
            previous.model_copy(
                update={
                    "complete": False,
                    "pending_retirement": True,
                    "incomplete_reasons": (),
                    "emitted_env": {},
                    "emitted_hints": {},
                }
            ),
        )
        try:
            feature, prior_config = _bind_retirement(registry, inputs, name, previous)
        except _RetirementBlocked as blocked:
            settle(name, mine[name].model_copy(update={"incomplete_reasons": (blocked.reason,)}))
            output.warn(f"Retirement of feature {name} for {owner} remains pending. {blocked.reason} {remediation}")
            continue
        report = reporter(name)
        try:
            if isinstance(invocation, UserFeatureInvocation):
                feature.user_retire(
                    UserFeatureRetirement(
                        vm=invocation.vm,
                        access=invocation.access,
                        files=invocation.files,
                        environment=retirement_environment,
                        redactor=invocation.redactor,
                        reserved=invocation.reserved,
                        report_incomplete=report,
                        prior_config=prior_config,
                        username=invocation.username,
                        home=invocation.home,
                    )
                )
            else:
                feature.vm_retire(
                    VMFeatureRetirement(
                        vm=invocation.vm,
                        access=invocation.access,
                        files=invocation.files,
                        environment=retirement_environment,
                        redactor=invocation.redactor,
                        reserved=invocation.reserved,
                        report_incomplete=report,
                        prior_config=prior_config,
                    )
                )
        except SetupInfrastructureFailure as error:
            raise error.original from None
        except RECOVERABLE_SETUP_ERRORS as error:
            fail(name, error, retirement=True)
            continue
        if mine[name].incomplete_reasons:
            output.warn(f"Retirement of feature {name} for {owner} remains pending. {remediation}")
        else:
            settle(name, None)
    return state


def _kept_env(previous: FeatureRecord, feature: Feature) -> dict[str, EmittedValue]:
    """The recorded env a feature keeps until an attempt completes.

    A secret name stays only while the activation may still emit it. The
    operation resolved those, and a name the operator has dropped would
    otherwise be needed by everything that composes this owner's env.
    """
    names = feature.shareable_secret_names()
    return {
        key: value for key, value in previous.emitted_env.items() if isinstance(value, str) or value.secret in names
    }


def _run_init(feature: Feature, call: FeatureInvocation) -> object:
    """Run the facet ``call`` is for. What it returns is unchecked: the feature may be a plugin's."""
    if isinstance(call, VMFeatureInvocation):
        return feature.vm_init(call)
    if isinstance(call, UserFeatureInvocation):
        return feature.user_init(call)
    return feature.workspace_init(cast("WorkspaceFeatureInvocation", call))


def _shared_names(records: tuple[FeatureRecord, ...]) -> dict[str, tuple[str, ...]]:
    """Each env name several of these records emit, with its emitting features in order: the last one wins."""
    emitting: dict[str, tuple[str, ...]] = {}
    for record in records:
        for name in record.emitted_env:
            emitting[name] = (*emitting.get(name, ()), record.feature)
    return {name: features for name, features in emitting.items() if len(features) > 1}


def _warn_of_changed_shared_names(
    owner: str, before: tuple[FeatureRecord, ...], after: tuple[FeatureRecord, ...]
) -> None:
    """Warn of an env name several features now emit, unless the same features already did in that order.

    ``agw env show`` shows which feature's value is in use; repeating the
    warning on every owning operation would teach the operator to ignore it.
    """
    known = _shared_names(before)
    for name, features in _shared_names(after).items():
        if known.get(name) != features:
            output.warn(
                f"Features {', '.join(features)} for {owner} all emit env {name}. "
                f"{features[-1]} is declared last, so its value is used"
            )


class _RetirementBlocked(Exception):
    """A dropped activation cannot be retired yet; ``reason`` says what the operator must repair."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def _bind_retirement(
    registry: Registry, inputs: FeatureInputs, name: str, previous: FeatureRecord
) -> tuple[Feature, BaseModel]:
    """Bind a dropped activation's feature and validate what it last applied.

    A feature that no longer has a retire operation for this facet is a
    later version than the one that ran. That does not show that what the
    earlier one set up is gone, so the record stays.
    """
    from agentworks.resources.access import ensure_reference_enabled

    facet = inputs.facet
    try:
        ensure_reference_enabled(registry, _KIND, name)
        implementation = feature_for(name)
    except (ConfigError, StateError):
        raise _RetirementBlocked("Enable the plugin that provides the feature.") from None
    if not implementation.overrides(f"{facet}_retire"):
        raise _RetirementBlocked(
            "This version of the feature can no longer undo what an earlier version set up. "
            "Run this once with a release whose feature still can."
        )
    prior_config = inputs.recorded_config(implementation, previous)
    if prior_config is None:
        raise _RetirementBlocked(
            "Its recorded config no longer fits the feature. Reactivate it with a current config, then remove it."
        )
    return implementation(inputs.name, None, facet=facet, owner_kind=inputs.kind), prior_config
