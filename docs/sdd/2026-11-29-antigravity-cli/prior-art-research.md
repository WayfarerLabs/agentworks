# Antigravity CLI prior art and native observations

Owner: effort lead `wf-agw-neon`. Researched 2026-11-29.

Signed-in follow-up: 2026-11-30. Earlier fixture limitations below describe those earlier runs.

## Findings

The standalone executable is `agy`. Google supplies a user installer and native binaries for Linux,
macOS and Windows. Its Unix installer defaults to `~/.local/bin`, verifies the release payload
against its manifest, and then invokes native shell setup. An existing binary causes the installer
to return without reinstalling. The integration should use this official route and verify it does
not prompt during provisioning.
[Quickstart](https://antigravity.google/docs/getting-started?tab=cli),
[installer source](https://antigravity.google/cli/install.sh).

The release service advertised `1.5.20` for Linux ARM64 during the probe. The downloaded payload's
SHA-512 matched the official manifest. Its actual `--help` lists `--conversation`,
model/effort/agent selection, `--prompt-interactive`, sandbox/mode controls, and session-only
`--settings`. The earlier documentation/changelog snapshot showed `1.5.16`; implementation evidence
must name the actual binary rather than treating a cached doc version as the current runtime.
[Release manifest](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_arm64.json),
[changelog](https://antigravity.google/docs/changelog),
[CLI reference](https://antigravity.google/docs/cli/reference/).

Native `--continue` selects the most recent conversation. Exact resume uses `--conversation` with a
native ID; `--resume` and `-r` are newer aliases. This supports an exact-binding design but does not
by itself establish how an interactive fresh launch exposes its minted ID.
[Conversation guide](https://antigravity.google/docs/cli/conversations/).

Hooks receive `conversationId` and a native transcript path. `SessionStart` runs before the first
model invocation. User hooks are in `~/.gemini/config/hooks.json`, not CLI `settings.json`. Native
UI status callbacks expose `conversation_id`, initially empty before a conversation starts. These
are candidate binding mechanisms, subject to real root/subagent and concurrency tests.
[Hooks](https://antigravity.google/docs/hooks/),
[status callbacks](https://antigravity.google/docs/cli/statusline/).

User customizations live in `~/.gemini/config/`; workspace customizations use `.agents/`. Rules
require valid `trigger` frontmatter. Skills and agents have native discovery and manifest precedence
that differs from the current Grok adapter. MCP uses JSON `mcpServers` in separate user/workspace
files; remote CLI servers use Streamable HTTP, not legacy SSE.
[Discovery](https://antigravity.google/docs/customization-discovery/),
[rules](https://antigravity.google/docs/rules/), [MCP](https://antigravity.google/docs/mcp/).

Google sign-in supports personal accounts and remote SSH OAuth. A Gemini API key requires
`modelProvider: gemini` in addition to `GEMINI_API_KEY`, and is a separate usage route. The operator
has AI Pro and will authenticate directly in the CLI. No credential inspection or transport is part
of the experiment. [Authentication](https://antigravity.google/docs/install),
[plans](https://antigravity.google/pricing?app=cli).

Auto mode availability depends on sandbox support, OS, and account. It can fall back to the
interactive default; permission bypass is a distinct explicit flag. The adapter should preserve this
distinction and avoid frozen account/model/mode lists.
[Execution modes](https://antigravity.google/docs/cli/modes/).

## Signed-in interactive observations

The operator completed Google OAuth directly in the isolated profile. Native `agy models` returned
exit 0. A bounded CLI `1.5.20` TUI probe then completed initial prompts in two conversations sharing
one workspace. Conversation A used `b1b0696f-e5c1-49ec-9220-e1a6f854f478`; B used a distinct ID.
After SIGKILL during a later turn, an independent exact-ID TUI recovered A's remembered synthetic
marker and completed a working-to-idle transition. The saved response also contained that marker.

A real native child had a separate database and ID. All 26 nonempty callbacks among 30 in its parent
TUI retained the parent ID while child status progressed from running to completed. No child ID
appeared as the top-level callback ID. UI navigation into a child and native `/new` or `/resume`
switching were not tested.

All four known test databases passed `PRAGMA quick_check`; each `trajectory_meta.cascade_id` matched
its filename ID. Reads used SQLite URI `mode=ro` with WAL visibility. After process loss, A's
summary still reported two steps and idle while its exact database contained four steps. Summary
status and counts therefore do not decide resumability. Actual CLI transcripts were under
`~/.gemini/antigravity-cli/brain/`, while callback paths referred to the different
`~/.gemini/antigravity/brain/` role.

The empty recorder emitted no title events during completed turns or child activity. Startup-only
synthetic forwarding preserved identical JSON input and native title output; a disabled-original
case kept recording active with no title output. No actual custom title command was configured.
Native `/goal` startup dispatch and hard missing-conversation rejection remain unproved. The
[binding LLD](binding-lld.md) separates observed native behavior from implementation obligations.

The probe stopped model work after observing eight completed generation records plus an interrupted
attempt. Automatic native follow-ups mean compliance with an eight-backend-request cap cannot be
claimed. Credit overages were disabled for these runs. No account credentials, codes or unrelated
history were inspected or copied. All research native processes were reaped; the operator's
signed-in profile and prepared terminal were retained. Backend Agentworks coverage remains with the
operator's integration tester after the completed PR is ready.

### Production validation

The later production validation used the actual generated recorder and canonical MCP renderer at
`b29c635ad`. One fresh signed-in native prompt completed. The production record captured its exact
native ID; the saved response marker and one generation record confirmed completion, with SQLite
structural check `ok`. The projected local stdio server initialized/listed tools, inherited the
named non-secret parent canary, and retained its literal assignment. No MCP tool was invoked. This
closes the startup-only observation gap without claiming Agentworks VM/backend coverage. See
[validation](validation.md) for the complete sequence and remaining delivery gates.

## Native protocol fixture observations

A separate experiment drove the real Linux ARM64 CLI `1.5.20` against a local synthetic Gemini
response server. A user/mount/network namespace exposed a fresh owner-only home at the unchanged
HOME path. Only loopback was enabled; the route table was empty and an external connection was
refused. A synthetic key and the documented `GOOGLE_GEMINI_BASE_URL` routed requests only to the
fixture. No Google account, actual credential, paid request, or terms acceptance was involved.

Session-only title callbacks first reported an empty ID, then a native ID during TUI initialization.
Two fresh TUI processes in the same workspace produced distinct IDs. An independent TUI process
launched with `--conversation <first-id>` reported the exact first ID. No completed model response
was observed in those TUIs: onboarding stopped at the terms screen. Startup prompts appeared to be
queued and were later recovered by headless processes, so lack of visible TUI output does not mean
those prompts were never processed.

Independent headless A/B/A processes completed successfully against the fixture and retained their
explicit conversation IDs. A's cumulative turn count increased from four to five while B remained at
two. Native SQLite inspection found matching `cascade_id` values and corresponding completed
user/agent step counts. Persistence was at
`~/.gemini/antigravity-cli/conversations/<conversation-id>.db`. Neither advertised callback
`transcript_path` existed, including after completed headless turns. A transcript-existence resume
probe would therefore be incorrect for this supported provider mode. The session-only settings
override created no persistent `settings.json`.

This is native protocol-fixture evidence, not Google-account or Google-backend coverage. It proves a
candidate callback and storage boundary without proving root identity during child activity,
completed interactive turns, startup slash/goal dispatch, or real-account persistence. Those remain
acceptance obligations. Model URL experiments alone did not route to localhost; the documented
base-URL environment variable was the successful mechanism, and permissive fixture responses do not
establish which model URLs Google accepts.
[Custom endpoint authentication](https://antigravity.google/docs/install),
[title callbacks](https://antigravity.google/docs/cli/title/),
[callback schema](https://antigravity.google/docs/cli/statusline/).

The official Unix installer was also executed with no interactive input in the isolated profile. It
detected Linux ARM64, verified the release checksum, installed `agy` at `~/.local/bin/agy`, ran
native shell setup, and exited successfully without a login prompt. A second invocation took its
documented already-installed path and exited successfully without downloading again. This is
installer evidence on the local namespace fixture, not end-to-end Agentworks provisioning evidence.

### Child state and native parameters

A bounded headless fixture induced one real `invoke_subagent` call. Root and child received
different IDs and separate conversation databases. The summary database marked the child with its
root's `parent_conversation_id` and `nesting_depth: 1`; the root had an empty parent and depth zero.
General trajectory type/source values were identical, and both `parent_references` tables were
empty. Those general fields cannot classify this pair. Summary fields are a candidate check, not a
proven stable root classifier: fork semantics, cache freshness, and actual TUI callback behavior
during child activity remain unknown.

Real headless turns also showed that `--mode=default` emits an unrecognized-value warning before
falling back to `request-review`. An empty `--mode=` is accepted without that warning and reports
`request-review`. `--sandbox=false` parses and completes successfully; this did not test sandbox
containment. Examples should express the native empty mode rather than recommend the warned value.

### MCP reference semantics

Real native stdio and workspace Streamable HTTP clients completed MCP initialization and tool
listing against local handshake fixtures. Both `${NAME}` and `${env:NAME}` arrived literally in
tested `env` values and HTTP headers. A synthetic source variable was present in the parent process
and was inherited directly by the stdio child, so missing parent environment does not explain the
lack of interpolation. No MCP tool execution or actual server authentication was tested.

Agentworks' canonical stdio schema only permits a reference when its name matches the environment
key (`cli/agentworks/artifacts/mcp.py:76`). Such pass-through entries can use observed native
inheritance by omitting that native assignment; literal values remain explicit assignments. HTTP
header references have no equivalent verified native mechanism and must defer unless a supported one
is established. Do not publish an unexpanded placeholder or resolve a secret into shared
configuration. These are projection decisions to validate through the actual account-backed path.
[Native MCP configuration](https://antigravity.google/docs/mcp/).

### Artifact discovery and exact Git exclusions

Eight fresh headless fixture cases in a standalone Git root confirmed user/workspace `always_on`
rule bodies in actual model requests, cumulative same-basename rules, and plain `AGENTS.md` and
`GEMINI.md` guidance. A modular rule without trigger frontmatter was absent. A `model_decision` rule
exposed its URI and description while its body stayed absent. These are request-construction
observations, not proof of model compliance.

Skill catalogs contained name, description and absolute `SKILL.md` path. Native slash expansion
included the skill body and its relative resource reference, without automatically including the
resource contents. Both flat agent files and `<name>/agent.md` selected the expected body from user
and workspace scope. Workspace skills and agents won same-name precedence; a workspace manifest
exclusion removed both user and workspace skill entries. `agy agents` omitted selectable workspace
agents, so that subcommand cannot establish complete effective workspace discovery.

A final selected-agent request retained workspace rule, skill catalog and agent visibility after Git
confirmed exact anchored `.git/info/exclude` patterns for their four fixture files. Its canary set
and request size matched the baseline. That supports ordinary native workspace placements without a
Git-ignore workaround for this tested case. Other metadata, manifests, symlinks, resource execution
and Google-account behavior remain untested.
[Customization discovery](https://antigravity.google/docs/customization-discovery/).

An additional TUI startup comparison observed no title escape sequences either with no title
override or with a recorder callback printing nothing. The callback ran, while a nonempty-output
control produced title events. This supports a recorder-only startup callback leaving native title
behavior alone; completed-conversation behavior and preserving a preexisting custom title command
still require validation.

## Existing Agentworks patterns

- `cli/agentworks/plugins/grok/harness_integration.py:74` provides a focused open-string schema,
  initial prompt/goal handling and token-list escape hatch.
- `cli/agentworks/capabilities/harness_integration/base.py:83` defines the four launch intents.
- `cli/agentworks/plugins/codex/recorder.py:60` documents why a native root conversation must be
  distinguished from subagents before persisting a binding.
- `cli/agentworks/capabilities/harness_integration/settings.py:124` and
  `cli/agentworks/artifacts/config_files.py:13` provide reusable settings capture and publication.
- `cli/agentworks/plugins/_harness_native/native.py:48` and
  `cli/agentworks/artifacts/native/layout.py:21` encode tool-specific root/format assumptions.
  Antigravity needs explicit separate roles, not accidental Claude/Codex/Grok fallback branches.

Anchors were inspected at `782cdd79d`; re-read them before implementation if the base moves.

## Refuted or unproven claims

- An IDE launcher is not the target: use the independently available standalone CLI.
- A shared workspace's latest conversation is not a session identity.
- The existence of a transcript alone is not proof the CLI can resume a saved conversation.
- A hook payload with an ID is not proof that ID belongs to the primary conversation.
- Writing Markdown into a native directory is not proof the CLI discovers or activates it.
- CLI settings and shared customization/MCP/hook locations are not one interchangeable root.
- Published docs are not runtime evidence for new flags or fallback behavior.

## Open proof obligations

Prove primary identity capture, actual persisted resumability, startup slash-command behavior,
native discovery/manifest precedence, MCP reference expansion, unsupported metadata, and the
installer's non-interactive behavior. Record concrete results in the binding LLD and live report.

## Source quality

| Sources                                               | Quality and angle                                  |
| ----------------------------------------------------- | -------------------------------------------------- |
| Official release manifest and downloaded native CLI   | Primary release/runtime evidence                   |
| Official installer source                             | Primary provisioning behavior                      |
| Official CLI, setup, discovery and auth documentation | Primary supported surface; may lag runtime         |
| Current Agentworks source and tests                   | Primary local contract and implementation evidence |

No third-party wrapper or undocumented account-token exchange is part of the design.
