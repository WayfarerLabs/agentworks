# Files config: high-level architecture

Status: locked ([locked.md](./locked.md)). Merged with the design in #968, and amended in #1046 to
match the build. The [FRD](./frd.md) is accepted (2026-11-28). "Today" below describes the code at
`442c17a15` (0.21.0).

## Today

A secret reaches a VM only through `env`. Each of the VM, admin, agent, workspace and session
templates carries an `env` table (`env/entry.py:136`, merged by key with whole-entry replacement),
whose entries are plaintext values or `{secret: name}` references. Nothing writes `env` to the VM at
create or reinit: a session composes it at each shell-open from the scopes around it
(`env/merge.py`, `env/compose.py`), and secrets travel in the request (ADR 0026). ADR 0013's
decision is that no secret material rests on the VM.

Setup already writes files on the VM, through mechanisms files can reuse:

- **The guest file program** (`execution/files.py`): `stat`, compare-and-publish `write_if`, `write`
  with owner, group and mode, `remove_if`, `ensure_directory` and `prune_empty_parents`. Content and
  digests travel on stdin, never on a command line or in the operation log, and nothing is read or
  written through a symbolic link.
- **Owned artifact publication** (`artifacts/publication.py`): records the files it writes, retires
  them with `remove_if` against the recorded digest, and checkpoints after each change. It adopts a
  matching foreign file and skips a differing one; files adopt a matching file too, but refuse a
  differing one (R4).
- **Confinement** (`artifacts/native/layout.py`): a harness tool home must resolve, by physical path
  observed on the guest, strictly beneath its account's home.
- **Applied state** (`db/instance_state.py`): typed, versioned applied-state slices per owner, VM
  slices with distinct `vm` and `admin` components. No declaration has pending-change reporting
  today; harness setup and artifacts report staleness only at session launch or through
  `agw artifact show`.

## Shape

`files` is a core operation, like `env`, applied at each scope that declares it: VM, admin, agent
and workspace. It is not a capability: there is no implementation to select and nothing to activate,
and since facets belong to capabilities, files have no facets and no deferral. Its places parallel
the harness facets where that helps: admin and agent share one account-home shape, as they share the
`user` facet.

```mermaid
flowchart LR
  T[Templates and instance spec] -->|merge by key| D[Declared set]
  D -->|compare| P[Pending changes]
  A[Applied set] -->|compare| P
  D -->|resolve secrets and sources, before the lock| R[Resolved contents]
  R -->|scope setup, under its lock| W[Write and retire on the VM]
  W -->|checkpoint| A
```

Four pieces, each with one job:

1. **Declaration.** A `files` table on the four scopes' templates and instance specs.
2. **Application.** One step early in each scope's setup that makes the scope's place match its
   declared set, recording what it wrote.
3. **The applied set.** What the last application wrote, as references, never values.
4. **Comparison.** Declared set against applied set, giving pending changes for inspection and a
   once-per-command warning.

Pieces 3 and 4 are generic over the kind of declaration (R10), so `env` can later record an applied
set of its own and reuse the comparison and the warning.

## Declaration

`files` is a table keyed by destination path, on `VMTemplate`, `AdminConfig`, `AgentTemplate` and
`WorkspaceTemplate`, with the same layer merge as `env` (by key, each entry replaced whole). Like
`env`, it needs explicit handling in `merge_resolved_template_layer` and admin's `_merge_template`.

Each entry has exactly one content form:

| Form     | Content                                                          | Content kind | Recorded reference                             |
| -------- | ---------------------------------------------------------------- | ------------ | ---------------------------------------------- |
| `text`   | literal text, with no interpolation                              | `plaintext`  | SHA-256 of the text                            |
| `secret` | a declared secret, resolved through the configured sources       | `secret`     | the secret's name                              |
| `source` | a workstation file or a Git reference, as agent artifacts accept | `source`     | the source and the digest of the bytes written |

A `secret` entry is a graph edge like an `env` secret (`env_references`), so it auto-declares, and
the command registers it by name with the resolver that resolves the scope's setup secrets. A
workspace takes `text` and `source` only: a `secret` entry there is refused when the declaration
loads, and the message points to `env` or an agent or admin file instead (R1).

**Paths are checked when the declaration loads** (R3), with the rules of
`sources.normalize_destination`: no empty, `.` or `..` component and no `~user`.

