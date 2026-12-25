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

**To keep every session running,** keep Ctrl-D, which the old windows type as they close, from
reaching the programs in them, by making it a tmux prefix key for a while:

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
   running; do not go on while a running session is skipped. If you start an agent session before
   step 2 is done, run the last line again.

2. From your workstation, run `agw console restart` for each running console on that VM.
3. Back in the same VM shell, put Ctrl-D back:

   ```bash
   agent_tmux -u prefix2
   sudo pkill -f '^/usr/sbin/runuser --pty'
   ```

   The second line ends any client an old window left behind, as happens on Debian 12. It types
   nothing, and it also ends an agent `agw session attach` opened by an earlier release.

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
