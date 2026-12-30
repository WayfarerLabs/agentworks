"""Applied ``env``: what each scope last applied, and the environment a launch composes from it.

Two producers feed a scope: its declarations, kept in its owner's ``env``
record, and its features, whose emission is kept in its owner's feature
setup record. :func:`applied_scopes` reads both for the scopes of one launch
context, and the :class:`EnvScopes` it returns supplies the command's secret
collection, its composition and the winners it records, so the three cannot
disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Protocol

from agentworks.env.compose import compose_env
from agentworks.env.record import LADDER, EnvRecord, RecordedVar, emitted_var, read_env
from agentworks.errors import StateConflictError
from agentworks.secrets.base import HandedOnSecretDecl
from agentworks.secrets.orchestration import SecretTarget
from agentworks.value_provenance import declaring_layer

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping

    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.record import EnvScope, Winners
    from agentworks.feature_setup.model import FeatureComponent, FeatureSetupState
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry


class DeclaresEnv(Protocol):
    """A resolved declaration with an ``env`` table: a VM, admin, agent, workspace or session template."""

    @property
    def env(self) -> Mapping[str, EnvEntry]: ...


@dataclass(frozen=True)
class ScopeTable:
    """One scope's ``env``: its declared variables, each with the layer that declared it, and what features emitted.

    ``emitted`` holds each emitted name's entry from the feature whose
    emission is in use. A declared entry of the same name wins. ``emitter``
    is the kind and name of the instance whose features those are, for the
    admin's scope the VM: what a wrong emission is repaired on. A table that
    holds nothing emitted has none.
    """

    entries: Mapping[str, RecordedVar]
    emitted: Mapping[str, RecordedVar] = field(default_factory=dict)
    emitter: tuple[str, str] | None = None

    def __post_init__(self) -> None:
        if bool(self.emitted) != (self.emitter is not None):
            raise ValueError("a table names an emitter exactly when it holds emitted env")

    def env(self) -> dict[str, EnvEntry]:
        """The declared table as composition takes it."""
        return {key: var.entry for key, var in self.entries.items()}

    def supplied(self) -> dict[str, RecordedVar]:
        """What the scope supplies to a launch: its declared entries, laid over those its features emitted."""
        return {**self.emitted, **self.entries}


def planned_table(resolution: LayeredResolution[DeclaresEnv]) -> ScopeTable:
    """The table a scope applies, from its resolved template and that resolution's provenance."""
    return ScopeTable(
        {
            key: RecordedVar(declaring_layer(resolution.provenance, ("env", key)), entry)
            for key, entry in resolution.value.env.items()
        }
    )