| Scope     | Path form                      | Also refused                                                                                                                    |
| --------- | ------------------------------ | ------------------------------------------------------------------------------------------------------------------------------- |
| VM        | absolute                       | beneath `/home` or `/root`, inside Agentworks' own trees, or a system file its setup rewrites or removes, `/etc/fstab` included |
| Admin     | relative to the account home   | a leading `~`, a home file Agentworks' setup rewrites or removes, or a session's skill package name (`agw-s-...`)               |
| Agent     | relative to the account home   | as admin                                                                                                                        |
| Workspace | relative to the workspace root | a clone file Agentworks' setup rewrites (`.git/config`, `.git/info/exclude`)                                                    |

The setup-written lists guard the major collisions, not every path some Agentworks code touches; the
LLD names them. Paths are checked twice: at load, and where they land on the VM. The workspaces root
comes from config; the existing workspaces and the admin's sudoers grant from the VM's rows; the
selected APT source lists from the VM's resolved setup; and an account's dotfiles destination, an
admin checkout outside the home included, is rendered from its declaration. So a VM path, or an
account path that is, holds or lies inside that destination, is checked where it lands, and paths
harness setup and artifact publication choose while they run are guarded there. A scope's merged
layers may not declare a path and another beneath it, since one path cannot be both a file and a
directory; that is refused before anything is written, naming both paths and their layers (repair
holds it, as below).

**Modes** default by scope, and an entry may declare its own `mode`, which its owner must be able to
read; a secret's stays owner-only, and a workspace file's must be one the workspace ACL keeps.
Owners are fixed by scope. The defaults:

| Scope     | Owner and group                    | Mode                  |
| --------- | ---------------------------------- | --------------------- |
| VM        | root, root                         | `0644`; secret `0600` |
| Admin     | the admin                          | `0600`                |
| Agent     | the agent                          | `0600`                |
| Workspace | the admin, the workspace row group | `0660`                |

A VM secret file is root's alone. A secret every agent needs is declared on each agent, since a file
every agent can read is a weaker boundary than one per account; the secrets guide topic says so.

Missing parent directories are created with the scope's directory mode. Removing a file leaves its
parent directories in place. A workspace file lands where it is declared, inside a Git clone or not;
Agentworks does not exclude it from Git. After its writes, the workspace's files step asks the
clone's Git, as the admin who owns the clone, which of the paths it wrote are ignored, and warns,
naming each one that is not; any Git failure means no warning, never a refusal (R3).

## Application

Each scope's setup gets one files step, placed as soon as the scope's place exists and before
anything that might use the files (R2):

| Operation                      | Where the step runs                                                           | Writes as       |
| ------------------------------ | ----------------------------------------------------------------------------- | --------------- |
| `vm create`, `vm reinit`       | VM files, then admin files, at the start of Phase B                           | root; the admin |
| `agent create`, `agent reinit` | at the start of the agent's own phase, once its home exists                   | the agent       |
| `workspace create`             | right after the workspace directory is created, before harness setup          | the admin       |
| `workspace repair`             | after the admin joins the workspace group, before the ownership and ACL steps | the admin       |

The step:

