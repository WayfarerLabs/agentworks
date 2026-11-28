# Files config: high-level architecture

Status: draft. The [FRD](./frd.md) is accepted (2026-11-28). "Today" below describes the code at
`95065ebf6` (0.20.1).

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
  matching foreign file and skips a differing one, where files must refuse (R4).
- **Confinement** (`artifacts/native/layout.py`): a harness tool home must resolve, by physical path
  observed on the guest, strictly beneath its account's home.
- **Workspace Git exclusion** (`artifacts/git_excludes.py`): owned marker and pattern pairs in the
  clone's `info/exclude`.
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

Each entry has exactly one content form and an optional mode:

| Form     | Content                                                          | Recorded reference        |
| -------- | ---------------------------------------------------------------- | ------------------------- |
| `value`  | literal text, with the `${agw:...}` interpolation `env` allows   | SHA-256 of the text       |
| `secret` | a declared secret, resolved through the configured sources       | the secret's name         |
| `source` | a workstation file or a Git reference, as agent artifacts accept | the source and its digest |

A `secret` entry is a graph edge like an `env` secret (`env_references`), so it auto-declares and is
resolved by the same `SecretTarget` and resolver as the scope's setup secrets.

**Paths are checked when the declaration loads** (R3), with the rules of
`sources.normalize_destination`: no empty, `.` or `..` component and no `~user`.

| Scope     | Path form                      | Also refused                                            |
| --------- | ------------------------------ | ------------------------------------------------------- |
| VM        | absolute                       | beneath `/home`, or a path Agentworks' own setup writes |
| Admin     | relative to the account home   | a leading `~`, or a home path Agentworks' setup writes  |
| Agent     | relative to the account home   | as admin                                                |
| Workspace | relative to the workspace root | any `.git` component                                    |

A declaration may not name a path Agentworks' own setup writes, since two Agentworks writers on one
path contradict R4. Each such list sits beside the code that writes those paths, which imports it.
The workspaces roots are not known when declarations load, so a VM path is checked against them when
the operation prepares, before any prompt, and again on the guest.

**Modes** default by scope and content, and a secret may not be readable by others:

| Scope     | Owner and group            | Default mode | Secret                         |
| --------- | -------------------------- | ------------ | ------------------------------ |
| VM        | root, root                 | `0644`       | `0600`; refused if `o+r`       |
| Admin     | the admin                  | `0600`       | `0600`; refused if `g+r`/`o+r` |
| Agent     | the agent                  | `0600`       | as admin                       |
| Workspace | the admin, the `ws-` group | `0660`       | `0660`                         |

Workspace files accept only `0660` and `0770`, since the canonical workspace ACL rewrites any other
mode. Missing parent directories are created with the scope's directory mode and recorded per scope,
so removing the last file beneath one prunes it.

## Application

Each scope's setup gets one files step, placed as soon as the scope's place exists and before
anything that might use the files (R2):

| Operation                      | Where the step runs                                                                | Writes as       |
| ------------------------------ | ---------------------------------------------------------------------------------- | --------------- |
| `vm create`, `vm reinit`       | VM files at the start of Phase B; admin files at the start of admin initialization | root; the admin |
| `agent create`, `agent reinit` | at the start of the agent's own phase, once its home exists                        | the agent       |
| `workspace create`             | right after the workspace directory is created, before harness setup               | the admin       |
| `workspace repair`             | after the admin joins the workspace group, before the ownership and ACL steps      | the admin       |

The step:

1. **Lands each path.** On the guest, it resolves each destination's parent with links followed and
   refuses one that is not strictly beneath the scope's root, or, for a VM path, one that resolves
   into a home or the workspaces root. This is the tool-home confinement check
   (`resolve_user_layout`) applied to files. Nothing is written if any path fails.
2. **Checks ownership** (R4). A path in the applied set is Agentworks' and is made to match its
   declaration, whatever is there now. A path not in the applied set where a file already exists is
   refused, naming the path and the scope, and nothing is changed.
