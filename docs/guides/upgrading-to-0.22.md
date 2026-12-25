# Upgrading to 0.22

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
