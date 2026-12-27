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
from agentworks.env.merge import EmittedEnv, emitted_winners
from agentworks.env.record import LADDER, EmittedVar, EnvRecord, RecordedVar, read_env
from agentworks.secrets.orchestration import SecretTarget
from agentworks.value_provenance import declaring_layer

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping

    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedScope
    from agentworks.env.record import EnvScope, LaunchVar, Winners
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

    ``emitted`` holds each emitted name's value from the feature whose
    emission is in use. A declared entry of the same name wins.
    """

    entries: Mapping[str, RecordedVar]
    emitted: Mapping[str, EmittedVar] = field(default_factory=dict)

    def env(self) -> dict[str, EnvEntry]:
        """The declared table as composition takes it."""
        return {key: var.entry for key, var in self.entries.items()}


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
        """The target whose secrets the command collects and resolves before it composes.

        It holds the declared tables alone, since declaration hashes and
        placeholder validation read it too. A secret that an emitted value
        shadows is collected all the same, so it is resolved whether or not
        the emission still stands when the command composes.
        """
        return SecretTarget(
            vm=self.vm.env(),
            workspace=None if self.workspace is None else self.workspace.env(),
            admin=None if self.admin is None else self.admin.env(),
            agent=None if self.agent is None else self.agent.env(),
            session=None if self.session is None else self.session.env(),
            label=label,
        )

    def emitted(self) -> EmittedEnv:
        """What features emitted at each of these scopes, as composition takes it."""

        def values(table: ScopeTable | None) -> dict[str, str]:
            return {} if table is None else {key: var.value for key, var in table.emitted.items()}

        return EmittedEnv(
            vm=values(self.vm),
            workspace=values(self.workspace),
            user=values(self.admin if self.agent is None else self.agent),
        )

    def with_current_emission(
        self, db: Database, *, vm: str | None = None, workspace: str | None = None, agent: str | None = None
    ) -> EnvScopes:
        """These scopes with what the named owners' features emitted, as their records stand now.

        The records are read as one, and one that cannot be read raises,
        naming its owner. The admin's come with the VM's. A scope whose
        owner is not named keeps what it holds, and no declared entry
        changes.

        A launch calls this under its lock set, just before it composes: a
        reinit may have replaced an emission since the scopes were read,
        which no re-check refuses, since the emitted values need nothing
        resolved.
        """
        from agentworks.feature_setup.state import read_feature_setup

        def emitting(table: ScopeTable | None, state: FeatureSetupState, component: FeatureComponent) -> ScopeTable:
            assert table is not None  # an owner is named only for a scope that is composed
            return replace(
                table,
                emitted={
                    key: EmittedVar(record.feature, record.emitted_env[key])
                    for key, record in state.emitters(component).items()
                },
            )

        scopes = self
        with db.snapshot():
            if vm is not None:
                state = read_feature_setup(db, "vm", vm)
                scopes = replace(scopes, vm=emitting(self.vm, state, "vm"))
                if self.admin is not None:
                    scopes = replace(scopes, admin=emitting(self.admin, state, "admin"))
            if workspace is not None:
                state = read_feature_setup(db, "workspace", workspace)
                scopes = replace(scopes, workspace=emitting(self.workspace, state, "workspace"))
            if agent is not None:
                state = read_feature_setup(db, "agent", agent)
                scopes = replace(scopes, agent=emitting(self.agent, state, "agent"))
        return scopes

    def compose(self, values: Mapping[str, str], ctx: ResourceContext) -> dict[str, str]:
        """Render the environment from the secret ``values`` resolved for :meth:`target`."""
        target = self.target()
        return compose_env(
            values=values,
            ctx=ctx,
            vm=target.vm,
            workspace=target.workspace,
            admin=target.admin,
            agent=target.agent,
            session=target.session,
            emitted=self.emitted(),
        )

    def winners(self) -> Winners:
        """Each variable that reaches the launch, with its winning scope.

        An authored key that managed identity replaces in this context wins nowhere.
        """
        target = self.target()
        highest: dict[str, tuple[EnvScope, LaunchVar]] = {}
        for scope in LADDER:
            if (table := self._table(scope)) is not None:
                highest.update((key, (scope, var)) for key, var in table.entries.items())
        winners = {key: highest[key] for key in target.effective_env()}
        user = target.admin if target.agent is None else target.agent
        emitted = emitted_winners(
            self.emitted(), vm=target.vm, workspace=target.workspace, user=user, session=target.session
        )
        layers: dict[EmittedScope, EnvScope] = {
            "vm": "vm",
            "workspace": "workspace",
            "user": "admin" if self.agent is None else "agent",
        }
        for key, (layer, _) in emitted.items():
            table = self._table(layers[layer])
            assert table is not None  # its emission won
            winners[key] = (layers[layer], table.emitted[key])
        return winners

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
