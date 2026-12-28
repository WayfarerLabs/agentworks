"""The ``Feature`` contract: harness-agnostic setup an owner activates per facet.

A feature offers up to three setup facets (``vm``, ``user``, ``workspace``),
each a config model and an operation. Core runs an owner's activated
features in declaration order, after it has prepared the owner's env and
before its harness integrations. See this package's README for the author
contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Annotated, Literal, get_args

from pydantic import AfterValidator, BaseModel, Field

from agentworks.capabilities.base import Capability
from agentworks.declared_files.entry import SecretFileEntry, TextFileEntry
from agentworks.declared_files.paths import MAX_COMPONENT_BYTES, has_key_form
from agentworks.env.entry import EnvTable, SecretEnvEntry
from agentworks.errors import StateError, ValueFreeError
from agentworks.schema import AgwModel, AgwRootModel, MergeStrategy, StructuralUnion

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.feature.setup import (
        SessionFeatureInvocation,
        UserFeatureInvocation,
        UserFeatureRetirement,
        VMFeatureInvocation,
        VMFeatureRetirement,
        WorkspaceFeatureInvocation,
    )
    from agentworks.declared_files.entry import FileEntry
    from agentworks.resources.reference import ResourceReference

FeatureFacet = Literal["vm", "user", "workspace", "session"]
"""The facets a feature can implement."""

FEATURE_FACETS: tuple[FeatureFacet, ...] = get_args(FeatureFacet)

RETIRED_FEATURE_FACETS: tuple[FeatureFacet, ...] = ("vm", "user")
"""The facets whose owner can drop an activation later and so retire it.

A workspace has no reinit, so nothing ever runs for a dropped workspace
activation. A session facet keeps no record and leaves nothing to undo.
"""


def _check_private_file_name(name: str) -> str:
    """Boundary: a name from an operator-authored template or instance spec, which becomes part of a path on the VM."""
    if "/" in name or not has_key_form(name, absolute=False):
        raise ValueFreeError(
            f"private file name {name!r} must be one printable path component of at most {MAX_COMPONENT_BYTES} bytes, "
            "with no '/' or backslash, and not '.' or '..'"
        )
    return name


PrivateFileName = Annotated[str, AfterValidator(_check_private_file_name)]
"""What a facet looks a private file up by, and the file's own name on the VM."""


class PrivateFileEntry(AgwRootModel[Annotated[TextFileEntry | SecretFileEntry, StructuralUnion()]]):
    """One private file: exactly one of ``text`` or ``secret``, and optionally its ``mode``, "0600" by default."""


class FeatureFacetConfig(AgwModel):
    """What every feature facet's config accepts; a facet's own model extends it.

    Every field here is a private input of one run, so none is part of the
    config an applied record keeps (:data:`PRIVATE_FIELDS`).
    """

    env: EnvTable = Field(default_factory=dict)
    """Environment for this facet's execution only, delivered as the
    invocation's ``private_environment``. It is not part of the owner's env:
    sessions, harness integrations, other features and this feature's other
    facets never receive it. A plaintext value is ordinary configuration; a
    secret-backed value is resolved only by operations that run this facet and
    is never stored."""

    files: dict[PrivateFileName, Annotated[PrivateFileEntry, MergeStrategy.REPLACE]] = Field(default_factory=dict)
    """Files for this facet's execution only, by name. They are on the VM
    while the facet runs, readable only by the user it runs as, and the
    invocation's ``private_files`` gives each one's path; they are removed when
    it ends. A text file's content is ordinary configuration; a secret-backed
    one's is resolved only by operations that run this facet and is never
    stored."""


PRIVATE_FIELDS = frozenset(FeatureFacetConfig.model_fields)
"""The config fields an applied record never holds."""


def without_private_inputs(config: Mapping[str, object]) -> dict[str, object]:
    """``config`` with every private input empty.

    Emptied rather than left out: a facet's model may give one a default,
    which reading the config against that model would fill back in.
    """
    return {**config, **{field: {} for field in PRIVATE_FIELDS}}


@dataclass(frozen=True)
class FeatureEmission:
    """What a facet hands back to its own scope: env entries and hints, by name.

    An env entry is a literal, which is never a secret's value, or a
    ``SecretEnvEntry`` naming one of :meth:`Feature.shareable_secret_names`,
    a secret that a config field outside the private ``env`` and ``files``
    names; a workspace facet may name none. The name is what is stored, and each
    later use resolves the secret's current value. For a vm, user or workspace
    facet, core stores both parts in the owner's record: ``env`` is
    composed below the authored env of the same scope, for later features,
    harness integrations, sessions and shells, and ``hints`` join the
    owner's captured artifacts. A session facet's emission is used for the
    one launch it ran before: its ``env`` is not stored, and its ``hints``
    are kept only in that session's captured artifacts.
    """

    env: Mapping[str, str | SecretEnvEntry] = field(default_factory=dict)
    hints: Mapping[str, str] = field(default_factory=dict)


