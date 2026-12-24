# Upgrading to 0.22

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
