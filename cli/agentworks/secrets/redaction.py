"""Conventional shell and Python representations of secrets, and the redaction of every one a command resolved."""

from __future__ import annotations

import shlex
import unicodedata
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

# The bytes bash's ``$'...'`` quoting spells as a backslash and a letter.
_ANSI_C_LETTERS = {0x07: "a", 0x08: "b", 0x09: "t", 0x0A: "n", 0x0B: "v", 0x0C: "f", 0x0D: "r", 0x1B: "E"}

# The categories glibc's UTF-8 ``iswprint`` counts as printable and ``str.isprintable`` does not.
_GLIBC_PRINTABLE_EXTRA = frozenset({"Zs", "Cf", "Co"})

_remembered: set[str] | None = None
"""Every form of every secret resolved in the current block, or ``None`` outside one."""


@contextmanager
def remembering_resolved_secrets() -> Iterator[None]:
    """Remember every secret resolved in this block, for :func:`redact_resolved`, and forget them after it.

    The CLI wraps each invocation in it: an operation discards its own values
    before its error reaches the code that prints it. Every thread shares the
    memory, which a context variable would not give a worker pool. Outside
    the block nothing is kept.
    """
    global _remembered
    _remembered = set()
    try:
        yield
    finally:
        _remembered = None


def remember_resolved(value: str) -> None:
    """Have :func:`redact_resolved` remove ``value``, inside :func:`remembering_resolved_secrets`."""
    if _remembered is not None:
        _remembered.update(secret_redaction_forms(value))


def redaction_patterns(values: Iterable[str] = ()) -> list[str]:
    """Every form of every remembered secret and of ``values``.

    The longest come first, so a shorter secret never breaks up a longer one it is part of.
    """
    forms = {form for value in values for form in secret_redaction_forms(value)}
    return sorted(forms.union(_remembered or ()), key=len, reverse=True)


def redact_resolved(text: str) -> str:
    """``text`` with every form of every remembered secret replaced by ``[REDACTED]``."""
    for pattern in redaction_patterns():
        text = text.replace(pattern, "[REDACTED]")
    return text


def secret_redaction_forms(value: str) -> tuple[str, ...]:
    """Include the escaped interior of a quoted assignment or larger argument.

    A blank value has none: it is no secret, and removing it would take the
    spaces out of everything redacted.

    Quoting ``KEY=value`` puts the surrounding quotes before the key, so a
    separately quoted ``value`` is not necessarily a substring of the command.
    Python diagnostics can also emit ``repr`` of a value or a shell command.
    A value with leading or trailing line breaks is also matched without them,
    as a command substitution or a message that quotes it leaves it, and a
    value with a character bash will not print raw also as bash's ``$'...'``
    spelling of it (``printf %q``, ``declare -p``), in the C locale and in a
    UTF-8 one. Each spelling with undecodable bytes is also matched as captured
    guest output shows it, with replacement characters in their place.
    """
    if not value.strip():
        return ()
    trimmed = value.strip("\r\n")
    extra = (trimmed,) if trimmed and trimmed != value else ()
    quoted = shlex.quote(value)
    interior = quoted[1:-1] if quoted.startswith("'") and quoted.endswith("'") else quoted
    forms = (value, quoted, interior)
    represented = tuple(repr(form) for form in (*forms, *extra))
    # A larger value can make repr escape apostrophes that repr(secret) leaves raw.
    single_quote_interiors = tuple(form[1:-1].replace("'", "\\'") for form in represented if form.startswith('"'))
    ansi_c = tuple(
        spelling
        for text in (value, *extra)
        for utf8 in (False, True)
        if (spelling := _bash_ansi_c_quote(text, utf8=utf8)) is not None
    )
    spellings = (*forms, *represented, *(form[1:-1] for form in represented), *single_quote_interiors, *extra, *ansi_c)
    return tuple(dict.fromkeys((*spellings, *(_replace_decoded(spelling) for spelling in spellings))))


def _replace_decoded(text: str) -> str:
    """``text`` as captured guest output shows it, each undecodable byte replaced (``errors="replace"``)."""
    return b"".join(map(_utf8, text)).decode("utf-8", "replace")


def _bash_ansi_c_quote(text: str, *, utf8: bool) -> str | None:
    """bash's ``$'...'`` spelling of ``text``, or ``None`` where bash would not use it.

    bash quotes with ``$'...'`` only a string holding a character it will not
    print raw, and spells such a character's bytes in octal (a letter for
    the common controls). In the C locale that is every non-ASCII character.
    In a UTF-8 locale (the guest's ``C.UTF-8``) bash prints a printable
    non-ASCII character raw. glibc's
    ``iswprint`` there is Python's ``str.isprintable`` widened to spaces,
    format characters and private use (``_GLIBC_PRINTABLE_EXTRA``); the two
    still differ for a code point one Unicode version assigns and the other's
    does not, so that spelling is exact only outside those.
    """
    spelled: list[str] = []
    quoted = False
    for character in text:
        if 0x20 <= ord(character) < 0x7F:
            spelled.append("\\" + character if character in "\\'" else character)
            continue
        if utf8 and ord(character) >= 0x80 and _glibc_printable(character):
            spelled.append(character)
            continue
        quoted = True
        for byte in _utf8(character):
            letter = _ANSI_C_LETTERS.get(byte)
            spelled.append("\\" + letter if letter is not None else f"\\{byte:03o}")
    return "$'" + "".join(spelled) + "'" if quoted else None


def _glibc_printable(character: str) -> bool:
    return character.isprintable() or unicodedata.category(character) in _GLIBC_PRINTABLE_EXTRA


def _utf8(character: str) -> bytes:
    """The bytes ``character`` stands for: an undecodable byte for a ``surrogateescape`` surrogate."""
    try:
        return character.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return character.encode("utf-8", "surrogatepass")
