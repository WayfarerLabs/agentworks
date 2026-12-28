# Using Azure Virtual Machines with Agentworks

Agentworks provisions Debian VMs through the opt-in `azure` system plugin. Each `azure-vm` site
targets one existing resource group and region. Agentworks creates per-VM compute and network
resources inside that group; it never creates or deletes the group itself.

## Enable and authenticate the platform

Enable the plugin in `~/.config/agentworks/config.toml`:

```toml
[plugins]
system = ["azure"]
```

Ambient authentication uses the Azure default credential chain. A service-principal site names the
secret containing its client secret and never falls back to ambient credentials:

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: azure-dev
spec:
  platform:
    name: azure-vm
    subscription_id: 00000000-0000-0000-0000-000000000000
    resource_group: agentworks-vms
    region: eastus2
    auth:
      mode: service-principal
      tenant_id: 00000000-0000-0000-0000-000000000000
      client_id: 00000000-0000-0000-0000-000000000000
      secret: azure-client-secret
```

The selected identity needs create, read, update, delete, join, and operation-polling rights for
virtual machines, managed disks, public IP addresses, network security groups and rules, virtual
networks and subnets, and network interfaces in the resource group. Azure's built-in Contributor
role at the resource-group scope is the simplest supported starting point. A custom role must cover
the complete action families Agentworks uses:

```text
Microsoft.Compute/disks/read
Microsoft.Compute/disks/write
Microsoft.Compute/disks/delete
Microsoft.Compute/locations/operations/read
Microsoft.Compute/virtualMachines/read
Microsoft.Compute/virtualMachines/write
Microsoft.Compute/virtualMachines/delete
Microsoft.Compute/virtualMachines/start/action
Microsoft.Compute/virtualMachines/deallocate/action
Microsoft.Compute/virtualMachines/instanceView/read
Microsoft.Network/locations/operations/read
Microsoft.Network/locations/operationResults/read
Microsoft.Network/networkInterfaces/read
Microsoft.Network/networkInterfaces/write
Microsoft.Network/networkInterfaces/delete
Microsoft.Network/networkInterfaces/join/action
Microsoft.Network/networkSecurityGroups/read
Microsoft.Network/networkSecurityGroups/write
Microsoft.Network/networkSecurityGroups/delete
Microsoft.Network/networkSecurityGroups/join/action
Microsoft.Network/networkSecurityGroups/securityRules/read
Microsoft.Network/networkSecurityGroups/securityRules/write
Microsoft.Network/networkSecurityGroups/securityRules/delete
Microsoft.Network/publicIPAddresses/read
Microsoft.Network/publicIPAddresses/write
Microsoft.Network/publicIPAddresses/delete
Microsoft.Network/publicIPAddresses/join/action
Microsoft.Network/virtualNetworks/read
Microsoft.Network/virtualNetworks/write
Microsoft.Network/virtualNetworks/delete
Microsoft.Network/virtualNetworks/subnets/read
Microsoft.Network/virtualNetworks/subnets/write
Microsoft.Network/virtualNetworks/subnets/join/action
Microsoft.Resources/subscriptions/resourceGroups/read
```

No snapshot actions are required.

Before provisioning, `vm create` confirms that the configured resource group exists. Azure
authorizes each operation directly; correct RBAC and retry if Azure denies it.

## Network and cleanup model

Each VM gets an Agentworks-owned public IP, NSG, VNet, NIC, and managed OS disk. The NSG has a
deny-all-inbound baseline. TCP/22 is allowed only from the detected operator address plus
`operator.ssh_allow_cidrs`, and only while an operation needs it. Create adds a bootstrap allow and
deletes it once create has reached the VM over Tailscale and checked it, or when the create fails or
is interrupted. After that, every script Agentworks runs over the VM's public address (`vm recover`,
`vm rekey`, and the Tailscale logout at `vm delete`) and every `vm shell --platform` session adds
its own allow and deletes it when that script or session ends, and then deletes the bootstrap allow
too if create could not (create warns naming the rule when that happens). Every one of these allows,
create's bootstrap allow included, is also removed when the command is ended on macOS and Linux by
`SIGTERM` or `SIGHUP`, or on Windows by Ctrl-Break; an interrupted create rolls back as it does on
Ctrl-C. Closing the console window on Windows may start that cleanup, but Windows ends the process
within seconds, so it cannot be relied on to finish: end the command with Ctrl-C or Ctrl-Break
instead, and delete a rule a closed window left behind from the VM's firewall in the provider's
console. `agw vm delete <name>` deletes the VM first, then sweeps its auxiliary resources and
confirms that the VM is absent before dropping the database row. A failed delete keeps the row so
the operator can correct RBAC and retry.

## Install the Azure CLI and sign it in for an agent or the admin

The same plugin publishes `feature/azure`, which works on a VM of any platform, not only an
`azure-vm` site. Activated on a `vm-template`, it provides the Azure CLI (`az`) for every user of
the VM. Activated on an `agent-template`, or on an `admin-template` for the VM's admin, it signs
that one user in. See [Features](features.md) for how features are activated, when they run and how
they are repaired.

Activate it in both places, so the CLI is there before a user is signed in:

```yaml
apiVersion: agentworks/v1
kind: vm-template
metadata:
  name: cloud-vm
