# Upgrading to 0.22

## Azure Key Vault reports a denied permission as `permission-denied`

When Azure Key Vault refuses a read because the identity lacks a permission, the failure reason is
now `permission-denied`. Earlier releases reported `lookup-rejected`, as for any other refusal. The
status is still `failed`, and exit codes do not change.

The new reason appears wherever the old one did:

- `agw secret describe NAME --output json`: the `reason` of `data.secret.resolution.preview`, and of
  each entry in its `attempts`;
- `agw doctor --output json`: the same two fields in the `secret_preview` of each check under
  `data.groups`, and the check's `message`; and
- the human output of those commands and of `agw secret verify`, and the error of any command that
  could not resolve the secret.

Only a refusal that Key Vault itself attributes to a missing permission moves. A disabled secret, a
vault firewall or private-link block, and any refusal it does not explain keep `lookup-rejected`.

**Who is affected:** a script that reads the reason for a secret mapped to an `azure-keyvault`
source.

**What to do:** where the script matches `lookup-rejected` to detect denied access, match
`permission-denied` as well. To fix the denial itself, grant the permissions listed in
[Configuring Azure Key Vault](../../cli/agentworks/secrets/README.md#configuring-azure-key-vault).
