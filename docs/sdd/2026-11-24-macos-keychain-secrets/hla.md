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
those checks and their shared failure outcomes. Validate strict UTF-8 encoding at value conversion
to enforce this backend's native password-text contract; the broader shared byte-preserving delivery
boundary does not relax that policy. Preview workers never transmit a value field. Do not police
extra first-party fields or revalidate the typed interior.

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
and encodes delivered strings as UTF-8 with `surrogateescape`. This preserves undecodable OS bytes
when another source supplies them. This backend retains its strict UTF-8 text contract: preserve
empty strings and exact line endings, and reject invalid provider text before returning a value.
Core also rejects NUL and values that cannot encode with `surrogateescape`, without retaining the
codec exception or plaintext in diagnostics. Backend results precede the shared secret-level
encoding transformation; do not apply it again in the backend or file sink.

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

Original design baseline: main `54ba3adcd229599fdfd35a210d8496c4d6eeb3fd`, including merged
[declared files #1046](https://github.com/WayfarerLabs/agentworks/pull/1046),
[1Password tags/exact text #1081](https://github.com/WayfarerLabs/agentworks/pull/1081), and
[selection evidence #1082](https://github.com/WayfarerLabs/agentworks/pull/1082). Azure and
1Password are available sibling examples. The version-3 backend contract already admits optional
selection evidence; this design needs no contract-version bump or new file API.

The earlier integration baseline, main `fa867ce3f74c7cc81399061ced8ab68cbbabc2f3`, includes
[PR #1080](https://github.com/WayfarerLabs/agentworks/pull/1080), alongside
[1Password resolution provenance #1084](https://github.com/WayfarerLabs/agentworks/pull/1084). Use
the shared closed `PERMISSION_DENIED` reason only when the provider's structured response
establishes that the authenticated identity lacks permission. Ambiguous refusals remain
`LOOKUP_REJECTED`; bare HTTP 403 or gRPC permission-denied status does not establish that cause.
Authentication, access denial and invalid version state remain failures, never ordinary absence. No
provider-local enum, string fallback or copy of generic schema error logic is introduced. The shared
core owns mixed-structural-union errors and selected-identifier validation: an unsafe identifier
rejected by result construction becomes `UNEXPECTED`; a forged result that bypasses construction
becomes `BACKEND_PROTOCOL`. This design uses the real shared contract without a contract-version
bump.

The previous integration baseline was main `3c34ef3e346e0f59d09e7be27e6a977794a63579`, including
[byte-preserving file delivery #1109](https://github.com/WayfarerLabs/agentworks/pull/1109) and
[session launch error containment #1111](https://github.com/WayfarerLabs/agentworks/pull/1111). The
shared contract permits either bytes decoded with `surrogateescape` or a malformed-value refusal for
invalid UTF-8; this backend keeps the latter policy. File delivery, replacement-decoded guest-output
redaction and session error containment remain shared core responsibilities. No provider decoder,
fallback rule, selection evidence or dependency changes are needed for this integration.

The previous integration baseline was main `61b7217e1c56907b7bc35ddb29e63cef9fd3b4fc`, including
features PRs 1031 through 1036 and the 0.22 release. Feature activations register their secret
references with the ordinary resolver before execution; their private environment uses those
resolved values. Core checks emitted environment entries and hints against the activation's own
secret values before accepting them. Operation-wide diagnostics redact the complete resolved set,
rather than asking prepared files for a separate redaction list. These are shared consumer duties;
this backend's version-3 contract, strict text policy, fallback and selection rules stay unchanged.
The feature lifecycle and its emitted state remain outside the secret backend.

The previous integration baseline was main `c15055c4ffb3053b3f94e97862830adc07c5e98a`, including
[feature-scoped files #1093](https://github.com/WayfarerLabs/agentworks/pull/1093). Core combines an
owner's authored files with the files its features keep at that scope. Only VM and user facets may
keep files, and a feature's secret file must name a secret its config references outside its private
environment. These files use the shared preparation, application and selection-provenance path.
Authored entries take precedence; conflicting feature entries are refused before secret resolution.
The backend supplies its ordinary result without a feature-specific lookup, lifecycle or file
implementation. Its contract, text policy, fallback and selection rules remain unchanged.

The previous integration baseline was main `9534bddbc364e2e8f3c73753f47c197fe7f4d9f6`, including
[feature-private files #1094](https://github.com/WayfarerLabs/agentworks/pull/1094) and the shared
command/error redaction changes in PRs #1132 and #1125. Feature-private file references register
with the ordinary resolver. Core creates their per-run files on guest tmpfs, supplies their paths to
the invocation and attempts bounded removal when it exits, warning if removal fails. Private
environment and file declarations are excluded from applied feature config and from evaluating
persistent scope files. Shared command redaction remembers accepted values before and after an
encoding transform for the CLI invocation, including values resolved by worker threads, so error
rendering and diagnostic logs can sanitize them after an operation releases its values. These
consumer and diagnostic lifetimes remain outside the backend, whose result, strict text policy,
fallback and selection behavior are unchanged.

The current integration baseline is main `7a1baa4f0b4ab3dd21050a0f67032daff46adfa1`, including
[applied environment records #1100](https://github.com/WayfarerLabs/agentworks/pull/1100).
Operations compose from each scope's applied environment and its feature setup records through the
shared `EnvScopes` reader. The scope's existing create, reinit, repair or session-launch operation
applies its declarations. For scopes with applied records, changing a referenced secret name waits
for that application; rotating the value under the same name reaches the next launch without
reapplying environment declarations. A legacy scope without a record still uses current declarations
until 0.24.0, as described in ADR 0030. Declared secret files still change only when their declaring
scope is reapplied.

Environment records retain secret names and declaring or emitting ownership, never resolved secret
values, their digests or the source that supplied them. Core uses the same scope view to collect
needed secrets, choose winners and compose the launch. Feature emissions retain their existing
private-input and workspace restrictions. An unreadable record refuses a launch that needs it;
pending declarations and stale running sessions remain distinct. Shared core owns record validation,
precedence, rechecks, diagnostic redaction and file lifecycle under ADR 0030. The Azure feature's
guest CLI sign-in remains separate from workstation credentials used by secret backends. This
alignment does not change provider code, credential selection, dependencies, text policy, fallback
or selection evidence.

## Native refusal classification after PR 1080

The shared permission reason is available, but Keychain's handled authentication and interaction
statuses do not establish an authenticated identity's missing permission. Preserve their existing
closed authentication, interaction and lookup-refusal results. Do not infer a grant-access hint from
a locked keychain, suppressed UI, `errSecAuthFailed` or an unknown native status. Native
cancellation and genuine item absence retain their existing handling. No new native API or status
probe is required by this contract update.