spec:
  features:
    azure: {}
---
apiVersion: agentworks/v1
kind: agent-template
metadata:
  name: cloud-agent
spec:
  features:
    azure:
      auth:
        method: client-secret
        tenant: 00000000-0000-0000-0000-000000000000
        client_id: 11111111-1111-1111-1111-111111111111
        client_secret: azure-agent-sp
      subscription: 22222222-2222-2222-2222-222222222222
```

`tenant` and `client_id` are the tenant ID and the service principal's application (client) ID.
`subscription` is optional: a subscription ID or name to make the default.

A service principal that can see no subscription is signed in with access to the tenant only. Set
`require_subscriptions: true`, at the same level as `auth`, to make setup fail instead. That also
catches a subscription list that Azure returned empty by mistake. It does not end an existing
sign-in: a service principal that an earlier setup signed in stays signed in, and setup reports it.

Naming a `subscription` does not replace the flag. A service principal that has lost all its access
can still pass a reinit, because the Azure CLI keeps the entry an earlier sign-in saved for that
subscription.

`auth.method` names the credential:

- `client-secret` takes `client_secret`, a declared secret that holds the client secret.
- `client-certificate` takes `certificate`, a declared secret that holds a PEM with the certificate
  and its unencrypted private key. It needs `az` 2.66.0 or later.

```yaml
auth:
  method: client-certificate
  tenant: 00000000-0000-0000-0000-000000000000
  client_id: 11111111-1111-1111-1111-111111111111
  certificate: azure-agent-cert
```

The Azure CLI stores a certificate's path, not its content, and reads the file again whenever it
needs a token. So with `client-certificate` the PEM stays at `~/.config/agentworks/azure/client.pem`
in that user's home, mode 0600, for as long as the feature is active. It is one of the user's
[declared files](features.md#files-a-feature-keeps): it is written before each sign-in, takes a
rotated value at the next reinit, and is removed with the activation.

`agw resource explain feature/azure` documents the fields.

### Installing and updating the CLI

The activation on the VM's template takes no settings of its own. What it does at `agw vm create`
and every `agw vm reinit` depends on where the VM's `az` came from:

- **The VM has no `az`.** The feature downloads Microsoft's installer and runs it as root. That adds
  Microsoft's apt repository and installs the latest release.
- **The feature installed it.** Every `agw vm reinit` runs the same installer again, which updates
  `az` when there is a newer release. The update reaches every user of the VM.
- **Something else installed it**, such as the `az-cli` install command, the VM's image or a person.
  The feature never changes it. It checks that the version is 2.66.0 or later, and setup fails with
  both versions if it is older. Update that install yourself, or remove it and run `agw vm reinit`
  so that the feature installs its own.

The feature looks for `az` on the standard system `PATH`. It does not see one that only the admin
has, or one that a shell startup file makes visible, and installs its own beside it.

It runs after the admin's own setup and before the admin's features and any agent's setup. That is
too late for the admin's user install commands and Git credential checks: if one of those calls
`az`, use the plugin's `az-cli` system install command instead. Otherwise choose the feature, and do
not select both. The command runs first and installs `az` once, so the feature would then only check
its version. To move an existing VM from the command to the feature, stop selecting the command,
activate the feature, run `sudo apt-get remove azure-cli` on the VM, and run `agw vm reinit`.

The installer receives the proxy variables (`http_proxy`, `https_proxy`, `all_proxy` and `no_proxy`,
in either case) from the VM's `env` and from the activation's own private `env`, which wins. It
receives nothing else from either.

After a failed install, the next `agw vm reinit` tries again. Two failures need a wait first:

- Another apt or dpkg process held the lock, which the quoted output names. Wait for it to finish.
- The install passed its deadline. The installer may still be running on the VM.

Removing the activation leaves `az` and Microsoft's apt repository in place, as Agentworks does with
every system package, and a reinit no longer updates it. Activating the feature again resumes the
updates. To keep the install and manage it yourself, delete
`/var/lib/agentworks/features/azure/az-installed` on the VM. The feature then treats that `az` as
one something else installed.

### Signing a user in

At `agw agent create` and at every `agw agent reinit` (for the admin, `agw vm create` and
`agw vm reinit`) the feature:

1. Checks that `az` is on the user's path. If it is not, setup for this feature fails with a hint to
   activate `azure` on the VM's template and run `agw vm reinit`.
2. Signs in as the service principal. A client secret is sent on the sign-in command's standard
   input, so it is in no command line and no environment; a certificate is named by its path. The
   command's output is kept out of the operation log. A service principal with no subscription signs
   in at tenant level, unless `require_subscriptions` is set.
3. Selects `subscription` as the default, when one is configured.
4. Verifies with `az account show` that the active account is that service principal in that tenant.
   Setup fails, naming the account it found, if selecting the subscription activated a different
   signed-in account. No access token is requested or printed.
5. Signs out the client an earlier config of this activation named, when the client changed. This
   happens only after the new sign-in verified, and it removes the credential the Azure CLI stored
   for that client. The Azure CLI signs out by client, so changing only the tenant of the same
   client leaves the old tenant's entry in place.
6. With `client-certificate`, emits `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and
   `AZURE_CLIENT_CERTIFICATE_PATH` to the user's environment. These are the names the Azure SDKs'
   environment credential reads, so tools built on an SDK find the same identity in that user's
   sessions and shells. `client-secret` emits no environment: the SDKs would need the secret itself,
   which would then be in every session.
