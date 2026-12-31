# Client and server: architecture

- Status: proposed, 2026-12-28. The effort's own lead writes the plan.
- Requirements: [frd.md](frd.md). References such as R6 point there
- Code facts were read on `main` at `ae5128f0d`. Timings were taken on a busy development VM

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

An operation is a name, a Pydantic request model, and the manager function that does the work. The
CLI turns arguments into a request, runs it locally or remotely, and shows the result.

- **Command families move one at a time, as each becomes usable remotely.** Converting all of the
  roughly 90 commands first would reshape them around a design not yet proven. A command that has
  not moved says so in remote mode.
- **A result is "done" or an error** unless something reads more. Operations in the stable API, and
  commands that already produce JSON, get a result model.
- Selection and confirmation logic that sits in CLI commands today moves into the operation, so both
  modes behave alike.
- Errors keep their class, message, entity and hint, so a client can show and handle them as if they
  were raised locally. Errors in the stable API also carry a stable code.

### D3. The operation conversation (R8)

Business logic already reports through one interface, `OutputHandler`, which covers messages with
roles, progress, confirmations, choices and prompts. In a worker, that interface writes events to
the server and reads answers back. The client feeds the events to its own handler, so output looks
the same as in local mode.

- **Colors and layout stay on the client.** Events carry meaning, not terminal codes. One helper
  that puts color inside a message today has to change.
- **Raw output is separate.** Session logs and `vm exec` write bytes, so they use the byte stream in
  D6.
- **Questions carry an ID, and only the key that made the request may answer.** A client that drops
  off briefly can reconnect and answer. After a short grace period, or if the client is not
  interactive, the worker takes the non-interactive path: a confirmation is declined, and a prompt
  fails with an error that says what was needed.
- **"Can I ask?" becomes a property of the request.** The checks on the process's keyboard are
  replaced by it. This is a fix local mode also benefits from.

### D4. The record of operations (R6, R7)

The server keeps its own SQLite file, `server.db`, readable only by its user and apart from
`agentworks.db`. Only the server process writes it.

- **Each operation** stores its ID, the key that asked, a digest of the request, its state, and its
  final result or error. The request itself is not stored, because the operator may have typed a
  secret into it.
- **The client chooses the ID,** which is private to its key. The same ID and request returns the
  existing operation. The same ID with a different request is refused. Records outlive the
  documented time for retrying, and an ID older than that is refused, never run again.
- **Progress events stay in memory** and pass through the worker's secret redaction first. A client
  that reconnects continues from the last one it saw. A server restart loses them but not the
  outcome. Scoped keys see an operation's state and result, never its messages.
- **The record is written before the worker starts.** If that fails, for example on a full disk, the
  operation is refused.
- **Conflicting operations** are refused by the existing locks, naming what holds them. The server
  adds no queue.

**Stopping a worker.** Today Ctrl-C reaches a command's whole process group, and only some code
cleans up after other signals. An experiment showed that a worker can ignore an interrupt, leave a
child running, or fail its cleanup because its pipe has closed. So:

- Each worker runs in its own process group, starts with interrupts enabled, and turns termination
  and a lost server pipe into the same interrupt for its whole life. Writing to a lost pipe never
  fails.
- To cancel or shut down, the server interrupts the group, waits for a stated time, then kills it.
- After a crash, a new server first stops any workers left behind, then marks their operations
  **interrupted, outcome unknown**. They are never retried automatically.
- Worker and server check that they are the same version. After an upgrade, the server refuses new
  work and asks to be restarted.

### D5. Secrets (R12, R13, R14, R18)

Secrets, sources and their mappings are defined only on the server. A source gains one setting,
`resolve_on`, which is `server` or `client`. Prompt sources are always `client`. A served install
must state it for every other source, and the server refuses to start until it does: a default would
turn a source that only works on a laptop into a server lookup that fails.

A client opts in to resolving secrets, per backend, in its own settings beside the server's address.
It defines no sources and no mappings. Prompts need no opt-in.

```mermaid
sequenceDiagram
  participant W as worker
  participant S as server
  participant C as requesting client
  W->>S: need secrets X and Y
  S-->>W: X, from the cache
  S->>C: resolve Y from a client source
  C-->>S: Y
  S-->>W: Y, now cached
```

- **What the client receives** is the source's backend and settings, and the item to look up. It
  runs that lookup with its own copy of the backend, and refuses a backend it has not opted in to.
