"""Whether a scope's applied ``env`` is current, for describe, ``env show`` and the pending-change warning.

Two comparisons, which stay apart: a scope's declaration against what it last
applied (pending changes), and a running session's launch record against its
ancestors' applied ``env`` (stale). Both read only declarations and records:
they resolve no secret and connect to nothing. Entries compare by reference,
so a secret's rotated value is a change to neither.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks.applied_inspection import NoRecord, compared, include_applied_record, record_issue
from agentworks.applied_set import apply_remedy, compare
from agentworks.db import AppliedStateKey, SessionMode
from agentworks.env.applied import ScopeTable, applied_scopes
from agentworks.env.record import (
    EmittedVar,
    UnsupportedEnvVersionError,
    decode_env,
    env_reference,
    launch_reference,
    read_env,
)
from agentworks.errors import AgentworksError, StateError
from agentworks.feature_setup.state import UnsupportedFeatureSetupVersionError, read_feature_setup
from agentworks.instance_description import InstanceComparison, InstanceStateDescription, InstanceStateIssue

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.applied_set import SetComparison
    from agentworks.db import (
        AgentRow,
        Database,
        InstanceKind,
        InstanceStateInspection,
        SessionRow,
        VMRow,
        WorkspaceRow,
    )
    from agentworks.env.entry import EnvEntry
    from agentworks.env.record import EnvRecord, EnvReference, EnvScope, LaunchVar, RecordedVar, Winners
    from agentworks.machine_output import JsonObject
    from agentworks.resources.registry import Registry

type DeclaredEnv = Mapping[str, EnvEntry]

_KEY = AppliedStateKey.ENV.value
_LAUNCH_KEY = "launch-env"
_COMPARISON_KEYS: dict[EnvScope, str] = {
    "vm": "vm-env",
    "admin": "admin-env",
    "workspace": _KEY,
    "agent": _KEY,
    "session": _KEY,
}


def compare_env(declared: DeclaredEnv, recorded: Mapping[str, RecordedVar]) -> SetComparison:
    """What ``declared`` adds, changes and removes against ``recorded``."""
    return compare(_declared_references(declared), _recorded_references(recorded))


def pending_env[S: EnvScope](
    db: Database, kind: InstanceKind, name: str, declared: Mapping[S, DeclaredEnv]
) -> dict[S, SetComparison]:
    """Each declared scope's comparison with the owner's record, or none when it has no record that decodes.

    An owner that never applied its ``env`` has nothing to differ from.
    """
    try:
        record = read_env(db, kind, name)
    except StateError:
        return {}
    if record is None:
        return {}
    return {scope: compare_env(env, record.components[scope]) for scope, env in declared.items()}


def include_declared_env(
    state: InstanceStateDescription,
    inspection: InstanceStateInspection,
    *,
    owner_kind: InstanceKind,
    owner_name: str,
    declared: Mapping[EnvScope, DeclaredEnv | None],
) -> InstanceStateDescription:
    """Add the ``env`` record as lifecycle evidence and one comparison per scope.

    ``declared`` maps each of the owner's scopes to its current declaration,
    or ``None`` when that does not resolve. With no record every scope is
    ``not-recorded``, whether or not its declaration resolves. Otherwise a
    scope is ``match`` or ``drift``, or ``unverifiable`` when either side is
    unavailable. An unavailable declaration adds no issue of its own, since
    its slot already reports why.
    """
    included = include_applied_record(
        state,
        inspection,
        AppliedStateKey.ENV,
        decode=decode_env,
        unsupported=UnsupportedEnvVersionError,
        listed=_record_data,
    )
    record, state = included
    remedy = apply_remedy(owner_kind, owner_name)

    def comparison(scope: EnvScope, env: DeclaredEnv | None) -> InstanceComparison:
        key = _COMPARISON_KEYS[scope]
        if record is NoRecord.ABSENT:
            return InstanceComparison(key, "not-recorded", remedy=remedy)
        if env is None or record is NoRecord.UNAVAILABLE:
            return InstanceComparison(key, "unverifiable")
        return compared(key, _declared_references(env), _recorded_references(record.components[scope]), remedy=remedy)

    comparisons = (comparison(scope, env) for scope, env in declared.items())
    return replace(state, comparisons=(*state.comparisons, *comparisons))


def include_launch_env(
    state: InstanceStateDescription,
    db: Database,
    registry: Registry,
    *,
    session: SessionRow,
    vm: VMRow,
    workspace: WorkspaceRow,
    agent: AgentRow | None,
) -> InstanceStateDescription:
    """Add whether a running session still has the ``env`` its ancestors have applied since it launched.

    What an ancestor's features emitted is applied like what it declared. A
    variable the session's own features set for the launch is left out: no
    ancestor's entry reached the session under that name.

    Recomposes the launch from the ancestors' current applied tables and the
    session's own recorded one, so a variable the session itself won matches
    and an edit to the session's declaration is left to its own comparison.
    """

    def concluded(comparison: InstanceComparison, *issues: InstanceStateIssue) -> InstanceStateDescription:
        return replace(state, comparisons=(*state.comparisons, comparison), issues=(*state.issues, *issues))

    remedy = apply_remedy("session", session.name)
    unverifiable = InstanceComparison(_LAUNCH_KEY, "unverifiable")
    try:
        launched = read_env(db, "session", session.name)
    except StateError:
        # The session's own comparison already reports its record's issue.
        return concluded(unverifiable)
    if launched is None:
        return concluded(InstanceComparison(_LAUNCH_KEY, "not-recorded", remedy=remedy))
    owners: tuple[tuple[InstanceKind, VMRow | WorkspaceRow | AgentRow | None], ...] = (
        ("vm", vm),
        ("workspace", workspace),
        ("agent", agent),
    )
    issues = []
    for kind, owner in owners:
        if owner is None:
            continue
        try:
            read_env(db, kind, owner.name)
        except StateError as error:
            issues.append(record_issue(AppliedStateKey.ENV, error, UnsupportedEnvVersionError, slot=kind))
        try:
            read_feature_setup(db, kind, owner.name)
        except StateError as error:
            issues.append(
                record_issue(AppliedStateKey.FEATURE_SETUP, error, UnsupportedFeatureSetupVersionError, slot=kind)
            )
    is_admin = session.mode == SessionMode.ADMIN.value
    if issues:
        return concluded(unverifiable, *issues)
    try:
        current = applied_scopes(
            db,
            registry,
            vm,
            workspace=workspace,
            agent=agent,
            admin=is_admin,
            applying={"session": ScopeTable(launched.components["session"])},
        )
    except AgentworksError:
        # An ancestor with no record whose declaration does not resolve.
        return concluded(unverifiable)
    ancestors = current.launch_record(launched.launch_only).ancestors
    return concluded(
        compared(_LAUNCH_KEY, _ancestor_references(ancestors), _ancestor_references(launched.ancestors), remedy=remedy)
    )


def _record_data(record: EnvRecord) -> JsonObject:
    """The record as describe lists it, a session's with the variables its ancestors won."""
    value: JsonObject = {
        scope: [_listed(key, var) for key, var in sorted(entries.items())]
        for scope, entries in sorted(record.components.items())
    }
    if record.ancestors is not None:
        value["ancestors"] = [
            {**_listed(key, var), "scope": scope} for key, (scope, var) in sorted(record.ancestors.items())
        ]
        value["launch_only"] = [*sorted(record.launch_only)]
    return value


def _listed(key: str, var: LaunchVar) -> JsonObject:
    """A recorded variable as describe lists it: a secret by name, and never a plaintext's text."""
    if isinstance(var, EmittedVar):
        return {"key": key, "emitted_by": f"feature/{var.feature}", "kind": "plaintext"}
    listed: JsonObject = {"key": key, "declared_by": "/".join(var.declared_by)}
    if var.entry.secret is None:
        return {**listed, "kind": "plaintext"}
    return {**listed, "kind": "secret", "secret": var.entry.secret}


def _declared_references(env: DeclaredEnv) -> dict[str, EnvReference]:
    return {key: env_reference(entry) for key, entry in env.items()}


def _recorded_references(entries: Mapping[str, RecordedVar]) -> dict[str, EnvReference]:
    return {key: env_reference(var.entry) for key, var in entries.items()}


def _ancestor_references(ancestors: Winners | None) -> dict[str, EnvReference]:
    return {key: launch_reference(var) for key, (_, var) in (ancestors or {}).items()}
