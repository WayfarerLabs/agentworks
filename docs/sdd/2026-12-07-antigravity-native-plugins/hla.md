# Native plugin architecture

Status: Proposed design. Owner: effort lead `wf-agw-neon`.

## Placement and responsibilities

The existing Antigravity integration remains the public harness. User facet configuration owns
plugin selection alongside the separate native preferences mapping. VM, workspace and session facets
do not gain implicit plugin installation. Core continues to own actual-account execution, setup
locking, persistence, repair routing and incomplete-setup reporting.

An Antigravity-specific native adapter belongs behind `setup.user_init`, including its retirement
path. Reuse existing invocation, guarded file access, redaction and complete-claim checkpoints.
Share small declaration or execution primitives when their contracts actually match. The
Claude/Codex reconciler's marketplace grammar, settings keys, scopes and inventory protocol do not
become Antigravity behavior.

Plugin declarations describe native installation requests. They do not turn a plugin's skills,
agents, rules, hooks or MCP servers into individually owned artifacts. Native installation is
distinct from authentication, configuration and tool usability. Empty plugin selection with no prior
plugin claims performs no native plugin commands or authentication work. Omit the default empty
plugins field from serialized configuration without dropping explicit null-clearing semantics, so
unchanged historical settings-only setup records remain current.

## Ownership boundary

Native inventory and import metadata can establish package name, location, format and enabled state,
but measured local installations do not preserve original source identity. Consequently matching
names or versions cannot authorize adoption, replacement or removal. Native install can silently
replace the same manifest name, and native uninstall can report success for absent state.

The adapter must inspect the actual selected account and guard its plugin root before native work.
Every completed mutation needs independent post-observation before its checkpoint. Preserve
differing unowned packages and unreadable, ambiguous or externally changed state, report the
affected request incomplete and retain prior ownership. Checkpoint failure stops further mutation. A
native command and persistence are separate operations; the adapter does not promise transactional
rollback of an external executable.

Native inventory listing is consequential: it can remove an unrelated import registration whose
package directory is missing. Before every account-wide list, read bounded import metadata and prove
each registered name resolves to a real directory in the account's personal plugin depot, without
following links. Refuse before listing if any registration cannot be established safely; retain
packages, registrations and claims for recovery. Inventory source-format proof applies to the
selected target; an unrelated inventory entry can legitimately omit that optional field.

Cancellation after an acknowledged native effect must not discard confirmed ownership. Finish its
bounded verification and checkpoint under the existing receipt shield, then propagate cancellation
before admitting another native mutation or independent setup write.

The existing `NativeClaim` source and SHA-256 fields can represent an installation request plus
confirmed package content. A content observation must be bounded, deterministic and fail closed for
unsupported filesystem shapes. It must never read credentials or put native package/configuration
contents in stored setup state or diagnostics. Version numbers are not source proof. An external
package update must not become permission to remove unknown content.

Native directory creation can legitimately change directory execute bits under the destination's
umask and inherited ACL. Keep the exact raw staged fingerprint as the pre-mutation guard. For an
acknowledged fresh install only, compare a second package fingerprint that normalizes directory
execute bits while retaining every path, type, file byte and file execute bit. Compute both in the
same bounded walk, then record the actual installed raw fingerprint and use it for enablement and
every later ownership check. Existing unowned adoption and unacknowledged recovery retain exact raw
matching. No comparison digest is persisted and no account permission policy is changed.

Keep the established source-list inheritance. Each confirmed plugin claim records the actual native
name, exact personal installation destination, normalized non-secret source request, original
placement generation and installed package digest. Store request and generation in a versioned
source identity using the existing source string. Reuse the core destination-identity calculation
through a small neutral helper extraction, not a second generation algorithm or a new shared
invocation contract. When a different generation is positively established, relinquish obsolete
plugin bookkeeping without touching the replacement home's native content; any desired adoption
requires fresh proof. Failed generation observation retains claims and reports incomplete. This
remains safe when core has persisted a newer setup record around old claims. No second persistent
receipt or database schema is needed. An intact unchanged desired selection uses its existing claim
without acquiring the source again; this is selection management, not an implicit native updater.

For every physical installation, including repair of a missing package, obtain one private guest
snapshot as the actual account. Read the native manifest name from those same files and pass that
snapshot to native installation. Git acquisition uses the account's normal non-interactive
environment, not copied credentials in an empty profile. Refuse a source overlapping its managed
destination. Resolve duplicate native names before mutating either request. Accept native manifests,
with `.antigravity-plugin/plugin.json` taking precedence over root `plugin.json`; other harness
formats require a separate native migration and are outside this adapter's input contract.

Resolve built-in public-catalog selectors through the first-party package feeds shipped in the
measured native defaults. Capture the selected archive, verify its declared full SHA-256, safely
extract it under the existing package bounds, and verify the actual native manifest against the
selected feed entry. Install the exact inspected snapshot through native local-directory install. Do
not infer manifest identity from the selector or duplicate the account-authenticated catalog
installation path. The two feed locations are a small upstream protocol seam; changed schemas,
unsupported sources or failed integrity checks refuse before native mutation. No private API,
credential copying or signed-in entitlement equivalence is claimed.

Adoption and every confirmed install require demonstrable package equivalence to the captured
source, not name equality or a merely present manifest. A failed or interrupted command cannot bless
a partial package as the ownership baseline. The exact protocol is in
[ownership-lld.md](ownership-lld.md). A native or external update that changes package content is
protected drift; retain the original claim and explain the unresolved observation rather than
guessing a new origin or removing the updated files. Native version is descriptive only.

A same-name change of source is guarded withdrawal followed by fresh installation, with separate
checkpoints. It clears the previous plugin's native configuration rather than transferring its
configured values to a different source. Withdrawal is complete only after the package, native
inventory, import row and per-plugin configuration key are confirmed absent. Native metadata probes
report presence without returning configured values.

Native install/uninstall has no measured conditional compare-and-mutate operation. Setup's own lock
and bounded pre/post observations protect Agentworks work; they cannot guarantee atomicity against
an external App or CLI replacing a package between preflight and mutation. This is an explicit
native concurrency limit, not a claimed transaction.

## Composition with existing setup

Preserve role-specific preferences, artifact and MCP setup. Plugin checkpoints carry the complete
remaining claim tuple; later MCP work must receive that updated tuple rather than the invocation's
original prior claims. Removing plugins must not retire retained MCP entries or revive claims that
plugin cleanup already removed.

Antigravity discovery currently treats any prior claim as a reason to validate customization roots.
Narrow that decision to the roles it actually needs, and explicitly validate the plugin roots when
plugin work requires them. A plugin-only activation must not accidentally activate unrelated
artifact or preferences roles. Foreign native files and project plugins remain outside user plugin
ownership.

## Validation

Behavior tests cover declaration inheritance and injection boundaries, installed identity,
idempotence, adoption, enablement, guarded changes/removal, interruption and observation/checkpoint
failure. Composition tests cover settings plus plugins plus MCP and withdrawal through real setup
claim callbacks. Tests assert behavior and state, not authored prose wording.

Real native fixtures establish actual package and metadata effects independently of fakes. The
configured independent tester supplies backend coverage after a coherent Ready handoff. Reports
identify exact Agentworks/native versions and distinguish local protocol tests, actual generated
setup execution and real backend setup. Permanent guides and sample configuration ship with the
behavior they describe.