- **The client shows each lookup** as it happens, naming the secret and the item.
- **All of an operation's secrets are requested together.** The operator sees one set of prompts.
- **The existing source order still decides** which source wins.
- **The cache holds only values that came from a client,** in the server's memory. Each has a
  deadline, measured on a clock that setting the time cannot move. A secret can opt out, a command
  clears the cache, and changing a secret's sources or mapping makes its entry unusable. The server
  can always resolve its own sources again, so it does not cache them.
- **Scoped keys** can use server sources, and cached values for secrets that the operator's own
  preset needs. When such a value has expired, the operation fails and names the secret.

Values travel between worker and server over the private pipe, never in arguments, the environment,
a file, an event or a log.

### D6. Terminals go through the server (R11)

An interactive operation begins as an ordinary one, so starting a VM or asking for a secret works as
in D3. When it is ready for the terminal, the client opens a WebSocket for it. The server runs the
worker on a pseudo-terminal. The worker runs today's attach code unchanged, SSH included. The server
copies bytes between that terminal and the client over a WebSocket, and passes on window size
changes and the exit code. The client puts the operator's own terminal in raw mode, as SSH does now.

The connection is checked regularly, so a sleeping laptop is dropped rather than left attached and
holding the window size. A slow client slows the terminal instead of filling the server's memory,
and a client that never opens its terminal times out.

This one path serves sessions, consoles and shells, and later a UI. If the connection drops, the
worker's SSH ends as it would today and tmux keeps the session running. `vm exec` and logs use the
same connection without a pseudo-terminal, so output and errors stay separate. The server never
records terminal bytes.

The server needs a POSIX system for this, so it runs on Linux or macOS in the first release. Clients
can run on any platform `agw` supports.

### D7. Noticing changes (R20, R27)

On a timer, the server starts an ordinary worker that observes sessions, using the existing batched
check that costs about one SSH request per VM. The server compares what it finds, together with the
stored state, against the last picture it saved in `server.db`. Every difference becomes one entry
in a numbered list.

This comparison is the only source of entries. Finishing an operation triggers one straight away, so
a change is neither missed after a crash nor reported twice.

- **A consumer** opens a stream from the last number it handled, or long-polls. Asking with a number
  acknowledges everything up to it. The server remembers that number for each key, so a consumer
  that lost its place can resume.
- Each consumer sees only what its grants allow.
- Entries are kept for a limited time. A consumer that falls further behind is told there is a gap
  and reads current state instead.
- **Entries name the session by UUID and run,** so a session that restarted between two checks, or
  was recreated under the same name, is not mistaken for the old one.
- **Unknown is not stopped.** Losing contact with a VM is reported as that. So is a server that
  cannot authenticate to it.
- One observation runs at a time. Results for a session that an operation touched meanwhile are
  thrown away.
- Observing never starts a VM and changes nothing.
- **Status answers come from the last observation** and say when it was made. A client can ask for a
  fresh check.

Polling means a stopped session is noticed within one interval, not at once. Harness status, such as
an agent that has ended its turn or is waiting at a permission prompt, later feeds the same
comparison. Status is therefore an object with room for more fields, not a single word. It carries
the run, where each fact came from and when, and says when a fact is unsupported, missing or out of
date. Its reasons are short and never include prompt text, tool output or terminal contents, so a
status grant reveals no part of a transcript.

### D8. Keys and grants (R15 to R19, R23, R26)

A new resource kind, `api-client`, declares a named client: the person it belongs to and its grants.
Grants are reviewed and versioned like other config. The key is issued by a command, shown once, and
stored only as a hash in `server.db`, with its expiry. A client keeps a scoped key in a file that
only its user can read.

**The operator's own clients sign in instead of holding a key** (operator, 2026-12-28). Full access
opens terminals on every VM through an unlocked server, so a lasting copy of it would be worth as
much as the SSH key. The operator asked for the usual practice of high-risk services, where you stay
signed in while you use them:

- **`agw login`** opens a browser, and the operator approves with a passkey. On a machine with no
  browser, it shows a code to approve from another device. The first passkey is registered from the
  server's own machine.
- **The client gets two tokens.** An access token lasts minutes and goes with each request. A
  refresh token gets a new access token without asking the operator.
- **Each refresh replaces the refresh token.** If an old one is ever used again, someone has a copy,
  so the server ends that sign-in at once.
- **A sign-in ends after a week without use,** and the operator signs in again. Using it keeps it
  alive. `agw logout`, or revoking the sign-in from another client, ends it at once.
- **Products keep scoped keys,** since they cannot sign in. A scoped key can never open a terminal.
- The client keeps its tokens in a file that only its user can read. The page is the server's only
  browser page and needs the server's proper name and certificate, which network access already
  requires.

The server's unlock (D11) stays separate. Signing in says who is asking, and unlocking lets the
server use its SSH key after a restart.

