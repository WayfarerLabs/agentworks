# Tester brief for session containment

## Assignment and handoff

The operator will dispatch a tester on the Agentworks test root. Read this branch's
[requirements](frd.md), [comparison](hla.md) and [results form](results.md). Pin the exact
operator-designated revision of `feat/session-containment` from WayfarerLabs/agentworks. The code
baseline is `a35e3ad7e`. Record any CLI checkout difference. Run the experiment only. Return a
filled copy of the results form and sanitized reproduction material to the operator for the effort
lead. The lead integrates evidence in this directory. No PR, production edits or merge are part of
the test.

Decide whether either candidate gives independent, verifiable cleanup of one agent run on owner loss
while a sibling under the same user remains usable. Report negative results. This is a guest
prototype using the actual Agentworks transport. The new lifecycle is not in the CLI.

## Budget and preflight

- Prefer Sol. Follow the local `agw-test-env` and `integration-testing` skills and the test root's
  inventory. Check shared capacity before provisioning. Use one authorized disposable remote Lima
  Trixie guest, micro size (1 CPU, 1 GiB RAM, 10 GiB disk), sequential pairs of fixtures, no cloud
  fallback. No paid harnesses, credentials in fixtures or real user data. Use benign synthetic
  processes. No changes to host units, persistent policies or boot settings.
- Confirm operator authority for the target, scratch resources and cleanup. Resolve site and
  template from the test inventory. Use a unique short prefix such as `sc-<suffix>`. Check for
  collisions at every layer. Capture baseline VM, provider, network and workspace file inventories.
  Run `agw-state save <tag>` before mutation. Do not restore over shared work.
- Confirm syntax against the installed CLI. Example controller commands follow. Use a new guest
  unless the operator designates an existing disposable one. Never delete a borrowed guest.

```sh
agw vm create "$vm" --site "$site" --template "$template"
agw vm describe "$vm"
agw vm exec "$vm" -- cat /etc/os-release
agw vm exec "$vm" -- cat /proc/1/comm
agw vm exec "$vm" -- stat -fc %T /sys/fs/cgroup
agw vm exec "$vm" -- systemctl --version
```

Verify VM identity before privileged actions. Require systemd as PID 1, cgroup v2, working system
manager access from the guest administrator, Python 3, tmux and a disposable unprivileged test
account. Record kernel, OS, systemd, tmux and CLI versions and boot identity. Stop and report a
missing prerequisite or unexpected target. Never run unit commands on the controller. Use
`agw vm scp` for temporary fixture files and `agw vm exec` for guest operations. Retain a sanitized
copy of the exact fixture and invocation for reproduction.

## Build the temporary fixture inside the guest

The tester may author short scratch scripts for this purpose. These are the required behaviors. Use
a guest-admin-owned executable directory with no agent-writable parents. Use a per-run private
directory for the workload's socket and fixtures. Keep trusted measurement output separate. No real
configuration or personal tmux sockets.

1. Allocate fresh A and B run IDs per case under the same disposable UID. Start both inside separate
   system units before creating any tmux servers. Use the same executable, environment, working
   directory, timeouts and fixture tree for both candidates. Keep external measurements and attach
   clients outside both units. Log the effective UID and group of each fixture.
2. Run a foreground owner that starts a dedicated `tmux -f /dev/null -S SOCKET` server with a
   detached session. The owner stays alive until the final workload pane exits, reports startup
   failure if the initial reader exits before readiness and propagates the controlled fixture
   status. Have the pane wrapper record the reader exit status in a private per-run file before
   exiting. Bound the owner's wait for that record. Startup failure overrides the ordinary last-pane
   rule. Do not make the short-lived tmux creation client the service main process. The owner must
   not perform its own descendant cleanup in the comparison.
3. In the first pane run a synthetic line reader that responds to a fresh challenge with the run ID,
   PID and challenge. Start a benign detached child that stays alive after pane exit. Give the child
   a separate POSIX session and closed or redirected terminal descriptors. Confirm it still responds
   after the first pane exits while the second remains open. Add a second independently closable
   pane and an optional helper. Record process start times, PIDs, session and unit identities for
   all roles, including the tmux server. Verify the real cgroup path of every role before
   proceeding. A misplaced role is a failed setup.
4. From outside the tested unit, sample unit properties and recursive group population before,
   during and after the event. A guest-side sampler should run through disconnection with no open
   test PTY descriptors and must never clean up the tested group. Record its own identity and remove
   it afterwards. Use monotonic times, a 5-second graceful interval and a 15-second observation
   window per event. Record any different effective timeout and why.

## Launch candidates

Illustrative guest-side forms follow. Replace variables with unique fixture values. Use the guest
administrator's existing privilege path. Confirm options against the installed manuals. Use absolute
paths. Never pass operator-controlled secrets in argv, environment or logs.

```sh
sudo -n systemd-run --unit="$unit.service" --service-type=exec --uid="$account" \
  --property=KillMode=control-group --property=Restart=no \
  --property=TimeoutStopSec=5s --working-directory="$work" "$owner" "$run"

sudo -n systemd-run --scope --unit="$unit.scope" --property=KillMode=control-group \
  /usr/bin/setpriv --reuid="$account" --regid="$group" --init-groups "$owner" "$run"
```

