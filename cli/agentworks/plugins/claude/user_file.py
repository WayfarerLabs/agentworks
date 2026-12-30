"""First-run and folder-trust answers in the launching user's own Claude file.

An interactive Claude Code asks two questions before it accepts work: its
onboarding, once per user, and whether to trust the folder, once per
repository. It keeps both answers in one JSON file, ``~/.claude.json`` or
``$CLAUDE_CONFIG_DIR/.claude.json``, which also holds its login, MCP servers
and per-project state. This module records those two answers and touches no
other key.

Trust uses the documented mechanism: ``projects["<path>"].hasTrustDialogAccepted``
(https://code.claude.com/docs/en/permissions, "Project allow rules and
workspace trust"). Onboarding has none: ``hasCompletedOnboarding`` is an
undocumented key that Claude Code reads today, so it should give way to a
supported option as soon as Claude Code offers one.

Checked with Claude Code 2.1.358: the onboarding key skips the first-run
screens, and the trust key, at the path :data:`_TRUST_PROGRAM` finds, skips
the dialog.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.artifacts.native.layout import resolve_user_layout
from agentworks.capabilities.harness_integration.settings import parse_settings, serialize_settings
from agentworks.errors import ConfigError, StateError
from agentworks.execution.errors import FileConflict
from agentworks.execution.requests import CAPTURE_LIMIT_BYTES, PythonProgram

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.capabilities.harness_integration.settings import SettingsObject
    from agentworks.execution.access import VMAccess

_READ_LIMIT = 16 * CAPTURE_LIMIT_BYTES
"""Claude Code adds per-project state to the file for as long as the account is used."""

_ATTEMPTS = 5
"""Tries at a conditional write that a running Claude, or another launch of this user, keeps beating."""

_TRUST_PROGRAM = r"""
import json, os, sys

def line(path):
    with open(path, encoding='utf-8', errors='surrogateescape') as stream:
        return stream.read().strip()

def trust_folder(start):
    root = start
    while not os.path.lexists(os.path.join(root, '.git')):
        parent = os.path.dirname(root)
        if parent == root:
            return start
        root = parent
    pointer = os.path.join(root, '.git')
    try:
        target = line(pointer)
        if not target.startswith('gitdir:'):
            return root
        private = os.path.realpath(os.path.join(root, target[len('gitdir:'):].strip()))
        common = os.path.realpath(os.path.join(private, line(os.path.join(private, 'commondir'))))
        registered = os.path.realpath(os.path.join(private, line(os.path.join(private, 'gitdir'))))
    except (OSError, ValueError):
        return root
    if os.path.dirname(private) != os.path.join(common, 'worktrees') or registered != os.path.realpath(pointer):
        return root
    return os.path.dirname(common) if os.path.basename(common) == '.git' else common

start = os.path.realpath(sys.argv[1])
if not os.path.isdir(start):
    raise SystemExit(3)
print(json.dumps(trust_folder(start)))
"""
"""Print the path Claude Code keys trust on for a session started in the one argument.

The documentation settles a repository (its root), a linked worktree (the main
checkout's root), a nested repository or submodule (its own root) and a folder
outside any repository (itself). It does not settle these, which follow what
Claude Code 2.1.358 names in its own messages: every path has its symbolic
links resolved; a worktree of a bare repository keys on that repository; a
``.git`` file that its repository does not register as that worktree, such as
a moved one's, keys on the folder holding it. Only files are read, so no
repository's Git configuration takes effect here.
"""


def answer_first_run_prompts(
    access: VMAccess,
    *,
    home: str,
    environment: Mapping[str, str],
    workspace: str,
    skip_onboarding: bool,
    trust_workspace: bool,
) -> None:
    """Record the requested answers for the user ``access`` runs as, whose Claude is about to start in ``workspace``.

    ``environment`` is the launch's, since it may set ``CLAUDE_CONFIG_DIR``.
    An answer already there is left alone, and when every one is, nothing is
    written, so a launch rarely contends with a running Claude, which writes
    this file whole under a lock of its own that nothing here takes. A write
    replaces only the content that was read and starts over when the file
    changed in between. An existing file keeps its owner and mode; a new one
    is private to the user.

    A file that is not the JSON object Claude writes is a ``ConfigError`` and
    stays as it is.
    """
    trusted = _trust_folder(access, workspace) if trust_workspace else None
    path = resolve_user_layout("claude", access, home=home, environment=environment).mcp_path
    files = access.files()
    for attempt in range(1, _ATTEMPTS + 1):
        observed = files.read(path, limit=_READ_LIMIT)
        try:
            document = {} if observed is None else parse_settings(observed, format="json")
            changed = _record(document, onboarding=skip_onboarding, trusted=trusted)
        except ConfigError:
            raise ConfigError(
                f"'{path}' on VM '{access.vm_name}' is not a Claude Code user file Agentworks can edit; "
                "it was left as it is",
                hint=(
                    "Repair it or move it aside, then retry. To launch without editing it, "
                    "turn off skip_onboarding and trust_workspaces."
                ),
            ) from None
        if not changed:
            return
        try:
            files.update(
                path,
                serialize_settings(document, format="json"),
                observed=observed,
                mode=0o600,
                parent_mode=0o700,
                preserve_metadata=observed is not None,
            )
        except FileConflict:
            if attempt == _ATTEMPTS:
                raise
            continue
        if trusted is not None:
            output.detail(f"Claude Code trust is recorded for '{trusted}' in '{path}'")
        return


def _record(document: SettingsObject, *, onboarding: bool, trusted: str | None) -> bool:
    """Set the requested answers in ``document``; whether any was missing."""
    changed = False
    if onboarding and document.get("hasCompletedOnboarding") is not True:
        document["hasCompletedOnboarding"] = True
        changed = True
    if trusted is not None:
        project = _object(_object(document, "projects"), trusted)
        if project.get("hasTrustDialogAccepted") is not True:
            project["hasTrustDialogAccepted"] = True
            changed = True
    return changed


def _object(parent: SettingsObject, key: str) -> SettingsObject:
    value = parent.setdefault(key, {})
    if not isinstance(value, dict):
        raise ConfigError("a Claude Code user file holds something other than an object where one belongs")
    return value


def _trust_folder(access: VMAccess, workspace: str) -> str:
    result = access.run(PythonProgram(_TRUST_PROGRAM, args=(workspace,), deadline=30))
    if status := result.require_completed(access.vm_name):
        raise StateError(
            f"could not find the folder Claude Code would trust for '{workspace}' (exit {status})",
            hint="Check that the workspace directory exists and the launch user can enter it, then retry.",
        )
    folder = json.loads(result.stdout)
    assert isinstance(folder, str)  # the program's own output, from this request
    return folder
