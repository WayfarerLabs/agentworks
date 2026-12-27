"""The admin-template resource: the admin user's environment on VMs.

Homed in ``vms/`` by lifecycle, not field shape: the admin user is a
per-VM concept, provisioned by ``vms/initializer`` exactly once per VM.
Database-backed VMs publish their selected admin-template into the
finalized Registry graph. The field set happens
to mirror ``AgentTemplate`` (both describe a user environment), but
ownership follows who provisions and consumes it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, ClassVar

from pydantic import Field, ValidationInfo, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

from agentworks.artifacts.declarations import ArtifactsConfig, artifact_references
from agentworks.declared_files.entry import AccountFiles, file_references
from agentworks.declared_resource import DeclaredResource, Rename
from agentworks.env.entry import EnvTable, env_references
from agentworks.execution.requests import AccountShell, account_shell_basename
from agentworks.git_credentials.credential import credential_references
from agentworks.npm import NpmPackageSpec
from agentworks.schema import CapabilityConfig, Interpolated, NonEmptyStr, ResourceRef

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.resources.graph import FinalizeContext
    from agentworks.resources.inheritance import LayerSource
    from agentworks.resources.reference import ResourceReference
    from agentworks.value_provenance import ProvenancePath


def effective_references(
    effective: AdminConfig,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
) -> tuple[ResourceReference, ...]:
    """References required by one effective VM admin declaration."""
    from agentworks.capabilities.activations import host_activation_references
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
    refs.extend(credential_references(effective.git_credentials, source, by_credential))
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
    refs.extend(host_activation_references(effective, facet="user", source=source, provenance=provenance))
    return tuple(refs)


class AdminConfig(DeclaredResource):
    """Per-user config for the admin user on VMs.

    Unlike the three inheriting template kinds, every optional field here
    carries a CONCRETE default rather than ``None``: an admin-template is
    not part of a chain, so there is nothing for ``None`` to mean and
    nothing downstream has to supply a fallback (FR15).

    The underlying ``admin-template`` kind was plurified from
    singleton-conceptual to named-multi-instance: ``AdminConfig`` now
    carries its own ``name`` (default ``"default"``) just like the other
    template kinds. Issue #165 adds the ``--admin-template`` CLI flag and
    the VM DB column; that work can land without re-touching the
    framework.
    """

    RENAMED_FIELDS: ClassVar[dict[str, Rename]] = {
        "mise_install_before": Rename("mise_minimum_release_age", removal_release="0.24.0")
    }

    # Override the base's required ``name``: the admin-template surface is a
    # singleton today, so an omitted-name construction defaults to "default".
    # ``SkipJsonSchema`` rides along because the field is still METADATA:
    # without it the override would re-enter this kind's spec surface.
    name: SkipJsonSchema[str] = "default"
    """What this admin-template is called. Defaults to `default`, which is
    the one `vm create` uses when `--admin-template` names none."""

    username: str = "agentworks"
    """The Linux user provisioned as the VM's admin."""

    shell: AccountShell = "bash"
    """The admin user's login shell: `sh`, `dash`, `bash` or `zsh`. A path such as
    `/usr/bin/zsh` is read as its basename."""

    @field_validator("shell", mode="before")
    @classmethod
    def _shell_basename(cls, value: object) -> object:
        return account_shell_basename(value)

    git_credentials: list[Annotated[NonEmptyStr, ResourceRef(kind="git-credential", usage="the git credential")]] = (
        Field(default_factory=list)
    )
    """Names of ``git-credential`` resources installed for the admin user."""

    user_install_commands: list[
        Annotated[NonEmptyStr, ResourceRef(kind="user-install-command", usage="a user install command")]
    ] = Field(default_factory=list)
    """Names of ``user-install-command`` resources run during admin init."""

    dotfiles_source: str | None = None
    """Where to fetch the admin user's dotfiles from, a source reference (see the source
    references guide) checked at load. Omit to install none."""

    @field_validator("dotfiles_source")
    @classmethod
    def _check_dotfiles_source(cls, value: str | None) -> str | None:
        from agentworks.sources import check_source_ref

        return None if value is None else check_source_ref(value, field="dotfiles_source")

    dotfiles_destination: Annotated[str, Interpolated()] = "~/.dotfiles"
    """Where the fetched dotfiles are checked out: a path in the admin's home
    (`dots` or `~/dots`), or an absolute path. Supports ${agw:NAME} context
    substitution. The rendered value is checked before the sync: it may not be
    the home itself or one of its parents, be, hold or lie inside a path
    Agentworks manages in the home (`~/.ssh`, `~/.agentworks`,
    `~/.agentworks-artifacts` and the `~/.agentworks-*.sh` fragments), or have
    an empty, `.` or `..` component, and a trailing `/` is dropped. A refused
    destination warns and syncs nothing."""

    dotfiles_install_cmd: Annotated[str, Interpolated()] = "./install.sh"
    """The command run inside the checkout to install the dotfiles."""

    mise_activate: bool = True
    """Whether to activate mise in the admin user's shell. Write booleans
    unquoted; quoted strings such as ``"no"`` are invalid."""

    mise_packages: list[str] = Field(default_factory=list)
    """Tools to install with mise, each as ``name@version``."""

    mise_lockfile: str | None = None
    """A source reference to a ``mise.lock`` pinning the tool versions."""

    mise_allow_unlocked: bool = False
    """Whether to install ``mise_packages`` with no lockfile present.
    Write booleans unquoted; quoted strings such as ``"no"`` are invalid."""

    mise_minimum_release_age: str = "7d"
    """Minimum age for fuzzy mise versions such as ``latest`` or ``node@20``:
    a positive duration such as ``7d``, or an ISO date. Explicitly pinned
    versions install regardless."""

    mise_prune_on_reinit: bool = True
    """Whether re-running init removes mise tools no longer declared.
    Write booleans unquoted; quoted strings such as ``"no"`` are invalid."""

    npm_enabled: bool = True
    """Whether to install declared npm packages and expose their executable directory.
    False skips npm checks and installs without removing existing packages."""

    npm_packages: list[NpmPackageSpec] = Field(default_factory=list)
    """Registry CLI packages to install per user with native npm, such as
    `typescript@latest` or `@scope/tool@1.2.3`. Node.js and npm must already be
    installed; npm 11.10.0 or newer is required. Files, Git, URLs, and aliases
    are not supported."""

    npm_min_release_age_days: int = Field(default=7, ge=0)
    """Minimum release age in days for npm packages and registry-resolved dependencies,
    including explicitly pinned versions. Zero disables the age restriction."""

    git_force_safe_directory: bool = True
    """Whether to mark checkouts as git ``safe.directory`` for this user.
    Write booleans unquoted; quoted strings such as ``"no"`` are invalid."""

    features: dict[NonEmptyStr, CapabilityConfig | None] = Field(default_factory=dict)
    """Features explicitly activated for user setup, run in the order declared and
    before harness integrations. Entries merge by feature name and facet config; an
    empty map inherits. A null entry disables that feature."""

    harness_integrations: dict[NonEmptyStr, CapabilityConfig | None] = Field(default_factory=dict)
    """Integrations explicitly activated for native user setup.
    Entries merge by integration name and facet config; an empty map inherits.
    A null entry disables that integration."""

    artifacts: ArtifactsConfig = Field(default_factory=ArtifactsConfig)
    """Bundle selections and direct artifact definitions for the VM admin user."""

    env: EnvTable = Field(default_factory=dict)
    """Environment variables exported whenever a shell is opened as the
    admin user."""

    files: AccountFiles = Field(default_factory=dict)
    """Files written in the admin's home, keyed by path relative to it, each
    as ``{text: <content>}``, ``{secret: <name>}`` or ``{source: <reference>}``.
    Mode 0600. A path may not be one Agentworks setup writes. The next vm
    reinit applies changes and removes files no longer declared."""

    @property
    def active_features(self) -> dict[str, CapabilityConfig]:
        """Extract enabled entries from an authored or resolved admin declaration."""
        return {name: config for name, config in self.features.items() if config is not None}

    @property
    def active_harness_integrations(self) -> dict[str, CapabilityConfig]:
        """Extract enabled entries from an authored or resolved admin declaration."""
        return {name: config for name, config in self.harness_integrations.items() if config is not None}

    @model_validator(mode="after")
    def _check_mise(self, info: ValidationInfo) -> AdminConfig:
        if isinstance(info.context, dict) and info.context.get("partial_declaration") is True:
            return self
        # Imported inside the validator: importing ``agentworks.config``
        # runs the whole config package, and this module is loaded from
        # the kind registry.
        from agentworks.config.validation import check_mise_settings

        check_mise_settings(self.mise_packages, self.mise_lockfile, self.mise_minimum_release_age)
        return self

    def dependencies(self, context: FinalizeContext) -> list[ResourceReference]:
        return list(effective_references(self, ("admin-template", self.name), {}))

    def validate_config(self, context: FinalizeContext) -> None:
        from agentworks.capabilities.activations import validate_host_activations

        validate_host_activations(
            self,
            facet="user",
            source=("admin-template", self.name),
            provenance={},
            location=self.error_location,
        )
