"""An activation's private files: on the VM only while its facet's operation runs.

Each run's files are in one directory of their own beneath
``PRIVATE_FILES_ROOT/<user>``, on the ``/run`` tmpfs. The root and the
user's directory are created as root, since ``/run/agentworks`` is root's;
the user the facet runs as creates and removes the rest.
"""

from __future__ import annotations

import secrets
from contextlib import contextmanager
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.capabilities.feature.base import FeatureFacetConfig
from agentworks.declared_files.entry import SecretFileEntry
from agentworks.errors import StateError
from agentworks.execution import cancellation
from agentworks.execution.access import Agent
from agentworks.execution.requests import Command

if TYPE_CHECKING:
    from collections.abc import Iterator

    from agentworks.capabilities.feature import Feature
    from agentworks.capabilities.feature.setup import FeatureInvocation
    from agentworks.execution.files import Files
    from agentworks.owner_setup.outcomes import Redactor

PRIVATE_FILES_ROOT = "/run/agentworks/feature-files"
"""Holds one directory per user, which only that user and root can enter."""

_DEFAULT_MODE = 0o600
_REMOVAL_SECONDS = 30.0
"""How long removal may take: it also runs after a cancellation, which must not wait on a VM that is gone."""


def user_private_files_dir(username: str) -> str:
    """The directory that holds the private files of every facet run as ``username``."""
    return f"{PRIVATE_FILES_ROOT}/{username}"


@contextmanager
def private_files_on_vm(feature: Feature, call: FeatureInvocation, *, admin_files: Files) -> Iterator[dict[str, str]]:
    """Hold ``feature``'s own ``files`` block on the VM for the block, and yield each file's absolute path by name.

    ``call`` is the invocation the paths are for: its ``secrets`` hold every
    secret an entry names, and its ``files`` creates the run's directory,
    writes the files and removes them, as the user the facet runs as.
    ``admin_files`` only creates that user's directory, on every run because
    ``/run`` is empty after a boot. The run's directory is removed however
    the block ends, a cancellation included. A removal that fails warns with
    the path and leaves the block's outcome as it was. With nothing declared,
    no request is made.

    A write the client gave up on can still be waiting on the VM for the
    file lock, which removal does not take. So a write never creates the
    directory: one that runs after the removal finds it gone and writes
    nothing.
    """
    # Registration conformance guarantees every offered model extends FeatureFacetConfig.
    entries = {name: entry.root for name, entry in feature._config_as(FeatureFacetConfig).files.items()}
    if not entries:
        yield {}
        return
    # Encoded before the first request, so a value that cannot be is refused with nothing on the VM.
    contents = {
        name: _utf8(name, call.secrets[entry.secret] if isinstance(entry, SecretFileEntry) else entry.text)
        for name, entry in entries.items()
    }
    identity = call.access.identity
    username = identity.linux_user if isinstance(identity, Agent) else call.vm.admin_username
    parent = user_private_files_dir(username)
    admin_files.ensure_directory(PRIVATE_FILES_ROOT, mode=0o755, owner="root", group="root", elevated=True)
    admin_files.ensure_directory(parent, mode=0o700, owner=username, elevated=True)
    directory = f"{parent}/{secrets.token_hex(16)}"
    paths = {name: f"{directory}/{name}" for name in entries}
    try:
        call.files.ensure_directory(directory, mode=0o700)
        for name, entry in entries.items():
            declared_mode = entry.permission_bits()
            mode = _DEFAULT_MODE if declared_mode is None else declared_mode
            call.files.write_if(paths[name], contents[name], expected=None, mode=mode, parent_mode=None)
        yield paths
    finally:
        _remove(call.files, directory, call.redactor)


def _utf8(name: str, content: str) -> bytes:
    """The bytes of the private file ``name``, or a ``StateError`` naming it when ``content`` has no UTF-8 encoding."""
    try:
        return content.encode()
    except UnicodeEncodeError:
        pass
    # Raised here, not in the handler: the codec's error holds the whole content.
    raise StateError(f"private file {name!r} cannot be written: its content cannot be encoded as UTF-8")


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