3. **Claims, then writes.** It records every path it is about to create before creating it, so a
   failure part way never leaves a file Agentworks wrote but did not record. It writes new and
   changed entries, writes every secret entry (a secret's value can change under the same name), and
   removes the files of entries no longer declared, pruning parents it created.
4. **Records** the new applied set. A fresh agent or workspace buffers it until its row commits, as
   native setup does today; a failed create removes the place, and its files with it.

A refusal or a failure stops the operation in every scope, repair included, since what follows may
rely on the files. Artifact publication never adopts a file a scope's applied set holds: it treats
those paths as reserved, so one path never has two Agentworks owners (R4).

Workspace files are also excluded from Git through owned `info/exclude` pairs when the workspace has
a clone, reusing `reconcile_workspace_excludes` with a files origin.

`workspace repair` today reads only the registry and resolves no template or secret. It gains
template resolution and passes the files' secret names to its gated boundary, so repair is the
workspace's way to apply its files without recreating it.

### Secrets

A secret file's value is resolved with the scope's other setup secrets, before any lock and before
the scope changes anything (R5). It goes to the guest on the file program's stdin, is added to the
operation log's redactions with the other setup values, and appears in no record, inspection output,
log or command line. The applied set records only its name, never a digest: a digest of a
low-entropy secret is a fingerprint, and ownership needs only the path.

Declaring a secret file is the operator's choice to hold that secret at rest on the VM, for the life
of its scope. A new ADR amends ADR 0013: its decision stands for `env`, and secret files are an
explicit, declared exception, with the reasons and the protections above. The sample config's
"agentworks never persists secret values to disk" changes with it.

## The applied set

A new applied-state key, `declared-files`, valid for VM, agent and workspace owners. The VM's slice
carries the `vm` and `admin` components, as its other slices do. Its payload lists, per entry: the
destination, the mode, the declaring layer (template or instance spec), the content reference from
the declaration table; and, per component, the parent directories applications created. Like every
applied slice it is evidence: absent means never applied, and owner deletion removes it with the
owner.

The comparison works on a declaration-kind-neutral shape: a mapping from key to a reference with the
fields that matter (here, destination, mode, content reference). It yields added, changed and
removed keys. `files` supplies the mapping from the resolved template and from the slice; `env`
would supply its own later, with the same comparison, warning and remedy.

## Pending changes

When a scope's declared set differs from its applied set (R9):

- **Inspection.** `vm describe`, `agent describe` and `workspace describe` gain a files section:
  each declared destination with its content kind, mode and status (current, or pending add, change
  or remove), and each applied path no longer declared. The section names the command that applies
  the changes. Machine output carries the same fields. No content is shown, and describe never
  resolves a secret or connects to the VM for this.
- **Warning.** A command that runs against a scope with pending changes warns once per command,
  naming the scope and the applying command, using the per-request dedupe `output` already has for
  notices.
- **Remedy.** VM and admin files: `agw vm reinit`. Agent: `agw agent reinit`. Workspace:
  `agw workspace repair`.

A secret whose value changed in its source under the same name is not a pending change: the
declaration is unchanged, and the next application writes the new value.

## Concurrency

Each files step runs inside its setup's existing lock set, so files add no lock entities (R11):

| Operation                              | Lock set                                        | Covers                |
| -------------------------------------- | ----------------------------------------------- | --------------------- |
| `vm create`, `vm reinit`               | the vm, exclusive                               | VM and admin files    |
| `agent create`, `agent reinit`         | the agent's account, exclusive (and its grants) | the agent's files     |
| `workspace create`, `workspace repair` | the workspace, exclusive (and its grants)       | the workspace's files |

Secrets and sources are resolved before the lock, so no lock is held while a source prompts. After
acquiring, each setup already re-checks its row, its layers (template bindings and stored overlays)
and its lock request. Files add three re-checks under the lock:

- **The applied set** is re-read and must equal what was read before the prompts.
- **Secret bindings** are rebuilt and must need nothing the prompts did not resolve
  (`require_secrets_resolved`, generalized from the `require_targets_resolved` that session create
  and consoles already use).
- **The declarations** are re-resolved from the configuration as it now stands and must equal what
  was read. This is new: today no setup re-reads configuration files under its lock. It is built for
  any declaration kind, so `env` inherits it.

A failed re-check refuses with the existing "changed since this command read it" error.

## How `env` maps onto this

Out of scope here (FRD), but the shape is fixed now so it fits: `env`'s declared set per scope is
its table of references (a plaintext digest or a secret name); its applied set would be recorded
when the scope is applied; the same comparison gives pending `env` changes and the same warning
applies. Secrets stay resolved at each shell-open, so the applied set still holds no value. What
changes for `env` is only when a declaration takes effect, which is that follow-up's decision.

## Delivery

One implementation PR after the design merges, since the four pieces are useless apart:

- the `files` schema on the four templates, merge handling, path and mode validation at load;
- the files step in each setup, the landing and ownership checks, and secret redaction;
- the `declared-files` applied slice and the comparison;
- the describe section, the warning, and the three re-checks;
- `workspace repair` resolving its template;
- collateral: the new ADR amending ADR 0013, the sample config, a guide section for files (beside
  `env`), and the template schema reference.

The [LLD](./files-lld.md) settles the record payload, the guest landing check, the claim protocol,
how the declarations are re-read under the lock, and the exact insertion points, citing the code at
HEAD.
