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

from agentworks.applied_set import apply_remedy, compare
from agentworks.db import AppliedStateKey, SessionMode
from agentworks.env.applied import ScopeTable, applied_scopes
from agentworks.env.record import UnsupportedEnvVersionError, decode_env, env_reference, read_env
from agentworks.errors import AgentworksError, StateError
from agentworks.instance_description import (
    ComparisonDifference,
    InstanceComparison,
    InstanceStateDescription,
    InstanceStateIssue,
    InstanceStateIssueCode,
    LifecycleEvidence,
    UnconsumedRecord,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.applied_set import SetComparison
    from agentworks.db import (
        AgentRow,
        AppliedStateSlice,
        Database,
        InstanceKind,
        InstanceStateInspection,
        SessionRow,
        VMRow,
        WorkspaceRow,
    )
    from agentworks.env.entry import EnvEntry
    from agentworks.env.record import EnvRecord, EnvReference, EnvScope, RecordedVar
    from agentworks.machine_output import JsonObject, JsonValue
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
    stored, damaged = _stored(inspection)
    record: EnvRecord | None = None
    if stored is not None:
        record, state = _with_record(state, stored)
    elif damaged:
        # The metadata projection already reports the damaged record's issue.
        state = _with_evidence(state, LifecycleEvidence(_KEY, "unavailable"))
    never_applied = stored is None and not damaged
    remedy = apply_remedy(owner_kind, owner_name)

    def comparison(scope: EnvScope, env: DeclaredEnv | None) -> InstanceComparison:
        key = _COMPARISON_KEYS[scope]
        if never_applied:
            return InstanceComparison(key, "not-recorded", remedy=remedy)
        if env is None or record is None:
            return InstanceComparison(key, "unverifiable")
        return _compared(key, _declared_references(env), _recorded_references(record.components[scope]), remedy=remedy)

    comparisons = (comparison(scope, env) for scope, env in declared.items())
    return replace(state, comparisons=(*state.comparisons, *comparisons))


def include_launch_env(
    state: InstanceStateDescription,
    db: Database,
    registry: Registry,
    inspection: InstanceStateInspection,
    *,
    session: SessionRow,
    vm: VMRow,
    workspace: WorkspaceRow,
    agent: AgentRow | None,
) -> InstanceStateDescription:
    """Add whether a running session still has the ``env`` its ancestors have applied since it launched.

    Recomposes the launch from the ancestors' current applied tables and the
    session's own recorded one, so a variable the session itself won matches
    and an edit to the session's declaration is left to its own comparison.
    """

    def concluded(comparison: InstanceComparison, *issues: InstanceStateIssue) -> InstanceStateDescription:
        return replace(state, comparisons=(*state.comparisons, comparison), issues=(*state.issues, *issues))

    remedy = apply_remedy("session", session.name)
    unverifiable = InstanceComparison(_LAUNCH_KEY, "unverifiable")
    stored, damaged = _stored(inspection)
    if stored is None:
        return concluded(unverifiable if damaged else InstanceComparison(_LAUNCH_KEY, "not-recorded", remedy=remedy))
    try:
        launched = decode_env(stored)
    except StateError:
        # The session's own comparison already reports its record's issue.
        return concluded(unverifiable)
    owners: tuple[tuple[InstanceKind, VMRow | WorkspaceRow | AgentRow | None], ...] = (
        ("vm", vm),
        ("workspace", workspace),
        ("agent", agent),
    )
    issues = []
    for kind, owner in owners:
        try:
            if owner is not None:
                read_env(db, kind, owner.name)
        except StateError as error:
            issues.append(InstanceStateIssue(_issue_code(error), slot=kind, record_key=_KEY))
    is_admin = session.mode == SessionMode.ADMIN.value
    if issues or (agent is None and not is_admin):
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
    ancestors = {key: var for key, (scope, var) in current.winners().items() if scope != "session"}
    recorded = {key: var for key, (_, var) in (launched.ancestors or {}).items()}
    return concluded(
        _compared(_LAUNCH_KEY, _recorded_references(ancestors), _recorded_references(recorded), remedy=remedy)
    )


def _compared(
    key: str, current: Mapping[str, EnvReference], recorded: Mapping[str, EnvReference], *, remedy: str
) -> InstanceComparison:
    """``match``, or ``drift`` naming each variable that differs."""
    changes = compare(current, recorded)
    if changes.current:
        return InstanceComparison(key, "match")
    differences = tuple(
        ComparisonDifference(name, _reference_data(recorded.get(name)), _reference_data(current.get(name)))
        for name in sorted((*changes.added, *changes.changed, *changes.removed))
    )
    return InstanceComparison(key, "drift", differences, remedy=remedy)


def _stored(inspection: InstanceStateInspection) -> tuple[AppliedStateSlice | None, bool]:
    """The stored ``env`` record, and whether there is one too damaged to read at all."""
    stored = next(
        (item.record for item in inspection.applied_slices if item.record.key is AppliedStateKey.ENV),
        None,
    )
    return stored, any(
        item.metadata.record_type == "applied-state" and item.metadata.record_key == _KEY
        for item in inspection.malformed_records
    )


def _with_record(
    state: InstanceStateDescription, stored: AppliedStateSlice
) -> tuple[EnvRecord | None, InstanceStateDescription]:
    """The decoded record with its evidence, or ``None`` with the evidence of why it is unavailable."""
    try:
        record = decode_env(stored)
    except StateError as error:
        unconsumed = (
            (UnconsumedRecord("applied-state", _KEY, stored.payload.payload_version, stored.recorded_at),)
            if isinstance(error, UnsupportedEnvVersionError)
            else ()
        )
        return None, replace(
            _with_evidence(state, LifecycleEvidence(_KEY, "unavailable")),
            unconsumed_records=(*state.unconsumed_records, *unconsumed),
            issues=(*state.issues, InstanceStateIssue(_issue_code(error), record_key=_KEY)),
        )
    value: JsonObject = {
        scope: [_listed(key, var) for key, var in sorted(entries.items())]
        for scope, entries in sorted(record.components.items())
    }
    if record.ancestors is not None:
        value["ancestors"] = [
            {**_listed(key, var), "scope": scope} for key, (scope, var) in sorted(record.ancestors.items())
        ]
    evidence = LifecycleEvidence(_KEY, "recorded", stored.recorded_at, stored.operation, value)
    return record, _with_evidence(state, evidence)


def _with_evidence(state: InstanceStateDescription, evidence: LifecycleEvidence) -> InstanceStateDescription:
    return replace(state, lifecycle_evidence=(*state.lifecycle_evidence, evidence))


def _issue_code(error: StateError) -> InstanceStateIssueCode:
    return (
        InstanceStateIssueCode.APPLIED_RECORD_UNSUPPORTED
        if isinstance(error, UnsupportedEnvVersionError)
        else InstanceStateIssueCode.APPLIED_RECORD_MALFORMED
    )


def _listed(key: str, var: RecordedVar) -> JsonObject:
    """A recorded variable as describe lists it: a secret by name, and never a plaintext's text."""
    listed: JsonObject = {"key": key, "declared_by": "/".join(var.declared_by)}
    if var.entry.secret is None:
        return {**listed, "kind": "plaintext"}
    return {**listed, "kind": "secret", "secret": var.entry.secret}


def _declared_references(env: DeclaredEnv) -> dict[str, EnvReference]:
    return {key: env_reference(entry) for key, entry in env.items()}


def _recorded_references(entries: Mapping[str, RecordedVar]) -> dict[str, EnvReference]:
    return {key: env_reference(var.entry) for key, var in entries.items()}


def _reference_data(reference: EnvReference | None) -> JsonValue:
    return None if reference is None else reference.data()
