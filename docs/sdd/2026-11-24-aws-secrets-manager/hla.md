# AWS Secrets Manager backend architecture

## Status

Response to requirements accepted in Agention thread `#157`, message 5, including tag selection. The
selector extension is reviewed before implementation handoff.

## Integration and lifetime

Register `aws-secrets-manager` as a version-3 secret-backend capability of the existing `aws`
plugin. Keep its EC2 capability and plugin enablement behavior. Reuse the framework's source
registry, per-source mapping validation, source-first resolution, preview, and closed results. Do
not change the backend contract. Follow the now-merged Azure and 1Password siblings.

A source binds one region and optional named AWS profile. A mapping selects one secret by name or
complete ARN, with an optional version ID or staging label. A string shorthand selects the current
version. Missing mappings are not applicable; there is no implicit name convention.

Use the already declared official Boto3 dependency. Create a dedicated SDK session and client inside
the selected preview or resolution method. Factory construction and context entry remain
resource-free. Close the operation-owned client before returning, including failure and cancellation
paths. Reuse it only within that selected method's source turn.

Use finite service connection/read timeouts and bounded retries. Credential-process execution, if
allowed, also has a finite timeout and guaranteed cleanup. These bounds are not a source-wide
deadline. Do not expose a deadline setting without enforcing it across credentials, retries,
requests, and cleanup.

## Native authentication and impact policy

Retain native credential-provider order and explicit-profile precedence. Policy checks belong where
a provider is reached: skipping a blocked provider could select a different identity. Never
automatically invoke an AWS login command or substitute another identity after a selected credential
fails.

At zero-impact preview, progress through unattended native credentials and cached sessions. A
reached credential process returns impact-limited indeterminate before it can request operator
action. A reached native MFA prompt fails authentication under every intent: this backend cannot
service that challenge, so broader impact would not permit progress. Do not treat every
authentication failure as indeterminate: broken, missing, rejected, or expired credentials are
definitive failures unless a concrete reached action boundary could permit progress.

At maximum-impact preview or resolution, a configured credential process may run through an
operation-owned bounded private-process helper: captured bytes, closed stdin, a finite timeout and a
detached terminal where required. The same small helper serves Keychain's real batch-input consumer;
it uses the standard `Popen` context to close its streams, one finite `communicate` timeout, and
explicit kill/wait on exceptional exits. Process creation can delay cancellation and is not an
absolute source wall deadline. This avoids `subprocess.run` returning before a detached child is
reaped on SIGINT. No runner framework is needed. Out-of-band provider UI remains permitted by the
framework's impact semantics. The current interaction broker requests the final declared secret, not
an MFA code; repurposing it would mislabel the interaction. A reached native SDK MFA prompt
therefore fails authentication without reading a terminal. Operators authenticate externally or
provide an already usable session.

Implement these guards per SDK session, including role `source_profile` chains created through the
SDK's profile-provider builder. Avoid global patches and provider removal. Behavioral tests must
exercise the real installed credential chain with isolated configuration, including nested profiles,
because mocks of the session factory cannot prove these boundaries.

## Values, failures, and containment

Use `GetSecretValue` for preview and resolution. Preview validates the returned value, discards it,
and reports only availability. Resolution returns only the complete validated text. SDK binary
responses are bytes; strict UTF-8 decoding must not apply a second Base64 decode. Preserve empty
text, whitespace, and line endings; reject NUL, invalid UTF-8, missing payloads, and ambiguous or
malformed response shapes. Also validate SDK string values can encode as strict UTF-8 before
returning them; a surrogate-containing string must fail as malformed value without exposing it.

