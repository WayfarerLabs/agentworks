"""The error bridge: a pydantic ``ValidationError`` to operator text.

A strict, closed-world base model is only half a promise. The other half
is that what an operator SEES when they get a field wrong is at least as
good as the hand-rolled message it replaces, rather than
``Input should be a valid string [type=string_type, input_value=8,
input_type=int]``. This module is that half.

:func:`config_error_from` is the one entry point. It builds the
``ConfigError`` a caller raises, and it OWNS the location framing rather
than leaving it to the call site. That is not a convenience: pydantic
reports every problem in one exception, and both of today's framings
assume a single-line message (decode prefixes line 1 only, so lines 2..N
come out unlocated; the finalize pass appends the origin, gluing it to
the LAST line). Framing the batch here is the only shape in which no
error line is unlocated.

:func:`located` is the framing itself, exposed separately for the
callers that raise a ``ConfigError`` about a document without a pydantic
exception behind it: a pre-validation refusal is still one of the
manifest errors an operator reads in a batch, and it has to carry the
same ``<file>:<line>:`` prefix as its neighbors or it reads as being
about something else. One renderer for the frame, so the sentinels
(``line == 0``, the synthesized path) are honored the same way
everywhere and no call site invents a second spelling of a path.

A diagnostic surface wanting the same text without an exception in hand
can read :func:`_problems` and apply its own framing.

**Normalization is an explicit table and nothing else.** An error type
the table does not cover falls through to pydantic's own message
verbatim. A fabricated paraphrase of an error we have not thought about
is worse than a slightly clinical correct one, so this module never
invents phrasing for a type it does not know, and never re-phrases a
message whose specifics it cannot read out of the error's context.

Note the name collision, which is a trap for every file that touches
both: ``agentworks.errors.ValidationError`` is a DIFFERENT thing
(invalid user input at the command surface). Pydantic's is imported
here as ``PydanticValidationError`` and this module produces
``ConfigError``, which is what every config-shape error already is.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import RootModel
from pydantic.fields import FieldInfo

from agentworks.errors import ConfigError
from agentworks.path_rendering import format_host_path
from agentworks.schema._shape import (
    Collection,
    element_annotation,
    is_hidden,
    is_model,
    model_fields_of,
    shape_of,
)
from agentworks.schema.base import NON_BLANK_PATTERN
from agentworks.source_location import SYNTHESIZED_PATH
from agentworks.terminal import escape_terminal_unsafe
from agentworks.value_provenance import longest_prefix_value

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pydantic import BaseModel
    from pydantic import ValidationError as PydanticValidationError
    from pydantic_core import ErrorDetails

    from agentworks.schema._shape import UnionArmType
    from agentworks.schema.markers import RefOwner
    from agentworks.source_location import SourceLocation
    from agentworks.value_provenance import ProvenancePath

#: The most error lines a raised ``ConfigError`` body carries. The header
#: always states the TRUE count, so a capped batch never hides how bad
#: the document is. The cap is presentation and nothing else:
#: :func:`_problems` yields one problem per mistake however many there
#: are, so a diagnostic surface built on it sets its own limit.
MAX_ERROR_LINES: Final = 10

#: Pydantic's error ``type`` to the operator-facing phrasing, chosen to
#: match what the hand-rolled validators this replaces already say. An
#: error type absent from here keeps pydantic's own message; see the
#: module docstring for why that is the honest default.
_TYPE_MESSAGES: Final[Mapping[str, str]] = {
    "missing": "is required",
    "string_type": "must be a string",
    "int_type": "must be an integer",
    "bool_type": "must be a boolean",
    "float_type": "must be a number",
    "list_type": "must be a list",
    "dict_type": "must be a table",
    "model_type": "must be a table",
    # What a discriminated-union field reports for a non-table value
    # (``platform: lima`` written as a bare scalar), where pydantic says
    # "a valid dictionary or object to extract fields from".
    "model_attributes_type": "must be a table",
}

#: The same shapes as :data:`_TYPE_MESSAGES`, phrased as ONE ALTERNATIVE
#: in a list ("must be a string, a table, or false"). Only the type
#: errors appear: an alternative is a SHAPE the value could have taken,
#: and an error type that reports something else about a value (a length
#: floor, a bound) does not name a shape. A union whose members are not
#: all in here is left uncollapsed rather than described with a phrase
#: this module would have to invent; see :func:`_collapsed`.
_ALTERNATIVE_PHRASES: Final[Mapping[str, str]] = {
    "string_type": "a string",
    "int_type": "an integer",
    "bool_type": "a boolean",
    "float_type": "a number",
    "list_type": "a list",
    "dict_type": "a table",
    "model_type": "a table",
    "model_attributes_type": "a table",
}

#: Pydantic's marker for a failure in a mapping KEY rather than in its
#: value: ``('env', '1BAD', '[key]')``. The key itself is already the
#: preceding segment, so the marker is a segment the operator never
#: wrote. Dropped by :func:`_resolve_path`, and only where one can
#: legitimately occur, so a table whose key really is spelled ``[key]``
#: still renders that key.
_KEY_MARKER: Final = "[key]"


def config_error_from(
    exc: PydanticValidationError,
    *,
    model_cls: type[BaseModel],
    owner: RefOwner,
    location: SourceLocation | None = None,
    hint: str | None = None,
    provenance: Mapping[str, RefOwner] | Mapping[ProvenancePath, RefOwner] | None = None,
) -> ConfigError:
    """The ``ConfigError`` a caller raises for ``exc``, framed by
    ``location``.

    One problem renders as a single line in decode's shipped shape
    (``<file>:<line>: <owner>.<path>: <message>``), so the common case
    looks exactly like what operators see today. Several render as a
    located header naming the true count, then one indented line each:

    .. code-block:: text

        sites.yaml:12: vm-site/lab: 3 problems
          platform.placement: must be a table
          platform.cpus: is required
          platform.regions: unknown field; expected one of: cpus, placement

    Because this owns the framing, a caller must NOT also wrap the
    result with a location of its own: that would frame it twice. There is
    no marker type saying so any more, and none is needed: every error a
    resource's ``validate_config`` raises comes from here, so the finalize
    pass has one framing to leave alone rather than two to tell apart.

    ``provenance`` maps normalized field, mapping-key, and list-index paths
    in the validated blob to the owners that DECLARED them. A problem on a
    value some other owner declared renders with an
    ``(inherited from <owner>)`` tail, so the operator is sent to the file
    that has the mistake in it rather than to the child that inherited it.
    A legacy top-level string key is accepted as ``(key,)`` at this public
    boundary. Internal callers use tuple paths. Omitted for every unmerged
    surface, where the owner already is the declarer.
    """
    normalized = None if provenance is None else _normalized_provenance(provenance)
    problems = _problems(exc, model_cls, owner, normalized)
    return ConfigError(
        _framed_batch(problems, owner, location),
        entity_kind=owner.kind,
        entity_name=owner.name,
        hint=hint,
    )


@dataclass(frozen=True)
class _Problem:
    """One rendered validation error, before it is framed.

    ``path`` is the operator's dotted address for the offending value,
    empty for a whole-document problem. ``inherited_from`` is the display
    of the owner that declared the value, when that is not the owner being
    validated.
    """

    path: str
    message: str
    inherited_from: str | None = None
    alternatives: tuple[str, ...] = ()
    """The shapes this problem says the value could have taken, when it
    is one member's report of an undiscriminated union's failure.
    Pydantic reports such a failure as an error per member, all at the
    same address, and :func:`_collapsed` folds the run back into the
    single problem the operator actually has.

    Non-empty means the member rejected the value on its SHAPE ALONE and
    got no further, which is what makes the phrase an alternative in the
    first place. Empty covers both a problem that is not a union
    member's, and a member that ACCEPTED the shape and failed on the
    value's content: :func:`_collapsed` reads the distinction that way."""

    union_path: str | None = None
    """The address of the OUTERMOST undiscriminated union this problem
    arose at or inside, or ``None`` when no union is involved.

    A member's shape rejection and a failure deep inside a sibling
    member are one union's report at two different addresses. This is
    what lets :func:`_collapsed` see them as one group, which
    :attr:`path` cannot: there, the two differ by construction.

    Outermost rather than innermost because the grouping question is
    "which single mistake is this a report of", and for a union nested
    inside another member's field, that is the outer one. Keying on the
    inner union would leave the outer union's own arm noise in a group
    by itself, with nothing in it to reveal the arm noise as noise."""

    structural_arms: tuple[type[BaseModel], ...] = ()
    """The structural union this problem belongs to, when it does."""

    union_member: type[BaseModel] | None = None
    """The model arm whose validation produced this problem."""

    unknown_field: bool = False
    """Whether this came from Pydantic's structured unknown-field error."""

    arm_key: str | None = None
    """The key this problem says is missing from, or unknown in, the
    structural union's own table for one arm. ``None`` for every other
    problem, such as one about a key inside a value of that table."""

    def render(self) -> str:
        text = f"{self.path}: {self.message}" if self.path else self.message
        return f"{text} (inherited from {self.inherited_from})" if self.inherited_from else text


