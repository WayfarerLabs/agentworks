"""VM-domain node implementations (the orchestration-layer model).

Nodes are the runtime objects an orchestrator constructs and walks:
``Readiness`` plus graph identity (see ``orchestration/node.py``).
Domains implement their own nodes; this module holds the VM domain's,
each built by a factory that applies the reference-graph-to-node-graph
TRANSLATION RULE to real declared resources and DB rows, so a
command's graph is DERIVED, never hand-wired:

- a registry reference to a CAPABILITY with config at the reference
  site (the platform behind a ``vm-site``, the provider behind a
  ``git-credential``) means the referencing node CONSTRUCTS and HOLDS
  the instance: no node, no edge, and the holder's ``preflight`` /
  ``runup`` compose the instance's;
- ``secret``-kind references become ``secret_refs()`` entries (secrets
  are inputs the orchestrator resolves, never nodes);
- a live node's row fields become live edges: a VM row's ``site``
  field is an edge to the ``vm-site`` node;
- a PENDING node is constructed with its edges by the orchestrator,
  from the resolved templates and selections it planned with (names
  chosen up front, so identity is complete while still pending).

The held-instance composition here is the thin case: a one-line
per-kind fan-in (``git-credential`` and ``vm-site`` each hold exactly
one instance). Whether richer node kinds (an agent template over its
feature map) want a shared held-instances hook instead of per-kind
boilerplate is an explicit design decision deferred until they land.
"""

from __future__ import annotations

from contextlib import ExitStack, contextmanager
from typing import TYPE_CHECKING

from agentworks.db import DesiredRuntimeState, VMStatus
from agentworks.errors import StateError
from agentworks.execution import trust

if TYPE_CHECKING:
    from collections.abc import Iterator
    from contextlib import AbstractContextManager
    from pathlib import Path

    from agentworks.capabilities.base import RunContext, SecretReader
    from agentworks.capabilities.vm_platform import VMPlatform
    from agentworks.config import Config
    from agentworks.db import Database, VMRow
    from agentworks.debian import DebianRelease
    from agentworks.git_credentials.nodes import GitCredentialNode
    from agentworks.native_locks import LockRequest, NativeLockSet
    from agentworks.orchestration.node import Node
    from agentworks.resources.reference import ResourceReference
    from agentworks.resources.registry import Registry
    from agentworks.vms.templates import ResolvedVMTemplate


class VMSiteNode:
    """The ``vm-site`` consuming-resource node: holds the bound
    platform instance and composes its readiness. Built by
    :func:`vm_site_node`.
    """

    def __init__(
        self,
        name: str,
        platform: VMPlatform,
        secret_refs: tuple[ResourceReference, ...],
        registry: Registry,
    ) -> None:
        self._name = name
        self._platform = platform
        self._secret_refs = secret_refs
        self._registry = registry

    @property
    def key(self) -> str:
        return f"vm-site/{self._name}"

    @property
    def platform(self) -> VMPlatform:
        """The held platform instance. The live VM node reaches its
        power-state ops through this (the site HOLDS the platform; the
        VM's edge points at the site)."""
        return self._platform

    def deps(self) -> tuple[Node, ...]:
        return ()

    def secret_refs(self) -> tuple[str, ...]:
        return tuple(ref.name for ref in self._secret_refs)

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        # The platform's API credential, as declared. The preflight
        # sweep predicts resolvability over these; the site itself does
        # not, because how a secret gets a value is the operation's
        # concern and not the site's.
        return self._secret_refs

    def preflight(self, ctx: RunContext) -> None:
        # The site checks that its own declarations are INTACT (the
        # names its config named reach real registry rows), which is
        # registry consistency and legitimately its concern; then the
        # held instance's own world checks.
        from agentworks.orchestration.secrets import require_declared_refs

        require_declared_refs(self.key, self._secret_refs, self._registry)
        self._platform.preflight(ctx)

    def runup(self, ctx: RunContext) -> None:
        self._platform.runup(ctx)


