# Batch output

Status: draft transcription of the authenticated operator's 2026-11-30 output-cleanup direction.
This is a new effort and PR after the batching implementation merged.

## Requirements

### R1. Quiet, visible coordinator progress

Replace repeated planning and execution wait messages with a line ending in `...`. At the existing
heartbeat interval, append a dot instead of repeating the label on another line. Keep activity
visible without buffering a whole operation.

The response must explicitly settle how an open dot line cooperates with arriving worker output and
prompts. Do not join a target prefix or a secret prompt onto it.

### R2. Stable target identity

Prefix all target-owned output, including preflight, with its selected ordinal, selection total and
resource identity: `[ 2/10 agent:agw-scot] ...`.

Right-align the ordinal to the total's digit width. Keep original selection order and total through
skipped targets, parallel completion and split execution lanes. Do not pad or align complete
prefixes or resource names.

### R3. Independent prefix and severity styling

When color is enabled, assign each target a foreground color from a simple palette. Use that color
only on its prefix, consistently throughout the invocation. No background colors. Preserve existing
warning/error severity styling independently on the message body. Honor the existing
destination-stream and `NO_COLOR` policy.

### R4. Distinct coordinator output

Invocation-owned control output has no target prefix and no color. Target ownership is not
determined by which thread emits a line: a coordinator can report a target result, and a callback
inside a target scope can report invocation cancellation.

### R5. Shared, complete coverage

Put the reusable presentation behavior in the output layer, not duplicated format strings in
parallel workflows. Apply it to batched session start/stop/restart and agent reinit, including
target preparation, preflight, deferred reporting, results and cleanup messages. Ordinary singular
commands keep their existing presentation.

### R6. Preserve operation behavior

This cleanup changes presentation, not consent, secret disclosure, locks, target selection,
lifecycle effects, error/exit classification, cancellation, draining, retained receipts or
operation-log content. Keep stdout/stderr roles, suppression, dead-sink behavior, multiline
atomicity and useful prompt behavior intact. Do not copy native or secret authority into a reporter
or worker to obtain presentation.

## Preflight concurrency

The operator asks whether serial preflight is necessary and requests consideration of
parallelization, with output treatment required either way. The response must explain the current
safety/ordering constraints and record its disposition. Adding preflight concurrency is not required
by this output-cleanup direction.

## Acceptance

Review the rendered prefix position, ordinal padding, variable prefix lengths, color boundaries and
coordinator contrast. Behavioral tests cover interleaving, streams, prompts, interrupted progress,
suppression and unchanged batch outcomes. Do not pin authored message wording. Permanent docs ship
with the behavior.

The FRD and the dot-line interruption response require operator disposition before implementation.
Published feedback/fix authorization for this new PR is requested separately rather than inferred
from the completed batching PRs.

## Operator rulings

2026-11-30, Agention thread 4, message 4, authenticated operator. This acceptance record supersedes
the draft status above; the preceding requirements are unchanged.

- Question: "When worker output interrupts a dot line, use append-only dot-only continuation runs,
  or keep a live repainted terminal status line?" Answer: "Append-only continuation".
- Question: "Accept the attached R1-R6 as this effort's governing requirements and authorize
  implementation in a new PR with up to 3 published feedback/fix rounds total?" Answer: "Accept and
  implement".

2026-12-01, Agention thread 4, message 8, authenticated operator.

- Question: "Authorize #1010's ready handoff with only the exact 68 residual #996 local-native cases
  excepted, keeping raw failures disclosed and required hosted CI plus all other checks passing?"
  Answer: "Require fixing #996 first".
