"""Applied ``env``: the table each scope last applied, and the environment a launch composes from them.

:func:`applied_scopes` reads the scopes of one launch context, and the
:class:`EnvScopes` it returns supplies the command's secret collection, its
composition and the winners it records, so the three cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from agentworks.env.compose import compose_env
from agentworks.env.record import LADDER, EnvRecord, RecordedVar, read_env
from agentworks.secrets.orchestration import SecretTarget
from agentworks.value_provenance import declaring_layer

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import AgentRow, Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.entry import EnvEntry
    from agentworks.env.identity import ResourceContext
    from agentworks.env.merge import EmittedEnv
    from agentworks.env.record import EnvScope, Winners
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.resources.registry import Registry


class DeclaresEnv(Protocol):
    """A resolved declaration with an ``env`` table: a VM, admin, agent, workspace or session template."""

    @property
    def env(self) -> Mapping[str, EnvEntry]: ...


@dataclass(frozen=True)
class ScopeTable:
    """One scope's ``env``, each variable with the layer that declared it."""

    entries: Mapping[str, RecordedVar]

    def env(self) -> dict[str, EnvEntry]:
        """The table as composition takes it."""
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
        """The target whose secrets the command collects and resolves before it composes."""
        return SecretTarget(
            vm=self.vm.env(),
            workspace=None if self.workspace is None else self.workspace.env(),
            admin=None if self.admin is None else self.admin.env(),
            agent=None if self.agent is None else self.agent.env(),
            session=None if self.session is None else self.session.env(),
            label=label,
        )

    def compose(self, values: Mapping[str, str], ctx: ResourceContext, emitted: EmittedEnv) -> dict[str, str]:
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
            emitted=emitted,
        )

    def winners(self) -> Winners:
        """Each variable that reaches the launch, with its winning scope.

        An authored key that managed identity replaces in this context wins nowhere.
        """
        highest: dict[str, tuple[EnvScope, RecordedVar]] = {}
        for scope in LADDER:
            table: ScopeTable | None = getattr(self, scope)
            if table is not None:
                highest.update((key, (scope, var)) for key, var in table.entries.items())
        return {key: highest[key] for key in self.target().effective_env()}

    def launch_record(self) -> EnvRecord:
        """What a session's launch from these scopes records: its whole table, and what each ancestor won."""
        assert self.session is not None  # only a session launch records its scopes
        ancestors = {key: winner for key, winner in self.winners().items() if winner[0] != "session"}
        return EnvRecord({"session": self.session.entries}, ancestors)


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
) -> EnvScopes:
    """Read each named scope's applied table.

    A scope in ``applying`` is one the calling operation records itself: it
    takes that table and needs no row. Any other takes its owner's record, or,
    when the owner has none, its live declarations. A record that does not
    decode raises, so nothing composes from a damaged one.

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
    return EnvScopes.of(tables)
