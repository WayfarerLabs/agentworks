"""What ``agw env show`` shows, and how it prints it: the variables and each composed scope's status."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from agentworks import output
from agentworks.applied_set import SetComparison, apply_remedy
from agentworks.env.record import LADDER
from agentworks.terminal import TERMINAL_UNSAFE_CATEGORIES

if TYPE_CHECKING:
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.record import EnvScope

# Source scopes appear in this fixed order in the rendered output (most
# general to most specific), matching the scope precedence ladder. The
# "identity" scope sits last because per-context identity vars win on
# collision with user-defined env.
Scope = Literal["vm", "workspace", "admin", "agent", "session", "identity"]

_SCOPE_ORDER: tuple[Scope, ...] = (*LADDER, "identity")

type RowMark = Literal["changed", "removed", "never-applied"]


@dataclass(frozen=True)
class ResolvedEnvRow:
    """One variable a launch would get, its winning scope, and the layer that declared it or feature that emitted it.

    ``mark`` says a variable's scope now declares it differently or not at
    all, or never applied it and so reads its current declaration. A managed
    identity variable has neither source, and an emitted one no mark.
    """

    key: str
    rendered_value: str
    scope: Scope
    is_secret: bool
    declared_by: tuple[str, str] | None = None
    mark: RowMark | None = None
    feature: str | None = None

    @property
    def source(self) -> str:
        """Where the value comes from: a resource's kind and name, a feature, or nothing for managed identity."""
        if self.feature is not None:
            return f"feature/{self.feature}"
        return "-" if self.declared_by is None else "/".join(self.declared_by)


type ScopeState = Literal["current", "pending", "never-applied", "unresolved", "unreadable", "newer"]


@dataclass(frozen=True)
class ScopeStatus:
    """Whether one composed scope has applied what it declares.

    ``unresolved`` is a recorded scope whose declaration does not resolve,
    ``unreadable`` one whose record is malformed, and ``newer`` one whose
    record needs another release. ``resolves`` says
    whether a ``never-applied`` scope has a declaration to apply. A session's
    ``pending`` changes are what its next launch changes from its last.
    """

    scope: EnvScope
    owner_kind: InstanceKind
    owner_name: str
    state: ScopeState
    changes: SetComparison = SetComparison((), (), ())
    resolves: bool = True

    @property
    def remedy(self) -> str:
        """The command that applies the scope."""
        return apply_remedy(self.owner_kind, self.owner_name)


@dataclass(frozen=True)
class EnvView:
    """What ``agw env show`` shows: the variables a launch would get, and every composed scope's status."""

    rows: list[ResolvedEnvRow]
    scopes: tuple[ScopeStatus, ...]


def _table_value(value: str) -> str:
    r"""``value`` as one table cell: ``\`` doubled and every terminal-unsafe character escaped.

    A plaintext value or a revealed secret may hold line breaks, and a raw
    one would end its row and print the rest as rows of its own. Each control,
    format or separator character is shown as Python spells it in a string
    (``\n``, ``\r``, ``\t``, ``\x1b``, ``\u202e``), and the backslash is
    doubled, so every value has one spelling and no spelling two values.
    """
    return "".join(
        character.encode("unicode_escape").decode("ascii")
        if character == "\\" or unicodedata.category(character) in TERMINAL_UNSAFE_CATEGORIES
        else character
        for character in value
    )


def print_table(
    rows: list[ResolvedEnvRow],
    *,
    context: str,
    reveal_secrets: bool,
) -> None:
    """Render ``context``, a line saying what the rows are for, then the rows as a header and table."""
    output.info(context)

    if not rows:
        output.info("(no env entries; identity vars only appear when scope applies)")
        return

    if not reveal_secrets and any(r.is_secret for r in rows):
        output.detail("Secret values redacted. Pass --resolve to resolve and print.")

    # Sort by (scope-order, key) so the table groups by precedence ladder
    # and keys within each scope are alphabetical.
    scope_idx = {s: i for i, s in enumerate(_SCOPE_ORDER)}
    sorted_rows = sorted(rows, key=lambda r: (scope_idx[r.scope], r.key))

    # The value comes last, since it alone has no bound on its width.
    columns: dict[str, list[str]] = {
        "KEY": [r.key for r in sorted_rows],
        "SCOPE": [str(r.scope) for r in sorted_rows],
        "SOURCE": [_table_value(r.source) for r in sorted_rows],
    }
    if any(r.mark for r in sorted_rows):
        columns["PENDING"] = [r.mark or "" for r in sorted_rows]
    widths = {name: max(len(name), *map(len, cells)) for name, cells in columns.items()}
    output.info("  ".join((*(f"{name:<{widths[name]}}" for name in columns), "VALUE")))
    output.info("  ".join((*("-" * width for width in widths.values()), "-" * 5)))
    for index, row in enumerate(sorted_rows):
        cells = (f"{column[index]:<{widths[name]}}" for name, column in columns.items())
        output.info("  ".join((*cells, _table_value(row.rendered_value))))


def print_scopes(statuses: tuple[ScopeStatus, ...]) -> None:
    """List every composed scope's status, whatever wins the table.

    An added variable, or a change to one another scope overrides, shows only
    here.
    """
    output.info("\nScopes:")
    for status in statuses:
        name = f"{status.owner_kind} {status.owner_name}" + (" admin" if status.scope == "admin" else "")
        output.detail(f"{name}: {_status_text(status)}")
        with output.section():
            for change in ("added", "changed", "removed"):
                if keys := getattr(status.changes, change):
                    output.detail(f"{change}: {', '.join(keys)}")


def _status_text(status: ScopeStatus) -> str:
    if status.scope == "session":
        match status.state:
            case "current":
                return "no changes of its own since its last launch"
            case "pending":
                return f"its next launch changes its env; run '{status.remedy}' to launch it now"
            case "never-applied":
                return f"not launched since the upgrade; run '{status.remedy}' to record its env"
    match status.state:
        case "current":
            return "applied"
        case "pending":
            return f"has changes not applied yet; run '{status.remedy}' to apply them"
        case "never-applied" if not status.resolves:
            return f"never applied, and its declaration does not resolve; once it does, run '{status.remedy}'"
        case "never-applied":
            return f"never applied, so its current declaration is used; run '{status.remedy}' to record it"
        case "unresolved":
            return "cannot be compared: its declaration does not resolve"
        case "unreadable":
            return f"its applied record cannot be read; run '{status.remedy}' to replace it"
        case "newer":
            return "its applied record is kept, but needs a release that understands it"