class LiveVMNode:
    """A live VM, constructed from its DB row: a ``Node`` (its ``site``
    row field is its edge to the ``vm-site`` node) and the activation
    gate's ``GateTarget`` (the power-state ops the gate drives, exactly
    the semantics the now-retired imperative ``vms.manager.ensure_active``
    once carried, the migration's parity oracle). Built by
    :func:`live_vm_node`.

    An already-existing VM has no pre- or post-resolve readiness of its
    own, so both stages are no-ops; its participation is its identity,
    its edge, and its gate surface.
    """

    def __init__(
        self,
        db: Database,
        config: Config,
        registry: Registry,
        row: VMRow,
        site: VMSiteNode,
        *,
        held: NativeLockSet | None = None,
    ) -> None:
        self._db = db
        self._config = config
        self._registry = registry
        self._row = row
        self._site = site
        self._held = held
        self._observed: VMStatus | None = None

    @property
    def key(self) -> str:
        return f"vm/{self._row.name}"

    @property
    def row(self) -> VMRow:
        """The backing DB row (a live node's data is its row)."""
        return self._row

    @property
    def held(self) -> NativeLockSet | None:
        """The lock set this node's operation holds, which nested operations handed the node reuse."""
        return self._held

    @contextmanager
    def locked(self, request: LockRequest, *, prompts: bool = False) -> Iterator[NativeLockSet]:
        """Acquire ``request`` for the rest of the operation (step 6), once its prompts are done.

        The one rule: a command holding a live VM node takes its lock set
        through this. Until it leaves, the node's later admissions and
        starts, and the nested operations handed the node, reuse the held
        set instead of contending for it. A node that already holds a set
        (one built with ``held``, or inside an outer ``locked``) requires
        ``request`` of it and acquires nothing. ``prompts`` marks one of the
        acquisitions sanctioned to prompt while held.
        """
        from agentworks.native_locks import native_locks

        if self._held is not None:
            self._held.require(request, database_path=self._db.path)
            yield self._held
            return
        with native_locks(self._db.path, request, prompts=prompts) as held:
            self._held = held
            try:
                yield held
            finally:
                self._held = None

    @property
    def site(self) -> VMSiteNode:
        """The vm-site node this VM's row points at; dependents reach
        the held platform instance through it (the site HOLDS the
        platform, the VM's edge points at the site)."""
        return self._site

    def deps(self) -> tuple[Node, ...]:
        return (self._site,)

    def secret_refs(self) -> tuple[str, ...]:
        return ()

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        return ()

    def preflight(self, ctx: RunContext) -> None: ...

    def runup(self, ctx: RunContext) -> None: ...

    # -- GateTarget: the power-state surface the activation gate drives.
    # The gate's scoped reader is the ops' direct source: each op call
    # wraps ``gate_secrets`` in a RunContext, so the platform reads its
    # API token via ctx.secret (scoped delivery), never from held
    # state.

    def gate_secret_refs(self) -> tuple[str, ...]:
        # The observe/start credentials are the site's declared config
        # secrets (the platform API credential), already folded into
        # the site node's secret_refs by the translation rule.
        return self._site.secret_refs()

    def _gate_ops_ctx(self, gate_secrets: SecretReader) -> RunContext:
        """The op-start context for gate-driven power ops: the gate's
        scoped reader (its gate values, anything else refused) behind the
        standard ``ctx.secret`` surface."""
        from agentworks.capabilities.base import RunContext

        return RunContext(config=self._config, secrets=gate_secrets)

    def confirmed_active(self) -> bool:
        from agentworks.vms.manager import _is_tailscale_reachable

        row = self._row
        # A row that already records stopped intent skips the reachability
        # probe: pinging a stopped VM burns the probe's full timeout
        # just to reach the refusal (the backend answers directly).
        # Truthiness on the host, matching the oracle: an empty string
        # takes the slow path, never a probe of "".
        host = row.tailscale_host
        return bool(
            row.desired_runtime_state is not DesiredRuntimeState.STOPPED and host and _is_tailscale_reachable(host)
        )

    def observed_stopped(self, gate_secrets: SecretReader) -> bool:
        observed = self._site.platform.status(self.reload_row(), self._gate_ops_ctx(gate_secrets))
        self._observed = observed
        # RUNNING or UNKNOWN proceeds: a transient status failure must
        # not trigger a spurious start; the real op surfaces the error.
        # That degrade covers the BACKEND read only. A failure in the
        # credential layer beneath it does not reach here as UNKNOWN: a
        # platform with explicitly configured credentials (an azure site
        # on the service-principal arm) raises a typed error instead, and
        # deliberately so, since its identity layer cannot distinguish a
        # rejected credential from an unreachable one and reporting
        # UNKNOWN would hide a misconfiguration behind a plausible
        # answer. Same stance as that platform's fatal runup.
        return observed in (VMStatus.STOPPED, VMStatus.DEALLOCATED)

    def reload_row(self) -> VMRow:
        """Refuse a deleted or same-name replacement VM before runtime work."""
        current = self._db.get_vm(self._row.name)
        if current is None or current.vm_uuid != self._row.vm_uuid:
            raise StateError(
                "selected VM no longer exists or was replaced",
                entity_kind="vm",
                entity_name=self._row.name,
            )
        self._row = current
        return current

    @contextmanager
    def booting(self) -> Iterator[bool]:
        """Hold the vm exclusive for a boot: a brief lock of its own, or the held set's.

        Yields whether the lock is the brief one, taken just now, so a caller
        can re-observe what it saw unlocked. A held set that holds the vm only
        shared cannot boot it, since no lock upgrades: the VM went down after
        the command checked it, so the command refuses and the operator runs
        it again.
        """
        from agentworks.native_locks import LockMode, LockRequest, vm_entity

        vm = vm_entity(self._row.name)
        brief = self._held is None
        if self._held is not None and not self._held.covers(vm, LockMode.EXCLUSIVE):
            raise StateError(
                f"VM '{self._row.name}' stopped after this command checked it",
                entity_kind="vm",
                entity_name=self._row.name,
                hint="Run the command again.",
            )
        with self.locked(LockRequest(exclusive=(vm,))):
            yield brief

    def auto_start(self, gate_secrets: SecretReader) -> None:
        """Start the VM under its exclusive lock (:meth:`booting`), re-reading its row and status there."""
        with self.booting():
            self._start_under_lock(gate_secrets)

    def _start_under_lock(self, gate_secrets: SecretReader) -> None:
        from agentworks import output
        from agentworks.vms.manager import _await_tailnet

        row = self.reload_row()
        if row.desired_runtime_state is DesiredRuntimeState.STOPPED:
            raise StateError(
                f"VM '{row.name}' has stopped intent so it will not be auto-started",
                entity_kind="vm",
                entity_name=row.name,
                hint=f"start it with: agw vm start {row.name}",
            )
        # The commands that open this gate refuse a VM with no host-key record
        # earlier, through require_vm_ssh_boundary, before any secret resolves.
        # This is the last check ahead of the start for a gate opened without
        # that precondition, and persisted trust may have changed since the
        # command's preflight: the start is the first thing that spends
        # anything, and with no record the wait after it could only fail.
        trust.require_record(row.name)
        platform = self._site.platform
        ctx = self._gate_ops_ctx(gate_secrets)
        observed = platform.status(row, ctx)
        self._observed = observed
        # Another completed activation may have won the admission race.
        # An indeterminate provider observation never authorizes power-on.
        if observed not in (VMStatus.STOPPED, VMStatus.DEALLOCATED):
            return
        output.info(f"VM '{row.name}' is {observed.value}. Starting...")
        platform.start(row, ctx)
        self._db.record_vm_started(row.name)
        # A VM that does not answer fails with VMNotAnswering, whose hint starts from 'tailscale ping'.
        with platform.vm_active(row, config=self._config):
            _await_tailnet(self._db, self._config, row, already_running=False)

    @contextmanager
    def hold_active(self) -> Iterator[None]:
        """Admit the keepalive hold under the vm shared, then release the admission lock.

        The admission is brief, as an access command's whole lock is: the
        body runs under the hold (a keepalive, not a lock), so only a
        VM-wide operation, which holds the vm exclusive, refuses it. A node
        whose operation already holds a set admits under that.
        """
        from agentworks.native_locks import LockRequest, vm_entity

        admission = LockRequest(shared=(vm_entity(self._row.name),))
        with ExitStack() as holds:
            with self.locked(admission):
                row = self.reload_row()
                if row.desired_runtime_state is not DesiredRuntimeState.STOPPED:
                    holds.enter_context(self._site.platform.vm_active(row, config=self._config))
            yield