def _problems(
    exc: PydanticValidationError,
    model_cls: type[BaseModel],
    owner: RefOwner,
    provenance: Mapping[ProvenancePath, RefOwner] | None = None,
) -> list[_Problem]:
    details = exc.errors(include_url=False)
    unsafe_mapping_prefixes = _unsafe_mapping_prefixes(model_cls, details)
    return _collapsed([_problem(model_cls, detail, owner, provenance, unsafe_mapping_prefixes) for detail in details])


def _problem(
    model_cls: type[BaseModel],
    detail: ErrorDetails,
    owner: RefOwner,
    provenance: Mapping[ProvenancePath, RefOwner] | None,
    unsafe_mapping_prefixes: tuple[tuple[int | str, ...], ...],
) -> _Problem:
    address = _resolve_path(model_cls, detail["loc"], unsafe_mapping_prefixes)
    return _Problem(
        path=address.path,
        message=_message(detail, address),
        inherited_from=_inherited_from(address.provenance_path, owner, provenance),
        alternatives=_alternatives(detail) if address.at_union else (),
        union_path=address.union_path,
        structural_arms=address.structural_arms,
        union_member=address.union_member,
        unknown_field=detail["type"] == "extra_forbidden",
        arm_key=address.arm_key if detail["type"] in ("missing", "extra_forbidden") else None,
    )


def _unsafe_mapping_prefixes(
    model_cls: type[BaseModel],
    details: Sequence[ErrorDetails],
) -> tuple[tuple[int | str, ...], ...]:
    """Locations Pydantic made unsafe by rendering a non-string map key.

    Pydantic preserves an integer key in ``loc`` but renders other
    non-string keys into strings. The related value error then carries the
    same rendered segment with no key marker and no raw key. Classifying the
    complete batch first lets every error sharing that prefix stop at the
    owning mapping. Only the marker and the raw key's concrete type are
    inspected; the authored key is never compared, hashed, or rendered.
    """
    prefixes: list[tuple[int | str, ...]] = []
    for detail in details:
        loc = detail["loc"]
        if (
            loc
            and loc[-1] == _KEY_MARKER
            and type(detail.get("input")) is not str
            and _resolve_path(model_cls, loc).terminal_key_marker
        ):
            prefixes.append(loc[:-1])
    return tuple(prefixes)