7. Emits a hint named `azure-cli` for the user's agent. It names the service principal, the tenant
   and the configured default subscription. It tells the agent to run `az` directly, not to sign in
   itself, and to tell the operator if `az` reports the sign-in missing or expired, since a reinit
   of the user is what repeats it. It holds identifiers only. To have the user's sessions receive
   it, activate their harness integration on the same template: see "Emitted hints" in the
   [features guide](features.md#emitted-hints). A hint you declare on the same template under that
   name replaces it.

If any step from the sign-in on fails, or you interrupt it, the feature signs the new client out
again before it reports the failure, unless the earlier config named the same client. If that
sign-out fails too, setup says so. A sign-in that was cut off, by Ctrl-C or a lost connection, can
still finish on the VM afterwards and store the new credential. When you were changing from one
service principal to another, setup says so: complete a reinit with the new configuration before you
change or remove it.

Signing in again on every reinit is deliberate, so a rotated secret is picked up. It has two costs:
a transient Microsoft Entra failure marks a working sign-in failed for that reinit, and without
`subscription` configured a new sign-in resets a default subscription someone changed by hand.

What a failed reinit leaves depends on what changed:

- **The config did not change.** The hint and environment from the last successful run are kept.
  Setup reports that they may be out of date.
- **The config changed, and the old or the new method is `client-certificate`.** The hint and
  environment are withdrawn as the reinit starts, before the certificate file is replaced or
  removed, and return when a reinit succeeds. If that reinit stops before it reaches the harness
  integrations, a copy of the hint that one of them placed on the VM stays until the next reinit. An
  earlier identity whose certificate file was replaced or removed may get no new tokens until then,
  which setup also reports.
- **The config changed between two client secrets.** The hint is kept. If the new sign-in was
  refused, the earlier identity stays as it was before that reinit. If a later step failed, such as
  selecting a subscription, `az` may no longer work as the earlier identity until a reinit succeeds,
  which setup also reports.

Removing the activation signs the recorded service principal out at the user's next reinit and
removes the hint, the environment and the certificate file. If `az` is missing then, the removal
stays pending and what `az` stored, a client secret included, stays on the VM until `az` is back or
the user is deleted. The certificate file does not wait for `az`. It is removed unless it was edited
or replaced on the VM since Agentworks wrote it. In that case it is left in place with one warning
and is no longer tracked, so remove it yourself.

### What this protects, and what it does not

Agentworks keeps the client secret or certificate out of the VM's, the user's and every session's
environment, out of its own state, and out of its logs. It does not keep the credential off the VM.
After a successful sign-in the Azure CLI stores a client secret in plaintext in
`~/.azure/service_principal_entries.json` in that user's home, and a certificate's PEM, private key
included, stays in `~/.config/agentworks/azure/client.pem`. For an agent those files are readable by
the agent, and so by every session that runs as it. Give the service principal only the access you
would give the agent itself, and rotate its credential as you would any that an agent can read.

### Effect on Azure DevOps git credentials

The plugin's `azdo` git-credential provider has an `az-cli` mode that mints tokens from the same
user's `az` sign-in. Activating this feature for a user decides which identity that mode uses for
them. On an agent's first create the provider checks that sign-in before this feature has run, so
with `runup_git_credentials` on it warns once that the credentials are unavailable. They work once
the create finishes.
