# Session containment architecture under investigation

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

## Alternatives to measure

A transient system service can track a long-lived owner and clean up the group on owner exit. That
owner must reflect workload readiness and final exit. A transient scope can preserve more of the
existing launch path but may require a separate guest watcher after the owner exits. Measure both
with the [same fixtures](spike.md). Neither choice by itself establishes the untrusted-workload
guarantee.

Prefer the simplest candidate that preserves normal operations, cleans up locally on owner loss and
permits independent verification. If neither meets those conditions, record the gap and retest a
bounded change before choosing. A relay, a new daemon and a separate unit per helper are not
assumed.

## Integration points

- [Session creation](../../../cli/agentworks/sessions/manager/_create_roll.py) and
  [subsequent launches](../../../cli/agentworks/sessions/manager/_execute.py) share
  [tmux startup](../../../cli/agentworks/sessions/tmux.py). Preserve the launch pane check, startup
  diagnostics and recovery when acknowledgment is lost.
- [Runtime coordination](../../../cli/agentworks/runtime_state/_service.py) retains selection and
  revalidation. Bind stop to the selected execution. Unknown teardown blocks replacement.
- Expose workload health, group occupancy and cleanup evidence separately. A dashboard, SSH
  connection or optional observer cannot be the sole lifetime authority.

## Decision record

Pending [results](results.md). Resolve normal multi-pane exit, service versus scope, guest
authority, same-user compatibility, identity lookup, existing VM migration and capability checks
before implementation. Record alternatives rejected, observed limitations and operator rulings here.

## Relationship to client/server

Run the comparison before the management server exists. Systemd already supplies an always-on guest
manager. A central server can later coordinate clients, retain operations across disconnects and
continuously refresh observations. It cannot enforce termination during a network partition. If the
guest needs a watcher, count its installation, upgrades and failure behavior against the candidate
that needs it. A per-run service alone may suffice.

Before implementing, pass this portability test. Launch from one short-lived controller, end that
process, then use a new controller with the same persisted state to inspect and stop the same run.
Simulate a lost reply and verify lookup without launching twice. The eventual server should call the
same typed operations using the same durable session and run identities. Keep prompting, rendering
and polling schedules outside those operations. The guest owns membership, local cleanup and
evidence of termination. The controller owns desired state and records the last verified outcome. A
stale controller must never stop a replacement.

Record what would change when the server becomes the writer. Moving call sites, presentation and
scheduling is acceptable. If the design requires a temporary CLI daemon, a second authority for run
identity, a disposable persistence schema or rewriting the guest protocol at cutover, pause that
slice and coordinate the shared contract with the server effort first. Do not build two independent
writers or a generic job queue in this effort.