def _collapsed(problems: list[_Problem]) -> list[_Problem]:
    """One union's failure as the ONE problem the operator has.

    Pydantic tries every member of an undiscriminated union and reports a
    failure per member, so the operator's single mistake arrives as
    several problems. Which of them are worth showing depends on how far
    the members got, and there are exactly two cases.

    **No member accepted the value's shape.** Every report is a shape
    rejection, and none of them is more right than the others, so they
    fold into one line naming the alternatives: ``backend_mappings.b: 3``
    arrives as three problems and reads as "must be a string, a table, or
    False".

    **A member accepted the shape and failed on the content.** That
    member is the arm the operator meant, and its report is the only one
    worth reading. The other members' shape rejections are noise, and
    loud noise: a ``{account}`` table missing its ``reference`` led with
    "must be a string" (the ``op://`` arm's rejection) before saying
    anything true, and a malformed ``op://`` string trailed with "must be
    a table". Those lines are dropped here, which is what
    :attr:`_Problem.union_path` exists to make possible: the surviving
    report sits at a DEEPER address than the rejections, so ``path``
    alone cannot tell that they are the same union's.

    A shape rejection is exactly a problem carrying
    :attr:`_Problem.alternatives`, so "some member got past the shape" is
    read off the batch rather than re-derived: see that attribute.

    One narrowness is deliberate. A collapse only ever merges problems at
    ONE address, so a union nested inside another union's member keeps
    its own line rather than having its alternatives merged into the
    outer union's. Its arm noise is still dropped when an outer member
    got further, which is the case that matters.
    """
    problems = _collapsed_structural(problems)
    entered = {
        problem.union_path for problem in problems if problem.union_path is not None and not problem.alternatives
    }
    answered = [problem for problem in problems if not problem.alternatives or problem.union_path not in entered]
    return _merged_alternatives(answered)


def _collapsed_structural(problems: list[_Problem]) -> list[_Problem]:
    """A structural union's member reports as one model-derived answer."""
    groups: dict[tuple[str, tuple[type[BaseModel], ...]], list[_Problem]] = {}
    for problem in problems:
        if problem.union_path is not None and problem.structural_arms:
            groups.setdefault((problem.union_path, problem.structural_arms), []).append(problem)
    if not groups:
        return problems
    collapsed: list[_Problem] = []
    emitted: set[tuple[str, tuple[type[BaseModel], ...]]] = set()
    for problem in problems:
        if problem.union_path is None or not problem.structural_arms:
            collapsed.append(problem)
            continue
        key = (problem.union_path, problem.structural_arms)
        if key in emitted:
            continue
        emitted.add(key)
        group = groups[key]
        about_table = [item for item in group if item.arm_key is not None]
        if not about_table or any(item.union_member is None for item in about_table):
            # Not a table, or a report whose arm the walk could not name:
            # nothing can be inferred from which arms reported.
            collapsed.extend(group)
            continue
        selected = _addressed_arm(problem.structural_arms, about_table)
        if selected is not None:
            # The addressed arm's own reports may be the ones the walk could
            # not attribute, and a failure must never render as no problem.
            collapsed.extend([item for item in group if item.union_member is selected] or group)
            continue
        collapsed.extend(_structural_shape_problems(problem, about_table))
    return collapsed


def _addressed_arm(arms: tuple[type[BaseModel], ...], about_table: list[_Problem]) -> type[BaseModel] | None:
    """The one arm the rejected table addresses, or ``None``: the arm that
    missed no field and refused no key."""
    accepting = [arm for arm in arms if all(item.union_member is not arm for item in about_table)]
    return accepting[0] if len(accepting) == 1 else None


def _structural_shape_problems(problem: _Problem, about_table: list[_Problem]) -> list[_Problem]:
    """Useful errors for a table whose keys identify no structural arm.

    An unknown key is reported at that key. Known keys that no single arm
    accepts together are reported once, at the table: each is valid alone,
    so blaming any one of them would be a guess.
    """
    arms = problem.structural_arms
    fields = {name for arm in arms for name in arm.model_fields}
    refused = {item.arm_key for item in about_table if item.unknown_field and item.arm_key is not None}

    def refusing(names: set[str]) -> list[_Problem]:
        return [item for item in about_table if item.unknown_field and item.arm_key in names]

    unknown = [
        _Problem(
            path=".".join(filter(None, (problem.union_path, name))),
            message=f"unknown field; expected one of: {', '.join(sorted(fields))}",
            inherited_from=_agreed_origin(refusing({name})),
        )
        for name in sorted(refused - fields)
    ]
    known = refused & fields
    conflict: list[str] = []
    if not any(known <= arm.model_fields.keys() for arm in arms):
        conflict = list(dict.fromkeys(name for arm in arms for name in arm.model_fields if name in known))
    if unknown and not conflict:
        return unknown
    alternatives = []
    for arm in arms:
        required = []
        for name, field in arm.model_fields.items():
            marker = shape_of(field).marker
            if field.is_required() and not (marker is not None and marker.default_template is not None):
                required.append(name)
        alternatives.append(" + ".join(required) or "no required fields")
    if conflict:
        refusal = f"{_joined(conflict, 'and')} cannot {'all ' if len(conflict) > 2 else ''}be used together"
    else:
        refusal = "must match exactly one table shape"
    return [
        *unknown,
        _Problem(
            path=problem.union_path or "",
            message=f"{refusal}; required fields by alternative: {' or '.join(alternatives)}",
            inherited_from=_agreed_origin(refusing(set(conflict)) if conflict else about_table),
        ),
    ]


def _agreed_origin(problems: list[_Problem]) -> str | None:
    """Where one line standing for ``problems`` was inherited from, when
    they all name the same declarer."""
    origins = {item.inherited_from for item in problems}
    return origins.pop() if len(origins) == 1 else None