class VMTemplateNode:
    """The resolved ``vm-template`` node: the template's graph identity
    and its declared Tailscale auth key. Built by
    :func:`vm_template_node`.

    Holds no registry. It used to, solely so its ``preflight`` could
    predict the auth key's resolvability over that key's declaration;
    with prediction moved to the operation's preflight sweep, the node
    declares the reference and nothing reads a registry through it.
    """

    def __init__(self, tmpl: ResolvedVMTemplate) -> None:
        self._tmpl = tmpl

    @property
    def key(self) -> str:
        return f"vm-template/{self._tmpl.name}"

    @property
    def tmpl(self) -> ResolvedVMTemplate:
        """The resolved template, for the orchestrator's domain ops
        (hardware values, the init recipe)."""
        return self._tmpl

    def deps(self) -> tuple[Node, ...]:
        return ()

    def secret_refs(self) -> tuple[str, ...]:
        # ONLY the Tailscale auth key: provisioning is hermetic. The
        # template's env-block secret references are runtime inputs,
        # resolved at their own use sites (shell / session composition
        # roots), never in a provisioning command's boundary pass.
        return (self._tmpl.tailscale_auth_key,)

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        """The Tailscale auth key, as the reference the vm-template kind
        itself publishes (:func:`~agentworks.vms.template
        .tailscale_secret_reference`, single-sourced with what
        ``dependencies`` emits at finalize).

        The preflight sweep predicts resolvability over this; the node
        does not, on the same rule the vm-site and git-credential nodes
        follow. The key is still the TEMPLATE's responsibility rather
        than the site's, and it still stays out of a reinit's boundary
        (that command's graph deliberately excludes this node); what
        moved is only who reports whether a declared name has an attemptable source.
        Conditionality is unchanged either way, because it was never
        expressed in the check: the node either participates in the
        command's graph or it does not.
        """
        from agentworks.vms.template import tailscale_secret_reference

        return (tailscale_secret_reference(self._tmpl.tailscale_auth_key, self._tmpl.name),)

    def preflight(self, ctx: RunContext) -> None:
        """No-op. The template's one readiness concern was its auth key's
        resolvability, which is now the preflight sweep's
        (:meth:`config_secret_refs` is what it predicts over).

        Deliberately no intactness check either, unlike the vm-site and
        git-credential nodes: those verify their declared names reach
        real registry rows, but the auth key rides
        ``secret_declarations``'s lookup-or-synthesize fallback on
        purpose, so a well-known name with no manifest reference still
        gets a synthesized declaration and a callable source chain.
        Requiring a row here would retire that fallback as a side effect.
        """

    def runup(self, ctx: RunContext) -> None: ...


