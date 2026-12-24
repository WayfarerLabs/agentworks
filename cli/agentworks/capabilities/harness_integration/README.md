# Harness Integrations

> The detailed companion to the capability overview in [`../README.md`](../README.md), focused on
> the `harness-integration` kind; the architectural record is
> [ADR 0020](../../../../docs/adrs/0020-harness-integration.md). That overview covers the lifecycle,
> readiness stages, and secrets every capability shares. This guide is for both operators and
> developers: the first part (before the Technical Overview) covers the functional details (what a
> integration is, its obligations) that matter to both audiences, and the part after the divider is
> developer-focused, covering the implementation contract and the practices that make the shipped
> integrations robust.

## What Is a Harness Integration?

In agentic engineering, "harness" generally refers to the tooling within which an agentic workload
operates. Agentworks is infrastructure for running that tooling, not a harness itself.

The built-in `default` session template explicitly selects `shell` as its workload. From here, the
operator can do whatever they want in terms of configuring the environment and launching their
desired tooling.

However, Agentworks also supports deeper tooling support through a **harness integration**. An
Agentworks harness integration knows how to run a specific harness as the session's workload,
including checking dependencies, configuring it, and choosing whether to resume existing tool state.
This allows tight integration with harnesses such as Claude Code or Codex without confusing the
Agentworks integration layer with the harness it drives.

The integration contract has VM, user, workspace, and session facets. Owning setup lifecycles
configure native tooling before a session launches; the session facet chooses the workload command.
The base setup methods reject activation of an unimplemented facet with an error naming the
integration and facet. Implement only supported setup methods; an implemented method can succeed
without changes for default-only or already-satisfied config. An inactive integration with no prior
owned effects to retire is skipped and not marked applied. A config model, including an empty
schema, does not establish facet support. See
[harness facets](../../../../docs/guides/harness-facets.md) for complete configuration examples.

The harness contract supplies grouped artifact delivery. Core captures each owner's selected
`artifacts.bundles` and `artifacts.declare` into an immutable `ArtifactGroup` with hints, rules,
skills, agents and MCP server maps. `SetupInvocation.artifacts` is an `ArtifactInputs` value: one
local group and deferred groups keyed by their original owner. `SessionArtifactContext.inputs` uses
the same boundary. Later selected bundles replace whole same-type/key definitions within an owner,
followed by effective direct declarations; different owners never overwrite each other. Normalized
content and map keys enforce the same portable lowercase artifact-name contract used by declarations
and persisted captures. An integration must consume those groups without flattening away equal
names. Setup methods return an `ArtifactApplication`: concrete native files plus deferrals for
inputs requiring a later facet. Core performs guarded whole-file or generated-section publication
and checkpoints confirmed ownership. The integration owns native formats, placement, compatibility
checks and routing decisions. A successful application reports inputs omitted from its deferral list
as handled. The integration must fulfill that delivery obligation, through native files, launch
arguments or another supported native mechanism; omission is its handling report, not independent
proof of consumption. Core validates the result and warns about final-session deferrals. A session
deferral targets `session` as a terminal unhandled result; it is persisted for inspection and never
routed again. Returning the old `None` result is a contract error even for an empty invocation.

A setup consumer that needs files before native registration uses the core-provided
`SetupInvocation.stage_artifacts` callback. It accepts required `ArtifactFile` values and returns
the ordinary publication result. Core validates destinations, honors declared-file reservations, and
checkpoints ownership before the integration can register their consumer. A skipped required file
must defer that consumer. Core preserves unrelated prior files during staging and includes staged
files in final publication and cleanup; no separate package ownership inventory is needed. Other
setup methods continue to return their file plans normally.

A setup plan can set `ArtifactApplication.retain_file_origins` when an existing native consumer must
keep its previously owned files. Core accepts only current input origins or origins from that
facet's prior owned files, then uses the same guarded publication retention. The integration clears
this hold when the consumer can converge; it is an application decision, not another persisted
ownership ledger. Session plans use the existing prospective-run lifecycle instead of this setup
hold.

`ArtifactFile.generated_section` selects a bounded Agentworks-generated section in an instruction
file. Core replaces a complete section while preserving surrounding bytes, ownership, permissions
and extended attributes; malformed delimiters warn and produce a recorded skip. A skip is separate
from the integration's deferral result and does not claim delivery or send the artifact to another
facet. Whole-file publication still requires ownership of any existing destination. VM publication
uses privileged destination operations and makes new files readable by VM users. Elevated file
access is bounded by one core-owned allowlist shared by every integration: `/etc/claude-code`,
`/etc/codex` and `/opt/agentworks/artifacts`. Integrations select destinations within those trees;
root reads, writes and cleanup outside them are refused. Shell publishes all types directly at every
activated facet.

An `ArtifactFile` may supply an exact `package_root` for guarded empty-parent cleanup. The shared
skill renderer sets it on every package member, and publication persists it in that member's
`OwnedArtifactFile`. The normalized root must contain the file and lie strictly within an owning
publication root. It is a cleanup boundary, not a separate directory ownership record. Publication
places `SKILL.md` before supporting members; retirement keeps it until owned supporting members
retire. Required inner-parent cleanup precedes dropping each record, including when its file is
already absent. Only permission denial removing the final, verified-empty package root permits a
warning and completed file retirement; other cleanup failures remain retryable. Files that omit this
optional field retain guarded retirement without directory pruning. Their `SKILL.md` entrypoints,
identified by native skill identity, still publish first and retire last; deeper entrypoints retire
before shallower ones. Unowned files do not keep an obsolete entrypoint active.

A VM deferral chooses exactly one of user, workspace or session. User/workspace deferrals can only
target session. Core sends an inactive VM's inputs to user, then passes an inactive user or
workspace's applicable inputs to session. It does not rerun ancestor setup during session start.
Missing, stale or incomplete ancestor artifact results are reported with their owner and repair
operation. They do not block a receiving facet. Runtime routing reuses available captures and known
explicit deferrals, never recaptures an ancestor, and reports unknown handling without guessing.

Before `start`, core calls `prepare_artifacts` with the immutable `SessionArtifactContext` available
on the session binding. This includes completed environment, actual home, prospective session/run
IDs, grouped remaining inputs and ancestor file ownership metadata. Return the session application
in `HarnessStart.artifacts`. Core warns about unhandled inputs after validating the full result.
Private files belong to the run directory under the actual user's home. An explicitly enabled
native-home workaround can also publish narrowly validated, session-owned skill packages in that
user's native discovery directory; the publication boundary covers exact packages, not all of HOME.
Catalog visibility is shared with other sessions of that user, and applicability is best effort.
First-party native session facets default to no artifact delivery. Their typed `enabled_workarounds`
config lists specific delivery opt-ins, with an empty default and append-dedupe inheritance.
Omission and `[]` preserve inherited opt-ins; `null` clears them. Grok accepts
`session-home-skills`; session personas remain unhandled. Return an explicit deferral for each
disabled or unsupported input, including its relevant workaround in the reason when one exists.
Filter disabled inputs before applying delivery-specific validation or compatibility probes. Keep
unsafe paths, conflicting ownership, malformed results and invalid configuration as errors. Do not
turn an optional artifact into a blanket version requirement.