def _merged_alternatives(problems: list[_Problem]) -> list[_Problem]:
    """A run of shape rejections at one address as a single line naming
    every shape the value could have taken."""
    collapsed: list[_Problem] = []
    for problem in problems:
        previous = collapsed[-1] if collapsed else None
        if previous is None or not problem.alternatives or not previous.alternatives or previous.path != problem.path:
            collapsed.append(problem)
            continue
        # Deduplicated, because a two-arm union of models reports "a
        # table" once per arm.
        merged = previous.alternatives + tuple(
            item for item in problem.alternatives if item not in previous.alternatives
        )
        collapsed[-1] = _Problem(
            path=previous.path,
            message="must be " + _joined(merged, "or"),
            inherited_from=previous.inherited_from,
            alternatives=merged,
            union_path=previous.union_path,
        )
    return collapsed


def _alternatives(detail: ErrorDetails) -> tuple[str, ...]:
    """The shape this error says the value could have taken, as one item
    of an alternatives list, or nothing when it names no shape."""
    if detail["type"] == "literal_error":
        # Pydantic pre-formats the values ("'a' or 'b'"), which reads as
        # one alternative of the outer list without further work.
        expected = (detail.get("ctx") or {}).get("expected")
        return (expected,) if isinstance(expected, str) else ()
    phrase = _ALTERNATIVE_PHRASES.get(detail["type"])
    return (phrase,) if phrase is not None else ()


def _joined(items: Sequence[str], conjunction: str) -> str:
    """``items`` as prose: "a", "a or b", "a, b, or c"."""
    if len(items) <= 1:
        return "".join(items)
    if len(items) == 2:
        return f"{items[0]} {conjunction} {items[1]}"
    return ", ".join(items[:-1]) + f", {conjunction} {items[-1]}"


def _normalized_provenance(
    provenance: Mapping[str, RefOwner] | Mapping[ProvenancePath, RefOwner],
) -> dict[ProvenancePath, RefOwner]:
    """Normalize the error bridge's legacy top-level string keys once."""
    return {(path,) if isinstance(path, str) else path: declarer for path, declarer in provenance.items()}


def _inherited_from(
    path: ProvenancePath,
    owner: RefOwner,
    provenance: Mapping[ProvenancePath, RefOwner] | None,
) -> str | None:
    """The owner that declared the value at ``path``, when that is someone
    other than ``owner``; ``None`` otherwise.

    ``None`` covers the three uninteresting cases together: the blob was
    not merged (no provenance at all), the path has no recorded declarer,
    or the declarer is the owner already named at the head of the line,
    where a tail would only repeat it. Longest-prefix lookup lets a child
    inherit attribution from a replaced parent or the capability root.
    """
    if not provenance:
        return None
    declarer = longest_prefix_value(provenance, path)
    return None if declarer is None or declarer == owner else declarer.display


def _owner_framed(owner: RefOwner, problem: _Problem) -> str:
    return f"{owner.display}.{problem.render()}" if problem.path else f"{owner.display}: {problem.render()}"


def _framed_batch(
    problems: Sequence[_Problem],
    owner: RefOwner,
    location: SourceLocation | None,
) -> str:
    """The batch as text, one line per problem.

    A path, a message, or a declarer can carry operator-written text, so
    every line is escaped where it is displayed: :func:`located` escapes the
    one it frames, and the lines under it are escaped here. The problems keep
    the original keys, which is what matching and attribution read.
    """
    if len(problems) == 1:
        return located(location, _owner_framed(owner, problems[0]))
    lines = [located(location, f"{owner.display}: {len(problems)} problems")]
    lines.extend(f"  {escape_terminal_unsafe(problem.render())}" for problem in problems[:MAX_ERROR_LINES])
    if len(problems) > MAX_ERROR_LINES:
        lines.append(f"  ... and {len(problems) - MAX_ERROR_LINES} more")
    return "\n".join(lines)


def location_text(location: SourceLocation | None) -> str | None:
    """The bare ``~/path:42`` an operator can navigate to, or ``None``
    when there is no such place.

    The single authority for the sentinel rule, so that the two ways a
    location reaches an operator (as :func:`located`'s prefix, or named
    inline inside a message) cannot answer differently.

    ``SourceLocation`` carries its own sentinels and they are honored
    rather than rendered: ``line == 0`` means the resource was not
    introduced by a specific declaration site, so the file is named
    without a position (no editor has a line 0), and the synthesized path
    means there is no file either (a framework-constructed row), which is
    nowhere to send anyone.

    The path renders home-relative, matching every other operator-facing
    rendering of a config path, and escaped, because a file name may hold a
    line break or another character that must not reach a terminal raw. The
    result is for display; ``location.file`` is what opens the file.
    """
    if location is None or location.file == SYNTHESIZED_PATH:
        return None
    where = escape_terminal_unsafe(format_host_path(location.file))
    return f"{where}:{location.line}" if location.line else where


def located(location: SourceLocation | None, text: str) -> str:
    """``text`` prefixed with where the operator can go and fix it.

    Public because a config error does not have to come from pydantic to
    deserve the same frame. A pre-validation refusal (the envelope and
    duplicate checks in :mod:`agentworks.manifests`) raises its own
    ``ConfigError`` about the same document, at the same moment, with the
    same location in hand, and an operator reading a batch of manifest
    errors should not find one of them framed differently because of
    where in the pipeline it was raised.

    A location an operator cannot navigate to is worse than no location,
    so :func:`location_text`'s ``None`` frames nothing at all.

    ``text`` is ONE line, and the result is always one line: it may quote a
    name or key an operator wrote, so anything unsafe on a terminal, a line
    break included, is escaped. A caller whose message really spans lines
    frames the first and escapes the rest itself.
    """
    where = location_text(location)
    line = escape_terminal_unsafe(text)
    return line if where is None else f"{where}: {line}"


# -- Message normalization ----------------------------------------------------


def _message(detail: ErrorDetails, address: _Address) -> str:
    """The operator-facing phrasing for one error.

    The contextual cases come first because they read values out of
    pydantic's ``ctx``; everything else is the flat table, and anything
    in neither keeps pydantic's own message.
    """
    contextual = _contextual_message(detail, address)
    if contextual is not None:
        return contextual
    return _TYPE_MESSAGES.get(detail["type"], detail["msg"])


