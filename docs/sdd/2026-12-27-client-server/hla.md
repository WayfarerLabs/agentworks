# Client and server: architecture

- Status: draft for the operator's review, 2026-12-27
- Requirements: [frd.md](frd.md). References such as R6 point there
- Code facts were read at `d09c3565e`. Timings were taken on a busy development VM

## Summary

Every `agw` command becomes a named **operation** with a typed request and result. In local mode the
CLI runs the operation itself, as today. In remote mode the CLI sends the request to a server and
plays back what the operation says and asks.

The server is a small HTTP process that runs **each operation in its own `agw` worker process**. It
handles everything that needs to outlive one operation: keys, the secret cache, the record of
operations, terminals, and the list of changes. It contains no VM or session logic.

```mermaid
flowchart LR
  C[agw client] -->|requests, answers, terminal| S
  P[other products] -->|scoped key| S
  subgraph M[server machine]
    S[agw serve] --> W1[worker: create session]
    S --> W2[worker: attach]
    S -->|on a timer| W3[worker: observe]
    S --> R[(server.db)]
    W1 --> D[(agentworks.db)]
    W3 --> D
  end
  W1 -->|SSH| V[VMs]
  W2 -->|SSH| V
  W3 -->|SSH| V
```

## Decisions

### D1. One worker process per operation (R6, R9)

Agentworks is written as a program that does one thing and exits. Running many operations inside one
server process would break assumptions throughout the code:

- The output handler and the non-interactive setting are global to the process.
- Four places ask whether this process's own keyboard is a terminal to decide if a secret can be
  prompted for.
- Interrupt handling, which protects cleanup, does nothing outside a process's main thread.
- A database object belongs to one thread, and config loading can end the process.

Several processes side by side already work. Native locks and the database are built for that, and
two `agw` commands can run at once today. A terminal needs a child process in any case. So the
server starts one worker for each operation, and each worker gets a clean process, its own database
connection, and the interrupt handling the code already has.

The cost is start-up time: importing the CLI took 0.3 to 0.4 seconds, which every `agw` command
already pays. Reads go through workers too. If start-up becomes a problem, the server can keep a few
started workers waiting; the first release does not.

**Rejected:** making the package safe for concurrent use in one process. It is a much larger change
across code that works, and one operation's crash could take the others with it.

### D2. A catalog of operations (R5)

An operation is a name, a Pydantic request model, a result model, and the manager function that does
the work. The CLI turns arguments into a request, runs the operation locally or remotely, and prints
the result. This is the main refactoring, and it can land one command family at a time.

- Selection and confirmation logic that sits in CLI commands today moves into the operation, so both
  modes behave alike.
- Operations that change things return a typed result. Most return nothing today.
- Errors keep their class, message, entity and hint, and gain a stable code, so a client can show
  and handle them as if they were raised locally.
- A command with no remote form says so and names the reason. See D9.

### D3. The operation conversation (R8)

Business logic already reports through one interface, `OutputHandler`, which covers messages with
roles, progress, confirmations, choices and prompts. In a worker, that interface writes events to
the server and reads answers back. The client feeds the events to its own handler, so output looks
the same as in local mode.

- **Colors and layout stay on the client.** Events carry meaning, not terminal codes. One helper
  that puts color inside a message today has to change.
- **Raw output is separate.** Session logs and `vm exec` write bytes, so they use the byte stream in
  D6.
- **Questions carry an ID, and only the requesting client may answer.** If it disconnects or is not
  interactive, the worker takes the non-interactive path: a confirmation is declined, and a prompt
  fails with an error that says what was needed.
- **"Can I ask?" becomes a property of the request.** The checks on the process's keyboard are
  replaced by it. This is a fix local mode also benefits from.

### D4. The record of operations (R6, R7)

The server keeps its own SQLite file, `server.db`, apart from `agentworks.db`, so local installs
carry none of it. For each operation it stores the ID, who asked, the request without secret values,
the state, the result, and the events for a limited time.

- The client chooses the operation ID. Sending the same ID and request again returns the existing
  operation. The same ID with a different request is refused.
- A client that reconnects continues from the last event it saw.
- Only the server process writes `server.db`. Workers report over a private pipe.
- Cancelling an operation, and stopping the server, use the interrupt and cleanup path that Ctrl-C
  uses today. **A worker also takes that path when its pipe to the server closes,** so a server
  crash leaves nothing running unseen.
- If the server or its machine dies, an operation that was running is marked **interrupted, outcome
  unknown**. It is never retried automatically. The operator inspects the resource, as after a
  killed command today.
