# GCP Secret Manager backend architecture

## Integration and addressing

Response to requirements accepted in Agention thread `#161`, message 5, with the Secret Manager
label choice in message 7. The selector extension is reviewed before implementation handoff.

Contribute `gcp-secret-manager` as a version-3 secret backend from the existing `gcp` plugin. Reuse
the source registry, mapping validation, closed results, preview and source precedence. Do not add a
provider abstraction or change the generic backend contract.

A source binds one explicit project and optional regional location. A mapping carries one secret
name and optional version/alias, with a scalar name shorthand for `latest`. No mapping means not
applicable. Construct the native version resource and endpoint deterministically from validated
config. Regional paths and endpoints must remain paired; global paths must not be silently sent to
regional endpoints or vice versa.

Use the official Secret Manager SDK and an explicit CRC32C dependency. Create credentials and an
operation-local native gRPC transport only inside the selected method. Factory and context entry are
resource-free. The transport uses the selected global/regional public service endpoint, provided
credentials, and no client-certificate callback. Control authentication HTTP separately as described
below; omitting only the service callback does not disable every SDK discovery path. Avoid custom
service endpoints. Close transport resources within the operation, including failure and
cancellation paths.

## Credential selection and supported forms

Keep native ADC precedence while avoiding unnecessary project discovery: the source already selects
a project. Generic ADC loading can refresh external credentials or invoke gcloud before returning.
Instead select the appropriate credential file, read it once as regular-file input, validate its
discriminator/source structure, and use public typed credential loaders on that same parsed mapping.
A selected invalid or unsupported credential does not permit identity fallback.

Support the proposed service-account, stored-user/workforce, impersonation, file/URL federation, AWS
federation and attached-metadata forms. Retain native scope and quota-project semantics. Reject
executable, certificate-sourced, GDCH and unknown credentials before their loader can run. Inspect
nested credential descriptions before constructing impersonated credentials, retaining only the
public loader's supported source forms rather than inventing arbitrary recursive impersonation. Do
not enable interactive reauthentication for stored-user credentials.

Token-file reads must also remain regular-file reads during refresh; a path stat followed by an
unguarded later SDK read is not sufficient. Use the public subject-token supplier seam where needed,
preserving native file-format semantics. Supported URL suppliers are unattended token sources; no
browser, login command, certificate helper, or terminal challenge is launched.

No supported authentication path requests operator interaction. Therefore preview at either impact
and actual resolution can use the same policy; unsupported providers fail authentication under every
intent rather than returning a false impact-limited indeterminate.

## Values, failures, and diagnostics

Use the native access operation for preview and resolution. Check payload presence, checksum
presence and value, then decode SDK bytes once with strict UTF-8 and reject NUL. A valid empty
payload remains an empty string; an absent checksum is distinct from a present checksum of zero.
Preview validates and discards the data before returning only availability.

Map native credential exceptions and raw gRPC status evidence into the current closed results.
Confirmed not-found permits fallback; permission failures, disabled/destroyed state, invalid
requests, authentication errors, transport failures and unknown errors remain hard failures. Never
reinterpret `latest` as a search over enabled versions.

Contain provider logging throughout credentials, access, and cleanup, including existing child
handlers and debug response logging. Never forward or chain native exception text. Use finite
authentication and service HTTP timeouts and bounded retries. Multiple phases may consume several
intervals, so these bounds are not a source-wide wall deadline. Use the identical small shared
logging context already consumed by Azure/AWS, with one reentrant lock and provider-specific roots.
All converted backends must serialize replacement and restore original handlers and propagation; an
independent GCP lock cannot coordinate their overlapping logger roots.

## Collateral and validation

Update GCP plugin metadata/inventories, sample config comments, secret-system documentation, the
existing GCP guide, and retained secret guide shell. Explain the supported ADC envelope and external
login setup without duplicating Google's manuals.

Behavioral tests must exercise real credential constructors and SDK request boundaries with
synthetic files/HTTP responses, not merely replace the outer client factory. Cover identity
precedence, forbidden providers, safe file refresh, mTLS-command suppression, exact bytes, checksum
presence/zero, endpoint routing, closed errors, and resolver fallback. Private project, complexity
and correctness/security reviews precede ready handoff. Published review and live integration
evidence independently determine merge readiness.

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

## Locked authentication transport boundary

