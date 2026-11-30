# Rendering and integration

## Physical lines

An indexed target prefix is `[ordinal/total resource:name]` followed by one space, with only ordinal
left-padded with spaces to `len(str(total))`. Prefixes start the physical line. Indentation, heading
decoration and severity text follow them. A palette cycles by selection ordinal, not completion
order or active worker count. Keep prefix color resets independent from severity styling, and do not
use background colors.

Semantic emissions retain role, level and target metadata until presentation. Handle multiline
messages as one serialized group. Empty separator lines must not carry unrelated target text or
leave a partial prefix. Progress handles that outlive their lexical target scope retain immutable
presentation, never domain authority. Do not alter the separate WSL2 download progress behavior
merely to change batch heartbeat formatting.

## Coordinator line ownership

The shared emission lock protects partial-line state as well as complete writes. An open heartbeat
line has one owner and stream. Close it before any normal emit, stream switch or prompt; prompts
never race the reporter while reading. Suspend ticks during interactive input, then resume the same
phase without a repeated label. Every incremental write flushes and uses the existing dead-sink
guard.

Retain the reporter's fresh context, five-second cadence, exit acknowledgement and joined disposal.
Closing a line is part of disposal. Preserve the current rule that a reporter failure does not
replace an already-unwinding body failure, and that already-returned receipts remain reportable when
presentation fails. No indefinite output buffering, extra native lock, copied authority or screen
manager is needed.

## Complete integration inventory at main d33989171

- Agent preparation: target candidate acceptance, template binding, preflight and deferred overlay
  reporting in `agents/manager/_reinit_batch.py` and `_reinit.py`.
- Session preparation: definition/acceptance, held launch preflight and value validation in
  `runtime_state/_session_batch_prepare.py`; stop repair/validation in `_session_batch_stop.py`;
  `--spec` pre-call and deferred output in `sessions/manager/_spec.py`.
- Execution: dispatcher admission, worker and completion/release scopes in `orchestration/batch.py`.
  Preserve full-selection identities across stop lanes.
- Results: target rows and cleanup warnings in `_session_batch_models.py` and
  `_reinit_batch_models.py`, plus per-target teardown receipts.
- Control: shared VM preparation, consent, union resolution, SSH synchronization, aggregate
  summaries and invocation-wide cancellation. Keep these unprefixed and uncolored, including errors
  rendered at the CLI boundary.
- Initial pooled session observations can report both row-owned and VM-owned warnings. Preserve that
  ownership distinction; do not assign a shared warning to an arbitrary target simply because its
  request encountered it first.

## Verification

Use sentinel payloads rather than authored prose. Check actual physical prefix position, ordered
index/total across mixed lanes, color resets, severity roles, destination streams, nested/fresh
contexts and restoration. Synchronize concurrent tests with events, not timing guesses. Exercise
interleaved dots/messages/prompts, NO_COLOR, redirects, dead pipes, real sink failures and joined
cancellation. Keep existing outcome, redaction, native-lock and receipt regressions intact.