- Conflicting operations are refused by the existing locks, naming what holds them. The server adds
  no queue.

### D5. Secrets (R12, R13, R14, R18)

A secret source gains one setting: `resolve_on`, `server` or `client`. Prompt sources are always
`client`. A served install must state it for every other source, and `agw serve` refuses to start
until it does. A default would turn a laptop-only source into a server lookup that fails. In local
mode the setting has no effect.

```mermaid
sequenceDiagram
  participant W as worker
  participant S as server
  participant C as requesting client
  W->>S: need secrets X, Y and Z
  S-->>W: X, from the cache
  S->>C: resolve Y from a client source
  C-->>S: Y
  S-->>W: Y
  W->>W: resolve Z from a server source
  W-->>S: Z, to cache
```

- **All of an operation's secrets are requested together,** before it changes anything, as the
  existing resolver already does. The operator sees one set of prompts, not a trickle.
- **The existing source order still decides.** Moving a source to the client changes where a lookup
  runs, not which source wins.
- **The cache lives only in the server's memory.** Each entry has a deadline. A secret can opt out.
  Changing a secret's sources or mapping makes its old entry unusable.
- **The client defines its own sources.** For a client source, the server's config holds only the
  name. The client's config says what that name means, such as which 1Password account and vault.
  The server sends the source name and the item to look up, and the client refuses anything outside
  what it defined. A compromised server therefore cannot read the rest of the operator's vault.
- **A request from a scoped key** can use server sources and the cache, and nothing else.

Values travel between worker and server over the private pipe, never in arguments, the environment,
a file, an event or a log.

### D6. Terminals go through the server (R11)

An interactive operation begins as an ordinary one, so starting a VM or asking for a secret works as
in D3. When it is ready for the terminal, the client opens a WebSocket for it. The server runs the
worker on a pseudo-terminal. The worker runs today's attach code unchanged, SSH included. The server
copies bytes between that terminal and the client over a WebSocket, and passes on window size
changes and the exit code. The client puts the operator's own terminal in raw mode, as SSH does now.

This one path serves sessions, consoles and shells, and later a UI. If the connection drops, the
worker's SSH ends as it would today and tmux keeps the session running. `vm exec` and logs use the
same connection without a pseudo-terminal, so output and errors stay separate. The server never
records terminal bytes.

The server needs a POSIX system for this, so it runs on Linux or macOS in the first release. Clients
can run on any platform `agw` supports.

### D7. Noticing changes (R20, R27)

On a timer, the server starts an ordinary worker that observes sessions, using the existing batched
check that costs about one SSH request per VM. The server compares the result with the last one and
adds what changed to a numbered list in `server.db`. Changes made by operations join the same list.

- A consumer opens a stream from the last number it handled, or long-polls and acknowledges. Both
  read the same list, so switching between them loses nothing.
- Each consumer sees only what its grants allow.
- Entries are kept for a limited time. A consumer that falls further behind is told there is a gap
  and reads current state instead.
- **Unknown is not stopped.** Losing contact with a VM is reported as that, never as its sessions
  ending.
- Observing never starts a VM and changes nothing.
- **Status answers come from the last observation** and say when it was made. A client can ask for a
  fresh check.

Polling means a stopped session is noticed within one interval, not at once. Harness status can
later write to the same list without changing its consumers. Status is therefore an object with room
for more fields, not a single word.

### D8. Keys and grants (R15 to R19, R23, R26)

A new resource kind, `api-client`, declares a named client: the person it belongs to and its grants.
Grants are reviewed and versioned like other config. The key itself is issued by a command, shown
once, and stored only as a hash in `server.db`, with its expiry. A client keeps its key in a file
that only its user can read, or in a secret source, never in its config file.

- **Limits.** A grant can cap how many live sessions the key has created and how often it may be
  used.
- **Removing an `api-client` revokes its keys.** Declaring the same name again needs a new key.
- **Each use is recorded** with the operation it started. Refused uses are recorded too.
- **Full access** is a separate marking for the operator's own `agw` clients. It is needed for every
  operation that is not grantable: config, keys, terminals and commands.
- **A second kind, `session-preset`,** fixes the VM, workspace, agent and template for sessions that
  a scoped key creates. The caller sends only the preset's name. The server generates the session's
  name.
- **"Sessions this key created"** is recorded by session UUID, so a reused name never grants access.
- **All checks happen in one function** in the server, before a worker starts. The default is
  refusal.
- **Room for instructions.** If sending predefined messages is added, it is its own grant. It is
  never implied by, or a form of, permission to send free text.
