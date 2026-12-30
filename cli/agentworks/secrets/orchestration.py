"""Env-chain secret collection for the boundary resolve.

A command resolves all the secrets its plan needs in one boundary pass
per composition root, before any state mutation. This module supplies
the env-chain half of that union: ``SecretTarget`` describes a
workload's merged per-scope env dicts, ``compute_needed_secrets`` walks
them for secret references, and the orchestrated composition roots
register the result on the operation's boundary resolver
(``Resolver.register_targets``) so runtime env secrets join the same
pass as the graph's config and token secrets. ``resolve_for_command``
is the standalone form (collect and resolve in one call) for callers
outside an orchestrated root; the returned values dict travels down to
every ``compose_env`` site, so nothing re-prompts by construction (no
cache exists to hit or miss).

Usage at a manager entry point:

    from agentworks.secrets.orchestration import SecretTarget, resolve_for_command
    from agentworks.secrets.policy import TtyInteractionPolicy

    targets = [
        SecretTarget(
            vm=vm_template.env,
            workspace=workspace_template.env,
            admin=admin_template(registry).env,  # admin mode: only admin scope
            session=session_template.env,
            emitted=emitted_env(db, vm=vm.name, workspace=workspace.name, agent=None),
        ),
    ]
    values = resolve_for_command(
        targets,
        config,
        registry,
        interaction=TtyInteractionPolicy.REFUSE,
    )  # raises on non-interactive miss
    # ... thread `values` down to every compose_env(values=...) site.

The orchestrator is generic: it doesn't know about VMs, workspaces, or
agents. It just walks env dicts.

Plaintext interpolation leaves secret-reference names unchanged, so the secret
union depends only on the winning entries' secret arms: those of the authored
winners, and of the entries features emitted that win over them.

**Non-interactive errors:** ``resolve_for_command`` raises
``SecretUnavailableError`` if the active sources cannot satisfy a
secret (e.g. ``--non-interactive`` + no ``AW_SECRET_<NAME>`` set). The
error carries a per-secret hint listing the sources tried. Manager-
layer callers may catch and re-raise with command-level context
(``entity_kind`` / ``entity_name``) if useful, but the default error
shape is already operator-actionable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks.env.merge import EmittedEnv, effective_env, emitted_winners
from agentworks.errors import StateConflictError, StateError
from agentworks.secrets.policy import TtyInteractionPolicy, require_exact_tty_interaction_policy

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from agentworks.config import Config
    from agentworks.env.entry import EnvEntry
    from agentworks.resources.registry import Registry
    from agentworks.secrets.base import HandedOnSecretDecl, SecretDecl


@dataclass(frozen=True)
class SecretTarget:
    """One shell-open site whose env chain may reference secrets.

    Fields mirror ``effective_env``: callers pass the per-scope env dicts
    they would have passed to ``effective_env`` for actual execution.
    Admin and agent are mutually exclusive (the merge layer raises
    ``ValueError`` if both are set).

    Targets do not carry DB rows. Callers read each scope's env first (a
    launch through :func:`agentworks.env.applied.applied_scopes`) and
    construct targets from the resulting env dicts, which keeps the
    orchestrator decoupled from DB and template-resolution code and makes
    unit tests trivially construct fake targets.

    ``emitted`` holds what features emitted at the same scopes, beside the
    authored tables and never in them. It counts only toward the secrets
    the target needs. Declaration hashes and placeholder validation read
    the authored tables, so a target built for those passes an empty one. It
    is required so that no site which collects secrets can forget it.

    Equality: ``label`` is excluded. Two targets with the same env
    dicts but different labels compare equal. Hashing is not supported:
    the dataclass is frozen but the env fields are mutable dicts, so
    ``hash(target)`` raises ``TypeError``. Callers that need to
    dedupe targets must do it by env content, not via ``set``.
    """

    vm: dict[str, EnvEntry]
    workspace: dict[str, EnvEntry] | None = None
    admin: dict[str, EnvEntry] | None = None
    agent: dict[str, EnvEntry] | None = None
    session: dict[str, EnvEntry] | None = None
    emitted: EmittedEnv = field(kw_only=True)
    label: str | None = field(default=None, compare=False)
    """Optional human-readable label for diagnostics. Not part of
    equality, hashing, or identity."""

    def effective_env(self) -> dict[str, EnvEntry]:
        """Return authored winners after scope and managed-identity precedence.

        A present workspace or session scope, including an empty map, denotes
        the corresponding invocation context. Its managed identity keys cannot
        contribute authored plaintext or secret references.
        """
        from agentworks.env.identity import SESSION_IDENTITY_KEYS, WORKSPACE_IDENTITY_KEYS

        identity_keys = set[str]()
        if self.workspace is not None:
            identity_keys.update(WORKSPACE_IDENTITY_KEYS)
        if self.session is not None:
            identity_keys.update(SESSION_IDENTITY_KEYS)
        return effective_env(
            vm=self.vm,
            workspace=self.workspace,
            admin=self.admin,
            agent=self.agent,
            session=self.session,
            identity_keys=identity_keys,
        )

    def authored_secrets(self) -> dict[str, str]:
        """The secret each authored winner references, by env var name.

        An emitted entry that shadows an authored winner does not remove its
        secret: that emission may be gone by the time env is composed.
        """
        return {key: entry.secret for key, entry in self.effective_env().items() if entry.secret is not None}

    def emitted_secrets(self) -> tuple[HandedOnSecretDecl, ...]:
        """The secret each emitted entry that wins names: the winners ``compose_env`` uses.

        Each as the declaration to use when no configuration declares the secret.
        """
        from agentworks.secrets.base import HandedOnSecretDecl

        winners = emitted_winners(
            self.emitted,
            vm=self.vm,
            workspace=self.workspace,
            user=self.admin if self.agent is None else self.agent,
            session=self.session,
        )
        return tuple(
            HandedOnSecretDecl.for_entry(entry.secret, env_var=key, owner=self.emitted.owners[scope])
            for key, (scope, entry) in winners.items()
            if not isinstance(entry, str)
        )

    def validate_context(self, values: Mapping[str, str]) -> None:
        """Check authored winning plaintext before the operation resolves secrets."""
        from agentworks.env.render import render_plaintext

        render_plaintext(
            self.effective_env(),
            values,
            field=f"{self.label}.env" if self.label else "env",
        )


def require_targets_resolved(
    targets: Sequence[SecretTarget],
    values: Mapping[str, str],
    *,
    entity_kind: str,
    entity_name: str,
    message: str,
) -> None:
    """Refuse, with ``message``, targets whose env references a secret missing from ``values``.

    A command that resolves its secrets before taking its lock set and
    composes its environments under it builds its targets again under the
    set, from the rows the composition reads, and calls this before its
    first change.
    A template or overlay rebound in between, or a feature setup record
    rewritten, may reference a secret no prompt asked for, which composing
    would otherwise meet only after the change began. A rebinding that needs
    no new secret passes. It reads only ``values`` and never prompts.
    """
    for target in targets:
        needed = (*target.authored_secrets().values(), *(decl.name for decl in target.emitted_secrets()))
        if any(name not in values for name in needed):
            raise StateConflictError(
                message, entity_kind=entity_kind, entity_name=entity_name, hint="Run the command again."
            )


def compute_needed_secrets(
    targets: Sequence[SecretTarget],
    registry: Registry,
    *,
    allow_transient_auto_declare: bool = False,
) -> list[SecretDecl]:
    """Union of ``SecretDecl``s referenced across the candidate target set.

    For each target, merges the per-scope env dicts via ``effective_env``
    (preserving the scope precedence ladder
    ``session > (agent | admin) > workspace > vm``), collects the declared
    secrets those merged env dicts reference, and unions the results
    across all targets. The secrets named by the emitted entries that win
    follow each target's authored ones.

    The result preserves first-encounter order across targets, for
    deterministic prompting order. Referenced names are
    looked up against the registry's ``secret`` rows, which, after
    finalize, cover operator-declared AND auto-declared secrets, so
    every name a published template's env references has a decl here.
    A miss therefore means a reference that failed to auto-declare (a
    publisher/finalize bug, or a hand-built registry that skipped it)
    and raises loudly: silently dropping the name would surface later
    as a mysterious "secret didn't resolve" far from the cause.
    ``allow_transient_auto_declare`` accepts such a name instead. An emitted
    name is always accepted: it comes from a stored record, and the
    configuration that declared the secret may since have dropped it. Its
    declaration then says which owner's feature handed the name on.
    """
    from agentworks.resources.access import secret_decls

    decls = secret_decls(registry)
    seen: set[str] = set()
    out: list[SecretDecl] = []
    for target in targets:
        for key, name in target.authored_secrets().items():
            if name in seen:
                continue
            decl = decls.get(name)
            if decl is None:
                if not allow_transient_auto_declare:
                    # StateError, not ConfigError: the message is right that
                    # this is never an operator's config mistake (referenced
                    # secrets auto-declare at finalize), so it must not wear
                    # the operator-config error kind.
                    raise StateError(
                        f"env var {key!r} ({target.label}) references secret "
                        f"{name!r}, which has no declaration in the registry. "
                        f"Referenced secrets auto-declare at finalize, so this "
                        f"is a registry-construction bug, not an operator error.",
                    )
                decl = _transient_auto_declared_secret(name)
            seen.add(name)
            out.append(decl)
        for handed_on in target.emitted_secrets():
            if handed_on.name not in seen:
                seen.add(handed_on.name)
                out.append(decls.get(handed_on.name) or handed_on)
    return out


def _transient_auto_declared_secret(name: str) -> SecretDecl:
    """Create an operation-local secret declaration under the kind's miss policy."""
    from agentworks.resources.kind import KIND_REGISTRY
    from agentworks.secrets.base import SecretDecl
    from agentworks.secrets.kinds import SECRET_KIND_NAME

    handler = KIND_REGISTRY[SECRET_KIND_NAME]
    allowed = handler.auto_declare_names
    if handler.miss_policy != "auto-declare" or (allowed is not None and name not in allowed):
        raise StateError(f"secret {name!r} is not eligible for transient auto-declaration")
    return SecretDecl(name=name, description="")


