# GCP Secret Manager prior art

## Research boundary

Research on 2026-11-24 used protected main `1c13df6c1`, official Google documentation, and released
SDK sources. No live service, operator credential file, or installed dependency was changed.
Requirements and the supported ADC envelope await acceptance in Agention thread `#161`.

## Existing integration and packages

The existing opt-in GCP plugin contributes Compute and guest tooling. Adding a secret capability
requires descriptor composition and models, not another plugin framework. Source config cannot reuse
GCE's recursive service-account secret reference.

PyPI metadata reported
[Secret Manager 2.32.0](https://pypi.org/pypi/google-cloud-secret-manager/json) and
[google-crc32c 1.9.0](https://pypi.org/pypi/google-crc32c/json) as stable releases. Both fit the
project's Python floor. The Secret Manager dependency does not itself install the checksum library.
Design consequence: add direct declarations for both required packages; avoid unrelated Google
dependency upgrades.

## ADC selection and execution

[Google's ADC guide](https://docs.cloud.google.com/docs/authentication/application-default-credentials)
documents credential selection from an environment-selected file, local ADC, then attached identity.
Plain ADC is not an automatic browser-login operation. Preserve selection order and fail a selected
unusable credential rather than switching identities.

Revalidated on December 24 against main's locked google-auth **2.61.0**, replacing the earlier
2.56.3 inspection as current evidence. The
[official source distribution](https://files.pythonhosted.org/packages/c7/0b/9788e913f2202da49068c27ce821eebcf96319240a89d7bb11f206d6471f/google_auth-2.61.0.tar.gz)
is 398,379 bytes with SHA256 `37f0815967322e8c32b12bf422531e8b637cafdaae0acbb9141117cfe6a96f23`,
matching `cli/uv.lock` and the version-specific PyPI metadata. No installed dependency or actual
credential was changed. Source anchors below refer to that exact archive.

- `_default.py:320` invokes Cloud SDK project discovery; `_cloud_sdk.py:82` calls gcloud with
  `subprocess.check_output` and no timeout or stdin override. External-account loading calls
  `get_project_id` (`_default.py:491`), which may refresh before returning
  (`external_account.py:419`). Supplying `default(request=...)` does not route that request through
  every file-loading checker.
- `pluggable.py:413` requires literal `GOOGLE_EXTERNAL_ACCOUNT_ALLOW_EXECUTABLES=1` before even its
  cache path. When enabled, unattended execution passes `stdin=None` (`:213`), inheriting stdin. It
  does have a provider timeout: default 30 seconds, supported unattended range 5 to 120 seconds. The
  no-stdin guarantee is distinct from that timeout.
- `identity_pool.py:102` opens a file supplier without checking regularity; refresh invokes it again
  (`:396`). Public `SubjectTokenSupplier` interfaces allow checked reads at that boundary.
- `impersonated_credentials.py:471` supports specified authorized-user, service-account and
  external-account-authorized-user source forms; do not invent arbitrary recursive impersonation.
  Stored-user loading defaults interactive reauthentication off (`oauth2/credentials.py:95`);
  required reauthentication raises rather than interacting (`oauth2/reauth.py:349`).

Design consequence: preserve ADC identity precedence and supported scopes/quota projects through
public typed loaders, without unnecessary project discovery. Explicit unsupported forms remain
failures without identity substitution. The exact SDK still requires refresh-time file checks.

## SDK transport and diagnostics

The
[Secret Manager released source](https://files.pythonhosted.org/packages/09/02/472bdf6b83f78a9dfce9530811f3df0a1f5e3cb83ac631d2d82037fc21ea/google_cloud_secret_manager-2.32.0.tar.gz)
shows the generated client can discover certificate providers before choosing a supplied transport.
An explicit REST transport configures mutual TLS only when given a certificate callback. Its public
access callable avoids high-level certificate discovery while preserving SDK request, response and
exception handling. Design consequence: provide credentials and endpoint directly, without a
certificate-command callback or generic client auto-discovery. This service-side observation alone
does not establish safe authentication HTTP; the exact-2.61 finding below also applies.

SDK REST responses and auth refresh responses can appear in debug logging. Containment must cover
provider logger branches, existing child handlers, credentials and cleanup, not only the exception
returned to the backend. Finite request timeouts do not impose a hard wall across multiple refresh
phases and retries; report that distinction rather than promise a deadline.

## Addresses, integrity, and values

The
[global access API](https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets.versions/access)
uses project/secret/version resources. The
[regional example](https://docs.cloud.google.com/secret-manager/regional-secrets/access-secret-version-rs)
adds location and uses the matching regional endpoint. Design consequence: pair paths and hosts
explicitly rather than infer regional support from accepting a longer path.

[Integrity guidance](https://docs.cloud.google.com/secret-manager/docs/data-integrity) uses CRC32C
to check payloads. The SDK carries bytes; REST's Base64 representation does not mean SDK bytes need
another Base64 decode. Validate integrity before strict UTF-8 decoding, including the distinction
between missing checksum and present zero for valid empty data. Preview uses the same validation
before discarding plaintext.

## Version and error semantics

The
[version state reference](https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets.versions#State)
defines disabled and destroyed versions as inaccessible. The
[access guide](https://docs.cloud.google.com/secret-manager/docs/access-secret-version) defines
`latest` by creation and distinguishes alias consistency from numbered-version access. Design
consequence: never scan for a usable version or turn inaccessible state into absence.

[Google's error guidance](https://google.aip.dev/193) separates not-found and permission errors,
including permission checks that conceal existence. Use typed status evidence and fail
permission/state/unknown errors conservatively. Research did not establish a formal promise of one
exact error code for every destroyed-version access case; live testing must confirm what the service
actually returns.

## Refuted assumptions and open evidence

- Generic ADC loading is purely local: external project lookup and gcloud discovery disprove it.
- An executable provider's `interactive=False` flag guarantees no stdin: released source inherits
  it.
- Every non-executable file supplier is safe terminal input: device/pipe paths disprove it.
- A prebuilt SDK transport prevents all high-level certificate discovery: constructor ordering
  disproves it, although that callback need not execute.
- Successful native access is enough for preview availability: checksum/text validity must also be
  proven.
- `latest` means latest enabled: it means most recently created, including inaccessible states.

Open work includes operator acceptance, implementation-level credential/file/transport tests, and
real shipped CLI evidence for supported authentication, regional routing, and failure cases.

## Source assessment

| Source                                 | Quality and angle                                                        |
| -------------------------------------- | ------------------------------------------------------------------------ |
| Google service and authentication docs | Primary API contracts, addressing, identity, values and state            |
| Released Google-auth source            | Exact public-loader and execution behavior at the existing lower bound   |
| Released Secret Manager source         | Exact transport, certificate and response behavior at researched version |
| PyPI metadata                          | Primary distribution/version/dependency facts; recheck at installation   |
| Protected-main contracts and plugins   | Exact integration, lifecycle, source and result boundaries               |

## Declared-file compatibility, 2026-12-24

The operator requested alignment with PRs #1046, #1080, #1081 and #1082. At main `54ba3adcd`, PRs
1046, 1081 and 1082 are merged and #1080 is pending at `92a463c4e`. Primary repository evidence:

- [ADR 0028](../../adrs/0028-secret-files-at-rest-at-their-scope.md) and
  [ADR 0013](../../adrs/0013-cli-side-secret-injection.md) define the explicit file-persistence
  exception and workstation resolution before guest changes.
- `cli/agentworks/declared_files/prepare.py` encodes delivered text as UTF-8 and accepts the
  resolver's selected identifiers. `record.py` stores declared names, file identity and optional
  selected item identity, not plaintext or a persisted value digest. Transient comparisons may hash
  content; a prohibition on persisted digests does not mean hashing never occurs.
- `cli/agentworks/capabilities/secret_backend/README.md` leaves selection metadata unset for an
  explicit item address. `declared_files/inspection.py` shows historical metadata without provider
  work. Rotation is observed on reapplication and is not declaration drift.
- `cli/agentworks/secrets/base.py` and `secrets/resolve.py` own the once-per-secret base64 encoding
  transform. A file receives the delivered text; it does not decode an encoded value.

Design consequence: use ordinary resolved text for file consumers; add exact-byte, shared-batch,
reapplication and persistence-containment acceptance evidence. Do not infer a need for provider tag
selectors, listing permissions, binary payload support or concrete-version provenance from file
consumption alone. The HLA records the pending #1080 taxonomy boundary.

## Authentication HTTP certificate discovery in 2.61.0

The same official archive's `google/auth/transport/requests.py:258` lazily calls
`_configure_mtls_if_needed` before auth requests. Matching mTLS endpoints can trigger certificate
discovery (`:182`). `_mtls_helper.py:819` considers explicit configuration plus workload/GKE
configuration, independently of the executable-credential allow gate. Context-aware discovery may
invoke `cert_provider_command` (`:718`); its runner uses inherited stdin and `communicate()` without
timeout (`:645`). This is conditional behavior, not a claim that every ADC call runs it.

The public auth transport Request/Response protocol (`google/auth/transport/__init__.py:50`) is
small enough for one operation-owned adapter with finite requests and no certificate discovery. The
HLA must pass it through both credential refresh and service authentication. A public service
transport constructor seam must be proven before handoff; changing a private flag or omitting only a
service callback is insufficient.

## Public service transport seam

Source verification of the released SDK and exact google-auth archive establishes a public gRPC
route that accepts the controlled auth request. `google/auth/transport/grpc.py:125` defines
`secure_authorized_channel(credentials, request, target, ssl_credentials=...)`. Its metadata plugin
retains that request and supplies it to `credentials.before_request` (`:75`, `:105`). Explicit TLS
credentials bypass the fallback certificate-discovery branch (`:272`).

The released Secret Manager 2.32.0 gRPC transport accepts an existing channel, sets
`_ignore_credentials` and skips default credential/channel construction (`transports/grpc.py:217`,
`:258`; `transports/base.py:110`). Its public access callable retains SDK serializers and
deserializers (`transports/grpc.py:559`). Creating the channel owns a native resource, so this
construction belongs inside the selected method; do not claim universal zero-network channel
construction. This route avoids private session replacement and high-level certificate discovery.
Verify these seams at the versions chosen during implementation, since the current package-install
rule requires checking latest stable versions then.

## Accepted selector extension, 2026-12-24

The operator accepted the original scope plus metadata selection in Agention thread `#161`. This
supersedes the earlier observation that file consumption alone did not require selectors: the
selector is now explicitly requested. The existing file-provenance contract carries the selected
item identity; it does not need a new persistent version field.

Primary Google evidence:

- [Label requirements](https://docs.cloud.google.com/secret-manager/docs/add-labels-to-secrets):
  label counts, lengths and Unicode grammar; empty values are valid.
- [Global list](https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.secrets/list)
  and
  [regional list](https://docs.cloud.google.com/secret-manager/docs/reference/rest/v1/projects.locations.secrets/list):
  scoped metadata, pagination and list permission.
- [Filtering](https://docs.cloud.google.com/secret-manager/docs/filtering): `:` is a
  case-insensitive substring operation, so do not use it as exact-pair evidence.
- [Access/consistency](https://docs.cloud.google.com/secret-manager/docs/access-secret-version):
  latest-version behavior and eventual consistency qualifications.

The released SDK exposes `list_secrets` on the same public gRPC transport, with parent routing
metadata, and the native Secret message supplies readable labels and item creation time. Its `tags`
field is input-only and cannot implement read-time Resource Manager tags. Design consequence: use
exact local label matching, preserve native creation-time nanoseconds, read the unique observed
winner's latest version, and record its validated Secret resource name for file evidence.
