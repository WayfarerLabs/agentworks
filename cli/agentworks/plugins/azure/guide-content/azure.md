---
description: Find Azure capabilities, Key Vault setup, and provider documentation.
---

# Azure

Enable the `azure` system plugin in the operator's configuration to use its VM platform, Key Vault
secret backend, Azure DevOps git credentials, Azure CLI feature, and Azure CLI install command.
Enabling the plugin makes its capabilities available; it does not create Azure resources, grant
permissions, or sign anyone in.

Use `agw resource explain vm-platform/azure-vm`,
`agw resource explain secret-backend/azure-keyvault`,
`agw resource explain git-credential-provider/azdo`, and `agw resource explain feature/azure` for
the installed configuration contracts. `agw resource sample secret-source` provides a starting
manifest for a Key Vault source. Sources select the vault and authentication; each secret maps a
source name to its lookup.

Activated on a `vm-template`, the `azure` feature provides the Azure CLI for every user of the VM.
At `agw vm create` and every `agw vm reinit` it installs the latest release when the VM has none,
and updates the release it installed. An `az` something else installed on the system `PATH` is never
changed: the feature only checks that it is 2.66.0 or later, and fails if it is older. Removing the
activation leaves the CLI installed and stops the updates until the feature is activated again. Use
the feature or the `az-cli` system install command, not both; an admin's install command or Git
credential check that calls `az` needs the command, since the feature runs after them. Activating it
adds Microsoft's apt repository and runs Microsoft's installer as root on the VM, so do it only when
the operator's instruction covers installing software there; otherwise describe the effect and leave
the template unchanged.

Activated on an `agent-template` or `admin-template`, the feature signs the Azure CLI in for that
agent or the VM's admin as a service principal, at that user's create and reinit, and emits an
`azure-cli` hint that says so. The user's sessions receive the hint when their harness integration
is active on that user too. The feature's `client-secret` and `client-certificate` methods both keep
the credential out of every environment, Agentworks' state and its logs, but not off the VM: the
Azure CLI stores a client secret in plaintext in the user's
`~/.azure/service_principal_entries.json`, and a certificate with its private key stays in
`~/.config/agentworks/azure/client.pem`. The agent's sessions can read either. The certificate
method also sets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_CERTIFICATE_PATH` for that
user, so Azure SDKs find the same identity. Activate it only when the operator's instruction covers
giving that user the service principal's access; otherwise describe this effect and leave the
template unchanged. `agw guide show concept-features` covers activation, repair and removal.

For Agentworks VM setup and the sign-in feature, see
[Using Azure Virtual Machines](https://github.com/WayfarerLabs/agentworks/blob/main/docs/guides/azure.md).
For Key Vault configuration examples, see the
[secret-source documentation](https://github.com/WayfarerLabs/agentworks/blob/main/cli/agentworks/secrets/README.md).
Use Microsoft's online documentation for
[Azure authentication](https://learn.microsoft.com/en-us/azure/developer/python/sdk/authentication/overview),
[Key Vault access](https://learn.microsoft.com/en-us/azure/key-vault/general/rbac-guide), and the
[Key Vault Secrets SDK](https://learn.microsoft.com/en-us/python/api/overview/azure/keyvault-secrets-readme).

`agw secret describe NAME` previews the exact declared secret without returning its value. It may
contact Key Vault without requesting operator action. Use `--allow-interaction` only when the
operator's instruction covers any browser or account approval the preview may require; otherwise
retain the no-impact result. `agw secret verify NAME...` checks that the selected names resolve
without displaying their values. A successful lookup does not authorize displaying, persisting, or
passing those values to another destination.

Ambient certificate and workload-token inputs use checked regular files, including ordinary file
symlinks. Devices, pipes, and direct descriptor aliases such as `/dev/stdin` are refused. Configure
a regular credential file instead of passing terminal or pipe input through a file path.
