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

## Remove `tmuxinator` from workspace templates and specs

The workspace `tmuxinator` field, which has had no effect since 0.20, is gone. Any value is now
refused as an unknown field, `null` included.

**What to do:** delete the field from your `workspace-template` manifests, and from any inline JSON
you pass to `--spec` or `--workspace-spec`. Settings already stored for existing workspaces are
cleaned automatically when the state database migrates.

`agw vm reinit` also stops cleaning up the project files that releases before 0.20 generated. If any
remain, remove the workspaces' `.tmuxinator.yml` files and the admin's
`~/.config/tmuxinator/ws-<name>-console.yml` links yourself.
[Named consoles](../../cli/command-reference.md#named-consoles) replace them.

## Replace `{{session_name}}` and `{{workspace_name}}`

These placeholders, deprecated since 0.20, are no longer substituted. They now stay in the text as
written, without an error, so a command or variable that still uses one receives the literal braces
instead of the name.

**Who is affected:** session templates and stored session specs that use either placeholder in the
Shell integration's `command` or `resume_command`, or in a plaintext `env` value.

**What to do:** before you next start or restart those sessions, write `${agw:session_name}` and
`${agw:workspace_name}` instead. To find them:

1. Run `agw vm list` once with 0.22, which migrates the state database. Until then, `agw doctor`
   cannot check existing sessions.
2. Run `agw doctor`. It lists every session template and existing session that still uses an old
   placeholder. A template's placeholder is listed for its sessions too, so correct the templates
   first and run it again.
3. For a session still listed, the placeholder is in its own stored spec. Read that spec with
   `agw session describe NAME --output json`, then pass the complete corrected one:
   `agw session restart NAME --spec JSON`.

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

## VMs accept Tailscale subnet routes and use their bare name

**Subnet routes.** `agw vm create`, `agw vm reinit` and `agw vm rekey` now make the VM accept the
subnet routes approved on your tailnet, including ones approved later. Earlier releases left that
setting alone. The commands do not check whether a route overlaps a network the VM already uses, so
an overlapping route can redirect the VM's traffic. They warn, and list the routes currently
reported to the VM.

**What to do:** if a VM should not use those routes, pass `--no-accept-routes`. It is not saved, so
pass it on every later reinit and rekey of that VM too.

**Node names.** `agw vm create` and `agw vm rekey` now ask Tailscale for the bare VM name. Earlier
releases put your system slug in front of it, if you set one. An existing VM keeps its name until
its next rekey; a reinit does not change it.

**What to do:** after a rekey, update anything that reaches the VM by its old MagicDNS name. To keep
the old name, pass your system slug as `--hostname-prefix`; any other `PREFIX` gives `PREFIX-NAME`.
It is not saved either. If another device already holds the name, Tailscale assigns a different one
and the command warns.

## Reinitialize VMs that use `mise_packages` before creating or reinitializing agents

Agentworks now writes mise's `minimum_release_age` setting instead of `install_before`, which mise
has deprecated and warns about in every shell. The template field is renamed to match: use
`mise_minimum_release_age` in place of `mise_install_before`, in templates and in instance specs.
The old name still works, with a deprecation warning, until 0.24.0 removes it. Setting both in one
declaration is an error.

**A mise older than 2026.4.22 ignores the new setting.** It then installs the newest matching
release of a tool whose version is not pinned exactly, however recent that release is.

**Who is affected:** admins and agents whose template sets `mise_packages`.

**What to do:** run `agw vm reinit` for each of their VMs, which also upgrades mise. Do it before
you create or reinitialize an agent there. Then run `agw agent reinit` for the existing agents,
which stops the warning in their shells.

Agentworks does not rewrite a mise configuration that comes from your dotfiles, or one left behind
by a template that no longer sets `mise_packages`. Rename the setting there yourself.

## Codex `writable_dirs` replaces `writable_roots` from Codex's own configuration

Agentworks now passes a session's `writable_dirs` to Codex as its
`sandbox_workspace_write.writable_roots` setting instead of as `--add-dir` flags. Recent Codex
releases refuse to resume a conversation when `--add-dir` is present, so those sessions could not be
restarted once they had a conversation to resume.

**Who is affected:** Codex sessions that set `writable_dirs`, where any of these is also true:

- **The user's Codex configuration, such as `~/.codex/config.toml` or a Codex profile, sets
  `writable_roots`.** Those directories are no longer writable in the session. Add them to
  `writable_dirs`.
- **The user's Codex configuration sets `default_permissions`.** Codex then ignores `writable_dirs`,
  without a warning. Grant the directories in that Codex permissions profile instead.
- **`extra_args` sets `sandbox_workspace_write.writable_roots`,** for example to work around the
  resume failure. That value replaces `writable_dirs`. Move its directories to `writable_dirs` and
  remove it.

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

## Bash completions need Bash 4 and bash-completion

The generated Bash completions now need Bash 4.0 or newer with the standard bash-completion library
loaded. In any other Bash, including the 3.2 that macOS ships, loading them prints guidance, returns
a failure status and defines nothing. `agw` itself still works there, and Zsh and PowerShell
completions have no new requirement.

**What to do:** use Bash 4.0 or newer and load bash-completion in `.bashrc` before the Agentworks
completions, or use Zsh. On macOS, install both; with Homebrew they are `bash` and
`bash-completion@2`. Then run `agw completion install --shell bash` to replace the script that an
earlier release installed.

If a startup file that uses `set -e` loads the completions, use a conditional `eval`, not `source`,
so that a refusal does not end the shell. [Shell Completion](../../cli/README.md#shell-completion)
shows the line.
