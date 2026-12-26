"""What core hands a feature's facet operations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks.capabilities.facet_invocation import FacetInvocation

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import BaseModel


@dataclass(frozen=True, kw_only=True)
class FeatureInvocation(FacetInvocation):
    """A facet invocation that also carries the activation's private env and files.

    ``private_environment`` is the activation's own rendered ``env`` block.
    It is kept apart from ``environment``, so ``request_environment``
    never forwards it: pass a private value to a request explicitly, for
    example ``request_environment({"TOKEN": invocation.private_environment["TOKEN"]})``.

    ``private_files`` maps each name in the activation's ``files`` block to
    the file's absolute path on the VM. The files are there only until this
    operation returns or raises, so nothing it leaves behind may refer to one.
    A tool that reads a path from its environment is given it the same way:
    ``request_environment({"KEY_FILE": invocation.private_files["key"]})``.
    """

    private_environment: Mapping[str, str] = field(default_factory=dict, repr=False)
    private_files: Mapping[str, str] = field(default_factory=dict)
    prior_config: BaseModel | None = None
    """The facet config this owner's record holds, validated against the facet's
    current model and without its ``env`` and ``files`` blocks: the config of the
    attempt that last completed. ``None`` when the owner has no record or it no longer
    validates. A record that has not completed yet holds an attempt that failed,
    so probe for an effect before undoing it."""


@dataclass(frozen=True, kw_only=True)
class VMFeatureInvocation(FeatureInvocation):
    """Setup for this VM, as its admin."""


@dataclass(frozen=True, kw_only=True)
class UserFeatureInvocation(FeatureInvocation):
    """Setup for one actual user, the admin or an agent, as that user."""

    username: str
    home: str


@dataclass(frozen=True, kw_only=True)
class WorkspaceFeatureInvocation(FeatureInvocation):
    """Setup for one workspace at its creation, as the admin."""

    workspace_name: str
    root: str
    linux_group: str


@dataclass(frozen=True, kw_only=True)
class SessionFeatureInvocation(FeatureInvocation):
    """Preparation of one launch of a session, as the session's user.

    ``environment`` is the session's composed env as the launch has it so
    far, with what earlier session features emitted. ``prior_config`` is
    always ``None``: a session facet keeps no record.
    """

    session_name: str
    username: str
    home: str
    workspace_name: str
    root: str


@dataclass(frozen=True, kw_only=True)
class FeatureRetirement(FacetInvocation):
    """A retirement: the owner dropped an activation that previously applied.

    ``prior_config`` is the facet config the record holds, the one that last
    completed, validated against the facet's current model, without its ``env``
    and ``files`` blocks. A retirement receives no private env, no private
    files and no secrets, so it cannot authenticate with any of them.
    """

    prior_config: BaseModel


@dataclass(frozen=True, kw_only=True)
class VMFeatureRetirement(FeatureRetirement):
    """Retirement of a VM facet, as the VM's admin."""


@dataclass(frozen=True, kw_only=True)
class UserFeatureRetirement(FeatureRetirement):
    """Retirement of a user facet, as that user."""

    username: str
    home: str