@dataclass(frozen=True)
class EnvScopes:
    """The tables one launch context composes, at most one of ``admin`` and ``agent`` among them."""

    vm: ScopeTable
    workspace: ScopeTable | None = None
    admin: ScopeTable | None = None
    agent: ScopeTable | None = None
    session: ScopeTable | None = None

    def __post_init__(self) -> None:
        if self.admin is not None and self.agent is not None:
            raise ValueError("a launch runs as the admin or as an agent, never both")

    @classmethod
    def of(cls, tables: Mapping[EnvScope, ScopeTable]) -> EnvScopes:
        """The composition of ``tables``, the VM's always among them."""
        return cls(
            vm=tables["vm"],
            workspace=tables.get("workspace"),
            admin=tables.get("admin"),
            agent=tables.get("agent"),
            session=tables.get("session"),
        )

    def target(self, *, label: str | None = None) -> SecretTarget:
        """The declared tables alone, for declaration hashes and placeholder validation."""
        return self._target(lambda table: table.entries, label=label)

    def collection_target(self, *, label: str | None = None) -> SecretTarget:
        """The target whose secrets the command collects and resolves before it composes.

        It is :meth:`target` with the secret each emitted entry that wins
        names. A declared secret that an emitted value shadows is collected
        all the same, so it is resolved whether or not the emission still
        stands when the command composes.
        """
        return replace(self.target(label=label), handed_on=self.handed_on())

    def handed_on(self) -> tuple[HandedOnSecretDecl, ...]:
        """The secret each emitted entry that wins names, each as the declaration to use when nothing declares it."""
        found = []
        for key, (scope, var) in self.winners().items():
            if var.is_emitted and var.entry.secret is not None:
                table = self._table(scope)
                assert table is not None and table.emitter is not None  # what won came from a table that says so
                found.append(HandedOnSecretDecl.for_entry(var.entry.secret, env_var=key, owner=table.emitter))
        return tuple(found)

    def with_current_emission(
        self, db: Database, *, vm: str | None = None, workspace: str | None = None, agent: str | None = None
    ) -> EnvScopes:
        """These scopes with what the named owners' features emitted, as their records stand now.

        The records are read as one, and one that cannot be read raises,
        naming its owner. The admin's come with the VM's. A scope whose
        owner is not named keeps what it holds, and no declared entry
        changes.

        A launch calls this under its lock set, before it composes: a reinit
        may have replaced an emission since the declared scopes were read,
        which no re-check of the declared layers sees. One that now names a
        secret the command did not resolve is refused by :meth:`require_resolved`.
        """
        from agentworks.feature_setup.state import read_feature_setup

        def emitting(
            table: ScopeTable | None, component: FeatureComponent, state: FeatureSetupState, emitter: tuple[str, str]
        ) -> ScopeTable:
            assert table is not None  # an owner is named only for a scope that is composed
            emitted = {
                key: emitted_var(record.feature, record.emitted_env[key])
                for key, record in state.emitters(component).items()
            }
            return replace(table, emitted=emitted, emitter=emitter if emitted else None)

        scopes = self
        with db.snapshot():
            if vm is not None:
                state = read_feature_setup(db, "vm", vm)
                scopes = replace(scopes, vm=emitting(self.vm, "vm", state, ("vm", vm)))
                if self.admin is not None:
                    scopes = replace(scopes, admin=emitting(self.admin, "admin", state, ("vm", vm)))
            if workspace is not None:
                state = read_feature_setup(db, "workspace", workspace)
                emitter = ("workspace", workspace)
                scopes = replace(scopes, workspace=emitting(self.workspace, "workspace", state, emitter))
            if agent is not None:
                state = read_feature_setup(db, "agent", agent)
                scopes = replace(scopes, agent=emitting(self.agent, "agent", state, ("agent", agent)))
        return scopes

    def compose(self, values: Mapping[str, str], ctx: ResourceContext) -> dict[str, str]:
        """Render the environment from the secret ``values`` resolved for :meth:`collection_target`.

        Refuses what :meth:`require_resolved` refuses.
        """
        self.require_resolved(values)
        supplied = self._target(ScopeTable.supplied)
        return compose_env(
            values=values,
            ctx=ctx,
            vm=supplied.vm,
            workspace=supplied.workspace,
            admin=supplied.admin,
            agent=supplied.agent,
            session=supplied.session,
        )

    def require_resolved(self, values: Mapping[str, str]) -> None:
        """Refuse, naming the owner, an emitted entry that wins and whose secret is not among ``values``.

        The owner's features emitted it after the command collected its
        secrets, which running the command again settles. A command that
        resolves before it takes its lock set calls this under the set, on
        :meth:`with_current_emission`, before its first change. It need not
        check the declared entries, which are the ones it collected from.
        """
        for secret in self.handed_on():
            if secret.name not in values:
                kind, name = secret.owner
                raise StateConflictError(
                    f"env that a feature of {kind} '{name}' emitted names secret {secret.name!r}, "
                    "which this command did not resolve",
                    entity_kind=kind,
                    entity_name=name,
                    hint="The owner's setup changed while this command was preparing. Run the command again.",
                )

    def winners(self) -> Winners:
        """Each variable that reaches the launch, with its winning scope.

        A key that managed identity replaces in this context wins nowhere.
        """
        highest: dict[str, tuple[EnvScope, RecordedVar]] = {}
        for scope in LADDER:
            if (table := self._table(scope)) is not None:
                highest.update((key, (scope, var)) for key, var in table.supplied().items())
        return {key: highest[key] for key in self._target(ScopeTable.supplied).effective_env()}

    def _target(
        self, view: Callable[[ScopeTable], Mapping[str, RecordedVar]], *, label: str | None = None
    ) -> SecretTarget:
        """Each scope's entries as ``view`` gives them, a scope this launch does not have as ``None``."""

        def env(table: ScopeTable | None) -> dict[str, EnvEntry] | None:
            return None if table is None else {key: var.entry for key, var in view(table).items()}

        return SecretTarget(
            vm=env(self.vm) or {},
            workspace=env(self.workspace),
            admin=env(self.admin),
            agent=env(self.agent),
            session=env(self.session),
            label=label,
        )

    def _table(self, scope: EnvScope) -> ScopeTable | None:
        table: ScopeTable | None = getattr(self, scope)
        return table

    def launch_record(self, launch_only: Collection[str]) -> EnvRecord:
        """What a session's launch from these scopes records: its whole table, and what each ancestor won.

        ``launch_only`` names what the session's own features set for the
        launch, in place of any ancestor's entry of that name.
        """
        assert self.session is not None  # only a session launch records its scopes
        ancestors = {
            key: winner for key, winner in self.winners().items() if winner[0] != "session" and key not in launch_only
        }
        return EnvRecord({"session": self.session.entries}, ancestors, frozenset(launch_only))


