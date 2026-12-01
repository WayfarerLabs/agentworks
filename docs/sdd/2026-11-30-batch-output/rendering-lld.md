# Rendering and integration

## Physical lines

An indexed target prefix is `[ordinal/total resource:name]` followed by one space, with only ordinal
left-padded with spaces to `len(str(total))`. Prefixes start the physical line. Indentation, heading
decoration and severity text follow them. A palette cycles by selection ordinal, not completion
order or active worker count. Keep prefix color resets independent from severity styling, and do not
use background colors.

Semantic emissions retain role, level and target metadata until presentation. Handle multiline
messages as one serialized group. Empty separator lines must not carry unrelated target text or
leave a partial prefix. Preserve existing captured-presentation behavior of generic progress
handles; do not extend that protocol for hypothetical batch consumers. Its current production
consumer is WSL2 rootfs download during VM creation, not this joined batch heartbeat.

## Coordinator line ownership

The shared emission lock protects one current stdout dot run as well as complete writes. Close that
run before normal output to either stream. Around a real prompt, suspend ticks under the lock,
release the lock before the handler reads input, then resume in `finally`. Do not hold the emission
lock through user input or maintain a per-stream owner map. Every incremental write flushes and uses
the existing dead-sink guard.

Retire partial-line state on ordinary sink exceptions, even if its forced newline or flush fails. A
real failure while another writer closes it belongs to the progress owner, not that writer's target
or stream. Record it for the owner's joined disposal path and still attempt the unrelated message or
prompt, especially a healthy stderr diagnostic after stdout fails. The unrelated write retains its
own existing failure semantics. Do not turn a coordinator presentation failure into a target outcome
or lose an already returned receipt because a warning happened to arrive next.

The physical-line guarantee assumes the destination accepts writes. After a genuine stdout write or
flush failure, the transcript may be incomplete, and a later successful write after the sink recovers
may continue its partial line. Keep that limitation explicit rather than adding a recovery framework
or making healthy stderr depend on another stdout attempt. A private regular-file probe at eda2499ac
demonstrated this with a rejected newline at a file-size limit followed by lifting the limit; it did
not demonstrate a splice on a continuously writable sink. The original I/O error remains reportable.

Caller `KeyboardInterrupt` is different from a sink failure: leave or restore the pending terminator
so joined disposal or the next emission can retry it. Propagate the interrupt without deferring it
across a potentially blocking write. A harmless extra newline if the signal followed the bytes is
preferable to joining a cancellation notice onto the dots. Keep the first caller interrupt and the
existing draining/exit behavior.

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
- Deferred dispatch diagnostics: preserve the existing selected target index through sanitization
  and rendering of admission, submission, completion and release failures. These are target-owned
  even when the coordinator emits them after dispatch; do not flatten away their identity. The later
  loops in `_session_batch.py` and `_reinit_batch.py` already have those indices. Reporter and
  invocation aggregate failures remain coordinator-owned.
- Control: shared VM preparation, consent, union resolution, SSH synchronization, aggregate
  summaries and invocation-wide cancellation. Keep these unprefixed and uncolored, including errors
  rendered at the CLI boundary.
- Initial pooled session observations can report both row-owned and VM-owned warnings. Preserve that
  ownership distinction; do not assign a shared warning to an arbitrary target simply because its
  request encountered it first.
- Request-wide manifest warnings and deprecations clear target identity at their emitting boundary
  in `bootstrap.load_request_registry`, including a fresh worker's registry build. Preserve warning
  counts and deduplication; do not copy request-warning state into workers, suppress newly observed
  advisories or move registry loading to obtain presentation.

## Verification

Use sentinel payloads rather than authored prose. Check actual physical prefix position, ordered
index/total across mixed lanes, color resets, severity roles, destination streams, nested/fresh
contexts and restoration. Synchronize concurrent tests with events, not timing guesses. Exercise
interleaved dots/messages/prompts, NO_COLOR, redirects, dead pipes, real sink failures and joined
cancellation. Include a failed forced stdout newline followed by healthy stderr output, charged only
to the progress owner at disposal, with returned receipts preserved. Keep existing outcome,
redaction, native-lock and receipt regressions intact.

Exercise actual interrupted dispatcher completion, early missing-row and configuration-advisory
rendering on a TTY, and ambient advisories during both caller and fresh-worker registry
construction.