def _contextual_message(detail: ErrorDetails, address: _Address) -> str | None:
    """The phrasing for the error types whose text depends on the model
    or on the error's context, or ``None`` to leave it to the table.

    Takes the whole :class:`_Address` because the walk is what knows the
    MODEL behind an error: the unknown-key message needs the container to
    list its fields, and the missing-tag message needs the union's arms to
    list its modes. Pydantic supplies neither.

    Each of these returns ``None`` when the fact it needs is not where it
    should be, which puts the message back on pydantic's own text rather
    than on a guess.
    """
    container = address.container
    ctx: Mapping[str, object] = detail.get("ctx") or {}
    match detail["type"]:
        case "missing":
            return _missing_union_block(address)
        case "extra_forbidden":
            message = _unknown_field(container)
            if (
                container is not None
                and container.__module__ in {"agentworks.agents.template", "agentworks.vms.admin"}
                and detail["loc"][-1:] in (("claude_marketplaces",), ("claude_plugins",))
            ):
                message += "; move Claude setup into harness_integrations under the claude-code map key"
            return message
        case "string_too_short":
            # Only the min-length-1 case means "must not be empty".
            # Saying that for ``min_length=3`` would be a paraphrase that
            # is simply false, so pydantic's exact wording wins there.
            return "must not be empty" if ctx.get("min_length") == 1 else None
        case "string_pattern_mismatch":
            # The shared non-blank constraint has one framework-wide
            # meaning, so it keeps the semantic error its former validator
            # produced. Every other constrained STRING shape is rendered
            # from its pattern rather than paraphrased, because only its
            # field knows what that pattern means. The intent belongs in
            # the field's description, which the sample and explain
            # surfaces render beside it.
            #
            # Backticks rather than the ``/.../`` a regex usually wears:
            # one shipped pattern (a github ``repos`` entry) contains a
            # slash, so slash delimiters would leave an operator unable to
            # see where the rule ends.
            pattern = ctx.get("pattern")
            if pattern == NON_BLANK_PATTERN:
                return "must contain a non-whitespace character"
            return f"must match `{pattern}`" if isinstance(pattern, str) else None
        case "literal_error":
            expected = ctx.get("expected")
            # Pydantic pre-formats the alternatives ("'a', 'b' or 'c'"),
            # so they are quoted here rather than re-derived from the
            # annotation, which would be a second enumeration to keep in
            # sync with the first.
            return f"must be one of: {expected}" if isinstance(expected, str) else None
        case "bool_type":
            return _quoted_boolean(detail.get("input"))
        case "union_tag_not_found":
            return _missing_tag(ctx, address.arms)
        case "union_tag_invalid":
            return _unknown_tag(detail, ctx)
        case "value_error" | "assertion_error":
            # A model validator's own exception. Pydantic renders it as
            # "Value error, <message>"; the prefix is its presentation and
            # the message is the author's, exactly like the pre-quoted
            # discriminator unquoted above. Reading the message off the
            # context rather than stripping a prefix off the text keeps
            # this from depending on that rendering.
            error = ctx.get("error")
            return str(error) if isinstance(error, Exception) else None
        case _:
            return None


@cache
def _loader_booleans() -> Mapping[str, bool]:
    """Every plain scalar the manifest loader reads as a boolean, mapped
    to the boolean it becomes.

    Derived from pyyaml's own table through a real load rather than
    listed, the way ``manifests.emit.YAML_11_ONLY_BOOLEANS`` is derived in
    its own tests. The question this answers is what the LOADER would have
    done with the same text unquoted, so the loader's parser is the only
    honest source for it.

    Two messages read it, from opposite directions. :func:`_quoted_boolean`
    asks whether a STRING would have been a boolean unquoted; the missing
    half of :func:`_unknown_tag` asks which spellings produce the BOOLEAN
    it is holding, which is why the value is carried and not just the key.

    Imported inside the function: this package is the model layer and
    nothing else in it depends on the serialization format. The dependency
    is real but narrow, and it belongs to these messages.
    """
    import yaml

    words = yaml.constructor.SafeConstructor.bool_values
    casings = {casing for word in words for casing in (word.lower(), word.upper(), word.capitalize())}
    loaded = {text: yaml.safe_load(f"a: {text}")["a"] for text in casings}
    return {text: value for text, value in loaded.items() if isinstance(value, bool)}


def _plain_spellings_of(value: bool) -> str:
    """The lowercase plain scalars the loader reads as ``value``, listed
    for an operator (``'on', 'true' or 'yes'``).

    Lowercase only: the casings are the same three words shouted, and a
    list of nine says no more than a list of three about what to do.
    Quoted and joined the way pydantic pre-formats ``expected_tags``, so
    the two lists in one message are punctuated alike.
    """
    words = sorted(repr(text) for text, loaded in _loader_booleans().items() if loaded is value and text.islower())
    return " or ".join([", ".join(words[:-1]), words[-1]] if len(words) > 1 else words)


def _quoted_boolean(value: object) -> str | None:
    """ "must be a boolean", naming the quotes when they are the cause.

    This message is now the ONLY signal an operator gets for a quoted
    ``"no"``. The emitted schema deliberately accepts it: under YAML 1.2 a
    bare ``no`` and a quoted ``"no"`` are the same parsed string, so the
    widening that stopped editors red-underlining the valid bare form also
    made them silent on the invalid quoted one (emission LLD, section
    2.3). The editor having nothing to say is what puts the whole weight
    here.

    Naming the cause rather than the shape, because "must be a boolean"
    reads as a contradiction to someone looking at a line that says
    ``no``: the value is right and the quotes are what is wrong. The
    field docstrings say the same thing in advance; this says it at the
    moment it happens.

    Only for a string the loader would have read as a boolean. Anything
    else (``verify_ssl: 5``) goes back to the flat table, because the
    quotes are not the story there.
    """
    if isinstance(value, str) and value in _loader_booleans():
        return f"must be a boolean, and '{value}' is quoted, which makes it a string; write it unquoted"
    return None


