# Resources: YAML Manifests, TOML, and the Registry

How agentworks models the things you declare: secrets, templates, git credentials, apt /
install-command entries, and how to work with them day to day.

This guide describes the system as it stands. If you are moving a host from 0.13 to 0.14, the
one-time rewrite that release asks for (retired TOML resource sections, the capabilities that became
opt-in plugins, the manifest validation that tightened) is in
[upgrading-to-0.14.md](upgrading-to-0.14.md).

## The split: config vs resources

`~/.config/agentworks/config.toml` is for **settings**: your identity (SSH keys), paths, CLI
defaults, and the secret source chain (`[secret_config].sources`). Settings configure your install;
they are not named, referenceable entities.

**Resources** are the named things in the dependency graph. Declared resources include a `secret`
called `npm-token`, a `vm-template` called `dev`, or a `git-credential` called `github`. Live
resources are the VMs, workspaces, agents, sessions, and consoles recorded in the state database;
"live" means database-backed, not necessarily running. Both forms are identified by `kind` + `name`
and participate in the same finalized graph.

Resource commands inspect the declared catalog, while each operational group owns its live rows:

```bash
agw resource list                       # declared resources, all kinds and origins
agw resource list --kind secret         # one kind
agw resource show vm-template/dev       # one complete focused resource card
agw graph show vm-template/dev          # traverse declared and live relationships
agw resource kinds                      # every kind: category, counts, purpose
agw agent list                          # database-backed live agents
```