- **Which sessions a grant covers** (operator, 2026-12-28). Most grants can cover all sessions or a
  fixed list. The first release starts with all sessions, the main use, such as a connected product
  reading the status of every session. A fixed list can follow without changing the grant's shape,
  and so can later selectors the operator has in mind, such as a name pattern like `ifc-*` or
  labels. A selector is matched when a request is checked, so a session that later matches it is
  covered, unlike a fixed list, which names sessions by UUID.
- **Creating sessions.** The grant itself lists named presets. Each fixes the VM, workspace, agent
  and template. The caller sends only a preset's name, and the server generates the session's name.
- **Limits.** A grant caps how many sessions created by the key may exist at once, running or
  stopped.
- **"Sessions this key created"** is recorded by session UUID, so a reused name never grants access.
- **Deleting** never overrides a refusal that would need the operator's confirmation.
- **Full access** belongs to the operator's signed-in `agw` clients. It is needed for every
  operation that is not grantable: config, keys, terminals and commands.
- **All checks happen in one function** in the server, before a worker starts. The default is
  refusal, and unknown fields in a request are refused.
- **Config changes.** A worker reads and validates config, and hands the grants to the server as
  data. The server notices an edited file within seconds. If the new config is invalid, it keeps the
  last valid grants and says so. Removing an `api-client` revokes its keys, and declaring the name
  again needs a new key. A command also revokes a key at once. Revoking ends the key's open streams
  and long polls, and drops anything queued for it.
- **Each use is an operation record.** A refused use is recorded as a refused operation.
- **Room for instructions.** If sending predefined messages is added, it is its own grant. It is
  never implied by, or a form of, permission to send free text.
- Keys are issued through the running server, on its own machine.

### D9. Local, remote and served installs (R1 to R4, R10, R24)

Config records one of three modes: `local`, `remote` or `served`. An existing state database with no
recorded mode means local. With neither, commands that need state stop and explain the choices. A
remote client that cannot reach its server fails and never uses local state. `agw doctor` shows the
mode.

A machine in remote mode can also have a local install, for VMs only it can reach. A command uses it
only when told to by a flag or environment variable.

In `served` mode only `agw serve` and its workers may use the state. Other local commands are
refused and point to the server. The server holds a lock for its whole life, so two cannot run on
one state. Workers use an internal entry point that only runs with the server's pipe attached. This
prevents accidents; it is not a security boundary against someone with access to the files. On the
server's machine, the operator's own `agw` is an ordinary client.

Commands that act on local files, such as editing config, work on the server's machine and are
refused remotely. So are these, in the first release:

| Command                        | Why                                   |
| ------------------------------ | ------------------------------------- |
| `vm scp`, `agent scp`          | Need file transfer through the server |
| `vm port-forward`              | Needs a second kind of tunnel         |
| Native VM shell                | Runs on the platform's own machine    |
| Opening a workspace in VS Code | Needs direct SSH from the client      |

Shell completion of names asks the server and gives up quickly if it does not answer.

**Moving an install** copies the state, config and trusted host keys, and gives the server its own
SSH key, installed on each VM from the old machine. A password on that key is optional; see D11. The
last step switches the old install to remote mode, because locks do not reach across machines and
two installs must never manage the same VMs.

**Plugins** run in workers, on the server. The exception is a secret backend that a client source
uses, which runs on that client. The plugin contract itself does not change.

### D10. The HTTP API (R20 to R23, R25)

- **One API, two promises.** A small documented part is versioned and stable for other products:
  status, session create and delete, and changes. The rest serves `agw` itself and requires the
  client and server to be the same release. The version check belongs to the stable part, so an old
  client can understand the refusal.
- **Plain web technology:** JSON requests, server-sent events for streams, and WebSockets for
  terminals.
- **By default the server listens on a Unix socket** in a directory only its user can open. A port
  on the local machine would be open to every user of that machine, and another program could take
  the port while the server is down and collect keys.
- **Over a network it requires TLS.** The operator supplies a certificate, or puts a proxy they
  already trust in front of the socket. A client refuses to send its key without TLS.
- **Browsers get no special trust.** The key is accepted only in the authorization header, never in
  a cookie or an address. Unlisted host names and origins are refused, for WebSockets too.
- **Text from a VM is untrusted.** Clients remove control characters from messages before showing
  them.
- **The server's web libraries are an optional install,** so CLI-only users do not carry them.

### D11. A server whose SSH keys can have a password (R28)

A password on an SSH key is optional, and it alone decides how the server starts. With no password
the server starts ready. With one it starts locked. There is no separate setting.

