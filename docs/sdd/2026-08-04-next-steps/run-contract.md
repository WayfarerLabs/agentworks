# Run contract

- Status: saga-owned constraints, written 2026-12-27 by the saga lead
- Applies to: verified session stop, transcripts and harness status, client-server, session
  instructions, features, declarative env

Several efforts depend on what a session's run is and who may act on it, and several change the same
launch code. This page settles only what they share. Each effort designs the rest.

## The run record

- **A session has a permanent `session_uuid`.** Each launch, including a resume, gets a new
  `run_id`. Both exist today, and the run ID is saved before tmux starts.
- **Run history is kept.** Today only the current run's ID is stored. The record gains one entry per
  run, with how it started and how it ended, including "unknown".
- **A reserved run is resolved before it is replaced.** After a lost reply, the reservation is
  looked up. A new run starts only once the old one is known to be over.
- **Actions name the run they mean.** A stop, delete or message aimed at one run never falls on its
  successor, or on another session with the same name.
- **Room for foreground conversations.** A harness can switch conversations within one run. The
  record must not prevent transcripts from identifying each visit. Nothing builds that until
  transcripts need it.

**Verified session stop owns the run record** and lands it first. Transcripts, harness status and
the server's change list refer to runs by `session_uuid` and `run_id`, and never invent their own
identity.

## On the VM

- **At most one installed Agentworks program.** It is `agw-atc`, with one installation, one version
  check and one place in the VM contract. It is needed: the terminal relay (operator, 2026-12-28)
  runs on the VM. Transcripts and harness status owns the relay. If verified stop needs the program
  first, it builds the installation, and the relay joins it.
- **Verified stop leaves a place for the relay** between tmux and the harness, inside the run. If
  the relay dies, the run ends and is cleaned up like any other. Stopping a run never needs the
  relay's help.
- **Stopping a run never depends on** the server, a transcript, or a connection from outside the VM.

## The launch code

Features, declarative env, verified stop and the server's first slice all change how a session is
created, started and stopped. To avoid four rewrites colliding, changes to that code merge in this
order:

1. Features' open PRs, then declarative env (#1100).
2. Verified stop, step 1.
3. The terminal relay, which changes what a launch starts.
4. Client-server's session operations. If the relay is late, these may go first.

Design, tests on live sessions, and code outside the launch path can go ahead in parallel. Verified
stop shapes its reserve, launch, inspect and stop steps as typed operations, so that the server can
use them unchanged.

## Ways out of a run: a starting list

Verified stop, step 2 owns this list and brings it to the operator for approval. This is the saga
lead's starting point. Only the first route has been tried; the rest come from general knowledge of
Linux and must be tested.

- **The user's own service manager:** `systemd-run --user`, user services, timers and sockets, and
  lingering. An agent account did start a process outside its session's group this way.
- **Scheduled work:** cron, `at`, and anything a login shell or profile starts later.
- **Another session's processes:** a tmux server, shell or agent under the same account that can be
  told, or tricked, to run something.
- **Shared background programs:** a harness daemon, language server, build daemon or container
  engine that starts work for whoever asks.
- **A new login:** SSH back to the same VM, `su`, `sudo` where it is granted, or `machinectl shell`.
- **Service activation:** D-Bus or socket-activated services that start on request.
- **Moving between groups:** writing to a control group the account is allowed to change.
- **Leaving something behind:** changed startup files, hooks or binaries that the next session runs.
  Stopping processes does not undo these.
- **Off the VM:** work started on another machine with the session's credentials. No VM-side stop
  can reach it.
