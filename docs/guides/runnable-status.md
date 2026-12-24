# Runnable status inspection

VMs, sessions, and named consoles share one inspection grammar while keeping status meanings owned
by each resource. Their list commands are local inventory reads by default:

```console
agw vm list
agw session list
agw console list
```

All three lists show the stored desired runtime target separately from live status. A null target
for a legacy session or console means adoption is required; it is not proof that the resource should
be stopped. Targets do not change when a runtime exits. See
[Desired runtime state and recovery](desired-runtime-state.md) for adoption, preview, and explicit
reconciliation.

Add `--status` when current runtime state is needed. Agentworks selects and validates rows first,
prints one progress line in human mode, and then observes only those rows. The status request cannot
be combined with `--names-only`, so completion remains a local one-name-per-line operation.

Describe is a focused inspection and includes live status by default:

```console
agw vm describe build-vm
agw session describe review
agw console describe development
```

Each describe view also reports the most recent successful start Agentworks observed and the current
uptime. Uptime is available only when that resource's own status observation says `running` and a
start time is known. Older resources keep an unknown start time until Agentworks successfully starts
them; stopped, deallocated, residual, broken, and unknown resources have no current uptime. A future
timestamp caused by clock skew reports zero seconds rather than a negative duration. VM uptime
reflects starts observed by Agentworks. Provider or guest restarts performed outside Agentworks do
not refresh that observation, so the reported uptime may be stale until Agentworks next records a
conclusive start.

The human `session list --status` table includes known uptime in the running status, such as
`running (45s)`, `running (12m)`, `running (8h)`, or `running (3d)`. It keeps showing `running` when
the start time is unknown. The compact form uses seconds below two minutes, whole minutes below two
hours, whole hours below two days, and whole days thereafter.

These observations do not start a VM, repair a session, create or destroy tmux state, or persist an
observed result. An expected provider, credential, identity, or transport failure keeps the local
facts and reports status as `unknown`. One failed VM or provider boundary does not remove successful
rows from a list.

Corrupt or unsupported persisted applied-state is different from an unavailable or mismatched SSH
identity: it remains a typed error because Agentworks cannot trust the structural record.

List inventory is also a recovery surface for incomplete database relationships. Plain session and
console lists preserve every selected stored row without guest work. A session whose workspace is
missing shows `-` for VM in human output; if the workspace exists but its VM is missing, the stored
workspace VM name remains visible. A console always retains its directly stored VM name.

Requested list status partitions those incomplete rows before observation. They remain visible as
`unknown`, receive no guest call, and do not suppress healthy peer results. Named describe and every
lifecycle command stay strict because they need a complete target boundary. A schema migration can
also reject an orphan before inventory is available; direct migration refusal is a typed database
state error and does not advance the failed version checkpoint.

`agw database restore` checks expected foreign-key declarations and their rows before replacing live
state and refuses relationship violations by default. If an inconsistent backup is the best
available recovery source, `--force` bypasses only the violating-row check and warns before
confirmation and after the copy. It does not imply `--yes`, and all file-integrity, version, and
schema-shape validation remains mandatory. Agentworks compares endpoint identities around their
SQLite opens and refuses changes that remain observable. After successful preparation, the open
source and any existing destination stay fixed through confirmation. Restore then copies to a
private stage and verifies the live path before installation, so a destination replaced during the
copy remains unchanged. An absent destination is installed without overwriting a file that appeared
there first. Replacing an existing destination requires its WAL to checkpoint cleanly and an
exclusive SQLite writer lock. A database-use lock shared by writable Agentworks connections remains
exclusive through installation, preventing a new Agentworks process from recreating WAL state in the
replacement gap. Restore refuses after a bounded wait when another database user prevents that safe
replacement boundary.

JSON v1 retains its existing string `sessions[].vm_name` contract. A missing VM row remains
representable when the workspace preserves its stored VM name. A selected session whose workspace is
missing fails atomically before requested live work because no truthful string VM name can be
derived. Human and names-only lists remain the complete recovery inventory for that case.

## Status meanings

| Resource | States                                                | Authority                                                                  |
| -------- | ----------------------------------------------------- | -------------------------------------------------------------------------- |
| VM       | `running`, `stopped`, `deallocated`, `unknown`        | The selected VM platform's status operation                                |
| Session  | `running`, `stopped`, `residual`, `broken`, `unknown` | Exact managed tmux session, dedicated server, then stored process identity |
| Console  | `running`, `stopped`, `residual`, `unknown`           | Exact canonical and reserved staging names from one tmux enumeration       |

A stopped or deallocated VM shows `manual` for stopped intent and `idle` for on-demand intent.
Running intent has no disposition even when the VM is currently off, making the difference between
target and observation visible. Running and unknown VM observations also have no disposition.
Session `residual` means the dedicated tmux server is present without the canonical managed session.
Session `broken` means same-boot process evidence is live while tmux is unreachable. Console
`residual` means its reserved staging session exists, whether or not the canonical console also
exists.

The status describes Agentworks-owned runtime state. It does not claim that an agent harness has
useful work in progress.

## Bounds and failure isolation

Session and console observers reach the VM directly, with no VM activation or provider credential
work. Sessions send one compound probe per selected VM on its admin's access, as root, once, with a
10-second deadline plus the 6 seconds one row's tmux clients may take. Consoles send one exact tmux
session-name enumeration per selected VM on its admin's access, one request with a 10-second
deadline. Each of these deadlines takes the operator's network-latency allowance on top
(`AGW_MAX_NETWORK_LATENCY_SECONDS`, 0 unless set). Independent VMs run with finite concurrency.

VM observation uses the existing version-2 platform status operation. It may run that operation's
provider preflight and resolve its declared credentials, but it does not run authenticated runup
tests or use a guest transport. Status calls are serial within a provider site and may run in
parallel across at most eight sites.

The bundled WSL2 and local or remote Lima status calls have a 10-second process or transport bound.
GCP passes a 10-second timeout with retries disabled to its instance read. Proxmox bounds its status
read at 10 seconds. The bounds that cross a network (remote Lima, GCP and Proxmox) take the
network-latency allowance on top (`AGW_MAX_NETWORK_LATENCY_SECONDS`, 0 unless set); WSL2 and local
Lima are local and do not. When the allowance extends Proxmox's bound past 30 seconds, each socket
wait of an HTTP request within it is still capped at 30 seconds. The AWS and Azure SDK status calls
retain their client defaults because their shared clients do not expose a safe status-only total
deadline; those calls may exceed 10 seconds after the progress line has been printed.

## Machine output

JSON keeps the same v1 envelope and stable fields whether status is requested or not. Plain session
and console list records carry `"status":"unavailable"`; requested inconclusive observations carry
`"status":"unknown"`. Plain VM list records carry null `observed_status` and `status_disposition`;
requested inconclusive observations carry `"observed_status":"unknown"`. Describe never uses a
not-requested sentinel because it always observes.

The current producer also emits `desired_runtime_state` on runnable list and describe records:
`running`, `stopped`, or `on-demand` for VMs; `running`, `stopped`, or null for sessions and
consoles. The VM describe compatibility field `operator_stopped` is derived as true exactly when its
desired target is `stopped`. Unsupported persisted targets remain typed state errors rather than
being guessed from runtime state.

The current producer emits the VM and console status fields on every applicable record. They remain
additive JSON v1 fields: consumers must tolerate their absence when reading output from an older v1
producer.

The exact JSON record shapes and ordering are documented in the
[CLI command reference](../../cli/command-reference.md#machine-readable-output).
