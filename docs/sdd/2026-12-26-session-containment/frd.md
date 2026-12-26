# Session containment

Draft requirements for review, 2026-12-26. This effort carries the live comparison, its results, the
design choice and eventual implementation. The operator owns the requirements. The effort lead
maintains the response. The [plan](plan.md) records progress.

**Tester:** start with the [experiment brief](spike.md) and return the [results record](results.md).
No live results have been assumed.

## Outcome

An operator stops one agent session. All of its local workload processes must stop, including
detached children, while another session under the same agent keeps working. An operator must be
able to distinguish confirmed cleanup from an interrupted attempt. Losing a workstation connection
should neither end a healthy run nor leave the VM dependent on that connection for cleanup.

## Proposed contract

1. **Identify the run.** A logical session survives restarts. Every launch has a unique run identity
   assigned before dispatch. Resolve ambiguous launch outcomes against that identity. Never adopt a
   replacement by name, PID or socket alone.
2. **Establish ownership before execution.** Cover the dedicated tmux server, workload panes, run
   helpers and descendants before any agent-controlled startup. Specify ownership of agent companion
   shells. Preserve agent accounts, grants, attach and ordinary console behavior unless the operator
   approves a documented compatibility change. External attach clients and the management path have
   independent lifetimes.
3. **Separate health from membership.** A helper cannot mask launch failure. Detach, transport loss
   and optional observer failure leave a healthy workload usable. Preserve normal multi-pane
   operation. When the last workload pane exits or the run owner dies, the VM must clean up the
   remaining processes independently. Do not restart a finished assignment as a side effect.
4. **Verify termination.** Stop, restart, delete, rollback and cascading cleanup target the same
   run. Close admission, allow bounded graceful exit, enforce termination and verify emptiness. Loss
   of evidence means unknown. Retain a recovery handle and block replacement while cleanup remains
   unresolved. Preserve [stored intent](../../guides/desired-runtime-state.md) across exit. Never
   signal a sibling or a newer run.
5. **State the protection provided.** The goal includes processes started by untrusted workloads.
   Require trusted management of membership and termination. Prevent unauthorized reassignment and
   relaunch. A successful experiment on cooperative fixtures demonstrates only lifecycle mechanics.
   Require a separate design and assurance review of the shared-user boundary before claiming the
   stronger property. Escalate any reduction in scope to the operator.
6. **Resolve identity and migrate honestly.** Trusted VM code must be able to associate a live
   process with its session and run or report unknown. Preserve management of legacy sessions
   without labeling them protected. Diagnose unsupported guests before launch. Assess Bookworm,
   Trixie and WSL2 prerequisites and upgrade impact before choosing coverage.

This effort owns the proposed run membership and verified-stop contract. Coordinate identity with
Next Steps before implementation. Treat verified shutdown as the first slice of the
[containment follow-up](../2026-08-04-next-steps/target-state.md). Preserve resource limits
(including disk usage), protection profiles and the installed agw-atc program on this effort's
planning ledger. The spike does not require them. Confirm phasing before implementation.
Administrator workloads, a general permissions service, prompt delivery, observability backends,
remote jobs and reversal of prior file changes are outside this change.

## Operator direction

Agention thread #584.22, 2026-12-26:

> I do think being able to reliably shut down everything stemming from a session (e.g. processes
> forked by malicious software) would be a huge bit of value.

Agention thread #584.31, 2026-12-26:

> Ok. Let's have the tester do this.
>
> Please create a new SDD on a new branch to carry this work. Your spike instructions should then be
> in the spec dir. Once all that is ready, I'll have the tester execute the spike. Please be sure
> all the information you need is in there.
>
> And please expect that this SDD will carry the spike results and the eventual implementation.

The operator dispatches the tester. This direction establishes the effort. The proposed contract and
implementation choice remain open for review.
