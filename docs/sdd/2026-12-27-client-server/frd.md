# Client and server

- Status: draft requirements for the operator's review, 2026-12-27. The operator owns this document.
- Saga: [next-steps](../2026-08-04-next-steps/target-state.md). This effort gates its lock.

## Outcome

Agentworks can run as a server on an always-on machine. The operator uses it from any client, work
continues when no client is connected, and other products can be given narrow access through an API.
The CLI still works without a server for anyone who chooses that.

## The model

`agw serve` runs the existing, fully functional CLI's operations behind an HTTP API. The same `agw`
can instead be a client of such a server. Both modes run the same operations.

```mermaid
flowchart LR
  A[agw as a client] -->|HTTP| S[agw serve]
  B[scripts and other products] -->|HTTP, scoped key| S
  U[a UI, later] -->|HTTP| S
  S --> D[(state and config)]
  S -->|SSH| V[VMs]
```

## Requirements

### Choosing a mode

- **R1. The choice is explicit and recorded.** An install is either local or remote, and config
  records which. The operator chooses by giving a server's endpoint or by asking for a local
  install. With no recorded choice, a command that needs state creates nothing, stops, and explains
  both choices. A missing endpoint never means local.
- **R2. Existing installs keep working.** An install that already has local state counts as local.
- **R3. No silent fallback.** When the server cannot be reached, a remote client fails and says so.
  It never uses local state instead.
- **R4. One owner of state.** While a server owns a set of state, no other process changes it. A
  local command aimed at that state is refused or sent to the server, never run beside it.

### Running operations

- **R5. Typed operations, not command lines.** The API exposes operations such as starting a
  session, with typed requests, results and errors. It does not run command lines sent by a client.
- **R6. Operations outlive the client.** Once accepted, an operation continues if the client
  disconnects. Any authorized client can find out how it is going or how it ended.
- **R7. Retries are safe.** Repeating a request after a lost connection does not repeat its effect.
- **R8. Questions reach the client.** Progress, warnings, confirmations and prompts from an
  operation reach the client that requested it. If that client cannot answer, the operation takes
  its safe outcome and reports why.
- **R9. The server serves many clients at once.** One client's settings, prompts and output never
  reach another.

### Configuration and access to VMs

- **R10. Config lives with the server.** In remote mode, resource definitions and config are managed
  on the server's machine, and local paths in them mean paths on that machine. Clients can read
  resources through the API. Editing or applying config from a client can come later.
- **R11. Attach goes through the server.** A client attaches to a session through the server, with
  no SSH key for the VM and no change to the VM when a client is added. If the connection or the
  server stops, the session keeps running and the client can attach again.

### Secrets

- **R12. A source says where it resolves.** Each secret source resolves on the server or on a
  client, and a secret follows its source. "Client" means the client that made the request. Naming
  specific clients is a possible later addition.
- **R13. The server can hold secrets in memory.** A resolved value may be cached for a limited time,
  with a default timeout and an opt-out per secret. The cache is never written to disk or logged,
  and is empty after a restart.
- **R14. Missing secrets fail clearly.** When an operation needs a client secret that is not cached
  and no client can supply it, it fails before changing anything and names the secret.

### Access for scripts and other products

- **R15. Scoped keys.** A key can do nothing except what it has been granted. A grant names an
  operation and what it applies to, and may set limits.
- **R16. Useful narrow grants.** The first release supports at least: reading session status,
  reading transcripts once they exist, and creating and deleting sessions without being able to
  configure them. For creation, the operator defines everything about the session in advance and the
  caller chooses only which definition to use. A key can be limited to deleting sessions it created.
- **R17. Some powers are never granted to a scoped key:** changing config, managing keys, attaching,
  and running commands. Each amounts to full control.
- **R18. Scoped keys never supply secrets** and are never prompted for one.
- **R19. Keys are manageable.** The operator can list, expire and revoke them, and each use is
  recorded.
- **R20. Changes are delivered reliably.** A connected product receives changes as a stream.
  Otherwise it can long-poll and acknowledge what it has handled, so a change it missed is delivered
  again. Agention's API is the model.
- **R21. A stable contract.** The API for other products is documented and versioned.

### Operating a server

- **R22. No assumptions about where it runs.** Agentworks documents what a server needs and leaves
  hosting to the operator. By default it accepts connections only from its own machine.
- **R23. Every request is authenticated,** including those from the server's own machine.
- **R24. Moving to a server is supported.** An operator can move an existing local install, with its
  state, config and access to its VMs, to a server without recreating VMs or sessions.
- **R25. Version mismatches are explained.** An `agw` client and server that cannot work together
  refuse and say which one to upgrade.

### Room for several users

- **R26.** One server serves one operator with many clients. To leave room for more people later,
  every key belongs to a named person, every operation records who asked for it, and authorization
  is checked in one place. Resources do not get owners yet.

## To be decided: instructions

The operator wants an outside product to be able to nudge a session that has stopped, by sending a
predefined message. The operator will supply the detail and expects it is likely to join the saga.
Nothing about it is designed here, and R15 to R19 must not foreclose it.

## Not in the first release

- A web or desktop UI. The API must be able to support one.
- Accounts, or resource ownership, for several people.
- API access for workloads that Agentworks itself manages.
- Consoles hosted on the server, and applying config from a client. Both are worth revisiting.

## Known consequences

- **ADR 0013 needs an amendment.** It treats the operator's workstation as the trust anchor for
  secrets. A server becomes a second trusted machine: it holds SSH access to every VM and, for a
  time, secret values.
- **VMs must be reachable from the server.** A VM that only one laptop can reach, such as a local
  Lima or WSL2 VM, stays with a local install on that laptop.
- **Tools that use the workstation's SSH config,** such as remote editors, do not work through R11
  alone.
- **Richer status depends on transcripts.** Status today says whether a session runs, not whether
  its agent is working or waiting. That observation belongs to the transcripts effort.

## Open questions for the operator

1. **Does the server act on its own?** This draft says it finishes the work it was asked to do and
   starts nothing by itself, such as restarting sessions after a VM reboot.
2. **What can a transcript-reading key see?** The recommendation is a choice per key, with messages
   only by default and tool output as an extra grant, because tool output is where secrets are most
   likely to appear. This can wait for the transcripts effort.
3. **What should happen to direct SSH tools in remote mode?** They could be left unsupported at
   first, or the server could offer a way to carry SSH.
