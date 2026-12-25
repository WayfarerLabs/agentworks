"""Tests for the error bridge.

The backbone of this file is the FRD's representative-mistakes corpus
(unknown key, wrong type, missing required field, bad capability name),
each asserting owner framing and file/position context at least as good
as what the hand-rolled validators produce today.

Framing is pinned at BOTH cardinalities, because that is where the
design nearly broke: a single error has to keep decode's shipped
one-line shape, and a MULTI-error batch has to leave no line unlocated,
which neither of today's call-site framings can do. A test that only
checks "framing composes without doubling" passes vacuously on one line,
so the multi-error case is asserted explicitly.
"""

from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, cast

import pytest
from pydantic import Field, model_validator
from pydantic import ValidationError as PydanticValidationError

from agentworks.env import EnvEntry
from agentworks.errors import ConfigError
from agentworks.schema import (
    MAX_ERROR_LINES,
    AgwModel,
    AgwRootModel,
    RefOwner,
    StructuralUnion,
    config_error_from,
    filled_defaults,
    structural_union_error,
)
from agentworks.schema import errors as schema_errors
from agentworks.schema.errors import _problems
from agentworks.source_location import SourceLocation, synthesized
from agentworks.terminal import TERMINAL_UNSAFE_CATEGORIES

from ._fixture_models import (
    CatalogLike,
    MappingValueLike,
    OneArmSite,
    PrincipalLike,
    ShoutyKey,
    SiteLike,
    StringOrTableRoot,
    StringRoot,
    TableWithConstrainedKeys,
    TemplateLike,
    UndiscriminatedSite,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import BaseModel

OWNER = RefOwner(kind="vm-site", name="lab")
WHERE = SourceLocation(file=Path("sites.yaml"), line=12)
BASE_OWNER = RefOwner(kind="vm-site", name="base")
OTHER_BASE_OWNER = RefOwner(kind="vm-site", name="other-base")

#: One blob producing three problems in one arm: a wrong type and two
#: unknown keys. The multi-error framing has nothing to say on a
#: single-line message, so every batch assertion runs against this.
THREE_PROBLEMS: Mapping[str, object] = {"platform": {"name": "lima", "vm_host": 8, "regions": "x", "cpus": 1}}


class Choosy(AgwModel):
    """A model carrying the constrained and closed-choice spellings whose
    messages depend on the error's context rather than its type alone."""

    arch: Literal["arm64", "x86_64"] = "x86_64"
    label: str = Field(default="x", min_length=1)
    slug: str = Field(default="abc", min_length=3)


class Bounded(AgwModel):
    """A model with a bound the normalization table deliberately does not
    cover, so the fall-through has something real to carry."""

    cpus: int = Field(default=1, ge=1)


def _fails(model_cls: type[BaseModel], blob: object) -> PydanticValidationError:
    """The ``ValidationError`` ``blob`` raises against ``model_cls``.

    The boundary fill runs first, as it does at every real call site, so
    an owner-templated field never reports itself missing here and every
    failure is one the operator's own document earns.
    """
    with pytest.raises(PydanticValidationError) as caught:
        model_cls.model_validate(filled_defaults(model_cls, blob, OWNER))
    return caught.value


def _raised(
    model_cls: type[BaseModel],
    blob: object,
    *,
    location: SourceLocation | None = WHERE,
) -> ConfigError:
    return config_error_from(
        _fails(model_cls, blob),
        model_cls=model_cls,
        owner=OWNER,
        location=location,
    )


def _lines(model_cls: type[BaseModel], blob: object) -> list[str]:
    """The message ``blob`` produces, unlocated, split into lines.

    Unlocated so that a path or normalization assertion reads as the
    address and the message alone; the location framing is pinned in its
    own sections. A single problem renders as one owner-framed line, so
    most assertions below are a one-element list; several render as a
    header plus one indented line each.
    """
    return str(_raised(model_cls, blob, location=None)).splitlines()


# -- The representative-mistakes corpus ---------------------------------------
#
def test_an_unknown_key_names_the_fields_that_are_valid() -> None:
    lines = _lines(PrincipalLike, {"client_id": "c", "tenant_id": "t", "client_ids": 1})

    assert lines == ["vm-site/lab.client_ids: unknown field; expected one of: client_id, secret, tenant_id"]


def test_structural_collapse_uses_unknown_field_state_not_rendered_wording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rewording a member error cannot silently disable union collapse."""
    monkeypatch.setattr(schema_errors, "_unknown_field", lambda _container: "unexpected member field")

    problems = _problems(_fails(EnvEntry, {"secrit": "x"}), EnvEntry, OWNER)

    assert [(problem.path, problem.message) for problem in problems] == [
        ("secrit", "unknown field; expected one of: secret, value")
    ]


class LookupByName(AgwModel):
    """One arm, with an optional field of its own and one every arm has."""

    name: str
    version: str | None = None
    note: str | None = None


class LookupByTags(AgwModel):
    """The other arm, whose own field is a table."""

    tags: dict[str, str]
    note: str | None = None


class LookupHolder(AgwModel):
    """Structural union values under operator-written keys."""

    lookups: dict[str, Annotated[LookupByName | LookupByTags, StructuralUnion()]]


@pytest.mark.parametrize(
    ("lookup", "paths"),
    [
        ({"name": "n", "tags": {"agent": "SENTINEL"}}, ["lookups.kv"]),
        ({"name": "SENTINEL", "version": "SENTINEL", "tags": {"agent": "SENTINEL"}}, ["lookups.kv"]),
        ({"version": "SENTINEL", "tags": {"agent": "SENTINEL"}, "note": "SENTINEL"}, ["lookups.kv"]),
        ({"name": {"nested": "SENTINEL"}, "tags": {"agent": "SENTINEL"}}, ["lookups.kv"]),
        ({"name": "n", "tags": {"agent": "a"}, "other": {"deep": "SENTINEL"}}, ["lookups.kv.other", "lookups.kv"]),
        ({"name": "n", "other": {"deep": "SENTINEL"}}, ["lookups.kv.other"]),
        ({"a.b": "SENTINEL"}, ["lookups.kv.a.b"]),
        ({"name": {"nested": "SENTINEL"}}, ["lookups.kv.name"]),
    ],
    ids=[
        "both-arms",
        "both-arms-with-optional",
        "optional-of-one-arm",
        "both-arms-one-malformed",
        "both-arms-and-unknown",
        "unknown-holding-a-table",
        "unknown-with-a-dot",
        "one-arm-malformed",
    ],
)
def test_a_structural_table_is_blamed_at_its_own_keys_never_at_keys_inside_a_value(
    lookup: dict[str, object], paths: list[str]
) -> None:
    """A field that is itself a table is not the union's table, and a set
    of keys no arm accepts together is the table's problem, not one key's."""
    problems = _problems(_fails(LookupHolder, {"lookups": {"kv": lookup}}), LookupHolder, OWNER)

    assert [problem.path for problem in problems] == paths
    assert not any("SENTINEL" in problem.render() for problem in problems)


def test_a_structural_conflict_names_a_declarer_only_when_its_keys_share_one() -> None:
    exc = _fails(LookupHolder, {"lookups": {"kv": {"name": "n", "tags": {"agent": "a"}}}})
    name, tags = ("lookups", "kv", "name"), ("lookups", "kv", "tags")

    def origins(provenance: dict[tuple[str | int, ...], RefOwner]) -> list[str | None]:
        return [problem.inherited_from for problem in _problems(exc, LookupHolder, OWNER, provenance)]

    assert origins({name: BASE_OWNER, tags: BASE_OWNER}) == [BASE_OWNER.display]
    assert origins({name: BASE_OWNER, tags: OTHER_BASE_OWNER}) == [None]
    assert origins({name: BASE_OWNER}) == [None]
    assert origins({tags: BASE_OWNER}) == [None]


def test_an_unknown_structural_key_names_its_own_declarer() -> None:
    problems = _problems(
        _fails(LookupHolder, {"lookups": {"kv": {"zz": 1}}}),
        LookupHolder,
        OWNER,
        {("lookups", "kv", "zz"): BASE_OWNER},
    )

    assert [(problem.path, problem.inherited_from) for problem in problems] == [("lookups.kv.zz", BASE_OWNER.display)]


class Host(AgwModel):
    """An arm whose one required key the other arm requires too."""

    host: str


class HostPort(AgwModel):
    """The arm that a second required key tells apart."""

    host: str
    port: int


class EndpointHolder(AgwModel):
    """A structural union whose arms share a required key."""

    t: Annotated[HostPort | Host, StructuralUnion()]


class CheckedHostPort(HostPort):
    """An arm pydantic labels by its validator rather than by its name."""

    @model_validator(mode="after")
    def _check(self) -> CheckedHostPort:
        return self


class CheckedHolder(AgwModel):
    """A structural union with an arm whose reports name no arm."""

    t: Annotated[CheckedHostPort | Host, StructuralUnion()]


class Inner(AgwModel):
    """A block with its own missing and unknown fields to report."""

    first: str
    second: str


class NestedArm(AgwModel):
    """An arm holding a block."""

    inner: Inner


class NestedHolder(AgwModel):
    """A structural union with a block inside one arm."""

    t: Annotated[NestedArm | Host, StructuralUnion()]


@pytest.mark.parametrize(
    ("model", "value", "paths"),
    [
        (EndpointHolder, {"host": "h", "port": "x"}, ["t.port"]),
        (EndpointHolder, {"host": 8, "port": 1}, ["t.host"]),
        (EndpointHolder, {"host": 8}, ["t.host"]),
        (NestedHolder, {"inner": {"first": "a", "other": 1}}, ["t.inner.second", "t.inner.other"]),
    ],
)
def test_the_addressed_structural_arm_keeps_its_own_reports(
    model: type[AgwModel], value: object, paths: list[str]
) -> None:
    """Neither a required key both arms share nor a nested block's own
    missing and unknown fields hide which arm the table addresses."""
    assert structural_union_error(model) is None
    assert [problem.path for problem in _problems(_fails(model, {"t": value}), model, OWNER)] == paths


@pytest.mark.parametrize(
    ("value", "path"),
    [
        ({"host": "h", "port": "x"}, "t.port"),
        ({"host": "h", "port": 1, "zz": 1}, "t.zz"),
        ({"host": 8}, "t.host"),
        ({"port": 1}, "t.host"),
    ],
    ids=["wrong-type", "refuses-a-key", "misses-a-field", "both-miss-a-field"],
)
def test_an_arm_the_walk_cannot_name_still_reports_its_problems(value: object, path: str) -> None:
    assert structural_union_error(CheckedHolder) is None
    assert path in [problem.path for problem in _problems(_fails(CheckedHolder, {"t": value}), CheckedHolder, OWNER)]


@pytest.mark.parametrize(
    ("model", "blob_with", "problems"),
    [
        (LookupHolder, lambda key: {"lookups": {"kv": {"name": "n", "tags": {}, key: 1}}}, 2),
        (LookupHolder, lambda key: {"lookups": {key: {"name": 8}}}, 1),
        (PrincipalLike, lambda key: {"client_id": "c", "tenant_id": "t", key: 1}, 1),
        (CatalogLike, lambda key: {"vm_sizes": [{"cpus": 1, "memory": 1.0, "size": "s", key: 1}]}, 1),
    ],
    ids=["structural-union", "mapping-key", "plain-model", "inside-a-list"],
)
def test_an_operator_written_key_never_reaches_the_terminal_raw(
    model: type[AgwModel], blob_with: Callable[[str], object], problems: int
) -> None:
    key = "caf\u00e9\nkey"
    exc = _fails(model, blob_with(key))

    lines = str(config_error_from(exc, model_cls=model, owner=OWNER)).split("\n")

    # One line per problem, under a header when there are several.
    assert len(lines) == (1 if problems == 1 else problems + 1)
    assert not [c for line in lines for c in line if unicodedata.category(c) in TERMINAL_UNSAFE_CATEGORIES]
    assert any("caf\u00e9" in line for line in lines)
    assert any(key in problem.path for problem in _problems(exc, model, OWNER))


@pytest.mark.parametrize("blob", [{"tenant_id": "t"}, {}], ids=["one-problem", "several-problems"])
def test_a_hostile_file_path_never_reaches_the_terminal_raw(blob: object) -> None:
    where = SourceLocation(file=Path("si\n\u202etes.yaml"), line=12)

    text = str(_raised(PrincipalLike, blob, location=where))

    assert len(text.split("\n")) == (3 if blob == {} else 1)
    assert not [c for c in text.replace("\n", "") if unicodedata.category(c) in TERMINAL_UNSAFE_CATEGORIES]


def test_an_inherited_key_is_matched_unescaped_and_its_declarer_shown_escaped() -> None:
    blob = {"client_id": "c", "tenant_id": "t", "bad\nkey": 1}
    declarer = RefOwner(kind="vm-site", name="ba\u2028se")
    provenance: dict[tuple[str | int, ...], RefOwner] = {("bad\nkey",): declarer}
    exc = _fails(PrincipalLike, blob)

    problems = _problems(exc, PrincipalLike, OWNER, provenance)
    text = str(config_error_from(exc, model_cls=PrincipalLike, owner=OWNER, provenance=provenance))

    assert [problem.inherited_from for problem in problems] == [declarer.display]
    assert not [c for c in text if unicodedata.category(c) in TERMINAL_UNSAFE_CATEGORIES]


def test_a_wrong_type_says_what_the_field_must_be() -> None:
    assert _lines(PrincipalLike, {"client_id": 8, "tenant_id": "t"}) == ["vm-site/lab.client_id: must be a string"]


def test_a_missing_required_field_says_it_is_required() -> None:
    assert _lines(PrincipalLike, {"tenant_id": "t"}) == ["vm-site/lab.client_id: is required"]


def test_a_missing_required_UNION_also_names_the_choices_it_is_between() -> None:
    """A missing ``client_id`` is a value to supply; a missing ``platform``
    is a CHOICE to make, and the choice is the only hard part.

    ``platform: is required`` sends an operator to ``explain`` to
    learn something this error is holding.

    A missing ORDINARY field is left alone, which is the same assertion
    above: there is nothing else true to say about a missing string.
    """
    assert _lines(SiteLike, {}) == ["vm-site/lab.platform: is required; its 'name' is one of: 'lima', 'proxmox'"]


def test_a_bad_capability_name_lists_the_names_that_are_registered() -> None:
    lines = _lines(SiteLike, {"platform": {"name": "lmia", "vm_host": "h"}})

    assert lines == ["vm-site/lab.platform: unknown name 'lmia'; registered: 'lima', 'proxmox'"]


def test_an_absent_capability_name_lists_the_same_names_a_wrong_one_does() -> None:
    """A missing tag and a misspelled one are the same question ("which
    of these is this block?") and used to get different answers: pydantic
    supplies ``expected_tags`` only for the wrong one, so an operator who
    typed nothing was told ``name is required`` and left to go find the
    list. The names come from the loc walk instead, which is standing on
    the union at that moment.

    Asserted AGAINST the wrong-tag line rather than against a second
    literal: the point is that one union answers with one list, and two
    spelled lists could drift apart while both tests still passed.
    """
    absent = _lines(SiteLike, {"platform": {"vm_host": "h"}})
    misspelled = _lines(SiteLike, {"platform": {"name": "lmia", "vm_host": "h"}})

    assert absent == ["vm-site/lab.platform: name is required; registered: 'lima', 'proxmox'"]
    # Not vacuous: an empty registry would leave both lines listing nothing.
    assert "'lima', 'proxmox'" in misspelled[0]
    assert absent[0].endswith(misspelled[0].split("; ", 1)[1])


@pytest.mark.parametrize("written", [True, False], ids=["true", "false"])
def test_a_capability_name_the_loader_read_as_a_boolean_is_not_quoted_back_as_python_wrote_it(
    written: bool,
) -> None:
    """``platform: {name: true}`` is a name the LOADER changed on the way
    in, and pydantic then stringifies it, so the tag arrives as ``True``.
    Quoting that back prints Python's spelling of a word the document
    spells ``true``, and it points an operator at a line they cannot find.

    The message names the spellings that would have produced this
    boolean, and the assertion derives them from pyyaml rather than
    spelling them, so a pyyaml release that changes its table changes
    this test's expectation and not just the prose.
    """
    import yaml

    line = _lines(SiteLike, {"platform": {"name": written, "vm_host": "h"}})[0]
    spellings = {
        text for text in yaml.constructor.SafeConstructor.bool_values if yaml.safe_load(f"a: {text}")["a"] is written
    }

    assert spellings, "pyyaml resolves no plain scalar to this boolean, so the message has nothing to name"
    assert all(f"'{text}'" in line for text in spellings), line
    # The defect itself: Python's repr of a word nobody typed.
    assert repr(str(written)) not in line, line
    assert "quote it to name one" in line, line
    assert "registered: 'lima', 'proxmox'" in line, line


# Owner framing is not asserted separately for the corpus: each of the four
# entries above pins its WHOLE line, ``vm-site/lab.`` prefix included.


# -- Framing: one error -------------------------------------------------------


def test_one_error_renders_in_decodes_shipped_single_line_shape() -> None:
    error = _raised(PrincipalLike, {"client_id": 8, "tenant_id": "t"})

    assert str(error) == "sites.yaml:12: vm-site/lab.client_id: must be a string"


def test_one_error_without_a_location_is_just_the_owner_framed_line() -> None:
    error = _raised(PrincipalLike, {"client_id": 8, "tenant_id": "t"}, location=None)

    assert str(error) == "vm-site/lab.client_id: must be a string"


def test_a_synthesized_location_frames_nothing() -> None:
    """``SourceLocation`` carries its own sentinels, and ``_located``
    honors them rather than rendering them. A framework-constructed row
    (``source_location.synthesized()``) has no file an operator could
    open, so prefixing ``<synthesized>:`` would offer them a path that
    does not exist. Identical to passing no location at all, which is what
    "no location an operator can navigate to" means.
    """
    error = _raised(PrincipalLike, {"client_id": 8, "tenant_id": "t"}, location=synthesized())

    assert str(error) == "vm-site/lab.client_id: must be a string"


def test_a_location_with_no_line_still_names_the_file() -> None:
    """The other sentinel, and it is NOT the same answer. ``line == 0``
    means the row was not introduced by a specific declaration site, but
    the file is real and worth sending the operator to; only the position
    is missing. Rendering it would put them on line 0, which no editor
    has.
    """
    error = _raised(
        PrincipalLike,
        {"client_id": 8, "tenant_id": "t"},
        location=SourceLocation(file=Path("sites.yaml"), line=0),
    )

    assert str(error) == "sites.yaml: vm-site/lab.client_id: must be a string"


def test_the_owner_rides_along_as_the_errors_entity() -> None:
    error = _raised(PrincipalLike, {"client_id": 8, "tenant_id": "t"})

    assert (error.entity_kind, error.entity_name) == ("vm-site", "lab")


def test_a_hint_is_carried_through() -> None:
    error = config_error_from(
        _fails(PrincipalLike, {"client_id": 8, "tenant_id": "t"}),
        model_cls=PrincipalLike,
        owner=OWNER,
        hint="test-hint",
    )

    assert error.hint == "test-hint"


# -- Framing: several errors --------------------------------------------------


def test_several_errors_render_under_one_located_header() -> None:
    error = _raised(SiteLike, THREE_PROBLEMS)

    assert str(error) == (
        "sites.yaml:12: vm-site/lab: 3 problems\n"
        "  platform.vm_host: must be a string\n"
        "  platform.regions: unknown field; expected one of: name, vm_host\n"
        "  platform.cpus: unknown field; expected one of: name, vm_host"
    )


def test_no_line_of_a_multi_error_batch_is_unlocated() -> None:
    """The assertion the design turns on: not merely that nothing is
    doubled, but that EVERY line is reachable from one location. Both of
    today's call-site framings fail this one."""
    header, *body = str(_raised(SiteLike, THREE_PROBLEMS)).splitlines()

    assert header.startswith("sites.yaml:12: ")
    assert body, "a multi-error batch renders its problems on their own lines"
    assert all(line.startswith("  ") for line in body), "an unindented line reads as a new, unlocated message"


def test_a_multi_error_batch_without_a_location_still_reads_as_one_message() -> None:
    header, *body = str(_raised(SiteLike, THREE_PROBLEMS, location=None)).splitlines()

    assert header == "vm-site/lab: 3 problems"
    assert all(line.startswith("  ") for line in body)


def _overlong_blob() -> dict[str, object]:
    """A document with three more problems than the cap shows."""
    unknown: dict[str, object] = {f"unknown_{index}": index for index in range(MAX_ERROR_LINES + 3)}
    return {"platform": {"name": "lima"}, **unknown}


def test_a_capped_batch_says_how_many_it_did_not_show() -> None:
    header, *body = str(_raised(SiteLike, _overlong_blob())).splitlines()

    assert header == f"sites.yaml:12: vm-site/lab: {MAX_ERROR_LINES + 3} problems"
    assert len(body) == MAX_ERROR_LINES + 1
    assert body[-1] == "  ... and 3 more"


def test_the_cap_hides_nothing_from_the_rendering_core() -> None:
    """The cap is the raised message's presentation and nothing more:
    every problem is still there for a diagnostic surface that builds on
    ``_problems`` and decides its own limit."""
    assert len(_problems(_fails(SiteLike, _overlong_blob()), SiteLike, OWNER)) == MAX_ERROR_LINES + 3


def test_every_error_the_exception_carries_gets_a_problem() -> None:
    exc = _fails(SiteLike, THREE_PROBLEMS)

    assert len(_problems(exc, SiteLike, OWNER)) == exc.error_count()


# -- Path rendering -----------------------------------------------------------


def test_the_union_arm_tag_is_dropped_from_the_path() -> None:
    """Pydantic's loc is ``('platform', 'lima', 'vm_host')``, but the
    operator wrote no ``lima`` key to go and fix."""
    assert _lines(SiteLike, {"platform": {"name": "lima", "vm_host": 8}}) == [
        "vm-site/lab.platform.vm_host: must be a string"
    ]


def test_an_unknown_key_inside_a_union_arm_lists_that_arms_fields() -> None:
    assert _lines(SiteLike, {"platform": {"name": "lima", "regions": 1}}) == [
        "vm-site/lab.platform.regions: unknown field; expected one of: name, vm_host"
    ]


def test_a_nested_block_renders_as_a_dotted_path() -> None:
    assert _lines(CatalogLike, {"accounts_by_name": {"prod": {"secret": 8}}}) == [
        "vm-site/lab.accounts_by_name.prod.secret: must be a string"
    ]


def test_a_deeper_block_keeps_its_whole_path() -> None:
    class Deep(AgwModel):
        """The innermost block."""

        entry: str = "x"

    class Middle(AgwModel):
        """The block between."""

        deep: Deep = Deep()

    class Top(AgwModel):
        """The document."""

        middle: Middle = Middle()

    assert _lines(Top, {"middle": {"deep": {"entry": 8}}}) == ["vm-site/lab.middle.deep.entry: must be a string"]


def test_a_list_index_belongs_to_the_field_that_holds_it() -> None:
    blob = {"vm_sizes": [{"cpus": 1, "memory": 1.0, "size": "s"}, {"cpus": "two", "memory": 1.0, "size": "s"}]}

    assert _lines(CatalogLike, blob) == ["vm-site/lab.vm_sizes[1].cpus: must be an integer"]


def test_a_marked_list_element_is_addressed_by_its_index() -> None:
    assert _lines(TemplateLike, {"inherits": ["a", 8]}) == ["vm-site/lab.inherits[1]: must be a string"]


def test_a_whole_document_problem_carries_no_path_and_is_located_like_any_other() -> None:
    # A root model's problem is the document's, so there is no field
    # segment to render after the owner; the location still frames it.
    assert str(_raised(StringRoot, {"a": 1})) == "sites.yaml:12: vm-site/lab: must be a string"


def test_a_root_model_addresses_the_fields_of_what_it_wraps() -> None:
    """A root model's errors carry no ``root`` segment, so the walk has
    to start inside what the root wraps or it loses the path on the very
    first segment."""

    class Wrapper(AgwRootModel[SiteLike]):
        """A root model wrapping a mapping-shaped model."""

    assert _lines(Wrapper, {"platform": {"name": "lima", "vm_host": 8}}) == [
        "vm-site/lab.platform.vm_host: must be a string"
    ]


def test_a_single_arm_unions_tag_is_dropped_like_any_other() -> None:
    """``Union[(X,)]`` is ``X``, so a one-arm discriminated union collapses
    to a bare model while pydantic goes on dispatching on the tag. Read as
    an ordinary nested block it would render the tag as a field the
    operator never wrote, and lose the arm's field list with it. Live the
    moment a capability kind has a single registered implementation."""
    assert _lines(OneArmSite, {"platform": {"name": "lima", "vm_host": 8}}) == [
        "vm-site/lab.platform.vm_host: must be a string"
    ]
    assert _lines(OneArmSite, {"platform": {"name": "lima", "bogus": 1}}) == [
        "vm-site/lab.platform.bogus: unknown field; expected one of: name, vm_host"
    ]


def test_an_undiscriminated_unions_arm_name_is_dropped_too() -> None:
    """Pydantic tries every arm of an undiscriminated union and prefixes
    each failure with that arm's own CLASS NAME, which the operator never
    wrote and could not act on. It is the same problem as a
    discriminated union's tag one shape over, so it gets the same answer:
    the segment is dropped and the walk continues inside the named arm.
    Live, not hypothetical: a secret backend's mapping is a bare string
    or a table, which has no tag to discriminate on.

    Every arm reports, so this is a batch: the owner is on the header and
    the problems are the indented lines under it.

    The surviving line is also what says the union collapse below leaves
    a DEEPER failure alone: this problem is past the union position, it
    names a field of the arm the operator clearly meant, and it is the
    informative kind the collapse must never eat.
    """
    lines = _lines(UndiscriminatedSite, {"platform": {"name": "lima", "vm_host": 8}})

    assert "  platform.vm_host: must be a string" in lines


def test_an_undiscriminated_union_keeps_its_arms_field_list() -> None:
    """Continuing INTO the arm is what the drop buys: without it the walk
    loses track and the unknown-key message cannot name the valid
    fields."""
    lines = _lines(UndiscriminatedSite, {"platform": {"name": "lima", "bogus": 1}})

    assert "  platform.bogus: unknown field; expected one of: name, vm_host" in lines


def test_a_constrained_table_key_is_addressed_without_pydantics_key_marker() -> None:
    """Pydantic's loc is ``('env', 'lower', '[key]')``: the marker says
    the failure is in the KEY rather than the value, and the key is
    already the segment before it, so the marker is one more thing the
    operator never wrote."""
    assert _lines(TableWithConstrainedKeys, {"env": {"lower": "x"}}) == [
        "vm-site/lab.env.lower: invalid key 'lower' (must be upper case)"
    ]


def test_a_table_key_spelled_like_the_marker_is_still_addressed() -> None:
    """The drop is keyed on the walk standing just past a MAPPING key, so
    a table whose key genuinely is ``[key]`` keeps it. Silly input,
    but a rule that silently renamed an operator's key would be a wrong
    answer rather than a rough one."""
    assert _lines(TableWithConstrainedKeys, {"env": {"[key]": "x"}}) == [
        "vm-site/lab.env.[key]: invalid key '[key]' (must be upper case)"
    ]


class NestedShoutyTable(AgwModel):
    """A table of tables whose inner keys are constrained."""

    outer: dict[str, dict[ShoutyKey, int]] = Field(default_factory=dict)


@pytest.mark.parametrize(
    ("key", "expected_path"),
    [
        ("[key]", "outer.a.[key]"),
        ("low", "outer.a.low"),
    ],
)
def test_a_nested_tables_key_drops_only_pydantics_key_marker(key: str, expected_path: str) -> None:
    problems = _problems(_fails(NestedShoutyTable, {"outer": {"a": {key: 1}}}), NestedShoutyTable, OWNER)

    assert [problem.path for problem in problems] == [expected_path]


# -- Provenance paths ---------------------------------------------------------


class OwnedValue(AgwModel):
    """One nested value whose sibling may have a different declarer."""

    value: str


class SeparatelyOwnedSiblings(AgwModel):
    """Two sibling objects merged from independently attributed layers."""

    primary: OwnedValue
    fallback: OwnedValue


class StringKeyTable(AgwModel):
    """A merged mapping whose authored keys must be strings."""

    entries: dict[str, int] = Field(default_factory=dict)


class NestedStringKeyTables(AgwModel):
    """A mapping nested directly in another mapping."""

    entries: dict[str, dict[str, int]] = Field(default_factory=dict)


class MixedNestedCollections(AgwModel):
    """Lists and mappings alternating below one field."""

    entries: list[list[dict[str, dict[str, int]]]] = Field(default_factory=list)


# Dynamic construction avoids a Pydantic mypy-plugin crash on a class whose
# generic root argument directly names the class under construction.
RecursiveRoot = cast(
    "type[AgwRootModel[object]]",
    type(
        "RecursiveRoot",
        (AgwRootModel,),
        {
            "__annotations__": {"root": "RecursiveRoot"},
            "__module__": __name__,
        },
    ),
)
RecursiveRoot.model_rebuild()

RecursiveRootHolder = cast(
    "type[AgwModel]",
    type(
        "RecursiveRootHolder",
        (AgwModel,),
        {
            "__annotations__": {"node": RecursiveRoot},
            "__module__": __name__,
        },
    ),
)


def test_nested_sibling_errors_use_their_own_exact_declarers() -> None:
    problems = _problems(
        _fails(SeparatelyOwnedSiblings, {"primary": {"value": 1}, "fallback": {"value": 2}}),
        SeparatelyOwnedSiblings,
        OWNER,
        {
            ("primary", "value"): BASE_OWNER,
            ("fallback", "value"): OTHER_BASE_OWNER,
        },
    )

    assert [(problem.path, problem.inherited_from) for problem in problems] == [
        ("primary.value", BASE_OWNER.display),
        ("fallback.value", OTHER_BASE_OWNER.display),
    ]


def test_a_list_error_uses_its_result_index_for_attribution() -> None:
    blob = {"vm_sizes": [{"cpus": 1, "memory": 1.0, "size": "s"}, {"cpus": "two", "memory": 1.0, "size": "s"}]}
    problems = _problems(
        _fails(CatalogLike, blob),
        CatalogLike,
        OWNER,
        {("vm_sizes", 1, "cpus"): BASE_OWNER},
    )

    assert [(problem.path, problem.inherited_from) for problem in problems] == [
        ("vm_sizes[1].cpus", BASE_OWNER.display)
    ]


def test_a_nested_error_falls_back_to_its_nearest_parent_owner() -> None:
    problems = _problems(
        _fails(SeparatelyOwnedSiblings, {"primary": {"value": 1}, "fallback": {"value": "ok"}}),
        SeparatelyOwnedSiblings,
        OWNER,
        {("primary",): BASE_OWNER, (): OTHER_BASE_OWNER},
    )

    assert [problem.inherited_from for problem in problems] == [BASE_OWNER.display]


def test_a_whole_document_error_falls_back_to_the_root_owner() -> None:
    exc = _fails(StringRoot, {"not": "a string"})
    problems = _problems(exc, StringRoot, OWNER, {(): BASE_OWNER})
    error = config_error_from(exc, model_cls=StringRoot, owner=OWNER, provenance={(): BASE_OWNER})

    assert [(problem.path, problem.inherited_from) for problem in problems] == [("", BASE_OWNER.display)]
    assert BASE_OWNER.display in str(error)


def test_a_non_string_mapping_key_stops_the_provenance_path_at_its_container() -> None:
    exc = _fails(StringKeyTable, {"entries": {1: "bad"}})
    problems = _problems(
        exc,
        StringKeyTable,
        OWNER,
        {("entries",): BASE_OWNER, ("entries", 1): OTHER_BASE_OWNER},
    )

    assert {problem.path for problem in problems} == {"entries"}
    assert {problem.inherited_from for problem in problems} == {BASE_OWNER.display}


def test_an_ambiguous_nested_literal_key_marker_collapses_at_the_outer_mapping() -> None:
    exc = _fails(NestedStringKeyTables, {"entries": {"outer": {"[key]": None}}})
    problems = _problems(
        exc,
        NestedStringKeyTables,
        OWNER,
        {
            ("entries",): BASE_OWNER,
            ("entries", "outer", "[key]"): OTHER_BASE_OWNER,
        },
    )

    assert [(problem.path, problem.inherited_from) for problem in problems] == [("entries", BASE_OWNER.display)]


def test_a_direct_literal_key_marker_with_a_wrong_value_remains_precise() -> None:
    exc = _fails(StringKeyTable, {"entries": {"[key]": None}})
    problems = _problems(
        exc,
        StringKeyTable,
        OWNER,
        {("entries",): BASE_OWNER, ("entries", "[key]"): OTHER_BASE_OWNER},
    )

    assert [(problem.path, problem.inherited_from) for problem in problems] == [
        ("entries.[key]", OTHER_BASE_OWNER.display)
    ]


@pytest.mark.parametrize("key", [1.5, ("a", "b")], ids=["float", "tuple"])
def test_a_stringified_non_string_key_stops_every_related_error_at_the_mapping(key: object) -> None:
    exc = _fails(StringKeyTable, {"entries": {key: "bad"}})
    key_error = next(detail for detail in exc.errors(include_url=False) if detail["loc"][-1] == "[key]")
    rendered_prefix = key_error["loc"][:-1]
    problems = _problems(
        exc,
        StringKeyTable,
        OWNER,
        {("entries",): BASE_OWNER, rendered_prefix: OTHER_BASE_OWNER},
    )

    assert {problem.path for problem in problems} == {"entries"}
    assert {problem.inherited_from for problem in problems} == {BASE_OWNER.display}


class HostileKey:
    """An opaque key whose authored behavior must not run in the bridge."""

    def __init__(self) -> None:
        self.hash_calls = 0

    def __hash__(self) -> int:
        self.hash_calls += 1
        return object.__hash__(self)

    def __eq__(self, other: object) -> bool:
        raise AssertionError(f"compared with {type(other).__name__}")

    def __repr__(self) -> str:
        raise AssertionError("rendered")


def test_an_opaque_key_is_not_hashed_compared_or_rendered_by_the_bridge() -> None:
    key = HostileKey()
    exc = _fails(StringKeyTable, {"entries": {key: "bad"}})
    hash_calls_after_validation = key.hash_calls

    problems = _problems(exc, StringKeyTable, OWNER, {("entries",): BASE_OWNER})

    assert key.hash_calls == hash_calls_after_validation
    assert {problem.path for problem in problems} == {"entries"}
    assert {problem.inherited_from for problem in problems} == {BASE_OWNER.display}


class AddressBearingKey:
    """An opaque key whose default representation contains its address."""

    __hash__ = object.__hash__


def test_opaque_key_addresses_cannot_make_error_paths_nondeterministic() -> None:
    paths = []
    for key in (AddressBearingKey(), AddressBearingKey()):
        problems = _problems(_fails(StringKeyTable, {"entries": {key: "bad"}}), StringKeyTable, OWNER)
        paths.append([problem.path for problem in problems])

    assert paths == [["entries", "entries"], ["entries", "entries"]]


@pytest.mark.parametrize(
    "key",
    [pytest.param(1.5, id="float"), pytest.param(AddressBearingKey(), id="opaque-address")],
)
def test_a_malformed_outer_key_on_nested_mapping_values_cannot_leak_into_paths(key: object) -> None:
    exc = _fails(NestedStringKeyTables, {"entries": {key: {"inner": 1}}})
    problems = _problems(exc, NestedStringKeyTables, OWNER, {("entries",): BASE_OWNER})

    assert [(problem.path, problem.inherited_from) for problem in problems] == [("entries", BASE_OWNER.display)]


def test_a_valid_string_key_colliding_with_a_malformed_rendered_location_stops_conservatively() -> None:
    exc = _fails(StringKeyTable, {"entries": {1.5: "bad-float", "1.5": "bad-string"}})
    problems = _problems(
        exc,
        StringKeyTable,
        OWNER,
        {("entries",): BASE_OWNER, ("entries", "1.5"): OTHER_BASE_OWNER},
    )

    assert {problem.path for problem in problems} == {"entries"}
    assert {problem.inherited_from for problem in problems} == {BASE_OWNER.display}


@pytest.mark.parametrize(
    ("model_cls", "blob", "path", "rendered"),
    [
        (
            NestedStringKeyTables,
            {"entries": {"outer": {"inner": "bad"}}},
            ("entries", "outer", "inner"),
            "entries.outer.inner",
        ),
        (
            MixedNestedCollections,
            {"entries": [[{"outer": {"inner": "bad"}}]]},
            ("entries", 0, 0, "outer", "inner"),
            "entries[0][0].outer.inner",
        ),
    ],
    ids=["map-map", "list-list-map-map"],
)
def test_arbitrary_collection_depth_retains_the_deepest_modeled_attribution(
    model_cls: type[BaseModel],
    blob: object,
    path: tuple[str | int, ...],
    rendered: str,
) -> None:
    problems = _problems(_fails(model_cls, blob), model_cls, OWNER, {path: BASE_OWNER})

    assert [(problem.path, problem.inherited_from) for problem in problems] == [(rendered, BASE_OWNER.display)]


@pytest.mark.parametrize(
    ("model_cls", "wrapped", "expected_path"),
    [
        (RecursiveRoot, False, ""),
        (RecursiveRootHolder, True, "node"),
    ],
    ids=["root", "named-outer-field"],
)
def test_a_recursive_root_validation_cycle_reaches_config_error_without_path_recursion(
    model_cls: type[BaseModel],
    wrapped: bool,
    expected_path: str,
) -> None:
    cycle: list[object] = []
    cycle.append(cycle)
    payload: object = {"node": cycle} if wrapped else cycle
    with pytest.raises(PydanticValidationError) as caught:
        model_cls.model_validate(payload)

    problems = _problems(caught.value, model_cls, OWNER)
    error = config_error_from(caught.value, model_cls=model_cls, owner=OWNER)

    assert [problem.path for problem in problems] == [expected_path]
    assert type(error) is ConfigError


@pytest.mark.parametrize("key", ["a.b", "value[0]"])
def test_mapping_key_punctuation_is_not_parsed_out_of_the_rendered_address(key: str) -> None:
    exc = _fails(StringKeyTable, {"entries": {key: "bad"}})
    problems = _problems(exc, StringKeyTable, OWNER, {("entries", key): BASE_OWNER})

    assert [problem.inherited_from for problem in problems] == [BASE_OWNER.display]


@pytest.mark.parametrize(
    ("model_cls", "blob", "path"),
    [
        (SiteLike, {"platform": {"name": "lima", "vm_host": 8}}, ("platform", "vm_host")),
        (TableWithConstrainedKeys, {"env": {"lower": "x"}}, ("env", "lower")),
    ],
    ids=["union-arm", "mapping-key-marker"],
)
def test_internal_location_labels_do_not_enter_provenance_paths(
    model_cls: type[BaseModel],
    blob: object,
    path: tuple[str | int, ...],
) -> None:
    problems = _problems(_fails(model_cls, blob), model_cls, OWNER, {path: BASE_OWNER})

    assert {problem.inherited_from for problem in problems} == {BASE_OWNER.display}


def test_the_public_bridge_still_accepts_legacy_top_level_string_provenance() -> None:
    exc = _fails(PrincipalLike, {"client_id": 8, "tenant_id": "t"})
    legacy = config_error_from(
        exc,
        model_cls=PrincipalLike,
        owner=OWNER,
        provenance={"client_id": BASE_OWNER},
    )
    normalized = config_error_from(
        exc,
        model_cls=PrincipalLike,
        owner=OWNER,
        provenance={("client_id",): BASE_OWNER},
    )

    assert str(legacy) == str(normalized)


def test_omitted_empty_and_self_provenance_leave_rendering_unchanged() -> None:
    exc = _fails(PrincipalLike, {"client_id": 8, "tenant_id": "t"})
    without = config_error_from(exc, model_cls=PrincipalLike, owner=OWNER)
    empty = config_error_from(exc, model_cls=PrincipalLike, owner=OWNER, provenance={})
    own = config_error_from(exc, model_cls=PrincipalLike, owner=OWNER, provenance={("client_id",): OWNER})

    assert str(empty) == str(own) == str(without)


def test_a_value_matching_no_alternative_of_a_union_is_one_problem() -> None:
    """Pydantic tries each member of an undiscriminated union and reports
    a failure per member, so one mistake arrives as three problems at one
    address. The operator has one thing to fix and reads one line."""
    assert _lines(MappingValueLike, {"backend_mappings": {"npm": 3}}) == [
        "vm-site/lab.backend_mappings.npm: must be a string, a table, or False"
    ]


def test_a_collapsed_union_line_replaces_pydantics_member_labels() -> None:
    """The paths those three problems carried (``...npm.str``,
    ``...npm.dict[str,any]``) named pydantic's members, which is neither
    something the operator wrote nor something they can act on."""
    exc = _fails(MappingValueLike, {"backend_mappings": {"npm": 3}})

    assert exc.error_count() == 3
    assert len(_problems(exc, MappingValueLike, OWNER)) == 1


def test_the_arm_that_got_past_the_shape_answers_for_the_whole_union() -> None:
    """The table arm accepted the value and failed on a field of it, so
    it is the arm the operator meant. The string arm's "must be a string"
    is a report about a value nobody wrote, and it used to LEAD the batch:
    the first thing an operator saw about their ``{account}`` table was
    that it should have been a string.
    """
    assert _lines(StringOrTableRoot, {"account": "work"}) == ["vm-site/lab.reference: is required"]


def test_a_shape_rejection_is_noise_whichever_end_of_the_batch_it_lands_on() -> None:
    """The mirror of the case above, and the reason the rule is about
    which arm got FURTHEST rather than about position: here the string
    arm is the one that matched, so the table arm's "must be a table"
    trails the real message instead of leading it. Same noise, and the
    same single line survives.

    That surviving line is also the scalar-arm rendering, unprefixed: a
    non-model arm has no fields to continue into, so dropping its name
    leaves the message at the document level, which is where a root
    model's problems belong anyway (``must not be empty``, not ``str:
    must not be empty``).
    """
    assert _lines(StringOrTableRoot, "") == ["vm-site/lab: must not be empty"]


def test_a_union_no_arm_could_enter_still_lists_every_alternative() -> None:
    """The other half of the rule, which the dropping must not eat: when
    NO arm accepted the value's shape, every rejection is equally right
    and the operator is owed all of them. A scalar that is neither a
    string nor a table is that case.
    """
    assert _lines(StringOrTableRoot, 5) == ["vm-site/lab: must be a string or a table"]


# -- Normalization ------------------------------------------------------------


@pytest.mark.parametrize(
    ("blob", "expected"),
    [
        ({"vm_sizes": 3}, "vm-site/lab.vm_sizes: must be a list"),
        ({"accounts_by_name": 3}, "vm-site/lab.accounts_by_name: must be a table"),
        ({"vm_sizes": [3]}, "vm-site/lab.vm_sizes[0]: must be a table"),
    ],
)
def test_container_types_read_as_the_shapes_an_operator_writes(blob: dict[str, object], expected: str) -> None:
    assert _lines(CatalogLike, blob) == [expected]


def test_a_non_table_where_a_capability_block_belongs_says_table() -> None:
    assert _lines(SiteLike, {"platform": "lima"}) == ["vm-site/lab.platform: must be a table"]


@pytest.mark.parametrize(
    ("blob", "expected"),
    [
        ({"arch": "arm"}, "vm-site/lab.arch: must be one of: 'arm64' or 'x86_64'"),
        ({"label": ""}, "vm-site/lab.label: must not be empty"),
    ],
)
def test_closed_choices_and_emptiness_are_normalized(blob: dict[str, object], expected: str) -> None:
    assert _lines(Choosy, blob) == [expected]


def test_a_constrained_string_shape_reads_as_the_rule_it_must_match() -> None:
    """Pydantic says "String should match pattern '...'". The rule is the
    useful half and the house spells one ``/.../``, as the env-var-name
    validator's own message already does."""

    class Filed(AgwModel):
        """A model with a pattern-constrained field."""

        source_file: str = Field(default="ok.list", pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$")

    assert _lines(Filed, {"source_file": "../etc/passwd"}) == [
        r"vm-site/lab.source_file: must match `^[a-zA-Z0-9][a-zA-Z0-9._-]*$`"
    ]


def test_a_pattern_containing_a_slash_is_still_readable() -> None:
    """Why the rule is not wrapped in ``/.../``: a github ``repos`` entry's
    pattern contains a slash, and slash delimiters would leave an operator
    unable to see where the rule ends."""

    class Scoped(AgwModel):
        """A model whose pattern contains the delimiter a regex usually wears."""

        repo: str = Field(default="a/b", pattern=r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")

    assert _lines(Scoped, {"repo": "nope"}) == [r"vm-site/lab.repo: must match `^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$`"]


def test_a_length_floor_above_one_keeps_pydantics_exact_wording() -> None:
    """Saying "must not be empty" for a ``min_length`` of 3 would be a
    paraphrase that is simply false, so pydantic's own text wins."""
    assert _lines(Choosy, {"slug": "ab"}) == ["vm-site/lab.slug: String should have at least 3 characters"]


def test_an_unmapped_error_type_falls_through_verbatim() -> None:
    """No paraphrase is invented for an error type the table has not
    considered: pydantic's own message is carried through unchanged."""
    (detail,) = _fails(Bounded, {"cpus": 0}).errors(include_url=False)

    assert detail["type"] not in {"missing", "int_type"}
    assert _lines(Bounded, {"cpus": 0}) == [f"vm-site/lab.cpus: {detail['msg']}"]


def test_every_corpus_shape_renders_something_an_operator_can_read() -> None:
    """No shape in the corpus falls through to an empty message, whatever
    the walk makes of its path."""
    for model_cls, blob in (
        (PrincipalLike, {}),
        (PrincipalLike, {"client_id": 8, "nope": 1}),
        (SiteLike, {"platform": {"name": "nope"}}),
        (SiteLike, {"platform": []}),
        (CatalogLike, {"vm_sizes": [{"cpus": "x"}]}),
        (StringRoot, {"a": 1}),
    ):
        assert _lines(model_cls, blob), f"{model_cls.__name__} rendered no line for {blob!r}"


# -- A validator's own message, and the framing marker -------------------------


class Exclusive(AgwModel):
    """A model whose rule spans two fields, which is where an authored
    ``ValueError`` reaches the bridge."""

    repos: list[str] | None = None
    owner: str | None = None

    @model_validator(mode="after")
    def _mutually_exclusive(self) -> Exclusive:
        if self.repos is not None and self.owner is not None:
            raise ValueError("repos and owner are mutually exclusive")
        return self


def test_a_validators_own_message_is_carried_without_pydantics_prefix() -> None:
    """Pydantic renders an authored ``ValueError`` as "Value error, ...".
    The message is the author's and the prefix is pydantic's
    presentation, so the message is read off the error context rather
    than sliced off the text."""
    assert _lines(Exclusive, {"repos": ["a/b"], "owner": "o"}) == [
        "vm-site/lab: repos and owner are mutually exclusive"
    ]


def test_the_bridge_produces_a_plain_config_error() -> None:
    """A ``ConfigError`` exactly, never a subclass and never the
    agentworks ``ValidationError`` (a different thing: invalid input at
    the command surface).

    There is no marker type any more, and none is needed: every error a
    resource's ``validate_config`` raises comes from here, so the finalize
    pass has one framing to leave alone rather than two to tell apart."""
    raised = _raised(PrincipalLike, {})

    assert type(raised) is ConfigError


def test_an_owner_label_overrides_the_kind_slash_name_framing() -> None:
    """A caller that has to frame in a narrower vocabulary than kind/name
    sets a label, and the bridge uses it verbatim.

    The standing case is a secret's ``backend_mappings`` value, which
    frames as ``secret/npm-token.backend_mappings.onepassword`` because
    the secret alone is ambiguous when it maps several backends."""
    owner = RefOwner(kind="vm-site", name="lab", label="[azure]")
    exc = _fails(PrincipalLike, {"tenant_id": "t"})

    assert str(config_error_from(exc, model_cls=PrincipalLike, owner=owner)).startswith("[azure].")