Native-name collisions that prevent an input from being represented become terminal session
deferrals. Rerender the remaining inputs so rejected content and carrier arguments are both absent,
then validate that remaining delivery. A namespace that resolves the collision may permit handling
at the receiving facet; an earlier deferral is not a permanent refusal. Hard failures in input,
transport or private filesystem publication remain errors of the running facet.

Generated literal argv values use ordinary shell quoting. Only fields declared as templates are
rendered, before command assembly. Native conversation IDs remain integration-owned.

And note that regardless of integration, all sessions run inside the standard tmux session. This
provides both access to stdin/stdout/stderr for interactivity as well as the persistent execution
capability. This is all handled automatically by the core Agentworks session logic. The integration
itself has no part in this (or other core operations such as user and workspace management) other
than to tell the core session logic what to run.

## A Note on Scope

A **scope** is the owning resource and its context; a **facet** is the integration's entry point at
that scope. A VM uses the VM facet. Both an admin and an agent use the user facet, each for its
actual Linux user and home. A workspace uses the workspace facet, shared by its sessions. The
session facet belongs to the running workload. An admin is not an ancestor of an agent's user setup.

Effects must stay within the selected facet's ownership. User setup can change its native user
settings, and workspace setup can change project settings. Session launch must not rewrite those
shared files or silently provision a missing ancestor. Core owns accounts, directories, transports,
and lifecycle transactions; integrations own their native placements and report confirmed claims.
Authentication files are not supported settings roles. Put session-local secrets in the session's
environment rather than command text.

The shared native plugin reconciler holds whole-document native CLI mutations when its association
comparator cannot verify preservation of listed settings entries. An unrecognized source form can be
valid native configuration. Describe this as a verification limit rather than a syntax error or
proven native data loss. Independent mappings, file publication and no-op adoption remain available;
explicit mapped entries follow their selected settings policy. See the
[native setup guide](../../../../docs/guides/native-harness-setup.md) for the operator workflow.

## Available Integrations

Five integrations ship today. This list can change, so `agw resource explain harness-integration` is
the definitive set on any given install, and `agw resource explain harness-integration/<name>` the
definitive config for one.

- **`shell`** (built in) is selected by the built-in `default` template. By default it simply opens
  the configured shell for the session's target user (agent or admin user). It can further be
  configured to run a specific command with `resume_command` for ordinary `session start`/`restart`
  versus a fresh launch (`session create` or `--force-new`). From here, an operator can do whatever
  they want in terms of configuring the environment and launching their desired tooling. They're
  just largely on their own.
- **`claude-code`** (via the `claude` system plugin) drives an interactive Claude Code session. It
  knows how to launch Claude Code and, on resume, how to check for an existing session and reattach
  if found so that the operator experience is seamless and they can pick up right where they left
  off. Limited configuration is supported, expressed in Claude Code's own terms: its fields map to
  Claude Code CLI flags, with an `extra_args` escape hatch that passes arguments through verbatim.
  Fresh conversations can also receive a native goal and initial prompt. The custom agent and
  appended system prompt configure each launched Claude process, including a real resume.