Declared resources come from four origins: **operator-declared** (you wrote them, as YAML
manifests), **built-in** (shipped with agentworks and inseparable from it, e.g. the `env-var` and
`prompt` secret backends), **auto-declared** (the framework filled in a referenced-but-undeclared
resource, e.g. the `tailscale-auth-key` secret or `git-token-<name>` secrets), and **system-plugin**
(contributed by an installed system plugin, regardless of whether its rows are enabled; see "System
plugins" below). Filter by origin with `agw resource list --origin operator|auto|builtin|plugin`.

Registry construction collects declared publishers and a value-free projection of database-backed
live resources before one finalization pass. A live resource's dependencies come from its selected
template plus any persisted instance spec, so a secret referenced only by an agent's instance spec
is still auto-declared and visible to the ordinary secret and graph inspection commands. Creating
commands apply the same rule to pending resources before mutation; a failed creation publishes
nothing durably.

`USED BY` retains the established per-kind inspection meaning. Template and site rows report their
direct live owners, while secret rows report sessions whose currently declared environment reaches
the secret. A launch uses the `env` each scope last applied, which can still name a secret that no
declaration does, so check `agw env show` before deleting a secret's value. Kinds without an
established live-instance projection show `-`. Use `graph show --direction dependents` for the
complete direct topology, including an agent whose persisted instance spec is the only declaration
that names a secret.

`agw resource show KIND/NAME` is the focused view of one concrete registry row. For a declarable
resource it combines the exact matching `resource list` facts with full stored readiness, direct
dependencies and dependents, the stable per-kind `USED BY` projection, the checks `doctor`
attributes to that resource, and a normalized manifest with loaded defaults and JSON-native values.
The relationship slice stops after the edges touching the row; use `graph show` to traverse farther.
The focused diagnostics do not replace the fleet-wide `doctor` report. Capability resources have no
declaration, so their declaration is null.

For `vm-template`, `admin-template`, `workspace-template`, `agent-template`, and `session-template`,
the focused view also shows the fully resolved spec and path-based provenance. Each surviving value
is marked as defaulted, inherited, declared, or overlaid as applicable. Composite containers merged
from several layers report their truthful child paths. This is the pre-mutation view to use when you
need to know the effective VM CPU, memory, disk, or swap before creating it.

The normalized declaration does not preserve source comments, source key order,
omitted-versus-defaulted distinctions, or merge inheritance. Use `resource explain` for accepted
fields, `resource edit` for the declaring file, and `secret describe` for secret-specific mapping
and resolution preview.

## Declaring resources: YAML manifests

Declare resources as YAML files under `~/.config/agentworks/resources/` (next to `config.toml`).
Every `*.yaml` / `*.yml` file in that directory tree is loaded automatically whenever a command
needs resources: there is no `apply` step and no persisted state to reconcile. File names and layout
are entirely your choice: one file per resource, one per kind, or one for everything all work the
same.

Each document uses a Kubernetes-style envelope:

```yaml
apiVersion: agentworks/v1
kind: secret
metadata:
  name: npm-token
  description: npm registry token
spec:
  backend_mappings:
    env-var: NPM_TOKEN
```

- `kind` is the lower-kebab resource kind (`secret`, `vm-template`, `session-template`,
  `git-credential`, `apt-package`, ...).
- `metadata` carries the framework-uniform fields: `name` (required; `/` is not allowed in resource
  names), `description` (stored and shown for every declarable kind), and `expires` (optional, a
  date or an RFC 3339 timestamp; validated but not yet acted on). One kind accepts only
  `name: default` for now: `named-console-template` is an ordinary multi-instance kind in the
  framework, but no command can select a named instance yet, so a named declaration would be dead
  config (issue #165 adds the selector).
- `spec` carries the kind-specific fields, validated against that kind's declared model. The split
  is strict in both directions: a metadata field written inside `spec` is refused (it would silently
  override the envelope), and a `spec` key the kind does not declare is refused too, with a message
  naming the fields it does.
- Multiple documents per file are separated with `---`.

`agw resource sample vm-template` prints a commented starter for one kind (`--all` for every kind);
`--write <file>` saves it under the resources directory instead. Samples are fully commented out:
delete one leading `#` from each DOCUMENT line to activate the parts you want. A saved file also
opens with a `# yaml-language-server:` line, which is an ordinary comment and stays one;
uncommenting that would turn it into a key the loader rejects. Writing a second kind into a file
that already has content appends it under a commented `#---`, which is a document line like any
other: uncomment that too, or the new document's keys merge into whatever precedes them.

The sample is rendered from the same declaration the loader validates against, so it always matches
what the kind actually accepts. Everything in it is commented, but at two depths, and the one `#`
you delete is what tells them apart: a required field carries a single `#` and becomes a live
document line, while an optional field carries two and stays an ordinary comment at its own indent,
with its type, its default or an example, and what it is for. So one uncomment pass over the file
gives you a document that loads, carrying exactly the required fields; then delete a second `#` from
each optional field you actually want. Where a field selects a capability (a vm-site's `platform`),
one implementation is written out and the rest are named beside it.

`agw resource explain` is the same information without a document to edit:

```bash
agw resource explain vm-site               # every field of a kind
agw resource explain vm-platform           # the platforms this build has
agw resource explain vm-platform/aws-ec2   # one platform's own config
```

It reads no config and builds no registry, so it answers on a host whose `config.toml` does not
load, and it documents a capability whose plugin is not enabled yet.

It also answers for every arm of a tagged table, which a sample cannot: where the arms are
capabilities it names each one and gives its address (`agw resource explain vm-platform/wsl2`), and
where they are not (a lima site's `placement: {mode: local}` against `{mode: ssh, host: ...}`) it
shows each arm's own fields under that arm, because no other command reaches them.

`agw resource edit KIND/NAME` opens the manifest declaring a resource in `$EDITOR`.

## Editing manifests with schema support

Agentworks emits JSON Schema (draft 2020-12) for manifests, so a schema-aware editor gives you
completions, hover documentation, and live diagnostics as you type, including for kinds and
capabilities a plugin contributed.

```bash
agw resource schema                    # the any-kind schema, to stdout
agw resource schema vm-template        # one kind's
agw resource schema --install            # the whole set, into resources/.schema/
```

Files that agentworks writes for you already carry the association, as a modeline on their first
line:

```yaml
# yaml-language-server: $schema=.schema/vm-template.schema.json
```

`agw resource sample --write` stamps it on the files it CREATES, and writes the schemas alongside so
the reference resolves. Writing into a file that already exists never INSERTS a line, and what
happens depends on whether one is there already:

- **No modeline?** Nothing is added. A modeline has to be the first line, and inserting one would
  shift every line number you already know. To get the association on a manifest you wrote by hand,
  add that line yourself (`agw resource schema --install` first, so the file it names exists).
- **A modeline already there?** It is rewritten in place, which moves no line at all. A file created
  for one kind names that kind's schema; append a second kind to it and it is no longer a one-kind
  file, so the line is restamped to `manifest.schema.json`, the any-kind schema. Leaving it on the
  first kind's would have your editor check the new document against the wrong shape and underline
  configuration that loads, which is the failure this association exists to prevent.

The schema describes THIS host: a capability from a plugin appears in it once the plugin is
installed, so re-run `agw resource schema --install` after installing one. The schemas are generated
artifacts; `.schema/` is a dot-directory, so the manifest loader never reads what is in it.

**Setting up an editor.** In VS Code (or any editor with a YAML language server), install the
[YAML extension](https://marketplace.visualstudio.com/items?itemName=redhat.vscode-yaml), open a
manifest under `~/.config/agentworks/resources/`, and you should see completions on `spec` keys and
hover text on each field. To confirm it is really working: change a `spec` key to a name the kind
does not declare, and the editor should underline it immediately. If nothing happens, check that the
first line of the file is the modeline and that the path it names exists.

What the editor checks is a deliberate subset of what loading checks. Everything it flags is a real
error, but agentworks also applies rules the emitted schema does not carry (cross-field validators,
name character rules, whether a capability is registered on this host at all), so a manifest with no
editor diagnostics can still fail to load. The direction is on purpose: a schema that under-reports
costs you a squiggle, while one that over-reports would underline valid configuration.

**The schemas target YAML 1.2**, because that is the version every schema-aware editor parses. The
loader is PyYAML, which is YAML 1.1, and the two versions disagree about three things a manifest can
hold:

- **`yes` / `no` / `on` / `off` are booleans to the loader and plain strings under 1.2.** The
  emitted schemas accept both, so `verify_ssl: no` is not underlined. The cost is that a QUOTED
  `"no"` is accepted by the schema too, and the loader refuses it: once parsed, the two are the same
  string and nothing in the schema can tell them apart. That is the under-reporting direction, so it
  is a squiggle you do not get rather than one you get wrongly. `explain` warns about the quoted
  spelling on every boolean field.
- **1.1 knows more integer spellings than 1.2 does.** Underscore separators (`memory: 8_192`),
  sexagesimal (`1:30`), binary (`0b1010`) and signed hex (`+0x1F`) are integers to the loader and
  plain strings under 1.2. The emitted schemas accept both, so none of them is underlined. Two edges
  are worth knowing about, because neither is something a schema can reach:
  - A LEADING ZERO means octal to the loader and nothing at all to your editor: `memory: 010` loads
    as 8 while your editor reads 10. Both are integers, so no squiggle is possible in either
    direction. Write `10` or `8`; there is no reason to lead with a zero here.
  - `0o17` and `1e3` go the other way. Your editor reads them as numbers, the loader reads them as
    strings, and values are not coerced, so loading fails on a line the editor was happy with.
- **A bare `expires: 2027-01-01` is a date to the loader and a string under 1.2.** This one is not
  expressible: JSON Schema's types are JSON's, and a date is not among them, so no schema can be
  written that a YAML 1.1 checker would accept here. Under 1.2 it is a string and validates cleanly,
  so it costs nothing in a real editor. Quote it (`expires: "2027-01-01"`) if you ever point a 1.1
  validator at your manifests; the loader takes the quoted form too.

## Git credentials

A `git-credential`'s `spec.provider` is one tagged table. Its `name` selects the provider
capability; the remaining keys are that provider's complete configuration. Use
`agw resource explain git-credential-provider/NAME` for the installed field reference.

Both shipped providers require a structured `source`. GitHub accepts `secret` or `gh-cli`; Azure
DevOps accepts `secret` or `az-cli`. Only the secret arm's inner `secret` reference defaults to
`git-token-<credential name>`.

```yaml
spec:
  provider:
    name: github
    source: { mode: gh-cli }
    owner: example-org
```

CLI sources use the target user's already-authenticated CLI identity and acquire a fresh credential
when Git asks for it. They do not install or authenticate `gh` or `az`. Enabled runup checks command
presence and read-only authentication health, but warns without blocking helper installation. The
target user owns and may change that active identity, so verify it after authentication changes.
Secret sources retain their provider-owned optional runup validation and install the final
username/password privately.

GitHub `repos` scopes an exact `owner/repo`, while `owner` covers its repositories. A GitHub
credential with neither is the host default. Azure DevOps always scopes to its configured
organization under `dev.azure.com`. The generic helper selects the longest segment-aware path
prefix; every exact duplicate scope fails initialization, including duplicate host defaults.

Admin and agent initialization rebuilds the complete Agentworks-owned credential state every time,
including removing it when no credentials remain. Add credential names to the appropriate
admin-template or agent-template and reinitialize that VM or agent. Remotes stay plain HTTPS and are
never rewritten.

## VM sites and platforms

Where VMs are created is declared as `vm-site` resources: "a configured place to create VMs". A site
pairs a **platform** (the capability: the code that runs VMs on one backend kind) with that
backend's configuration, as one tagged table:

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: azure-dev
spec:
  platform:
    name: azure-vm
    subscription_id: "..."
    resource_group: agentworks-vms
    region: eastus2
    auth: { mode: ambient }
```

Google Compute Engine uses the same tagged site shape:

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: gcp-dev
spec:
  platform:
    name: gcp-gce
    project_id: agentworks-dev
    zone: us-central1-a
    auth: { mode: ambient }
```

See [Using Amazon EC2](aws.md), [Using Azure Virtual Machines](azure.md), and
[Using Google Compute Engine](gcp.md) for provider permissions, credentials, network prerequisites,
and safe cleanup behavior.

- `spec.platform` is one table: its `name` key names a `vm-platform` capability row and the
  remaining keys are that platform's configuration, validated by it (unknown keys are errors).
  `agw resource explain vm-platform` lists the platforms this build has, including any that arrive
  with an opt-in [system plugin](#system-plugins); `agw resource explain vm-platform/<name>`
  documents one platform's own fields. A platform needing no config is just
  `platform: {name: wsl2}`. A lima site says where `limactl` runs: `placement: {mode: local}` on
  this machine, or `placement: {mode: ssh, host: user@host}` over SSH.
- The `lima-local` and `wsl2` sites ship built in, `lima-local` on `placement: {mode: local}` and
  `wsl2` on no config at all. Like every site they register on every host and report not-ready where
  this host lacks what they need (wsl2 is Windows-only; a local Lima site needs `limactl`); a
  not-ready site still appears marked in `agw resource list`, `agw doctor` reports the reason, and
  using it is an error. Their names are reserved. A site named after a platform must declare that
  platform.
- Consumers name sites: `agw vm create --site`, `defaults.site` in config.toml, and each VM row's
  `site`. Templates deliberately carry no site: placement is per-host, never template state.
- Site config secrets ride the standard secret machinery: a platform that needs a credential names
  the secret holding it in its own config, defaulting to a well-known name when you leave the field
  out (a Proxmox site's API token is the `proxmox-token` secret unless `token_secret` says
  otherwise). Those secrets are auto-declared and resolved through the configured source chain like
  any other, and `agw resource explain vm-platform/<name>` shows each platform's secret fields with
  their default names.
- **Azure, AWS, and GCP sites say how they authenticate, in a tagged `auth` table that defaults to
  ambient.** `auth: {mode: ambient}` is the declared default, so omitting the table means it: the
  host's own credential chain (for Azure, `az login` / `AZURE_*` / managed identity / browser
  fallback; for AWS, environment, shared config, instance profile, SSO; for GCP, Application Default
  Credentials), which is what each wrapped SDK does when told nothing.
  `auth: {mode: service-principal, ...}`, `auth: {mode: access-key, ...}`, and
  `auth: {mode: service-account, ...}` name an explicit identity. An explicit identity is used and
  only it, so a rejected or expired credential fails the command rather than falling back to the
  ambient chain. The same shape reads back out: an `ambient` site declares no secret and shows no
  secret edge, a credential arm declares exactly the one secret it names, and `agw doctor`'s site
  row shows the resolved mode (`platform azure-vm (auth: ambient)`) whether it was written or
  defaulted. Lima's `placement` works the same way, defaulting to `{mode: local}`. Proxmox has no
  mode selector at all: it has one authentication shape, so it keeps its required token fields,
  which is the pattern (a default where the underlying tool has an ambient notion, required fields
  where it does not).
- The cloud and datacenter platforms ship as opt-in system plugins, so a site that names one is
  not-ready with an "enable plugin `<name>`" hint, and refused at use, until you list that plugin in
  `[plugins] system`. The `azure-dev` example above is not-ready until you set
  `[plugins] system = ["azure"]`. `agw doctor` lists every installed plugin and whether it is
  enabled, and `agw resource explain vm-platform/<name>` says which plugin a platform arrives with.

## Harness integrations

See [harness facets](harness-facets.md) for VM, user, and workspace integration activations,
explicit selection, ownership, and session prerequisites.

What a session runs is declared as a **harness integration**: the Agentworks capability (registered
code) that knows how a particular harness or shell is started, restarted, and what executables it
needs. A session template pairs an integration with its configuration in one tagged table, exactly
the way a vm-site pairs a platform with its config:

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: htop
  description: Live process monitor
spec:
  harness_integration:
    name: shell
    command: htop
    required_commands: [htop]
```

- `spec.harness_integration` is one tagged table: its `name` key names a `harness-integration`
  capability row, and the remaining keys are the config block that integration owns and validates
  (unknown keys are errors). Every effective session template must select an integration explicitly
  or inherit a selection. The built-in `default` template explicitly selects `shell`; omission alone
  is not a shell fallback.
- `agw resource explain harness-integration` lists the integrations this build has, and
  `agw resource explain harness-integration/<name>` documents one integration's config field by
  field. That is the reference; what follows is what an operator wants to know beyond the fields
  themselves.
- Shell `command` and `resume_command` fields and native `extra_args` support `${agw:NAME}`
  references, including `${agw:session_name}` and `${agw:workspace_dir}`. Native extra arguments
  render before shell quoting; prompt, profile, and model fields remain literal. See the
  [runtime context reference](../arch/runtime-context.md) for names, availability, and quoting.
  Shell command fields and session-scope plaintext env temporarily accept two deprecated brace
  aliases; the reference documents their replacements and removal release. Use the namespaced form
  in new definitions.
- The integration-plus-config pair inherits as a unit. A child restating the same integration uses
  that integration's config model to merge with the parent: objects and mappings recursively merge
  by key, lists append unequal items and deduplicate equal items, and incoming scalars replace prior
  values. Individual model fields can declare replacement instead, such as the `extra_args` fields
  on `claude-code`, `codex`, `grok-build`, and `antigravity`; the field reference marks these
  exceptions. A child naming a _different_ integration starts fresh. `env`, `inherits`, and the
  description merge as usual.
- `agw graph show harness-integration/<name>` is the other half: the integration's declared and live
  relationships, rather than the fields it accepts.

The `claude-code` integration runs Claude Code as the session. It ships as the opt-in `claude`
system plugin (see "System plugins" below), so a `session-template` naming it still lists ready, but
creating a session on it is refused with an "enable plugin `claude`" hint until you set
`[plugins] system = ["claude"]`. It selects the launch-and-resume conventions in one table instead
of restating command strings: `session create` starts a new Claude conversation, while
`session start` and `session restart` resume the bound conversation when its transcript still exists
(and ordinarily launch fresh when no transcript exists):

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: claude
  description: Claude Code session
spec:
  harness_integration:
    name: claude-code
    permission_mode: acceptEdits
    reasoning_effort: high
    goal: Finish the migration with focused tests passing
    initial_prompt: Start by inspecting the current failures
    agent: reviewer
    append_system_prompt: Keep the change focused and verify the result
    vim_mode: true
```

- Its config is all optional, and every field is documented by
  `agw resource explain harness-integration/claude-code`. What the reference cannot tell you: the
  `permission_mode`, `model`, and `reasoning_effort` values are not validated here, because their
  choices are Claude's and move between releases. The installed Claude version decides whether a
  value fails, falls back, or has model-specific behavior. Agentworks captures a fail-loud launch
  when the workload exits immediately; a Claude warning or fallback remains Claude behavior.
- The only requirement checked on the launch target is that `claude` is installed. The chosen action
  (resume vs new session) is announced in the pane on start, so it is never silent.
- Remote Control needs a Claude subscription login and any organization-level enablement Anthropic
  requires; API-key authentication and a `claude setup-token` token do not support it. Vim mode and
  the terminal bell are passed as session-local settings, so they do not rewrite the launch user's
  shared Claude configuration. The terminal ultimately decides whether a bell is audible, visual, or
  ignored.
- `reasoning_effort` forwards an effort choice to Claude for the session. Consult the documentation
  for the Claude version and model on the launch target for the current choices and fallback
  behavior.
- `goal` and `initial_prompt` describe a fresh Claude conversation. Agentworks submits `goal`
  through Claude's native `/goal` and sends `initial_prompt` as the first input. Claude exposes one
  startup input, and setting `/goal` starts that first turn, so when both fields are present the
  initial prompt is included as guidance in the goal directive. These inputs also apply when the
  stored Agentworks session id no longer has a Claude transcript and the integration has to launch
  fresh. They are not replayed when Claude resumes a real transcript.
- `agent` and `append_system_prompt` are native per-process controls. Agentworks forwards them on
  every Claude launch, including a real resume, so the resumed process retains those settings. The
  flags, startup parser behavior, and `/goal` composition were checked locally with Claude Code
  2.1.231; Claude still owns agent discovery and validation.

A session whose user never signs in to Claude interactively needs a token, and waits at Claude's
first-run setup and folder-trust dialog until someone attaches unless both are answered ahead:

```yaml
apiVersion: agentworks/v1
kind: secret
metadata:
  name: claude-oauth-token
  description: Long-lived Claude Code token from claude setup-token
---
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: claude-unattended
  description: Claude Code session for unattended use
spec:
  harness_integration:
    name: claude-code
    skip_onboarding: true
    trust_workspaces: true
    auth:
      oauth_token: claude-oauth-token
```

- Run `claude setup-token` where you can sign in, and store the token it prints in the secret.
  Agentworks hands it to this session's process environment as `CLAUDE_CODE_OAUTH_TOKEN`, over any
  value the session's `env` gives that name. It is in no command line, no other session of the agent
  and no Agentworks record.
- `trust_workspaces` lets Claude load a repository's own settings and hooks, which can run commands,
  without asking. Turn it on only for repositories you trust. At each launch it trusts the workspace
  folder. Claude may still ask when the workspace is a folder inside a larger repository, or is
  itself a linked worktree. Folders already trusted stay trusted after you turn it off; to withdraw
  one, set its `hasTrustDialogAccepted` to `false` in the launch user's `~/.claude.json`, or
  `<CLAUDE_CONFIG_DIR>/.claude.json` when that variable is set.
- `skip_onboarding` marks Claude's first-run setup complete for the launch user, and that also stays
  after you turn it off. Both fields work without a token too, for a user who signed in once and
  opens new workspaces.
- Claude can still stop at other startup questions, which Agentworks does not answer:
  - The Bypass Permissions warning, when `permission_mode` is `bypassPermissions` (as in the
    `example-claude-yolo` template) or `extra_args` has `--dangerously-skip-permissions`. To accept
    it ahead, put `"skipDangerousModePermissionPrompt": true` in the settings document that the
    user's `claude-code` activation imports with
    [`settings`](native-harness-setup.md#settings-mappings).
  - MCP servers in a repository's `.mcp.json` that the user has not approved.
  - `CLAUDE.md` imports of files outside the folder Claude starts in.
- A `claude setup-token` token cannot use Remote Control, and Claude ignores it under `--bare`, so a
  template that combines the token with `remote_control: true` or with `--bare` in `extra_args` does
  not load. A launch warns when the session's environment sets a variable that can keep Claude from
  using the token, such as `ANTHROPIC_API_KEY` or `CLAUDE_CODE_USE_BEDROCK`.
- The token belongs to the session template, so agents that need different tokens need different
  templates. A child template can set its own `auth` over a shared parent.

Claude can background a conversation under another UUID, including after the left-arrow agents
shortcut is pressed while a tool is running. Agentworks checks explicit `continued-in` records and
`parkedJobId` links before launching Claude. If a full candidate UUID is known, start or restart
refuses and prints the pinned UUID, candidates, and a recovery setting. It never selects a branch by
recency or follows a continuation automatically. An explicit `--force-new` still requests a new
conversation without inspecting the old pin.

To adopt a known conversation on an existing session, replace its instance spec with the recovery
setting. `--spec` takes inline JSON and is supported only for one named session:

```sh
agw session restart work --spec \
  '{"harness_integration":{"name":"claude-code","force_uuid":"af0980f9-1111-4222-8333-444444444444"}}'
```

Supplied `--spec` replaces the **complete instance spec**, rather than merging into its previous
values. Inspect `agw session describe work --output json` and retain any other desired instance
fields in the replacement. The selected session template continues to supply inherited defaults. Do
not set `force_uuid` on a template: the shared instance-only rule rejects it there.

After adoption, remove `force_uuid` by supplying the complete instance spec without that field. If
recovery was the only instance override, clear the entire instance spec on the next restart:

```sh
agw session restart work --spec '{}'
```

`{}` clears all instance overrides, including any environment or artifact selections. To keep those
overrides, include them in the replacement instead. Omitting `--spec` retains the stored instance
spec; `session start work --spec ...` supports the same replacement and clearing rules. A new
session can adopt an existing conversation through `session create ... --spec ...` as well.

Use a UUID from the refusal or inspect `claude agents --json` on the launch target as the launch
user. `force_uuid` requires an existing transcript or a live background record for that exact UUID.
Without a transcript, the Linux process start token and PID namespace must match the native record;
missing or stale identity evidence fails explicit adoption. It also works when creating a session
onto an existing conversation. It suppresses detachment checks while set, warns on every use, and
persists the adopted UUID after verification, before launching the workload. Remove the field after
adoption to restore detection. It conflicts with an explicit `--force-new`. No conversation is
stopped or deleted; unselected branches remain available through Claude.

When a previously started session has no transcript, or a parked job's short ID cannot be resolved
to a full UUID, Agentworks warns and retains its ordinary launch policy. An unused Claude session
may have no transcript before its first prompt; missing history alone does not establish detachment.
If history was expected, inspect Claude's agents before choosing a recovery UUID. Unreadable
optional detection evidence preserves existing behavior; failures to establish transcript existence
still refuse to guess. `--resume-only` continues to require a resumable conversation.

The `codex` integration runs Codex the same way and ships as the opt-in `codex` system plugin.

Codex mints its own session ids, so instead of assigning one the integration learns the id from
Codex itself: every launch installs a small recorder script that Codex runs after each completed
turn (via Codex's `notify` hook, so nothing is ever added to your conversation), which writes down
which conversation the pane is in. Ordinary `session start` and `session restart` then resume that
recorded conversation when its session file exists. If the recorded file is missing but the
previously stored conversation is resumable, Agentworks keeps that stored binding. A resumable
recorded conversation still takes precedence. A session archived with `codex archive` is
deliberately treated as not resumable, since un-archiving it behind your back would undo a decision
you made (`codex unarchive` brings the archived one back). When neither the recorded nor stored
binding is resumable, the binding is dropped. An ordinary start then looks for a single interactive
Codex conversation recorded in this workspace directory; if it finds several, it opens Codex's own
session picker in the pane rather than guessing, so pick the conversation you want (the session
binds to it from its next turn) or press esc to start a fresh one. `session create` does none of
that: a new session always starts a brand-new conversation and adopts nothing, so reusing a deleted
session's name can never silently pick that session's conversation back up. Note the limit of that,
because the fallback is still a heuristic: if the deleted session's conversation is the only Codex
conversation recorded in the workspace, the new session's first `session start` can still adopt it.
Whichever way it went is announced in the command's output and as the pane's first line:
`session create` always reports a brand-new conversation, while the adoption and picker outcomes
belong to ordinary start or restart, and an adoption names the Codex conversation id it chose, so
you can see it happen and fix it (pick the right conversation from the picker, or archive the stale
one) rather than discovering it later. Overriding `notify` yourself through `extra_args` turns the
recording off (yours wins, because `extra_args` follows generated options), which leaves later
resume attempts relying on that fallback.

Its config is all optional, and `agw resource explain harness-integration/codex` documents every
field. The field reference omits these details because they describe Codex behavior rather than the
fields themselves:

- **Codex sandboxes network access OFF by default**, even under `workspace-write`. A coding session
  that needs `npm install` or `git push` has to turn it on.
- **Who adjudicates an approval escalation** (a sandbox escape, a blocked network call) is a choice.
  Codex documents `user`, the default, where escalations prompt the human in the pane, and
  `auto_review`, where Codex's risk-based reviewer subagent approves or denies instead with the
  sandbox still enforcing the outer boundary. Unattended-leaning "auto" templates usually want
  `auto_review`.
- **Extra writable directories are passed literally**, so use absolute paths: `~` and `$HOME` are
  not expanded.
- **Session preferences can override user config without editing it.** `vim_mode: true` starts the
  composer in Vim normal mode, while `reasoning_effort` forwards Codex's current effort name. Both
  remain optional.
- **Web search has explicit modes.** Use `web_search: cached`, `indexed`, `live`, or `disabled`.
  Legacy `true` still requests live search through `--search`; legacy `false` still emits no
  override, so existing templates keep their behavior. Use `disabled`, not `false`, to force search
  off regardless of the target's profile or `config.toml`.
- **The integration always passes `--strict-config`**, so a Codex config mistake (or a Codex-renamed
  config key) fails loudly at launch instead of being silently ignored. Turning that off is for when
  strictness itself is the problem: a target whose `config.toml` Codex must tolerate (one written by
  a newer Codex than the target runs), or a target Codex old enough not to know the flag (it was
  verified against codex-cli 0.146.0, and an older binary rejects it as an unknown argument at
  launch).
- **Fresh prompt setup is mediated where Codex lacks a startup control.** `initial_prompt` is
  Codex's ordinary positional first prompt. When `goal` or `agent` is present, Agentworks prepends
  setup that asks Codex to complete those steps before continuing with the operator prompt, and
  warns about that mediation in the command output and pane. Goal setup creates Codex's native
  persistent goal with exactly the declared objective and no invented token budget; `/goal` confirms
  what is active. Agent setup looks up the custom agent whose declared `name` matches and follows
  its `developer_instructions` in the primary thread. Codex does not support selecting that custom
  agent for the primary thread, so its model, reasoning, sandbox, MCP, skills, and other
  configuration do not apply. A missing or unreadable named agent is reported rather than silently
  replaced.
- **Direct developer instructions use Codex's native configuration.** `developer_instructions`
  forwards through Codex's configuration override as additional model-readable instructions for the
  process on every launch, including explicit resume and the ambiguity picker. It is not
  prompt-mediated and is not another route for agent model, reasoning, sandbox, MCP, skills, or
  other settings. Native config parsing and the positional `--` boundary were checked locally with
  Codex CLI 0.149.1.
- **Fresh prompt setup is never replayed when a conversation resumes.** Goal, initial prompt, and
  prompt-mediated primary-thread agent setup apply on `session create`, `--force-new`, and on an
  ordinary start or restart that finds no resumable Codex conversation, including the
  archived-or-gone fallback. The ambiguity picker is different: choosing an existing conversation
  must not receive fresh prompt setup, so Codex's own Esc path cannot receive it conditionally
  either. Native `developer_instructions` still configure the picker process and its Esc-created
  conversation. If you want the declared fresh prompt setup after seeing the picker, exit it, remove
  or archive the unwanted candidates, and run `agw session restart` again so Agentworks can make the
  fresh decision.

The only launch-target requirement is that `codex` is installed:

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: codex
  description: Codex session
spec:
  harness_integration:
    name: codex
    sandbox: workspace-write # optional; forwarded to `codex -s`
    approval_policy: on-request # optional; forwarded to `codex -a`
    approvals_reviewer: auto_review # optional; escalations adjudicated by Codex's reviewer subagent
    network: true # optional; sandbox network access (off by default)
    reasoning_effort: high # optional; forwarded to Codex's model_reasoning_effort setting
    goal: Finish the migration with the focused tests passing # optional; prompt-mediated on fresh start
    agent: reviewer # optional; follows only the named custom agent's developer_instructions
    vim_mode: true # optional; start the composer in Vim normal mode
    web_search: cached # optional; cached | indexed | live | disabled
```

The `grok-build` integration runs Grok Build and ships as the opt-in `grok` system plugin. Enable it
with `[plugins] system = ["grok"]`, then pair a session template with an agent template that
installs the bundled `grok` user install command:

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: grok
  description: Grok Build session
spec:
  harness_integration:
    name: grok-build
    permission_mode: auto
    reasoning_effort: high
    sandbox: workspace
    goal: Finish the migration with the focused tests passing
    agent: reviewer
    rules: Keep changes focused and verify the result
```

Agentworks assigns the conversation a UUID. A restart resumes that UUID when Grok's local
`summary.json` exists; when local session state is absent, it starts a new conversation with the
same UUID rather than invoking Grok's remote-restore path. Grok stores sessions below
`$GROK_HOME/sessions` (by default `~/.grok/sessions`), and the integration searches every encoded
workspace directory without reproducing Grok's cwd encoding. The pane announces whether it resumed
or started fresh.

All Grok-specific settings are optional. `permission_mode`, `model`, `reasoning_effort`, and
`sandbox` are Grok-owned open strings forwarded to the installed CLI, while `extra_args` supplies
new or uncommon options after generated flags and before any fresh positional prompt. The
integration checks only that `grok` is installed. Authentication remains Grok's responsibility: use
its browser login, `grok login --device-auth` on a remote target, or an `XAI_API_KEY` supplied
through the session environment. The plugin's installer uses xAI's official stable-channel installer
and adds `~/.grok/bin` to the target user's PATH.

`goal` and `initial_prompt` describe a fresh Grok conversation. Agentworks submits `goal` through
Grok's native `/goal` and passes the composed startup input as one positional prompt after the
option boundary. Grok exposes one startup input, and setting `/goal` starts that first turn, so when
both fields are present the initial prompt is included as guidance in the goal directive. These
inputs apply again if Grok's local session state disappears and the integration starts the UUID
fresh, but they are not replayed when a real `summary.json` allows resume. `agent` and `rules` are
native per-process controls, forwarded through top-level `--agent` and `--rules` on every launch
including resume.

The top-level flags, positional prompt, and `/goal` claims were checked against official Grok Build
1.0.10 source at commit `77cd7eb` and its documentation. That parser reserves `--agent-profile` for
the separate `grok agent` subcommand; interactive top-level identity uses `--agent`, while
`-p`/`--single` selects headless mode rather than supplying an interactive startup prompt. No Grok
binary is installed in the development environment, so these are source/documentation findings
rather than local runtime verification. The runtime observations below remain pinned to the tested
1.0.4 release.

Grok Build 1.0.4 rejects repeated managed flags, so `extra_args` adds unmodeled flags rather than
overriding a modeled field. It also fails startup for an unknown sandbox profile instead of silently
falling back. That release exposes no startup title flag, so Agentworks does not assign a title in
Grok's own session picker.

The `antigravity` integration runs Google's standalone `agy` CLI. Its optional configuration keeps
native model, effort and mode strings open, includes explicit sandbox and permission-bypass
controls, and provides interpolated `extra_args`. It records the native conversation ID through an
invocation-only callback and resumes only that conversation. See the
[Antigravity CLI guide](antigravity-cli.md) for installation, per-user sign-in, configuration,
recovery and native setup boundaries.

`shell` is the built-in default integration; `claude-code`, `codex`, `grok-build`, and `antigravity`
ship as the opt-in `claude`, `codex`, `grok`, and `antigravity` system plugins. None of them is the
whole set the platform is built around. The `harness-integration` kind is extensible: another
harness or shell runtime, whatever the provider, is added as its own integration with its own config
vocabulary. `claude-code` above (and its Claude-specific `model` / `permission_mode` fields) is one
worked example; the core assumes no particular runtime, and a session runs whatever integration its
template selects.

## Install-command reruns and optional checks

Prefer a VM template's `apt`, `apt_packages`, or `snap` fields for system software and
`mise_packages` or `npm_packages` for user tools. Use an install-command only when those package
paths do not fit. Its `command` must be one logical shell invocation written as a single-line YAML
scalar, either plain or quoted. Prefer one maintained package-manager or vendor entry point.
Embedded scripts, block scalars, here-documents, multi-step installers, state machines, signature
pipelines, and cleanup routines do not belong in an install-command manifest.

Agentworks runs install commands during init and may run them again during every reinit. Each
invocation must therefore be repeat-safe itself or declare `test_exec`, `test_file`, or `test_dir`
completion checks that reliably skip it after success. When multiple non-empty checks are declared,
all must pass before Agentworks skips the command. With no checks, the command always runs.

A `system-install-command` is VM-wide in scope, but Agentworks executes it as the VM admin user, not
root. The command must explicitly use `sudo` for each step that needs root privileges. A
`user-install-command` runs as the admin or agent user whose template selects it and should not
assume elevation. For either account it runs after that account's dotfiles sync and enabled mise and
npm installations, with their managed executable paths on `PATH`.

An install-command's `path` entries persist in the target user's managed `~/.agentworks-profile.sh`.
User install commands contribute to the selected admin or agent user's profile; system install
commands contribute to the VM admin's profile. Agentworks writes the profile from the declarations
early in every initialization of that account, before its dotfiles sync and its user install
commands, including paths from commands skipped by completion checks. A command that fails warns and
setup continues; its paths leave the profile once that account's install commands finish, so a
failed system install command contributes none, and a failed user install command's paths stay in
the profile until that account's user install commands finish. Shells that source the profile
prepend these directories to `PATH`, and child processes inherit them. On `PATH`, a user install
command's directories precede mise's shims, so they take precedence over a shim of the same name;
for the admin, mise's shims precede the system install commands' directories, so a shim takes
precedence over them. A leading `~` resolves to the target user's home. A user install command's
login shell therefore already has every declared directory on `PATH`, its own included. System
install commands run earlier, before the admin's profile is written: on a first create they see none
of it, and on reinit they see the previous one.

Enabled npm declarations also add `~/.local/bin` before the user install commands run. Re-sourcing
the managed profile restores declared PATH precedence without duplicating those directories. Start a
new login shell after reinitialization to load the current managed environment.

`test_exec` resolves a command on `PATH` in the target user's login shell. `test_file` and
`test_dir` check for an existing path; a leading `~` resolves to the target user's home. Declare a
check only when its success proves that no work is needed. For example:

```yaml
apiVersion: agentworks/v1
kind: system-install-command
metadata:
  name: my-tool
spec:
  command: sudo vendor-tool install my-tool
  test_exec: my-tool
```

## Built-ins, plugin catalogs, and overrides

This section is the canonical operator contract for row precedence and dependency enablement.

An `apt-source` declares exactly one of `spec.source` or `spec.sources`. Use the scalar form only
for a vendor stanza that is independent of Debian release. Use `sources` for release-specific
values, keyed by Debian codename. Agentworks selects the value from the VM's verified live release
before writing any key or source file, and a missing mapping stops initialization before mutation.
For example:

```yaml
spec:
  key_url: https://apt.example.com/gpg
  key_path: /etc/apt/keyrings/example.gpg
  sources:
    bookworm: deb [arch={arch}] https://apt.example.com/debian bookworm main
    trixie: deb [arch={arch}] https://apt.example.com/debian trixie main
  source_file: example.list
```

Built-in resources ship with the app and appear in `agw resource list --origin builtin`. Optional
catalog rows carry the `system-plugin` origin. Override policy is per kind:

- **Apt / install-command kinds** (`apt-source`, `apt-package`, `system-install-command`,
  `user-install-command`): declaring the same name overrides a plugin row, the name is the
  interface, and same-name override is how you customize what `gh` installs. An overridden apt
  package still needs `apt` enabled if it keeps a shipped apt-source dependency. Otherwise declare
  the source too or remove that dependency.
- **Bundled vm-sites** (`lima-local`, `wsl2`): reserved names. Redeclaring one is an error; declare
  a sibling site instead. Like every vm-site they register on every host and report not-ready where
  this host lacks what they need (`agw resource list` marks the row and `agw doctor` carries the
  reason); using a not-ready site is an error naming the requirement. A site naming an UNKNOWN
  platform (a typo, or an uninstalled plugin) is a hard error at load, not a self-disable.
- **The five capability kinds** (`secret-backend`, `vm-platform`, `git-credential-provider`,
  `harness-integration`, `feature`): registered code, shown as read-only rows. You cannot declare or
  override one. `agw resource explain <capability-kind>` lists the implementations this build has,
  and naming one (`agw resource explain vm-platform/proxmox`) says which system plugin it arrives
  with, if any. Configuration is per consumer rather than per capability: secrets customize per
  secret via `backend_mappings`, platforms configure per site via the `spec.platform` table, and
  integrations configure per session-template via the `spec.harness_integration` table. Every
  installed platform publishes a row regardless of host support: a platform whose host requirements
  are not met (e.g. `wsl2` off Windows) publishes a present, not-ready row (`agw resource list`
  marks it and `agw doctor` shows the reason), and a site referencing it is not-ready rather than
  erroring.

## System plugins

A **system plugin** bundles capability implementations (VM platforms, harness integrations,
git-credential providers, secret backends) and optional resource manifests that ship with agentworks
but are separable and opt-in. Its contributed resources carry the fourth origin, **system-plugin**,
and are attributed on the surfaces as `from plugin <name>`. A plugin is not a resource kind of its
own: it publishes resources of the existing kinds.

Plugins are off by default. Opt in by name in `config.toml`:

```toml
[plugins]
system = ["azure"]
```

- An unknown name here (a typo, or a plugin that is not installed) is a hard error, and so is an
  unknown key in the `[plugins]` table: the section is an opt-in gate, so a mistake fails loudly
  rather than silently leaving plugins off.
- A plugin you have **not** enabled still publishes both its capability rows AND its bundled
  manifest resources, all **disabled**: a resource referencing a disabled capability is not-ready
  with an `enable plugin <name>` hint (not an unknown-name error), and a reference to a disabled
  bundled resource (for example a template's `system_install_commands` naming `az-cli` while `azure`
  is off) is refused at use with the same hint, never an unknown-name error. A disabled plugin's
  resources are hidden from `resource list` and never block an operator's identically-named
  resource, but they are present, so the reference always resolves to the friendly hint.

**Disabled resources are hidden by default.** `agw resource list` omits disabled rows; pass
`--include-disabled` to reveal them. `--origin plugin` narrows the listing to plugin-contributed
rows but still honors the disabled default, so combine it with `--include-disabled` to see a
not-enabled plugin's rows. `agw doctor` has a **System plugins** roster: each installed plugin, its
description, and whether it is enabled. Note the axis distinction: "disabled" is the opt-in state
and hides the row, while a **not-ready** resource (enabled but unable to run on this host) still
lists with its reason.

Every plugin the build installs is disabled until you opt in. `agw doctor`'s **System plugins**
roster is the list for this build, with each plugin's description and its opt-in state;
`agw resource explain <capability-kind>/<name>` says which plugin a given capability arrives with.
Authoring a system plugin is documented in the plugins package README
(`cli/agentworks/plugins/README.md`).

The `apt` plugin owns five shipped apt sources and five apt package sets. The `install-command`
plugin owns six shipped user install commands. They are both disabled by default. Core still owns
the resource kinds, validation, apt source-before-package ordering, idempotent runners, executors,
and initialization. Core also continues to own snap, mise, and dotfiles; harness integrations own
native marketplace/plugin setup. Enable `apt` only for a template selecting its apt catalog, and
`install-command` only for an admin or agent template selecting its shipped user command. Use
`agw doctor` to see their states and `agw resource list --include-disabled` to inspect their rows.

**A capability's config is validated whether or not you can use it here.** Enablement and readiness
gate USE, not validation: a `vm-site` naming the `proxmox` platform has its platform config checked
when the manifest loads, even on a host where the `proxmox` plugin is not enabled, and the same
holds for a resource that is merely not-ready (a `wsl2` site validates off Windows). So a misspelled
key is a hard error naming the fields the capability declares on every host. A resource whose
capability is disabled is instead not-ready with an "enable plugin `<name>`" hint and is refused at
use.

**Which plugins you need follows from what your resources reference.** Enable `apt` for its shipped
apt source and package rows; `install-command` for its shipped user install-command rows;
`onepassword` if a declared secret source selects the `onepassword` backend; `proxmox` if a
`vm-site` uses the `proxmox` platform; `gcp` if you use `gcp-gce` or a template installs the
`gcloud-cli` apt package; `aws` if you use `aws-ec2`; `azure` if you use the `azure-vm` platform,
the `azdo` (Azure DevOps) git-credential provider, the `azure-keyvault` secret backend, the `azure`
feature, or the `az-cli` install-command; and `claude` if a `session-template` uses the
`claude-code` integration or a template installs the `claude` CLI. Until you do, a resource that
references one is not-ready (or refused at use) with an "enable plugin `<name>`" hint, never a
silent failure. The default local path (the `lima` / `wsl2` platforms, the `shell` harness
integration, the `env-var` / `prompt` secret backends, and the `github` git-credential provider)
needs no `[plugins]` entry at all. `agw doctor` lists every installed plugin and whether it is
enabled.

## Secrets: configured sources and implementation backends

Three pieces have separate jobs:

- A **secret backend** is registered code in a read-only `secret-backend` capability row.
  `agw resource explain secret-backend/onepassword` documents that implementation's source config
  and mapping model.
- A **secret source** is a declarable `secret-source` resource. Its `spec.backend` selects and
  configures one backend implementation. Agentworks synthesizes `env-var` and `prompt`; additional
  sources are ordinary YAML resources.
- `[secret_config].sources` lists source names in precedence order. Each `backend_mappings` key is
  also a source name. The default remains `["env-var", "prompt"]`.

For example, a configured 1Password source owns its account, timeout, and zero-impact preview view
of app authentication:

```yaml
apiVersion: agentworks/v1
kind: secret-source
metadata:
  name: work-op
spec:
  backend:
    name: onepassword
    account: work.example.com
    timeout: 300
    app_authentication_impact: operator-action
```

Enable the `onepassword` plugin, add `work-op` to the chain, and map a secret with
`work-op: op://vault/item/field`, or
[select an item by its tags](../../cli/agentworks/secrets/README.md#configuring-1password). The
synthesized `env-var` and `prompt` source names remain valid unchanged. A direct configured-backend
reference such as `onepassword` breaks in 0.14; the error gives the exact source declaration and
reference rewrite, with no compatibility row or legacy parser. When rewriting the old OnePassword
mapping table, move its account to the source. The timeout bounds the complete source turn and
defaults to 300 seconds.

`app_authentication_impact` is conservative by default: zero-impact preview returns
`indeterminate/operator-impact-limited` without checking availability when app authentication may
require operator action. Set it to `none` only if app authentication is acceptable during
zero-impact preview. Supported service-account and Connect environment facts are recognized as
unattended. This field affects preview only; actual resolution always attempts the bounded provider
read.

### The words the surfaces use

A source and its backend sit on a few independent axes. The surfaces keep them straight, and so
should you when reading them:

- **present**: a source row exists. An unknown chain or mapping name is a configuration error.
- **enabled / disabled**: the opt-in axis (turned on or off). "enabled" and "disabled" mean this and
  only this; they never describe host readiness. A system plugin's contributions are disabled until
  the operator opts in via `[plugins].system` (for example the `onepassword` backend is disabled by
  default); the core backends (`env-var`, `prompt`) are always enabled.
- **ready / not-ready**: whether the configured source can run on this host. A source selecting
  `onepassword` is not-ready when `op` is absent. Readiness is not resolvability.
- **active**: named in `[secret_config].sources`. Only active sources are columns in
  `agw secret list`.
- **candidate / not applicable**: the backend's static, no-I/O lookup disposition for this secret. A
  `false` opt-out or a mapping-required backend with no mapping is not applicable. JSON v1 keeps the
  derived key `would_attempt` for compatibility.

Resolution is a pass over the chain in precedence order: the first source that produces a value
wins. You are never prompted for the same secret twice in one command, and plan-wide prompting
happens up front, before the command starts changing anything. The walk considers a lookup only when
its source is **present, enabled, ready, active, and a candidate** for the secret.

A **not-ready** active source is blocked and resolution continues with the next candidate. Ordinary
missing also falls through. Invalid mapping, rejected lookup, denied permission, authentication,
connectivity, timeout, malformed value, and other provider failures hard-stop that secret. A chain
with no candidate is blocked/no-candidate rather than reported as missing.

Readiness is offline and distinct from provider-aware preview. Preview performs every provider step
allowed by its operator-impact ceiling, discards any fetched value inside the backend, and reports
`available`, `missing`, `indeterminate`, `blocked`, or `failed`. Default preview permits no operator
action. Maximum impact permits it and guarantees a definitive status, though that status can still
be blocked or failed.

`agw secret list` is static and shows lookup identifiers, candidates, readiness, and opt-outs.
`agw secret describe <name>` adds provider-aware zero-impact preview; add `--allow-interaction` for
maximum-impact preview. `agw doctor` has a **Secret backends** readiness group and one zero-impact
preview row per secret. A prompt path with usable terminal input is
`indeterminate/operator-input-required` and remains OK because the value will be requested when
needed. A provider lookup skipped as `indeterminate/operator-impact-limited` is INFO because doctor
did not establish availability. Descriptions and origins remain on the dedicated secret inspection
commands. Preview may read a provider and safely discard the value; it never returns a value.

`agw secret verify NAME...` uses the same preview contract, deduplicates names in first-written
order, and renders one value-free row per unique name. It exits 0 only when all are `available`.

Describe and verify refuse operator impact by default. Add `--allow-interaction` only when you
consent to a possible prompt, biometric, app, browser, device, or renewed-authentication step. It is
valid with global `--non-interactive`: preview impact permits out-of-band work while the global flag
still disables TTY input.

Global `--non-interactive` means only "do not use the TTY for interactions, even if one is present."
It does not disable color or formatting and does not suppress out-of-band provider work. There is no
general unattended fail-fast mode; app-authenticated work may raise approval and wait until the
source timeout. Truly unattended workflows should use env-var or a provider mode known to be
unattended, such as supported 1Password service-account or Connect authentication.

## Inspecting the whole picture

```bash
agw resource list --origin operator     # what you have declared, either source
agw resource show secret/npm-token      # row, direct edges, users, health, declaration
agw graph show secret/npm-token         # traverse beyond the direct relationship slice
agw doctor                              # scan health across the complete environment
```

### JSON for automation

The read-only graph, resource, secret, and health commands also support `--output json`:
`graph show`, `resource list`, `resource show`, `resource kinds`, `secret list`, `secret describe`,
and `doctor`. Each successful response is one JSON document with `schema_version`, `command`, and
`data` fields. The backend lists and reference arrays retain their operational precedence and graph
order, and the secret views report only lookup prediction and metadata, never a secret value.
`resource show` never resolves a secret value. Resolved template and live-instance inspection does
show authored declaration values, including explicitly inline environment values, so treat its human
and JSON output as sensitive. A configured secret remains a reference by name. Structural live-use
facts come from the same finalized Registry snapshot as every other relationship, rather than from a
second database scan. A supported row with no current users reports an empty array and a count of
zero; kinds without the stable live-usage projection retain JSON null.

`--output human` is the default and keeps the terminal-oriented rendering. `--names-only` remains
reserved for shell completion, so it cannot be combined with JSON output. `agw doctor --output json`
still exits 1 when its complete report contains failed checks, after writing that report.

The [CLI JSON v1 reference](../../cli/command-reference.md#machine-readable-output) documents the
exact envelopes, fields, null rules, ordering, error behavior, and compatibility policy. Doctor's
JSON diagnostic message and hint fields are the same structured facts shown by the human renderer.
They can therefore contain configuration paths, backend responses, exception text, or other
troubleshooting detail that the human report exposes.

ADRs 0016 and 0022 record the design of the config/resource split, capability kinds, and YAML as the
resource-declaration frontend.
