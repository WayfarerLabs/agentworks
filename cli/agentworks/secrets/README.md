# Secret sources, preview, and resolution

`secret-source` is the configured resource that participates in lookup precedence. Each source has
an operator-chosen name and selects one registered `secret-backend` in `spec.backend`. Backends are
implementation capabilities; sources are configured instances. A secret's `backend_mappings` keys
and `[secret_config].sources` entries are source names, not backend names.

Two sources can select the same backend with different accounts, timeouts, preview settings, or
precedence. The complete backend-authoring contract is in the
[secret-backend README](../capabilities/secret_backend/README.md).

Operators crossing the 0.15 boundary should read
[docs/guides/upgrading-to-0.15.md](../../../docs/guides/upgrading-to-0.15.md) first: preview became
provider-aware in that release, which changes what `agw doctor` reports and can exit with, and
changes `agw secret verify`'s output shape.

## Default sources

Agentworks synthesizes `env-var` and `prompt`. The default chain is `['env-var', 'prompt']`.

- `env-var` reads `AW_SECRET_<UPPER_SNAKE_NAME>` unless the secret maps that source to another
  environment variable. Preview reads, validates, and discards a present value. An unset variable is
  ordinary missing and falls through. Resolution preserves the value exactly.
- `prompt` has no mapping vocabulary. It uses the caller-owned terminal broker only with available
  TTY access. `backend_mappings.prompt: false` opts one secret out.

Exact `False` is the framework opt-out for every source. A mapping-required backend with no mapping
is not a candidate. Static inspection uses the backend's structured lookup description and never
claims that a value exists.

## Configuring 1Password

Additional sources are YAML resources under `~/.config/agentworks/resources/`:

```yaml
apiVersion: agentworks/v1
kind: secret-source
metadata:
  name: work-op
spec:
  backend:
    name: onepassword
    account: work.example.com
    timeout: 300
    app_authentication_impact: operator-action
```

Enable the `onepassword` system plugin, add `work-op` to `[secret_config].sources`, and map a secret
with a native reference:

```yaml
apiVersion: agentworks/v1
kind: secret
metadata:
  name: npm-token
  description: npm registry token
spec:
  backend_mappings:
    work-op: op://Engineering/npm/token
```

For a credential that is reissued as a new item at each rotation, select the item by its tags
instead:

```yaml
backend_mappings:
  work-op:
    tags: [agent-build-bot]
    field: credential
    vault: Engineering
```

A tag lookup lists the matching items and reads `field` from the most recently created one that
carries every given tag. Matching is exact, case included, so an item tagged `agents/build-bot` does
not match `agents`. A tag must not contain a comma or double quote, or start or end with whitespace,
because `op` takes its tag filter as a comma-separated list. `field` is written as at the end of an
`op://` reference: a field inside a section is `section/field`. `vault` is a vault name or ID;
without it, every vault the account can read is searched.

