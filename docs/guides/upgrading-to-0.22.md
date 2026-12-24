# Upgrading to 0.22

## `agw vm backup` on Windows includes instance specs

Backing up a VM from native Windows used to fail when the VM, or any of its workspaces, agents or
sessions, had an instance spec. It now works. The backup holds the plaintext values an instance spec
contains, and a secret only by name. Only you and administrators can open a backup's directory when
Agentworks runs on Python 3.12.4 or later. An older 3.12 gives it the access rules of the folder in
`paths.backups`.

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