class PendingVMNode:
    """The VM a create command will make: the first creatable node.

    Constructed up front with its name and its edges (the template,
    the chosen site, the admin template's git credentials), so its
    identity is complete while it is still pending; the orchestrator
    flips it through ``RealizationLog.mark_realized`` once its row
    exists, and ``teardown`` is today's rollback body (delete the row)
    relocated onto the node. The row, and the host-key store file
    create resets for the name right after it, are the only artifacts
    this node unwinds: a provisioning failure means nothing usable was created
    remotely (or the remote was unreachable), today's stance, and
    initialization failures are deliberately NOT unwound (the VM
    exists and is debuggable; reinit retries).
    """

    def __init__(
        self,
        db: Database,
        name: str,
        debian_release: DebianRelease,
        hostname: str,
        template: VMTemplateNode,
        site: VMSiteNode,
        credentials: tuple[GitCredentialNode, ...],
    ) -> None:
        self._db = db
        self._name = name
        self._debian_release = debian_release
        self._hostname = hostname
        self._template = template
        self._site = site
        self._credentials = credentials
        self._realized = False

    @property
    def key(self) -> str:
        return f"vm/{self._name}"

    def deps(self) -> tuple[Node, ...]:
        return (self._template, self._site, *self._credentials)

    def secret_refs(self) -> tuple[str, ...]:
        return ()

    def config_secret_refs(self) -> tuple[ResourceReference, ...]:
        return ()

    def preflight(self, ctx: RunContext) -> None:
        self._site.platform.validate_create_release(self._debian_release)
        self._site.platform.validate_create_hostname(self._hostname)

    def runup(self, ctx: RunContext) -> None: ...

    @property
    def realized(self) -> bool:
        return self._realized

    def mark_realized(self) -> None:
        if self._realized:
            raise StateError(
                f"{self.key} was already marked realized; the pending-to-realized flip is one-way and once."
            )
        self._realized = True

    def teardown(self) -> None:
        try:
            self._db.delete_vm(self._name)
        except Exception as exc:
            # The teardown contract: a raised error names the artifact
            # left standing (the unwind warning surfaces it verbatim).
            raise StateError(
                f"the DB record for VM '{self._name}' could not be deleted and is left standing: {exc}",
                entity_kind="vm",
                entity_name=self._name,
            ) from exc
        # The store file goes with the row, as at delete. Create reset it
        # for this name (``trust.begin_enrollment``), so it holds nothing
        # that predates this create, and a store error names the file.
        trust.remove(self._name)


