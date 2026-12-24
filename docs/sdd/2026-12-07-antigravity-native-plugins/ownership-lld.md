# Native plugin ownership protocol

Owner: effort lead `wf-agw-neon`. Design response to the operator's native-plugin build instruction.
The FRD remains a reviewable draft; no separate coding-permission gate is imposed.

## Declaration and evidence

`AntigravityUserConfig.plugins` is a list of non-secret native requests. Use established append and
deduplicate inheritance; omission and an empty list inherit, and field null clears. Keep choices
open but validate the actual input boundary: nonempty trimmed strings, no NUL or control characters,
no leading native option, literal argv execution. A local relative path resolves under the actual
account home. Normalize a bare marketplace selector to the official catalog so equivalent spellings
do not create different ownership identities. Do not expose an unsupported marketplaces field.

Repository requests use the documented credential-free HTTPS GitHub repository form. Reject user
information, ports, query strings, fragments, unsupported schemes and ambiguous repository paths in
configuration validation before core can persist the declaration. Errors do not echo rejected
values. Private repository authentication stays with the actual account's normal Git environment.
Canonicalize GitHub owner and repository case and the optional transport suffix before comparing
requests, including requests loaded from older claims. Equivalent spellings must not authorize
withdrawal or clear configured variables. Keep the validated declaration's original URL spelling for
actual acquisition so the account's case-sensitive Git URL settings and rewrites still apply. The
comparison key is not a rewritten transport URL and needs no additional persisted field. Guest
filesystem paths retain their case semantics. Preserve the old empty configuration serialization
while retaining explicit null-clearing semantics; test actual pre-feature setup records through
artifact routing, not only model construction.

An owned installation uses the existing `NativeClaim`: role `plugin`, actual native name,
destination identifying its exact account-scoped installation, versioned JSON source identity, and
whole-package SHA-256 in `sha256`. The source identity contains the normalized request and original
destination-generation fingerprint. Extract and reuse the existing core destination-identity helper
from a neutral module. Its actual machine/user/home identity binds ownership across setup retries;
core can otherwise retain old claims inside a newly identified record. Compare the generation before
any adoption, absence handling, replacement or retirement. A positively different generation
relinquishes obsolete plugin claims through a complete-tuple checkpoint, with a notice and no native
mutation. Current content remains unowned and requires fresh equivalence before any requested
adoption. A failed or unverifiable generation observation retains claims and reports incomplete.
Bookkeeping release does not claim that former native effects were removed.

The source records the request whose installation Agentworks confirmed; it is not retrospective
authentication of a package's historical origin. Do not store native file contents, configuration
values, timestamps, component arrays or a second journal.

An observation combines bounded native inventory with guarded filesystem checks. Validate native and
persisted names as safe single path components and literal command operands before use. The expected
installation must be beneath the selected user's fixed personal plugins root. A package missing from
list but still present on disk is not confirmed absent. Duplicate identities, unexpected paths,
malformed/truncated output, symlinks, special files or unreadable state are unverifiable, not empty
inventory. Also inspect the per-plugin import row and configuration-key presence in native metadata,
returning only presence/absence, never configured values. Malformed metadata is unverifiable.

The native account-wide list is not a read-only boundary. Releases 1.5.25 and 1.5.30 can prune an
import registration when that registered package directory is missing. Before invoking it, bound the
import row count, validate every registered name and prove every registered personal package path is
a real directory with the existing descriptor-based no-follow guard. A failed proof stops before
native enumeration and retains all package, metadata and ownership state. Restore or otherwise
reconcile the native registration separately, then retry setup. This can conservatively leave an
unrelated requested operation incomplete; it cannot silently discard someone else's registration to
make the operation succeed.

For returned inventory rows, retain name, duplicate, installed-path and enabled-state checks.
Require the source-format label only on the selected target. A valid unrelated inventory row can
omit it when its package has no import registration. A present target still requires
Antigravity-format inventory and import proof before ownership. This does not authenticate
historical source origin. The persisted import document accepts an omitted unrelated source label,
while preserving refusal of a present non-string value. Native mutators consume this shared
document; accepting malformed field types is not needed to support the optional-field case.

The installed-tree digest covers every relative name, entry type, executable permission and file
byte native uninstall can remove, including unlisted additional files. Compute it on the guest
through a bounded standard-library helper under the selected access identity. Reuse existing capture
limits where appropriate. Reaching a bound refuses the observation; do not hash a truncated prefix.
Only bounded metadata and digests cross this observation boundary.

