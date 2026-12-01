# Agent incarnation identity

Response to the operator's 2026-11-30 ruling recorded verbatim in [the FRD](frd.md). Source
baseline: `994799401284e44352fae6d766caf034a3fe0301`, schema 40. This describes the agent slice, not
a change to the already handed-off session head. Recheck the available migration number against main
before implementation and after rebases.

## Identity, names and authority

Add `agent_uuid`, a stable UUID string identifying one persisted agent incarnation. Keep `name` as
the primary key, all existing name-based foreign keys, and all operator command operands. Normal
creation generates a fresh UUID; reinit, template/spec edits, grant changes and parent-route edits
do not replace it. Deleting and recreating the same name, VM, Linux user and declaration produces a
different UUID.

There is no existing agent rename or import command to extend. Do not invent one. Existing updates
to related VM/workspace names retain an agent's UUID. The field is an incarnation discriminator, not
an authentication credential, Linux account identifier or containment mechanism.

Native account entities remain `(VM, Linux user)`. Rekeying a lock by UUID would let old and new
incarnations acting on the same account miss each other. Graph keys, grants, overlays, native-state
owners and filesystem paths remain name/account based. A prepared operation combines those existing
authorities with the captured UUID; neither substitutes for the other.

## Persisted representation and migration

Follow the existing session identity precedent rather than adding a new identity framework:

- Add a required `AgentRow.agent_uuid` string field. Persisted row conversion explicitly supplies
  the stored value; constructing a model must not silently mint a throwaway incarnation.
- Mint the normal creation UUID inside `Database.insert_agent`, preserving its current signature.
  All production creation already flows through this boundary. There is no caller-supplied-ID API
  without an actual import/restore consumer that needs one.
- Add the small agent identity validator following the existing persisted-row converter convention.
  Malformed stored identity raises the normal typed state error with agent context; reads never mint
  a replacement identity. The schema enforces required, unique stored values.
- Rebuild `agents` in a transaction with `agent_uuid TEXT NOT NULL UNIQUE`, retaining the name
  primary key, unique Linux user, VM cascade FK, timestamps, templates and grant flags. Generate one
  UUID4 per existing row during the copy, without a fabricated SQL default shared by legacy rows.
- Use the established migration runner's foreign-key discipline, rollback and version checkpoint.
  Extend the schema sentinels and validate the preserved relationships. Do not bypass canonical
  safe-open, backup/consent or schema inspection to get a worker started.

The next migration is 41 at this source pin. The number is not a reservation against concurrent main
work. Repeated opens after migration preserve the backfilled identities. Failed migration must not
publish a partially upgraded table or version.

Agent creation performs guest/native preparation before inserting its row. Preserve its existing
buffered-setup contract: the final transaction inserts the UUID-bearing row with its overlay and
completed native evidence. Do not require a persisted agent UUID inside low-level setup/state
writers that legitimately run before that insertion. Reinit of an existing row does not use this
exception.

## Restore and serialization

Whole-database backup/restore preserves stored identities, as it already does for VM/session UUIDs.
The exclusive database-use replacement boundary prevents a managed restore from racing an open
operation's facade. Restoring a schema-40 archive restores rows that have no agent UUID; the next
ordinary guarded migration assigns those missing identities once. Do not claim an old archive can
preserve an identity it never stored.

VM backup currently exports `asdict(AgentRow)` and therefore gains the UUID field. Keep export
evidence and documentation in sync; there is no agent/VM row-import reader to retrofit here. Public
agent list/describe JSON uses closed projections, as VM/session projections do, and need not gain a
new identity field or selection flag solely because internal row metadata changes. Internal
capability contracts remain at their existing versions.

## Prepared lifecycle fences

Extend `recheck.agent_fields` with the UUID, and correct its documentation: agents no longer have
the old named-slot replacement exception. Workspaces and consoles retain their separate existing
contract. This strengthens existing agent delete, reinit, grant/revoke, session-create and session
launch snapshots without changing their native lock keys.

The new agent batch captures the UUID when fixing the selected set, before confirmation or secret
preparation. Each stage that accepts declaration intent and each worker's under-held validation
compares that captured incarnation along with VM identity, route, declaration/layers, secret
footprint and rebuilt full request. A replacement is refused even when every other field matches. No
guard may silently refresh the snapshot to authorize a new incarnation.

Each existing-agent worker owns its current-schema-only DB facade, graph, native set and log. It
validates the complete request at acquisition and finishes identity/route/declaration validation and
persistence under its retained set, then freezes the result before release. A legitimate late grant
does not require terminal full-request equality; its uncovered workspace retains the existing
join-only contract. Setup checkpoints remain incremental under the existing authority; aggregate
reporting after release does not replay setup or reclassify a completed target.

This does not add a universal UUID assertion to name-keyed instance-state codecs, buffered creation
or native destination fingerprints. They represent different facts. The manager's held prepared
operation is the incarnation-fencing boundary.

## Direct access boundary

The existing `agent shell`/`exec` path captures a row before workspace/env secret preparation and
later uses VM-only gating. Adding UUID to `agent_fields` alone does not make those commands consult
it. Source tracing establishes a preparation-time replacement gap, not a live reproduction.

The operator selected the preparation-end guard in Agention thread 3, message 48. Before the first
access probe/dispatch, preserve the original VM incarnation, declaration bindings and desired state,
and compare original agent fields with the current row. Permit the gate's established address
refresh for that same VM; compare the gate-admitted VM row with current state using the normal full
route recheck. A rekey/recovery address change observed by the gate remains supported rather than
being mistaken for incarnation replacement. Use the established comparison/error mechanism.

A same-name recreation during secret preparation must refuse before access. Cover both shell and
exec, including changed VM identity, the exact same other agent fields with a new UUID, successful
gate-admitted address refresh and refusal if the admitted row changes again before use. Do not
silently replace the original identity/declaration snapshot with the gate's newer row.

This is not an atomic check-to-dispatch contract. Do not add retained account authority or hold a
new account lock across an interactive shell. The later race and existing access lifetime semantics
are explicit boundaries, not a claim of universal fencing.

## Verification and completion

- Real SQLite CRUD: generated canonical IDs, duplicate/invalid stored-ID refusal, stable reinit,
  same-name recreation with unchanged other fields, and malformed stored identity refusal.
- Actual legacy-table migration: stable one-time backfill, row/timestamp/data preservation,
  downstream sessions/grants/FKs retained, sentinels and foreign-key checks, interrupted-copy
  rollback.
- Backup/restore: current IDs preserved, old archive migration explicit, canonical safe-open and
  future-schema refusal unchanged. No worker migration or unapproved backup policy.
- Central fence consumers: same-name/same-route replacement during preparation refuses before its
  old prepared effect; unchanged rows still proceed. New batch tests use actual independent SQLite
  facades and native sets, preserve scoped secrets and prove final validation precedes release.
- Preserve legitimate pre-row buffered creation and all existing setup/grant-replay recovery tests.
- Windows-mark appropriate host-only identity/migration/fencing cases; separate real-backend
  coverage remains part of the normal installed-CLI integration handoff.

Done means the ID is durable through existing persistence/lifecycle surfaces and the prepared agent
batch cannot act on a replacement incarnation. It does not mean a new rename/import API, a UUID lock
namespace, universal interactive-access atomicity, security containment or a new persistent job
model.
