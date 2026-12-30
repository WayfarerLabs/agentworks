"""First-run and folder-trust answers in the launching user's own Claude file.

Among the questions an interactive Claude Code can ask before it accepts work
are its onboarding, once per user, and whether to trust the folder, once per
repository. It keeps both answers in one JSON file, ``~/.claude.json`` or
``$CLAUDE_CONFIG_DIR/.claude.json``, which also holds its login, MCP servers
and per-project state. This module records those two answers, touches no other
key, and answers none of Claude's other startup questions.

Trust uses the documented mechanism: ``projects["<path>"].hasTrustDialogAccepted``
(https://code.claude.com/docs/en/permissions, "Project allow rules and
workspace trust"). ``hasCompletedOnboarding`` is an undocumented key that
Claude Code reads today, so it should give way to a supported option as soon
as Claude Code offers one. The documented ``IS_DEMO=1`` is not that option: it
skips onboarding as part of a demo mode with other effects, such as hiding the
account's details.

Checked with Claude Code 2.1.358: the onboarding key skips the first-run
screens, and the trust key, at the path :func:`workspace_folder_request`
prints, skips the dialog for a workspace Claude keys there.
"""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.artifacts.native.layout import resolve_user_layout
from agentworks.capabilities.harness_integration.settings import parse_settings, serialize_settings
from agentworks.errors import ConfigError, StateError
from agentworks.execution.errors import FileConflict
from agentworks.execution.requests import CAPTURE_LIMIT_BYTES, Script, Shell

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.capabilities.harness_integration.settings import SettingsObject
    from agentworks.execution.access import VMAccess

_READ_LIMIT = 16 * CAPTURE_LIMIT_BYTES
"""Claude Code adds per-project state to the file for as long as the account is used."""

_ATTEMPTS = 5
"""Tries at a conditional write that a running Claude, or another launch of this user, keeps beating."""


def workspace_folder_request(workspace: str) -> Script:
    """Enter ``workspace`` as the launch user and print its path with symbolic links resolved.

    That is the path Claude Code keys trust on for a workspace that is a
    repository's root, or outside any repository. Its documentation names those
    folders; that links are resolved first is what Claude Code 2.1.358 does,
    not something it documents. For a folder inside a larger repository, or a
    linked worktree, Claude keys on another folder and may still ask. Looking
    for that folder would let a stray ``.git`` in a parent widen the trust.
    """
    return Script(f"cd {shlex.quote(workspace)} && pwd -P", Shell.SH, deadline=30)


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
    checks that the file still holds what was read, and starts over when it
    does not. A running Claude's save that lands between that check and the
    rename that follows it is lost. An existing file keeps its owner and mode;
    a new one is private to the user.

    A file that is not the JSON object Claude writes is a ``ConfigError`` and
    stays as it is.
    """
    trusted = _workspace_folder(access, workspace) if trust_workspace else None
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


def _workspace_folder(access: VMAccess, workspace: str) -> str:
    result = access.run(workspace_folder_request(workspace))
    if status := result.require_completed(access.vm_name):
        raise StateError(
            f"the launch user could not enter '{workspace}' to trust it for Claude Code (exit {status})",
            hint="Check that the workspace directory exists and the launch user can enter it, then retry.",
        )
    return result.stdout.decode("utf-8", "replace").removesuffix("\n")
