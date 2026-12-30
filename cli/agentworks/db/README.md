# Database identities and instance state

## Agent identity

Agents retain their name primary key and VM/account ownership route. Each row also has a required,
unique `agent_uuid`, minted only by `insert_agent` when a new row is created. Updating or
reinitializing an agent preserves that UUID; deleting and recreating the same name and account
creates a different incarnation. Prepared operations compare it along with their existing
declaration and route checks. The UUID does not change the native VM/account lock key. Only
workspaces and consoles still have named-slot identity in the shared recheck helpers.

Migration 41 backfills existing agents once in one transaction, preserving timestamps, names,
grants, session references and foreign keys. Stored malformed UUIDs refuse typed reads instead of
receiving replacement identities. Whole-database backup and restore preserve existing identities;
restoring a schema-40 archive obtains its first agent identities during the normal guarded
migration. VM backup row exports include `agent_uuid` through their existing dataclass export,
without adding a new import or rename API or changing agent list/describe JSON projections.

## Instance state store

`Database.instance_state` is the typed persistence boundary for desired instance overlays and
applied-state slices. It uses the owning `Database` connection, so reads share its snapshot and
writes join its transaction.

`Database` owns repository construction. Callers do not supply a connection or transaction manager.

The `instance_records` table is a storage envelope, not a public record API. Callers use the named
desired-overlay and applied-state methods on `InstanceStateRepository`. They cannot choose a record
type or caller-authored record key, provide raw JSON or SQL, or issue arbitrary filters. The
repository owns canonical JSON object encoding and treats a malformed persisted envelope as
`StateError`, never as an absent record. Keys keep the order they were written in, because order can
carry meaning: features run in the order a saved spec declares them.

Owner-existence guards use the narrow `has_instance_records` query before an insert so orphaned
desired or applied state cannot silently acquire a new owner. VM backup uses the equally narrow
`list_vm_owner_tree_desired_overlays` query, which selects exactly the VM, its workspaces and
agents, and those workspaces' sessions in SQL before any payload is decoded. A malformed selected
row therefore fails the backup, while a malformed row for an unrelated owner cannot block it. These
named queries are part of the repository contract; callers do not recreate the polymorphic
owner-tree query or filter a decoded global record list. The same backup snapshot reads applied
slices for the VM, its agents, workspaces and sessions through `get_applied_slices`. Backup decodes
and re-encodes each known slice through its owning domain codec before exporting it, including
native setup evidence for the complete owner tree.

Because the polymorphic table deliberately has no owner foreign key, a damaged or hand-edited
database can contain identities that normal creation paths reject. Operator-facing errors retain a
valid owner kind but include the owner name only when it is a bounded safe identifier. Persisted
payload values and unsafe record keys are never used as diagnostic context.

The closed `inspect_owner_state` and `inspect_all_instance_state` reads support live `describe` and
fleet-wide doctor checks without exposing a generic record API. They decode each row independently,
pair recognized records with sanitized metadata and owner-existence evidence, and return bounded
value-free metadata for malformed or newer-release records. Malformed observations carry only a
closed diagnostic code, never the decoder exception or traceback. The fleet read orders every row
deterministically and computes owner existence in the same snapshot, without one query per owner.
Domain payload codecs remain outside the database package.

Desired overlays express current intent. Applied-state slices store domain-specific lifecycle
evidence; the `env` slice is also what every launch composes from. VM facts record successful
checkpoints; native setup also records confirmed partial mutations and pending cleanup. They use a
repository-owned closed key type whose valid instance-kind/key pairs are checked on writes and
persisted reads. The keys `hardware-provenance` and `ssh-identity` are VM-only.
`harness-native-setup`, `artifact-inputs` and `env` are valid for VM, agent, workspace and session
owners, and `files` and `feature-setup` for VM, agent and workspace owners. VM slices contain
distinct `vm` and `admin` components; other owners contain their matching component.
`replace_applied_slices` replaces only the supplied slice keys, with one operation and one
timestamp, and preserves all unrelated evidence. Empty replacement is a no-op. Existing instances
have no synthesized records: absence means not recorded until a lifecycle operation establishes
evidence. `get_applied_slice` reads one key, so an owner's other rows cannot fail it.
`get_stored_payload` returns one key's version and text without decoding it, a malformed row
included, for a re-check that asks only whether the row changed.