def _unknown_field(container: type[BaseModel] | None) -> str:
    """The unknown-key message, naming the valid fields.

    Naming them is the whole reason ``model_cls`` is a parameter of this
    module: it is where we beat pydantic's default text, and it matches
    what today's hand-rolled validators say ("unknown azure-vm platform
    field(s): ..."). Sorted, as every other unknown-key message in the
    codebase lists its alternatives.

    A hidden field is not offered, because it is not a field the operator
    may write HERE: a declared row carries its envelope metadata and its
    provenance beside its spec fields, and listing those would answer an
    operator's mistake with a worse one.
    """
    fields = model_fields_of(container) if container is not None else None
    if not fields:
        return "unknown field"
    offered = sorted(name for name, field in fields.items() if not is_hidden(field))
    if not offered:
        return "unknown field"
    return "unknown field; expected one of: " + ", ".join(offered)


def _missing_union_block(address: _Address) -> str | None:
    """ "is required", naming the choices when the missing field is a
    tagged BLOCK rather than a value.

    ``None`` for every ordinary field, which puts the message back on the
    table's bare ``is required``: that is the whole message for a missing
    ``region``, and there is nothing else true to say about it.

    A missing union is different in kind. ``auth: is required`` tells an
    operator to write a field without telling them it is a choice, and
    the choice is the only hard part; the modes are two lookups away in
    ``explain``. This and :func:`_missing_tag` are one mistake a
    keystroke apart (the block absent, and the block present without its
    tag), so they answer with the same list.

    Only required tagged unions reach this path; a union with a declared
    default loads its absent case.
    """
    if not address.arms or not address.discriminator:
        return None
    # "is one of:" rather than the tag errors' "registered:", because this
    # names the field's own shape rather than answering a tag the operator
    # wrote; it is the phrasing ``literal_error`` and ``extra_forbidden``
    # already use for "here are the values that go here".
    choices = ", ".join(repr(arm.tag) for arm in address.arms)
    return f"is required; its '{address.discriminator}' is one of: {choices}"


def _missing_tag(ctx: Mapping[str, object], arms: tuple[UnionArmType, ...]) -> str | None:
    """The no-arm-selected message: the operator wrote the block and not
    the key that says which KIND of block it is.

    Names the choices, which is the whole job. Pydantic supplies
    ``expected_tags`` for a WRONG tag and nothing at all for a missing
    one, so an operator who typed a typo was shown the menu and an
    operator who typed nothing was shown ``mode is required`` and left to
    find it. The arms come from the loc walk instead, which stands on the
    union at exactly this moment.

    Quoted and comma-joined to match pydantic's own ``expected_tags``
    rendering, so the two messages about one union read alike.
    """
    tag_field = _unquoted(ctx.get("discriminator"))
    if not tag_field:
        return None
    if not arms:
        return f"{tag_field} is required"
    return f"{tag_field} is required; registered: " + ", ".join(repr(arm.tag) for arm in arms)


def _unknown_tag(detail: ErrorDetails, ctx: Mapping[str, object]) -> str | None:
    """The bad-capability-name message: the operator named an arm that
    the union does not have.

    A BOOLEAN tag is called out rather than quoted, because quoting it
    prints something nobody typed: pydantic stringifies the value, so
    ``mode: true`` arrives as the tag ``'True'``, Python's spelling of a
    word the document spells ``true``. The loader is what turned the word
    into a boolean, so the fix is the loader's, and it is the mirror of
    :func:`_quoted_boolean`: there an operator quoted a boolean and got a
    string, here they left a name unquoted and got a boolean.

    Which of the three spellings they wrote is unknowable from the parsed
    value, so all of them are named. That also covers the case this is
    really protecting, an arm legitimately tagged ``no`` or ``on``, where
    the value is right and only the quoting is wrong.
    """
    tag_field = _unquoted(ctx.get("discriminator"))
    tag = ctx.get("tag")
    expected = ctx.get("expected_tags")
    if not tag_field or not isinstance(tag, str) or not isinstance(expected, str):
        return None
    written = detail.get("input")
    value = written.get(tag_field) if isinstance(written, Mapping) else None
    if isinstance(value, bool):
        return (
            f"unknown {tag_field}: an unquoted {_plain_spellings_of(value)} is a boolean rather than a "
            f"name, so quote it to name one; registered: {expected}"
        )
    return f"unknown {tag_field} {tag!r}; registered: {expected}"


def _unquoted(value: object) -> str | None:
    """Pydantic renders a discriminator field name already quoted
    (``"'name'"``); the quotes are its presentation, not the name."""
    if not isinstance(value, str):
        return None
    return value[1:-1] if len(value) >= 2 and value.startswith("'") and value.endswith("'") else value


# -- ``loc`` to the path the operator wrote -----------------------------------


@dataclass(frozen=True)
class _AtModel:
    """The next ``loc`` segment names a field of this model, or is an
    unknown key in it."""

    model: type[BaseModel]


@dataclass(frozen=True)
class _AtTag:
    """The next ``loc`` segment is a discriminated union's arm tag.

    Pydantic inserts the selected arm's tag as a path segment, but the
    operator wrote no such key: for ``platform: {name: lima, placement: 8}``
    the loc is ``('platform', 'lima', 'placement')`` and the address the
    operator can act on is ``platform.placement``. Knowing the arms is
    what lets the tag be dropped only when it really is one.

    NESTED unions get the same treatment by the same rule, which is what
    keeps a bad key inside lima's ``placement`` reading as
    ``platform.placement.host`` rather than growing a ``ssh`` segment in
    the middle.
    """

    arms: tuple[UnionArmType, ...]

    discriminator: str | None = None
    """The field name carrying the tag. Pydantic supplies this in ``ctx``
    for its own two tag errors but not for ``missing``, which is reported
    on the field that HOLDS the union rather than on the tag inside it."""


