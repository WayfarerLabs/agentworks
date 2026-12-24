# Parallel batches: transition

## Starting state, 2026-11-29

Initial inventory `716a3ec99`, revalidated after native-lock simplification at main `782cdd79d`
(0.20.2):

- Agent reinit accepts one name, plus `--update-template` and `--spec`.
- Session start/stop/restart accept one name or an existing filtered `--all`.
- Session batches share a secret boundary and VM-family lock lifetime. Launches are serial;
  dedicated bulk teardown already overlaps up to eight native tasks.
- Current prepared session objects retain mutable graph/database references.
- Native locks, their #993 simplification and DB write-transaction/Windows-path corrections are on
  main. Current requests no longer include grant entities or guest path walking.

## Target command shape

```sh
agw agent reinit first second third
agw agent reinit --all --vm build-vm --inherits-from-template shared-mixin
agw agent reinit --all --template tool-agent --jobs 1 --yes
agw session start build review
agw session restart --all --vm build-vm --jobs 4 --yes
agw session stop build review --jobs 2 --yes
```

Single-name invocations retain their existing confirmation and modifier behavior. The new bulk agent
template filter is distinct from `--update-template`. Multi-name/`--all` forms receive a whole-batch
confirmation and final target summary. No old command or capability contract is renamed or removed,
so this effort needs no temporary compatibility alias or removal-release deadline.

## Transition mechanics

1. Extend explicit session lifecycle orchestration, prioritizing start/restart, and add only the
   shared helpers those complete commands use. Keep family reconciliation callers on their existing
   contract unless the new implementation is proven equivalent for them too. Ship matching
   docs/completions in that same coherent change.
2. Extract agent reinit preparation/execution behind the existing public wrapper, preserving all
   existing single-target regressions.
3. Add the complete agent batch surface using the shared contracts, with matching docs/completions.
4. Remove replaced serial batch branches and unused transitional adapters once the session surface
   uses the new path. Do not keep two competing batch APIs.
5. Promote the surviving execution/secret/output contracts into permanent docs and run final
   acceptance. Leave this SDD unlocked under the operator's 2026-11-30 direction so followup issues
   can receive tweaks; do not add a lock automatically with the implementation PR or its merge.

## Data and state

The session slice requires no schema migration or new durable runtime identity. Its existing row
UUIDs, desired intent, run IDs, native process fingerprints and declaration layers remain
authoritative.

The operator's 2026-11-30 agent-incarnation ruling adds a persisted agent identity, following the
existing VM/session pattern while keeping the name as primary key. The agent slice includes a real
schema migration and the corresponding creation, rename/restore and prepared-operation fences; it
does not silently retain the earlier named-slot replacement contract. Migration remains at the
canonical safe-open boundary, never inside a worker. The detailed identity response and its
validation matrix must converge before implementation.

No persisted job or queued secret value is introduced. Preparation snapshots remain
invocation-local. Each target still uses conditional writes and repair semantics; the batch is not a
database transaction across targets.

If a failure occurs after accepted target intent, retain it and its supported restore/retry
diagnostic. Do not roll back successful independent targets or discard a runtime whose absence is
unproved.

## Example: shared mixin rollout

The operator changes one declared mixin, then selects all agents inheriting it. The request
validates and displays a fixed list. Its shared credential resolves once. Two independent agents
begin together under their own sets; a third with an external conflicting holder reports blocked.
Completing either agent releases its set while remaining work continues. The final summary is
non-successful because of the blocked target, with successful peers left applied. Re-running the
desired selection is supported idempotent repair, not an automatic retry of an uncertain individual
operation.

If the shared credential fails to resolve, none of the agent branches starts. Once dispatch begins,
every branch is attempted regardless of a peer's failure; a queued branch is not abandoned based on
which active branch happened to finish first. The final ordered summary aggregates their outcomes.

## Risks and safeguards

- A changed declaration while secrets are collected must refuse that target's recheck, not widen its
  secret view or selected set.
- Shared live nodes or DB facades must not cross worker ownership boundaries.
- Reinit retains `join_workspace_group` semantics for newly observed grants: do not recreate a group
  outside the held workspace snapshot. Membership drift retains its existing repair contract.
- New cancellation must preserve existing uncertainty and completion receipts.
- Native requests retain normalized spelled-path semantics, not physical alias equivalence. Consume
  the merged public builders and full mode closure; do not restore removed kinds or guest walks in a
  second scheduler model.
- Full Windows and actual backend acceptance remain required, not inferred from Linux thread tests
  or a matching version string.
