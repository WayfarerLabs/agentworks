"""``VMTemplate``: the operator-declared VM-template row plus the
Tailscale secret-reference helper.

The ``vms`` domain owns this row (moved out of ``agentworks.config``)
so the declared-resource type lives next to the resolver
(``agentworks.vms.templates``) and the kind (``agentworks.vms.kinds``).
The ``agentworks.config`` package keeps only the legacy TOML loader that
constructs it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from pydantic import Field

from agentworks.artifacts.declarations import ArtifactsConfig, artifact_references
from agentworks.declared_files.entry import VMFiles, file_references
from agentworks.declared_resource import DeclaredResource
from agentworks.env.entry import EnvTable, env_references
from agentworks.schema import CapabilityConfig, NonEmptyStr, ResourceRef, SecretRef
from agentworks.schema.reference import RefRelationship

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.resources.graph import FinalizeContext
    from agentworks.resources.inheritance import LayerSource
    from agentworks.resources.reference import (
        ResourceReference,
        SecretReference,
    )
    from agentworks.value_provenance import ProvenancePath
    from agentworks.vms.templates import ResolvedVMTemplate


def effective_references(
    effective: ResolvedVMTemplate,
    source: tuple[str, str],
    provenance: Mapping[ProvenancePath, tuple[LayerSource, ...]],
) -> tuple[ResourceReference, ...]:
    """References required by one effective VM declaration."""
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
    refs.extend(
        _ResourceReq(
            name=name,
            kind="apt-package",
            usage="an apt package",
            source=source,
            declared_by=owner(("apt_packages", index)),
        )
        for index, name in enumerate(effective.apt_packages)
    )
    refs.extend(
        _ResourceReq(
            name=name,
            kind="system-install-command",
            usage="a system install command",
            source=source,
            declared_by=owner(("system_install_commands", index)),
        )
        for index, name in enumerate(effective.system_install_commands)
    )
    refs.append(
        tailscale_secret_reference(
            effective.tailscale_auth_key,
            source[1],
            owner(("tailscale_auth_key",)),
            source_kind=source[0],
        )
    )
    refs.extend(
        activation_references(
            effective.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="vm",
            source=source,
            provenance=provenance,
        )
    )
    return tuple(refs)


def tailscale_secret_reference(
    tailscale_auth_key: str,
    template_name: str,
    declared_by: tuple[str, str] | None = None,
    *,
    source_kind: str = "vm-template",
) -> SecretReference:
    """Build the ``SecretReference`` a VMTemplate publishes for its
    Tailscale auth key. Used by both ``VMTemplate.dependencies`` (the
    finalize edge) and ``VMTemplateNode.config_secret_refs`` (the
    preflight sweep's prediction input) so the reference shape is
    single-sourced.

    ``declared_by`` names the template in the chain that set the key,
    when that is an ancestor of ``template_name``.
    """
    from agentworks.resources.reference import SecretReference

    return SecretReference(
        name=tailscale_auth_key,
        kind="secret",
        usage="the Tailscale auth key",
        source=(source_kind, template_name),
        declared_by=declared_by,
    )


class VMTemplate(DeclaredResource):
    """VM template definition.

    Every optional field uses ``None = inherit`` semantics, including
    ``tailscale_auth_key``: the merge reads that distinction, so a default
    applied at this layer would make every child override its parent.
    ``ResolvedVMTemplate`` (in ``agentworks.vms.templates``) carries the
    post-inheritance value, and ``"tailscale-auth-key"`` is its default.
    """

    inherits: list[
        Annotated[
            NonEmptyStr,
            ResourceRef(
                kind="vm-template",
                usage="a parent template",
                relationship=RefRelationship.INHERITS,
            ),
        ]
    ] = Field(default_factory=list)
    """Parent templates this one composes, nearest last."""

    # Provisioning. Deliberately NO site field: a template describes
    # WHAT a VM is; placement (--site, defaults.site, or the
    # infer/prompt model) is host/operator-scoped, and a shared
    # template must not smuggle a per-host placement decision,
    # especially with bundled sites publishing per-host.
    cpus: int | None = Field(default=None, examples=[8])
    """Virtual CPUs to provision."""

    memory: int | None = Field(default=None, examples=[16])
    """Memory to provision, in GiB."""

    disk: int | None = Field(default=None, examples=[100])
    """Root disk size to provision, in GiB."""

    swap: int | None = Field(default=None, examples=[4])
    """Swap to configure, in GiB."""

    mise_enabled: bool | None = None
    """Whether VM init installs mise and configures it for admin and agent users.
    Disabling it leaves existing mise installations and tool files in place."""

    apt: list[str] | None = Field(default=None, examples=[["zsh", "ripgrep"]])
    """Apt packages installed directly, without an ``apt-package`` row."""

    apt_packages: list[Annotated[NonEmptyStr, ResourceRef(kind="apt-package", usage="an apt package")]] | None = None
    """Names of ``apt-package`` resources installed during VM init."""

    snap: list[str] | None = Field(default=None, examples=[["go"]])
    """Snap packages installed during VM init."""

    system_install_commands: (
        list[Annotated[NonEmptyStr, ResourceRef(kind="system-install-command", usage="a system install command")]]
        | None
    ) = None
    """Names of ``system-install-command`` resources run during VM init."""

    harness_integrations: dict[NonEmptyStr, CapabilityConfig | None] | None = None
    """Integrations explicitly activated for native vm setup.
    Entries merge by integration name and facet config; an empty map inherits.
    A null entry disables that integration."""

    artifacts: ArtifactsConfig | None = None
    """Bundle selections and direct artifact definitions at this scope; omission inherits."""

    env: EnvTable = Field(default_factory=dict)
    """Environment variables exported on this VM, as a plaintext value or
    a ``{secret: <name>}`` reference per key. Merged child-overrides-parent
    at resolution."""

    files: VMFiles = Field(default_factory=dict)
    """Files written on this VM as root, keyed by absolute path, each as
    ``{text: <content>}``, ``{secret: <name>}`` or ``{source: <reference>}``.
    Mode 0644, or 0600 for a secret. A path may not lie in /home or /root,
    or be one Agentworks setup writes, and a secret may not lie in
    /etc/skel or /usr/etc/skel, which new accounts are copied from. Merged
    by path, child over parent; the next vm reinit applies changes and
    removes files no longer declared."""

    # Bare-string only, no ``{secret: ...}`` polymorphism: the field IS the
    # secret reference. The marker carries NO default_template, and the row
    # base enforces that: this kind composes along an ``inherits`` chain, so
    # filling an absent value would make ``None`` stop meaning "inherit".
    #
    # ``NonEmptyStr`` is load-bearing rather than tidy, and for a reason
    # ``None``-means-inherit creates: the merge overrides on ``is not
    # None``, so an empty string is a VALUE and would replace the resolved
    # default with the name of no secret at all. That auto-declares a
    # secret called ``''`` and sends ``vm create`` to resolve it.
    tailscale_auth_key: Annotated[NonEmptyStr, SecretRef(usage="the Tailscale auth key")] | None = None
    """The secret containing this VM's Tailscale auth key. Omit to inherit;
    the resolved default is ``tailscale-auth-key``."""

    def dependencies(self, context: FinalizeContext) -> list[ResourceReference]:
        """This template's outbound edges: its ``inherits`` edges as
        declared, and every runtime need of its EFFECTIVE declaration.

        The two halves read different blobs on purpose (FR17). Inheritance
        is a fact about THIS declaration, so it comes off ``self``; a
        runtime need is a fact about the merged result, so it comes off the
        chain. A child that overrides ``tailscale_auth_key`` therefore
        depends on its override alone, while still inheriting the parent's
        env secrets as edges of its own rather than through a transitive
        walk that could not tell an override from an addition.

        Every inherited edge carries the layer that DECLARED it, so an
        error about it names a file that contains the name rather than
        the row that merely publishes the edge.
        """
        from agentworks.resources.reference import (
            inherits_reference,
        )
        from agentworks.vms.templates import effective_template_with_provenance

        source = ("vm-template", self.name)
        rows = {**context.rows_of("vm-template"), self.name: self}
        layered = effective_template_with_provenance(rows, self.name)
        refs = list(effective_references(layered.value, source, layered.provenance))
        # Inherits: each parent template name in ``inherits = [...]`` is an
        # INHERITS edge (source composition, not a runtime need; FR17). The
        # framework's VMTemplateKind miss policy auto-declares "default"
        # when missing and errors on any other unknown name; framework
        # cycle detection catches inheritance loops. Per-template
        # field-merging stays in ``agentworks.vms.templates``.
        refs.extend(inherits_reference(parent, source) for parent in self.inherits)
        return refs

    def validate_config(self, context: FinalizeContext) -> None:
        """Validate the effective native integration activations for this resource."""
        from agentworks.capabilities.activations import validate_activations
        from agentworks.capabilities.harness_integration.kinds import HARNESS_INTEGRATION_ACTIVATIONS
        from agentworks.vms.templates import effective_template_with_provenance

        layered = effective_template_with_provenance({**context.rows_of("vm-template"), self.name: self}, self.name)
        validate_activations(
            layered.value.harness_integrations,
            field=HARNESS_INTEGRATION_ACTIVATIONS,
            facet="vm",
            source=("vm-template", self.name),
            provenance=layered.provenance,
            location=self.error_location,
        )
