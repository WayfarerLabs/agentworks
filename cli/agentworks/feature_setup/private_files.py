"""An activation's private files: on the VM only while its facet's operation runs.

Each run's files are in one directory of their own beneath
``PRIVATE_FILES_ROOT/<user>``, on the ``/run`` tmpfs. The root and the
user's directory are created as root, since ``/run/agentworks`` is root's;
the user the facet runs as creates and removes the rest.
"""

from __future__ import annotations

import secrets
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.capabilities.feature.base import FeatureFacetConfig
from agentworks.declared_files.entry import SecretFileEntry
from agentworks.execution import cancellation
from agentworks.execution.requests import Command

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping

    from agentworks.capabilities.feature import Feature
    from agentworks.execution.files import Files
    from agentworks.owner_setup.outcomes import Redactor

PRIVATE_FILES_ROOT = "/run/agentworks/feature-files"
"""Holds one directory per user, which only that user and root can enter."""

_DEFAULT_MODE = 0o600
_REMOVAL_SECONDS = 30.0
"""How long removal may take: it also runs after a cancellation, which must not wait on a VM that is gone."""


@dataclass(frozen=True)
class PrivateFile:
    """One private file as its run writes it."""

    content: bytes = field(repr=False)
    mode: int


def user_private_files_dir(username: str) -> str:
    """The directory that holds the private files of every facet run as ``username``."""
    return f"{PRIVATE_FILES_ROOT}/{username}"


def private_files(feature: Feature, values: Mapping[str, str]) -> dict[str, PrivateFile]:
    """One activation's own ``files`` block, its secrets read from ``values``, which holds every one it names."""
    result = {}
    # Registration conformance guarantees every offered model extends FeatureFacetConfig.
    for name, entry in feature._config_as(FeatureFacetConfig).files.items():
        declared = entry.root
        content = values[declared.secret] if isinstance(declared, SecretFileEntry) else declared.text
        mode = declared.permission_bits()
        result[name] = PrivateFile(content.encode(), _DEFAULT_MODE if mode is None else mode)
    return result


@contextmanager
def private_files_on_vm(
    declared: Mapping[str, PrivateFile], *, files: Files, admin_files: Files, username: str, redactor: Redactor
) -> Iterator[dict[str, str]]:
    """Hold ``declared`` on the VM for the block, and yield each file's absolute path by name.

    ``files`` is ``username``'s own access, which writes the files and
    removes them; ``admin_files`` only creates the user's directory, on
    every run because ``/run`` is empty after a boot. The run's directory is
    removed however the block ends, a cancellation included. A removal that
    fails warns with the path and leaves the block's outcome as it was.
    With nothing declared, no request is made.
    """
    if not declared:
        yield {}
        return
    parent = user_private_files_dir(username)
    admin_files.ensure_directory(PRIVATE_FILES_ROOT, mode=0o755, owner="root", group="root", elevated=True)
    admin_files.ensure_directory(parent, mode=0o700, owner=username, elevated=True)
    directory = f"{parent}/{secrets.token_hex(16)}"
    paths = {name: f"{directory}/{name}" for name in declared}
    try:
        for name, file in declared.items():
            files.write_if(paths[name], file.content, expected=None, mode=file.mode, parent_mode=0o700)
        yield paths
    finally:
        _remove(files, directory, redactor)


def _remove(files: Files, directory: str, redactor: Redactor) -> None:
    """Remove one run's directory, warning when that fails."""
    try:
        with cancellation.shield():
            files.access.run(Command(("rm", "-rf", "--", directory), deadline=_REMOVAL_SECONDS), check=True)
    except BaseException as error:
        reason = redactor.sanitize(str(error)).rstrip(".") or type(error).__name__
        output.warn(
            f"Could not remove a feature's private files at {directory} on VM '{files.access.vm_name}': {reason}. "
            "Remove that directory; otherwise it stays until the VM restarts"
        )
        if not isinstance(error, Exception):
            # The operator interrupted the removal itself.
            raise