1. **Observes each path** on the guest in one read-only request. A path with a symbolic link on any
   component is refused, so an account or workspace path stays beneath its root. For a VM path the
   same request identifies the places it must not enter (`/home`, `/root`, the Agentworks trees, the
   workspaces root, each workspace, the admin's sudoers grant, each selected APT source's list and
   an admin dotfiles checkout outside the home, with each account home recognized by identity too)
   by path and by device and inode, and a desired path that is, holds or lies inside one, or whose
   way passes through one, is refused, so neither a link nor a bind mount of one lets a VM file into
   another scope. A directory beneath one of them, bind-mounted elsewhere, is not detected (R3).
   Account and workspace paths are not checked against other scopes' roots: a workspace placed
   inside another workspace or a home, as `workspace rehome` accepts today (#1022), is not detected,
   like a bind-mounted directory, and R4 still refuses an existing file whose content differs (R3).
   Agent setup, before its dotfiles sync, refuses an agent checkout outside its home that is, holds
   or lies inside a recorded VM file's path. Nothing is written if a desired path fails.
2. **Checks ownership** (R4). A path in the applied set is Agentworks' and is made to match its
   declaration. A path not in the applied set where a regular file already holds exactly the
   declared content is adopted; any other existing file there is refused. An undeclared recorded
   path that is no longer a regular file, now lies in a place it may not enter, or no longer holds
   its recorded digest (for a secret, its recorded file identity) is dropped from the record,
   untouched, with a warning.
3. **Writes** each entry whose observed content, mode or owner differs from its declaration (an
   adopted file that already matches is only recorded; an unchanged secret is skipped by comparing
   against the observed digest, a rotated one rewritten), and removes the files of the entries no
   longer declared that step 2 left, each only while it holds its recorded digest, or a secret its
   recorded file identity.
4. **Records** each change as it is confirmed, as artifact publication does, so a failure part way
   leaves at most one file the record does not show: the next application adopts it while it holds
   its declared content, and the LLD names the cases it does not converge from. A fresh agent or
   workspace buffers the record until its row commits, as native setup does today; a failed create
   removes the place, and its files with it.

An adopted file is Agentworks' from then on: removing its declaration removes the file, and it takes
the entry's mode and the scope's owner, so an executable bit is kept only when that mode has one.
The step warns when it changes the mode or owner of a file that was not as it last applied it, and
when it drops an executable source's execute bit where no `mode` is declared.

A refusal stops create and reinit, since what follows may rely on the files. In `workspace repair`
any files-step failure, a refusal or a failed request, is reported, repair still runs its remaining
recovery steps, and it exits non-zero.

Harness setup chooses its paths only while it runs, so the files step, which runs first, hands it
the scope's paths as reserved: writing a native settings or MCP document over one fails that
integration's setup, and artifact publication never adopts or publishes one. Publication also drops
a reserved path from its own previous record and leaves the file alone, so an artifact moved to a
`files` entry is never retired from under it; the files step never edits the artifact record, at the
cost the LLD's section 8 states for a workspace, whose stale artifact entry can last its life. A
collision is caught on the first create; in the other order, the files step meets an existing
unrecorded file and refuses it unless it already holds the declared content (R4). Plugin contents
the native CLIs place inside a tool home are not guarded. A session publishes its skill packages
under names in its own bounded namespace and retires them at restart and delete without consulting
account declarations, so an account path with a component in that namespace is refused at load.

`workspace repair` today resolves its live template under its lock for git identity. It now resolves
the template, and captures its files' sources, before its gate, so repair is the workspace's way to
apply its files without recreating it. Files resolve the binding strictly, with its stored overlay:
when the base template is gone, the step changes nothing, keeps its record and says why, as describe
reports that selection unverifiable. Any other failure preparing its files is held until its files
step, which fails with it, so the steps that restore access still run and repair then exits
non-zero. Workspace files hold no secret, so repair's gate resolves nothing new.

No scope's `default` is ever gone: without an authored one, selection resolves the built-in empty
default, so removing an authored `default` is the edit that empties its files, and the next
application retires them.

### Secrets

A secret file's value is resolved with the scope's other setup secrets, before the command takes the
lock its setup writes run under and before setup changes anything on the guest (R5). It goes to the
guest on the file program's stdin, is added to the operation log's redactions with the other setup
values, and appears in no record, inspection output, log or command line. The applied set records
only its name and the device, inode and change time of the file written, adopted or healed, never a
digest: a digest of a low-entropy secret is a fingerprint, while a file's identity says nothing of
its value. Retirement removes the file only while that identity still matches, so a file seen
through an alias, edited or replaced since is left in place, with a warning naming it; an
application that finds the file holding the declared value records its observed identity, so a lost
checkpoint heals. As for every kind, retirement can remove a file Agentworks did not write only when
it holds the recorded content: for a secret, a file that held the declared value while declared
(R4). Adoption compares the observed file with the resolved value in memory, so it needs no recorded
digest either.

Secret files exist only at the VM, admin and agent scopes, and `vm backup` and `workspace copy`
archive only workspaces (`vms/backup.py:306-309`, `workspaces/manager/copy.py:218-220`). A VM file
is kept out of every workspace by the VM's containment check, and an account file by spelling, since
homes lie under `/home` and the workspaces root may not (`config/validation.py:87`). So no archive
reaches a secret file, within R3's bounds: a workspace that a rehome places inside a home (#1022) or
a bind-mounted directory is not detected. A VM secret beneath a skeleton source (`/etc/skel` or
`/usr/etc/skel`), which every new account copies, is refused at load.

Declaring a secret file is the operator's choice to hold that secret at rest on the VM, for the life
of its scope. A new ADR amends ADR 0013: its decision stands for `env`, and secret files are an
explicit, declared exception, with the reasons and the boundaries above. The sample config's
"agentworks never persists secret values to disk" changes with it.

## The applied set

A new applied-state key, `files`, valid for VM, agent and workspace owners. The VM's slice carries
the `vm` and `admin` components, as its other slices do. Its payload lists, per entry: the
destination, the mode it was written with, the declaring layer (template or instance spec) and the
content reference from the declaration table. Like every applied slice it is evidence: absent means
never applied, and owner deletion removes it with the owner.

The comparison is kind-neutral: two mappings from key to a hashable reference, giving added, changed
and removed keys. `files` supplies both from the resolved template and from the slice; `env` would
supply its own later, with the same comparison, warning and remedy.

## Pending changes

A scope's files are **not current** when its declared set differs from its applied set (R6, R9).
That is computed from the declarations and the record alone; describe connects to nothing for it.

- **Inspection.** `vm describe`, `agent describe` and `workspace describe` report it through their
  existing comparisons: one per scope component, matching or drifted, naming each added, changed and
  removed path and the applying command; a file not listed is current. The record appears as
  lifecycle evidence, each path with its content kind and mode. No describe or show prints a `text`
  value (it appears as its kind and digest), and describe never resolves a secret.
- **Warning.** A command **runs against** a scope when it composes that scope's environment. Such a
  command warns once per scope with pending changes, naming the applying command, using the
  per-request dedupe `output` already has for notices. In a batch, the coordinator warns while it
  prepares and its workers stay silent, so a scope several targets share warns once.
- **Remedy.** VM and admin files: `agw vm reinit`. Agent: `agw agent reinit`. Workspace:
  `agw workspace repair`.

Content that changed behind an unchanged reference is not a pending change: a secret's new value
under the same name, a moved Git reference, or an edited workstation file. The declaration is
unchanged, and the next application writes the new content.

## Concurrency

Each files step runs inside its setup's existing lock set, so files add no lock entities (R11):

| Operation                              | Lock set                                                                                         | Covers                |
| -------------------------------------- | ------------------------------------------------------------------------------------------------ | --------------------- |
| `vm create`, `vm reinit`               | the vm, exclusive                                                                                | VM and admin files    |
| `agent create`, `agent reinit`         | the agent's account, exclusive (and the workspaces it joins, shared; the VM shared, as ancestor) | the agent's files     |
| `workspace create`, `workspace repair` | the workspace, exclusive (create also its tree)                                                  | the workspace's files |

Secrets and sources are resolved before the lock, so no lock is held while a source prompts. After
acquiring, each setup already re-checks the rows and layers (template bindings and stored overlays)
it prepared from. Files add:

- **The applied set** is read only under the lock.
- **The VM's forbidden places** are built from the rows read under the lock.
- **`workspace repair`** re-checks its stored template binding and overlay, as `session create`
  does, since it now prepares files from them.

A config or manifest file edited while the command prompts is not re-checked beyond the fences a
command already has, such as agent reinit's re-read of its manifest declarations under its lock: the
command applies what it read, and describe then shows the edit as pending (R9).

## How `env` maps onto this

Out of scope here (FRD), but the shape is fixed now so it fits: `env`'s declared set per scope is
its table of references (a plaintext digest or a secret name); its applied set would be recorded
when the scope is applied; the same comparison gives pending `env` changes and the same warning
applies. Secrets stay resolved at each shell-open, so the applied set still holds no value. What
changes for `env` is only when a declaration takes effect, which is that follow-up's decision.

## Delivery

One implementation PR after the design merges, since the pieces are useless apart:

- the `files` schema on the four templates, merge handling, and path validation at load;
- the files step in each setup, the observe operation with the VM's containment check, ownership and
  adoption, the reserved paths that publication drops from its record, secret redaction, and the
  warning for a written workspace file the clone does not ignore;
- the `files` applied slice and the comparison;
- the describe comparison, the `text` projection in describe and show, the warning, and the
  remedies;
- `workspace repair` resolving its template before its gate;
- collateral: the new ADR amending ADR 0013, the sample config, the templating and secrets guide
  topics, the idempotency guide, `db/README.md`, and the template schema reference.

The [LLD](./files-lld.md) settles the record payload, the observe operation, the ownership rules,
the refusal lists, and the exact insertion points, citing the code at HEAD.