Archived items are never selected. Two matching items created at the same time are refused as a
rejected lookup rather than guessed between. `op` lists creation times to the second, so items
created within the same second tie. Only a successful listing with no match is ordinary absence; a
failed or unreadable listing, or a failed read of the selected item, is a failed lookup. Without
`vault`, a matching item in a vault the account cannot read is not listed, so it also counts as
absent; set `vault` where falling through to the next source would be wrong. The listing and the
read share the source's one `timeout`. The static mapping shows the selector; a definitive preview
(`agw secret describe`, `agw secret verify`, and `agw doctor`) also names the selected item by its
ID, because successive items of one credential often share a title. Run `op item get` with that ID
to see the item. For a declared secret file, `agw vm describe` and `agw agent describe` show the ID
of the item the last application read as `last_selected_identifier` (see the
[command reference](../../command-reference.md#vm-json-schemas)).

How `op` is signed in limits tag lookups. 1Password's
[supported commands for Connect](https://www.1password.dev/connect/cli) do not include
`op item list`, so do not rely on a tag lookup there. A
[service account](https://www.1password.dev/service-accounts/use-with-1password-cli) that can read
more than one vault needs `vault` set in the mapping, and `--vault` on `op item get`.

`app_authentication_impact` affects zero-impact preview only. Its conservative default,
`operator-action`, returns indeterminate when the backend cannot rule out app authentication without
starting it. Set `none` only when app authentication is acceptable under no-impact preview. Ambient
1Password service-account or Connect facts are treated as known unattended modes.

Actual resolution ignores preview impact and always attempts the bounded provider read. It can
therefore raise desktop approval, biometric, browser, or device work. Item or field not-found text
is treated as failed lookup rejection, not ordinary missing, because the supported provider surface
has not supplied conclusive stable evidence for a narrower absence token.

The value is read as UTF-8 and delivered as `op` writes it, line endings included. Output that is
not valid UTF-8 fails as `malformed-value`.

## Configuring Azure Key Vault

Enable the `azure` system plugin and declare a source for an existing vault:

```yaml
apiVersion: agentworks/v1
kind: secret-source
metadata:
  name: work-kv
spec:
  backend:
    name: azure-keyvault
    vault_url: https://example-vault.vault.azure.net
```

Add `work-kv` to `[secret_config].sources` in the desired precedence order. Ambient authentication
is the default and uses Azure's default credential chain. It needs no Azure VM site or subscription
configuration. Each source binds one vault; declare another source for a different vault or
identity.

To select a service principal explicitly, set its tenant and client identifiers and the environment
variable holding its client secret:

```yaml
auth:
  mode: service-principal
  tenant_id: 00000000-0000-0000-0000-000000000000
  client_id: 00000000-0000-0000-0000-000000000000
  client_secret_env: AZURE_CLIENT_SECRET
```

Place this `auth` table inside the source's `spec.backend`. The environment variable defaults to
`AZURE_CLIENT_SECRET` when omitted. The backend reads it only when performing the selected lookup;
it never stores the value in source configuration or falls back to another identity. A missing or
rejected credential is an authentication failure. Secret sources cannot reference another Agentworks
secret to authenticate themselves, so this input differs from a VM site's `auth.secret`. Use a
dedicated variable outside the `AW_SECRET_` prefix; Agentworks quarantines that prefix at startup
for its env-var secret backend.

Map each Agentworks secret to its Azure secret name:

```yaml
apiVersion: agentworks/v1
kind: secret
metadata:
  name: npm-token
  description: npm registry token
spec:
  backend_mappings:
    work-kv: npm-token
```

The scalar mapping follows the latest Azure version. To pin a version, use an object instead:

```yaml
backend_mappings:
  work-kv:
    name: npm-token
    version: 0123456789abcdef0123456789abcdef
```

For a credential whose Azure name changes at rotation, such as a certificate that a platform
reissues under a new name, select it by tags instead:

```yaml
backend_mappings:
  work-kv:
    tags:
      agent: build-bot
```

A tag lookup lists the vault's secret metadata and reads the latest version of the newest secret
that carries every given tag with exactly that value (matching is exact, case included), is enabled,
and is inside its activation and expiry window. Certificate-backed (managed) secrets are included.
`tags` cannot be combined with `name` or `version`. The static mapping shows the selector; a
definitive preview (`agw secret describe`, `agw secret verify`, and `agw doctor`) also names the
secret it selected.

The newest secret is the one whose latest version was created most recently. Key Vault dates each
version separately, so adding a version to an old secret makes it the newest, ahead of a secret
whose name appeared later. Rotate by creating a new name, or by adding versions to one name, but do
not mix the two under the same tags. Two matching secrets whose latest versions were created at the
same time are refused as a rejected lookup rather than guessed between.

Only the absence of any match is ordinary absence. A not-found listing, or a not-found read of the
selected secret, is a rejected lookup.

Grant the source's identity these permissions on the vault:

| Lookup    | Azure RBAC data action                                   | Access policy              |
| --------- | -------------------------------------------------------- | -------------------------- |
| by `name` | `secrets/getSecret`                                      | `get`                      |
| by `tags` | `secrets/getSecret` and `secrets/readMetadata` (listing) | `get` and `list` (listing) |

The built-in Key Vault Secrets User role includes both data actions. Key Vault Reader includes only
the listing one, so on its own it cannot read a value. When Key Vault reports that the identity
lacks a permission, the lookup fails as `permission-denied`. Other refusals, such as a disabled
secret or a vault firewall, fail as `lookup-rejected`.

For a declared secret file, `agw vm describe` and `agw agent describe` show the secret the last
application read as `last_selected_identifier` (see the
[command reference](../../command-reference.md#vm-json-schemas)).

Use `agw resource explain secret-backend/azure-keyvault` for the installed source fields. The
backend reads secret values and, for tag lookups only, lists secret metadata; it does not create
resources, write values, or grant access. Confirmed secret absence permits lookup in the next
source; denied access or failed authentication stops lookup for that secret.

Preview may read and discard a value inside the backend. Ambient no-impact preview uses environment,
workload, and managed identities. Desktop caches and developer tools, including Azure CLI, are
deferred because their credential stores may request operator action. Allowing interaction, or
performing actual resolution, uses the default credential chain with an explicit browser fallback if
ambient authentication fails. `--non-interactive` controls terminal input independently and does not
suppress browser authentication. Explicit service principals never use this fallback.

Ambient certificate and workload-token paths must name readable regular files. Agentworks resolves
ordinary symlinks, then opens and checks the descriptor it will read. Devices, named pipes, and
direct descriptor aliases such as `/dev/stdin` are refused without reading their contents. Each
actual workload-token refresh repeats this check, including after a projected volume replaces a
symlink. An unsafe or unreadable selected file fails the deployed credential chain; ambient browser
fallback remains available only under the interaction policy above.

Follow Microsoft's documentation for
[Azure authentication](https://learn.microsoft.com/en-us/azure/developer/python/sdk/authentication/overview),
[Key Vault permissions](https://learn.microsoft.com/en-us/azure/key-vault/general/rbac-guide), and
[Key Vault Secrets](https://learn.microsoft.com/en-us/python/api/overview/azure/keyvault-secrets-readme).

## Configuring Google Secret Manager

Enable the `gcp` system plugin and declare a source, then put its name in `[secret_config].sources`:

```yaml
apiVersion: agentworks/v1
kind: secret-source
metadata:
  name: work-gcp
spec:
  backend:
    name: gcp-secret-manager
    project: example-project
    # location: us-central1
```

`project` is an explicit project ID or number. Without `location`, the source uses
`projects/PROJECT` and `secretmanager.googleapis.com`. A region uses
`projects/PROJECT/locations/LOCATION` and `secretmanager.LOCATION.rep.googleapis.com`. The source
address does not come from ADC's detected project, and the endpoint cannot be overridden.

A secret's `backend_mappings.work-gcp` accepts a bare secret name (reads `latest`), a
`{name: database-password, version: release}` table (numeric version or native alias), or a
labels-only selector:

```yaml
backend_mappings:
  work-gcp:
    labels:
      application: build-bot
      environment: production
```

Labels are Secret Manager key/value metadata, not Resource Manager tags. Every pair must match
exactly; empty values and native lowercase Unicode labels are accepted. `labels` cannot be combined
with `name` or `version`. The backend lists every page in the source's parent, selects the unique
newest matching **secret item's** creation time, retaining nanoseconds, and accesses its `latest`
version. It does not choose by version creation time. Distinct items tied at that instant fail; a
duplicate listing of the same item does not create a tie. A complete listing with no match permits
fallthrough. Failed or incomplete listing and selected-item access failures stop lookup without
trying an older item or version. Discovery may lag changes and listing plus access is not atomic.

Grant `secretmanager.versions.access` on the intended secrets and, for label discovery,
`secretmanager.secrets.list` on the source's parent. Enable the Secret Manager API in that project.
Agentworks does not create secrets or grant permissions. Direct lookups do not list metadata.

Authentication uses unattended Application Default Credentials in native precedence: selected
`GOOGLE_APPLICATION_CREDENTIALS` file, local ADC under `CLOUDSDK_CONFIG` (or the normal gcloud
config directory), then attached identity. An unset or empty `GOOGLE_APPLICATION_CREDENTIALS`
selects no override. Supported files contain service-account credentials, stored user or workforce
credentials, supported impersonation sources, or AWS/file/URL federation. Selected broken or
unsupported credentials fail without falling back to another identity. Executable and certificate
suppliers, Google Distributed Cloud Hosted credentials and gcloud subprocesses are unsupported.
Agentworks never starts a login flow or answers a challenge to sign in again. Agentworks does not
read terminal input under any intent. Provision credentials separately following
[Google's ADC guidance](https://cloud.google.com/docs/authentication/application-default-credentials).

Credential JSON is read once per source operation from a checked regular-file descriptor. File
subject tokens are rechecked at each actual refresh, supporting ordinary projected-volume symlinks;
devices, FIFOs and descriptor aliases such as `/dev/stdin` are refused without consuming stdin.
Native authentication runs synchronously before each service attempt using an operation-owned HTTP
adapter; gRPC callbacks only apply that attempt's immutable prepared headers. Attached-identity
universe discovery uses the same adapter. Native regional access boundary lookups run in the
foreground for all supported credential forms; regional endpoints retain the native discovery skips.
Authentication HTTP and service attempts have finite phase limits and retry counts, rather than one
source wall deadline.

Values must pass the service's CRC32C check, including presence of the checksum for an empty
payload, and strict UTF-8/NUL validation. Text preserves whitespace and CR/LF exactly. The SDK
already handles wire encoding; only a secret's explicit `encoding: base64` adds delivery encoding,
once, for every consumer. Preview reads and validates the value, then discards it. Label preview and
resolution name the selected secret resource, without claiming a concrete version. Declared
secret-file records keep that item as `last_selected_identifier`, historical evidence of application
rather than a provider drift check. Reapplication resolves again through the shared environment/file
batch.

Use `agw resource explain secret-backend/gcp-secret-manager` for installed fields and
[the GCP guide](../../../docs/guides/gcp.md) for setup context.

## Preview and actual resolution

Preview is provider-aware and value-free. Its one impact input is:

- `NONE`: perform every lookup step that requires no operator action;
- `ALLOW`: permit operator action and return a definitive available, missing, blocked, or failed
  answer. A backend cannot return indeterminate at this level.

Preview statuses are `available`, `missing`, `indeterminate`, `blocked`, and `failed`. Backends may
fetch a value to establish existence, but they validate and discard it inside the backend. No value
crosses the preview boundary. Indeterminate reasons preserve two different facts:

- `operator-input-required` means usable terminal input exists and resolution will request the value
  if it reaches that source;
- `operator-impact-limited` means preview skipped provider work that broader operator impact could
  permit, so availability was not checked.

Actual resolution has no operator-impact input. It performs one source-first pass and returns only
resolved, missing, blocked, or failed. Flow is fixed:

- resolved/available completes the secret;
- ordinary missing falls through;
- execution blocked falls through and is retained for exhaustion;
- failed hard-stops that secret; and
- preview indeterminate falls through while retaining ordered evidence.

Before another provider source turn in a complete operation, core stops a batch that is already
terminal from a hard failure or static remaining-source facts. It performs no later provider or
broker work and records each otherwise skipped unresolved name as the core-only, unattributed
`blocked/batch-doomed-before-interaction` result. The explicit partial-reveal surface does not apply
this all-required completion rule and continues resolving independent names. Static viability uses
only mapping applicability, readiness, and plugin enablement. It never uses TTY access or backend
TTY capability as a prediction; each backend receives exact TTY access and decides whether it is
limiting.

A later preview available or failed result becomes the aggregate while earlier indeterminate
attempts remain visible. A chain with no applicable runtime lookup is blocked/no-candidate, not
missing. Preflight uses zero-impact preview, accepts available or indeterminate, rejects missing and
blocked, and rejects failed unless an earlier higher-precedence attempt was indeterminate. It
memoizes each secret once per command and does not replace actual resolution.

Provider, mapping, and protocol diagnostics are closed and value-free. Core derives error types and
guidance from status, reason, and safe source identity. Provider-native stderr and backend-authored
remediation text do not cross the boundary.

## TTY policy is separate

Global `--non-interactive` means only: do not use the TTY for interactions, even if one is present.
It does not disable color or formatting, and it does not suppress biometric, app, browser, device,
or other out-of-band provider work. A command invoked with `--non-interactive` can still start
1Password app authentication and wait until that source's configured timeout.

There is no general unattended fail-fast mode. For truly unattended execution, use `env-var` or a
provider authentication mode Agentworks can identify as unattended, such as supported 1Password
service-account or Connect configuration. Do not rely on `--non-interactive` to suppress out-of-band
approval.

TTY access is one of available, unavailable, or disabled. Prompt blocks before reading when terminal
input is unavailable or disabled. Env-var, OnePassword, and Azure Key Vault declare no TTY support
and are independent of all three states. Preview `--allow-interaction` and global
`--non-interactive` may be used together: the former allows out-of-band impact, while the latter
still disables prompt.

## Operator surfaces

- `agw secret list` is static. It shows each source's candidate disposition, identifier, and
  readiness without constructing a client or reading a value. JSON v1 retains the derived
  `would_attempt` compatibility key.
- `agw secret describe NAME` adds a provider-aware preview at zero impact. Add `--allow-interaction`
  for the maximum-impact definitive preview. Its JSON v1 response retains the static resolution
  fields and adds nested tagged preview evidence.
- `agw secret verify NAME...` uses the same preview contract. It deduplicates names in first-written
  order, renders every result, and exits 1 unless all are available. Add `--allow-interaction` only
  with consent for possible prompt or out-of-band authentication.
- `agw doctor` previews each secret at zero impact. Available and operator-input-required prompt
  paths are OK; provider work skipped as operator-impact-limited is INFO; missing and blocked are
  WARN; failed is FAIL. Doctor omits secret descriptions and origin markers; those remain on
  `secret list` and `secret describe`. JSON includes a value-free `secret_preview` for secret
  checks.
- `agw env show --resolve` is the explicit partial-reveal surface. It resolves independent secrets;
  normal command resolution remains all-required.

## Value handling

Resolved values live only in the private operation batch and scoped delivery cache, and in the CLI's
memory of what to redact from its own errors, which ends with the invocation. A value is encoded as
UTF-8 with `surrogateescape`, so one read from bytes that are not valid UTF-8, as an environment
variable's can be, reaches the environment or a declared file as those same bytes. A value that
cannot be encoded this way fails as `malformed-value`, with a value-free diagnostic. NUL is also
rejected before resolution succeeds. Carriage returns and line feeds are otherwise opaque value
content. Each secret declaration can set `encoding: base64` in its manifest `spec` to encode the
successful source value once for every consumer. The default delivers it unchanged. The base64 text
has standard padding and no wrapping, trimming, or added newline, and encoding never bypasses the
NUL refusal. Gate and operation caches retain the delivered value.

Each consumer enforces its own narrower syntax: Git credentials, Proxmox headers, and Tailscale
input require one logical line, while environment injection, which travels in the request, and
structured SDK credentials take multiline values whole. Preview or verification proves existence,
not suitability for every sink.

The CLI redacts every secret an invocation resolved from the final error, its hints, `error.log`,
the `--debug` traceback, operation logs and guest diagnostics. Other output that a command prints
while it runs, warnings included, is redacted only where the code that prints it does so.

A blank secret is never redacted. Any other is redacted as a whole: the delivered value (encoded
when configured), its shell-quoted and Python `repr` spellings, the value without leading or
trailing line breaks, and bash's `$'...'` spelling (`printf %q`, `declare -p`) in the C locale and
in the guest's `C.UTF-8`. Undecodable bytes are also matched as the replacement characters captured
guest output shows in their place. In `C.UTF-8` bash prints a printable non-ASCII character raw, and
printable is glibc's `iswprint`, which the redaction approximates as Python's `str.isprintable` plus
space, format and private-use characters; a code point one side's Unicode tables assign and the
other's do not can still be spelled differently. One line of a multi-line secret shown on its own is
not redacted: matching each line would also redact common lines such as a PEM `-----END` line.
Redaction does not decode base64 or cover arbitrary derived values printed by workloads. Guest
diagnostics also match a secret whose line endings changed or that has terminal codes inside it; the
other places match it only as listed here.

Factory construction and context entry perform no provider or broker work. Cleanup always runs;
cleanup failure emits fixed source-only warning text and never masks the primary result or
interruption.