Operator-facing inspection groups these records under `lifecycle_evidence`. The `applied-state`
record type and `hardware-provenance` key are private storage vocabulary and do not become public
fact names.

Applied operations use the same bounded lower-kebab grammar as applied keys. Inspection classifies
an unsafe persisted operation as malformed instead of allowing it into human or machine output.

The version-1 VM payloads are deliberately compact and non-secret:

- `hardware-provenance` is `{}`. The marker associates the row-backed CPU, memory, disk, and swap
  request with a successful VM create checkpoint; those values are not duplicated. This is the
  provisioning request Agentworks expected the platform to create, not provider-observed realized
  hardware. Inspection projects it publicly as `hardware-request` lifecycle evidence.
- A verified `ssh-identity` is
  `{"status":"verified","private_key_ref":"...","fingerprint":"SHA256:..."}`.
- An identity whose recognized private-key format cannot expose its public identity
  non-interactively is `{"status":"unverifiable","private_key_ref":"..."}`. It records that the
  authorized-key write completed, but claims neither a fingerprint nor a comparison result.

Neither SSH payload stores private or public key material, passphrases, or agent state. Absence is
different from `unverifiable`: it means no successful lifecycle checkpoint currently proves the SSH
write. Ordinary canonical SSH operations refuse absent or drifted evidence before transport, while
recorded-unverifiable evidence may proceed without inventing a match. VM reinit alone may establish
an absent SSH slice; it still refuses known drift and replaces or clears only the SSH fact it can
prove. VM create establishes both the `hardware-provenance` marker and, after a successful
authorized-key write whose retained private identity remains readable and stable through the local
checkpoint, the SSH slice. Recovery and cleanup roots such as rekey and VM delete remain available
without this ordinary-operation proof.

Known applied payload codecs treat an unsupported payload version as version skew, distinct from a
malformed supported-version payload. Version skew remains a strict `StateError` and directs the
operator to a compatible or newer Agentworks release; malformed known payloads retain database
repair or known-good-backup guidance. Backup uses the same codecs and distinction when it
canonicalizes selected applied state.

## Feature setup applied state

The `feature-setup` slice records one entry per component and feature, version 4, through the
`feature_setup.state` codec: whether setup completed, a pending retirement, the reasons the last
attempt reported, the config that last completed without its private `env` and `files`, and the env
and hints the feature emitted. An emitted env entry is a literal string or `{"secret": "NAME"}`. No
secret's value is stored. Version 2 added emitted env, version 3 emitted hints and version 4 the
entry that names a secret. Earlier versions stay readable, and the next write stores the current
one.

## Declared files applied state

The `files` slice records the files a scope's `files` declarations wrote, version 2, through the
`declared_files.record` codec. Each component holds its entries sorted by key: the key (absolute for
`vm`, relative to the account home or workspace root otherwise), the mode written, the declaring
layer (a template, the instance, or the feature that keeps the file), and a content reference. A
`text` or `source` entry records the digest of the bytes written and a source its reference; a
secret records its name and the written file's device, inode and change time, never a digest of its
value. A `workspace` component holds no secret. The decoder checks each key's form but not the paths
a later release reserves, so such a record still decodes.

A secret entry also records `selected_identifier`, the name or ID of the provider item the last
application read the value from, when its backend named one. It is absent otherwise. Version 1 had
no such field: a version-1 record still decodes, with the identifier not recorded, and is written as
version 2 when the owner's files are next recorded.

