# Session status internals

Agentworks derives session status live. The database does not cache a running/stopped flag. Each
current session row instead carries the dedicated tmux socket path, server PID, VM boot ID, and
Linux process start time captured when the server is created.

The persisted PID has three meanings:

- `NULL`: runtime identity evidence is incomplete. A reachable exact session is `RUNNING` only after
  its native launch metadata matches the recorded session and run identities. Otherwise it remains
  `UNKNOWN`. A confirmed different VM boot proves that the earlier runtime cannot survive.
- `-1` (`PID_STOPPED`): supporting evidence for stopped after the exact session and its dedicated
  server are authoritatively absent. It never overrides a resurrected live runtime.
- A positive PID paired with a boot ID and process start time: the last observed tmux server
  identity. The start time prevents PID reuse from matching an older server.

Status checking asks the stored dedicated server for the exact canonical session name. For a row
with a recorded positive PID, success is `RUNNING`. If that session is absent but the server still
responds, the status is `RESIDUAL`: managed windows or panes remain but the canonical session cannot
be attached. If the server does not respond, a changed VM boot ID or a provably absent fingerprint
is `STOPPED`; a live matching fingerprint with an unreachable socket is `BROKEN`. A request that
does not complete, or an indeterminate identity, is `UNKNOWN`, never evidence that the session
stopped. A stopped row with a present unrecorded server is also `UNKNOWN`: a socket path locates a
server but does not establish ownership.

Inspection is read-only. Existing positive-PID rows retain their ordinary presence checks without
eager identity repair. Batched checks combine the normal probes into one remote request per
reachable VM. That request probes the VM's sessions side by side and bounds each tmux client with a
2-second timeout, and a session check that times out skips the server check, so a stuck tmux server
leaves only its own session `UNKNOWN` and delays no other. A pending launch with no recorded PID
requires additional bounded reads to verify its native attempt identity and stable process
fingerprint. These reads do not adopt the runtime or repair its row. Incomplete or indeterminate
evidence stays `UNKNOWN`. Every read runs on the VM admin's access as one request, sent once, with a
10-second deadline; the batched request adds 6 seconds, the most one session's clients can take,
however many sessions it checks. Both take the operator's network-latency allowance on top
(`AGW_MAX_NETWORK_LATENCY_SECONDS`, 0 unless set). A legacy row on the shared server is always an
admin session, so its read runs on that same access. Every read reaches a session's dedicated server
only as the account that owns it (below). A listing that cannot read a VM shows its sessions as
`UNKNOWN` and warns once with the reason.

The listings, `session describe` and the reads that prepare a start or restart write no operation
log. A command that reads status inside its own operation (`session attach`, `logs`, `delete`,
`stop`, and a start's or restart's checks once it begins) writes those reads to that operation's
log.

Plain `agw session list` is local inventory and does not run these probes. Add `--status` to request
them; the table adds `STATUS`, reports progress before SSH begins, and appends compact uptime to a
running status when the session has a known start time. A running session without one remains
`running`. `agw session describe NAME` always performs one non-activating observation before
rendering its configured facts. A stopped or unreachable VM remains stopped and yields `UNKNOWN`
rather than being started for inspection.

A launch records the current boot after socket checks, immediately before dispatching the
spawn-capable command. A failed checkpoint prevents dispatch; a lost acknowledgement afterward
preserves an uncertain outcome. Both admin and agent launches retain their dedicated socket address.
A lifecycle command may recover an incomplete fingerprint only when native metadata matches the
existing session and run identities and the process fingerprint remains stable. Complete recorded
fingerprints retain their authority without requiring that metadata. A row missing its process start
time cannot gain destructive authority merely by observing a live PID on the same boot.
Indeterminate or mismatched live identity fails closed without adopting or killing the server.

During teardown, completing an incomplete fingerprint writes only if the original session, run,
socket, and runtime fields still match. Preparation then rereads that identity and captures the
native fingerprint afresh before destruction. A concurrent replacement cannot be adopted or
overwritten by that upgrade.

Mutating PID repair likewise copies the original session, run, and nullable runtime fields before
native observations. Learning a boot, recovering a fingerprint, and recording absence use
conditional writes with the existing runtime-shape validation. A changed or removed row produces a
conflict without overwriting it or announcing successful repair. Batch preparation stops on that
conflict before status or teardown proceeds. A failed repair database write also stops preparation
and preserves its original driver error; ordinary unrecoverable or unreachable repairs retain their
existing refusal behavior. This is a persistence fence, not whole-command serialization: another
command can still change a row after a successful repair and before the next refetch or phase.

