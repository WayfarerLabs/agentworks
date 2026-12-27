# Session containment architecture proposal

## Boundaries

A CLI or future server selects a session and records a fresh launch identity. The existing execution
transport delivers requests to the VM. A trusted guest component establishes one lifetime boundary
for the run before launching agent work. The dedicated tmux server and its workload tree live inside
it. Requests to inspect or stop it arrive independently. A second session under the same UID has its
own boundary. The guest must resolve an existing identity after an interrupted request before
accepting a replacement.

Keep [agw-launch and agw-atc distinct](../2026-10-20-transport-take2/hla.md). If an installed
component is required, coordinate its packaging and version checks with the planned agw-atc work.
Ordinary transport requests stay independent. Launch handover still needs the correct user, working
directory, environment and terminal. Do not put secrets in unit properties or diagnostic output. The
[detached request API](../../../cli/agentworks/execution/README.md) is precedent for reconciliation
by preallocated ID. Its elevated logged payload contract does not match an interactive agent
session.

## Candidate decision, 2026-12-27

Design around **one transient system service per run**. The service tracks a foreground owner that
checks startup readiness and follows the workload through the last workload pane. Losing that owner
must trigger local cleanup. Losing an optional observer or detaching the console must leave the run
alone. Keep the owner independent of transcript collection, telemetry and any input relay.

The [paired comparison](results.md#formal-case-matrix) narrows the
[prior-art question](prior-art-research.md) for one Remote Lima Trixie guest. The service passed
nine of nine cases and the scope five. Both preserved the sibling in all cases, supported real PTY
reattachment and handled exact stop, including forced termination after grace. The deciding cases
required **no second request**. Startup failure with status 42, ordinary last-pane exit, offline
owner loss and offline tmux loss all left survivors in the scope. Explicit stops cleared them.
Reopen the scope option only with a reason to pay for a trusted guest watcher and a retest of those
four cases. See the [observations](results.md#observations-behind-the-recommendation).

## Integration points

- [Session creation](../../../cli/agentworks/sessions/manager/_create_roll.py) and
  [subsequent launches](../../../cli/agentworks/sessions/manager/_execute.py) share
  [tmux startup](../../../cli/agentworks/sessions/tmux.py). Preserve the launch pane check, startup
  diagnostics and recovery when acknowledgment is lost.
- [Runtime coordination](../../../cli/agentworks/runtime_state/_service.py) retains selection and
  revalidation. Bind stop to the selected execution. Unknown teardown blocks replacement.
- Expose workload health, group occupancy and cleanup evidence separately. A dashboard, SSH
  connection or optional observer cannot be the sole lifetime authority.

## What the evidence leaves open

The [requirements](frd.md#proposed-contract) remain proposals. The experiment establishes a
candidate for lifecycle design, with these limits.

- **1 and 4, identity and stop.** Persist the reservation before dispatch. Require trusted lookup by
  VM and run, matching boot and invocation evidence before acting. A missing unit alone cannot prove
  cleanup. Specify admission closure, racing starts, retry semantics, durable receipts and reboot
  reconciliation. Keep unknown outcomes recoverable and block replacement.
- **2 and 3, ownership and health.** Cooperative fixtures exercised a second pane, detached child
  and optional helper. Define workload panes, companion shells, early exit and readiness for real
  harnesses. Verify ownership before any agent-controlled startup through each launch path.
- **5 and 6, protection and migration.** Sibling survival under one UID shows targeting in the
  fixture. It says nothing about resistance to an untrusted peer. Resolve trusted caller identity,
  membership enforcement and the shared-user boundary separately. Review legacy operation, guest
  capabilities and upgrades across supported platforms before claiming coverage.

## Relationship to client/server

Proceed with guest lifecycle design independently of the management server. In the
[lost-reply cases](results.md#observations-behind-the-recommendation), the original CLI and SSH
child were gone. Fresh clients used persisted VM selection, the preallocated run ID and guest
evidence to look up and stop the original invocation. Neither needed a live controller stream or
watcher. Each case had one reservation and one observed invocation. No start was retried. Guest
records lived in `/run` on the same boot. This passes the prototype portability test only.

Keep one controller writer for desired state, run selection and the last verified outcome. Move that
responsibility to the server at cutover. Share typed reserve, launch, inspect and conditional stop
operations across clients. Revalidate the selected run before mutation so a stale request cannot
stop its successor. Keep presentation and polling outside these operations. The guest owns
membership, local cleanup through partitions and evidence of termination. Repeat the disconnect test
through the implemented CLI and cover retries, replacement races and reboot separately.

Record what would change when the server becomes the writer. Moving call sites, presentation and
scheduling is acceptable. If the design requires a temporary CLI daemon, a second authority for run
identity, a disposable persistence schema or rewriting the guest protocol at cutover, pause that
slice and coordinate the shared contract with the server effort first. Do not build two independent
writers or a generic job queue in this effort.
