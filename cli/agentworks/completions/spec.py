"""Build a completion spec from Typer's command tree and type descriptors."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Protocol

import typer
from typer.core import TyperArgument, TyperGroup, TyperOption

COMPLETION_PROBE_OPTION = "--completion-probe"

# Database-backed generated completers and the exact command path each runs.
# This immutable inventory is the single source for shell parity checks and
# the deliberately conservative pre-0.14 marker-free allow-list. Registry-backed
# resource and secret callbacks use the bounded read-only opener inside their
# commands, so they need no hidden probe marker and are intentionally absent.
DATABASE_BACKED_DYNAMIC_COMPLETIONS: tuple[tuple[str, tuple[str, str]], ...] = (
    ("vms", ("vm", "list")),
    ("scp_vms", ("vm", "list")),
    ("scp_agents", ("agent", "list")),
    ("workspaces", ("workspace", "list")),
    ("sessions", ("session", "list")),
    ("agents", ("agent", "list")),
    ("consoles", ("console", "list")),
)
RESOURCE_LIST_DYNAMIC_COMPLETIONS: tuple[str, ...] = (
    "sites",
    "ws_templates",
    "git_credentials",
    "session_templates",
    "vm_templates",
    "agent_templates",
    "admin_templates",
    "harness_integrations",
    "resource_refs",
)
DATABASE_BACKED_DYNAMIC_COMPLETERS = frozenset(completer for completer, _path in DATABASE_BACKED_DYNAMIC_COMPLETIONS)
DATABASE_BACKED_COMPLETION_PATHS = frozenset(path for _completer, path in DATABASE_BACKED_DYNAMIC_COMPLETIONS)

_LEGACY_VALUE_OPTIONS: dict[tuple[str, str], frozenset[str]] = {
    path: frozenset() for path in DATABASE_BACKED_COMPLETION_PATHS
}
_LEGACY_VALUE_OPTIONS.update(
    {
        ("workspace", "list"): frozenset({"--vm"}),
        ("session", "list"): frozenset({"--workspace", "--vm", "--agent"}),
        ("agent", "list"): frozenset({"--vm"}),
        ("console", "list"): frozenset({"--vm", "--workspace", "--agent"}),
    }
)

_LEGACY_FLAG_OPTIONS: dict[tuple[str, str], frozenset[str]] = {
    path: frozenset() for path in DATABASE_BACKED_COMPLETION_PATHS
}
_LEGACY_FLAG_OPTIONS.update(
    {
        ("session", "list"): frozenset({"--admin"}),
    }
)


# The marker-free callbacks generated scripts make into Registry-backed and
# static listings, with the value options any of them passes. Their commands
# open state read-only on their own, so they carry no probe marker.
_MARKER_FREE_CALLBACK_VALUE_OPTIONS: dict[tuple[str, str], frozenset[str]] = {
    ("resource", "list"): frozenset({"--kind"}),
    ("resource", "kinds"): frozenset(),
    ("secret", "list"): frozenset(),
}
_GUIDE_TOPICS_CALLBACK = ["guide", "list"]


def is_legacy_database_completion(argv: list[str]) -> bool:
    """Recognize only the exact marker-free names-only calls we shipped."""
    if len(argv) < 3:
        return False
    path = (argv[0], argv[1])
    if path not in DATABASE_BACKED_COMPLETION_PATHS:
        return False
    return _is_names_only_shape(argv[2:], _LEGACY_VALUE_OPTIONS[path], _LEGACY_FLAG_OPTIONS[path])


def is_marker_free_completion_callback(argv: list[str]) -> bool:
    """Whether ``argv`` is exactly a Registry-backed or static callback a generated script makes.

    These carry no probe marker: a names-only listing of resource refs,
    resource kinds or secrets, or the guide topic listing. Each is an
    ordinary local read an operator can also run, and none consumes the
    network-latency allowance, so the CLI skips that validation for these
    exact shapes however they are invoked. The validation itself stays at
    entry so an invalid value fails before any work, a rekey's spent auth
    key included (``completions/README.md``). Pre-0.14 database-backed calls are
    :func:`is_legacy_database_completion`'s, with their own stream check.
    """
    if argv == _GUIDE_TOPICS_CALLBACK:
        return True
    if len(argv) < 3:
        return False
    path = (argv[0], argv[1])
    value_options = _MARKER_FREE_CALLBACK_VALUE_OPTIONS.get(path)
    return value_options is not None and _is_names_only_shape(argv[2:], value_options, frozenset())


def _is_names_only_shape(tokens: list[str], value_options: frozenset[str], flag_options: frozenset[str]) -> bool:
    """One ``--names-only`` and nothing but the listed options, each value option with its value."""
    if tokens.count("--names-only") != 1 or "--output" in tokens:
        return False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if token == "--names-only" or token in flag_options:
            index += 1
            continue
        option, separator, value = token.partition("=")
        if separator and option in value_options and value:
            index += 1
            continue
        if token in value_options and index + 1 < len(tokens) and not tokens[index + 1].startswith("-"):
            index += 2
            continue
        return False
    return True


class _Command(Protocol):
    name: str | None
    help: str | None
    hidden: bool
    params: list[Any]


# -- Data model ------------------------------------------------------------


@dataclass
class ParamSpec:
    """Specification for a single CLI parameter."""

    name: str
    opts: list[str]
    help: str
    is_flag: bool
    is_argument: bool
    multiple: bool
    required: bool
    choices: list[str] | None = None
    suggestions: list[str] | None = None
    dynamic_completer: str | None = None


@dataclass
class CommandSpec:
    """Specification for a CLI command or group."""

    name: str
    help: str
    params: list[ParamSpec] = field(default_factory=list)
    subcommands: dict[str, CommandSpec] = field(default_factory=dict)


# -- Dynamic completions (the only hand-maintained piece) ------------------

# Maps (dotted_command_path, param_name) to a completer identifier.
# Completer identifiers are abstract labels that each shell generator
# knows how to render into shell-specific completion functions.
#
# The completer identifiers and their corresponding CLI commands:
#   "vms"             -> agw vm list --names-only
#   "sites"           -> agw resource list --kind vm-site --names-only
#                        (kind/name per line; the completer slices the
#                        vm-site/ prefix off shell-side like
#                        resource_names does)
#   "workspaces"      -> agw workspace list --names-only
#   "ws_templates"    -> agw resource list --kind workspace-template --names-only
#   "git_credentials" -> agw resource list --kind git-credential --names-only
#   "sessions"        -> agw session list --names-only
#   "session_templates" -> agw resource list --kind session-template --names-only
#   "agents"          -> agw agent list --names-only
#   "vm_templates"    -> agw resource list --kind vm-template --names-only
#   "agent_templates" -> agw resource list --kind agent-template --names-only
#   "admin_templates" -> agw resource list --kind admin-template --names-only
#   "consoles"        -> agw console list --names-only
#   "secrets"         -> agw secret list --names-only
#                        (sources from the Resource Registry so
#                        auto-declared names like tailscale-auth-key
#                        complete the same as operator-declared ones)
#   "resource_kinds"  -> agw resource kinds --names-only
#                        (one kind per line, straight from KIND_REGISTRY;
#                        no config or registry build, so this completer
#                        works even with a broken config)
#   "resource_refs"   -> agw resource list --names-only
#                        (kind/name per line, verbatim -- the candidate
#                        IS a KIND/NAME token)
#   "guide_topics"    -> agw guide list
#   "files"           -> native shell filesystem completion
#
# The template + git_credentials completers source from the Resource
# Registry (via `agw resource list --kind X --names-only`) rather than
# regex-scraping `[X.*]` sections out of config.toml. The old sed-based
# approach had a subtle bug: the regex `\[X\.([^]]*)\]` greedy-matched
# sub-section headers too, so `[vm_templates.default.env]` emitted
# `default.env` as a bogus completion candidate. Registry-sourced
# completion also picks up the framework's always-materialized defaults
# and auto-declared entries the raw config text doesn't have.
#
# No completer needs `sort -u` on the shell side. The per-kind Registry
# queries are already unique because the Registry stores one row per
# `(kind, name)` and the CLI's `--names-only` walks in insertion order;
# `resource_kinds` reads `agw resource kinds --names-only` (one kind per
# line, already sorted and unique).
# `/` is the parse-safe separator for the kind/name stream: it cannot
# appear in resource names (enforced at Registry.add), while `:` can.
#
# The ``--names-only`` flag is the explicit completion contract:
# every list command that backs a completer emits one name per line
# when the flag is passed, in the same order as its table rows.
# See ``.claude/rules/cli-conventions.md`` for the broader convention.
# ``agw resource list`` is the deliberate cross-kind divergence: it
# emits ``kind/name`` per line (the prefix is load-bearing -- two kinds
# can publish resources with the same name), and the completers slice
# the prefix off shell-side. The convention's "one name per line"
# spirit is preserved (one line per resource, no header or formatting).

DYNAMIC_COMPLETIONS: dict[tuple[str, str], str] = {
    ("database.restore", "backup_path"): "files",
    ("guide.show", "topic"): "guide_topics",
    ("vm.set-desired-state", "name"): "vms",
    ("vm.reconcile", "name"): "vms",
    ("vm.start", "name"): "vms",
    ("vm.stop", "name"): "vms",
    ("vm.delete", "name"): "vms",
    ("vm.rekey", "name"): "vms",
    ("vm.rekey", "secret"): "secrets",
    ("vm.recover", "name"): "vms",
    ("vm.backup", "name"): "vms",
    ("vm.confirm-release", "name"): "vms",
    ("vm.describe", "name"): "vms",
    ("vm.verify-connection", "name"): "vms",
    ("vm.import-host-keys", "names"): "vms",
    ("vm.import-host-keys", "known_hosts"): "files",
    ("vm.reinit", "name"): "vms",
    ("vm.reinit", "admin_template"): "admin_templates",
    ("vm.scp", "source"): "scp_vms",
    ("vm.scp", "destination"): "scp_vms",
    ("vm.scp", "workspace"): "workspaces",
    ("vm.exec", "name"): "vms",
    ("vm.exec", "workspace"): "workspaces",
    ("vm.shell", "name"): "vms",
    ("vm.shell", "workspace"): "workspaces",
    ("vm.port-forward", "name"): "vms",
    ("vm.create", "template"): "vm_templates",
    ("vm.create", "admin_template"): "admin_templates",
    ("vm.create", "site"): "sites",
    ("workspace.copy", "source"): "workspaces",
    ("workspace.copy", "vm"): "vms",
    ("workspace.describe", "name"): "workspaces",
    ("workspace.rehome", "name"): "workspaces",
    ("workspace.repair", "name"): "workspaces",
    ("workspace.delete", "name"): "workspaces",
    ("workspace.create", "vm"): "vms",
    ("workspace.create", "template"): "ws_templates",
    ("workspace.list", "vm"): "vms",
    ("vm.logs", "name"): "vms",
    ("agent.create", "vm"): "vms",
    ("agent.create", "template"): "agent_templates",
    ("agent.describe", "name"): "agents",
    ("agent.reinit", "names"): "agents",
    ("agent.reinit", "vm"): "vms",
    ("agent.reinit", "template"): "agent_templates",
    ("agent.reinit", "inherits_from_template"): "agent_templates",
    ("agent.reinit", "update_template"): "agent_templates",
    ("agent.grant-workspaces", "name"): "agents",
    ("agent.grant-workspaces", "workspaces"): "workspaces",
    ("agent.revoke-workspaces", "name"): "agents",
    ("agent.revoke-workspaces", "workspaces"): "workspaces",
    ("agent.scp", "source"): "scp_agents",
    ("agent.scp", "destination"): "scp_agents",
    ("agent.scp", "workspace"): "workspaces",
    ("agent.exec", "name"): "agents",
    ("agent.exec", "workspace"): "workspaces",
    ("agent.shell", "name"): "agents",
    ("agent.shell", "workspace"): "workspaces",
    ("agent.delete", "name"): "agents",
    ("agent.list", "vm"): "vms",
    # Session commands
    ("session.create", "agent"): "agents",
    ("session.create", "workspace"): "workspaces",
    ("session.create", "template"): "session_templates",
    ("session.create", "workspace_template"): "ws_templates",
    ("session.create", "agent_template"): "agent_templates",
    ("session.create", "vm"): "vms",
    ("session.describe", "name"): "sessions",
    ("session.list", "workspace"): "workspaces",
    ("session.list", "vm"): "vms",
    ("session.list", "agent"): "agents",
    ("session.list", "harness_integration"): "harness_integrations",
    ("session.stop", "names"): "sessions",
    ("session.stop", "vm"): "vms",
    ("session.stop", "workspace"): "workspaces",
    ("session.stop", "agent"): "agents",
    ("session.stop", "harness_integration"): "harness_integrations",
    ("session.stop", "console"): "consoles",
    ("session.set-desired-state", "name"): "sessions",
    ("session.reconcile", "name"): "sessions",
    ("session.reconcile", "vm"): "vms",
    ("session.reconcile", "workspace"): "workspaces",
    ("session.reconcile", "agent"): "agents",
    ("session.reconcile", "harness_integration"): "harness_integrations",
    ("session.reconcile", "console"): "consoles",
    ("session.start", "names"): "sessions",
    ("session.start", "vm"): "vms",
    ("session.start", "workspace"): "workspaces",
    ("session.start", "agent"): "agents",
    ("session.start", "harness_integration"): "harness_integrations",
    ("session.start", "console"): "consoles",
    ("session.restart", "names"): "sessions",
    ("session.restart", "vm"): "vms",
    ("session.restart", "workspace"): "workspaces",
    ("session.restart", "agent"): "agents",
    ("session.restart", "harness_integration"): "harness_integrations",
    ("session.restart", "console"): "consoles",
    ("session.attach", "name"): "sessions",
    ("session.delete", "name"): "sessions",
    ("session.logs", "name"): "sessions",
    # Env inspection
    ("artifact.show", "integration"): "harness_integrations",
    ("artifact.show", "vm"): "vms",
    ("artifact.show", "workspace"): "workspaces",
    ("artifact.show", "agent"): "agents",
    ("artifact.show", "session"): "sessions",
    ("env.show", "vm"): "vms",
    ("env.show", "workspace"): "workspaces",
    ("env.show", "agent"): "agents",
    ("env.show", "session"): "sessions",
    # Named consoles
    ("console.create", "vm"): "vms",
    ("console.create", "sessions"): "sessions",
    ("console.list", "vm"): "vms",
    ("console.list", "workspace"): "workspaces",
    ("console.list", "agent"): "agents",
    ("console.describe", "name"): "consoles",
    ("console.set-desired-state", "name"): "consoles",
    ("console.reconcile", "name"): "consoles",
    ("console.start", "name"): "consoles",
    ("console.stop", "name"): "consoles",
    ("console.restart", "name"): "consoles",
    ("console.attach", "name"): "consoles",
    ("console.delete", "name"): "consoles",
    ("console.add-sessions", "name"): "consoles",
    ("console.add-sessions", "sessions"): "sessions",
    ("console.remove-sessions", "name"): "consoles",
    ("console.remove-sessions", "sessions"): "sessions",
    ("console.reorder-sessions", "name"): "consoles",
    ("console.reorder-sessions", "sessions"): "sessions",
    ("console.add-shell", "name"): "consoles",
    ("console.add-shell", "session"): "sessions",
    ("console.restore-session", "name"): "consoles",
    ("console.restore-session", "session"): "sessions",
    # Secret inspection
    ("secret.describe", "name"): "secrets",
    ("secret.verify", "names"): "secrets",
    # Resource inventory and graph/edit selectors.
    ("resource.list", "kind"): "resource_kinds",
    ("resource.show", "ref"): "resource_refs",
    ("resource.edit", "ref"): "resource_refs",
    ("graph.show", "focus"): "resource_refs",
    # `resource explain` takes KIND or KIND/NAME, and completes from
    # the config-free kinds completer: every kind is a valid target, and
    # the KIND/NAME form addresses a capability implementation, which the
    # kind's own output lists. Completing implementations too would mean a
    # completer that builds a registry (so it would go quiet on a broken
    # config, which is exactly when this command is worth reaching for).
    ("resource.explain", "target"): "resource_kinds",
    # Resource authoring. `resource sample`'s kind argument
    # is a plain string (no closed choices: any typed kind must reach the
    # service layer for a clean domain error, issue #276), so it
    # completes via the same config-free kinds completer `resource list
    # --kind` uses. Capability kinds complete too, then fail with a
    # kind-aware domain error pointing at `explain` (a capability is
    # not a document an operator writes, so there is nothing to sample).
    ("resource.sample", "kind"): "resource_kinds",
    # `resource schema`'s kind argument completes from the same config-free
    # kinds completer for the same reason `resource sample`'s does: it is a
    # plain string, so any typed kind reaches the service layer and gets a
    # clean domain error rather than a closed-choice parse failure.
    ("resource.schema", "kind"): "resource_kinds",
}

STATIC_COMPLETION_SUGGESTIONS: dict[tuple[str, str], tuple[str, ...]] = {
    ("graph.show", "depth"): ("1", "2", "3", "all"),
    ("vm.list", "sort"): ("alpha", "creation"),
    ("agent.list", "sort"): ("alpha", "creation", "vm"),
    ("workspace.list", "sort"): ("alpha", "creation", "vm"),
    ("session.list", "sort"): ("alpha", "creation", "vm", "agent", "workspace"),
    ("console.list", "sort"): ("alpha", "creation", "vm"),
    ("secret.list", "sort"): ("alpha", "source", "backend"),
    ("resource.list", "sort"): ("alpha",),
    ("resource.kinds", "sort"): ("alpha",),
}

# -- Introspection ---------------------------------------------------------


def build_spec(app: typer.Typer) -> CommandSpec:
    """Walk the Typer app and build a CommandSpec tree."""
    click_app = typer.main.get_command(app)
    return _build_command_spec(click_app, path="")


def _build_command_spec(cmd: _Command, path: str) -> CommandSpec:
    """Recursively build a CommandSpec from a Typer command."""
    help_text = (cmd.help or "").split("\n")[0].strip()
    name = cmd.name or ""

    spec = CommandSpec(name=name, help=help_text)

    # Build params
    current_path = f"{path}.{name}" if path else name
    for param in cmd.params:
        if param.name == "help" or param.hidden:
            continue
        spec.params.append(_build_param_spec(param, current_path))

    if isinstance(cmd, TyperGroup):
        for sub_name, sub_cmd in sorted(cmd.commands.items()):
            if not sub_cmd.hidden:
                spec.subcommands[sub_name] = _build_command_spec(sub_cmd, path=current_path)

    return spec


def _build_param_spec(param: TyperArgument | TyperOption, command_path: str) -> ParamSpec:
    """Read the current Typer parameter contract, including typed choices."""
    if not isinstance(param, (TyperArgument, TyperOption)):
        raise TypeError(f"Unsupported completion parameter: {type(param).__name__}")
    is_argument = isinstance(param, TyperArgument)
    is_option = isinstance(param, TyperOption)
    typed_choices = param.type_descriptor.choices
    choices = (
        None
        if typed_choices is None
        else [str(choice.value) if isinstance(choice, Enum) else str(choice) for choice in typed_choices]
    )

    opts: list[str] = []
    if is_option:
        opts = [*param.opts, *param.secondary_opts]

    # DYNAMIC_COMPLETIONS keys use paths without the root app name
    # (e.g. "vm.shell" not "agentworks.vm.shell")
    lookup_path = ".".join(command_path.split(".")[1:]) if "." in command_path else command_path
    dynamic = DYNAMIC_COMPLETIONS.get((lookup_path, param.name or ""))
    suggestions = STATIC_COMPLETION_SUGGESTIONS.get((lookup_path, param.name or ""))

    # Click models variadic Arguments via `nargs=-1` (not `multiple`), and
    # `multiple=True` on Options. Normalize both into ParamSpec.multiple so
    # completion generators have a single "accepts more than one value" flag.
    accepts_multi = bool(param.multiple) or (is_argument and param.nargs == -1)

    return ParamSpec(
        name=param.name or "",
        opts=opts,
        help=param.help or "",
        is_flag=isinstance(param, TyperOption) and param.is_flag,
        is_argument=is_argument,
        multiple=accepts_multi,
        required=param.required,
        choices=choices,
        suggestions=None if suggestions is None else list(suggestions),
        dynamic_completer=dynamic,
    )


# -- Version stamp ---------------------------------------------------------


def completion_version(spec: CommandSpec) -> str:
    """Compute a content hash of the spec for staleness detection."""
    serialized = json.dumps(_spec_to_dict(spec), sort_keys=True)
    return hashlib.sha256(serialized.encode()).hexdigest()[:12]


def _spec_to_dict(spec: CommandSpec) -> dict:  # type: ignore[type-arg]
    """Serialize a CommandSpec tree to a dict for hashing."""
    return {
        "name": spec.name,
        "help": spec.help,
        "params": [
            {
                "name": p.name,
                "opts": p.opts,
                "is_flag": p.is_flag,
                "is_argument": p.is_argument,
                "multiple": p.multiple,
                "required": p.required,
                "choices": p.choices,
                "suggestions": p.suggestions,
                "dynamic_completer": p.dynamic_completer,
            }
            for p in spec.params
        ],
        "subcommands": {k: _spec_to_dict(v) for k, v in sorted(spec.subcommands.items())},
    }
