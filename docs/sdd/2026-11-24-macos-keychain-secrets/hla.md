# macOS Keychain backend architecture

## Integration

Proposed response to the draft requirements, pending acceptance in Agention thread `#159`.

Ship `macos-keychain` as an opt-in system plugin and version-3 secret backend, in the same
distribution as other first-party plugins. Imports and models remain portable. Offline readiness
reports native availability from the host platform without loading Security or accessing a keychain.
Reuse the current source registry, mapping validation, precedence, and closed results.

Each source binds one keychain path or the native default keychain. Require explicit service and
account mappings and a finite timeout using the existing source timeout convention. Do not search
the entire native search list implicitly. No core contract or cross-platform keyring framework is
needed.

## Native worker isolation

The file-keychain API's UI control is process-local. Run native operations in a dedicated Python
worker process so zero-impact preview can disable that control without changing the CLI's own
setting. This is isolation for a concrete native global, not a new plugin execution framework.

Start the worker only inside the selected preview or resolution method, using the current Python
executable and packaged module. Use standard `Popen` and `communicate` with batch input, captured
byte streams and the remaining interval from one operation-local source deadline. The client
establishes that deadline at construction, following the existing 1Password pattern. Request
conversion and serialization consume the same interval; refuse an exhausted handoff before launch,
and pass only the remainder to `communicate`. The standard `Popen` context owns pipe closing; an
exceptional exit explicitly kills and waits for the child before propagating. Python's
`subprocess.run` KeyboardInterrupt path can return before reaping a detached worker, so one small
execution helper owns that lifetime. The same helper serves AWS's real credential-process consumer
with closed stdin; its only two input shapes are private batch bytes and no input. Its input pipe
carries only the validated batch; no terminal input is inherited. Detach the controlling terminal
where supported. Do not place values in arguments, files or logs. The parent owns cancellation,
child reaping and pipe cleanup; never forward stderr or tracebacks. The one client deadline shrinks
across its source turn; do not add a later-started worker deadline or discard a successful reply
through a second elapsed-time check. Native process creation cannot always be stopped on every
platform, so do not promise an absolute wall deadline that includes an uninterruptible launch. No
bespoke pipe controller is needed solely to wrap the standard subprocess lifecycle.

Use a small lazy `ctypes` binding to the macOS Security and CoreFoundation frameworks. Declare exact
ABI signatures and ownership. Each child owns one intent and batch: set its native interaction
policy once and retain it through native cleanup. Process exit discards the setting; no getter or
restoration path is needed, and the CLI's own setting never changes.

Obtain a concrete keychain reference with `SecKeychainOpen` or `SecKeychainCopyDefault`, then check
status. Opening a reference alone does not prove that the file exists. At zero impact, locked state
is indeterminate; under allowed impact, explicitly unlock when necessary so cancellation/errors
surface before item search. Do not relock during cleanup: authentication state can be shared with
other applications.

Call `SecKeychainFindGenericPassword` with that concrete keychain and nonempty service/account
buffers plus explicit byte lengths. Copy returned password data with its explicit length, never NUL
termination. Release native password memory and retained references in `finally`. There is no
keychain close API to invent. The detached worker does not receive the parent's terminal interrupt;
ordinary ownership and cleanup cover native cancellation without simulated Python-cancellation flags
around every native call. A native password-buffer release failure refuses the value rather than
reporting success after failed cleanup.

## Results and containment

Preview fetches and validates the data inside the child, then returns only a closed availability,
missing, failure, or indeterminate status. Resolution may return the validated string through the
private result pipe and then the framework's redacted `BackendResolved` boundary. Check exit status
and convert one JSON document into the existing closed result types, without a second protocol
schema. Conversion failures return `EXTERNAL` without displaying the reply. Core already validates
complete requested result keys, intent legality and backend-returnable failure reasons; let it own
those checks and its `BACKEND_PROTOCOL` outcome. Validate strict UTF-8 encoding at value conversion,
since core's NUL check alone cannot protect the later declared-file encoder. Preview workers never
transmit a value field. Do not police extra first-party fields or revalidate the typed interior.

Only a specific item-not-found status after a valid source preflight is ordinary missing. Source
absence, denial, cancellation, native interaction restrictions, timeout, and invalid text remain
distinct failures or legal preview indeterminate. Native status handling must be verified against a
real macOS fixture. Account for lock/removal races conservatively; do not retry with another
keychain identity or claim that a preflight makes native state immutable.

## Collateral and verification

Update the installed plugin index, plugin inventory/descriptions, sample config comments,
secret-system README and guide shell, and packaged topic prose. Explain that native approval can
unlock the keychain or grant access, and that cleanup does not reverse those operator choices.

Tests on Linux/Windows cover portability and parent protocol/lifecycle semantics. Independent
private project, complexity, and correctness/security reviews precede ready handoff. The standard
published integration tester must exercise this exact build on macOS; its native observations, not
simulated status codes, determine live coverage.

## Declared files and selection evidence

The merged declared-files consumer registers ordinary secret names in the existing resolution pass
and UTF-8-encodes the delivered strings. Preserve strict UTF-8-encodable text, including empty
strings and exact line endings; reject invalid text before it reaches file preparation. This
prevents a later encoder exception from retaining the plaintext. Backend results precede the shared
secret-level encoding transformation; do not apply it again in the backend or file sink.

Current mappings address an item explicitly, so preview and resolution leave `selected_identifier`
unset. The explicit service/account mapping identifies the item; this metadata is not a native
persistent reference or credential carrier. If an independently accepted future item selector is
added, both successful preview and resolution supply its provider-grammar-validated selected item
name. Never put a value, digest or credential in that field.

The shared resolver and prepared-files handover carry selection metadata into applied record
version 2. Instance describe exposes it as `last_selected_identifier`: historical evidence of the
last successful file application, not a new provider lookup. Reapplication observes rotation and may
update that evidence without rewriting identical bytes. No automatic refresh or provider-drift
comparison is added. Reuse ADR 0013/0028 and the shared file implementation rather than duplicating
its lifecycle, redaction or bookkeeping inside each backend.

## Current integration baseline

Design baseline: main `54ba3adcd229599fdfd35a210d8496c4d6eeb3fd`, including merged
[declared files #1046](https://github.com/WayfarerLabs/agentworks/pull/1046),
[1Password tags/exact text #1081](https://github.com/WayfarerLabs/agentworks/pull/1081), and
[selection evidence #1082](https://github.com/WayfarerLabs/agentworks/pull/1082). Azure and
1Password are available sibling examples. The version-3 backend contract already admits optional
selection evidence; this design needs no contract-version bump or new file API.

[PR #1080](https://github.com/WayfarerLabs/agentworks/pull/1080), inspected at `92a463c4e`, is still
a draft. It proposes the closed `PERMISSION_DENIED` reason and clearer mixed-structural-union
errors. Before implementation handoff, recheck its disposition and the actual shared enum/schema.
Use the new reason only after that shared contract lands or with an explicit dependency on its
owner's branch; otherwise retain the supported closed taxonomy. Do not add a provider-local enum, a
string fallback or a copy of generic schema error logic. Authentication, access denial, invalid
version state and ambiguous refusal remain failures, never ordinary absence. A generic HTTP 403 is
not by itself sufficient evidence of the particular refusal cause.