@dataclass(frozen=True)
class _AtUnion:
    """The next ``loc`` segment names one MEMBER of an undiscriminated
    union.

    Pydantic tries every member and reports an error per failure, each
    prefixed with that member's own name: for a mapping declared
    ``str | AccountRef``, a bad value reports ``('str',)`` and
    ``('AccountRef', ...)``. The operator wrote neither segment, and the
    second is an internal class name, so both are dropped, and the walk
    continues INSIDE the named member when it is a model, which is what
    keeps an unknown-key message able to list the valid fields.
    """

    members: tuple[object, ...]

    structural_arms: tuple[type[BaseModel], ...] = ()


@dataclass(frozen=True)
class _AtElement:
    """The next ``loc`` segment addresses one element of a collection: a
    list index or a table key, both of which the operator DID write."""

    item_annotation: object
    """The annotation at the next depth.

    Keeping the annotation rather than a one-level projection lets the
    cursor classify another collection, union, or model only when the walk
    reaches it. That preserves arbitrary collection depth without building
    a parallel recursive shape model.
    """

    mapping: bool
    """Whether the elements are addressed by an operator-written KEY.
    Only a mapping can produce pydantic's ``[key]`` marker, so this is
    what lets the marker be dropped without also dropping a table key
    that is genuinely spelled that way."""


#: Where a ``loc`` walk currently stands. ``None`` is "lost track", which
#: is not a failure: the remaining segments render verbatim, which is
#: pydantic's own rendering and is never wrong, only less polished.
_Cursor = _AtModel | _AtTag | _AtUnion | _AtElement | None


@dataclass(frozen=True)
class _Address:
    """Where one error happened, as the operator can address it."""

    path: str
    """The dotted address the operator wrote, empty for a whole-document
    problem."""

    provenance_path: ProvenancePath
    """The same address as normalized model-aware path segments.

    Unlike :attr:`path`, this is data rather than presentation. It is
    assembled during the walk so rendered dots and brackets are never
    parsed back into field names, mapping keys, or list positions.
    """

    container: type[BaseModel] | None
    """The model that CONTAINS the last segment, which is what an
    unknown-key message lists the valid fields of."""

    at_union: bool
    """Whether the walk ended ON an undiscriminated union rather than
    inside one of its members: the mark that this error is one member's
    report of a single failure the operator sees once."""

    union_path: str | None
    """The address of the OUTERMOST undiscriminated union the walk passed
    through, whether it ended there or carried on into a member. ``None``
    when it passed through none. See :attr:`_Problem.union_path`."""

    terminal_key_marker: bool
    """Whether the final ``loc`` segment is Pydantic's key marker.

    The spelling alone is insufficient because an operator may write a
    valid mapping key literally named ``[key]``. Only the model-aware walk
    can distinguish that key from Pydantic's following marker segment.
    """

    arms: tuple[UnionArmType, ...] = ()
    """The arms of the DISCRIMINATED union the walk ended standing on,
    with :attr:`discriminator` naming the field that selects among them.
    Empty everywhere else.

    The counterpart of :attr:`container`: that names the model whose
    fields an unknown key could have been, this names the arms the tag
    could have selected. Both are facts pydantic's ``ctx`` leaves out and
    the walk has in hand.

    Populated for two errors that look unrelated and are the same
    operator mistake one keystroke apart: a block written without its tag
    (``union_tag_not_found``) and the block not written at all
    (``missing``). The walk lands on the union either way, because the
    last segment of both locs is the field that HOLDS it."""

    discriminator: str | None = None
    """The tag field of that union (``mode``), or ``None``."""

    structural_arms: tuple[type[BaseModel], ...] = ()
    union_member: type[BaseModel] | None = None
    arm_key: str | None = None
    """The key the ``loc`` ends on when that key sits directly inside a union
    member, or ``None`` when the error is about the member itself or
    something deeper in it."""


def _resolve_path(
    model_cls: type[BaseModel],
    loc: tuple[int | str, ...],
    unsafe_mapping_prefixes: tuple[tuple[int | str, ...], ...] = (),
) -> _Address:
    """``loc`` as the address the operator can act on.

    Walking the model alongside the loc is what makes every adjustment
    honest: a union arm tag is dropped because the model says it is one,
    a key marker is dropped only where a mapping key can produce one, and
    an index becomes ``[i]`` on the field that holds the collection.
    """
    parts: list[str] = []
    provenance_parts: list[str | int] = []
    provenance_open = True
    cursor: _Cursor = _initial_cursor(model_cls)
    container: type[BaseModel] | None = None
    at_union = False
    union_path: str | None = None
    structural_arms: tuple[type[BaseModel], ...] = ()
    union_member: type[BaseModel] | None = None
    member_index: int | None = None
    arm_key: str | None = None
    after_mapping_key = False
    terminal_key_marker = False
    last = len(loc) - 1
    for index, segment in enumerate(loc):
        if any(_same_location(loc[: index + 1], prefix) for prefix in unsafe_mapping_prefixes):
            break
        # Pydantic appends the key marker AFTER the key it is about, so it
        # is always the final segment. A mapping whose values are mappings
        # creates one unavoidable ambiguity: a malformed outer key's marker
        # and a literal inner key named ``[key]`` have the same location.
        # Treating it as the marker is the value-safe answer because it keeps
        # a rendered malformed key out of both address forms. A direct
        # mapping key named ``[key]`` is unambiguous because there is no
        # preceding mapping key.
        if segment == _KEY_MARKER and after_mapping_key and index == last:
            terminal_key_marker = True
            continue
        container = cursor.model if isinstance(cursor, _AtModel) else None
        at_union = isinstance(cursor, _AtUnion)
        if isinstance(cursor, _AtUnion) and union_path is None:
            # The segment about to be consumed is a member LABEL, so the
            # path built so far is the union's own address, whether this
            # error stops here or continues inside the member. First one
            # wins: see ``_Problem.union_path`` for why outermost.
            union_path = ".".join(parts)
            structural_arms = cursor.structural_arms
            member_index = index
        if isinstance(cursor, _AtUnion) and isinstance(segment, str) and union_member is None:
            candidate = next((m for m in cursor.members if getattr(m, "__name__", None) == segment), None)
            union_member = candidate if is_model(candidate) else None
        if index == last and member_index is not None and index == member_index + 1 and isinstance(segment, str):
            arm_key = segment
        if provenance_open:
            provenance_open = _append_provenance_segment(provenance_parts, cursor, segment)
        after_mapping_key = isinstance(cursor, _AtElement) and cursor.mapping
        keep, cursor = _advance(cursor, segment)
        if not keep:
            continue
        if isinstance(segment, int):
            _append_index(parts, segment)
        else:
            parts.append(segment)
    return _Address(
        path=".".join(parts),
        provenance_path=tuple(provenance_parts),
        container=container,
        at_union=at_union,
        union_path=union_path,
        terminal_key_marker=terminal_key_marker,
        # Where the walk STOPPED, rather than the cursor each segment was
        # read against: both union messages are reported on the field that
        # HOLDS the union, so the last segment consumed is what lands the
        # walk on the arms they name.
        arms=cursor.arms if isinstance(cursor, _AtTag) else (),
        discriminator=cursor.discriminator if isinstance(cursor, _AtTag) else None,
        structural_arms=structural_arms,
        union_member=union_member,
        arm_key=arm_key,
    )