The source review is anchored to locked google-auth 2.61.0. Normal `google.auth.default()` is not a
sufficient operation-local wrapper: project discovery may invoke gcloud without a subprocess
timeout, and external-account loading may refresh before returning. The executable provider requires
literal `GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES=1`; when enabled its unattended process inherits
stdin despite having a provider timeout. These facts justify the stated public typed-loader envelope
under the secret contract, regardless of the VM plugin's different boundary.

Control both auth HTTP and service HTTP. Version 2.61.0's default auth Requests adapter may lazily
discover an mTLS certificate provider on matching endpoints; that provider can run a command with
inherited stdin and no communication timeout. Supply a small operation-owned implementation of the
public `google.auth.transport.Request`/`Response` protocol with finite requests and no native
certificate discovery. Pass that request through every credential-refresh and service-auth path.
Preserve case-insensitive response headers required by native metadata credentials. Admit only
HTTP(S) at every urllib dispatch, including redirect and proxy re-entry, so URL suppliers cannot
bypass the checked-file boundary through file, FTP or data handlers. Distinguish a genuinely absent
local ADC entry from a present broken or unreadable entry before choosing attached credentials.
Redirects retain authorization only within the normalized origin; remove carried cookies and proxy
credentials before following them. Construct an ordinary public TLS gRPC channel and give it to
`SecretManagerServiceGrpcTransport`. Before each RPC and retry, run the native credential's
`before_request` synchronously with the controlled HTTP request and the actual gRPC
method/service-URL context. Freeze the resulting headers in a per-call metadata credential whose
callback only returns that immutable snapshot. Pass those call credentials explicitly to the public
SDK transport callable. This preserves SDK serialization and native authorization/quota headers
without C-owned callback threads performing credential refresh, file reads or HTTP. A late callback
cannot observe another call's changed headers. Own and close the channel and auth HTTP resources
within the selected method.

The locked attached credential's universe getter can otherwise create a separate HTTP adapter. For
the reached global attached path, call the SDK's native
`compute_engine._metadata.get_universe_domain` with the owned request, then supply the result
through its public universe-domain constructor or clone. Preserve the native regional skip, metadata
host, retry and missing-endpoint semantics. The same locked SDK can initiate Regional Access
Boundary work in background threads during request preparation. After the final selected credential
and any quota clone, use its native `_set_blocking_regional_access_boundary_lookup()` control once
to keep that work synchronous across supported credential families. These are narrow SDK integration
seams, not copied discovery or boundary-manager implementations. Require the expected control to be
callable; an unsupported interface fails opaque authentication without selecting another identity.
Retain native eligibility, header, cooldown and ordinary lookup-failure behavior.

The two callers supply their snake_case transport method directly, retaining the corresponding
native RPC name for authentication context. Do not derive transport names by runtime mangling. Retry
only `UNAVAILABLE`, with three bounded attempts and short finite backoff between attempts; prepare
credentials afresh for every attempt. The SDK supplies typed protobuf responses and metadata items,
so do not add a second type/exception system for that interior. Retain payload and checksum
presence, strict text validation, creation-time presence/full precision, selected identity
validation, and repeated pagination-token detection at their meaningful boundaries.

Protobuf wire parsing does not establish valid well-known Timestamp semantics. Validate matching
creation timestamps through the native public `ToDatetime()` routine, then order by the original
seconds/nanoseconds tuple. This preserves full precision without hand-maintained range constants;
invalid relevant metadata must fail before a selected version is read.

This foreground preparation replaces the earlier public `secure_authorized_channel` alternative:
that helper safely forwards the supplied request but native refresh would still run in callback
threads. The simpler per-call snapshot removes that lifetime uncertainty without a callback-task
tracker, credential proxy framework or private SDK patch.

The released public constructor seams were source-verified; add a small constructor/request-boundary
regression against the versions actually installed during implementation. Do not use a private flag
patch or assume that omitting one callback is enough. Reassess if dependency changes invalidate the
seam before implementation handoff. This is one local adapter, not a generic credential framework.

The direct transport exposes native gRPC statuses; map structured failures without forwarding
provider text. Include SDK interceptor logger branches in diagnostic containment. A service RPC
timeout does not prove its auth callback has stopped: verify callback completion and resource
lifetime, keeping auth HTTP resources and diagnostic containment alive until that work ends. Finite
auth HTTP phases and source cleanup remain required without a hard wall-deadline claim.

## Accepted labels selector

