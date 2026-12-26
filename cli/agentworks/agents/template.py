"""``AgentTemplate``: the operator-declared agent-template row.

Moved out of ``agentworks.config`` so the ``agents`` domain owns its
declared-resource type next to the resolver
(``agentworks.agents.templates``) and the kinds
(``agentworks.agents.kinds``). The agent-shaped ``AdminConfig`` is homed
in ``agentworks.vms.admin`` instead (by lifecycle: the admin user is a
per-VM concept). The ``agentworks.config`` package keeps only the legacy
TOML loader that constructs this.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, ClassVar

from pydantic import Field, field_validator, model_validator

from agentworks.artifacts.declarations import ArtifactsConfig, artifact_references
from agentworks.declared_files.entry import AccountFiles, file_references
from agentworks.declared_resource import DeclaredResource, Rename
from agentworks.env.entry import EnvTable, env_references
from agentworks.execution.requests import AccountShell, account_shell_basename
from agentworks.git_credentials.credential import credential_references
from agentworks.npm import NpmPackageSpec
from agentworks.schema import CapabilityConfig, Interpolated, NonEmptyStr, ResourceRef
from agentworks.schema.reference import RefRelationship

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.agents.templates import ResolvedAgentTemplate
    from agentworks.resources.graph import FinalizeContext
    from agentworks.resources.inheritance import LayerSource
    from agentworks.resources.reference import ResourceReference
    from agentworks.value_provenance import ProvenancePath


def effective_references(
    effective: ResolvedAgentTemplate,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
) -> tuple[ResourceReference, ...]:
    """References required by one effective agent declaration."""
    from agentworks.capabilities.activations import activation_references
    from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS
    from agentworks.resources.reference import ResourceReference as _ResourceReq
    from agentworks.value_provenance import longest_prefix_value

    def owner(path: ProvenancePath) -> tuple[str, str] | None:
        sources = longest_prefix_value(provenance, path) or ()
        return None if not sources else (sources[-1].resource_kind, sources[-1].name)

    by_env = {key: declared_by for key in effective.env if (declared_by := owner(("env", key))) is not None}
    refs: list[ResourceReference] = list(env_references(effective.env, source, by_env))
    by_file = {key: declared_by for key in effective.files if (declared_by := owner(("files", key))) is not None}
    refs.extend(file_references(effective.files, source, by_file))
    refs.extend(artifact_references(effective.artifacts, source, provenance))
    by_credential = {
        name: declared_by
        for index, name in enumerate(effective.git_credentials)
        if (declared_by := owner(("git_credentials", index))) is not None
    }
    refs.extend(
        credential_references(
            effective.git_credentials,
            source,
            by_credential,
        )
    )
    refs.extend(
        _ResourceReq(
            name=name,
            kind="user-install-command",
            usage="a user install command",
            source=source,
            declared_by=owner(("user_install_commands", index)),
        )
        for index, name in enumerate(effective.user_install_commands)
    )
    refs.extend(
        activation_references(
            effective.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="user",
            source=source,
            provenance=provenance,
        )
    )
    return tuple(refs)


class AgentTemplate(DeclaredResource):
    """Agent template definition.

    Every field but ``inherits`` and ``env`` is optional and ``None``
    means "not set HERE, inherit it", never "off": the merge reads that
    distinction, so a default applied at this layer would make every child
    override its parent. The concrete values live on the resolved layer.
    """

    RENAMED_FIELDS: ClassVar[dict[str, Rename]] = {
        "mise_install_before": Rename("mise_minimum_release_age", removal_release="0.24.0")
    }

    inherits: list[
        Annotated[
            NonEmptyStr,
            ResourceRef(
                kind="agent-template",
                usage="a parent template",
                relationship=RefRelationship.INHERITS,
            ),
        ]
    ] = Field(default_factory=list)
    """Parent templates this one composes, nearest last."""

    shell: AccountShell | None = Field(default=None, examples=["bash"])
    """The agent user's login shell: `sh`, `dash`, `bash` or `zsh`. A path such as
    `/usr/bin/zsh` is read as its basename."""

    @field_validator("shell", mode="before")
    @classmethod
    def _shell_basename(cls, value: object) -> object:
        return account_shell_basename(value)

    git_credentials: (
        list[Annotated[NonEmptyStr, ResourceRef(kind="git-credential", usage="the git credential")]] | None
    ) = None
    """Names of ``git-credential`` resources installed for the agent user."""

    user_install_commands: (
        list[Annotated[NonEmptyStr, ResourceRef(kind="user-install-command", usage="a user install command")]] | None
    ) = None
    """Names of ``user-install-command`` resources run during agent init."""

    dotfiles_source: str | None = None
    """Where to fetch the agent user's dotfiles from, a source reference (see the
    source references guide) checked at load."""

    @field_validator("dotfiles_source")
    @classmethod
    def _check_dotfiles_source(cls, value: str | None) -> str | None:
        from agentworks.sources import check_source_ref

        return None if value is None else check_source_ref(value, field="dotfiles_source")

    dotfiles_destination: Annotated[str | None, Interpolated()] = None
    """Where the fetched dotfiles are checked out: a path in the agent's home
    (`dots` or `~/dots`), or an absolute path. Supports ${agw:NAME} context
    substitution. The rendered value is checked before the sync: it may not be
    the home itself or one of its parents, be, hold or lie inside a path
    Agentworks manages in the home (`~/.ssh`, `~/.agentworks`,
    `~/.agentworks-artifacts` and the `~/.agentworks-*.sh` fragments), or have
    an empty, `.` or `..` component, and a trailing `/` is dropped. A refused
    destination warns and syncs nothing."""

    dotfiles_install_cmd: Annotated[str | None, Interpolated()] = None
    """The command run inside the checkout to install the dotfiles."""

    mise_activate: bool | None = None
    """Whether to activate mise in the agent user's shell. Write booleans
    unquoted; quoted strings such as ``"no"`` are invalid."""

    mise_packages: list[str] | None = None
    """Tools to install with mise, each as ``name@version``."""

    mise_lockfile: str | None = None
    """A source reference to a ``mise.lock`` pinning the tool versions."""

    mise_allow_unlocked: bool | None = None
    """Whether to install ``mise_packages`` with no lockfile present.
    Write booleans unquoted; quoted strings such as ``"no"`` are invalid."""

    mise_minimum_release_age: str | None = None
    """Minimum age for fuzzy mise versions such as ``latest`` or ``node@20``:
    a positive duration such as ``7d``, or an ISO date. Explicitly pinned
    versions install regardless."""

    mise_prune_on_reinit: bool | None = None
    """Whether re-running init removes mise tools no longer declared.
    Write booleans unquoted; quoted strings such as ``"no"`` are invalid."""

    npm_enabled: bool | None = None
    """Whether to install declared npm packages and expose their executable directory.
    False skips npm checks and installs without removing existing packages."""

    npm_packages: list[NpmPackageSpec] | None = None
    """Registry CLI packages to install per user with native npm, such as
    `typescript@latest` or `@scope/tool@1.2.3`. Node.js and npm must already be
    installed; npm 11.10.0 or newer is required. Files, Git, URLs, and aliases
    are not supported."""

    npm_min_release_age_days: int | None = Field(default=None, ge=0)
    """Minimum release age in days for npm packages and registry-resolved dependencies,
    including explicitly pinned versions. Zero disables the age restriction."""

    harness_integrations: dict[NonEmptyStr, CapabilityConfig | None] | None = None
    """Integrations explicitly activated for native user setup.
    Entries merge by integration name and facet config; an empty map inherits.
    A null entry disables that integration."""

    artifacts: ArtifactsConfig | None = None
    """Bundle selections and direct artifact definitions at this scope; omission inherits."""

    env: EnvTable = Field(default_factory=dict)
    """Environment variables exported for this agent, as a plaintext value
    or a ``{secret: <name>}`` reference per key."""

    files: AccountFiles = Field(default_factory=dict)
    """Files written in the agent's home, keyed by path relative to it, each
    as ``{text: <content>}``, ``{secret: <name>}`` or ``{source: <reference>}``.
    Mode 0600. A path may not be one Agentworks setup writes. Merged by path,
    child over parent; the next agent reinit applies changes and removes
    files no longer declared."""

    @model_validator(mode="after")
    def _check_mise(self) -> AgentTemplate:
        # Validated against the resolved layer's ``7d`` while STORING
        # ``None``, exactly as the decoder this replaces did: the stored
        # ``None`` is what lets a child inherit its parent's value, and the
        # substituted default is what the check has to run against for an
        # unset field to be legal.
        from agentworks.config.validation import check_mise_settings

        check_mise_settings(self.mise_packages or [], self.mise_lockfile, self.mise_minimum_release_age or "7d")
        return self

    def dependencies(self, context: FinalizeContext) -> list[ResourceReference]:
        """The ``inherits`` edges as declared, plus the runtime needs of
        the EFFECTIVE declaration (FR17; see ``VMTemplate.dependencies``
        for the rule the four inheriting kinds share)."""
        from agentworks.agents.templates import effective_template_with_provenance
        from agentworks.resources.reference import (
            inherits_reference,
        )

        source = ("agent-template", self.name)
        rows = {**context.rows_of("agent-template"), self.name: self}
        layered = effective_template_with_provenance(rows, self.name)
        refs = list(effective_references(layered.value, source, layered.provenance))
        refs.extend(inherits_reference(parent, source) for parent in self.inherits)
        return refs

    def validate_config(self, context: FinalizeContext) -> None:
        """Validate the effective native integration activations for this resource."""
        from agentworks.agents.templates import effective_template_with_provenance
        from agentworks.capabilities.activations import validate_activations
        from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS

        layered = effective_template_with_provenance({**context.rows_of("agent-template"), self.name: self}, self.name)
        validate_activations(
            layered.value.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="user",
            source=("agent-template", self.name),
            provenance=layered.provenance,
            location=self.error_location,
        )
