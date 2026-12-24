# Native lock hierarchy: high-level architecture

Status: implemented and locked ([locked.md](./locked.md)). The [FRD](./frd.md) is accepted
(2026-11-23); the [LLD](./lock-lld.md) carries the detail. "Today" below describes the code before
this effort.

## Today

`native_mutation_guard` (`cli/agentworks/harness_setup/locking.py`) takes one exclusive,
non-blocking lock per VM: `flock(LOCK_EX | LOCK_NB)` on POSIX and a one-byte `msvcrt.locking` on
Windows, on `<db dir>/.<db name>.native-locks/<sha256(vm name)>`. A nested operation reuses its
caller's guard through `held=`. About 40 sites acquire it, among them every VM, agent, workspace,
session and console mutation and `runtime_state`'s family selection, which locks every selected VM
in name order.

Two acquisitions do most of the damage the FRD describes:

- `LiveVMNode.hold_active` (`vms/nodes.py`) takes the lock to admit every gated command, access
  commands included, then releases it before the body runs. So `vm shell`, `vm exec`, `agent shell`,
  `session attach`, `session logs` and `vm port-forward` fail while anything holds the VM.
- Every long mutation holds the whole VM: `vm reinit` and `vm create` for many minutes, a workspace
  clone or rehome for up to ten, agent create for a minute.

