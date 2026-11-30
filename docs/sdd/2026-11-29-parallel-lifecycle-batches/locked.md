# Parallel lifecycle batches: closeout

Date: 2026-11-30. Owner: the operator-directed `agw-ns-onboard-disco` effort lead.

Implementation and required acceptance are complete for #778 plus #992: multi-name and filtered
bounded session start/stop/restart and agent reinit, shared interaction and scoped secrets,
independent native authority, owned cancellation/drain and truthful per-target results. The agent
slice includes canonical durable incarnation identity, guarded migration41 and
prepared-operation/access fences; the session slice includes the accepted caller-owned GCP
power-wait correction. No internal capability-version bump, new daemon/job queue or generic plan
interpreter is introduced.

The [final audit](acceptance-audit.md) maps R1-R8 and dated rulings to implementation, actual
evidence, failures/limits and permanent documentation. Common setup aborts; admitted branches
attempt all. Superseded partial-secret-success and stop-on-error proposals are not shipped and no
operator-owned requirement is rewritten here.

Independent reports recommend MERGE_AS_IS for session `441215a2d` and agent `e97bc255a` on their
stated bases. Actual Linux/remote-Lima and Windows/Proxmox8.4 installed CLI/native-lock observations
include same-VM overlap, real account contention and unrelated progress. Exact artifacts, hosted
gates and fresh independent full-unit results are recorded in the audit. Timings are basic matched
samples, not general performance guarantees; unselected platform/harness cells and cancellation's
remote-effect uncertainty remain explicit. Prior failed/interrupted/fixture attempts are not erased
by later successful evidence.

Permanent command/guide, domain README, identity, secret/execution and GCP documentation ship with
their code; no lasting contract relies on this SDD. #936 remains a separate investigation and #777
named-stop optimization follows batching landing. This effort does not add security containment or
claim arbitrary detached guest work is stopped.

This lockfile rides the final agent implementation PR1002, after session PR1001 in bottom-up order.
Final documentation review/gates and ready delivery remain ordinary PR obligations; the recorded
recommendations do not authorize a merge. Published agent feedback/validation allowance used at
closeout: two of three cycles, no product-code fixes in those rounds. The lock takes effect only
when merged to main.
