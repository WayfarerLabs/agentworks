# Execution

`agentworks.execution` is how core runs commands on a managed VM. It reaches the VM only through the
installed OpenSSH client at the VM's tailnet address, and every request is sent on the client's
stdin, never on a command line or in the environment. Every core command that reaches a VM over SSH
uses it, from create's first contact (Phase A) and the VM contract (`agentworks.vms.contract`) to
sessions, consoles and backup, and core builds no `ssh` or `scp` command line anywhere else. A
platform's own channel is not part of this package: core reaches it through `VMPlatform.run_as_root`
and `native_shell`. [ADR 0027](../../../docs/adrs/0027-one-ssh-execution-channel.md) records why
there is one channel, and
[ADR 0026](../../../docs/adrs/0026-environment-travels-inside-the-request.md) why the environment
travels inside the request.

## Use

```python
import agentworks.execution as execution
from agentworks.execution.access import Admin
from agentworks.execution.requests import Command

execution.resolve_ssh()  # first: an unsupported client refuses before anything else
access = execution.vm_access(vm, config, Admin())  # passive: reads and spawns nothing
result = access.run(Command(("systemctl", "is-active", "ssh"), deadline=10), check=True)
```

Always call `vm_access` and `resolve_ssh` through the package attribute, as above. Tests replace
those two attributes once (the `vm_access_recorder` fixture) and every manager follows.

`VMAccess` has five operations, and `files()` (below) for file operations built on `run`:

| Operation                                     | Returns                  | Use                                                       |
| --------------------------------------------- | ------------------------ | --------------------------------------------------------- |
| `run(request, stdout=, stderr=, check=False)` | `Result`                 | Buffered, into each stream's sink                         |
| `stream(request, stdin=, stdout=, stderr=)`   | the guest's status       | Live output; `stream_to_operator` wires the process stdio |
| `attach(request, clear_screen_on_exit=False)` | the exit status          | The operator's terminal, under `guarded_terminal`         |
| `park(login_shell)`                           | a context manager        | A tmux pane's shell, through its `Handover`               |
| `forward(forwards, verbose=False)`            | the client's exit status | Blocking `ssh -N -L`; the caller owns the interrupt       |

A request is a `Command` (a literal argv, run with no shell), a `Script` (source text run by `sh`,
`bash` or the identity's default shell), a `PythonProgram` (core's own Python source and its
arguments), a `LoginShell` (the identity's default shell as an interactive login shell) or a
`TerminalCommand` (a literal argv on the operator's terminal, `argv[0]` searched in the guest's
`PATH`); the last two are valid only for `attach`, and `park` takes a `LoginShell`. Each takes `env`
and `cwd` (absolute; `None` is the home directory); the first three also take `deadline` (seconds of
local waiting; it never claims the guest command stopped). `vm exec` sends a `Script` under the
identity's default shell, with several arguments shell-joined.

### The network-latency allowance

A deadline is sized for a fast link. The operator's network-latency allowance
(`AGW_MAX_NETWORK_LATENCY_SECONDS`, `agentworks/network_latency.py`: 0 to 3600 seconds, 0 unless
set) is the extra time a slow link needs, added once where a remote deadline becomes a timer:

- `VMAccess.run`, for every request's `deadline`: probes, status observation, file operations and
  detached work alike.
- ssh's `ConnectTimeout` (`ssh_process.connect_timeout`, rounded up to whole seconds), on every VM
  and host connection.
- The terminal handover: the client's waits on the parking connection in `attach.py`, and the
  guest's wait for its terminal half, `attach.handover_wait()` (`HANDOVER_WAIT_SECONDS` plus the
  allowance), which the envelope carries to the launcher as `handover_wait`. The client's collect
  bound is derived from the same wait plus `HANDOVER_COLLECT_MARGIN_SECONDS`, so the guest's refusal
  arrives first.
