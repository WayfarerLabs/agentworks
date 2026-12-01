# Parallel lifecycle batches: research

## Summary

The implementation can use the standard thread executor and existing native locks, but neither
cancels running guest requests or makes shared mutable state safe. Preserve the project's authored
command orchestration and add only the missing ownership boundaries.

## Findings tied to decisions

### Futures do not cancel running work

Python 3.12's executor shutdown cancels pending work when requested, not running work. Executor exit
still waits for running tasks. Therefore the coordinator must signal target-owned I/O and drain it,
not equate future cancellation with runtime termination. Source:
[Python 3.12 futures](https://docs.python.org/3.12/library/concurrent.futures.html#concurrent.futures.Executor.shutdown).

### SQLite connection ownership is explicit

The Python SQLite interface defaults to checking connection thread ownership. Disabling that check
requires application serialization and does not remove the facade's own mutable transaction state.
Keep independent worker connections and short transactions. Source:
[Python 3.12 SQLite](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.connect).

### Context state is not one shared worker context

Context variables provide context-local state. Every worker needs its own context for output
attribution, cancellation and native-lock authority; copying a coordinator context containing
another operation's locks is not isolation. Source:
[Python 3.12 context variables](https://docs.python.org/3.12/library/contextvars.html).

### Native locks define admission, not all object lifetimes

The current public request builds an ancestor-closed mode map and refuses a conflicting native
acquisition. It does not protect a caller's SQLite facade, shared VM-node `_held` field or Resolver.
Consume the mode map for scheduling, then perform the actual acquisition and fresh-read recheck.
Source: `cli/agentworks/native_locks/{_entities,_sets}.py` and
`cli/agentworks/runtime_state/_families.py`, baseline `716a3ec99`.

### Reuse existing command composition

ADR 0019 specifies authored orchestration, one declared-secret boundary and scoped delivery, rather
than a generic plan engine. This effort extends those properties across targets and keeps domain
operations authored. Source:
[ADR 0019](../../adrs/0019-orchestration-layer-command-plans-over-node-graphs.md) and
`cli/agentworks/orchestration/README.md`.

### Stop completion has a separate owner-thread boundary

The existing native teardown future contains remote work; its caller persists the receipt/CAS and
notifies the runtime invocation. A remote future finishing therefore cannot release a stop target's
set. Keep coordinator-owned per-target sets through acknowledgement, with remote-only workers. The
current native set implementation removes a released set from the context by object identity,
allowing independently held sets to leave in completion order on their owner thread. Sources:
`cli/agentworks/sessions/manager/_teardown.py:529-669` and
`cli/agentworks/native_locks/_sets.py:126-154`, baseline `716a3ec99`.

An independent private reviewer exercised actual Linux native locks at design pin `bf41f765a`:
entered A then B, released A first, observed A free, B still busy and unrelated C free; the prompt
guard retained only B and cleared after its release. This is a narrow API viability check, not
batch-CLI, Windows or backend acceptance. The implementation must cover both completion orders.

### Provider completion is not universally bounded

Current Azure activation waits on `begin_start(...).result()` without a timeout. Separately,
`wall_bound.call_within` can return a timeout while its daemon call continues. Do not claim a
universal deadline or equate draining such a wrapper with completion of its underlying consumer.
Only concrete reachable calls in this effort justify cancellation changes; provisioning root-channel
hooks without a batch consumer are out of scope. Sources:
`cli/agentworks/plugins/azure/platform.py:689-699` and
`cli/agentworks/capabilities/vm_platform/wall_bound.py:54-92`, baseline `716a3ec99`.

The concrete ordinary-activation inventory at that same base distinguishes these paths:

| Provider | Reachable wait ownership                                                                                                                                                                              |
| -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| AWS      | Raw cached SDK start/waiter/status calls are synchronous; no command cancellation token or explicit total deadline.                                                                                   |
| Azure    | Raw SDK activation/poller/status calls are synchronous; no explicit total deadline on the start poller.                                                                                               |
| GCP      | Start/resume reaches a 300-second `call_within(operation.result, ...)` wait that can leave its daemon and authenticated SDK operation running. Status has an SDK timeout, not a universal wall bound. |
| Proxmox  | Synchronous HTTP/task polling; socket timeouts and between-request task budgets are not total response bounds.                                                                                        |
| Lima     | Status has a 10-second subprocess timeout; start has no Agentworks timeout. The local client is owned/reaped, but killing SSH does not prove remote completion.                                       |
| WSL2     | Synchronous start/status and an explicitly owned keeper hold, with subprocess/acknowledgement bounds and cleanup; no detached provider SDK call.                                                      |

Sources: `plugins/aws/platform.py:603-670`, `plugins/azure/platform.py:689-696,855-865`,
`plugins/gcp/platform.py:705-762`, `plugins/gcp/errors.py:203-215`,
`plugins/proxmox/platform.py:486-529`, `plugins/proxmox/api.py:174-209,333-351`,
`capabilities/vm_platform/lima.py:718-727,790-797`, and
`capabilities/vm_platform/wsl2.py:484-634,1047-1053,1128-1133`, all relative to `cli/agentworks/` at
the baseline. These are source observations, not backend measurements.

The GCP daemon captures its bound SDK operation and a copied context, not an explicit Resolver or
RunContext; clearing delivery dictionaries does not revoke its retained SDK credentials. This is a
reachable R7 disposition question, not evidence that new batch worker ownership is solved.
Infrastructure preparation remains on the coordinator. `_await_tailnet` uses `VMAccess` and
reachability waiting, not public-SSH/root-script routes, so those routes do not justify adding root
channel cancellation here (`vms/manager/tailscale.py:88-105`).

The operator subsequently included the power ownership correction and accepted caller-owned waiting
with a nominal polling timeout. [The power-wait LLD](provider-power-wait-lld.md) records that
response; the source inventory is not a permanent exception to R7.

### Revalidation after native-lock simplification

At main `782cdd79d` (0.20.2), `agent_reinit_request(db, agent)` and `session_request(db, session)`
retain their interfaces and full ancestor mode closure. Reinit now holds the account exclusive and
recorded workspaces shared; session lifecycle holds its session exclusive with workspace/account/VM
ancestors shared. Distinct accounts may therefore share a workspace without conflicting, while
reinit conflicts with a session using its account.

The final request/identity rechecks and owner-thread release rules remain. Removed grant kinds and
guest path walking must not return in the scheduler. Path requests use normalized spelled paths, not
physical alias identity; holder PID records remain advisory. Reinit's current `join_workspace_group`
preserves covered-workspace creation versus uncovered join-only semantics. Sources:
`agents/locks.py:60-63`, `native_locks/rows.py:48-88`, `native_locks/_entities.py:170-199`,
`recheck.py:51-61`, `agents/manager/lifecycle.py:869-919`, and `agents/grants.py:389-413`, relative
to `cli/agentworks/` at that pin. This is source revalidation, not renewed Linux/Windows behavioral
acceptance.

## Refuted or do not rely on

- A frozen prepared dataclass is not immutable transitively: current session preparations contain
  database and mutable node references.
- `Future.cancel()` does not interrupt a running SSH request.
- Independent native targets do not imply that a shared Python object is safe.
- A concurrency limit is not a measured bound on simultaneous SSH handshakes.
- Existing operation logs are not phase-latency measurements: they record request completion
  timestamps, not monotonic start and elapsed duration.
- The ordinary session batch already collects a workload-secret union. Describe that as existing
  behavior, not a newly implemented feature.

## Open measurements

- The source inventory supplies no live batch timings. The operator accepted implementation first
  with a preserved exact base artifact, followed by basic base/candidate comparison through the
  normal independent handoff before final default selection/readiness (Agention thread 3, message
  23, 2026-11-30).
- End-to-end serial versus parallel reinit and launch latency on real backends.
- Actual maximum simultaneous SSH handshakes and guest account/file-lock wait.
- Cancellation and cleanup latency on Windows and remote Lima.
- Final default job bound, after the measured comparison.

## Sources

| Source                                     | Quality                         | Angle                                         |
| ------------------------------------------ | ------------------------------- | --------------------------------------------- |
| Python 3.12 reference                      | Primary contract                | Executor, context and SQLite semantics        |
| Native lock implementation at the baseline | Primary implementation          | Conflict and authority boundaries             |
| ADR 0019 and orchestration guide           | Accepted project architecture   | Command composition and scoped secrets        |
| #992 proposal                              | Operator-selected problem input | Operator workflows and desired batch behavior |
