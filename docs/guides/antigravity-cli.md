# Antigravity CLI sessions

The `antigravity` system plugin runs Google's standalone `agy` CLI as an Agentworks session. Core
provides the account, workspace and tmux runtime; the integration provides native setup, launch and
exact-conversation recovery.

## Enable and install

Add `antigravity` to the existing `[plugins] system` list in your Agentworks configuration. Enabling
the plugin makes its resources available. Select its installer through an agent template to install
the executable for that actual user. The bundled `example-antigravity` agent template uses the
official user installer, which installs `agy` under `~/.local/bin`, and activates the Antigravity
user facet so artifacts routed to the user are delivered.

```sh
agw resource list --kind harness-integration --include-disabled
agw resource explain harness-integration/antigravity
agw agent create agy-agent --vm my-vm --template example-antigravity
agw agent shell agy-agent
```

Use an existing VM in place of `my-vm`. Inside the agent shell, run `agy` and complete native Google
sign-in directly. Exit the CLI and shell when finished. Provisioning does not sign in or wait for
interactive consent. The executable and its Python support must be available on the actual launch
target; readiness checks that user's login and interactive shell environment.

With an existing workspace `my-workspace`, start a session:

```sh
agw session create agy-work --workspace my-workspace --agent agy-agent \
  --template example-antigravity-default
agw session attach agy-work
```

## Authentication

Authentication belongs to the actual workload user. An administrator's login does not authenticate
an agent account. Use native Google OAuth for subscription access, including supported remote SSH
sign-in. The CLI's `agy acp --login` helper can complete sign-in through the terminal without
starting an ACP server. Paste login codes only into that terminal, never into resource manifests or
logs.

Agentworks does not copy credentials between accounts, rewrite native login state during session
launch, or automatically log out. Native account eligibility, quotas and credit settings remain
Google's controls. Review them in the native client.