- **`codex`** (via the `codex` system plugin) drives an interactive Codex session. Like
  `claude-code`, it launches the tool and, on resume, reattaches to the existing conversation
  instead of starting over when a Codex session exists, and offers limited configuration options.
  Because Codex mints its own session ids, it learns which conversation is this session's from Codex
  itself (Codex's `notify` hook), and when it genuinely cannot tell it opens Codex's own session
  picker in the pane rather than guessing or failing. Fresh conversations can receive a goal,
  initial prompt, and named custom-agent identity. Goal and primary-thread agent setup are
  prompt-mediated because Codex has no documented startup-goal flag or primary-thread agent
  selector. Direct developer instructions use Codex's native configuration on every process launch,
  while only the named agent's `developer_instructions` apply from its custom-agent definition.
- **`grok-build`** (via the `grok` system plugin) drives an interactive Grok Build session.
  Agentworks assigns each session a conversation UUID, starts a new conversation with that UUID, and
  resumes it when Grok's persisted local session state exists. Its common CLI settings remain open
  strings owned by Grok, with `extra_args` for the rest of Grok's evolving flag surface. A fresh
  conversation can also receive Grok's native goal and initial prompt. The agent and rules configure
  every launched Grok process, including a real resume.
- **`antigravity`** (via the `antigravity` system plugin) drives the native `agy` TUI. An
  invocation-only title callback records the exact conversation ID. Resume verifies that ID's saved
  SQLite state; missing state can select a fresh launch, while unverifiable state refuses
  replacement. Its user and workspace facets project supported native artifacts, with a separate
  user settings mapping and account-wide native plugin selection. See the
  [Antigravity CLI guide](../../../../docs/guides/antigravity-cli.md) for authentication, controls,
  native setup and recovery boundaries.

## Conversation Resume Policy

By default, `session start` and `session restart` ask the integration to resume existing tool state
where possible and start fresh otherwise. `--resume-only` requires a resume and refuses before
replacing the runtime when none is available. `--force-new` asks for a fresh tool conversation.
`--resume-only` and `--force-new` are mutually exclusive.

Some integrations do not implement every policy. The plain `shell` integration, for example, has no
way to prove that its arbitrary configured command resumes tool state, so it reports `RESUME_ONLY`
as unsupported instead of silently starting a workload.

## Integration Obligations

A harness integration owns native setup at its selected facets and the launch decision at the
session facet. Its session implementation:

- **MUST** implement `start(ctx, *, intent=HarnessLaunchIntent.RESUME_OR_NEW)` and return a
  `HarnessStartResult`. `HarnessStart` contains the command that launches its tool for a given
  session, to run as the target user (an agent, or admin) in the session's workspace. An integration
  may instead return `HarnessStartNotImplemented` for any intent it does not implement; core turns
  that result into an intent- and integration-specific error before changing the runtime.
- **MUST** resume or launch fresh for `RESUME_OR_NEW`, **MUST** resume or fail without launching for
  `RESUME_ONLY`, and **MUST** launch a fresh conversation for `CREATE` and `FORCE_NEW` when the
  integration implements those intents. Only `FORCE_NEW` means the operator explicitly asked to
  bypass prior state.
- **MUST** declare the executables its tool needs on the launch target, so Agentworks can verify
  their presence before starting and surface a missing tool as an actionable error.
- **MUST**, for a stateful tool, own a durable session identity and refuse to guess it: mint or
  learn the tool's session id once, store it, and read it back verbatim. An ambiguous match must
  never be silently adopted, since that splices one session's history into another; resolving the
  ambiguity by handing the choice to the operator (in the pane, where they can see the candidates)
  is better than failing the op, and failing the op is better than guessing.
- **MUST** decide resume-versus-launch at op time from the tool's own on-disk state on the launch
  target, so an interrupted session or a resumed VM recovers its prior work rather than silently
  starting over. Agentworks is built to lose running processes and restart, so an integration
  **MUST** recover from durable state alone and **MUST NOT** depend on in-memory continuity.
- While some degree of configuration "understanding" is required, **SHOULD NOT** try to validate
  tool-owned choice sets (like `permission_mode` or `model`) because they drift across the tool's
  releases. The tooling itself will validate those and the existing session mechanism should surface
  those errors back to the operator.
- **MUST NOT** own or touch the tmux session, the Linux user, the workspace, attach/detach, or the
  session lifecycle; it returns a pane command string and lets Agentworks own everything around it.
- **MUST NOT** do anything in its workspace or agent that would interfere with other sessions or
  running processes (beyond normal file modification, which is part of the workspace contract)
  whether under its own user or a different user: it must not kill or signal processes it did not
  start, change shared login state, touch another session's tmux, mutate shared tool or system
  config, hold exclusive locks, or delete files it does not own.
- **MUST** keep its effects owned by this session. Shared login, plugin installation and general
  user/workspace/machine configuration belong to explicitly selected setup facets. The artifact
  contract above permits explicitly enabled, narrowly owned native-home packages; their shared
  catalog visibility and best-effort applicability must be disclosed. A session-local secret (say,
  for auth) belongs in that session's environment, never baked into the launch command, where it
  would leak into process listings and terminal scrollback. Broader effects belong to explicitly
  selected setup facets (see [A Note on Scope](#a-note-on-scope)).
- **SHOULD** surface its launch decision (resumed, started fresh, adopted by discovery, or handed to
  the operator to disambiguate) to the operator, both in the command's output and as the pane's
  first visible line. Every distinct decision needs its own wording: "something happened" is not a
  decision line, and an operator who cannot tell adoption from a fresh start cannot catch a wrong
  one.

It does not own the tmux session, the user, the workspace, or attach and detach. Agentworks provides
those; the session facet only decides what runs in the pane. Setup facets use the core-supplied
access (`invocation.access`), its file operations (`invocation.files`) and checkpoint callback to
configure native tooling at their owning scope. A request's `env` comes from
`invocation.request_environment(local)`: the setup environment with the facet's own variables added,
never an `AGENTWORKS_*` one. Guest text a facet quotes in an error or warning is sanitized with
`invocation.redactor` (`redactor.sanitize(text)`, or `redactor.sanitize_error(error)` in place),
which redacts every secret the operation resolved or logs without handing those values to the facet:
they are wider than its own `secrets`. `probe_native` takes it, and a session's
`SessionArtifactContext.redactor` serves the same purpose at launch.

## Technical Overview

The preceding sections describe the operator-facing model. The remaining sections cover where an
integration sits in the capability model, its implementation contract, how the session machinery
consumes it, and the practices that make the shipped integrations robust, especially resume policy.

A **harness integration** is a harness's setup and runtime adapter: it knows how a session workload
(a plain shell, Claude Code, Codex, ...) is configured and launched, and what the launch target must
provide for that to work. The session is the rich consuming resource: a session node HOLDS an
integration instance, composes its readiness, and the session manager invokes its ops. The
integration never touches tmux, the database, or the CLI; it declares its config, probes its target,
and returns pane command strings.

Five integrations ship today and serve as references:

- **`shell`** (`shell.py`): the core built-in selected by the `default` template. Operator-authored
  `command` / `resume_command` / `required_commands`. The minimal member: no state, no tool
  conventions.
- **`claude-code`** (`agentworks/plugins/claude/harness_integration.py`): the first tool
  integration, shipped as the opt-in `claude` system plugin. The reference for everything stateful:
  durable session identity, resume-vs-launch detection, tool flag mapping, and the plugin packaging.
- **`codex`** (`agentworks/plugins/codex/harness_integration.py`): the second tool integration,
  shipped as the opt-in `codex` system plugin. The reference for the OTHER identity form: the tool
  mints its own session ids, so the integration gets the id FROM the tool (codex's `notify` hook
  reports it after every completed turn) and stores it, falling back to source-filtered discovery of
  the tool's on-disk state and, when that is ambiguous, to codex's own session picker in the pane.
- **`grok-build`** (`agentworks/plugins/grok/harness_integration.py`): a caller-assigned-identity
  integration shipped as the opt-in `grok` system plugin. It keeps its evolving provider-owned
  choices as open strings and uses `extra_args` for the remaining CLI surface.
- **`antigravity`** (`agentworks/plugins/antigravity/harness_integration.py`): a native
  callback-bound integration shipped as the opt-in `antigravity` system plugin. It isolates
  recording by session and run UUID, verifies the exact SQLite conversation read-only, and preserves
  native title commands. Separate native settings, customization and MCP roles use the existing
  guarded publication and ownership primitives.

### Where a Harness Integration Sits

The capability ladder, harness-integration edition:

- The **kind** (`"harness-integration"`, `kinds.py`) is fixed by the core: `category="capability"`,
  `miss_policy="error"` (a `session-template` naming an unknown integration fails at finalize),
  `builtin_override="reserved"` (a plugin cannot replace `shell`).
- A **capability** is a `HarnessIntegration` subclass registered in `HARNESS_INTEGRATION_REGISTRY`
  (`__init__.py`), plus a read-only `HarnessIntegrationEntry` registry row so it appears in resource
  inventory, kind explanation, and graph queries like any resource. Core built-ins' rows come from
  the generic capability publisher (`capabilities/publish.py`, driven by the kind's descriptor); a
  plugin-seated integration's row is published by the plugin machinery with a `system-plugin` origin
  instead, and the built-in publisher skips it.
- A **session instance** is one integration bound to one session: the merged harness config blob
  plus the session's identity (`session_name`, `vm_name`, `workspace_name`, the agent-or-admin
  target) and its per-session state blob. Constructed fresh per operation by the session node
  factories.
- The **session consuming resource** is the `session-template` (it owns the config: in manifests,
  `spec.harness_integration` is one tagged table whose `name` key selects the integration and whose
  remaining keys hold its config; the operator-facing view is in `docs/guides/resources.md`) and, at
  runtime, the session node that holds the instance. VM, admin, agent, and workspace templates host
  maps of integration activations; their owning lifecycles construct separate instances bound to the
  corresponding facet.

Layering is a hard rule: this package imports neither `sessions/` nor `orchestration/` (the `target`
type is a local `Protocol` for exactly this reason), and `test_shell_integration.py` asserts it. An
integration depends only on the framework; the session domain depends on the integration.

### The Contract

A new harness integration implements this surface (see `base.py` for the full docstrings):

#### Class Identity

`name` and `description` ClassVars (the registry row), default `owner_kind = "session-template"`
(error framing: config errors render as `session-template/<name>`).

Four class-level declarations are REQUIRED and none is defaulted, because a default would let an
unmigrated implementation inherit a claim it never made. Registration refuses an implementation
missing any of them, naming the plugin:

- `contract_version`: the capability contract version this implementation is written against.
  Registration requires an exact match with the version its kind's descriptor declares supported, so
  a contract change is a hard cutover rather than a silent re-certification. The kind descriptor in
  `kinds.py` defines the current version. This contract requires explicit facet selection and
  untagged config models at every facet, with selection owned by the host; it does not imply
  compatibility with earlier shapes.
- `config_model`: the session config when using the base selector (see below). An override of
  `config_for` supplies its own facet answers; `None` accepts only the session tag or an empty setup
  config.
- `name` / `description`: the registry row's identity.

#### Launch Configuration Preflight

`validate_launch_config(config, intent=...)` is an optional class method for local conflicts between
validated, untagged config and a launch intent. The default accepts every combination. Core calls it
before accepting desired runtime state. The spec-replacement path also calls it before runtime
observation, restart consent or persisting the replacement. Implementations perform no target work
or state mutation here. The launch operation also enforces its policy when called directly.

#### Setup Binding

VM, admin, agent, and workspace templates explicitly select native setup integrations through
`harness_integrations`, a map keyed by integration name with untagged facet config values. Admin and
agent select the same user facet. An omitted or empty map inherits; an authored map preserves other
inherited keys and merges config for the same key according to the owning facet's schema. A `null`
value disables that key; an explicit config in a later layer reactivates it without its former
config. Disabled entries contribute no setup or config references. Prior owned effects retire during
the owning lifecycle. Each active entry is validated against its hosting facet, and its capability
and secret references participate in the usual graph gates.

Each block is an **integration activation**, with defaults or explicit configuration. It activates
the integration's facet on the owning resource; it does not prove that setup completed. A facet is a
scoped part of a capability, a term that can apply beyond harness integrations. Global plugin
enablement and the VM power-state activation gate remain separate concepts.

`HarnessIntegration.for_setup(owner_kind=..., owner_name=..., facet=..., config=...)` binds one
integration activation without session identity or conversation state. The instance's owner
identifies its config and secret references. A removed activation binds with `config=None`, exposes
`retiring=True`, and refuses config access instead of synthesizing new defaults. Active setup with
`{}` still selects the integration's defaults or its empty config.

`vm_init`, `user_init`, and `workspace_init` receive their corresponding typed setup invocations.
The base methods have no native effects or claims. Session construction retains its existing
arguments and stores them in a `SessionBinding`, including the existing row's optional
`last_started_at` for launch-history decisions; setup access to session identity or state raises
`StateError`. An integration's setup methods read their bound facet model through `_config_as`; its
existing session `config` property may continue narrowing to the session model.

Owning lifecycles run setup after core provisioning: VM and admin during VM initialization, agent
during create or reinit, and workspace after its directory and repository are created. Explicitly
selected setup consumes its owning scope's environment: VM only; VM plus the actual admin or agent;
or VM plus workspace. Existing applied-state records also invoke this path when integration
activations are removed. With neither selections nor applied-state records, setup does not resolve
unused environment secrets. Install commands keep their existing environment behavior.

The command registers setup environment and config secrets before its single secret-resolution pass
and before constructing its operation log. An invocation receives the complete scope environment
with protected `AGENTWORKS_*` identity, plus a secret mapping restricted to that integration's
config references. VM/admin setup binds references to the live VM owner; agent and workspace setup
bind to their respective live owners, including resources still pending during session creation.

The owner's native lock (its VM, account or workspace, exclusive) spans core provisioning,
integration setup, and failed-create cleanup. Setup checkpoints record confirmed native claims
through instance state. Fresh agent and workspace applied-state records remain buffered until the
owner row and desired overlay commit atomically. A core creation failure cleans up the newly owned
native resource. A valid setup facet's domain or transport failure instead preserves confirmed
progress, records the current failure and lets independent facets and core bookkeeping finish. The
command reports collected failures at its outer boundary with a failing exit status; newly created
owners and their partial records remain. Shared persistence failures, cancellation, invalid
activation preflight and unexpected internal errors still abort immediately. Fresh agent creation
refuses an existing unowned Linux account or home before arming rollback. Existing agents retain the
create-or-converge reinit path. VM/admin setup finishes before the final VM initialization and
SSH-identity checkpoint, even with collected facet failures. See
[reconciling setup](../../../../docs/guides/harness-facets.md#inspecting-and-reconciling-setup) for
inspection and repair.

Session create, start, and restart check the integration's declared setup prerequisites before
session mutation. These checks inspect evidence and native placement; they do not provision an
ancestor or resolve additional setup secrets.

#### Setup Prerequisites and Applied State

The session facet's `check_setup(SetupReadiness)` may inspect `.vm`, `.user`, or `.workspace`.
Evidence is loaded once per requested facet and includes the actual owner, its last setup record,
status, and remediation. A record is current only when completion, effective declaration, and native
destination identity agree. Checks do not reread workstation settings sources or resolve secrets.

Return `SetupGap` entries with `required` or `recommended` severity and an integration-specific
reason. Core refuses required gaps before session runtime replacement and warns for recommended
gaps. The base and all shipped integrations currently return no gaps, preserving session-only use;
there is no operator-authored universal `required_facets` field. This hook is separate from the
capability's executable-readiness probe. A required gap represents a specific dependency of the
consuming integration; it is not a blanket artifact-freshness requirement on every ancestor.

Setup invocations carry prior claims and a callback for the complete remaining claim set after each
confirmed ownership change. Report an entry skipped because of differing unowned content through
`report_incomplete(reason)` and continue independent work. Core reports the owning resource and
integration, and retains incomplete evidence without failing the whole initialization. Each
integration records and reports adoption before managing cleanup. Claude Code and Codex match the
full native-reported association and source, even when the installed version changes. Antigravity
requires an enabled personal registration and an exact match between the installed and captured
package trees, including directory and file executable bits. The native registration identifies the
package format. Neither check authenticates historical package origin. Core persists current-attempt
`report_incomplete` reasons with completion and cleanup evidence in the owning instance-state slice.
Reasons must be credential-free metadata identifying the retained entry and needed repair, without
settings bodies, artifact content or resolved secrets. A new attempt clears prior reasons;
successful setup leaves none. Core does not infer native ownership from filenames. Removed
activations are invoked with absent config for retirement, and failed retirement retains evidence
for retry. See [native harness setup](../../../../docs/guides/native-harness-setup.md) for the
shipped cleanup rules and the [instance-state contract](../../db/README.md) for persistence and
inspection.

#### Config: Facet Selection

The integration declares its session `config_model`, an untagged `AgwModel` with one field per
accepted key, each with its type and an attribute docstring that IS its operator-facing description.
All facet models omit `name`. The session host owns the tagged selector, extracts its name, and
validates only its remaining config against `config_for(facet="session")`. Setup hosts select by
activation map key. Session schema generation wraps the selected model with the host-owned name
discriminator. The base returns `None` for vm, user, and workspace; overrides may offer models at
those facets. A `None` answer accepts empty own config, authored as `{name: shell}` at session scope
or `shell: {}` in a setup map. It does not declare support or enablement. A missing facet selector
is refused. Resource hosts choose the facet, and capability references show all four answers.

The core validates against the selected model (closed-world, so an unknown key is a hard error
naming the valid fields) and extracts whatever references it marks. No integration code runs for
either. Two rules with teeth:

- **A required field is a claim about the whole lineage.** Validation runs at finalize on each
  template's EFFECTIVE (merged) blob, so a child may declare a partial one that its parents
  complete. What a required field does forbid is a template whose whole chain never supplies it,
  including a base template that expects only its children to: every template is directly namable at
  `session create`, so every template's chain has to be complete on its own. An error on an
  inherited key names the template that declared it. No shipped integration has a required field.
- **Do not model tool-owned choice sets.** `claude-code` and `grok-build` forward fields such as
  `permission_mode`, `model`, and `reasoning_effort` verbatim: the valid choices are the tool's and
  drift between its releases, so a stale integration-side enum would reject values a newer CLI
  accepts. The installed tool owns whether an unsupported value fails, warns and falls back, or
  changes meaning with the selected model. When it fails loudly, that error still reaches the
  operator even if the workload dies too fast for the pane to be attached: session
  create/start/restart detect the instantly-dead pane, capture its output, and fold it into their
  own error message.

#### Declaring References: A Marker, Not a Method

A field that names a secret (or any other resource) carries a `SecretRef` / `ResourceRef` marker,
optionally with an owner-templated default. The core reads the markers off the model: total, never
raising (a malformed field just omits its edge; validation owns the raising). No shipped integration
marks a field, so extraction yields `()` for all four; the plumbing behind it is live and tested at
the framework level: the session node exposes the integration's declared references through its
`config_secret_refs` (what the preflight sweep predicts resolvability over, with owner/usage framing
sourced to the session template) and derives its bare-name `secret_refs` union from them, with
values delivered through `ctx.secret(name)`. No shipped integration declares a secret yet, so a
secret-declaring integration should expect to be the first real exerciser of that path.

#### Config Inheritance, Declared by the Model

The integration selector and its config make one structural transition across each template or
instance layer:

- A layer that omits the selector leaves the accumulated selector and config unchanged.
- The same registered selector merges config through the model that integration offers via
  `config_for(facet="session")` (normally its `config_model`).
- A different selector discards the complete accumulated config before the incoming config is
  considered, so one integration never receives another integration's fields.
- Repeating the same unknown selector replaces the complete earlier raw config. There is no model
  through which to recurse, and the Registry's normal selector miss remains the authoritative error.

For a registered integration, the model tree decides every conflict. Objects and mappings merge
recursively by default, lists append-deduplicate atomic values in stable order, and scalars replace.
Use `Annotated[..., MergeStrategy.REPLACE]` for a list or object that should replace completely,
including with an empty value. A mapping-shaped config model may declare a default root policy with
`merge_strategy: ClassVar[MergeStrategy]`; a containing field override wins over that model policy.
The generic author contract and registration restrictions are in
[`../README.md`](../README.md#merge-policy-is-declared-too).

The shipped policies preserve the intended behavior:

- `shell.required_commands` and `codex.writable_dirs` use default append-deduplication; and
- `claude-code.extra_args`, `codex.extra_args`, and `grok-build.extra_args` use replacement.

`HarnessIntegration.merge_config` and the package-level `merged_config` helper no longer exist.
There is no callable merge escape hatch and no second policy authority. Registration applies
`merge_contract_error()` to that exact offered model before seating a plugin, so a malformed merge
contract is refused without invoking an integration merge callback during finalization.

#### Construction: Cheap, No I/O

The base `__init__` validates the blob into the declared model and binds the validated instance
(reachable as `self.config`, typed); the integration constructor adds the session identity kwargs
and the `state` blob. Nothing else: no probing, no network, no minting. Anything that needs the
world happens in readiness or ops.

#### Readiness: One Probe to Implement

The base owns the whole readiness fork (`_run_readiness`): the loud scope-less error, the
out-of-scope-level skip, the SESSION-level identity guard, the single-fire guard, the admin-vs-agent
target selection (`ctx.admin_access()` or `ctx.agent_access()`), the pending-target defer to runup,
and the preflight-tolerated / runup-fatal missing-access split. A subclass fills in exactly one
slot, `_probe_target(access)`, which should call the shared `require_commands` helper with the
launch target's `VMAccess` and the executables it must have on PATH (`shell`: the merged
`required_commands`; `claude-code`: `("claude",)`; `codex`: `("codex",)`; `grok-build`:
`("grok",)`).

Keep readiness to tool PRESENCE. Session state (is there something to resume?) is an op-time
concern: readiness is read-only and re-runnable by contract, and it runs at command start against a
world the op changes. Normal lifecycle preparation may first persist observed PID, boot, or stopped
facts. On restart, core then asks for the decision before teardown so a strict-resume failure or
unsupported intent leaves the managed tmux runtime and integration-owned state intact.

#### Operation: Returning the Launch Decision

- The return value is a `HarnessStartResult`, not an execution. `HarnessStart(command, note)` is the
  implemented result: the session manager passes the command to the tmux pane's
  `$SHELL -lic 'cd <dir> && exec <command>'` wrapper and runs it, without further interpolation.
  Empty string means "just the login shell". `HarnessStartNotImplemented` reports that the
  integration does not implement that intent; every intent may produce it. Any other return shape is
  a contract error, not an unsupported intent.
- Core passes a `HarnessLaunchIntent`: `CREATE` for `session create`, `RESUME_ONLY` for an explicit
  `--resume-only`, `FORCE_NEW` for an explicit `--force-new`, and `RESUME_OR_NEW` for an ordinary
  `session start` or `session restart`. Core obtains and validates the result before teardown.
- A stateful integration owns the resume decision. `claude-code` and `grok-build` use durable
  integration-owned identifiers. `codex` fingerprints its recorder before a forced-fresh launch so a
  stale notification cannot immediately rebind the new conversation, while ordinary launches may
  adopt only the candidates its documented decision tree considers safe.

#### The Operator-Facing Decision Line

`HarnessStart.note` carries an optional one-line note about what the operation decided and the
session manager prints it in the CLI op output. Stateful integrations distinguish a new session's
first launch, a resume, a fresh launch after finding no usable state, and a forced-fresh launch that
intentionally bypasses prior state. Default `None` keeps `shell` silent. Pair it with a pane-visible
echo (below) so the decision is visible in both places the operator looks.

#### Per-Session State: The Persisted Blob

`self._state` is a dict the integration reads and mutates in place during ops; the session manager
persists it (inside the row's full blob, below) to the session row's `harness_integration_state`
JSON column after each op. The persistence contract the manager provides (and tests pin):

- On create, the op runs BEFORE the row insert, so state minted during `start` lands with the new
  row atomically.
- On start or restart, the updated blob is persisted BEFORE the new tmux session is created, so a
  failed launch retried later still sees the same identity.
- A malformed stored blob degrades to `{}` with a warning, never a crash; likewise a stored
  namespace value that is not a dict degrades to empty with a warning at the seam.

The stored blob is NAMESPACED by integration name at the platform seam
(`sessions/nodes._harness_integration_for_template`): the row holds
`{"<integration-name>": {<that integration's keys>}}`, and each instance is handed only its own
namespace as `self._state` (the same object, so in-place mutation keeps the full blob current). An
integration never sees another integration's keys, so if a session's template is re-pointed from one
integration to another, cross-integration key collisions are structurally impossible and the old
integration's namespace survives a switch away and back. Author an integration against `self._state`
alone. Treat wrong-typed values as absent (as `claude-code` and `grok-build` do), since the blob
content is only as trustworthy as the DB it came from. If a well-typed value has Agentworks-owned
syntax, validate it before use; `grok-build`, for example, rejects a non-canonical UUID string.
Pre-namespacing rows carried `claude-code`'s `session_id` at the blob's top level; a legacy hoist
(`HarnessIntegration.hoist_legacy_state`, overridden by `claude-code`) adopts those at the seam and
is compatibility code slated for DELETION on the next major release.

### How the Session Machinery Consumes a Harness Integration

The surrounding wiring supplies the following behavior and debugging boundaries:

- **Enablement gate:** `ensure_harness_integration_enabled` (`__init__.py`) runs at session create,
  start, and restart (`sessions/manager/_create_roll.py`, `_lifecycle.py`; launch also covers
  recovering a broken session). A template naming a disabled plugin integration stays ready (listing
  works); USING it raises with an "enable plugin `<name>`" hint. Plain `session attach` never
  constructs an integration, so it does not gate. The node factories do not gate either (they thread
  no registry); an AST drift guard (`cli/tests/sessions/test_harness_integration_gate_drift.py`)
  enforces that every factory caller gates first.
- **Construction point:** `_harness_integration_for_template` (`sessions/nodes.py`) is the single
  place instances are built, and the namespacing seam: it holds the FULL blob (`{}` on a fresh
  create, the stored `row.harness_integration_state` for a live session) and constructs the
  integration with only its own namespace; the session node exposes the full blob
  (`harness_integration_state`) for the manager to persist.
- **Op context:** the manager assembles an op-start `RunContext` (targets, operation scope, scoped
  secrets) per op (`sessions/manager/_create_roll.py`, `_lifecycle.py`). Readiness runs through the
  node's composed `preflight` / `runup` on create; the existing-session launch path builds no runup
  context (its only readiness pass is the pre-kill preflight sweep), and on both paths only the op
  context carries secrets. An integration cannot depend on runup firing before `start`.
- **Context binding and rendering:** before preflight, the manager binds the invocation's planned
  facts and launch intent through `prepare_context`. Shell preflight checks that its selected
  `command` or `resume_command` renders, including when a pending target defers the required-command
  probe. This precedes workload/env secret resolution; the VM activation gate may need its own
  credentials before remote preflight. The checks cover rendering and declared-command availability;
  execution determines command behavior. During launch selection, shell renders the selected field
  again from its declaration and native integrations render structured extra arguments before
  quoting. Returned commands receive no further interpolation. See
  [runtime context and interpolation](../../../../docs/arch/runtime-context.md).
- **Display:** `session list` / `session describe` show the resolved integration name by
  re-resolving the template read-only (no instance is built, no gate runs);
  `resource list --kind harness-integration` inventories rows,
  `resource show harness-integration/<name>` shows one concrete row, and
  `graph show harness-integration/<name>` shows its relationships.

### Best Practices

#### Stateful Starts

The `claude-code` and `grok-build` integrations are the caller-assigned-identity examples; `codex`
is the tool-assigned-identity example. The pattern generalizes to any harness with resumable
sessions. Five rules, each earned:

1. **Own a durable identity; never derive it.** Mint the tool-side session id once (a v4 uuid where
   the tool accepts one) on the first `start`, store it in the state blob, and read it back verbatim
   forever after. If the tool will not accept a caller-supplied id, the same rule holds in its other
   form: let the tool mint the id, get it FROM THE TOOL, and store THAT. `codex` is the shipped
   example, and the shape it landed on generalizes: **prefer a channel where the tool reports its
   own id over inferring which of its files is yours.** Codex's `notify` hook runs a script after
   every completed turn with the turn's thread id, so the integration provisions a recorder, binds
   the id it records, and resumes deterministically. Inference is the FALLBACK, filtered as narrowly
   as the tool's own state allows (for codex, the `"source":"cli"` stamp plus the session's
   workspace cwd, which is exactly the set codex's own resume picker shows), and genuine ambiguity
   is handed to the human IN BAND rather than raised: several candidates launch codex's own session
   picker in the pane, and the next completed turn binds whatever they chose. That ordering is not
   cosmetic. The marker-and-mtime inference codex shipped first treated every rollout in the
   workspace as a candidate, and codex subagents write sibling rollouts with the same cwd as their
   parent, so one session that ran subagents produced 14 indistinguishable candidates and a bricked
   resume. The manager's persistence contract makes any of these survive restarts. Derivation
   schemes (from session name, cwd, or the tool's own directory layout) are brittle against renames
   and tool-version drift; a stored opaque value the tool itself reported is not.
2. **Decide resume-vs-launch at op time, on the launch target, from the tool's own durable state.**
   Probe for the stored id's artifact (for Claude, the transcript `<sid>.jsonl` under the projects
   dir) through the launch target's access, in the login and interactive shell the pane gets. Do it
   per op, not cached: the world changes between ops. Restart calls `start` before teardown so an
   unsupported intent or strict-resume failure leaves the managed tmux runtime and integration-owned
   state intact; ordinary lifecycle runtime-identity repair can already have persisted observed
   facts. The decision therefore has to rely on durable tool state rather than process liveness.
3. **Verify empirically that the probe boundary equals the tool's resume boundary.** The claude work
   ran a controlled experiment (sessions abandoned at every stage) to confirm transcript presence
   and Claude's own resume boundary are the SAME line, which is what makes both failure modes (blind
   resume of nothing; fresh launch colliding with a live id) impossible rather than merely rare.
   Each integration must establish the equivalent result before relying on a probe and record the
   verified tool version (the latest-stable rule requires exercising the real CLI rather than
   recalling flags from memory, with re-verification after major tool updates).
4. **A probe that could not RUN is not a probe that found nothing.** Branch on the exit code
   trichotomy: 0 means resume, 1 means launch fresh, anything else (SSH failure, shell that could
   not start) RAISES a typed `StateError` rather than guessing. Guessing "fresh" launches with a
   reserved id the tool may reject as in-use, and the pane dies opaquely.
5. **Make the decision visible twice, per leaf.** An `echo` as the pane's first line (the operator
   attaching sees which way it went) and `HarnessStart.note` (the operator running the CLI op sees
   it too). Every distinct outcome gets its own wording in both places: codex ships five (resumed,
   adopted by discovery, picker, fresh, archived-or-gone), because a decision line that cannot
   distinguish adoption from a fresh start cannot tell the operator a heuristic went wrong.

#### Building the Pane Command

- **Compound commands need a single `sh -c`.** The pane wrapper is `... && exec <returned string>`,
  and `exec` takes one simple command: with a bare `echo ...; exec tool ...` the shell would `exec`
  the `echo` and nothing after the `;` would ever run. Return `sh -c '<inner>'` with the inner
  `shlex.quote`d, and `exec` the tool inside it so the pane process becomes the tool.
- **Quote generated argv data.** Build a token list and use `shlex.quote` for each generated or
  modeled argument, preserving literal profile names, model values, settings, and workload input.
- **Render declared template fields in the integration.** Annotate string argument elements with
  `Interpolated()` and render the field against the bound context using
  `self.render_context_args("extra_args", self.config.extra_args)`. Validate the effective vector
  and emit those same values with ordinary shell quoting. A workspace path containing an apostrophe
  remains one argument, and namespace-looking replacement data is not interpreted twice. Shell
  renders its selected command field as operator-authored source with ordinary shell quoting
  responsibilities. The manager never interpolates returned commands.
- **Model the common flags; leave the rest to `extra_args`.** A small optional vocabulary
  (`permission_mode`, `model`, `reasoning_effort`, workload inputs, and session preferences) plus an
  explicit `extra_args` list emitted after generated options keeps the integration useful without
  chasing the tool's whole flag surface. Session-local tool settings share one generated
  `--settings` JSON argument. Append `extra_args` after the managed options for deterministic
  ordering, but let the upstream tool define repeated-flag behavior. If Claude, Codex, or Grok also
  needs a generated positional initial prompt, only the `--` parser boundary and prompt value follow
  those raw option tokens. Claude treats repeated `--settings` flags as last-wins, so a raw one
  replaces the generated session settings rather than extending them; Grok Build 1.0.4 rejects a
  repeated managed flag, so its escape hatch adds unmodeled flags instead. Keep tool-owned choice
  fields open strings rather than duplicating a fast-moving upstream vocabulary.
- **Separate conversation content from process controls.** A missing Claude transcript, missing Grok
  summary, or Codex decision with no resumable candidate is a fresh conversation even when it occurs
  during an ordinary start or restart, so it receives goal and initial-prompt content plus Codex's
  prompt-mediated primary-thread agent. A real upstream resume receives none of that conversation
  content. Native process controls apply whenever their harness process launches: Claude's agent and
  appended system prompt, Grok's agent and rules, and Codex's developer instructions. A
  prompt-mediated compatibility layer must disclose what it cannot apply and make missing identity
  input visible instead of silently falling back.
- **Use Grok's explicit conversation UUID on both branches.** Mint it once into the integration's
  state namespace, launch fresh with `--session-id`, and resume with `--resume` only when Grok's
  persisted `summary.json` exists. The summary file is Grok's own resume boundary; a bare UUID
  directory can be an incomplete stub. Scan by UUID below `$GROK_HOME/sessions` instead of copying
  Grok's cwd encoder.
- **Use `-c` for common Codex settings without dedicated flags.** Keep Codex-owned choice sets
  unvalidated and TOML-encode string values before forwarding them. The built-in integration models
  `reasoning_effort`, `vim_mode`, and explicit `web_search` modes this way; its legacy boolean
  `web_search` values retain their original `--search` / no-override behavior. Codex 0.147.0 takes
  the last repeated `-c` value, so a same-key override in later `extra_args` replaces a managed `-c`
  setting.

#### Integration-Owned Files on the Launch Target

For session-invariant helpers and native identity recorders, integrations use
**`~/.agentworks/<integration-name>/`** on the launch target (`codex` established this with
`~/.agentworks/codex/`). Keep these helpers out of shared native configuration and workspace
directories. Artifact publication follows its separate contract above: private run files and
explicitly enabled, UUID-owned native-home packages use core's guarded publisher and ordinary
applied state.

These helper rules preserve the session-scoped effects rule ([A Note on Scope](#a-note-on-scope)):

- **Rewrite it identically on every launch.** If two sessions of the same user would write the same
  bytes, neither can change what the other's file does, and an Agentworks upgrade cannot leave a
  stale copy of the same file behind. Write it atomically so the tool never sees a partial one, from
  a stage that holds an access, with `Files.write` or `Files.write_if` (`access.files()`), which
  writes a sibling file with the mode and renames it into place; `codex`'s `start` writes its
  recorder this way before it builds the launch command. A failure to write a helper the tool can do
  without warns rather than failing the launch. The corollary of the versioning rule below: an
  OBSOLETE version (a `-v1` after the integration moved to `-v2`) is deliberately left alone, since
  a running session may still hold its path, and nothing prunes it today.
- **Version anything the tool holds a path to.** `codex`'s recorder is `record-thread-v1.sh`: a
  future recorder taking different arguments becomes `-v2`, so an upgrade mid-session cannot reshape
  the contract of a script a running tool is about to invoke.
- **Legacy recorders keyed by session name have reusable addresses.** A deleted session's file can
  outlive it and the next namesake can find it. Decide explicitly when such a file may be trusted.
  Codex fingerprints the old recorder value on a forced-fresh launch and refuses to bind that same
  value afterward, because "the file exists" never means "it belongs to this session". Artifact
  ownership instead uses the core-provided stable session UUID and changing run ID; it does not
  reuse the recorder's naming convention.

#### Probing the Launch Target

Read the launch target's access with `ctx.admin_access()` or `ctx.agent_access()`, and build each
probe with one named function returning
`Script(inner, Shell.USER_DEFAULT, login=True, interactive=True)` (claude's
`conversation_probe.conversation_request`, codex's `recorder_probe`, `rollout_probe` and
`discovery_probe`, grok's `session_probe`): login and interactive startup sources the same dotfiles
the pane's shell will (mise activation, PATH fragments), so the probe answers for the environment
the workload actually gets. Read its exit code through `require_completed`, which raises the typed
execution error for a probe that may not have run, so only a completed probe is ever classified.
Claude's transcript probe additionally requires an explicit shell-emitted presence result matching
its exit status. A login or interactive startup file can exit 0 or 1 before the probe runs, so an
exit code alone cannot establish presence or absence. The mandatory presence answer is independent
of optional Python metadata detection, whose failure retains the existence-only policy. Prefer
shell-neutral inner commands (the Claude conversation probe's `find ... -print -quit` avoids
bash/zsh divergence on unmatched globs). `require_commands` applies harness-specific refusal policy
over the neutral `check_required_commands` mechanism; reuse it rather than hand-rolling executable
checks.

#### Testing a Harness Integration

Session launch tests use stubbed tool boundaries. Native setup additionally has isolated local
fixtures using installed harness CLIs, temporary homes, and local marketplaces without model
requests; see
[native setup evidence](../../../../docs/guides/native-harness-setup.md#native-compatibility-evidence).
The session layers, with the shipped tests as templates:

- **Unit (the bulk):** `cli/tests/test_claude_code_integration.py`. Readiness runs against
  `command_check_access` from `cli/tests/vm_access_support.py`, an access whose command checks find
  every command except the ones a test names missing. The detection probe runs against a
  `RecordingVMAccess` from the same module, answering the probe's own builder
  (`conversation_request` of the stored id) with its explicit presence result and matching exit code
  through `respond`. Cover: config vocabulary (accepts, unknown-field raises, wrong-type raises),
  both detection directions (probe hit resumes, miss launches fresh, other exit raises), flag
  mapping and `extra_args` quoting, the visible-decision line, state minting, and the integration's
  create, resume-only, resume-or-new, and force-new behavior.
- **Generated shell text, executed:** `cli/tests/test_codex_integration.py`. An exit-code stub
  proves how a probe's ANSWER is classified; it cannot prove the probe asks the right question, and
  the interesting logic in a stateful integration often lives in the shell text itself (codex's
  filter that keeps subagent rollouts out of the candidate set, the recorder script it provisions,
  the three-layer quoting of a `-c` override). Run that text through `local_vm_access` from
  `cli/tests/vm_access_support.py`, a real access whose account home is a tmp dir of scratch
  fixtures: still no tool binary, but a mis-quoted token or an inverted filter fails in the test
  rather than in a pane.
- **Orchestrated:** `cli/tests/sessions/test_claude_code_orchestrated.py`. Real create/restart
  through the orchestrator with a launch-target double whose `answer` the recording access asks for
  each probe. The double matches each probe by equality with its builder's request for the session's
  seeded id (`conversation_request(sid)`), compared with the request's `env` cleared because the
  launch environment rides on it, so a probe for the wrong id goes unanswered and the test fails.
  Cover: state persisted to the row, pre-existing blob read back, substitution does not mangle the
  returned snippet.
- **Plugin end-to-end:** `cli/tests/plugins/test_claude.py`. Through `build_registry`:
  present-but-disabled row with `system-plugin` origin, gate refusal with the enable hint,
  enablement via `[plugins] system`.
- **Parity guards affected by a new integration:** the harness-integration-kind publisher set
  (`cli/tests/resources/test_harness_integration_kind.py`), builtin-entries parity
  (`cli/tests/test_builtin_entries_parity.py`), and the plugin-framework adapter/kind drift guards.
  Update them deliberately; they exist to make additions loud.

#### Shipping a Harness Integration as a System Plugin

The plugin framework's own guide (`agentworks/plugins/README.md`, "Shipping a plugin") is the
authority on the descriptor, registration mechanics, and the enablement model; the `claude` plugin
(`agentworks/plugins/claude/`) is the paved road. The integration-specific outline:

1. Implement the integration class in the plugin package, and declare it in the descriptor:

   ```python
   PLUGIN = Plugin(
       name="codex",
       description="...",
       capabilities={"harness-integration": (CodexIntegration,)},
       manifests="agentworks.plugins.codex",  # or None if no bundled manifests
   )
   ```

2. Register the module in `_INSTALLED_MODULES` (`agentworks/plugins/__init__.py`). Registration
   seats the class into `HARNESS_INTEGRATION_REGISTRY`, so `harness_integration_for` finds it while
   its row publishes with a `system-plugin` origin.
3. Bundle declarable resources as manifests in the plugin's `manifests/` subdir. The canonical one
   is a `user-install-command` (how the tool's binary gets onto a VM user's PATH), published weak
   (add-if-absent) while the plugin is disabled so templates referencing it still finalize.
4. Everything is present-but-disabled until the operator opts in with
   `[plugins] system = ["<name>"]`; `agw doctor` shows the roster. Native setup still requires
   explicit activations at the desired owning resources.

The checklist beyond code, per the repo rules:

- **The integration's own `prose`** (a `TopicProse` beside its class) plus the attribute docstring
  on every config field. Between them those ARE the documentation:
  `agw resource explain harness-integration/<name>`, the generated sample, and the editor's hover
  text all render them, and there is no sample manifest to hand-edit because samples are rendered.
- **Do not add a field list to a guide.** `docs/guides/resources.md` and `cli/README.md` carry
  pointers to the rendered surfaces plus whatever an operator needs that is not a fact about a field
  (a tool's own behavior, a choice worth explaining). Add there only if you have something of that
  kind to say. A field list written out in a guide is a second description of the model, and the
  ones that used to be there had already drifted.
- **The `[plugins]` block comment** in `cli/agentworks/sample-config.toml`, if the integration
  arrives with a new system plugin.
- **`.cspell.json`** for harness names, and a completions check (today no completer enumerates
  integration names, so there is nothing to regenerate unless the change also adds CLI surface; the
  rule still requires the check).

### Reserved Directions (Recorded, Not Built)

Known holes the current contract leaves open on purpose, so the boundaries read as deliberate:

- **Features and further artifact types.** Core provisioning prepares scoped env and declared
  artifacts before harness integrations handle or defer them. A future feature-emission stage can
  fit between core and integrations. Core hint emission and hooks remain later work; see
  [agent artifacts](../../artifacts/README.md) for the supported artifact types.
- **Secrets and integration-owned environment.** The declare-and-receive secret plumbing is in place
  but no shipped integration declares a config secret. The session template's `env` chain, including
  secret-backed entries, is the supported way to put an env var (an API key, a tool config-dir
  override) into the pane today; what does not exist is a way for an integration to contribute env
  from its OWN config. No design record yet; a first-class surface is future work.
- **Liveness and headless ops.** The integration chooses a launch command, not "is the workload
  healthy" and not a non-TTY exec mode. Both are plausible extensions of the op surface; no design
  record yet.
