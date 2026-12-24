# macOS Keychain secrets

## Status and authority

Current status: accepted by the operator in the ruling below. Earlier draft-status text records the
proposal before that acceptance.

This proposal awaits authenticated operator acceptance and designation in Agention thread `#159`.
Implementation has not started. The operator included macOS Keychain in the secret work and directed
in Agention thread `#153`, message 2:

> Include it but each of these should be shipped individually

The continuing authenticated goal requires merge-ready PRs through the standard development process,
with up to three feedback/fix rounds per opened PR. Overall completion requires the operator to
confirm that all requested secret work is done and working.

## Proposed requirements

- Provide an opt-in native macOS Keychain secret backend through the existing secret framework.
  Non-macOS hosts can load and inspect its configuration but cannot use the native backend.
- Each source selects one traditional file-based keychain by path. Omitting the path selects the
  current user's native default keychain, which is distinct from the whole search list. Existing
  source precedence composes multiple keychains when needed.
- Each mapping supplies an explicit, nonempty service and account for a generic-password item. No
  implicit mapping, Internet-password records, certificates, or cryptographic keys are included.
- Preserve complete exact UTF-8 text, including whitespace and line endings; reject invalid UTF-8
  and NUL. No plaintext fallback store or automatic third-party keyring selection is permitted.
- Registration, validation, readiness, static inspection, client factory construction, and context
  entry perform no native keychain operations or authentication.
- Zero-impact preview prevents native authentication UI, returns no plaintext, and reports
  indeterminate when broader permitted interaction could allow progress. Allowed-impact preview and
  resolution may display native unlock/access UI. Operator-approved authentication may unlock a
  keychain or persist an access grant. Agentworks does not create/delete password items, change
  their contents, directly edit access controls, or create/configure keychains.
- The backend reads no terminal input. Global policy for terminal input remains distinct from native
  authentication UI under the existing framework contract.
- Only confirmed item absence permits source fallback. A missing, invalid, locked, or inaccessible
  source keychain, cancellation, timeout, denied access, malformed payload, or unknown native
  failure must not masquerade as an absent password item.
- Values and native diagnostics remain contained in logs, representations, preview, exceptions,
  subprocess output handling, and cleanup. Native operations use one finite source-turn timeout
  budget; process-launch limitations are reported explicitly rather than promising an
  uninterruptible launch can always be cancelled.
- Permanent documentation explains Agentworks setup, preview effects, default-keychain selection,
  and authentication state changes, linking to Apple documentation for native administration.
- Data-protection/iCloud keychains and Apple Passwords access are outside this proposal. Support for
  those stores would need distinct requirements and access-control analysis.

## Declared-file consumers

The same complete validated backend text serves every consumer, including declared secret files at
VM, admin and agent scopes. Shared declared-files behavior owns delivery, permissions, applied
records, removal and reapplication under ADR 0028; workspace secret files remain unsupported. Values
may reach the explicitly declared destination file, but logs, inspection and persistent bookkeeping
contain neither plaintext nor a digest of the secret value.

Resolve once per operation and declared secret, so an environment reference and a file reference use
the same delivered value. Provider rotation takes effect when the declaring scope is reapplied; it
does not automatically update files or become pending declaration drift. Existing secret-level
`encoding: base64` applies once to all consumers; the file sink writes that delivered text and does
not decode it. This adds no arbitrary binary-payload or local-file secret source.

## Proposed acceptance

Portable tests establish registration, offline behavior, schema/mapping validation, process protocol
validation, source timeout behavior, cleanup, value containment, and typed outcomes. A live macOS
run of the shipped CLI must establish the native ABI, exact bytes, absence versus denied access,
locked keychains, UI suppression, cancellation, and worker termination behavior. Linux tests cannot
substitute for that evidence. Record the tested macOS and Python versions and any remaining limits.
Required gates, private reviews, published PR-level review, and live-test disposition support merge
readiness; operator confirmation remains part of the overall goal.

File-consumer acceptance additionally covers one declared secret referenced by both environment and
a declared file, exact UTF-8 bytes, unchanged explicit-address behavior, rotation only on scope
reapplication, offline inspection and no plaintext/digest in persistent bookkeeping or diagnostics.
Use the current shared consumer tests for lifecycle guarantees rather than cloning them per backend.

Native persistent approval may apply to the Python interpreter executing the worker and therefore
may authorize other scripts run by that interpreter. Verify actual grant identity on macOS; do not
promise a grant isolated to Agentworks or to one script. This consequence is part of scope
acceptance.

## Operator ruling, 2026-12-24

In authenticated Agention thread `#159`, message 5, the operator selected:

> Accept this scope

in answer to accepting the updated generic-password/file-keychain scope, including interpreter-level
native approval consequences, and designating this SDD.