Keep the existing scalar/name arm and its historical version options. Add a distinct closed
`labels`-only mapping arm, mutually exclusive with direct-name and version fields. It selects the
current/latest version of a newly selected item; explicit historical access remains available
through the direct arm. No hidden fallback from a selected invalid item or inaccessible version is
permitted. A static description identifies the metadata selector, never an unperformed selection.

On the first reached selector lookup, enumerate the source's native metadata listing to exhaustion,
including empty intermediate pages. Use no server filter initially: exact all-pair matching occurs
locally, so provider prefix/substring rules cannot silently change selection. Reuse metadata within
that operation's source turn only, without persistent metadata or plaintext caches. Detect repeated
continuation tokens and malformed relevant metadata; a partial listing cannot establish a winner or
ordinary absence.

Choose the unique newest observed matching item by `Secret.create_time`, not version creation,
modification or rotation time. Preserve the provider timestamp's full precision. Distinct items tied
at the newest instant fail as `LOOKUP_REJECTED`; repeated appearances of the same native identity
must not create a false tie. Matching items missing metadata needed for ordering fail rather than
being quietly treated as oldest. A successfully exhausted listing with no matches is ordinary
missing.

Read the selected native Secret resource name. Any listing failure or selected-item read failure is
hard failure, including a deletion race after selection. Do not choose an older match, hide denial
as absence, or fall back to another source after a selected-item error. Return a selected identifier
only after validating both provider identity and payload. Resolution and preview use the same
selection and validation; preview returns no plaintext.

The listing is not an atomic snapshot and can lag recent mutations. Document the winner as the
unique newest match observed in the completed listing, without immediate-rotation or transactional
claims. Reapplication is still required for declared files. Metadata selectors add listing
permission; direct lookups must continue to work without it.

GCP-specific shape: use the truthful `labels` spelling, with a nonempty map of up to 64 exact pairs.
Keys contain 1 to 63 characters; values 0 to 63. Enforce the native character/UTF-8-byte limits
without silently reducing the permitted Unicode grammar to ASCII. Keys start with Unicode category
`Ll` or `Lo`; suffixes and values allow those letters, all `N` numeric categories, underscore and
hyphen. Modifier letters are not included. Empty values are valid. These are Secret Manager labels;
no Resource Manager tag-binding API is involved. The SDK's input-only `Secret.tags` is not readable
selector metadata.

Use the existing authenticated direct gRPC transport's `list_secrets` callable. Global parent is
`projects/{project}`; regional parent is `projects/{project}/locations/{location}`, paired with its
existing source endpoint. Include native parent routing metadata. Follow every `next_page_token`;
neither an empty page nor `total_size` proves exhaustion. Native `:` filters are case-insensitive
substrings, so match label pairs locally.

Sort `Secret.create_time`, preserving nanoseconds. Validate and report the selected `Secret.name`,
then access that resource's `versions/latest`; an inaccessible latest version must not cause a
search for another item or version. Metadata selection does not make `selected_identifier` a
version-provenance field. Listing needs `secretmanager.secrets.list` on the source parent, while
access separately needs `secretmanager.versions.access`. A successful list does not prove access
permission. Label/list changes can be eventually consistent.

Verify this chosen construction with a local synthetic TLS gRPC fixture: native request context and
quota headers, main-thread refresh, callback-only immutable metadata, service timeout and retries,
and no credential/file/HTTP activity after the operation's resource/logging scope ends. Source
inspection of public seams alone is design evidence, not that behavioral proof.

## Structured permission refusals after PR 1080

A bare gRPC `PERMISSION_DENIED` can describe service disablement or another ambiguous refusal. Use
the public `google.api_core.exceptions.from_grpc_error` conversion to inspect native ErrorInfo
without copying protobuf/status parsing. Only `IAM_PERMISSION_DENIED` with documented
`googleapis.com` or `iam.googleapis.com` domains proves an IAM permission refusal and returns the
shared `PERMISSION_DENIED` reason. Google documents those pairs in its
[ErrorReason reference](https://docs.cloud.google.com/php/docs/reference/common-protos/latest/Api.ErrorReason)
and an
[authenticated IAM denial example](https://docs.cloud.google.com/eventarc/advanced/docs/control-publishing-access).
Missing, malformed, unrelated or unknown details retain `LOOKUP_REJECTED`. Do not inspect provider
diagnostic wording, infer IAM from a transport status or retain native diagnostics in results. Core
owns authorization errors, guidance and stopping fallback; the native converter introduces no new
dependency or transport/authentication lifecycle.
