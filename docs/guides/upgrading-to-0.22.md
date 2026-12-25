# Upgrading to 0.22

## `agw vm backup` on Windows includes instance specs

Backing up a VM from native Windows no longer fails when the VM, or any of its workspaces, agents or
sessions, has an instance spec. The backup holds any plaintext values in those specs, so keep
`paths.backups` on trusted storage. The [command reference](../../cli/command-reference.md) says who
can open a backup.

## Restart running consoles that show agent sessions

Closing a console no longer ends the agent sessions shown in it. A console started by an earlier
release keeps its old windows until it is rebuilt, though, and closing one of those can still end
its session. That happens with `agw console stop`, `restart`, `delete` and `remove-sessions`, and
when you close a window from inside tmux. An agent session is at risk when its program exits on
Ctrl-D, as a shell at an empty prompt does; admin sessions are not.

So restart each such console once with 0.22, unless `agw console list --status` shows it as
`stopped`. A restart also ends the shells opened in the console itself (extra panes and the admin
shell), so finish work there first. Skip consoles on a VM that is not running: they have no old
windows left, and a restart could start the VM.

**The simple way** is to restart the consoles, then start any session that ended:

```bash
agw console restart my-console
agw session list --status       # look for sessions that stopped
agw session start my-session
```

A session that ended has lost what its program held, such as running jobs and unsaved state.

**To keep every session running,** make Ctrl-D a tmux prefix key for a while, so that the Ctrl-D an
old window types as it closes never reaches the program. On each VM with such a console:

1. Open a shell on the VM with `agw vm shell my-vm`, and run:

   ```bash
   agent_tmux() {
     sudo sh -c 'cd /; for s in /run/agentworks/agent-tmux-sockets/*/*.sock; do
       setsid --wait timeout 10 runuser -u "$(basename "$(dirname "$s")")" -- \
         tmux -S "$s" set-option -t "=$(basename "$s" .sock):" "$@" \
         </dev/null >/dev/null 2>&1 || printf "Skipped: %s\n" "$(ls -dq "$s")"
     done' sh "$@"
   }
   agent_tmux prefix2 C-d
   ```

   It prints only the sessions it could not change. Go on only when `agw session list --status`
   shows each of those as `stopped`. If you start or restart an agent session before step 2 is done,
   run the last line again.

2. From your workstation, restart each console that `agw console list --status --vm my-vm` does not
   show as `stopped`. Go on only when all of them have restarted: one that you miss is at risk again
   after step 3.
3. Back in the same VM shell (a new one needs the function again), end the clients that old windows
   can leave behind, and put Ctrl-D back:

   ```bash
   sudo pkill -f \
     '^/usr/sbin/runuser --pty -u [^ ]+ -- /bin/sh -c tmux -S /run/agentworks/agent-tmux-sockets/'
   agent_tmux -u prefix2
   ```

   The first line also disconnects any agent `agw session attach` opened by an earlier release. The
   sessions keep running. If the second skips a running session, run it again: Ctrl-D stays a prefix
   key there until it succeeds.

Until step 3, Ctrl-D in every running agent session on the VM, in a console or not, acts as a second
tmux prefix key: it does not reach the program, and the next key is read as a tmux command. A
`prefix2` from an agent's tmux configuration works again after step 3; one that was set only on the
running session has to be set again.

An agent `agw session attach` opened by an earlier release has the same problem if its connection
drops or its terminal is closed. Leave it by detaching, which is safe, and attach again with 0.22.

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

## Azure Key Vault reports a denied permission as `permission-denied`

When Azure Key Vault refuses a read because the identity lacks a permission, the failure reason is
now `permission-denied`. Earlier releases reported `lookup-rejected`, as for any other refusal. The
status is still `failed`, and exit codes do not change.

The new reason appears wherever the old one did:

- `agw secret describe NAME --output json`: the `reason` of `data.secret.resolution.preview`, and of
  each entry in its `attempts`;
- `agw doctor --output json`: the same two fields in the `secret_preview` of each check under
  `data.groups`, and the check's `message`;
- `agw resource show secret/NAME --output json`: the same fields of the check in
  `data.resource.diagnostics`; and
- the human output of those commands and of `agw secret verify`, and the error of any command that
  could not resolve the secret.

Only a refusal that Key Vault itself attributes to a missing permission moves. A disabled secret, a
vault firewall or private-link block, and any refusal it does not explain keep `lookup-rejected`.

**Who is affected:** a script that reads the reason for a secret mapped to an `azure-keyvault`
source.

**What to do:** where the script matches `lookup-rejected` to detect denied access, match
`permission-denied` as well. To fix the denial itself, grant the permissions listed in
[Configuring Azure Key Vault](../../cli/agentworks/secrets/README.md#configuring-azure-key-vault).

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

## Reinitialize VMs before their agents to update mise's release-age setting

Agentworks now writes mise's `minimum_release_age` setting in place of `install_before`, which mise
has deprecated and warns about in every shell. Your templates do not change: the field is still
`mise_install_before`.

The warning goes away once an account's mise configuration is written again. Run `agw vm reinit` for
each VM first, then `agw agent reinit` for its agents. The VM step also upgrades mise, and the new
setting needs mise 2026.4.22 or later: an older mise does not know it, so the release-age filter may
not apply.
