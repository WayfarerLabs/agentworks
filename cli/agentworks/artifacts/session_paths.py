"""Bound session-owned native packages without widening publication to HOME."""

from __future__ import annotations

import hashlib
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from agentworks.artifacts.names import is_artifact_name
from agentworks.errors import StateError
from agentworks.execution.files import guest_path

if TYPE_CHECKING:
    from collections.abc import Iterable

    from agentworks.artifacts.application import ArtifactFile, OwnedArtifactFile


_SESSION_PACKAGE_STEM = "agw-s-"
_SESSION_DIGEST_LENGTH = 32
_SESSION_PACKAGE_NAME = re.compile(re.escape(_SESSION_PACKAGE_STEM) + f"[0-9a-f]{{{_SESSION_DIGEST_LENGTH}}}-")


def session_package_prefix(session_uuid: str, run_id: str | None = None) -> str:
    """Keep a bounded ownership namespace independent of a reusable display name."""
    digest = hashlib.sha256(session_uuid.encode()).hexdigest()[:_SESSION_DIGEST_LENGTH]
    prefix = _SESSION_PACKAGE_STEM + digest + "-"
    return prefix if run_id is None else prefix + hashlib.sha256(run_id.encode()).hexdigest()[:8] + "-"


def is_session_package_name(name: str) -> bool:
    """Whether ``name`` begins with some session's :func:`session_package_prefix`, with or without a run id.

    Needs no session: session start and delete retire packages in this
    namespace against the session's own record, so a path component here
    belongs to session artifacts whatever session it names.
    """
    return _SESSION_PACKAGE_NAME.match(name) is not None


def session_publication_roots(
    files: Iterable[ArtifactFile | OwnedArtifactFile],
    *,
    home: str,
    session_uuid: str,
    directory: str,
    run_id: str | None = None,
) -> tuple[str, ...]:
    """Validate integration plans or persisted ownership before filesystem access.

    Outside the private directory, only a standalone skill package whose native
    identity and directory carry this session's namespace is authorized.
    """
    guest_path(home)
    roots = [guest_path(directory)]
    prefix = session_package_prefix(session_uuid, run_id)
    entry = session_package_prefix(session_uuid) + "entry"
    for file in files:
        path = guest_path(file.path)
        if path.startswith(directory + "/"):
            continue
        package = file.package_root
        if package is not None:
            package = guest_path(package)
            name = PurePosixPath(package).name
            parent = str(PurePosixPath(package).parent)
            if (
                package.startswith(home + "/")
                and parent.startswith(home + "/")
                and (name.startswith(prefix) or name == entry)
                and is_artifact_name(name)
                and path.startswith(package + "/")
                and file.native_identity == f"skill:{name}"
                and not file.generated_section
            ):
                if parent not in roots:
                    roots.append(parent)
                continue
        raise StateError(
            "session artifact publication requires its private directory or an owned session skill package"
        )
    return tuple(roots)