Map structured service error codes and SDK exception classes to existing closed results. Only
`ResourceNotFoundException` from an actual `GetSecretValue` read permits fallback. The same code
from credential refresh or listing is a hard failure. Permission, decryption, invalid request,
credential, transport, and unknown errors remain failures. Never project native exception text or
retain it as an outward exception chain. Keep provider diagnostics contained throughout credentials,
service work, and cleanup, including caller-installed child log handlers under debug logging. Share
the small logging context across Azure and AWS operations, using one reentrant lock,
provider-specific logger roots, and exact handler/propagation restoration. The separate GCP backend
has the same concrete behavior and will adopt this identical helper in its own authorized round;
that conversion is pending and is not part of this AWS tree.

## Collateral and validation

Update the secret-system README, retained secret guide shell, plugin metadata, and sample plugin
comments in the implementation PR. Put AWS setup, permissions, and credential-provider detail behind
links to official AWS documentation. Do not add plugin topic discovery merely to give this backend a
dedicated guide topic.

Test typed models and schema parity, operation lifecycle, exact values, provider failure taxonomy,
logging, real native credential policy, plugin enablement, and resolver fallback. Run required local
gates and all three private quality lanes before a ready handoff. Published PR-level review and the
standard integration tester remain independent acceptance evidence.

## Declared files and selection evidence

The merged declared-files consumer registers ordinary secret names in the existing resolution pass
and encodes delivered strings as UTF-8 with `surrogateescape`. This preserves undecodable OS bytes
when another source supplies them. This backend retains its strict UTF-8 text contract: preserve
empty strings and exact line endings, and reject invalid provider text before returning a value.
Core also rejects NUL and values that cannot encode with `surrogateescape`, without retaining the
codec exception or plaintext in diagnostics. Backend results precede the shared secret-level
encoding transformation; do not apply it again in the backend or file sink.

Direct mappings address an item explicitly, so preview and resolution leave `selected_identifier`
unset. A version alias or stage selecting a version of that named item does not change this rule and
is not concrete-version provenance. The operator-accepted metadata selector described below supplies
its provider-grammar-validated selected item identity in both successful preview and resolution.
Never put a value, digest or credential in that field.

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

## Accepted tags selector

Keep the existing scalar/name arm and its historical version options. Add a distinct closed
`tags`-only mapping arm, mutually exclusive with direct-name and version fields. It selects the
current/latest version of a newly selected item; explicit historical access remains available
through the direct arm. No hidden fallback from a selected invalid item or inaccessible version is
permitted. A static description identifies the metadata selector, never an unperformed selection.

On the first reached selector lookup, enumerate the source's native metadata listing to exhaustion,
including empty intermediate pages. Use no server filter initially: exact all-pair matching occurs
locally, so provider prefix/substring rules cannot silently change selection. Reuse metadata within
that operation's source turn only, without persistent metadata or plaintext caches. Detect repeated
continuation tokens and malformed relevant metadata; a partial listing cannot establish a winner or
ordinary absence. Use the native SDK paginator for request assembly. Its consecutive-token check
does not cover a longer cycle, so retain a small observed-token guard and exercise both cases with
the real client and bounded-call assertions. Deduplicate candidates by ARN without imposing an
atomic-listing promise on repeated tag observations.

Choose the unique newest observed matching item by `CreatedDate`, not version creation, modification
or rotation time. Preserve the provider timestamp's full precision. Distinct items tied at the
newest instant fail as `LOOKUP_REJECTED`; repeated appearances of the same native identity must not
create a false tie. Matching items missing metadata needed for ordering fail rather than being
quietly treated as oldest. A successfully exhausted listing with no matches is ordinary missing.

Read the selected complete ARN. Any listing failure or selected-item read failure is hard failure,
including a deletion race after selection. Do not choose an older match, hide denial as absence, or
fall back to another source after a selected-item error. Return a selected identifier only after
validating both provider identity and payload. Resolution and preview use the same selection and
validation; preview returns no plaintext.

The listing is not an atomic snapshot and can lag recent mutations. Document the winner as the
unique newest match observed in the completed listing, without immediate-rotation or transactional
claims. Reapplication is still required for declared files. Metadata selectors add listing
permission; direct lookups must continue to work without it.