class Feature(Capability):
    """Capability: one named unit of setup, implemented per facet.

    Overriding a facet's ``*_init`` method is the one signal that the
    feature implements that facet. The base methods refuse, so activating a
    facet a feature does not implement fails before any mutation.

    An init operation is idempotent, and one that fails undoes what that
    attempt added: core keeps the config that last completed in the owner's
    record until a new attempt completes. The session facet has no record
    and no retirement, so ``session_init`` leaves nothing that would need
    cleanup; see the feature README for its contract.
    """

    @classmethod
    def config_for(cls, facet: Facet | None = None) -> type[BaseModel] | None:
        """The facet's config model: ``FeatureFacetConfig`` unless the feature extends it.

        Offering config says nothing about support; the ``*_init`` override does.
        """
        return FeatureFacetConfig

    @classmethod
    def overrides(cls, operation: str) -> bool:
        """Whether this feature defines ``operation`` itself, where the base refuses."""
        return getattr(cls, operation) is not getattr(Feature, operation)

    @classmethod
    def implements(cls, facet: FeatureFacet) -> bool:
        """Whether this feature overrides the facet's init operation."""
        return cls.overrides(f"{facet}_init")

    @classmethod
    def require_implementation(cls, facet: FeatureFacet, *, owner_kind: str, owner_name: str) -> None:
        """Refuse an activated facet this feature does not implement, before owning mutations."""
        if not cls.implements(facet):
            raise cls._unimplemented(facet, owner_kind=owner_kind, owner_name=owner_name)

    @classmethod
    def _unimplemented(cls, facet: FeatureFacet, *, owner_kind: str, owner_name: str) -> StateError:
        return StateError(
            f"feature '{cls.name}' does not implement facet '{facet}'",
            entity_kind=owner_kind,
            entity_name=owner_name,
        )

    def scope_files(self) -> Mapping[str, FileEntry]:
        """Files this activation keeps at its owner's scope, derived from its config alone.

        For what must outlast the facet's run, such as a certificate a tool
        reads again on every use. Keys and entries are those of the owner's
        own ``files`` block, and core joins them to it: each file is in place
        before the facet's init runs, and is removed before its retire runs.
        Only the vm and user facets may keep files. The same config always
        returns the same files, and a ``secret`` entry names a secret that
        config references. Core calls this on the config without its private
        ``env`` and ``files``, whose values are never kept at rest.
        """
        return {}

    def secret_names(self) -> tuple[str, ...]:
        """The secrets this activation's config references, those of its private env and files among them."""
        return tuple(dict.fromkeys(reference.name for reference in self._secret_refs))

    def shareable_secret_names(self) -> tuple[str, ...]:
        """The secrets this activation may hand on to its scope: those a config field outside its private inputs names.

        A secret named only in the private ``env`` or ``files`` is for the
        facet's run alone, so no emission may name it.
        """
        from agentworks.schema import extract_references

        shared = without_private_inputs(self.config.model_dump(mode="json"))
        references = extract_references(type(self.config), shared)
        return tuple(dict.fromkeys(reference.name for reference in references if reference.kind == "secret"))

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        """This activation's secret references, sourced to its owner, for the node that holds it.

        A session's node exposes them so the launch resolves them at its
        one boundary and preflight can predict them.
        """
        from dataclasses import replace

        from agentworks.resources.reference import sourced_references

        enriched = tuple(
            replace(ref, usage=f"{ref.usage}, from feature '{self.name}' of {self.owner_kind} '{self.owner_name}'")
            for ref in self._secret_refs
        )
        return tuple(sourced_references(enriched, (self.owner_kind, self.owner_name)))

    def vm_init(self, invocation: VMFeatureInvocation) -> FeatureEmission:
        """Apply this feature to the VM, idempotently. Refuses unless overridden."""
        raise self._unimplemented("vm", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def user_init(self, invocation: UserFeatureInvocation) -> FeatureEmission:
        """Apply this feature to one user, the admin or an agent, idempotently. Refuses unless overridden."""
        raise self._unimplemented("user", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def workspace_init(self, invocation: WorkspaceFeatureInvocation) -> FeatureEmission:
        """Apply this feature to one workspace at its creation. Refuses unless overridden."""
        raise self._unimplemented("workspace", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def session_init(self, invocation: SessionFeatureInvocation) -> FeatureEmission:
        """Prepare one launch of a session, before its harness starts. Refuses unless overridden.

        Runs at every create, start and restart of a session that activates
        the feature, possibly at the same time as another session's for the
        same user, and on a restart while the previous runtime is still
        running. It keeps no record and has no retirement.
        """
        raise self._unimplemented("session", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def vm_retire(self, invocation: VMFeatureRetirement) -> None:
        """Undo what ``vm_init`` left on the VM once its owner drops the activation.

        A feature that overrides ``vm_init`` must override this, if only to
        state that the facet leaves nothing behind.
        """
        raise self._unimplemented("vm", owner_kind=self.owner_kind, owner_name=self.owner_name)

    def user_retire(self, invocation: UserFeatureRetirement) -> None:
        """Undo what ``user_init`` left for the user once its owner drops the activation.

        A feature that overrides ``user_init`` must override this, if only to
        state that the facet leaves nothing behind.
        """
        raise self._unimplemented("user", owner_kind=self.owner_kind, owner_name=self.owner_name)