## Env applied state

The `env` slice records the `env` each of an owner's scopes last applied, version 1, through the
`env.record` codec. Every launch composes from it, so it holds what composition needs: for each
variable, sorted by key, its declaring layer and its content as authored, either plaintext, stored
unrendered, or a secret's name. It never holds a secret's value, a digest of one or the source that
supplies it. Plaintext `env` is not sensitive and so rests here and in `vm backup`; a sensitive
value belongs in a secret.

A present record holds exactly its owner's components, an empty one included, and an absent record
means the scope was never applied. A session's record is its last launch: its own `session`
component and `ancestors`, each variable another scope won with and that scope. A key is never in
both, and `ancestors` never names both `admin` and `agent`.

What an owner's features emitted is not copied into its `env` record: it stays in the
`feature-setup` slice, and `env.applied` reads the two together. A session's `ancestors` does hold
the emitted values its launch took. Each is an entry like any other, whose `declared_by` has the
kind `feature` and that feature's name. Its plaintext is escaped (`$${agw:` for `${agw:`), so that
rendering it, as every launch renders plaintext, gives back exactly what the feature emitted. An
emitted entry that names a secret is held by that name, as a declared one is. `launch_only` names
the variables the session's own features set for that launch, without their values, so that an
ancestor's variable they replaced is never compared.

`write_env` replaces the whole slice without reading it, so applying a scope replaces a record that
no longer decodes. Composing from such a record refuses.

Until its first apply, a scope with no record composes from its live declarations. That fallback
ends in 0.24.0 (`env.unrecorded`).

## Harness applied state

Harness setup uses the same applied-state storage as VM hardware and SSH state. The core harness
dispatcher owns completion and checkpoint persistence; integrations report and interpret their
native results. Harness state is one domain payload within instance state.

The `harness_setup` domain owns the versioned `NativeSetupState` codec. Each integration record
identifies its component, destination identity, effective declaration, completion and
pending-cleanup flags, and confirmed native claims. Declarations retain config and secret reference
names; literal environment values are hashed. Claims contain native identifiers, destinations, and
source identities for managed plugins and marketplaces. Settings mappings do not create ownership
claims. Settings bytes, resolved secrets, and native command output are never stored.

The dispatcher invalidates prior completion before invoking setup and records each confirmed
ownership change through the integration's checkpoint callback. Failure preserves the latest
recorded prefix rather than claiming the whole declaration succeeded. Fresh agent and workspace
setup buffer these records until the owner row and desired overlay can commit in the same
transaction. Subsequent owning setup uses the prior claims to retire removed activations and
associations where the integration can prove ownership. Removing a desired declaration does not
itself erase its evidence.

Version 2 of native setup adds prepared artifact identities, single-destination deferrals and owned
artifact files. File ownership records retain the native path/identity, originating declarations,
content hash, executable intent and optional exact `package_root`. A package root is normalized and
must contain its file; publication also checks it against the owning scope. It remains with each
file's checkpoint evidence through interrupted required cleanup, even if the file is already absent.
Only permission denial removing the final, verified-empty package root permits completed retirement
with a warning. File records that omit this optional field can retire owned files with entrypoint
ordering, but do not authorize directory pruning. Version-1 plugin/settings evidence remains
readable but cannot claim that it handled artifact inputs. Core captures use a separate
`artifact-inputs` slice, currently version 4 with version-2 and version-3 captures still readable,
containing effective declaration fingerprints and one group per actual owner. Each group has five
type maps, lossless normalized content and compact replacement provenance. Inactive integrations
reuse that common capture without acquiring their own applied record. Unsupported capture versions
remain uninterpreted and cannot be overwritten by owning reinitialization. Backup preserves their
payloads for an Agentworks version that can interpret them; independent native file ownership
evidence is retained.