# -- Factories: the translation rule applied to real declared resources ----


def vm_site_node(registry: Registry, name: str) -> VMSiteNode:
    """Build the ``vm-site/<name>`` node from its DECLARED resource:
    the platform capability reference becomes the held bound instance
    (via ``resolve_site``, the not-ready-site chokepoint), and the
    config-implied ``secret`` references become the node's
    ``secret_refs``.
    """
    from agentworks.vms.sites import resolve_site

    platform = resolve_site(name, registry)
    # Read the site's config-implied secret edges off the retained graph (the
    # single access path, R11) rather than re-walking the decl's dependencies.
    # ``resolve_site`` already raises the stranded-site error on an unknown name.
    secret_refs = tuple(ref for ref in registry.graph.edges_of("vm-site", name) if ref.kind == "secret")
    return VMSiteNode(name, platform, secret_refs, registry)


def live_vm_node(
    db: Database,
    config: Config,
    registry: Registry,
    row: VMRow,
    *,
    site_nodes: dict[str, VMSiteNode] | None = None,
    held: NativeLockSet | None = None,
) -> LiveVMNode:
    """Build the ``vm/<name>`` node from its DB row. The row's ``site``
    field translates to the live edge (row fields become edges): the
    factory constructs the ``vm-site`` node the edge points at, so the
    caller wires nothing by hand.

    One-object-per-key: a command whose graph reaches the same site
    from several places must share ONE site-node object (the walk
    enforces this loudly). ``site_nodes`` is that sharing mechanism,
    the cross-node memo: a multi-VM command passes one dict across its
    ``live_vm_node`` calls and each site node is built on first
    encounter and reused after, which also shares the held platform
    instance per site (the by-site dedup the imperative batch bind
    performed). ``None`` builds a fresh site node, the single-VM
    composition's shape.
    """
    if site_nodes is None:
        site = vm_site_node(registry, row.site)
    else:
        memoized = site_nodes.get(row.site)
        if memoized is None:
            memoized = vm_site_node(registry, row.site)
            site_nodes[row.site] = memoized
        site = memoized
    return LiveVMNode(db, config, registry, row, site, held=held)


def vm_template_node(tmpl: ResolvedVMTemplate) -> VMTemplateNode:
    """Build the ``vm-template/<name>`` node from the RESOLVED template
    (inheritance already applied; the resolved object is the backing
    data, the way a row backs a live node)."""
    return VMTemplateNode(tmpl)


def pending_vm_node(
    db: Database,
    name: str,
    debian_release: DebianRelease,
    hostname: str,
    template: VMTemplateNode,
    site: VMSiteNode,
    credentials: tuple[GitCredentialNode, ...],
) -> PendingVMNode:
    """Build the pending ``vm/<name>`` node with its edges attached:
    the orchestrator hands in the nodes for the resources it planned
    with (the resolved template, the chosen site, the admin template's
    declared credentials), and every edge holder shares those same
    objects (one object per node)."""
    return PendingVMNode(db, name, debian_release, hostname, template, site, credentials)


def lock_through(node: LiveVMNode | None, database_path: Path, request: LockRequest) -> AbstractContextManager[object]:
    """Take ``request`` through ``node`` (:meth:`LiveVMNode.locked`), or directly when there is no node.

    A command whose VM has no node (its site could not be bound, or its row
    is gone) still locks; with a node, nested operations handed it reuse the set.
    """
    from agentworks.native_locks import native_locks

    return native_locks(database_path, request) if node is None else node.locked(request)
