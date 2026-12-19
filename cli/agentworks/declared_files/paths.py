"""The key rules of declared files: where each scope's ``files`` keys may point, checked at load.

Boundary: the keys are operator-authored, from templates and instance specs,
and a recorded key is persisted state (``declared_files.record``), so both
come through :func:`has_key_form`. The checks are string-only, with no
filesystem access, so they answer the same on any workstation. Places only
the VM knows are checked where a key lands, not here.
"""

from __future__ import annotations

from agentworks.artifacts.session_paths import is_session_package_name
from agentworks.errors import ValueFreeError
from agentworks.execution.file_program import LOCK_PATH
from agentworks.path_predicates import conflicts, plain_relative, within
from agentworks.vms import home_layout, system_layout
from agentworks.workspaces import layout as workspace_layout

VM_OUTSIDE = ("/home", "/root")
"""The account homes' parents, which belong to the admin and agent scopes."""

VM_SETUP_WRITTEN = (*system_layout.SETUP_WRITTEN, LOCK_PATH)
"""What a VM key may not be, hold, or lie inside: setup's list and the file program's lock, which
every file writer opens and which that standard-library program cannot import from a layout module."""

MAX_KEY_BYTES = 4095
"""The longest key, in UTF-8 bytes: Linux's ``PATH_MAX`` less its terminating NUL."""

MAX_COMPONENT_BYTES = 255
"""The longest component of a key, in UTF-8 bytes: Linux's ``NAME_MAX``."""

_FORM = (
    f"printable, at most {MAX_KEY_BYTES} bytes with each component at most {MAX_COMPONENT_BYTES}, "
    "with no backslash, no empty, '.' or '..' component and no trailing '/'"
)


def has_key_form(key: str, *, absolute: bool) -> bool:
    """Whether ``key`` is printable, holds no backslash, and is absolute or relative as asked,
    with no empty, ``.`` or ``..`` component and no trailing ``/``, within Linux's length limits."""
    if not key.isprintable() or "\\" in key or key.startswith("/") != absolute:
        return False
    relative = key[1:] if absolute else key
    return (
        plain_relative(relative)
        and len(key.encode()) <= MAX_KEY_BYTES
        and all(len(part.encode()) <= MAX_COMPONENT_BYTES for part in relative.split("/"))
    )


def check_vm_key(key: str, *, secret: bool) -> None:
    """Refuse a VM key outside the VM scope's place, with a ``ValueFreeError`` naming it."""
    if not has_key_form(key, absolute=True):
        raise ValueFreeError(f"VM file {key!r} must be an absolute path, {_FORM}")
    if any(conflicts(key, place) for place in VM_OUTSIDE):
        raise ValueFreeError(f"VM file {key!r} may not lie in /home or /root; declare it on the admin or an agent")
    _refuse_setup_written(f"VM file {key!r}", key, VM_SETUP_WRITTEN)
    if secret:
        for source in system_layout.SKELETON_SOURCES:
            if key == source or within(key, source):
                raise ValueFreeError(
                    f"VM secret file {key!r} may not lie in {source}, which new accounts are copied from; "
                    "declare the secret file on each agent instead"
                )


def check_account_key(key: str) -> None:
    """Refuse an admin or agent key outside the home, with a ``ValueFreeError`` naming it."""
    if key.startswith("~") or not has_key_form(key, absolute=False):
        raise ValueFreeError(f"account file {key!r} must be a path relative to the home, with no leading '~', {_FORM}")
    _refuse_setup_written(f"account file {key!r}", key, home_layout.SETUP_WRITTEN, shown_under="~/")
    if any(is_session_package_name(component) for component in key.split("/")):
        raise ValueFreeError(
            f"account file {key!r} may not have a component in the session package namespace (agw-s-<digest>-), "
            "which session start and delete retire"
        )


def check_workspace_key(key: str) -> None:
    """Refuse a workspace key outside the workspace, with a ``ValueFreeError`` naming it."""
    if not has_key_form(key, absolute=False):
        raise ValueFreeError(f"workspace file {key!r} must be a path relative to the workspace root, {_FORM}")
    _refuse_setup_written(f"workspace file {key!r}", key, workspace_layout.SETUP_WRITTEN)


def _refuse_setup_written(label: str, key: str, places: tuple[str, ...], *, shown_under: str = "") -> None:
    for place in places:
        if conflicts(key, place):
            raise ValueFreeError(
                f"{label} may not be, hold, or lie inside {shown_under}{place}, which Agentworks setup writes"
            )