Session rows have a durable unique `session_uuid` and a nullable `run_id`. Migration 38 assigns each
existing session its UUID once; legacy run IDs remain absent until the next managed launch. Core
allocates prospective IDs before private artifact publication and preserves the session UUID on
restart. A running start that does nothing changes neither identity. These fields are independent of
native conversation state and the observed tmux runtime fingerprint. Database backup preserves them
through the ordinary schema and row backup contract.

`describe` exposes sanitized integration/component names, completion, pending cleanup, and claim
counts under `lifecycle_evidence`; it performs no native I/O and does not reveal stored config.
Doctor checks the stored evidence without repairing or completing it. Unsupported versions remain
unavailable evidence and are preserved for a compatible release.

Owner deletion uses the existing parent lifecycle and removes its applied state in the same database
transaction. Native records do not add cleanup prerequisites or change backend failure handling. The
workspace lifecycle can use those records for best-effort retirement of exact shared Git exclusions;
unresolved native cleanup warns without vetoing ordinary deletion. The owner's native lock (its VM,
account or workspace) prevents parent deletion from racing setup; it is separate from the database
transaction. See [harness facets](../../../docs/guides/harness-facets.md) for operating guidance.

`clear_applied_slice` removes only one supplied registered key for one typed owner. It rejects
caller-authored strings and keys registered for a different owner kind, treats an already absent key
as a no-op, and joins an enclosing lifecycle transaction. This is the narrow path for discarding
evidence that a lifecycle side effect made uncertain; it cannot delete a desired overlay, a future
unknown slice, or another owner's evidence.

VM desired overlays use one owner record for the paired final VM and admin layers. New writes use
payload version 2 with explicit `vm` and `admin` components. Readers retain compatibility with the
legacy payload-version-1 flat VM layer, treating its admin component as absent. Other instance kinds
continue to use their direct payload-version-1 layer. This payload evolution does not change the
physical store or require a database migration.

That declaration/evidence distinction controls forward compatibility. An older release refuses a
desired overlay with an unknown field or unsupported payload version rather than silently realizing
only the fields it understands. It reports version skew and points to a compatible or newer release,
not to corruption repair. Lifecycle/application paths stay strict; a base-safe read or access path
may explicitly warn and use the base template without claiming the overlay was applied. Applied
state differs because an unknown well-formed key is additive evidence the older release does not
consume, so omitting it from typed reads does not change an operator-authored declaration.

An unknown applied key is well formed only when it is 1 to 64 ASCII characters in lower-kebab form:
a lowercase letter followed by lowercase letters or digits, with single hyphens separating nonempty
segments. A well-formed unknown key is evidence written by a newer release, not corruption. An older
release omits that unconsumed slice from typed reads and partial replacement preserves its row.
Known keys attached to invalid owner kinds, malformed keys, and malformed envelopes still fail
loudly.

Every owner deletion must remove its records in the same transaction. VM deletion also removes
records for the agents, workspaces, and sessions it deletes; workspace deletion removes records for
its sessions. SQL against `instance_records` stays inside `InstanceStateRepository`, including its
private owner-batch helper.

## Extending the store

A new consumer adds all of these together:

1. A domain-owned typed payload and versioned codec.
2. A private record-type discriminator in `InstanceStateRepository`.
3. Consumer-named repository methods for only the required reads and writes.
4. Boundary tests for absent, valid, malformed, and unsupported-version data.
5. Lifecycle integration that records only evidence the operation establishes, including confirmed
   partial mutations when the domain needs them for safe retry or cleanup.

A new slice on an existing record type adds its closed key and valid owner-kind pairing in
repository code; callers cannot mint keys by spelling a new string. This extension remains backward
compatible only while older readers ignore unknown well-formed keys and replacements preserve
unrelated rows.

Consumer fields belong in the versioned JSON object unless the shared store needs them for integrity
or a shared query. Do not add a generic blob API, runtime record-type registry, sidecar connection,
cache, ORM, or independent transaction manager.
