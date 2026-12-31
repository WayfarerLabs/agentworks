# Agentworks CLI

The operator's command-line interface for managing agentic workloads on Agentworks.

For the product overview and core concepts, see the [top-level README](../README.md). The project's
values and design rationale are in the [Manifesto](../docs/manifesto.md). This document covers
installing the CLI, the command surface, configuration, and operational details.

## Getting Started

Install from PyPI:

```bash
uv tool install agentworks-cli
# or:  pipx install agentworks-cli
```

The everyday command is `agw`. The longer form `agentworks` is also installed if you ever want to
type it out; examples throughout this document use `agw`.

Run `agw guide` for a concise index backed by the reserved packaged `_index.md` shell. Human and
agent modes show the same frontmatter-selected concepts. The static path discovers packaged shells
but does not read configuration, live state, or release history.

Use `agw guide show concept-assistant-agent` for the external assistant's operating posture,
`agw guide show concept-onboarding` for repeatable first setup and current adoption, and
`agw guide show concept-management` for ongoing operation. Prerequisites, VM platforms and sites,
Tailscale, the domain model, packaged history, and optional read-only source review have equivalent
`guide show` topics. Selected concepts are Markdown files; small top-level fenced passages can
appear only in agent mode. The fence markers and section includes are exact standalone column-zero
comment lines; similar comments nested in Markdown containers remain content. Use `agw guide list`
when a completion or tool needs every installed concept and packaged release-note topic name.

Every guide entry point validates the complete installed concept-shell catalog before returning
output. An unrelated malformed shell or duplicate global topic therefore blocks the index, list,
single-topic show, and dynamic topic completion together instead of exposing a partial catalog.

Raw resource, relationship, schema, and sample facts belong to commands rather than guide topics.
Use `agw resource show`, `agw graph show`, `agw resource kinds`, `agw resource list`,
`agw resource explain`, and `agw resource sample` for those command-owned facts.

```bash
# Initial setup
agw config init                          # creates ~/.config/agentworks/config.toml
agw config edit                          # opens the config in your $EDITOR (or $VISUAL) to fill in required fields
agw doctor                               # sanity-checks installed tools, Tailscale, config validity, and the local DB

# Create a VM, workspace, agent, and session to see how the pieces fit together
agw vm create my-vm
agw workspace create my-workspace --vm my-vm
agw agent create my-agent --vm my-vm
agw session create my-session --workspace my-workspace --agent my-agent

# Attach to the session's tmux session to drive it
agw session attach my-session
# Use tmux's 'detach' command (default Ctrl-b unless overridden by config) to disconnect while
# leaving everything running on the VM.
agw session attach my-session    # You'll pick up right where you left off
agw session stop my-session      # Records stopped intent; an external exit would retain running intent
agw session list                 # Fast local inventory
agw session list --status        # Add bounded, non-activating live status
agw session start my-session
agw session attach my-session
agw session delete my-session    # When you're done with it. Agent and workspace are preserved unless this was their last session (see below).

# Alternatively, you can create ephemeral workspaces and agents along with your sessions
agw session create my-ephemeral-session --vm my-vm --new-workspace --new-agent
agw session attach my-ephemeral-session
agw session delete my-ephemeral-session    # This will prompt you to delete the associated workspace and agent, too

# Deleting a session also checks whether its workspace and agent are now unused
# (whether or not this session created them). A workspace is unused once it has
# no sessions; an agent is unused only once it has no sessions AND no standing
# workspace grant (no explicit grant and grant-all unset; a standing grant
# means you still intend to use the agent, so it is left alone). For each
# resource now unused, session delete offers to delete it interactively.
# Under --yes it auto-deletes only a workspace/agent
# this session created; anything else now unused is reported (naming
# `agw workspace delete <name>` / `agw agent delete <name>`) and left in place
# for you to remove by hand.
# One guard applies: if any agent holds an explicit per-workspace grant on the
# now-unused workspace (deleting it would silently revoke that grant), the
# --yes auto-delete is refused and the workspace is reported (naming the
# granting agents) instead, while the interactive offer discloses whose grants
# a delete would revoke. Grant-all agents don't trigger the guard: blanket
# access is policy, not per-workspace intent.

# Finally, create two sessions and a named console
agw session create s1 --vm my-vm --new-workspace --new-agent
agw session create s2 --vm my-vm --new-workspace --new-agent
agw console create my-console s1 s2+1      # The + syntax gives you extra shells as that agent
agw console attach my-console

# Deleting a session drops it from any console that referenced it (no dangling
# references are left behind). session delete lists the affected consoles, and
# for any console left with no sessions it offers to delete the now-empty
# console (interactively). Under --yes it reports the empty console but leaves
# it for you to remove with `agw console delete <name>`. `console remove-sessions`
# gets the same now-empty treatment when it drops a console's last session.
agw session delete s1                      # Reports that my-console still referenced s1

agw console delete my-console              # Extra shells are lost but sessions are preserved
```

## Copy files

Use one local operand and one managed `NAME:path` operand. VM copies use the admin account; agent
copies use the agent account directly.

```bash
agw vm scp ./report.txt my-vm:report.txt
agw agent scp -r --workspace my-workspace ./results my-agent:.
agw agent scp -r --workspace my-workspace my-agent:. ./workspace-copy
```