- The first key is made on the server's machine, where access to the files already implies control.

### D9. Local, remote and served installs (R1 to R4, R10, R24)

Config records the mode. An existing state database with no recorded mode means local. With neither,
commands that need state stop and explain the two choices. A remote client that cannot reach its
server fails and never uses local state. `agw config` and `agw doctor` show the mode.

`agw serve` marks its state as owned by the server, and the mark stays while the server is stopped.
Local operations on that state are refused with a pointer to the server. An explicit command
releases it. Workers use a separate internal entry point that only runs with the server's pipe
attached. The mark prevents accidents; it is not a security boundary against someone with access to
the files. Issuing keys is the one local command that works on served state, and it changes only
`server.db`. On the server's machine, the operator's own `agw` is an ordinary client.

Commands that act on local files, such as editing config, work on the server's machine and are
refused remotely. So are these, in the first release:

| Command                        | Why                                   |
| ------------------------------ | ------------------------------------- |
| `vm scp`, `agent scp`          | Need file transfer through the server |
| `vm port-forward`              | Needs a second kind of tunnel         |
| Native VM shell                | Runs on the platform's own machine    |
| Opening a workspace in VS Code | Needs direct SSH from the client      |

Shell completion of names asks the server and gives up quickly if it does not answer.

**Moving an install** copies the state, config, trusted host keys and the SSH key the VMs already
accept, or installs a new key on each VM. Copying is simpler and changes no VM, but the key then
exists in two places until the old copy is deleted. The guide must say so.

### D10. The HTTP API (R20 to R23, R25)

- **One API, two promises.** A small documented part is versioned and stable for other products:
  status, session create and delete, changes, and transcripts when they exist. The rest serves `agw`
  itself and requires the client and server to be the same release. The client checks this first and
  says which side to upgrade.
- **Plain web technology:** JSON requests, server-sent events for streams, and WebSockets for
  terminals. Request and response schemas come from the same Pydantic models as the operations.
- **Listens on the local machine only** unless told otherwise. Agentworks does not manage
  certificates. A client refuses to send a key over unencrypted HTTP to another machine unless its
  config says the network is already protected.
- **The server's web libraries are an optional install,** so CLI-only users do not carry them.

## Order of work

1. **One slice, end to end.** Session operations through the catalog, a server, workers, and a
   remote client with a terminal. This carries the early proofs below, on an unmerged branch, before
   the design is spread across the code.
2. **The catalog, for every command family.** Local mode gains typed results and errors. One family
   per PR, finishing the whole set before moving on.
3. **Server and remote CLI:** the conversation, terminals, the operation record, install modes and
   full-access keys, with server-side secrets.
4. **Client secrets and the cache.**
5. **Changes, scoped keys and presets,** which is what other products need.
6. **Moving an install,** the ADR changes, guides and live acceptance.

From step 3 the server is documented as experimental, with what it does not do yet. Step 5 can come
before step 4 if other products need it sooner.

## Early proofs

These could change the design, so they come first:

- **A terminal through a WebSocket** must feel right in daily use with Claude Code and Codex:
  latency, paste, resize, and mouse input.
- **A worker or server killed at a bad moment** must leave no more damage than a killed `agw`
  command does today, and no worker still running.
- **An install moved to another machine** must reach its existing VMs and sessions.

## Risks

- **Step 2 touches every command.** It is large and mechanical, and it can collide with other work
  in flight. Moving one family per PR keeps each reviewable.
- **The server is a high-value target.** It holds SSH access to every VM and cached secrets. ADR
  0013 must say so plainly.
- **"Before changing anything" in R14 is stricter than today.** Some operations start a VM before
  they resolve the rest of their secrets. The detailed design must request them all first, or bring
  the exception back to the operator.
- **Client sources need their tools on the client,** such as the 1Password CLI, and the matching
  Agentworks plugin enabled there.

## ADR and guide changes

- **ADR 0013:** the server becomes a second trusted machine that can hold secret values in memory.
- **A new ADR** for the worker-per-operation server and its trust boundary.
- **The desired-runtime-state guide** says there is no background process. It must change when
  observation lands, along with the CLI reference.

## Questions for the operator

1. **Is a small amount of config on each client acceptable?** A client that supplies secrets must
   define its own sources, such as which vault may be read. That keeps a compromised server away
   from the rest of the vault, but it is an exception to clients having no config.
2. **How long should cached secrets last by default?** The recommendation is 12 hours, so that a
   value supplied in the morning covers the day.
3. **How quickly must a stopped session be noticed?** The recommendation is to check every 30
   seconds.
