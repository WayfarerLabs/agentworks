"""``FileEntry``: one declared file's content, as literal text, a secret, or a source; and the scope tables."""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING, Annotated

from pydantic import AfterValidator, BeforeValidator, ConfigDict, field_validator

from agentworks.declared_files.paths import check_account_key, check_vm_key, check_workspace_key
from agentworks.errors import ValueFreeError
from agentworks.package_sources import DEFAULT_CAPTURE_LIMITS, validate_artifact_source
from agentworks.schema import (
    AgwModel,
    AgwRootModel,
    MergeStrategy,
    NonBlankStr,
    NonEmptyStr,
    SecretRef,
    StructuralUnion,
)
from agentworks.sources import SourceRefError
from agentworks.workspaces.acls import workspace_file_mode

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.declared_files.record import FilesComponent
    from agentworks.machine_output import JsonObject
    from agentworks.resources.reference import SecretReference


_PERMISSION_BITS = re.compile(r"0?[4-7][0-7]{2}")
"""Three octal digits, optionally after a ``0``: no setuid, setgid or sticky bit, and the owner may read."""
_GROUP_AND_OTHER_BITS = 0o077


def _a_quoted_mode(value: object) -> object:
    """Refuse a number with the quoting it needs: YAML reads an unquoted ``0755`` as 493, and ``755`` as decimal."""
    if isinstance(value, int) and not isinstance(value, bool):
        raise ValueFreeError('a file\'s mode is a quoted octal string, such as "0755", not a number')
    return value


def _permission_bits(mode: str) -> str:
    if _PERMISSION_BITS.fullmatch(mode) is None:
        raise ValueFreeError(
            "a file's mode is three octal digits, optionally after a 0, that let its owner read and set no "
            'setuid, setgid or sticky bit, such as "0644" or "755"'
        )
    return mode


FileMode = Annotated[str, BeforeValidator(_a_quoted_mode), AfterValidator(_permission_bits)]
"""A declared file's permission bits as an octal string its owner can read: ``"0755"`` or ``"755"``.

Boundary: operator-authored templates and instance specs.
"""


class _DeclaredFile(AgwModel):
    """What every content form shares: the mode the file is written with."""

    mode: FileMode | None = None
    """The file's permission bits in octal, quoted, such as "0755". Omitted,
    a scope's file takes its scope's mode and a feature's private file is "0600".
    Owner and group cannot be set."""

    def permission_bits(self) -> int | None:
        """The declared mode as a number, or ``None`` when the entry declares none."""
        return None if self.mode is None else int(self.mode, 8)


class TextFileEntry(_DeclaredFile):
    """A file whose content is the given text, written as UTF-8."""

    model_config = ConfigDict(title="text", hide_input_in_errors=True)

    text: str
    """The file's content, taken literally: no ${agw:...} reference is expanded."""

    @field_validator("text")
    @classmethod
    def _bounded(cls, text: str) -> str:
        try:
            size = len(text.encode())
        except UnicodeEncodeError:
            size = None
        # Raised here, not in the handler: the codec's error holds the whole text.
        if size is None:
            raise ValueFreeError("a file's text must be encodable as UTF-8")
        if size > DEFAULT_CAPTURE_LIMITS.member_bytes:
            raise ValueFreeError(f"a file's text may hold at most {DEFAULT_CAPTURE_LIMITS.member_bytes} bytes")
        return text

    def sha256(self) -> str:
        """The digest of the bytes this entry writes, which a record keeps in place of its text."""
        return _text_sha256(self.text)


class SecretFileEntry(_DeclaredFile):
    """A file whose content is a declared secret's value, at rest on the VM for as long as the file is there."""

    model_config = ConfigDict(title="secret", hide_input_in_errors=True)

    secret: Annotated[NonEmptyStr, SecretRef(usage="a file's content")]
    """The name of a declared secret whose value is the file's content."""

    @field_validator("mode")
    @classmethod
    def _owner_only(cls, mode: str | None) -> str | None:
        """A secret stays its owner's alone, so its file grants its group and others nothing."""
        if mode is not None and int(mode, 8) & _GROUP_AND_OTHER_BITS:
            raise ValueFreeError('a secret file\'s mode grants no group or other permission, such as "0600"')
        return mode


class SourceFileEntry(_DeclaredFile):
    """A file copied from a workstation file or a Git file, as artifact sources are."""

    model_config = ConfigDict(title="source", hide_input_in_errors=True)

    source: NonBlankStr
    """A workstation file (``file::~/path``) or a Git file (``git::<repo>//<path>?ref=<ref>``)."""

    @field_validator("source")
    @classmethod
    def _source_reference(cls, source: str) -> str:
        """Keep credentials out of persisted declarations and rendered errors."""
        try:
            validate_artifact_source(source)
        except SourceRefError as error:
            raise ValueError(str(error)) from None
        return source