The bounded walk computes two digests from one read of each file. Preserve the raw digest encoding
byte for byte so existing claims remain valid. The package-equivalence digest substitutes zero for
directory execute bits, including the root, while retaining every name, empty directory, type, file
byte and regular-file execute bit. Both digests are ephemeral observation/capture data; only the
actual installed raw digest enters the existing claim.

| Evidence                      | Use                                                                          |
| ----------------------------- | ---------------------------------------------------------------------------- |
| Exact staged raw digest       | Refuse a changed snapshot immediately before native install                  |
| Package-equivalence digest    | Verify an acknowledged fresh install despite native directory creation modes |
| Observed installed raw digest | Record ownership and guard immediate enable, repeats, drift and withdrawal   |

Directory creation depends on destination umask and inherited ACL. Do not predict it from umask
alone, hardcode a native mode, change account policy or omit directory permissions from recorded
ownership. Raw fingerprints cover execute bits; they do not add read/write-bit or ACL ownership.

## Resolution before mutation

1. Snapshot and validate any requested preferences mapping before native writes.
2. Begin with the complete prior claim tuple, including unrelated MCP claims. If neither desired
   plugins nor prior plugin claims exist, skip plugin discovery and commands entirely.
3. Establish the actual destination generation and validate persisted plugin claim identities. For
   an intact unchanged source request with matching claim, use the prior native identity without
   fetching a moving source again. Missing packages must go through full acquisition and resolution.
4. For every physical local/GitHub install, including missing-package repair, obtain one private
   guest package snapshot; a GitHub request uses one non-interactive checkout as the actual account.
   Resolve the selected native manifest and install from the same snapshot. Do not resolve a
   manifest from a path later reread for install. Exclude repository transport metadata from the
   native package. Reject unresolved Git LFS pointers in the captured content before native
   validation or replacement; an incomplete checkout cannot become a successful snapshot. Apply that
   completeness check to local and catalog captures too, while retaining ordinary whole-tree
   observations of installed bytes. No credential copying is needed.
5. Reject source/destination overlap. Resolve all requested identities and detect duplicate native
   names before writing either identity. A failed new request must not cause uncertain previous
   associations to retire.
6. For every physical public-catalog install, resolve the selected entry from the measured built-in
   first-party feed, capture its exact archive, verify the full declared SHA-256 and safely extract
   it within package bounds. Reject duplicate/ambiguous selected entries, unsupported source types,
   unsafe archive paths, links, special entries, decompression overflow and incomplete reads.
   Validate HTTPS, the exact `www.gstatic.com` host and supported ports before each request and
   redirect; reject user information and a redirect outside that protocol/host before contacting it.
   Validate the selected native manifest name and version against the feed before mutation. Install
   the exact captured native package through the local-directory interface. This does not invoke
   signed-in native catalog installation or promise account-specific entitlement equivalence.

Both HTTPS responses are bounded while streaming, including when Content-Length is absent or
incorrect. Reuse the package limits: a feed is at most one member's byte limit, a compressed archive
is at most the storage limit, and decompressed members obey the count, per-member, total-byte, depth
and storage limits. Apply the acquisition deadline to opening, redirects and all reads, not only an
initial network call. The current shared limits are 16 MiB per member, 64 MiB total, 128 MiB
storage, 4,096 members, depth 32 and 120 seconds. Exceeding a bound refuses before native
installation; never use a truncated response.

Every temporary snapshot belongs to this setup operation, is private to the selected user and is
cleaned on normal completion or handled failure. The installed copy, not staging, becomes the
ownership checkpoint. Abrupt process loss can leave a temporary directory; it does not justify
deleting arbitrary native caches on a later run.

## Convergence

For each unambiguous request:

- If inventory, filesystem and plugin-specific metadata confirm absence, invoke native install on
  the exact resolved snapshot. Observe the actual name, destination, package digest and state
  afterward. An acknowledged integer native install status permits package-equivalence comparison
  for that fresh physical install. Require matching inventory/import state and complete package
  content, then checkpoint the observed installed raw digest. Native directory creation is the only
  relaxed attribute; a surviving manifest without a member is a partial copy, not success. An
  unacknowledged result retains exact raw comparison and explicit recovery when it cannot match.
