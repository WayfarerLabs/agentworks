# Native plugin ownership protocol

Owner: effort lead `wf-agw-neon`. Design response to the draft FRD, pending acceptance.

## Declaration and evidence

`AntigravityUserConfig.plugins` is a list of non-secret native requests. Use established append and
deduplicate inheritance; omission and an empty list inherit, and field null clears. Keep choices
open but validate the actual input boundary: nonempty trimmed strings, no NUL or control characters,
no leading native option, literal argv execution. A local relative path resolves under the actual
account home. Normalize a bare marketplace selector to the official catalog so equivalent spellings
do not create different ownership identities. Do not expose an unsupported marketplaces field.

An owned installation uses the existing `NativeClaim`: role `plugin`, actual native name,
destination identifying its exact account-scoped installation, normalized request in source, and
whole-package SHA-256 in `sha256`. The source records the request whose installation Agentworks
confirmed; it is not retrospective authentication of a package's historical origin. Do not store
native file contents, configuration values, timestamps, component arrays or a second journal.

An observation combines bounded native inventory with guarded filesystem checks. Validate native and
persisted names as safe single path components and literal command operands before use. The expected
installation must be beneath the selected user's fixed personal plugins root. A package missing from
list but still present on disk is not confirmed absent. Duplicate identities, unexpected paths,
malformed/truncated output, symlinks, special files or unreadable state are unverifiable, not empty
inventory.

The installed-tree digest covers every relative name, entry type, executable permission and file
byte native uninstall can remove, including unlisted additional files. Compute it on the guest
through a bounded standard-library helper under the selected access identity. Reuse existing capture
limits where appropriate. Reaching a bound refuses the observation; do not hash a truncated prefix.
Only metadata and the digest cross this observation boundary.

## Resolution before mutation

1. Snapshot and validate any requested preferences mapping before native writes.
2. Begin with the complete prior claim tuple, including unrelated MCP claims. If neither desired
   plugins nor prior plugin claims exist, skip plugin discovery and commands entirely.
3. For an unchanged source request, use its prior native identity to inspect the actual installed
   state without fetching a moving source again.
4. For new local/GitHub sources, obtain one private guest package snapshot; a GitHub request uses
   one non-interactive checkout as the actual account. Resolve the selected native manifest and
   install from the same snapshot. Do not resolve a manifest from a path later reread for install.
   Exclude repository transport metadata from the native package. No credential copying is needed.
5. Reject source/destination overlap. Resolve all requested identities and detect duplicate native
   names before writing either identity. A failed new request must not cause uncertain previous
   associations to retire.
6. Marketplace selectors use the native catalog's named destination. They do not register custom
   catalogs or create a temporary authenticated account. Prove the documented name relationship in
   authenticated live acceptance; report any unsupported relationship explicitly.

Every temporary snapshot belongs to this setup operation, is private to the selected user and is
cleaned on normal completion or handled failure. The installed copy, not staging, becomes the
ownership checkpoint. Abrupt process loss can leave a temporary directory; it does not justify
deleting arbitrary native caches on a later run.

## Convergence

For each unambiguous request:

- If both inventory and filesystem confirm absence, invoke native install. Observe the actual name,
  destination, package digest and state afterward. Checkpoint the complete new claim set only after
  that observation confirms installation.
- If an installation matches its existing request and confirmed package digest, retain it. A changed
  declaration may replace that owned package only after resolving the new request and rechecking the
  prior package.
- A local/GitHub installation without a prior claim can be adopted only when the exact staged native
  package demonstrates equivalence to the installed package and requested enabled state. Record
  adoption before reporting it. Unknown origin, different bytes or an unobservable result stays
  unowned and incomplete. An occupied marketplace name alone cannot establish equivalence.
- Confirm and checkpoint installation even if native setup leaves the plugin disabled. Then request
  native enablement as a separate action when required, and verify its result. A native
  configuration or authentication requirement leaves the installation claim available for repair; it
  never becomes an implicit login or secret-resolution flow.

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

On command failure, observe what can be established safely before deciding whether any mutation was
confirmed. A claimed success needs a postcondition. Retain prior evidence and report incomplete when
observation fails. Checkpoint exceptions propagate immediately and stop further writes.

## Withdrawal and composition

For each safely resolved withdrawn plugin claim:

1. If inventory and guarded filesystem both confirm absence, clear that claim.
2. If the exact installed package still matches its claim, invoke native uninstall, then verify
   absence in both places before clearing ownership.
3. Otherwise preserve the package and claim and report the unresolved cleanup.

Do not retire an old package while a failed or ambiguous replacement could still address it. Never
infer successful removal from native exit status alone. Native changes and checkpoint persistence
are not a single transaction; retry may adopt only provable results and otherwise identifies the
required native recovery.

Pass the final complete claim tuple to subsequent MCP work. Narrow Antigravity discovery's generic
prior-claim check to the roles it actually inspects. Existing preferences, artifact files, MCP
claims, native authentication and core setup failure handling retain their own contracts.