Some mutators take no lock on their body (agent revoke, workspace copy's source,
`vm import-host-keys`, `vm confirm-release`). Several prompts run while the lock is held (rekey's
auth key and its share pause, recover's host-key confirmation, rehome's confirmation, session
delete's confirmation, console delete's confirmation and the empty-console offer, spec restart
consent, and console attach's gate secrets).

## Shape

### Entities and their tree

Locks name entities within one VM, and every entity has a fixed set of parents:

```mermaid
graph TD
  VM[vm] --> WS[workspace/name]
  VM --> ACCT[account/name]
  VM --> CON[console/name]
  WS --> SESS[session/name]
  ACCT --> SESS
  VM --> PATH[path/directory]
  SESS --> CON
```

- **vm**: the VM itself: power, provider state, trust records, VM-wide initialization.
- **workspace** and **account**: a workspace directory with its group, and an account on the VM (an
  agent's, or the admin's). An account's lock covers the account, its home, its socket directory and
  its harness setup, whose native tool home must lie inside that home
  ([Shared state across entities](#shared-state-across-entities-r5)).
- **session**: one session, below both its workspace and its account.
- **path**: a workspace directory tree on the guest, by its normalized path, with each ancestor
  directory as its parent (see Workspace directory paths below).
- **console**: a named console. It holds sessions from anywhere on the VM, so a console operation
  locks the console and marks each member session in use.

An agent's membership in a workspace's group has no entity of its own; see Membership below.

### Two modes

An operation takes **exclusive** on each entity it changes and **shared** on every ancestor of those
entities. That is all of R2:

- Lower blocks higher: a session change holds its workspace and account shared, so a workspace
  change, which needs the workspace exclusive, is refused, and so is anything VM-wide.
- Higher blocks lower: a workspace change holds the workspace exclusive, so a session start in it,
  which needs that workspace shared, is refused.
- Unrelated subtrees proceed: two session starts in different workspaces for different agents share
  only the VM, and both hold it shared.

Because a session has two parents, exclusive on one parent does not cover it: a workspace change and
an agent change could otherwise both reach a session in that workspace for that agent. So an
operation that changes descendants it finds (workspace delete and agent delete remove sessions and
console windows) takes each of them exclusive too, and with them every ancestor it does not already
hold, shared. Workspace delete then needs the session's account shared, which a concurrent agent
delete holds exclusive, so one of the two is refused.

An access or observe command (R4) takes the **vm** shared for its admission only, as `hold_active`
does today, and runs its body (the shell, the attach, the forward) unlocked. Only a VM-wide
operation, which takes the vm exclusive, refuses it. Holding the vm shared for the body would refuse
`vm stop`, `reinit` and `delete` for as long as any shell stayed open.

Booting a stopped VM is a VM-wide change, and a held shared lock cannot be upgraded (neither `flock`
nor `LockFileEx` converts one safely). Every command keeps today's activation order (ADR 0019) and
changes only where its lock is taken:

1. **Read:** the database reads that build its lock set, including any chooser that picks the
   target.
2. **Probe:** try the whole set without waiting and release it at once, so a conflict fails before
   any later prompt or boot (R3).
3. **Confirm early:** the confirmations that today precede the gate (workspace, agent and vm
   delete).
4. **Gate:** gate secrets just in time, skipped when the VM is confirmed active; a boot, only when
   the operation needs the VM running and the provider reports it stopped, holding the vm exclusive
   for the boot alone; then the availability hold (a keepalive, not a lock) to the end.
5. **Prepare:** the preflight sweep, guest probes, boundary secrets, and the confirmations that show
   what the probes found. Nothing is locked yet.
6. **Acquire** the set, with the vm shared.
7. **Re-check** the identity, intent and state read before, refusing if any changed.
8. **Run.**

Commands built on the activation gate run steps 4 and 5 inside it, as today; the probe is a separate
call made after step 1, ahead of any early confirmation. Runtime families keep their own order
within step 4 and 5 (preflight, gate secrets just in time, provider observation and guest status,
boot) and resolve the workload boundary at step 8. A runtime family records its intent under a brief
acquisition of its own set (the vm shared, its targets exclusive) after the probe and before the
gate, then releases it, so the intent survives any later failure as it does today.

An operation needs the VM running when it opens the activation gate today; stop paths do not. So no
vm exclusive outlives a boot, a transient reachability miss on a running VM never takes it, and R4
holds while a long operation runs on a VM it started. A cold boot for an access command still needs
the vm exclusive, so any operation below the VM refuses it, as the single guard does today.

The two modes map onto primitives every workstation has: `flock` `LOCK_SH` and `LOCK_EX` on POSIX,
and `LockFileEx` with and without `LOCKFILE_EXCLUSIVE_LOCK` on Windows (through `ctypes`, since
`msvcrt.locking` has no shared mode). Every acquisition uses fail-immediately (`LOCK_NB`,
`LOCKFILE_FAIL_IMMEDIATELY`).

### Files

The vm level keeps today's file, path and byte: `.<db name>.native-locks/<sha256(vm)>`, one byte at
offset 0 on Windows. A 0.19 `agw` still running during an upgrade takes that byte exclusive, which
conflicts with every new holder's shared or exclusive lock on it, so 0.19 and new processes still
exclude each other correctly, with the old one simply being coarser. A 0.20.0 or 0.20.1 process,
whose files below the vm had longer names, meets a later one only at the vm file. Entities below the
VM get files in a directory beside it, `<h(vm)>.d/<kind>-<h(name)>`, where `h` is the first 16 hex
characters of the SHA-256 digest: short enough that lock paths fit Windows' default 260-character
limit, and safe, since a collision only makes two entities contend on one file (a spurious refusal),
or two VMs share a holders directory (a refusal may name the other VM's holder), never two holders
of one entity. Files are created on first use and never unlinked, for the reason today's docstring
gives.

Entities are keyed by kind and name within the VM, as the VM is keyed by name today. Creating an
entity locks its name before it exists, which also refuses two creates of the same name at once.
After acquiring, an operation re-checks the identity it depends on (a row's uuid, a session's
workspace and agent), as today's callers re-check `vm_uuid`.

### Acquiring a set

An operation names its whole lock set up front: a list of (entity, mode), built from what it read
before locking. The guard sorts it into one global order (vm, then workspaces, accounts, paths,
sessions, consoles, each by name) and takes each lock without waiting. The first refusal releases
what was taken and raises. Because nothing waits, there is no deadlock, and the fixed order keeps a
refusal deterministic.

An operation whose set depends on state (agent delete removes its sessions and console windows;
agent reinit replays its memberships) reads that state before locking, includes what it found,
acquires, and re-reads under the set: anything different refuses the operation and the operator runs
it again. Each acquisition takes its whole request, and a set never grows after it is acquired; a
multi-target command may retry without the targets that needed the refused entity in the refused
mode, never adding one. A nested operation receives the held set (today's `held=`) and may only use
entities the set already covers in a mode at least as strong.

### Naming the holder (R3)

Each held set writes a small record beside the lock files when it is acquired and removes it on
release: its process ID, a start time, the command (`agw` and its subcommand words, never argument
values), and the entities and modes it holds. A refused operation reads the records whose set
conflicts with what it asked for, keeps those whose process is still running, and names one:

```text
Error: session/build-42 on VM 'dev' is blocked: `agw workspace rehome` has held workspace/api for 3m12s
Hint: Retry when that operation finishes.
```

Liveness is a process check: `os.kill(pid, 0)` on POSIX, where a missing process is dead and one the
user may not signal is alive, and `OpenProcess` with `GetExitCodeProcess` on Windows, where
`os.kill` would interrupt the process instead. A record whose process has exited belongs to a holder
that crashed, since the OS released its locks then; the reader ignores and deletes it. A process ID
the OS has reused can make such a record look live and name an operation that has finished; that
mislabel is accepted. The record is advisory: the OS lock decides, so a missing or stale record only
weakens the message (to today's generic one), never the exclusion. Records carry no secret values or
arguments, since other local processes read them.

### Shared state across entities (R5)

Some writes reach state no single entity owns. Each gets an explicit home:

- **The VM's account and group files.** Every account or group edit Agentworks makes is a single
  shadow-utils command (`useradd`, `usermod -aG`, `usermod -rG`, `userdel`, `groupadd`, `groupdel`),
  and shadow-utils serializes its own tools through `lckpwdf` on both supported guest releases
  (Debian 12 and 13). Each of these locks the files before it reads them, so concurrent edits of one
  group cannot undo each other. `gpasswd -d`, which removes a membership today, reads the group
  before it locks and writes its stale copy back whole, so two removals from one group could restore
  each other's member; removal moves to `usermod -rG`, the tool additions already use, and its
  status is checked, a missing user or group counting as removed. A command that drops an agent's
  last grant on a workspace removes the membership first and deletes the grant row only once that
  succeeds, so a failure leaves the row to retry from. The one check-then-create sequence that can
  now run twice at once, creating a workspace's group during a grant, becomes `groupadd -f`. Agent
  deletion, under the account's exclusive lock, stops the account's processes and refuses if any
  remain, then runs `userdel -r` as today: a configured pre-deletion hook can still veto before
  anything is removed, a mailbox owned by someone else is kept, and the numeric user ID stays
  reserved while `userdel` removes the home (a removal that fails partway leaves what it leaves
  today). One outcome changes: a removal that fails now raises and keeps the agent's row, where
  today it warns and drops the row, so the delete can be rerun. The cost under finer locks is that
  `userdel -r` holds shadow's lock while it removes the home, so a concurrent account edit elsewhere
  on the VM waits on it, and past `lckpwdf`'s 15 seconds fails with a typed error the operator can
  retry; nothing is lost. Holding the vm exclusive instead would refuse access and unrelated
  sessions for the whole removal, against R2 and R4.
- **Native tool homes stay in the account's home.** A harness tool's home can be moved by an
  override (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `GROK_HOME`), and plugin and marketplace setup runs
  the native tool's own CLI there, which is not safe to run twice at once on one directory. Today
  only the VM lock keeps two accounts sharing such a directory apart. Instead of locking it, the
  design confines it: a user-level tool writes only inside its user's home, so a tool home that
  resolves outside the account's home, following links, is refused, and that setup reports itself
  incomplete and writes nothing. Two accounts' tool homes then never meet, and the account's own
  lock covers each one. Keeping a tool home outside the home, for example to share it across agents,
  is what this gives up, and sharing part of one through a link or mount inside it is unsupported.
  The upgrade guide says to retire the integration, move the override inside the home and set it up
  again before upgrading (only the move when nothing was installed); an agent upgraded without doing
  so has its old ownership records dropped with a warning naming the directory, and setup carries on
  with the new home.
- **VM-wide files written at session launch** (`/opt/agentworks/tmux-session.conf`, the socket
  roots). The configuration is written by an atomic replace, and the socket directories end in the
  same state however two setups interleave, so concurrent launches cannot tear them.
- **The operator's SSH config and the per-VM host-key store.** An SSH config rebuild that read the
  database before another operation committed could write stale entries. This already happens today
  across VMs, since the rebuild takes no lock, and agent creates on one VM now run together too.
  Rebuilds take a per-user workstation mutex with a short bounded wait, and each reads the database
  inside it. Host-key records change only under the vm exclusive. VS Code workspace files are
  written per workspace under that workspace's lock; their bulk regeneration already races today and
  is tracked as #954.
- **Operation logs.** A log is named by VM, start time to the second and command, and opened for
  appending; two operations with the same command starting in the same second, which the single lock
  kept apart, would share one file. Each name gains a unique part and is created exclusively.
- **The guest package database.** Workspace repair's `apt-get` fallback waits on the package-manager
  lock for a bounded time, as recovery's does, since two repairs can now run together.
- **Workspace directory paths.** A target path is reserved with a plain `mkdir`, which reserves only
  that directory, not the tree around it: one rehome could move a workspace inside another that a
  second rehome is about to remove. So directory trees are locked like entities, with a `path` kind
  under the vm. An operation that creates, fills, reads whole or removes a workspace tree takes its
  root exclusive and every ancestor directory shared, all named on the workstation from the path as
  stored, normalized lexically, so the request is complete at step 1 and the probe covers it.
  Workspace create and copy's destination take their target, rehome and copy's source take their
  source, rehome its target, workspace delete its path. A legacy stored path with a `..` component,
  which guest commands resolve through the directory before it, also holds each such directory
  shared, so it cannot be removed under them. Nothing on the guest is consulted, so a symbolic link
  that makes two spellings one directory makes two unrelated trees; that race is accepted (FRD R5).
  Because the names are lexical, copy's source archive and rehome's path resolution refuse a source
  the guest resolves to `/`, inside a request each already makes; repair has no such refusal yet
  (#999). Delete removes the stored path in its normalized spelling, so a stored trailing slash
  cannot make the removal follow a final link into its target. The rehome that would move a
  workspace into `/data/B/new` holds `/data/B` shared, so a removal of `/data/B` is refused while it
  runs, and work in disjoint trees still runs together. A nested layout that already exists keeps
  today's behavior, including what a later `--remove-old` does to it (#957).
- **Stale socket cleanup across one agent's sessions** runs under that account's exclusive lock
  (agent create and reinit) or the vm exclusive (vm reinit and create), so no session of that agent
  is starting meanwhile.
- **Membership** has no entity. Adding an agent to a workspace's group can create the group, which
  must not happen beside that workspace's delete, so every operation that adds memberships holds
  those workspaces at least shared: grant (the named workspaces, or every workspace with `--all`),
  agent create with grant-all (every workspace), agent reinit (each workspace it replays), session
  create (its own), and workspace create, copy and repair (theirs exclusive). A workspace created
  after a grant-all agent create, a `grant --all` or a reinit took its set is not held; its group is
  joined but never created, and a group already gone skips it. Agent create and `grant --all` then
  write its grant row only while that workspace is still on the VM; reinit writes no rows. Revoke
  holds the same as grant, and grant and revoke hold the account shared, so an agent delete refuses
  them, or exclusive with `--all`, since the grant-all flag is the account's state. Removing a
  membership tolerates a missing group or account, fails with its typed error when the workspace row
  is already gone so a rerun finishes, and removes the membership before deleting the last grant
  row. Two operations changing one agent's membership in one workspace (grants, revokes, a session
  create or delete) can run together, and a mismatch between the group and the grant rows they leave
  is one `workspace repair` fixes (FRD R5). A workspace create and a grant-all agent create can run
  together too: each writes its own row before reading the other's, so at least one of them grants
  the pair. A workspace create's grant-all pass holds no agent's account, so it writes each grant
  row only while that agent is still grant-all on the VM, read in the same transaction;
  `revoke --all` clears the flag before it lists the grants to remove, so a grant beside it is
  either never written or revoked, and at most a membership with no grant row, which repair removes,
  is left. A membership add that fails after the pass wrote its row keeps the row, which grants no
  access until repair adds the membership; the pass never deletes a grant row, since it cannot tell
  its own from another command's.

Every mutator takes the lock for what it changes, including those the single guard still misses:
grant and revoke (the workspace and the account, shared), workspace repair and copy's destination
(the workspace), copy's source (its path), and `vm import-host-keys` and `vm confirm-release` (the
vm).

### Prompts before locks (R6)

Secret resolution and confirmations move before acquisition. Where the answer depends on state the
lock keeps stable, the operation reads, asks, then acquires and re-checks the state it showed; if it
changed, it refuses and the operator runs the command again. Three exceptions stay inside the lock,
because the question is about what the locked operation is doing:

- recover's host-key confirmation, which confirms a key the locked recovery just observed;
- rekey's `--wait-for-share` pause;
- workload and console pane secrets in `runtime_state` and console runtime commands, which secrets
  are needed depends on definitions and observations made inside the lock. Their gate secrets do
  not, and resolve before acquisition like every other command's.

The first two hold only the vm, which a VM-wide operation holds anyway. The third holds only the
selected families' sets, one notice per set. Each says so with one notice line before it asks. Only
those acquisitions are marked as prompting; a prompt under any other held set is a programming error
and raises.

Moving a confirmation earlier keeps the order in which a command refuses: the read-only probes that
today run before a confirmation (session delete's status and access checks, rehome's directory
probes) run before it, unlocked, and again under the set. Rehome also re-checks under the workspace
exclusive that no session in it is running.

### Many VMs

`runtime_state` selection and every other multi-target command keep their shape: one lock set per VM
family, acquired in VM name order, a refused family marked failed while the others proceed. Each
family's set now names its targets (sessions, consoles) and their ancestors rather than the whole
VM.

## Where each operation lands

Each operation takes exclusive what it changes and shared every ancestor of it, as above. The LLD's
lock-set table gives every command's set, and its appendix is the line-level inventory at HEAD the
implementation works through; the HLA keeps no second copy of either.

A few cases are worth naming here. Access commands and console attach take the vm shared for
admission only. `vm reconcile` takes what its session and console children need, and the vm
exclusive only when the VM's own target is stopped, which is a stop.
`session create --new-workspace` or `--new-agent` takes that workspace or account exclusive in place
of shared. A runtime command refused at acquisition after it recorded its intent says so and names
`set-desired-state` to undo it.

## What does not change

What each command does, apart from the locks it takes and when it prompts (FRD out of scope). The
lock stays per workstation and per database. Dry runs still take no lock.

## Delivery

Two implementation PRs after the design, stacked and each green on its own:

1. **Under today's single lock:** the shared-state fixes (`groupadd -f`, membership removal through
   `usermod -rG` before the last grant row is deleted, the agent-removal process check before
   `userdel -r` with the row kept when removal fails, workspace delete's normalized path and its row
   kept when removal fails, the SSH config rebuild mutex, the bounded package-manager wait, unique
   operation log names), guards on the mutators that take no lock today, and the prompts moved
   before acquisition. Each is correct with the single lock in place, and the SSH config rebuild
   mutex and the new guards fix races that exist today.
2. **The hierarchy:** the new primitive replacing `native_mutation_guard` and its token in one step
   (no old and new lock paths side by side on `main`), every call site moved to its lock set, and
   every doc that describes the single guard updated: `cli/command-reference.md` (the busy
   paragraph), `cli/agentworks/orchestration/README.md`, `cli/agentworks/db/README.md`,
   `cli/agentworks/capabilities/harness_integration/README.md`, the guides on desired runtime state,
   native harness setup, harness facets and idempotency, the troubleshooting guide topic, and the
   upgrade guide. Its tests cover the conflict matrix at the primitive, each mode on both platforms,
   a crashed holder, the old-version interlock, holder naming, and one concurrent pair per FRD story
   driven through real services.
