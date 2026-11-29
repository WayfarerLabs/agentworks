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
