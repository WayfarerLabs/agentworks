# Architecture

## Boundary

Keep this PR independent of the named-stop performance effort and the merged batching SDD. Preserve
existing preparation, dispatch and safety ordering. The change has three presentation
responsibilities: identity, rendering and an owned partial progress line. It does not introduce a
scheduler or capture global stdout.

## Stable identities and scopes

Create immutable display identities from the complete ordered selection before preparation. An
identity contains ordinal, total and the existing resource label. It survives the split
dedicated/legacy stop lanes without renumbering. Presentation state is explicit when entering fresh
worker/reporter contexts; authority remains outside it. Shared VM preparation, consent and secret
resolution are coordinator output, not attributed to whichever target first needed them.

Mark explicit batch presentation from valid parsed request arguments before configuration loading
and selection at CLI entry, and before selection at the service API boundary. A selection failure or
configuration advisory is still coordinator output. Freeze numbered identities only after the actual
selection is complete. Keep request classification consistent between those entry points; this
presentation decision neither selects targets nor replaces service validation.

Bind the appropriate identity at every target-owned boundary, including deferred overlay reports and
final ordered result rows. Invocation cancellation explicitly escapes a target scope. Nested scopes
restore correctly on every unwind path.

## Rendering

The output layer owns target metadata and line serialization. Renderers apply the prefix to the
final physical line, before indentation, role labels and headings. They style prefix and message
separately. Coordinator presentation suppresses color, including aggregate failure rendering after
manager scopes unwind; the command's presentation state ends with the CLI invocation and must not
leak into later invocations or ordinary API calls. Do not encode presentation in domain exceptions
or reclassify failures to obtain a rendering choice.

Give that mode one command-scoped lifetime spanning invocation and CLI error rendering. The
coordinator marks it as a batch; target identity remains a separate, nested per-flow value. Dispose
the command mode after error handling, rather than keeping a sticky process-global batch flag. An
ordinary API call outside that command lifetime restores its local presentation on exit.

Retain structured handler capture of roles and metadata, per-stream color gates, multiline write
atomicity and dead-sink guards. If the handler boundary changes, adapt every implementation and test
capture together. Raw protocol and operation logs are not presentation sinks and never receive
prefixes or terminal escapes.

## Dot-line response

Use append-only output, not a live screen or cursor-repainting framework. Emit the phase label once,
ending in `...`, and flush each later dot at the existing tick. Before another message or prompt,
finish the open dot run with a newline. Later ticks start a dot-only continuation run, never repeat
the phase label. End any remaining run on completion, failure or cancellation. Use the same readable
rule on terminals and redirected streams, without cursor escapes.

The operator accepted this interruption rule in Agention thread 4, message 4, on 2026-11-30. A
single physical line cannot remain the append position after an interleaved worker line without
moving the cursor or repainting. The chosen rule preserves the quiet intent without inventing a
terminal UI. No output failure may strand the reporter or obscure an operation's existing
failure/receipt recovery semantics.

Remove the old reporter's fake `agent-batch`/`session-batch` target argument. The joined reporter
receives its coordinator phase handle, not a target identity or domain state. There is one current
stdout dot run, not a per-stream display registry or screen manager.

## Preflight disposition

Keep scheduling unchanged here. Narrow node checks are read-only and dependency blind, but
preparation is not: it uses thread-affine SQLite facades, native sets, the resolver/TTY boundary and
parent activation. Agent preparation interleaves first-encounter VM activation with checks; hoisting
all activation ahead of parallel checks would start later VMs that an earlier failure currently
leaves untouched. Session initial status observations already overlap across VMs; held launch checks
cannot be replaced by that earlier snapshot. Future measured probe concurrency needs independent
ownership, ordered failure handling and draining, not an executor around these loops. This is a
considered exclusion, not an unfinished implementation task in this effort. The new presentation
works for either scheduling choice.