A provably absent runtime can be recorded as stopped. Older failed admin rows with no socket address
can recover after exact-session absence, dedicated-server absence and evidence that the old runtime
cannot survive; unrelated sessions on the default server do not prevent that repair. Recovery uses
the ordinary per-session lifecycle commands and does not require deleting a workspace.

Keep manually created tmux servers on separate sockets. A native server created at a managed socket
between the last startup check and dispatch can still race initial creation. These checks do not
isolate processes running as the same Linux user.

`session start` can finish an interrupted startup on the existing runtime after recovering its
identity. It completes access sharing, checks the recorded launch pane and releases startup
protection; it does not create a second workload. Native launch-pane metadata identifies that pane
even when the workload opens another window. Completing startup on an older runtime without that
metadata requires exactly one unambiguous pane in its named session. Healthy older runtimes retain
ordinary no-op start and active-pane log capture. Malformed metadata is refused; the legacy log
fallback does not establish identity or authorize recovery mutations.

Named `session start` and `session restart` accept `--spec` to replace the complete stored instance
spec before launching. Omission retains the current spec; an explicit `{}` clears all instance
overrides. The selected template still supplies inherited defaults. This option is refused with
`--all` or multiple names. Inspect `agw session describe NAME --output json` before replacing the
spec, and include any existing instance fields you want to keep. A valid replacement is retained as
desired state if subsequent launch work fails; invalid input or cancelled restart confirmation
preserves the prior spec. Changing a running session's spec through `start` does not itself replace
its runtime; use `restart` when the running workload must use the replacement immediately.

A tmux client carries out requests from the server it connects to with the client's own rights, so
every tmux client Agentworks starts runs as the account that owns the server. One rule, applied to a
session's stored socket path, names that account. A socket directly inside the VM admin's directory
under `/run/agentworks/admin-tmux-sockets` is the admin's own, and the admin's connection uses it
unchanged. A socket directly inside `/run/agentworks/agent-tmux-sockets/<user>` belongs to `<user>`,
which must be a Linux account name other than `root` and the admin; that directory is the agent's
alone (mode `0700`), so no other account can connect to a server inside it. Clients started from the
VM admin's connection switch to that account first, with `sudo` and `runuser`, starting in `/`:
status probes, identity repair and observation, the startup-protection check, teardown from
`session stop --all` and from agent or workspace deletion, `session logs`, `session attach`, named
console windows and stale-socket cleanup. Startup, startup recovery, and the teardown inside
`session stop`, `session delete` and `session restart` already connect as the agent. Status,
describe, logs, attach and lifecycle commands also require the owner to be the session's own agent
or VM admin, and the socket's name to be the one Agentworks gives it. Any other path is observed as
`UNKNOWN`, never probed, and refused by lifecycle operations, logs and attach. Before each switch,
root checks the socket itself: one that is a link, is not a socket, or belongs to another account is
never read and shows as `UNKNOWN`, and `session attach` refuses it with a one-line reason. The
batched status request reads the boot ID and process presence as root, which runs no tmux client. A
legacy row without a socket path needs no switch: its session lives on the connecting account's own
default tmux server, into which an agent cannot plant a server.