AWS-specific shape: `tags` is a nonempty map of up to 50 exact pairs, with keys of 1 to 128
characters and values of 0 to 256 characters. Empty values and native Unicode are valid. Apply
terminal/display safety without trimming or case normalization; do not apply Azure's requirement for
nonempty values or a tag-write-only restriction to read selectors. Native filter fields are prefixes
and cannot establish paired equality, so leave `Filters` absent.

Call paginated `ListSecrets(IncludePlannedDeletion=False)` in the selected account and source
region. Ignore entries marked deleted. `CreatedDate` is item creation; do not rank with
`LastChangedDate`, `LastRotatedDate`, version creation or cached version-stage metadata. Read the
winner by its complete ARN with no version selector, which means `AWSCURRENT`. Use that same
validated ARN as `selected_identifier`, distinguishing resources recreated with the same name.

Only a complete no-match listing permits missing. A selected `ResourceNotFoundException` is
`LOOKUP_REJECTED`; this AWS exception can use HTTP 400, so classify its structured code rather than
assuming HTTP 404. Listing needs `secretsmanager:ListSecrets` with resource `*`; access needs
`secretsmanager:GetSecretValue` and applicable KMS decryption permission. AWS explicitly warns that
listing may omit changes from the preceding five minutes. No automatic consistency-wait loop is
added.

## Native credential-file reads

The native SDK's config and credential readers can reopen descriptor aliases after an `isfile`
check. Preserve the no-stdin boundary at the actual reads, including configuration, shared
credentials, web identity, token caches and a container authorization-token file. Use one neutral
checked-regular-file reader shared with Azure and GCP; SDK-specific callers retain their native
error translation and absent-file semantics. The shared helper does not introduce a new backend
contract, credential selector or temporary plaintext file.

Check known POSIX descriptor aliases, including ASCII case variants, during bounded
component/symlink traversal, before following them. Fully resolving a symlink first can hide an
alias behind the regular file supplying stdin. Preserve ordinary projected-file symlinks and parent
segments; retain native Windows resolution. This checks only the selected path, never standard-input
metadata or inode identity.

The bounded AWS adapter belongs to each operation's SDK session. Inject checked in-memory parsing
and token/cache readers through available public constructors, retaining the SDK's profile-map and
nested-option parsing. Where no public file-reader seam exists, isolate the smallest per-session or
per-provider hook and anchor it with tests of the actual locked SDK chain. This includes nested
source-profile providers; do not remove providers to enforce interaction policy or patch module
globals. Preserve native parsing, identity order, refresh behavior and genuine absence handling.
Checked token caches also retain the native provider-specific write serializer, including SSO expiry
representation, so a refresh cannot silently change the shared cache format. Before replacing a
hook, require its expected attribute to exist; an unsupported SDK shape fails authentication without
running the unguarded native behavior. Ordinary package installations are not constrained by the
repository lock. Retain checked parser hooks at native provider loads that reopen configuration or
credential files after `full_config` was populated.

The shared reader/Azure extraction is a separable implementation commit so the other backend can
reuse identical code. Integration and review must preserve Azure's valid regular-file, absence and
cancellation behavior while consistently refusing unsafe aliases. This extraction is justified by
actual provider consumers; no speculative shared-runner or credential framework precedes the
features.

## Structured permission refusals after PR 1080

For native Secrets Manager `GetSecretValue` or `ListSecrets` responses, the structured error codes
`AccessDeniedException` and `NotAuthorized` establish a missing permission and map to the shared
`PERMISSION_DENIED` reason. AWS documents these codes in its
[common API errors](https://docs.aws.amazon.com/secretsmanager/latest/apireference/CommonErrors.html).
Use the error code and operation, not the HTTP status or diagnostic message. The same codes from
credential-provider operations do not establish a Secrets Manager access failure. Ambiguous
`AccessDenied`, decryption failures and invalid state retain their supported closed failures. Core
owns normalization, authorization errors and grant-access guidance; denial stops fallback in both
preview and resolution without retaining provider diagnostics.
