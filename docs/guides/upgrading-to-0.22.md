# Upgrading to 0.22

## `env` changes wait until you apply them

Editing `env` in a template or instance spec no longer changes the next shell or session by itself.
Each VM, workspace and agent now records its `env` when you apply it, and shells and sessions use
what was recorded.

**What applies each scope's `env`:**

| Where the `env` is declared              | Command that applies it                                       |
| ---------------------------------------- | ------------------------------------------------------------- |
| VM or admin template, or a VM's specs    | `agw vm reinit NAME`                                          |
| Agent template or an agent's `--spec`    | `agw agent reinit NAME`                                       |
| Workspace template or its `--spec`       | `agw workspace repair NAME`                                   |
| Session template or a session's `--spec` | the session's next launch, such as `agw session restart NAME` |

Creating any of them applies its `env` too. A session picks up a change its VM, workspace or agent
applied when it is next started or restarted.

**Rotating a secret still needs nothing.** The next shell or session gets the new value. Pointing a
variable at a different secret is an `env` change, and waits like any other.

**A plaintext value must be valid Unicode text.** Config that spells a lone surrogate in an `env`
value, such as `"\udce9"`, no longer loads.

**To see what is waiting:**

- `agw env show` shows what a shell or session would get now, marks each variable with a change
  waiting, and lists the command that applies it. `agw env show --declared` shows the values as
  declared.
- `agw vm describe`, `agw agent describe`, `agw workspace describe` and `agw session describe`
  compare each `env` with what was applied. `launch-env` on a running session says whether its VM,
  workspace or agent has applied a change since it started.
- A command that opens a shell or launches a session warns when a change is waiting.

### Apply every scope once before 0.23.0

Nothing changes for a VM, workspace or agent you have not applied since upgrading: its shells and
sessions use its current declarations, as before. That ends in 0.23.0, which refuses to open a shell
or launch a session over one that was never applied.

1. Run `agw doctor`. Its Database group lists every VM, workspace and agent whose `env` was never
   applied, with the command to run.
2. For each workspace it lists, check that its template is declared before you repair it.
   `agw workspace describe NAME` shows the template's name, and an unresolved current spec when that
   template is not in your config, as can happen to a workspace made as a copy or whose template you
   have removed. Declare a workspace template with that name first. Put in it the files the
   workspace should keep, or leave it empty if there are none.
3. Run each command. `agw workspace repair` also applies the template's files: it rewrites the
   declared ones, and removes a file it wrote earlier that is unchanged and no longer declared.
   While a workspace's template is not declared, repair applies no `env` or files, and says so.

A workspace on the template named `default` always resolves, because Agentworks supplies an empty
`default` when you declare none. If you once declared a `default` with files and have since removed
it, declare it again before repairing.

## `agw vm backup` on Windows includes instance specs

Backing up a VM from native Windows no longer fails when the VM, or any of its workspaces, agents or
sessions, has an instance spec. The backup holds any plaintext values in those specs, so keep
`paths.backups` on trusted storage. The [command reference](../../cli/command-reference.md) says who
can open a backup.

## 1Password values arrive exactly as `op` writes them

- **Carriage returns are kept.** Earlier releases turned them into line feeds. This affects
  multi-line values pasted from Windows, wherever they are delivered, including the encoded text of
  a secret with `encoding: base64`. To get line feeds only, save the value in 1Password without
  carriage returns.
- **`op` output is always read as UTF-8.** Earlier releases used the system's locale encoding, which
  could alter non-ASCII characters where that was not UTF-8, as is common on Windows. Remove any
  workaround for altered characters.
- **Some failures move from the reason `unexpected`.** A value that is not valid UTF-8 now fails as
  `malformed-value`. A failure whose error text could not be decoded now reports its actual reason,
  such as `authentication`, and undecodable error text no longer fails a lookup that succeeded. The
  reason appears in the JSON output of `agw secret describe`, `agw resource show secret/NAME` and
  `agw doctor`, as well as in the human output of each of those commands and of `agw secret verify`.
  A script that matches `unexpected` for a `onepassword` source should match the new reasons as
  well.

## `agw workspace copy` is removed

Create workspaces from templates, which give them their repository, Git identity, `env` and files.

To duplicate an existing working tree:

- **For a repository, use Git,** uncommitted work included: commit it to a branch, push, and check
  that branch out in the new workspace.
- **For any other tree, use `scp`.** Create the new workspace from a template that clones no
  repository and declares no `files`, move the tree through the workstation, then repair the new
  workspace. `./tree` must not exist yet:

  ```bash
  agw vm scp -r --workspace old-workspace my-vm:. ./tree
  agw vm scp -r --workspace new-workspace ./tree/. my-other-vm:.
  agw workspace repair new-workspace
  ```

  The repair matters: uploaded files keep their source permissions, which can leave them read-only
  for agents in the new workspace. It also writes the template's declared files again, over an
  uploaded file at the same path, which is why the template should declare none.
  `agw agent scp -r --workspace` moves a tree the same way between two workspaces on one VM, as an
  agent granted both.

  Unlike the removed command, `scp` follows symbolic links instead of keeping them, and refuses
  broken links and special files such as sockets.

Workspaces already made by copying are unchanged and need no action.
