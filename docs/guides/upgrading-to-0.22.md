# Upgrading to 0.22

## Restart running consoles that show agent sessions

Closing a console no longer ends the agent sessions shown in it. A console started by an earlier
release keeps its old windows until it is rebuilt, so closing it can still end those sessions one
last time. Closing includes `agw console stop`, `restart` and `delete`, and `remove-sessions` for
the windows it removes. An agent session is at risk when its program exits on Ctrl-D, as a shell at
an empty prompt does; admin sessions are not. Once a console has been restarted with 0.22, closing
it is safe.

**The simple way** is to restart each running console, then start any session that ended:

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
       setsid --wait runuser -u "$(basename "$(dirname "$s")")" -- \
         tmux -S "$s" set-option -t "=$(basename "$s" .sock):" "$@" \
         </dev/null >/dev/null 2>&1 || printf "Skipped: %s\n" "$(ls -dq "$s")"
     done' sh "$@"
   }
   agent_tmux prefix2 C-d
   ```

   A `Skipped` line names a session that was not changed. That is expected for one that is not
   running; do not go on while `agw session list --status` shows a skipped session as running. If
   you start or restart an agent session before step 2 is done, run the last line again.

2. From your workstation, run `agw console restart` for each running console on that VM. Go on only
   when all of them have restarted: one that you miss is at risk again after step 3.
3. Back in the same VM shell, end the clients that old windows can leave behind, and put Ctrl-D
   back:

   ```bash
   sudo pkill -f \
     '^/usr/sbin/runuser --pty -u [^ ]+ -- /bin/sh -c tmux -S /run/agentworks/agent-tmux-sockets/'
   agent_tmux -u prefix2
   ```

   The first line also disconnects any agent `agw session attach` opened by an earlier release. The
   sessions keep running.

This changes every running agent session on the VM, not only those in a console. Until step 3,
Ctrl-D in one of them acts as a second tmux prefix key: it does not reach the program, and the next
key is read as a tmux command. A `prefix2` from an agent's tmux configuration works again after step
3; one that was set only on the running session has to be set again.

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
  reason appears in the JSON output of `agw secret describe` and `agw doctor`, and in human output.
  A script that matches `unexpected` for a `onepassword` source should match the new reasons as
  well.