class FileEntry(
    AgwRootModel[
        Annotated[
            TextFileEntry | SecretFileEntry | SourceFileEntry,
            StructuralUnion(),
        ]
    ]
):
    """One declared file: exactly one of ``text``, ``secret`` or ``source``, and optionally its ``mode``.

    The containing table key is the file's path. There is no scalar
    shorthand, since a bare string reads as content or as a path.
    """

    def referenced_resources(
        self,
        key: str,
        source: tuple[str, str],
        declared_by: tuple[str, str] | None = None,
    ) -> list[SecretReference]:
        """The secret edge a ``secret`` entry carries, attributed to its owner and declaring layer.

        Mirrors :meth:`agentworks.env.entry.EnvEntry.referenced_resources`:
        ``key`` is the file's path, ``source`` the owning Resource and
        ``declared_by`` the template that wrote the entry, for an inheriting
        owner. A ``source`` entry adds no edge, as artifact sources add none.
        """
        from agentworks.resources.reference import SecretReference
        from agentworks.schema import extract_references
        from agentworks.secrets.kinds import SECRET_KIND_NAME

        return [
            SecretReference(
                name=reference.name,
                kind=SECRET_KIND_NAME,
                usage=f"the {key} file",
                source=source,
                declared_by=declared_by,
            )
            for reference in extract_references(type(self), self.model_dump())
            if reference.kind == SECRET_KIND_NAME
        ]


FilesTable = dict[str, Annotated[FileEntry, MergeStrategy.REPLACE]]
"""A ``files`` table: each key a path, each entry replaced whole when a later layer declares it."""


def _vm_files(table: FilesTable) -> FilesTable:
    for key, entry in table.items():
        check_vm_key(key, secret=isinstance(entry.root, SecretFileEntry))
    return table


def _account_files(table: FilesTable) -> FilesTable:
    for key in table:
        check_account_key(key)
    return table


def _workspace_files(table: FilesTable) -> FilesTable:
    for key, entry in table.items():
        check_workspace_key(key)
        if isinstance(entry.root, SecretFileEntry):
            raise ValueFreeError(
                f"workspace file {key!r} may not hold a secret, which would be shared with the workspace's group; "
                "use env, or declare the file on an agent or the admin"
            )
        mode = entry.root.permission_bits()
        if mode is not None and mode != workspace_file_mode(mode):
            raise ValueFreeError(
                f"workspace file {key!r} declares a mode the workspace's ACL would change: it gives the group "
                'read and write, with execute when any execute bit is set, and others nothing, as "0660" or "0770"'
            )
    return table


VMFiles = Annotated[FilesTable, AfterValidator(_vm_files)]
"""A VM's ``files``: absolute paths outside the homes and what VM setup writes."""

AccountFiles = Annotated[FilesTable, AfterValidator(_account_files)]
"""The admin's or an agent's ``files``: paths relative to the account's home."""

WorkspaceFiles = Annotated[FilesTable, AfterValidator(_workspace_files)]
"""A workspace's ``files``: paths relative to its root, with no secret entry."""


def file_references(
    files: Mapping[str, FileEntry],
    source: tuple[str, str],
    declarers: Mapping[str, tuple[str, str]] | None = None,
) -> list[SecretReference]:
    """Aggregate :meth:`FileEntry.referenced_resources` across a ``files`` table.

    ``declarers`` maps a key to the template that declared it, for an
    inheriting owner passing its merged table; a missing key means the owner
    declared it, as for :func:`agentworks.env.entry.env_references`.
    """
    out: list[SecretReference] = []
    for key, entry in files.items():
        out.extend(entry.referenced_resources(key, source, (declarers or {}).get(key)))
    return out


def declared_mode(component: FilesComponent, entry: FileEntry) -> int:
    """The mode a declared file is written with: the entry's own ``mode``, or else its scope's.

    By scope, a VM file is world-readable unless it holds a secret; an
    account's files are its own; a workspace's are shared with the
    workspace's group, as its canonical ACL keeps them.
    """
    declared = entry.root.permission_bits()
    if declared is not None:
        return declared
    match component:
        case "vm":
            return 0o600 if isinstance(entry.root, SecretFileEntry) else 0o644
        case "admin" | "agent":
            return 0o600
        case "workspace":
            return 0o660


def project_file_texts(declaration: JsonObject) -> JsonObject:
    """Return ``declaration`` with each declared file's ``text`` replaced by its content kind and digest.

    ``declaration`` is the JSON of a declaration, resolved or stored, whose
    top-level ``files`` field, where it has one, is a declared files table.
    Describe and show print declarations through this, so no ``text`` value
    reaches their output; secret and source entries hold only references.
    An entry's other fields, its ``mode``, are kept as declared.
    """
    files = declaration.get("files")
    if not isinstance(files, dict) or not files:
        return declaration
    projected: JsonObject = {}
    for key, entry in files.items():
        if isinstance(entry, dict) and isinstance(text := entry.get("text"), str):
            projected[key] = {**entry, "text": {"kind": "plaintext", "sha256": _text_sha256(text)}}
        else:
            projected[key] = entry
    return {**declaration, "files": projected}


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