def applied_scopes(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    workspace: WorkspaceRow | None = None,
    agent: AgentRow | None = None,
    admin: bool = False,
    session: SessionRow | None = None,
    applying: Mapping[EnvScope, ScopeTable] | None = None,
    tolerant_workspace: bool = False,
    emission: bool = True,
) -> EnvScopes:
    """Read what each named scope has applied.

    A scope in ``applying`` is one the calling operation records itself: it
    takes that table and needs no row, and what its owner's features emitted
    before is not read, since the operation runs them again. Any other takes
    its owner's record, or, when the owner has none, its live declarations,
    with what its owner's features emitted. A record of either kind that does
    not decode raises, so nothing composes from a damaged one.

    ``emission`` is false for a caller that a feature setup record it cannot
    read must not stop: one that only compares declarations, or one that
    joins the emission itself (:meth:`EnvScopes.with_current_emission`).

    ``tolerant_workspace`` lets an unrecorded workspace whose binding does not
    resolve contribute what it can rather than raise.
    """
    from agentworks.env.unrecorded import unrecorded_table

    tables: dict[EnvScope, ScopeTable] = dict(applying or {})

    def read(kind: InstanceKind, owner: VMRow | WorkspaceRow | AgentRow | SessionRow, *scopes: EnvScope) -> None:
        """Add ``owner``'s ``scopes`` from one read of its record."""
        needed = [scope for scope in scopes if scope not in tables]
        if not needed:
            return
        record = read_env(db, kind, owner.name)
        for scope in needed:
            tables[scope] = (
                ScopeTable(record.components[scope])
                if record is not None
                else unrecorded_table(db, registry, scope, owner, tolerant_workspace=tolerant_workspace)
            )

    read("vm", vm, *(("vm", "admin") if admin else ("vm",)))
    if workspace is not None:
        read("workspace", workspace, "workspace")
    if agent is not None:
        read("agent", agent, "agent")
    if session is not None:
        read("session", session, "session")
    scopes = EnvScopes.of(tables)
    if not emission:
        return scopes
    applied = applying or {}
    return scopes.with_current_emission(
        db,
        vm=None if "vm" in applied else vm.name,
        workspace=None if workspace is None or "workspace" in applied else workspace.name,
        agent=None if agent is None or "agent" in applied else agent.name,
    )