Every SSH connection runs without prompting, so a protected key works only while an SSH agent holds
it. The server runs a private agent of its own.

- **While locked,** the server accepts connections and says it is locked. It refuses operations that
  need a locked key, reports the status of the sessions behind it as unknown, and adds "server
  locked" to the change list, so a connected product can tell the operator.
- **`agw server unlock`** from any full-access client sends the password over the encrypted
  connection. The server loads the key into its agent, forgets the password, and starts observing.
  Nobody enters it again until the server restarts or is locked.
- **The agent holds the key, and nothing holds the password.** Keeping the password instead would
  mean handing it to every SSH process. The agent makes signatures and has no request that returns
  the key.
- `agw server lock`, or stopping the server, empties the agent and the secret cache.
- An operator who already runs an SSH agent on that machine can point the server at it instead.

**Every key pair the server uses works this way.** Today that is one key pair for all VMs, but
unlock does not assume so. It covers each protected key, in any format the installed OpenSSH can
load, and tries one password on all of them before asking for another. A key that is still locked
blocks only the VMs that need it. A hardware key that wants a touch for each connection does not
suit an unattended server, and the guide says so. A local install keeps using the operator's own SSH
agent.

**No password is a supported choice, made knowingly.** Moving an install asks for a password and
accepts none after saying what that means. `agw doctor` reports a server key without one.

**What a password protects.** It protects the key file: a copied file, a backup, a stolen disk, or
malware that collects files, as long as the password is strong enough to resist guessing. It does
not stop code running as the server's user while the server is unlocked. That code can use the
agent, and could capture the next password. So the guide recommends a separate account for the
server, used for nothing else: no development, no package installs, no browsing.

With a password, a reboot stops all remote work until someone unlocks the server. Sessions on the
VMs keep running.

## Order of work

1. **One slice, end to end,** on an unmerged branch: session operations, a server, workers and a
   remote client with a terminal. It carries the early proofs below.
2. **Server and remote CLI for sessions,** then the other command families one at a time. This
   includes the operation record, install modes, sign-in, terminals and unlocking, with server-side
   secrets.
3. **Changes and scoped keys,** which is what other products need first.
4. **Client secrets and the cache.**
5. **Moving an install,** the ADR changes, guides and live acceptance.

From step 2 the server is documented as experimental, with what it does not do yet. **The first
release is all five steps.** By then every command either works remotely or is in the D9 table,
because on a served install there is no other way to run it.

## Done when

On live VMs, with a server on one machine and `agw` on another:

- The operator starts a session, attaches, closes the laptop, and attaches again from a second
  client.
- A session that stops is reported to a connected product, and to one that reconnects later.
- A scoped key creates and deletes its own session, and is refused everything else.
- A secret held only on a client is used, cached, and named clearly once it has expired.
- Killing the server during an operation leaves no worker running and an honest record.
- With a password on its key, a restarted server says it is locked, and one unlock from a client
  restores it. Without one, it starts ready.
- An existing install has been moved, and its VMs and sessions still work.

## Early proofs

These could change the design, so they come first:

- **A terminal through a WebSocket** must feel right in daily use with Claude Code and Codex:
  latency, paste, resize, and mouse input.
- **A worker or server killed at a bad moment** must leave no more damage than a killed `agw`
  command does today, and no worker still running.
- **An install moved to another machine** must reach its existing VMs and sessions.
- **Command start-up and name completion** through a worker must be quick enough for daily use.

## Risks

- **Every command family is touched before the first release.** It can collide with other work in
  flight, especially verified session stop, features and declarative env, which change the same
  session launch code. The saga's order says who goes first.
- **The server is a high-value target.** It holds SSH access to every VM, and cached secrets in
  memory. A compromised server could also ask an opted-in client for any item that client's vault
  login can read. The opt-in, the visible lookups, and a vault login limited to what Agentworks
  needs all reduce that. None of them removes it.
- **R14 is stricter than today.** Some operations record what the operator wants, or start a VM,
  before they resolve every secret. The detailed design must resolve client secrets first. Otherwise
  R14 goes back to the operator.
- **Client sources need their tools on the client,** such as the 1Password CLI and the matching
  Agentworks plugin.

## ADR and guide changes

- **ADR 0013:** the server becomes a second trusted machine that can hold secret values in memory.
- **A new ADR** for the worker-per-operation server and its trust boundary.
- **The desired-runtime-state guide** says there is no background process. It must change when
  observation lands, along with the CLI reference.

## Defaults the operator can change

Cached secrets last 12 hours, sessions are checked every 30 seconds, and a sign-in ends after a week
without use.