def resolve_for_command(
    targets: Sequence[SecretTarget],
    config: Config,
    registry: Registry,
    *,
    allow_transient_auto_declare: bool = False,
    interaction: TtyInteractionPolicy,
) -> dict[str, str]:
    """Resolve every secret referenced by the candidate targets: THE
    command's one resolve call.

    Computes the union of needed ``SecretDecl``s via
    ``compute_needed_secrets`` and runs the resolve loop over the active
    sources once. The returned ``{secret_name: value}`` mapping is the
    ONLY channel; there is no cache. The command threads the values
    down to its ``compose_env`` sites (the same scope-dict discipline
    that keeps the eager-resolve set and the render set from drifting);
    "prompt-once" holds by construction because this is called once per
    command. Empty target union returns ``{}`` without consulting any
    source.

    In non-interactive mode, missing secrets surface as
    ``SecretUnavailableError`` with a per-secret breakdown of which
    sources were tried. The error is raised before any state mutation
    so the operator can recover (set ``AW_SECRET_<NAME>``, add a
    ``backend_mappings`` entry, narrow the static filter, etc.) and
    re-run.

    Call this once at the head of any manager entry point that opens
    new shells. Pure inspection commands (``session attach``,
    ``session list``, ``console attach``, ``vm list``, etc.) MUST NOT
    call it: they inherit the env captured at shell-create time and
    consume no secrets.
    """
    require_exact_tty_interaction_policy(interaction)
    decls = compute_needed_secrets(
        targets,
        registry,
        allow_transient_auto_declare=allow_transient_auto_declare,
    )
    if not decls:
        return {}
    import sys

    from agentworks.capabilities.secret_backend import TtyInteractionAccess
    from agentworks.secrets.policy import tty_interaction_access
    from agentworks.secrets.resolve import OutputInteractionBroker, active_sources, resolve_batch

    tty_access = tty_interaction_access(interaction, terminal_input_usable=sys.stdin.isatty())
    broker = OutputInteractionBroker(decls) if tty_access is TtyInteractionAccess.AVAILABLE else None
    batch = resolve_batch(
        decls,
        active_sources(config, registry),
        tty_access=tty_access,
        interaction_broker=broker,
    )
    return batch.complete_or_raise()