Both operands are required. Relative remote paths use the account home or the selected workspace;
absolute paths remain absolute. For home downloads, use `NAME:~/.` for contents or an explicit named
home path; bare `NAME:~` and `NAME:~/` sources refuse. Source links are followed. Existing files are
overwritten with their destination permissions retained. New entries honor destination creation
policy (remote umask `022` and default ACLs, local workstation policy). POSIX creation modes honor
ordinary source mode bits; new Windows directories inherit native parent ACLs. Uploads reject
invalid local source roots before activation or secret preparation, with entries checked again
during packing. Directory-only download spellings require `-r` before preparation. Downloads reject
a missing or non-directory local destination parent before activation; a new final name under an
existing directory is valid. Transfers use private local archive staging proportional to the copy
size; failures can leave partial destination changes. See
[Copying files](command-reference.md#copying-files) for placement, path and cleanup details.

Receiving requires a trusted destination directory namespace: its directory ancestors must remain
stable during the copy. Archive checks reject unsupported names and the descendant links or reparse
points they encounter. They do not confine writes against processes replacing destination
directories while the copy runs. Coordinate those writers separately or choose a destination they
cannot change.

Selecting a workspace coordinates the bounded transfer with repair, rehome and delete of that named
workspace using the same local state database. Its stored-tree hold also excludes overlapping
path-holding copies, rehome and delete. Repair of a differently named overlapping workspace is not
covered. It does not stop guest file writers or lock arbitrary operand paths outside the workspace's
stored tree.

## Prerequisites

- Python 3.12+ (uv will install one for you if needed)
- [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io/) for installation
- [Tailscale](https://tailscale.com/) installed and connected (for VM workspaces)
- One of: [Lima](https://lima-vm.io/), Azure CLI (`az`), AWS credentials for EC2, Google Cloud
  credentials for GCE, [Proxmox](https://www.proxmox.com/), or WSL2 (for VM provisioning; Azure,
  AWS, GCP, and Proxmox also need their [system plugin](#system-plugins) enabled). The optional
  guest `gcloud-cli` apt package is not a host prerequisite.

## Global Options

| Flag                | Description                                                                                                                          |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `--version`         | Print the installed CLI version and exit (equivalent to `agw version`)                                                               |
| `--non-interactive` | Do not use the TTY for interactions, even if one is present                                                                          |
| `--debug`           | Print the full traceback on unhandled errors, and show Azure VM SDK log lines that are otherwise suppressed (also via `AGW_DEBUG=1`) |
| `--no-deprecations` | Silence the ambient per-command deprecation banner (`agw doctor` always reports deprecation health)                                  |

`--non-interactive` is a terminal-input policy: it disables TTY interaction even when a TTY is
present. A process without usable terminal input is subject to the same TTY limitation. This flag
does not disable color or other presentation, and it does not forbid provider work outside the TTY,
such as biometric, app, browser, device, or other out-of-band authentication. Commands that need TTY
input fail with a clear error naming the required explicit flag or argument. VM auto-selection still
works when exactly one usable VM exists. `session create` still requires its workspace and mode
choices through terminal input because those choices establish the session identity.

Domain errors (SSH timeouts, validation failures, missing resources, etc.) surface as a single clean
line: `Error: <message>`. Truly unexpected failures (internal bugs, OS-level errors, third-party
library failures) also get a clean single-line message, plus the full traceback appended to
`~/.config/agentworks/logs/error.log` for debugging. Pass `--debug` (or set `AGW_DEBUG=1`) to print
the traceback to stderr instead. Every secret the command resolved is redacted from the error, its
hints and that traceback, in the forms and within the limits that
[the secrets README](agentworks/secrets/README.md#value-handling) lists. When a command fails while
creating or reinitializing a VM, agent, session or workspace, or while moving a workspace with
`workspace rehome`, the traceback can also leave out an underlying exception that is not one of
Agentworks' own, usually with a note of its type. A session that fails to launch under
`session start` or `session restart` writes no traceback to either place; its operation log records
what ran. Debug mode also restores the Azure VM provider's credential-chain log lines, which are
otherwise suppressed so a credential failure renders once as the typed error. Key Vault lookup
diagnostics stay suppressed even in debug mode to keep provider values private.

On an interactive terminal, output is colorized by role: a yellow `Warning:` prefix, a red `Error:`
prefix, bold section headers, a dim-green result line (the closing "VM deleted", "rekeyed", etc.),
and dimmed secondary detail. `agw doctor` colors its per-check status labels the same way (green
`[ok]`, yellow `[warn]`, red `[FAIL]`, and unstyled `[info]`), plus its summary line's
`fail`/`warn`/`ok` counts. Color is a presentation aid only, never carried in the message text. It
is suppressed automatically when the target stream is not a terminal (pipes, redirects, CI capture).
Set the `NO_COLOR` environment variable (any value, honored by its presence) to opt out of color
even on a terminal. `--non-interactive` does not change this presentation policy.

Pressing Ctrl-C during a long-running operation triggers best-effort cleanup. Where the operation
can roll back (e.g. `vm create` during the provisioning phase, `workspace create`, `agent create`,
`session create`) it undoes the partial DB / on-VM state and prints `Cancelling X... rolling back.`.
On every platform the `vm create` provisioning-phase rollback also deletes the partially created
backend state: Azure the cloud resource set (VM, NIC, public IP, NSG, vnet, disk), GCE the
provider-ID-owned instance and allow/deny rules, which can take a minute or two; Proxmox the
partially cloned VM (cancelling a still-running clone task first); Lima the instance (local, or on
the site's placement host for an ssh-placed site); WSL2 the distro plus its install directory. A
second Ctrl-C abandons that cleanup, printing what to remove manually: the resource group and name
prefix, the node and VMID, or the exact removal command (`limactl delete --force <name>`, run on the
placement host for an ssh-placed site, or `wsl --unregister <name>` plus deleting the install
directory it names). On AWS, Proxmox, Lima and WSL2, a cleanup that is abandoned this way, or that
fails or cannot show the backend removed, after a failure or a Ctrl-C alike, keeps the VM in a
failed state with the identifiers of what may remain, so `agw vm delete <name>` can finish the
removal; that `vm create` exits with status 1, not 130. Where rollback isn't possible (`vm reinit`,
`agent reinit`, the init phase of `vm create`) it prints a recovery hint: the next command to run
(`vm reinit`, `vm delete --force`, ...). Every other cancellation exits with the conventional SIGINT
exit code (130).

## Commands

The complete command surface, machine-readable JSON v1 contract, guide behavior, and session/tmux
details live in the focused [CLI command reference](command-reference.md). The VM, workspace, and
session list and describe paths project persisted provisioning, initialization, and session-mode
values through frozen JSON v1 vocabularies owned by the output contract. On those operational
surfaces, valid values retain their existing human bytes and corrupt values render as the stable
`unknown` sentinel without echoing their stored text. Doctor diagnostics are a separate surface. VM,
session, and console lists are local inventory reads by default; add `--status` to any of those
three lists for live observation. Their describe commands include the same non-activating live
status by default. Session and console list inventory preserves structurally incomplete rows during
database recovery; requested status isolates those rows as unknown while observing healthy peers.
Focused describe and lifecycle commands remain strict. See
[Runnable status inspection](../docs/guides/runnable-status.md) for the resource-specific states,
time bounds, recovery behavior, and JSON v1 limit.

List commands default to alphabetical order. Use `--sort KEY[,KEY...]` for the additional
command-specific orderings documented in the
[list-ordering reference](command-reference.md#list-ordering).

## Recover intended runtimes

VMs, sessions, and named consoles retain desired runtime state across an external shutdown or
runtime exit. Creation/start/restart selects running; explicit stop selects stopped. VMs also
support on-demand, which permits activation without requiring an idle VM to run. Targets live in the
instance database, not templates or configuration. Legacy session and console targets require
adoption from known operator intent.

```console
agw session set-desired-state my-session running
agw console set-desired-state my-console running
agw vm reconcile my-vm --dry-run
agw vm reconcile my-vm
```

A VM name selects its stored workload family; `agw vm reconcile --all` explicitly selects the fleet.
Focused `session reconcile NAME` or `console reconcile NAME` retries only that workload's existing
target. `session reconcile --all` applies each matching session's target and accepts the same batch
filters as `session start`. Console recovery does not start its member sessions. `vm start` selects
running and restores the VM connection, then a separate reconcile can restore its children. Stopped
parent intent blocks running children without clearing their targets. There is no background
controller.

For several sessions, pass space-separated names to `session start`, `session stop`, or
`session restart`, or use `--all` with the existing filters. Batch selection is shown for one
confirmation; `--yes` approves it. A positive `--jobs N` bounds concurrent target work, and
`--jobs 1` runs the batch serially. One name without `--jobs` retains ordinary behavior. Any common
setup failure aborts before dispatch. After dispatch begins, every selected branch is attempted
regardless of peer failure, and the final summary reports all outcomes. See the
[session command reference](command-reference.md#sessions) for modifiers, consent, and recovery.

For several agents affected by a shared setup declaration, use
`agw agent reinit build review --jobs 2 --yes`, or select with `--all` and the VM,
recorded-template, or inherited-template filters. Nonempty batches use one confirmation and one
bounded job budget; common setup failure prevents dispatch, while a target failure after dispatch
does not cancel peers. Accepted declarations and completed effects are retained rather than rolled
back. One name without `--jobs` keeps ordinary reinit behavior. See the
[agent command reference](command-reference.md#agents) for exact selection and single-target
modifier rules.

In these batches, a prefix such as `[ 2/10 agent:review]` identifies a target by its position in the
original selection, including targets that are blocked or skipped. Target results are reported in
that same order. The shared planning and execution lines append dots while work is pending; a
message or prompt ends the current run, and later dots continue on their own line. Shared messages
stay uncolored, including configuration advisories and selection errors before the targets are
known. Target prefixes use a foreground color on terminals unless `NO_COLOR` is set.

Reconciliation collects eligible workload secrets before deferred runtime changes. A required
workload secret failure prevents that complete deferred batch; VM activation may already have
completed. An infrastructure credential failure blocks only dependent families unless an eligible
workload also requires that name. Accepted targets survive later execution failure or cancellation.
Dry run changes no targets or runtimes and does not preview or resolve workload secrets, though
provider observation may require credentials. Read
[Desired runtime state and recovery](../docs/guides/desired-runtime-state.md) for adoption, failure
boundaries, WSL2 access limits, and rollback.

## Configuration

Configuration splits into two surfaces:

- **Settings** live in `~/.config/agentworks/config.toml`: your identity, paths, defaults, database
  safety policy, and the secret source chain. Run `agw config init` to generate a sample; see
  [sample-config.toml](agentworks/sample-config.toml) for the full reference.
- **Resources** (secrets, templates, git credentials, vm-sites, apt / install-command entries) are
  declared as YAML manifests under `~/.config/agentworks/resources/`, auto-loaded whenever a command
  needs them. `agw resource sample <kind>` prints a commented starter (`--all` for every kind). The
  classic TOML resource sections are no longer supported: their roots are ordinary unexpected
  top-level keys (they were previously deprecated with a warning). Rewriting those sections as
  manifests is a manual step, walked through by
  [docs/guides/upgrading-to-0.14.md](../docs/guides/upgrading-to-0.14.md).

Settings sections (`config.toml`, permanent):

- `[operator]`: SSH keys (required), additional authorized keys, SSH config management
- `[paths]`: VM workspace, VS Code workspace file, and backup directories
- `[terminal]`: local screen behavior on detach (`clear_on_detach`: `auto` / `always` / `never`)
- `[defaults]`: `site`, the default vm-site for `vm create`
- `[database]`: automatic pre-migration backup policy (safe default: enabled)
- `[session.config]`: session defaults (history limit)
- `[secret_config]`: active secret source chain; its `sources` key names `secret-source` resources
- `[plugins]`: the plugin-subsystem namespace; its `system` key is the opt-in list of enabled system
  plugins (see [System Plugins](#system-plugins) below)

Resources are declared as YAML manifests. `agw resource kinds` lists every kind with its category
and purpose, `agw resource show KIND/NAME` shows one complete focused card with list facts, direct
relationships, current users, attributable health checks, and the normalized declaration, selectable
instance templates also show their fully resolved spec and value provenance,
`agw resource explain KIND` documents what one accepts field by field, and
`agw graph show KIND/NAME` traverses beyond that row through declared and current live
relationships.

The table below exists for one thing this repository is otherwise the only record of: which removed
legacy TOML section used to declare each kind. Those sections no longer load; the mapping is a
reference for reading an old `config.toml` and for rewriting it as manifests.

| Kind                                                                          | Removed TOML section                        |
| ----------------------------------------------------------------------------- | ------------------------------------------- |
| `vm-site`                                                                     | `[azure]` / `[proxmox]` (flat legacy shape) |
| `vm-template`                                                                 | `[vm_templates.*]`                          |
| `admin-template`                                                              | `[admin.config]`                            |
| `agent-template`                                                              | `[agent_templates.*]`                       |
| `session-template`                                                            | `[session_templates.*]`                     |
| `workspace-template`                                                          | `[workspace_templates.*]`                   |
| `named-console-template`                                                      | `[named_console]`                           |
| `git-credential`                                                              | `[git_credentials.*]`                       |
| `secret`                                                                      | `[secrets.*]`                               |
| `secret-source`                                                               | none; introduced as YAML                    |
| `apt-source`, `apt-package`, `system-install-command`, `user-install-command` | `[apt_sources.*]` and siblings              |

The five capability kinds (`vm-platform`, `harness-integration`, `git-credential-provider`,
`secret-backend`, `feature`) are read-only rows for registered code, never declared and never in
TOML.

Every `git-credential` provider requires its own structured `source`. The shipped GitHub provider
accepts `secret` or `gh-cli`; the Azure DevOps provider accepts `secret` or `az-cli`. Secret sources
declare the provider input that Agentworks resolves. CLI sources use the target user's active CLI
identity at Git-operation time. Enabled credential runup checks that the CLI is installed and its
identity is healthy for that admin or agent user, but a warning does not block helper installation.
Put credential names on the relevant template and reinitialize the user to rebuild the complete
managed Git credential state. See `agw resource explain git-credential-provider/NAME` for the
installed schema.

This is a breaking change from 0.16. [The 0.17 upgrade guide](../docs/guides/upgrading-to-0.17.md)
covers the paired CLI/resource-directory cutover, per-user reinitialization, and rollback boundary.

Agent artifact declarations and their native placement have a dedicated read-only view:
`agw artifact show --session my-session` includes the session and its actual ancestors;
`--integration codex` narrows the explanation. It shows capture and application evidence without
fetching content or exposing bodies. Start with `agw guide show concept-agent-artifacts` or the
[artifact documentation](agentworks/artifacts/README.md) for bundle selection, direct declarations,
sources, explicit facet activation, worked manifests, and native delivery limits.

Bundles include an explicit `mcp_servers` map for portable stdio and Streamable HTTP definitions.
Workstation/Git JSON(C) sources select a same-named entry from `mcpServers`; only that definition is
captured. Credentials stay unresolved env references. User/workspace facets register entries in
native config, while session-only delivery requires its documented workaround. Registration does not
establish connectivity, authentication or tool availability. See the
[MCP artifact guide](agentworks/artifacts/README.md#mcp-servers) for accepted fields and examples.

Env vars ride their owning resource, as an `env` map in the template's `spec` (the removed TOML
shape used `[<scope>.env]` subsections), at vm / workspace / admin / agent / session scope. The
`lima-local` and `wsl2` vm-sites ship built in and their names are reserved.

### Environment Variables and Secrets

Env tables can be declared at five scopes; for any given session the merged value is computed in
this precedence order (highest scope wins; identity vars win over everything):

```text
session > (agent | admin) > workspace > vm           (AGENTWORKS_* identity overrides all)
```

Admin and agent scopes are mutually exclusive: a shell opened as the admin user (e.g.
`agw vm shell`) sees admin scope; an agent-mode session sees agent scope. Each scope is an env map
on the owning resource, mapping env-var name to either a plaintext string or a secret reference:

```yaml
apiVersion: agentworks/v1
kind: vm-template
metadata:
  name: default
spec:
  env:
    HTTP_PROXY: http://proxy:3128
    NPM_TOKEN: { secret: npm-token }
```

Every secret reference points to a `secret` resource declaration, which is auto-declared with a
framework description if omitted. `[secret_config].sources` names `secret-source` resources in
precedence order. Agentworks synthesizes these defaults when the setting is absent:

- `env-var` reads the operator process environment. Its default lookup is
  `AW_SECRET_<UPPER_SNAKE_CASE>` and a secret's `backend_mappings` may override that name.
- `prompt` requests the value through terminal input and asks at most once per command.

Actual resolution makes one bounded, source-first pass. Each source receives every unresolved
candidate in the batch. Ordinary missing values and sources blocked by TTY access fall through;
invalid mappings, authentication errors, denied permissions, provider rejection, transport errors,
and timeouts are hard failures for that secret and do not fall through. Values remain inside the
resolution path and are never part of inspection results. Commands resolve their statically planned
secrets before mutation. A complete batch that is already terminal stops before opening another
provider source; other skipped names report the core-only `batch-doomed-before-interaction` reason.
Static viability never predicts from TTY access; the backend receives that exact fact and decides
whether it is limiting. Explicit partial reveal continues independent names.

Preflight uses the same provider-aware preview contract as the inspection commands, fixed at no
operator impact. It may read a provider and safely discard a value, but it cannot prompt or perform
work classified by that backend as requiring operator action. Preflight fails only when the preview
proves that the planned secret cannot currently be supplied under those restrictions. Preview does
not return values.

#### When an `env` change takes effect

An `env` edit waits until the resource that declares it is applied:

| Declared for | Applied by                                                                                  |
| ------------ | ------------------------------------------------------------------------------------------- |
| VM or admin  | `agw vm create`, `agw vm reinit`                                                            |
| Agent        | `agw agent create`, `agw agent reinit`                                                      |
| Workspace    | `agw workspace create`, `agw workspace repair`                                              |
| Session      | every launch: `agw session create`, `start`, `restart`, `reconcile`, and `agw vm reconcile` |

Shells and sessions use what each scope last applied. A secret's value is the exception: it resolves
at every launch, so a rotated value needs no apply.

- A **pending** change is declared but not applied. The describe commands show it as `env: drift`
  (`vm-env` and `admin-env` on a VM) with the command that applies it, and a command that opens a
  shell or launches a session warns about it.
- A **stale** session is running with an `env` that its VM, workspace or agent, or a feature of one
  of them, has since changed. `agw session describe` shows it as `launch-env: drift`.
  `agw session restart` brings it up to date.

A VM, workspace or agent that has never been applied by a release with these records uses its
current declarations until 0.24.0. Describe shows it as `not-recorded`, and `agw doctor` lists each
one with the command to run.

Inspect the merged result for any context with `agw env show`:

```bash
agw env show --session my-session              # what the session's next launch gets
agw env show --vm my-vm                        # what a VM shell gets
agw env show --vm my-vm --declared             # as declared now, applied or not
agw env show --vm my-vm --resolve              # resolves secrets through the active source chain
```

Each row names the scope that supplies the variable and where it comes from, the template or
instance that declares it or the feature that emitted it, and marks a pending change. The list below
the table gives every scope's status, with its added, changed and removed variables and the command
that applies them. Without `--resolve`, a secret shows as `<from secret: name>`.

A value a feature emitted shows the feature as its source, such as `feature/azure`. `--declared`
leaves emitted values out. See [Features](../docs/guides/features.md#emitted-environment).

(The flag was formerly spelled `--reveal-secrets`; it was renamed to `--resolve` as a breaking
change, the old spelling no longer works.)

Inspect each active source's static mapping for every declared or auto-declared secret with
`agw secret list`:

```bash
agw secret list
# 4 secrets (2 operator-declared, 2 auto-declared)
#
# NAME                 DESCRIPTION                                                                env-var                       prompt
# ----                 -----------                                                                -------                       ------
# api-key              OpenAI key for the operator's service                                      OPENAI_API_KEY                candidate
# force-prompt         Always prompted at command time                                            won't attempt                 candidate
# git-token-github     (auto) the GitHub credential input for git-credential:github               AW_SECRET_GIT_TOKEN_GITHUB    candidate
# tailscale-auth-key   (auto) the Tailscale auth key for vm-template:default (and 1 more)          AW_SECRET_TAILSCALE_AUTH_KEY  candidate
```

Columns are the active sources in `[secret_config].sources` precedence order. Cells show each
source's static lookup identifier (env var name, vault path, `op://` URI), `won't attempt`,
`candidate`, or `not ready: <reason>`. A candidate is an applicable lookup, not a presence claim.
The Description column shows the operator-supplied text for operator-declared secrets, or a
framework-synthesized `(auto) <usage> for <kind>:<name>` (plus `(and N more)` when more than one
source requires the secret) for auto-declared ones. The synthesized text reads as "what this secret
is for, and who's asking." The summary line breaks the rows down by origin. Values are never
resolved.

For the full per-secret detail view, including the structured origin block, usage list (who requires
this secret), source-keyed `backend_mappings` table, and a resolution preview, use
`agw secret describe`:

```bash
agw secret describe tailscale-auth-key
# Secret: tailscale-auth-key
#   Kind: secret
#   Description: (auto) the Tailscale auth key for vm-template:default (and 1 more)
#   Origin: auto-declared (vm-template:default)
#   Encoding: none
#
# Referenced by:
#   - vm-template:default -- the Tailscale auth key
#   - vm-template:heavy -- the Tailscale auth key
#
# Backend mappings:
#   - env-var (env-var, synthesized default): AW_SECRET_TAILSCALE_AUTH_KEY
#   - prompt (prompt, synthesized default): (prompt at resolution time)
#
# Resolution preview:
#   available; source=env-var; identifier=AW_SECRET_TAILSCALE_AUTH_KEY
#   Hint: available under the requested preview impact
#   - env-var: available; identifier=AW_SECRET_TAILSCALE_AUTH_KEY
```

By default, `describe` requests a provider-aware preview with no allowed operator impact. It may
read an environment variable or provider value and safely discard it. `--allow-interaction` permits
backend-classified operator action and guarantees a definitive answer, although blocked and failed
outcomes remain possible. Preview always returns status and safe lookup identity, never the value:

```bash
agw secret describe tailscale-auth-key --allow-interaction
```

Use `verify` for the same provider-aware preview over one or more named secrets:

```bash
agw secret verify tailscale-auth-key deploy-token
# NAME                 STATUS     SOURCE   IDENTIFIER                     REASON  HINT
# ---------------------------------------------------------------------------------------------------------------
# tailscale-auth-key   available  env-var  AW_SECRET_TAILSCALE_AUTH_KEY   -       available under the requested preview impact
# deploy-token         available  work-op  op://Engineering/deploy/token  -       available under the requested preview impact
```

Verification deduplicates names in first-written order and prints one value-free row per name. Only
`available` is success; missing, indeterminate, blocked, and failed rows make the command exit 1.
The default permits no backend-classified operator impact. Opt in explicitly when the strongest
available answer may require operator action:

```bash
agw secret verify tailscale-auth-key --allow-interaction
```

`--allow-interaction` is orthogonal to global `--non-interactive`. With both flags, providers may
request biometric, app, browser, device, or other out-of-band work, while terminal prompts remain
disabled. At the maximum impact level a backend must not return `indeterminate`.

These secret surfaces changed shape in 0.15, including what `agw doctor` can exit with;
[docs/guides/upgrading-to-0.15.md](../docs/guides/upgrading-to-0.15.md) covers what an operator or a
CI job needs to do about it.

`agw doctor` keeps three adjacent secret groups. `Secret backends` reports implementation readiness;
`Secret sources` shows every declared source with its selected backend, active/inactive,
enabled/disabled, provenance, and folded readiness; `Secrets` emits exactly one row per registry
secret, operator-declared and auto-declared alike. Doctor keeps these health rows compact; use
`agw secret list` or `agw secret describe` for descriptions and origin details.

- **OK** for `available`, and for an `indeterminate/operator-input-required` prompt path that can
  collect the value when a command needs it.
- **INFO** for `indeterminate/operator-impact-limited`, where doctor deliberately skipped a provider
  lookup that might require operator action and therefore did not establish availability.
- **WARN** for `missing` or `blocked`.
- **FAIL** for a hard provider or mapping failure.

Source-applicability detail (per-source soft-skip reasons, inactive mappings, per-secret references)
lives in `agw secret list` and `agw secret describe`. `AGENTWORKS_*` identity overrides surface in
the Configuration group (they're a config-load warning). Broken `{ secret: ... }` references are
caught earlier as a hard config-load error before doctor runs. A secret-backed git credential's
declared inputs report as ordinary secret rows. CLI-backed credentials declare no secret. Their
optional target-user readiness check uses the target user's login/interactive shell during
initialization, and final token acquisition remains at Git runtime. That check can precede later
install/profile steps, so its result describes only that point in initialization. Doctor uses
no-impact provider preview. It may read and discard a value when the backend classifies that work as
no-impact, but it cannot ask for operator action and never returns the value. Use
`agw secret verify NAME... --allow-interaction` when you want the strongest provider answer.
Secret-backed capability authentication still occurs at the capability `runup()` stage inside
provisioning operations. The Tailscale group checks only workstation connectivity; the auth key is
the `tailscale-auth-key` secret row.

`--non-interactive` is not a general unattended fail-fast mode. It only disables TTY interaction;
out-of-band application authentication may still raise an approval request and wait until the
configured source timeout. Truly unattended paths should use `env-var` or a provider authentication
mode known to be unattended, such as supported 1Password service-account or Connect credentials,
instead of relying on `--non-interactive`.

When the config or a resource manifest fails to load, the groups that depend on them (VM sites,
Secrets) do not vanish: each renders a single
`[info] ... skipped (config or manifests unavailable; see the Configuration group)` row, so a
degraded run keeps the same section skeleton as a healthy one and the Configuration group carries
the actual failure. If only database-backed resource publication is unavailable, doctor still runs
those groups over the finalized declared-resource graph. The Configuration group marks live-resource
coverage as unavailable and reports publication failures, while the Database group separately
reports schema and storage health. Doctor neither presents that view as complete nor migrates the
database.

### Secret Sources and Backends

A **source** is a declarable `secret-source` resource that selects one read-only `secret-backend`
implementation in `spec.backend`. The chain and every `backend_mappings` key name sources, not
implementations. The synthesized `env-var` and `prompt` source names remain valid unchanged. For
1Password, enable the plugin, declare a source with `backend.name: onepassword`, move the old
mapping account to that source, optionally set the new source timeout, and map each secret's source
key to an `op://` reference, or
[select an item by its tags](agentworks/secrets/README.md#configuring-1password). A direct
configured-backend reference such as `onepassword` breaks in 0.14 with an exact source declaration
and mapping rewrite; no compatibility row is created.

The `azure` plugin also supplies the `azure-keyvault` secret backend. Declare a source for the
vault, add its name to `[secret_config].sources`, and map secrets to that source. See the
[Key Vault source examples](agentworks/secrets/README.md#configuring-azure-key-vault) and
`agw resource explain secret-backend/azure-keyvault` for the installed configuration contract.

### Declared Files

A `files` map beside `env` on a vm-template, admin-template, agent-template or workspace-template
writes whole files at that scope. Each key is a path and each entry holds exactly one of `text`,
`secret` or `source`, and optionally the file's `mode`:

```yaml
apiVersion: agentworks/v1
kind: agent-template
metadata:
  name: default
spec:
  files:
    .config/tool/config.toml:
      text: |
        endpoint = "https://tool.example.invalid"
    .kube/config: { secret: kubeconfig }
    .config/tool/team.toml: { source: "file::~/team/tool.toml" }
    bin/team-tool:
      source: "git::https://git.example.invalid/team/tools.git//bin/team-tool?ref=v1.4.0"
      mode: "0755"
```

| Template           | Key                                        | Default mode and owner                          | Applied by                             |
| ------------------ | ------------------------------------------ | ----------------------------------------------- | -------------------------------------- |
| vm-template        | absolute path, outside `/home` and `/root` | 0644, or 0600 for a secret; root's              | `vm create`, `vm reinit`               |
| admin-template     | relative to the admin's home               | 0600; the admin and its primary group           | `vm create`, `vm reinit`               |
| agent-template     | relative to the agent's home               | 0600; the agent and its primary group           | `agent create`, `agent reinit`         |
| workspace-template | relative to the workspace root             | 0660; the admin, in the workspace's Linux group | `workspace create`, `workspace repair` |

- `mode` is the file's permission bits as a quoted octal string, `"0755"` or `"755"`; without it,
  the file takes its scope's mode from the table. It must let the file's owner read it and may not
  set setuid, setgid or sticky, a secret file's mode grants its group and others nothing, and a
  workspace file's mode must be one the workspace's ACL keeps: the group's bits `rw-`, or `rwx` when
  any execute bit is set, and others' none (`"0660"`, `"0770"`). Owners are fixed by scope, as the
  table gives, and a parent directory a write creates is 0755 and root's for a VM file, 0700 and the
  account's for an admin or agent file, and 2770 and the admin's, in the workspace's group, for a
  workspace file.
- An [instance spec](command-reference.md#instance-specs) declares files too, and its entry for a
  key replaces the template's whole entry, so it restates the content beside the mode it chooses. A
  supplied spec on `agent reinit` (or `--admin-spec` on `vm reinit`) replaces the stored one whole,
  so it restates the rest of that spec too, from the spec as authored, since describe shows each
  `text` entry by its digest rather than its content; a VM's own spec and a workspace's are set only
  at create, so change their files' modes in the template:

  ```bash
  agw agent reinit dev --spec '{"files": {"bin/team-tool": {"source": "file::~/bin/team-tool", "mode": "0700"}}}'
  ```

- Applying the files warns, naming the paths, when it changes the mode or owner of an existing file
  that was not as last applied (one found there, or changed on the VM since), or writes a file from
  an executable source that declares no `mode`, since no scope's mode has an execute bit. Each
  warning ends by saying how to declare a `mode`. Applying a changed `mode` draws no warning.
- `text` is literal: it takes no `${agw:...}` references. `source` is a workstation file
  (`file::~/path`) or a Git file (`git::<repo>//<path>?ref=<ref>`), captured as artifact sources
  are. `secret` names a declared secret whose value is written and kept at rest on the VM; see
  `agw guide show concept-secrets`. A workspace-template takes no `secret` entry, since the
  workspace's group shares its files.
- `text` and `source` content is not secret: a VM file is world-readable, Agentworks records the
  content's digest in its database, and a workspace file travels in `vm backup` archives. Declare
  anything private as a `secret`.
- A key may not be a path Agentworks setup writes, and a VM secret file may not lie under the
  skeleton directories new accounts are copied from. `agw resource explain <kind>` gives each
  scope's path rules.
- A file already at a declared path with the same content is adopted: Agentworks records it as its
  own and removes it when its declaration goes. A file with other content is refused before anything
  is written.
- A file no longer declared is removed while it still holds what Agentworks wrote; one changed on
  the VM since is left in place with a warning.
- Workspace files are not excluded from Git, unlike workspace artifacts. A written file the
  workspace's clone does not ignore draws a warning naming it.

- An activated [feature](../docs/guides/features.md#files-a-feature-keeps) can keep files at the VM,
  the admin or an agent too. They follow these rules, and an entry of your own at the same path
  replaces the feature's.

`agw vm describe`, `agw agent describe` and `agw workspace describe` compare each scope's declared
files with what was last applied, and list what declared each one.

### System Plugins

Agentworks ships optional vendor, tool, and installer catalogs as **system plugins**: separable
bundles that are installed but off by default. The shipped build installs `apt` (five apt sources
and their five package sets), `install-command` (six user install commands), `azure` (the `azure-vm`
VM platform, the `azdo` git-credential provider, the `azure-keyvault` secret backend, the `azure`
feature, and the `az-cli` install-command), `proxmox` (the `proxmox` VM platform), `aws` (the
`aws-ec2` VM platform), `gcp` (the `gcp-gce` VM platform and optional guest `gcloud-cli` apt
package), `onepassword` (the `onepassword` secret backend), `macos-keychain` (the native macOS
file-keychain secret backend), `claude` (the `claude-code` harness integration and the `claude` CLI
install-command), `codex` (the `codex` harness integration and the `codex` CLI install-command),
`grok` (the `grok-build` harness integration and the Grok Build CLI install-command), and
`antigravity` (the native `agy` harness integration and user installer). See the
[Antigravity CLI guide](../docs/guides/antigravity-cli.md) for configuration and per-user sign-in.
This is a different sense of "plugin" from [Claude Code Plugins](#claude-code-plugins) below, which
installs marketplace plugins into Claude Code itself.

Opt in by name in `config.toml`:

```toml
[plugins]
system = ["apt", "install-command", "azure", "aws", "gcp", "proxmox", "onepassword", "macos-keychain", "claude", "codex", "grok", "antigravity"] # only those you use
```

A resource that references a not-enabled plugin's contribution (an `azure-vm` vm-site, a
`claude-code` session-template, a secret mapped to a source selecting `onepassword`, ...) is
not-ready, or refused at use, with an "enable plugin `<name>`" hint, never an unknown-name error.
The default local path (the `lima` / `wsl2` platforms, the `shell` harness integration, the
`env-var` / `prompt` secret backends, and the `github` git-credential provider) is built in, always
on, and needs no `[plugins]` entry.

A not-enabled plugin's rows are hidden from `agw resource list` by default; pass
`--include-disabled` to reveal them (see the
[Resource Registry](command-reference.md#resource-registry)). `agw doctor` has a **System plugins**
group listing every installed plugin, its description, and whether it is enabled.

See [docs/guides/resources.md](../docs/guides/resources.md#system-plugins) for the full model
(origins, the disabled-resource semantics, config-error deferral) and the upgrade note for configs
that relied on Azure, Proxmox, 1Password, or Claude Code before they became opt-in. Cloud platform
permissions, credentials, and safe cleanup are covered in [Using Amazon EC2](../docs/guides/aws.md),
[Using Azure Virtual Machines](../docs/guides/azure.md), and
[Using Google Compute Engine](../docs/guides/gcp.md).

### Mise (Polyglot Tool Manager)

Agentworks installs [mise](https://mise.jdx.dev/) by default on all VMs for managing CLI tools
(terraform, adr-tools, node, etc.) with optional lockfile-based integrity verification. See
[Using mise](../docs/guides/mise.md) for the full guide.

Set `mise_enabled: false` on a VM template to skip mise installation and setup.

### npm CLI packages

Admin and agent templates can select `npm_packages`, independently of mise. Native npm installs them
without sudo into each user's `~/.local` prefix and enforces `npm_min_release_age_days` (seven days
by default). `npm_enabled: false` skips npm setup. Provision a compatible Node.js/npm runtime
separately; npm 11.10.0 or newer is required. See [Installing npm CLI tools](../docs/guides/npm.md).

### Claude Code Plugins

Agentworks manages native marketplaces, plugins, and settings through explicit user-facet
integration activations. The same model serves administrators and agents. Enable the `claude` system
plugin and install the `claude` CLI (for example through `user_install_commands`) before selecting
it:

```yaml
apiVersion: agentworks/v1
kind: admin-template
metadata:
  name: default
spec:
  harness_integrations:
    claude-code:
      marketplaces: ["https://github.com/WayfarerLabs/nerftools#4.1.0"]
      plugins: [nerftools-default@nerftools]
```

Use `agw guide show concept-harness-integrations` for scopes, facets, activation and deferred
application, or read [the harness integration guide](../docs/guides/harness-facets.md). See
[native harness setup](../docs/guides/native-harness-setup.md) for settings policies and native
ownership and MCP entry cleanup, and
[the Claude setup migration guide](../docs/guides/migrating-claude-setup.md) for existing
declarations and stored instance overlays.

### Optional Apt / Install-Command Catalogs

The optional `apt` plugin owns the shipped apt sources and package sets. The optional
`install-command` plugin owns the shipped user install commands. Both are installed but disabled by
default, while core continues to own their kinds, validation, dependency ordering, runners, and
executors. Enable the matching plugin in `[plugins].system` before a template selects an entry. Run
`agw resource list --kind apt-package,system-install-command,user-install-command,apt-source` to see
what is available (or filter to any single kind), and add `--include-disabled` before enablement.
Reference entries by name from VM, admin, and agent templates. User-defined entries override a
same-named plugin row. A custom apt package that keeps a shipped apt-source dependency still needs
`apt` enabled, or must replace or remove that source dependency too.

An `apt-source` uses either a release-independent `spec.source` scalar or a release-keyed
`spec.sources` map. Use the map whenever a Debian codename appears in the stanza. Initialization
selects the entry for the VM's verified Debian release and fails before source mutation when that
mapping is absent.

Prefer template `apt`, `apt_packages`, `snap`, `mise_packages`, or `npm_packages` fields over a
custom install command. When an install command is necessary, its `command` is one logical shell
invocation written as a single-line YAML scalar, either plain or quoted, normally one maintained
package-manager or vendor entry point. Do not embed a script, block scalar, here-document,
multi-step installer, state machine, signature pipeline, or cleanup routine. The invocation must be
repeat-safe itself or use `test_exec`, `test_file`, or `test_dir` as reliable completion checks.
System install commands run as the VM admin, not root, and explicitly use `sudo` for privileged
work.

## VM Initialization

### Tailscale routes and node names

`agw vm create`, `agw vm reinit`, and `agw vm rekey` enable Tailscale subnet-route acceptance by
default. The command warns and lists the subnet routes currently reported to the VM. Later approved
routes are also accepted automatically; the list is an observation, not a reachability check. No
local-network overlap check is performed. Pass `--no-accept-routes` to any of these commands to
disable acceptance, including when it was previously enabled. This preference is applied by
initialization after the provisioning join, or after rekey; reinit changes it without logging out or
joining again.

`vm create` and `vm rekey` also accept `--hostname-prefix PREFIX`: the Tailscale node name becomes
`PREFIX-NAME`, or the bare VM name when the prefix is blank. The OS and platform hostname retain
their existing system-slug naming. A warning reports an assigned Tailscale name that differs from
the requested one, such as a collision suffix when an old device still holds the name.

**Existing VMs:** a rekey now requests the bare VM name by default. Update clients that address an
older system-slug MagicDNS name, or provide a prefix matching the name you want. Reinit changes
route acceptance but leaves the node name alone. These options apply to the current operation, not a
stored profile; repeat the opt-out or prefix on later invocations when needed.

VM creation follows a two-phase lifecycle tracked by separate status columns:

1. **Provisioning** (`provisioning_status`): one-time and platform-specific: create user, install
   system packages, add SSH key, install and join Tailscale. The platform runs these through a
   provider's boot payload or its own root channel (`limactl shell` for Lima, `wsl.exe` for WSL2,
   SSH to the public address for AWS, Azure and GCP, the QEMU guest agent for Proxmox), and always
   joins Tailscale through that channel. Core then connects over Tailscale SSH, records the host key
   and checks the VM contract; provisioning is complete only once that passes

2. **Initialization** (`init_status`): repeatable via `vm reinit`, over Tailscale SSH: configure apt
   sources, install apt packages, install snap packages, install mise, set shell, reconcile SSH
   authorized keys, run system install commands, write mise config, configure PATH, configure git
   credentials, sync dotfiles, fetch mise lockfile, run mise install when enabled, install npm
   packages, run user install commands for the admin user

Initialization converges template settings. `vm create` accepts a name, `--template`, `--spec`,
`--admin-template`, `--admin-spec`, and `--site`. Immutable hardware starts with the VM template and
may be refined by `--spec`; the admin user starts with the selected admin template and may be
refined by `--admin-spec`. `vm reinit` re-runs initialization using the current config and both
stored final layers; `--admin-template` and `--admin-spec` re-point the admin template and replace
or clear the admin layer. See [Instance specs](command-reference.md#instance-specs) for the exact
create and reinit surface.

Agentworks records the configured SSH identity only after a VM create, reinit or recover proves the
VM accepts it. It does not synthesize evidence for VMs created before this tracking was introduced.
Such a VM needs one successful `agw vm reinit NAME` before ordinary canonical SSH commands will use
it. If the configured key no longer works, or you changed it, `agw vm recover NAME` restores the
configured public key through the platform's own channel and records it once the VM answers over SSH
with it. On a cloud that channel is SSH with the same key, so use the provider's console or recreate
the VM when the VM refuses it.

Agentworks verifies each VM's SSH host key against its own per-VM store, never trusting a first
connection. A VM created before the store existed needs a one-time `agw vm import-host-keys --all`;
see [Host keys](command-reference.md#host-keys) and
[Upgrading to 0.20](../docs/guides/upgrading-to-0.20.md).

Debian distribution upgrades remain operator-led. After following Debian's release notes and
verifying provider-native recovery, run `agw vm confirm-release <name>` to inspect and explicitly
adopt the live release, then run the separate `agw vm reinit <name>` to converge release-aware
Agentworks state. See [Upgrading a Debian VM](../docs/guides/debian-vm-upgrades.md).

Passphrase-protected OpenSSH private keys remain supported: Agentworks reads the public identity
embedded in the private-key envelope without decrypting it or consulting a sibling public-key file.
Recognized encrypted legacy key formats that do not expose a public identity are reported as
unverifiable, not mismatched. SSH-agent identity selection is not part of this comparison contract;
the configured private-key path remains the identity source. Every Agentworks connection to a VM
runs in SSH batch mode and never prompts for a passphrase, so an encrypted key must be loaded in the
SSH agent first.

Required system packages, including `python3` for guest-side native setup and artifact helpers, are
installed on every platform during create and reinit regardless of template configuration. Failure
to install them stops initialization before dependent setup runs. These helpers use Python's
standard library and do not require pip or virtual environments.

Non-fatal initialization failures (optional packages, dotfiles) produce a `partial` status rather
than aborting. Fatal failures prompt for deletion or reinit. Use `vm describe` to view the full
event log, current VM and admin declarations, recorded lifecycle evidence, and structural drift. The
hardware evidence is the provisioning request associated with successful creation, not a provider
observation of realized hardware. Workspace, agent, and session `describe` commands show the same
current-declaration and stored-instance-layer facts without inventing lifecycle evidence those
operations do not record. Human describe keeps the complete current spec compact by omitting
per-leaf Value sources; JSON describe and template `resource show` retain full provenance.

## Shell Completion

Bash completions require `compopt` (Bash 4.0 or newer) and the standard bash-completion library
loaded in that shell, providing `_init_completion`. Install bash-completion with your system's
package manager and enable its loader in `.bashrc` before loading Agentworks completions. Common
loader paths are `/usr/share/bash-completion/bash_completion` and `/etc/bash_completion`. The CLI
itself still works from older Bash, including macOS's bundled Bash 3.2. For completions, open a
newer Bash with bash-completion loaded, or use Zsh, then install for that shell:

```bash
agw completion install
```

The shell is autodetected from `$SHELL`; pass `--shell {bash|zsh|powershell}` to override (or when
autodetection isn't unambiguous, e.g. on Windows). `completion install` writes the script to the
standard location for that shell. For PowerShell it also appends a dot-source line (`. "..."`) to
`$PROFILE`. For bash and zsh, if your rc file is missing the loader (`bash-completion` for bash,
`fpath=(~/.zfunc $fpath)` for plain zsh without a plugin manager), the installer prints a one-line
note telling you what to add.

The installer writes a script for the target shell; it does not check the version of your current
interactive shell. Loading the Bash script without `compopt` or `_init_completion` prints guidance
and returns a failure status, leaving existing completions intact.

With `errexit` (`set -e`), use conditional `eval` for optional loading; conditional `source` can
still terminate older Bash. The condition handles the script's failure without changing the caller's
shell options:

```bash
if eval "$(agw completion show --shell bash)"; then :; fi
```

To print the script without installing, use `agw completion show` (handy for piping into your own
config-management flow). To remove completions installed here, use
`agw completion uninstall --shell {bash|zsh|powershell}`. For PowerShell, uninstall also strips the
dot-source line the installer appended to `$PROFILE`; user-authored lines around it are left
untouched.

Completions include dynamic VM, vm-site, workspace, session, secret, and template name lookups.
`agw secret verify` completes registered secret names at every positional argument. Session start,
stop, and restart complete session names at every operand, including after batch options.
`agent reinit` likewise completes repeated agent names, VM filters, and template filters. Reinstall
completions after upgrading so all three shells recognize the current grammar.

## State

Schema 39 maps the old VM manual-stop flag to stopped intent and its false value to on-demand.
Legacy session/console targets remain null until explicit adoption; new creates record running.
Explicit VM start now selects running even for an already-live VM; use
`agw vm set-desired-state NAME on-demand` to return to permission-only activation. Missing required
workload secrets now prevent the entire deferred batch session start/restart instead of allowing
partially launched batches. These targets require no new config or sample setting.

All state is stored in `~/.config/agentworks/agentworks.db` (SQLite). Schema migrations are
forward-only and run automatically when a normal Agentworks command opens stale state. Before the
first migration statement, Agentworks announces the source and target versions on stderr and, by
default, completes an online snapshot. An interactive terminal asks
`Back up the state database before migrating?` with yes as the default. Automation uses
`[database] auto_backup_before_migration = true`; set it to `false` only when deliberately accepting
migration without that recovery point. `agw doctor` uses a WAL-aware read-only inspection and never
runs migrations. It reports malformed, orphaned, or newer-release instance records and compares
recorded VM SSH identities in one batch when current configuration is available. See the
[doctor JSON contract](command-reference.md#doctor-json-schema) for the machine-readable result.

Create a consistent on-demand snapshot, including committed WAL content, with:

```console
agw database backup
```

The command prints the completed backup path to stdout. Backups live in
`~/.config/agentworks/database-backups/` beside the live database. On-demand files use the
`agentworks-manual-...db` prefix and are never removed by automatic retention. Automatic
pre-migration files use `agentworks-pre-migration-...-vN.db`; only that category is pruned, keeping
the five newest automatic files. Unrecognized files in the directory are left alone.

If a selected automatic backup fails, migration does not start; the error explains how an
interactive retry can explicitly decline or how automation can use the documented opt-out. If a
migration itself fails, the error either prints an exact `agw database restore ...` command for the
completed pre-migration snapshot or states explicitly that no snapshot was selected.

Restore a selected snapshot with `agw database restore BACKUP_PATH`. The command validates the
backup, shows the backup and live paths on stderr, and asks before replacing the live database. Pass
`--yes` (or `-y`) for intentional non-interactive recovery. Restore does not first back up the
database it replaces and does not run schema migrations. If the restored snapshot is older, the next
ordinary command owns any forward migration. A backup from a newer schema is preserved but must be
restored by an Agentworks release that understands that schema. Before downgrading Agentworks,
restore a backup whose schema the older release understands; do not open newer state with the older
release first.

Restore also validates the schema's foreign-key declarations and rejects declared relationship
violations by default. If an inconsistent backup is the best available recovery source, `--force`
bypasses only the violating-row check and emits warnings before confirmation and after replacement.
It does not imply `--yes`, and `--yes` never hides the warnings. All other source validation remains
mandatory. Both endpoints must be regular files. Agentworks compares their path identities around
the SQLite opens, requires the observed identities to be distinct, and refuses endpoint changes that
remain observable. The open source and any existing destination stay fixed through confirmation.
After confirmation, SQLite copies to a private staged file, then Agentworks verifies the live path
before installing the completed stage. A destination replaced during the copy is left unchanged. An
absent destination is installed without overwriting a file that appeared there first. Replacing an
existing destination also takes the database-use lock held by writable Agentworks connections,
requires its WAL to checkpoint cleanly, and takes an exclusive SQLite writer lock. The use lock
remains held through installation so another Agentworks process cannot recreate WAL state in the
replacement gap. If other database work prevents that safe boundary, restore refuses after a bounded
wait so the operator can finish that work and retry.

SQLite may leave user-only `-shm` and zero-byte `-wal` coordination files beside a selected backup
after validation or restore. This is expected: the backup database remains unchanged, valid, and
retryable. Agentworks uses an ordinary read-only open here so committed WAL content is not ignored,
and it does not race SQLite by deleting those coordination files.

## Environment Variables

Secret values are read from the operator's shell via the `env-var` backend, which follows the
convention `AW_SECRET_<UPPER_SNAKE_CASE>` derived from the secret's name. The Tailscale auth key
(secret `tailscale-auth-key`) reads from `AW_SECRET_TAILSCALE_AUTH_KEY`; a secret-backed git
credential using its default reference (`git-token-<name>`) reads from `AW_SECRET_GIT_TOKEN_<NAME>`;
and so on. Override the convention per secret via the secret's `backend_mappings`
(`env-var: CUSTOM_NAME`).

`agw` takes every `AW_SECRET_` variable out of its own environment as it starts, keeping the values
for the `env-var` backend, so no program it runs (`ssh`, `limactl` and the host agent Lima leaves
running, `wsl.exe`, `op`, your editor) inherits one. A variable that a mapping names outside the
`AW_SECRET_` prefix is your own and is passed on like the rest of your environment. This covers
children only: the environment `agw` itself started with stays readable, for as long as it runs, to
your own user and to root (`/proc/<pid>/environ`, `ps eww`).

Use `agw secret list` to see the exact env var name for each declared or auto-declared secret, and
`agw secret describe <name>` for the full per-secret view (origin, usages, backend mappings,
resolution preview).

`AGW_MAX_NETWORK_LATENCY_SECONDS` is the extra time, in seconds, that a slow link needs on top of
deadlines sized for a fast one. It defaults to 0 and accepts 0 to 3600. A slow, high-latency link
(in-flight Wi-Fi, a Tailscale DERP relay) can make attach fail at "Verifying Tailscale
connectivity..." or a status read while plain `ssh` to the VM works; set the variable for that shell
or one command, for example `AGW_MAX_NETWORK_LATENCY_SECONDS=30 agw console attach my-console`, and
unset it once the link is back to normal.

A VM that really is unreachable takes about the allowance longer to report: the connectivity check
waits about four minutes plus the allowance, in fewer, longer attempts. An invalid value is an error
before the command does anything. The local listings shell completion calls ignore the variable, so
a bad value is reported by the next command that uses it
([`completions/README.md`](agentworks/completions/README.md)).
[`execution/README.md`](agentworks/execution/README.md) lists where the allowance applies and what
it leaves alone.