Use the system manager for both. The scope invocation is synchronous. Run it via a temporary
guest-side independent launcher with redirected standard streams and no SSH descriptors. Place that
launcher outside the measured group, check its membership and record its lifetime. Drop privileges
before any workload code, start in the same directory and use a clean minimal environment including
the disposable user's HOME. Keep manager access with the administrator. If the scope requires a
different stop timeout property, verify and report the actual value. Check whether the installed
manager accepts a five-second scope stop timeout. If it does, apply and verify it. Otherwise use the
actual value plus ten seconds as the observation window for timed stop, and mark the matched-timeout
comparison unknown. Never change manager defaults. Do not silently substitute an ordinary SSH child,
user unit or per-agent group.

For the service, sample the invocation ID, main PID and main exit code and status before unloading,
supplemented by the unit journal. For the scope, capture the owner PID and start identity explicitly
and the synchronous launcher's wait status. A scope has no service main PID. Do not confuse
successful dispatch with readiness.

## Run matrix

For each candidate and case, start a fresh pair. Verify B first. Verify A before the stimulus except
for startup and lost reply. For startup, arm the sampler before dispatch and record the new unit and
membership independently of readiness. Have the reader wait at a pre-ready barrier until identified,
then exit 42. For lost reply, reserve the name first and observe creation from the independent
sampler. Verify B again after the event with a new challenge and unchanged process identity. Clean
the pair before the next case. Record the system's behavior before manually cleaning any survivors.

| Case          | Stimulus on A                                                                 | Required observation                                                         |
| ------------- | ----------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| Startup       | Reader exits with code 42 before ready                                        | No false readiness. Capture owner result and residual processes.             |
| Disconnect    | End the launch connection, reconnect and attach                               | Same run responds. Detach again without ending it.                           |
| Helper        | Stop only the optional helper                                                 | Both workloads still respond. Record any helper replacement.                 |
| Pane          | Exit first pane, then last pane normally                                      | Second pane survives the first exit. Last exit triggers independent cleanup. |
| Explicit stop | Request stop of the exact A unit                                              | B survives. Record graceful and forced phases and verified emptiness.        |
| Grace timeout | Repeat stop with a benign child that delays graceful exit beyond the deadline | Observe forced cleanup and elapsed time.                                     |
| Owner         | End only the foreground owner unexpectedly                                    | Observe cleanup with no connected controller.                                |
| Terminal      | End only the dedicated A tmux server                                          | Observe owner result and independent cleanup.                                |
| Lost reply    | Drop the start reply after dispatch                                           | Look up the original unit before any retry. Count launches.                  |

For disconnect, use an actual PTY via `agw vm shell "$vm"`. In that guest shell verify the guest
identity, then as the test user attach to the exact private socket with
`sudo -n -u "$account" tmux -S "$socket" attach-session -t "$session"`. Enter a fresh challenge and
detach with the tmux detach binding. Non-interactive exec and scripted keys alone cannot demonstrate
attachment.

For lost reply, use an independent guest launcher that records dispatch and holds the outgoing
acknowledgment at a barrier. End the requesting client after independent evidence of unit creation
and before release. Verify the barrier ordering and the single launch count. A scope launcher must
continue independently of this reply channel.

For offline cases (owner and terminal loss), arm a one-shot guest-side trigger outside both units
with an exact run and process-start guard. End the control connection before it fires. Capture the
trigger time and sampler evidence before reconnecting after the window. Do not stop the whole unit
to simulate owner death. Never signal by account, process name or unverified PID. For lost reply, do
not reissue a start. If lookup cannot settle the outcome, report unknown. Mark any unavailable case
untested with its precise reason.

## Controller independence

For each candidate let the original launch command finish or disconnect. From a fresh CLI process,
use recorded run identity and guest evidence to inspect and stop A. Record any in-memory handle,
live stream, background watcher or controller-only file needed. State what a replacement controller
could reconstruct after a lost reply. Keep guest-only prototype evidence separate from the eventual
Agentworks lookup contract.

## Verdicts and cleanup

Check `systemctl show` for the exact unit's identity, state, result and control group where
available. Inspect the recorded group's `cgroup.events` and independently recheck each tracked
process by boot, PID and start identity. A stopped run passes only with observed emptiness or
verified removal of the previously identified group, no surviving fixture processes and a fresh B
reply. A missing pane, lost transport or vanished unit name alone is insufficient. A timed-out
survivor fails the cleanup objective. Missing evidence is unknown. Do not promote an unknown to
pass. Distinguish a limitation of the fixture from a failure of the candidate.

On every exit remove only owned fixtures, units, temporary launchers, samplers, triggers, sockets
and files. Verify process and unit absence. Remove any scratch account created for the test after
its processes end. Delete only the newly provisioned guest by exact name. Compare `agw vm list`,
provider `limactl list`, network node status and workspace files against baseline. Report any
residue immediately. Retain rollback material until cleanup is verified. The invoking tester lead
independently checks cleanup. Return [results](results.md) even for a blocked run.