- Platform channels that cross a network: a remote Lima host's commands, root channel and detached
  runs, `PublicSSH`'s root scripts, and Proxmox's guest-agent root channel, whose script deadline is
  timed here while each dispatch and status poll crosses the link to the API.
- Platform status reads bounded over a network: Proxmox's (within which each socket wait of its HTTP
  requests stays capped at 30 seconds) and GCP's instance read.

Nothing else takes it. A request with no deadline stays unbounded. ssh's `ServerAliveInterval` and
`ServerAliveCountMax` detect a dead connection, which a slow link is not. Local processes
(`wsl.exe`, a local `limactl`) cross no network. The fast power-state check
(`tailscale ping --timeout=5s` within a 10-second process bound) only falls back to the slower
platform read when it times out. Cloud SDK operation budgets (AWS, Azure, GCP's long operations) are
already minutes long and have no shared chokepoint. Public-address `PROBE_WAIT_SECONDS` is a boot
budget: each probe's deadline (10 seconds plus the allowance) is cut to what remains of it, so the
wait never outlasts it and a slow link gets fewer probes inside it. The CLI parses the variable once
at entry, except for a generated completion callback, a local read that sends no remote request
(`completions/README.md`); a caller that never goes through the CLI gets 0. The operation log
records each request's nominal deadline.

`Script` and `PythonProgram` take `login` and `interactive`, for a payload that must see the
environment the account's login or interactive startup builds, as a harness's own shell would. A
script's source and a program's source travel in the request and reach the guest as an in-memory
file, never as an argument. An interactive `Script` is sourced by an interactive shell
(`<shell> [-l] -i -c '. "$0"' <file>`). A `PythonProgram` runs as
`/usr/bin/python3 -I -S <file> <args>`, the system interpreter with no Python startup; with either
flag the identity's default shell runs that startup first and then execs it. The source is staged at
descriptor 100 or above, clear of the low descriptors a startup file may close or reuse. Staging
needs a soft open-file limit (`RLIMIT_NOFILE`) above 100; below it the request is
`NotDelivered(LAUNCHER_FAILED)` with an error naming the limit.

`run`'s sinks are `CaptureOutput(limit=1 MiB)`, the default, which keeps up to `limit` bytes and
makes more `Unknown(OUTPUT_LIMIT)`; `DiscardOutput()`, which keeps nothing while the stream is still
read to its closing marker; and `ToFile(path, on_progress=None)`, which writes the stream to a new
workstation file. A caller whose output can exceed 1 MiB sets the limit per call, or writes it to a
file. `run` creates a `ToFile` path before dispatch, exclusively, mode 0600 and in binary mode, so
an existing path is a `ValidationError` with nothing sent and no newline is translated; it calls
`on_progress` with the running byte count after each write. The file exists afterwards only for
`Completed(0)`: any other completion, and any exception while the request runs (Ctrl-C included),
removes it before `run` returns or raises. Plugins hold an access, so `run` checks what their types
promise: input that is not `NoInput()`, `Bytes` of `bytes` or a `FromFile` of a `Path`, any other
sink, a limit that is not a positive `int`, or a `ToFile` path that is not a `Path` is a
`ValidationError` before anything resolves.

`Command`, `Script` and `PythonProgram` take the payload's input as `stdin`: `NoInput()`, the
default; `Bytes(data)`, which the client writes after the request and then closes, so the payload
reads it from its first byte; or `FromFile(path)`, a workstation file `run` opens in binary mode
before dispatch (one that cannot be opened is an `OSError` with nothing sent) and the pump copies to
ssh as it reads it, until end of file. A read that fails part way fails the request with that
`OSError` instead of reporting the guest's outcome, but the payload still sees its input end where
the read stopped and may already have acted on what came before it. A format with a trailer, such as
gzip, makes the payload fail at the cut rather than finish cleanly; it does not undo what was done
before the cut, so a caller keeps the payload's effects somewhere it can discard. `Bytes` is bounded
only by memory and `FromFile` only by the file; the pump writes either to ssh in 64 KiB pieces, as
fast as ssh takes them, and the request's `deadline` bounds how long that takes. `stream` takes the
operator's stdin as its own argument instead, and refuses a request that carries input with a
`ValidationError`. Input is never formatted into a log record or an error, and `Bytes` keeps `data`
out of its `repr`.

They also take `elevated`, which runs the whole operation as root under `sudo -n`: it is the prefix
of the constant first-stage command (below), not part of the request message, and the launcher
rebuilds the payload's environment from root's passwd entry. An agent-bound access refuses an
elevated request with `PermissionDenied` before anything resolves, and the guest's `sudo -n` is the
second layer. `LoginShell` and `TerminalCommand` have no such option, so an attach never elevates.

`reachability.wait(access, wording=)` is the one retry loop: it polls a fixed `true` probe (up to 16
attempts, 10 seconds each, 5 seconds apart, a second probe confirming an answer that followed a
failure) and returns whether the VM answered. It is bounded by time as well: each attempt's 10
seconds are cut to what a window of 251 seconds has left (16 probes that each run a second past
their deadline, so real overruns never cost the last one), and take the network-latency allowance on
top like any request's deadline, so a slow link gets fewer, longer probes and a wait that ends about
one allowance past the window. A confirmation always runs at full length, and may end past it too.
It polls only `CONNECTION`, `TRUNCATED` and `DEADLINE` and raises every other outcome at once, so a
changed host key or a refused key is neither waited out nor repeated against the VM's sshd. The
caller decides what an exhausted wait means.

`execution.enrollment_access(vm, config, log=)` is the admin's access in Enroll mode, which may
record a new host key. Create's first contact is its only caller; every other access verifies
against the store.

`vm_access(..., log=)` takes an operation log's record callable, `oplog.OperationLogFile.record`,
which `run` calls once per request before raising for its outcome, so failures are logged. The block
is `oplog.format_record`'s: the step label, the request's shape (the argv, or a script's shell and
login flag, with the working directory, the environment's names and the deadline), the completion,
both streams and ssh's diagnostics. A request with `log_streams=False` has neither stream in its
record, for a payload whose output is file content or a command line that must not be retained. No
environment value, script source or input reaches the formatter; the log redacts the secrets
registered when it was constructed, at its one sink.

`OperationLogFile(vm_name, command_stem, redactions=(), path=None)` is that log: a file under
`oplog.LOG_DIR` named `<vm>-<timestamp>-<pid>-<suffix>-<command_stem>.log` unless the caller names a
path, written on every call so a partial log survives a crash, and shared safely by threads of one
command. The process id and a random six-hex-digit suffix keep two operations that start in the same
second apart, and the file is created with an exclusive open, drawing another suffix when the name
is taken, so no operation appends to another's log. Its `close()` writes the traceback of the
exception in flight, so an operation's own log holds the error that ended it; an operation that
carries on past a failure writes it with `exception(error)`. `oplog.vm_logs(vm_name, stem=None)`
finds a VM's logs by that exact name, or by `<vm>-<timestamp>-<command_stem>.log` as earlier
releases named them, newest first, so VM `dev` never claims VM `dev-2`'s logs; `vm logs`,
`vm delete` and the failure hints read them through it. `vm delete` removes them all but its own.
`oplog.vm_setup_logs(vm_name)` finds only the create and reinit logs, for doctor and the hints that
explain a VM whose setup did not complete.

## What a request becomes

Every connection runs the same constant command, `python3 -I -S -c '<stage 0>'` (`ssh_process.py`),
behind `sudo -n` for an elevated request; the terminal half of an attach adds the socket path and,
on a Windows console, a NUL lead ([Terminal handover](#terminal-handover)). Stage 0 is a one-line
program that reads the launcher's source from stdin with exact-length reads and runs it. Its reader
is recursive, so a pathological drip of tiny reads fails safely, as not delivered, instead of
running. The launcher, `agw_launch.py`, reads the request, resets what the payload inherits, runs
the payload as a child and reports completion. The client writes three things to ssh's stdin in
order: the launcher source, the JSON envelope (`envelope.py`), and the caller's input untouched. A
frame is ten ASCII digits then that many bytes, so the payload's stdin starts at the caller's first
byte.

The guest's account shell may print or export before stage 0 runs. The launcher brackets the
payload's output with marker lines (`0x1E`, a per-request nonce, a word, a newline), and the client
drops everything before the start marker and after the closing lines. The payload gets a rebuilt
environment (a fixed `PATH`, `LANG=C.UTF-8`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `SHLVL=1`, then the
request's `env`), a fixed umask, default signal dispositions and no descriptor above 2 but its
source file's. A payload running as the same user could learn the nonce, which only lets it
misreport its own result.

## Outcomes

Completion comes from the markers, never from ssh's exit status:

- `Completed(status)`: the payload ran; a guest exit of 255 is a completion, not a lost connection.
- `NotDelivered(reason)`: the payload never started (`PYTHON_MISSING`, `STDLIB_MISSING`,
  `LAUNCHER_FAILED`, or `REFUSED` with the guest's refusal code).
- `Unknown(reason)`: it may have run (`CONNECTION`, `HOST_KEY`, `TRUNCATED`, `DEADLINE`,
  `OUTPUT_LIMIT`, and `CONSUMER_LEFT` for a `stream` whose consumer left, below). `AUTH_FAILED` is
  the exception the evidence allows: ssh's 255 with no start marker and
  `Permission denied (publickey` in its own log means the VM refused the configured key, so nothing
  ran. `CONNECTION` stays "may have run": the start marker is written just before the payload
  starts, so a connection lost then can drop it. Both errors' hints name `agw vm recover`.

`Result.require_completed` and `run(check=True)` turn the rest into typed errors (`errors.py`):
`VMNotReady`, `TrustMismatch`, `RequestRefused`, `ExecutionIncomplete`, `CommandFailed`. No error,
repr or hint holds a stream, an environment value or script text; the only transcript an error may
show is the last lines of ssh's own diagnostics, which the client keeps in a private log (`-E`)
apart from the payload's output. On a connection or authentication failure, `VMAccess` reads the
operator's key file once to decide whether to hint at `ssh-add`, and only then. `stream` reports a
refusal the way a shell does: 127 for a missing command, 126 for any other `exec` failure, 125 for a
working directory. A consumer that leaves (`| head`) gets what ssh gave it. For stdout the client
closes its read end once the guest writes again, so a writer takes `SIGPIPE`, while a quiet payload
still runs to its end and `stream` reports its own status. A departed stderr ends the request once
held stdout is delivered, since ssh does not end the channel for it, unless its trailer had already
arrived; then stdout is read to its end and the guest's status stands. With no status to report,
`stream` returns 141.

## Files

`access.files(deadline=None)` returns that identity's `Files` (`files.py`). Each method is one `run`
of the guest file program (`file_program.py`, sent as a `PythonProgram` like agw-launch's source,
with no import-time effect): the operation and one JSON object of parameters are its arguments, and
content travels as `Bytes` on stdin, never as an argument. So do the digests `write`, `write_if` and
`remove_if` compare and verify, the length `write` and `write_if` check, and `observe`'s paths and
places, which have no size of their own while each argument is capped, so the operation log, which
records arguments, holds no content, no digest or length of it and no batch. The deadline bounds
every request.

| Method                                          | Does                                                                                                     |
| ----------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `read(path, limit=1 MiB)`                       | The file's bytes, or `None` when the file or a parent is absent                                          |
| `stat(path)`                                    | `Absent()`, `Directory()` or `RegularFile(digest, mode)`, hashed on the guest                            |
| `observe(paths, forbidden=, owner=, group=)`    | A `FilesObservation`: each path's state and the forbidden places it reaches, and the names' uid and gid  |
| `write(path, data, mode=, owner=, group=, ...)` | Replaces the file whatever it holds, with that mode and ownership; creates missing parents               |
| `write_if(path, data, expected=, mode=, ...)`   | Replaces the file only while its digest is `expected` (`None`: still absent)                             |
| `update(path, data, observed=, mode=, ...)`     | `write_if` against what the caller read; data equal to `observed` sends nothing, returns false           |
| `remove_if(path, expected= or identity=)`       | Removes the file only while its digest is `expected`, or its `FileIdentity` is `identity`                |
| `ensure_directory(path, mode=, owner=, group=)` | Creates the directory and missing parents with `mode`; with an owner or group, converges an existing one |
| `prune_empty_parents(path, root=)`              | Removes empty parents up to and including `root`; returns a `Pruned`                                     |

With no group named, `observe`'s gid is the owner's primary group, and `write` and `write_if` take a
group as a name or a gid. Each takes `elevated`, which an agent's access refuses before dispatch.
Paths must be absolute and normalized (`guest_path`). Nothing is read or written through a symbolic
link: every component is opened relative to its parent without following links, and a link or the
wrong type anywhere on the path is `PathRefused(UNSUITABLE)`, a permission denial
`PathRefused(DENIED)`. `write` and `write_if` read their whole content and check its size and
SHA-256 before creating anything, so a dropped connection publishes nothing (`FileContentMismatch`);
each writes a sibling temporary file that stays private to the writer through every check of the
destination and gets its final owner, group and mode only after them, before the rename, so it never
grants access the published file does not and the destination never holds the content without them.
Each write creates a fresh temporary name exclusively and removes only the file it created, so no
write removes or replaces a sibling it did not make; one a write killed outright left stays, since
nothing proves it is that write's. `write` keeps nothing of the file it replaces, and a link or
anything but a regular file there is refused. With `write_if`, `preserve_metadata=True` gives the
temporary file the existing file's owner, group, mode and extended attributes instead, and a changed
destination is `FileConflict`, with nothing written. `update` is how a caller that reads, decides
and writes publishes: an unchanged file keeps its inode, mode and ACLs, and a file another writer
changed since the read is `FileConflict`, never retried. `ensure_directory` leaves an existing
directory as it is, unless given an `owner` or `group`: then it opens the directory, new or
existing, without following a link and sets them and `mode` on that descriptor, which is how an
elevated caller places a directory inside another account's home. `read`, `stat` and `observe` keep
their streams out of the operation log.

`write` and `write_if` return the published file's `FileIdentity`: its device, inode and change
time, read on the guest through the descriptor that wrote it, after the rename that changes the
change time. `remove_if(identity=)` compares that identity, not content, so a caller can retire a
file whose bytes it does not hold; a file edited in place or recreated at the path since has another
identity once a clock tick has passed, and is `FileConflict`. `observe` is the batched read: one
request walks every path as the writers do and reports `Absent()`, `Directory()`, `Link()`,
`OtherType()`, `Denied()`, `Unreadable(error)` for any other error reaching or reading that path, or
an `ObservedFile` with its digest, mode, owner, group and identity; no one path's error fails the
batch. It stats each forbidden place on the guest, following a link on the place itself, and names
in `reaches` each place that is a directory a path's walk entered below `/`, or is what is at the
path, by device and inode, so a link to a place or a bind mount of one is caught whatever its
spelling; comparing spellings is the caller's. Its reply is captured up to 64 MiB, about 250,000
states.

Every mutating operation holds one VM-wide lock, `/run/lock/agentworks-files.lock`, from its walk to
its last system call, whichever identity runs it: opened read-only, created world-readable only when
absent (an `O_CREAT` open of another identity's file in the sticky `/run/lock` is refused under
`fs.protected_regular`), and locked with `flock`. A lock not taken within 30 seconds is
`FileLockTimeout`. Reads take no lock, since a rename replaces a file whole. The lock orders
Agentworks operations among themselves; a writer that ignores it is out of scope. Modes and
placement policy (which directories root may write) belong to the caller.

## Detached work

`access.detached()` returns the admin's `Detached` (`detached.py`): a root payload that outlives the
connection that started it. Every request is elevated, so an agent's access refuses each one with
`PermissionDenied`. The guest side is `detached_program.py`, sent as a `PythonProgram` as the file
program is.

| Method                         | Does                                                                               | Deadline |
| ------------------------------ | ---------------------------------------------------------------------------------- | -------- |
| `new_launch()`                 | A fresh `Launch(vm_name, id)`, 32 hex digits chosen on the workstation; no request | none     |
| `launch(launch, command)`      | Starts an elevated, logged `Command` with no input, working directory or deadline  | 60       |
| `observe(launch)`              | An `Observation`: state, status, `work/` file sizes, output tail                   | 30       |
| `interrupt(launch)`            | `SIGTERM` to the payload's group, `SIGKILL` if it outlives 10 seconds; the state   | 30       |
| `download(launch, name, sink)` | `cat` of `work/<name>` into a `ToFile`                                             | none     |
| `discard(launch)`              | Removes the launch's directory; refuses a running one                              | 60       |

Each launch lives in `/var/lib/agentworks/detached/<id>/`: the base is created root-owned, mode
0700, under a 0755 `/var/lib/agentworks`, and the launch directory and its `work/` (the payload's
working directory) are 0700. `launch` sends the argv and environment on stdin, so the environment
reaches the payload and no file or log. The program forks once into a supervisor in its own session
with every descriptor of the connection closed, which starts the payload in a session of its own
with both streams in the launch's `output`, records its status (128 plus the signal for a signalled
one) and exits. `launch` returns once the payload has started.

The launch's `process` file is locked with `flock` before it appears and stays locked while the
launching process, the supervisor or any process of the payload's tree lives, and that lock is the
process identity: no pid is compared. A descendant that calls `setsid` leaves the group `interrupt`
signals but keeps the lock, so it outlives the interrupt and keeps the launch `RUNNING`. `observe`
tests the lock before it reads the status, since the supervisor writes the status before it releases
its hold:

| State     | Evidence                          |
| --------- | --------------------------------- |
| `ABSENT`  | no launch directory               |
| `RUNNING` | `process` locked                  |
| `EXITED`  | `process` unlocked, a `status`    |
| `LOST`    | no `process` lock and no `status` |

The guest refuses an id whose directory exists (`DetachedRefused`), so a launch never adopts an
earlier one's files or status, and each new launch removes sibling launches that are not running and
are older than seven days. A command the guest cannot execute is `RequestRefused` with its `exec`
code, as under `run`, and the launch reads `EXITED` with 127 or 126. `launch` is never dispatched
again: after a connection outcome it makes one `observe`, and returns if the launch is there;
otherwise it raises `ExecutionIncomplete` naming the id. Resuming after a dropped connection is the
caller's polling loop, since `observe` changes nothing. A caller holds the id from `new_launch`
before anything is sent, so its `finally` can discard by id whatever `launch` did.

`observe` and `interrupt` return the payload's output tail and log it, so `launch` refuses a command
with `log_streams=False`: nothing whose output must stay out of the operation log runs detached.

## Client and policy

`client.py` resolves the OpenSSH client once per process to an absolute path and a version, and
requires 8.5 or newer. On POSIX it is the first `ssh` on `PATH` (skipping empty and relative
elements). On Windows `PATH` is never searched, because it commonly finds the MSYS build bundled
with Git for Windows; the native Win32-OpenSSH locations are tried in order. `agw doctor` shows the
verdict.

`ssh_process.py` builds the argv under `-F none`, so no operator or system configuration applies,
with the explicit identity (`IdentitiesOnly`), `BatchMode`, publickey-only authentication, the VM's
host-key trust options and keepalives on every connection. Its `spawn` is the only place a client is
started; it also starts a platform's root channel (below), and a program other than the OpenSSH
client that cannot start is a `ConnectivityError` naming it, not `ClientUnsupported`.
`build_host_argv` is the one other policy, for a platform's own connection to its host (Remote
Lima's placement host): it honors the operator's SSH configuration (no `-F none`), trusts the host
through `HOST_TRUST`, and keeps the connect timeout and keepalives, with `BatchMode` only when
piped. `pump.py` drives a started client through pipes: one thread over non-blocking pipes, with the
operator's stdin reaching it through a daemon thread that reads the raw stream. A deadline or an
output limit kills the client at once. A sink that would block (the operator's own stdout is a
non-blocking pipe) is waited on, never dropped.

## Terminal handover

ssh takes the window size and terminal modes from its own stdin, so the operator's terminal has to
be the terminal half's stdin, but the request must still travel privately. `attach` therefore opens
two connections. The first sends the request marked `park`: the launcher creates a private socket
directory under `/tmp`, listens and waits. The second runs the terminal half, whose stage 0 connects
to that socket, collects the launcher and the request, and execs the login shell or the terminal
command on the terminal. A terminal command that cannot be found exits 127, and one that cannot be
executed 126; a working directory that cannot be entered is refused while parking, before the
terminal is touched. No guest text reaches a command line, and the parked launcher removes its
directory when the second connection is served, when the client closes its end, after the envelope's
`handover_wait` (30 seconds plus the network-latency allowance), or on `SIGHUP` or `SIGTERM`. The
client gives up on a parking connection that never reports `parked` within 60 seconds plus the
allowance (its own bound for connecting and running the account's startup files; the handover wait
starts only after `parked`), and raises before the terminal is touched. On Windows the parking
client starts off the operator's console (`share_console=False`; `ssh_process.spawn` says why).
`clear_screen_on_exit` clears the visible screen after the terminal is restored and before the
notice about a dropped connection, for a full-screen attach on a terminal that does not restore
cleanly (`[terminal] clear_on_detach`).

`park` is the parking half alone, for a terminal agw does not hold: a tmux pane on the guest. Both
share `attach.Parked`, the parking connection.

```python
with access.park(LoginShell(env=pane_env)) as handover:
    access.run(Command(("tmux", "new-session", "-d", handover.command()), deadline=30), check=True)
# leaving the block waits for the pane to collect its request
```

`Handover.command()` is the pane's command line, the handover form of stage 0 with only the token in
it; the pane runs it as the account that parked (`handover.account`), the only one that can reach
the socket. A pane another account's tmux server creates, such as an agent's pane in the admin's
console, takes `command(switch_user=True)`, which puts `sudo -n -u <account>` in front. sudo's
`env_reset` passes `TERM` and none of tmux's other four variables, so such a shell has `TERM` alone
of them (conformance vector `T2-pane-through-sudo`). Leaving the block normally waits up to the
launcher's handover wait plus a 5-second margin for the launcher's trailer and sets
`handover.collected`; leaving it on an exception (the pane could not be created) closes the parking
stdin at once, so the launcher cleans up. Either way the connection has ended afterwards.

The variables that describe the terminal come from whoever owns it, since they say what the shell
runs on and are no one's environment. An attach's terminal is the operator's, reached over ssh: its
envelope sends the operator's `TERM` (`xterm-256color` when the workstation has none), and the shell
gets `SSH_TTY` for the pty sshd made. A park envelope carries no `TERM`, because tmux owns a pane's
terminal and sets `TERM`, `TMUX`, `TMUX_PANE`, `TERM_PROGRAM` and `TERM_PROGRAM_VERSION` in the
pane's environment. For a park envelope only, the launcher's `tty` mode takes those five from its
inherited environment, with `xterm-256color` when `TERM` is absent, and sets no `SSH_TTY`, since a
tmux pty is not an SSH terminal. Nothing else comes from the inherited environment, and an attach
takes none of the five from it (conformance vector T2).

On a Windows console the terminal half's remote command is led by a NUL, which stops Win32-OpenSSH
from deleting the operator's lines on its first write; `ssh_process.nul_first_on_a_windows_console`
says why and when. Every other `ssh -t` that runs a remote command uses it too (Remote Lima's native
shell), but a login shell with no command, such as a public-SSH platform's native shell, gets none,
because sshd's MOTD and lastlog fill its first write.

## Root scripts

`root_script.py` is how core runs a script as root through a platform's own channel, which works
without the VM's Tailscale state. A platform implements one primitive,
`run_as_root(script, deadline) -> RawRun`: run `/bin/bash -s` as root with `script` on stdin and
return both streams, with no status, because no channel's status is trusted.
`root_script.run(run_as_root, payload, *, deadline, secret=None, log=None)` wraps the payload in one
brace group that Bash parses whole before running (so a payload that reads stdin gets end of file,
and a script cut short runs nothing), frames it with the execution markers, and returns a
`RootScriptResult` whose `status` is the payload's only when both closing markers arrived. The one
secret a script may need is an unexported shell variable, `AGW_SECRET`, in the script text: it is in
no argument and no child's environment, and it is redacted from every field of the result and the
log record.

`run_process(argv, script, deadline)` is `run_as_root` for a channel that is a local process
(`limactl`, `wsl.exe`, `ssh`): the pump drives it with `nonce=None`, passing both streams through,
until it exits and its pipes go quiet, the deadline passes or a stream passes 1 MiB.
`read_host_keys(run_as_root)` reads `/etc/ssh/ssh_host_*_key.pub` and keeps the lines
`trust.is_valid_key` accepts; `trust.fingerprint` prints a key as OpenSSH's `SHA256:` form.

A platform's interactive shell is not a root script: `VMPlatform.native_shell` runs it on the
operator's terminal through `ssh_process.run_terminal`, and a platform that offers none is refused
with `FeatureUnavailable` (`errors.py`) before the command's boundary resolves anything.

## Host-key trust

`trust.py` owns the per-VM host-key store (`~/.config/agentworks/known_hosts/vm-<name>`, records
under the alias `agentworks-vm-<name>`) and the OpenSSH options each trust mode selects.

- `TrustBinding(mode, vm_name, provisioning_file=None)` names how a connection to a VM establishes
  trust. `VM` verifies against the store with `StrictHostKeyChecking=yes` and raises `TrustMissing`
  (`errors.py`) when the VM has no record, never falling back to first use. `ENROLL` is create's
  first connection only and writes the VM's freshly reset record under `accept-new`. `UNVERIFIED` is
  cloud provisioning before the VM is in the store: it accepts a key once into a private file the
  create owns (`provisioning_binding`) and deletes that file when the create ends.
- `HOST_TRUST` marks a connection to a host, such as Remote Lima's, rather than a VM. It keeps the
  operator's own SSH configuration and `known_hosts`.
- `ssh_options(trust)` returns the `-o` arguments. They pin the global known-hosts file to the null
  device and turn host-key updates, hashing and IP checks off, so no configuration file can change
  them. VM options are read when a command is spawned, not when the access is built.
- `pinned_options()` is the settings every VM connection pins (host-key updates, hashing and IP
  checks off), which the managed SSH config entries (`ssh_config.py`) carry too. The `-o` arguments
  also pin the global known-hosts file to the null device; the entries name the store there instead,
  so the operator's own `ssh` reads it and never writes to it.
- `begin_enrollment`, `write_records`, `stored_keys` and `remove` are the record's lifecycle. Writes
  are atomic and private.

`TrustMissing` is a state error, not a connectivity error, so best-effort and retrying handlers
cannot absorb it. Operator guidance is in the command reference and the 0.20 upgrade guide.

## Tests

The package's tests are described in [`tests/execution/README.md`](../../tests/execution/README.md).