For API-key access, the native CLI requires `modelProvider: gemini` in its user settings as well as
`GEMINI_API_KEY` in its runtime environment. Supply the key through Agentworks environment/secret
declarations for the consuming user or session. Keep the settings mapping source non-secret. API-key
usage is a separate provider route from subscription OAuth. See Google's
[authentication guide](https://antigravity.google/docs/install).

## Session configuration

The bundled posture examples are `example-antigravity-default`, `example-antigravity-auto`, and
`example-antigravity-yolo`. Ordinary mode explicitly uses the native empty mode value; Auto requests
native `auto`; the yolo example explicitly enables permission bypass. Native Auto and sandbox
availability can depend on the account and target. Agentworks does not enable permission bypass when
either is unavailable.

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: my-antigravity
spec:
  inherits: [example-antigravity-default]
  harness_integration:
    name: antigravity
    reasoning_effort: high
    sandbox: true
    initial_prompt: Inspect the repository and describe its test workflow.
    extra_args: [--add-dir, "${agw:workspace_dir}/../shared"]
```

`model`, `reasoning_effort`, `mode`, and `agent` are optional native strings. The installed CLI owns
their accepted values. Omitted model and effort preserve native preferences. `sandbox` is an
optional boolean; `dangerously_skip_permissions` requires an explicit true value to request bypass.
`initial_prompt` is submitted only for a fresh conversation.

`extra_args` is an argv list. A child template replaces its parent's list. Context references render
before shell quoting, so replacement values remain literal argument data. Managed conversation
selection, headless/remote execution, known native subcommands and callback-settings overrides are
reserved. Use `--flag=value` for a literal flag value matching a reserved command. Use the modeled
fields for managed behavior. Compatible additional flags remain available without an Agentworks
release.

There is no Agentworks `goal` field for this integration. Use native `/goal` interactively when
needed; native startup goal dispatch has not been verified.

## Continuation and recovery

Create and force-new start a fresh native conversation. Normal start/restart resumes the exact
recorded native ID when its saved state exists. It starts fresh only for confirmed absence. Strict
resume requires an exact binding and valid saved state before replacing the current runtime:

```sh
agw session restart agy-work --resume-only
agw session restart agy-work --force-new
```

An unreadable recording, corrupt database, ID mismatch or unrecognized native schema is an error,
not permission to select a different conversation. Check the reported state under the actual user's
home. Use explicit force-new if you choose to abandon that binding; it retains old native
conversation history. Agentworks never selects the latest conversation in a shared workspace.

The integration uses an invocation-only title callback and private per-run records under
`~/.agentworks/antigravity/`. It preserves an existing native title command and leaves shared
preferences unchanged. Old callbacks write only to their old run. Repeated launches prune
recognizable obsolete records. Session deletion can retain the final small support directory;
removing the user home removes it. Native conversation databases remain under
`~/.gemini/antigravity-cli/conversations/`. Callback transcript paths and conversation-summary
counts are not used to establish that a conversation can resume.

## Native setup and artifacts

Activate the `antigravity` user or workspace facet explicitly to deliver native artifacts.
Antigravity has no session carrier, so inputs that reach the session produce warnings instead. The
bundled `example-antigravity` template activates the user facet. The user facet also accepts a
generic JSON settings mapping:

```yaml
apiVersion: agentworks/v1
kind: agent-template
metadata:
  name: my-antigravity-agent
spec:
  inherits: [example-antigravity]
  harness_integrations:
    antigravity:
      settings:
        source: ~/.config/agentworks/harness/antigravity.json
        strategy: merge-preserve
```

Create that workstation source before setup. Settings map to
`~/.gemini/antigravity-cli/settings.json`. They are separate from user customizations in
`~/.gemini/config/` and MCP in `~/.gemini/config/mcp_config.json`. Workspace customizations use
`.agents/`, with MCP in `.agents/mcp_config.json`. There is no Antigravity-specific home override.
Removing the settings mapping retains its current native values.

Hints and rules use native `always_on` activation. Rendered rule files above 24,000 bytes defer.
Native includes and aggregate context budgets still apply; the CLI can replace inline rules with
file pointers. Skills retain their complete packages; unsupported activation metadata, including
`allowed-tools`, `paths`, `user-invocable` and `disable-model-invocation`, defers the skill. Agents
use native Markdown definitions and accept `native_options.antigravity` fields `model`, `tools`,
`mainAgent`, `subagent`, and `commandExecutionPolicy`. Native string choices remain open.
Unsupported metadata, discovery policy or placements defer explicitly. Native manifest exclusions
and higher-priority catalogs can prevent registration; writing a file alone does not prove effective
discovery. Inspect reported deferrals before assuming an artifact is available. Workspace setup
cannot establish every future account's personal discovery policy. When Agentworks starts a new
native process, it also checks confirmed ancestor registrations against that launch user's
CLI-priority skill roots and personal discovery manifests. It reports shadowing, exclusions or
visibility it cannot verify, preserving native precedence and existing files. Complex external or
inherited discovery manifests are not resolved by this adapter.

Stdio MCP environment references forward only their namesake parent variable by native inheritance;
literal environment assignments remain literal. HTTP header environment references defer the
connection because native interpolation was not established. Agentworks does not resolve secrets
into these shared native documents. MCP registration does not install, authenticate or connect a
server. Existing ownership, conflict and guarded retirement behavior applies; see
[native harness setup](native-harness-setup.md#mcp-registrations).

VM artifacts defer to a supported later scope. Session artifacts remain unhandled with explicit
warnings. This integration advertises no session carrier.

## Native user plugins

Select packages in the administrator or agent template's user facet. Each package installs for that
account under `~/.gemini/config/plugins/<manifest-name>/` and can affect every workspace where the
account uses Antigravity. Add the selection to the template's `spec`.

```yaml
harness_integrations:
  antigravity:
    plugins:
      - ./native-tools
      - stripe@antigravity-plugins-partners
```

Create `native-tools` in the actual guest user's home before setup. Local directories can use an
absolute path or an explicit `./`, `../` or `~/` prefix. Place any `..` components before the first
directory name, as in `../../shared/tools`. A native package needs `.antigravity-plugin/plugin.json`
or `plugin.json`. The nested manifest takes precedence. A checkout's root `.git` entry stays outside
the installed package. GitHub repositories use `https://github.com/<owner>/<repository>`, optionally
ending in `.git`. Private repositories require working non-interactive Git access in the selected
account. For repositories using Git LFS, configure the guest account to download file contents on
clone. For a local checkout with unresolved pointers, run `git lfs pull` there before setup. Keep
credentials out of source strings.

Bare catalog names select `antigravity-plugins-official`. Qualify names with
`@antigravity-plugins-official` or `@antigravity-plugins-partners` to select either built-in catalog
explicitly. Agentworks downloads the selected public archive from Google's published feed, checks
its SHA-256 and manifest identity, and gives the captured directory to `agy plugin install`. This
checks the publicly available package. The signed-in catalog can have a different selection. Plugin
runtime, authorization and configuration use the actual user's native Antigravity settings. A plugin
requiring variables can install disabled. Open `/plugin` as that user, complete configuration and
retry setup.

Selection lists append and deduplicate across template layers. Omission and `[]` inherit.
`plugins: null` clears inherited selections. Equivalent guest path spellings select the same
installation. GitHub owner and repository names are case-insensitive. For equivalent repository
URLs, setup passes the first declared spelling to Git so the account's URL-specific settings apply.
Antigravity creates package directories under the guest account's umask and inherited access rules.
After Antigravity acknowledges an install, setup verifies the complete tree, including each file's
contents and executable bits, then records the installed directory and file executable bits for
future checks. Setup retains intact owned packages without fetching moving sources again. Recovering
from a lost install reply or adopting an existing enabled package also requires its directory
executable bits to match the captured package. A conflicting or edited package stays in place.
Inspect the package directory and its entries in `~/.gemini/config/import_manifest.json` and
`~/.gemini/config/config.json` before retrying. Running `agy plugin list --json` can remove another
plugin's import registration if its package directory is missing. Setup checks each registered name
for a real directory under the personal plugins root before listing packages. A missing or
redirected directory makes setup incomplete. Restore it or reconcile its registration before
retrying. A recreated account needs fresh ownership evidence.

Removing a selection, withdrawing the integration, or changing sources for the same native name can
uninstall the owned package. Native uninstall removes that plugin's import registration and its
entire per-plugin configuration, including saved variables. Setup runs `agy plugin validate` on the
captured replacement before withdrawal. Replacing the source starts with fresh configuration. Setup
confirms package, inventory and metadata cleanup before recording withdrawal. If the package
disappears with metadata remaining, inspect its entry in the native plugin UI and reconcile it
before retrying. Finish other App or CLI plugin changes before setup. Native install and uninstall
offer no atomic guard against changes between inspection and mutation.