Agentworks no longer generates workspace tmuxinator projects. `agw vm reinit` removes the projects
and admin discovery links earlier releases left (see
[Retired workspace tmuxinator projects](idempotency.md#retired-workspace-tmuxinator-projects)).
Until it does, do not start one by hand: starting one runs plain tmux clients as the VM admin,
including against agent sessions' servers. Named consoles are the supported way to view several
sessions together.

Interactive clients, `session attach` and the attach in a named console window, run as the agent on
a pseudo-terminal of their own (`runuser --pty`) rather than on the admin's terminal, where the
agent's other processes could reach them.

If no process identity can be recovered and the same VM boot is still running, preserve the row and
inspect the guest. `--force` cannot turn missing identity into evidence of absence. A mutating
repair attempt can record the observed boot for an older row that lacks one. An actual VM reboot
followed by a lifecycle retry can then establish absence from the changed boot. Rebooting interrupts
every workload on the VM and requires the operator's approval; when that impact is unsuitable, leave
the row intact and investigate the runtime instead. Deleting the whole VM is not required for this
recovery.

Reachable dedicated runtimes stop with tmux `kill-server`, which removes the canonical session and
any operator-added sessions, windows, or panes on that dedicated server. Older shared-server rows
use an exact-name `kill-session` and verify that exact session is absent. Agentworks never signals a
stored numeric PID.

An off parent makes a session currently inactive. Agentworks retains its last known PID, boot ID,
process start time and socket because suspended guest memory can survive. An off-parent stop records
stopped intent and returns without guest access or a runtime-field write. After the parent is
reachable, reconciliation can verify the retained identity and stop that original runtime if it
survived; a changed boot follows the ordinary safe absence/recovery path. Retained evidence does not
imply that a session is currently running or that process death was verified while the guest was
unreachable.

`session start`, `session stop`, and `session restart` accept multiple space-separated names or
`--all`, not both. Multiple names, `--all`, or an explicit positive `--jobs N` use one batch
confirmation and one bounded execution budget. One name without `--jobs` retains ordinary behavior;
`--yes` alone does not change that mode. Filters require `--all`. Use `--jobs 1` for serial batch
execution and `--yes` to approve the selected set without a TTY prompt. See the
[session command reference](../../cli/command-reference.md#sessions) for selection and launch
policy.

Batch stop retains each target's independent native authority through teardown and persistence.
Complete-fingerprint dedicated runtimes can overlap when their native requests do not conflict;
legacy shared-server work remains ordered and exact-session only. Named selections retain the
session owner's access route; `--all` retains the VM admin route. Remote workers receive immutable
teardown authority and perform identity validation, tmux teardown, absence proof, and exact socket
cleanup. The invoking thread owns database reconciliation, persists verified results, and
acknowledges completion before releasing that target's authority. Each target has its own operation
log. `--jobs` bounds the whole invocation without another nested teardown pool.

Before submission, an actionable unknown runtime refuses the entire destructive batch. Stopped
intent accepted by the command remains recorded for retry. Safe PID repair and fresh observation
precede that decision after shared workload preparation; a failed repair write prevents status or
teardown from continuing with stale identity. Ordinary one-name stop remains synchronous, and an off
parent is never activated solely to stop its children.

Named and batch teardown share the same remote protocol for complete-fingerprint runtimes. Every
teardown stopped-state update, including incomplete-runtime recovery, stopped-row socket cleanup,
and legacy exact-session teardown, compares the original session, run, and nullable runtime fields
copied before remote observations. A changed identity causes a conflict instead of overwriting the
newer state. Recording incomplete or absent identity for persistence does not authorize native
cleanup or make a row eligible for parallel teardown.

Common setup failure aborts before target dispatch. Once dispatch begins, a failed or externally
blocked target does not cancel its peers: every selected branch is attempted. Target-labelled
progress and an ordered final summary report each outcome and its actual log path, or why no log
exists. A non-successful target makes the batch nonzero.

An interrupt stops new dispatch and requests cooperative cancellation of active work. Agentworks
drains submitted work and persists verified results before releasing resources and exiting as
interrupted. Killing a local SSH client does not prove that a delivered remote mutation did not
happen; uncertain effects retain their normal recovery evidence. Completed successes and known
native, persistence, and completion-recording failures remain truthful when a sibling is
interrupted.

`--force` is intentionally narrow. It permits stale dedicated-socket cleanup only after the stored
boot/PID/start-time fingerprint proves the old server process is absent. It does not turn a request
that did not complete, missing identity, PID reuse, or a matching live process into cleanup
authority.

The implementation is split between `cli/agentworks/sessions/manager/_status.py` (status
derivation), `cli/agentworks/sessions/manager/_pids.py` (repair),
`cli/agentworks/sessions/manager/_lifecycle.py` (command policy),
`cli/agentworks/sessions/manager/_teardown.py` (dedicated teardown and batch coordination), and
`cli/agentworks/sessions/tmux.py` (exact tmux operations and fingerprint capture). The central
regression suites are `cli/tests/test_session_liveness.py`,
`cli/tests/sessions/test_singular_batch_orchestrated.py`, and the focused batch teardown tests.
