# Antigravity native conversation binding

Owner: effort lead `wf-agw-neon`. Governing requirements: [FRD](frd.md), accepted in authenticated
Agention thread 3, message 7. Native observations: CLI `1.5.20` on Linux ARM64, 2026-11-30.

## Selected mechanism

Use the native TUI title callback through invocation-only `--settings`. Its top-level
`conversation_id` identifies the active parent conversation. Record that exact ID in a private,
per-session, per-run file. Do not discover conversations by workspace, time, summary list, or
transcript path. Do not install a shared native hook.

The signed-in probe completed an initial prompt, then recovered its remembered synthetic fact after
process loss using the same native ID. A second conversation in the same workspace had another ID.
During a real native child run, all 26 nonempty parent title callbacks among 30 callbacks retained
the parent ID; the child had a separate saved database. This supports the callback boundary without
implementing a child classifier from native summary metadata.

The callback's advertised transcript path did not match the CLI's actual transcript location.
Conversation summaries also lagged the exact database after process loss. Neither source decides
whether a binding is resumable.

## State and ownership

Use `SessionArtifactContext.session_uuid` and `run_id` for private naming. Core provides these
identities before `start` and continues to own runtime replacement. Keep a versioned support script
under the actual user's `~/.agentworks/antigravity/`. Each session UUID directory contains run UUID
directories, each holding one binding record. Directories are private; records are mode `0600`.
Publish the support script atomically through the existing guest file operations, refusing unsafe
links.

The integration's existing namespaced state stores the last recording run ID, actual home, and last
observed native conversation ID when known. Validate persisted UUIDs and record structure at the
boundary. A callback writes atomically to only its own run's destination. A delayed callback from an
old workload cannot replace a newer run's binding. The callback never creates directories, so it
cannot recreate a run directory already pruned by a newer launch.

Before a resume decision, inspect the previous run's exact record. A valid observed record takes
precedence over the cached ID. Missing recording may use the cached ID retained from the last
successful observation; malformed or unreadable recording raises rather than falling back. A cached
ID preserves recovery if a planned resume fails before its first callback. A changed launch home
requires an explicit fresh launch rather than adopting another account's state.

The new launch initializes a valid versioned record with a null conversation ID before native exec.
That explicit not-yet-observed state may use the cached ID. Missing fields, invalid UUIDs or
unreadable content are errors; they are not equivalent to a valid null observation.

After the decision, retain the observed ID for resume, or clear it for a fresh launch, and record
the prospective run ID. The generated launch wrapper prunes obsolete, recognizable recording files
inside this session UUID's private directory after core has replaced the old runtime. It leaves
unknown files and native conversations alone. Preflight and callbacks never prune. The support
directory belongs to native integration state, not artifact delivery: do not fabricate artifact
origins or put untracked files in core's artifact run directory.

The existing harness contract has no deletion callback. Pruning bounds repeated-launch state, but
the final small support directory remains after session deletion, as with the Codex recorder. It
contains binding metadata, not credentials or history. Do not claim deletion-time removal or add a
new generic lifecycle contract for these files.

## Resumability probe

Probe the actual target's login and interactive environment. Require its HOME to match the
core-prepared actual home. For the bound ID, inspect only
`~/.gemini/antigravity-cli/conversations/<id>.db`, using a read-only SQLite connection with WAL
visibility. Do not use SQLite's immutable mode, which can omit live WAL state.

Require a regular readable database, a successful structural integrity check, and an unambiguous
`trajectory_meta.cascade_id` matching the bound ID. All four signed-in test databases passed these
checks. This is structural resumability evidence, not validation of every native protobuf payload.
Unexpected schema, invalid metadata, a corrupt database, unreadable state, and failed or ambiguous
probe output raise actionable errors. Only confirmed absence is absence. A hard rejection for an
unknown ID was not proved, so native `--conversation` alone is insufficient for strict resume.

Use bounded target requests and structured, validated probe output. Never return history or settings
bodies in diagnostics. No summary root classifier, candidate scan, or native database mutation is
needed.

## Launch intents and configuration

| Intent        | Decision                                                                                   |
| ------------- | ------------------------------------------------------------------------------------------ |
| Create        | Fresh native launch, new recording run, no prior conversation adoption                     |
| Force new     | Fresh native launch, clear cached binding, preserve old native history                     |
| Resume only   | Require exact binding and resumability before any runtime replacement                      |
| Resume or new | Resume exact bound state when present; fresh only for confirmed absence, never probe error |

Fresh launches submit `initial_prompt` using `--prompt-interactive`. Resume omits startup content
and passes only the exact `--conversation` ID. Reapply configured process controls on every launch.
Model, reasoning effort and mode are optional open strings. Sandbox is an optional boolean;
permission bypass is an explicit boolean. Omitted values preserve native choices. The ordinary
example uses the observed empty native mode value without teaching the warned value `default`.

Native startup `/goal` dispatch was not proved. Do not expose a goal field in this implementation;
document using the native command interactively. Do not translate a goal into an ordinary prompt and
claim native goal behavior.

`extra_args` retains replacement inheritance and context interpolation before shell quoting. Block
native conversation-selection aliases, headless/remote-target switches, known root subcommand tokens
and `--settings` overrides that would defeat the managed launch. A literal flag value that matches a
reserved command uses `--flag=value`. Preserve open upstream choice sets and compatible additional
flags. Artifact-disabling controls are restricted only when they contradict selected delivery.

## Title preservation

The recorder prints nothing of its own. The observed empty-output callback emitted no title events
during startup, completed turns or child activity. On the target, the wrapper reads only the native
preferences' title configuration and delegates an existing enabled command through native-equivalent
`sh -c`, passing the identical JSON input and retaining its stdout. An absent or disabled original
title produces no output while recording remains active. Do not persist session overrides into
native preferences or transport configured command contents into Agentworks state or logs.

Synthetic startup checks confirmed identical forwarded input, native title output and the disabled
case. No actual custom title was configured in the signed-in profile, so production forwarding still
needs behavior tests. Recording failure must not suppress the user's original title command; it
leaves subsequent recovery dependent on the last valid binding and reports probe errors clearly.

## Validation obligations

Behavior tests cover all intents, failed spawn before callback, stale-run writes, corrupt/unreadable
records and databases, native ID mismatch, cached-binding fallback, quoting/interpolation, argument
aliases, title forwarding and guarded pruning. They also verify strict refusal precedes runtime
replacement. Native `/new`, interactive `/resume` navigation, selecting a child in the UI, and
general native semantic corruption remain untested; do not claim those observations.

Use available local Agentworks checks before the ready handoff. The operator's integration tester
then drives backend create/setup/session/resume/force-new and cleanup on its configured inventory.
That evidence and post-merge shipped-build validation remain required for complete delivery.