def _same_location(left: tuple[int | str, ...], right: tuple[int | str, ...]) -> bool:
    """Type-sensitive equality for Pydantic-owned location segments."""
    return len(left) == len(right) and all(type(a) is type(b) and a == b for a, b in zip(left, right, strict=True))


def _append_provenance_segment(
    parts: list[str | int],
    cursor: _Cursor,
    segment: int | str,
) -> bool:
    """Append one model-addressable segment, returning whether to continue.

    Union member labels and tags are dispatch detail rather than authored
    path segments. A malformed non-string mapping key is neither a string
    field nor a list position, so attribution stops at the owning mapping
    without interpreting the key or any location below it.
    """
    if isinstance(cursor, (_AtTag, _AtUnion)):
        return True
    if isinstance(cursor, _AtModel):
        if not isinstance(segment, str):
            return False
        parts.append(segment)
        return True
    if isinstance(cursor, _AtElement):
        if cursor.mapping:
            if not isinstance(segment, str):
                return False
            parts.append(segment)
            return True
        if not isinstance(segment, int):
            return False
        parts.append(segment)
        return True
    return False


def _initial_cursor(
    model_cls: type[BaseModel],
    unwrapping_roots: tuple[type[BaseModel], ...] = (),
) -> _Cursor:
    """Where the walk starts.

    A root model's value IS the document, so pydantic's loc never
    mentions its one ``root`` field: the walk starts inside whatever the
    root wraps, or nowhere at all when the root is a bare scalar (whose
    errors carry an empty loc anyway).
    """
    if not issubclass(model_cls, RootModel):
        return _AtModel(model_cls)
    if any(seen is model_cls for seen in unwrapping_roots):
        return None
    fields = model_fields_of(model_cls)
    root = fields.get("root") if fields is not None else None
    return _cursor_for(root, (*unwrapping_roots, model_cls)) if root is not None else None


def _advance(cursor: _Cursor, segment: int | str) -> tuple[bool, _Cursor]:
    """Consume one ``loc`` segment: whether it belongs in the rendered
    path, and where the walk stands after it."""
    if isinstance(cursor, _AtTag) and isinstance(segment, str):
        for arm in cursor.arms:
            if arm.tag == segment:
                return False, _AtModel(arm.model)
        return True, None
    if isinstance(cursor, _AtUnion) and isinstance(segment, str):
        # Dropped by POSITION, not by matching a spelling: pydantic labels
        # each member in its own vocabulary ("str", "constrained-str", a
        # class name), and a recognizer for those spellings would be a
        # second thing to keep in sync with pydantic. What is reliable is
        # that the segment immediately after an undiscriminated union IS
        # the member label, which the operator never wrote either way.
        # The walk continues inside a member it can name, which is what
        # keeps that member's field list available.
        member = next((m for m in cursor.members if getattr(m, "__name__", None) == segment), None)
        return False, _initial_cursor(member) if is_model(member) else None
    if isinstance(cursor, _AtElement):
        return True, _cursor_for(FieldInfo.from_annotation(cast("Any", cursor.item_annotation)))
    if isinstance(cursor, _AtModel) and isinstance(segment, str):
        fields = model_fields_of(cursor.model)
        field = fields.get(segment) if fields is not None else None
        return True, None if field is None else _cursor_for(field)
    return True, None


def _cursor_for(
    field: FieldInfo,
    unwrapping_roots: tuple[type[BaseModel], ...] = (),
) -> _Cursor:
    """Where a walk stands once it has entered a field of this shape."""
    shape = shape_of(field)
    if shape.nested_model is not None:
        return _initial_cursor(shape.nested_model, unwrapping_roots)
    if shape.collection is not None:
        item = element_annotation(field.annotation)
        return None if item is None else _AtElement(item, mapping=shape.collection is Collection.MAPPING)
    if shape.arms:
        return _AtTag(shape.arms, shape.discriminator)
    if shape.union_members:
        return _AtUnion(shape.union_members, shape.structural_arms)
    return None


def _append_index(parts: list[str], index: int) -> None:
    """An index belongs to the segment before it (``vm_sizes[1]``), not
    beside it."""
    if parts:
        parts[-1] += f"[{index}]"
    else:
        parts.append(f"[{index}]")