- If an installation matches its existing request and confirmed package digest, retain it. A changed
  declaration with the same native name uses guarded withdrawal followed by fresh installation, with
  separate checkpoints. This intentionally clears the previous plugin's configuration rather than
  transferring configured values to a different source. Prepare and validate the replacement first;
  do not overwrite an occupied directory with native install.
- An installation without a prior claim can be adopted only when the exact staged native package
  demonstrates equivalence to the installed package and requested enabled state. Record adoption
  before reporting it. Unknown origin, different bytes or an unobservable result stays unowned and
  incomplete. Public-catalog requests need the same verified package comparison; a matching catalog
  name or native format label is insufficient. This path retains raw equality, including directory
  execute bits. Before the first claim, native directory creation and a preexisting manual
  permission edit cannot be distinguished reliably, so differing directory permissions remain for
  manual recovery rather than relaxed adoption.
- Confirm and checkpoint installation even if native setup leaves the plugin disabled. Then request
  native enablement as a separate action when required, and verify its result. A native
  configuration or authentication requirement leaves the installation claim available for repair; it
  never becomes an implicit login or secret-resolution flow. Pass the actual installed raw digest to
  enablement, not the staged digest. Every existing-owned comparison remains raw, so a later
  directory execute-bit change still blocks destructive cleanup even if package equivalence would
  match.

Read native shared metadata only to establish supported protocol and safe operation. Preserve
unrelated registrations/configuration and treat native configuration requirements as separate from
the package's component availability. The synthetic-variable probe confirmed that required-variable
plugins install disabled, and non-interactive native enable fails immediately with guidance to use
the interactive plugin UI. Leave the confirmed install owned and incomplete until native setup is
completed separately. Do not override the native configuration-required state through direct edits.

Native uninstall removes the target plugin's entire configuration object, including its MCP variable
values, as well as its installed package and import entry. It preserves unrelated plugins, import
rows and unrelated native configuration in the measured fixture. Withdrawal therefore authorizes
that normal plugin-specific native cleanup; it does not promise to retain the withdrawn plugin's
configuration. No credential values enter Agentworks state, transport logs or diagnostics. Permanent
guides must explain this effect alongside declarative withdrawal.

Every install, enable and uninstall precondition already observes the target, so the guarded-list
boundary also precedes those mutations and their postcondition reads. Native probes preserved stale
unrelated imports during direct install, enable, uninstall and validate; the observed pruning path
was list. Do not add metadata rewriting or a second cleanup protocol. As with the existing native
mutation guard, an external App/CLI change after preflight is outside an atomicity guarantee.

On command failure, observe what can be established safely before deciding whether any mutation was
confirmed. A provably complete captured package can be recorded even when the native command
returned an error, while the native failure still reports incomplete. Do not bless unexpected or
partial bytes as the new baseline. Retain prior evidence and report incomplete when observation
fails. Checkpoint exceptions propagate immediately and stop further writes.

Once the guest acknowledges an integer native exit status, protect only bounded post-observation and
the confirmed ownership checkpoint from cooperative cancellation. Check cancellation on successful
reconciliation and recoverable observation failure before another native mutation or later
preferences/MCP work. Preserve fatal infrastructure and checkpoint errors through core's existing
handler; they already stop the flow and must not be masked as ordinary cancellation. Unacknowledged
results retain ordinary cancellation behavior. This receipt scope does not make the native command
and checkpoint atomic.

## Withdrawal and composition

For each safely resolved withdrawn plugin claim:

1. Verify the claim's original placement generation. A positively changed generation releases only
   obsolete bookkeeping and preserves current native content. An unverifiable generation retains
   evidence and reports incomplete. Neither condition authorizes current-home native deletion.
2. If inventory, guarded filesystem, import row and per-plugin configuration key all confirm
   absence, clear that claim. Package absence alone cannot discard pending native metadata cleanup.
3. If the exact installed package still matches its claim, invoke native uninstall, then verify all
   four absence conditions before clearing ownership.
4. Otherwise preserve the package, metadata and claim and report unresolved cleanup. A missing
   package with surviving unprovable metadata can require explicit native recovery before retry.

Do not retire an old package while a failed or ambiguous replacement could still address it. Never
infer successful removal from native exit status alone. Native changes and checkpoint persistence
are not a single transaction; retry may adopt only provable results and otherwise identifies the
required native recovery.

Pass the final complete claim tuple to subsequent MCP work. Narrow Antigravity discovery's generic
prior-claim check to the roles it actually inspects. Existing preferences, artifact files, MCP
claims, native authentication and core setup failure handling retain their own contracts.
