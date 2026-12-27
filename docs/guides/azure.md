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

## Sign the Azure CLI in for an agent or the admin

The same plugin publishes `feature/azure`, which signs the Azure CLI (`az`) in for one user of a VM
on any platform, not only an `azure-vm` site. It works for an agent, through an `agent-template`,
and for a VM's admin, through an `admin-template`. See [Features](features.md) for how features are
activated, when they run and how they are repaired.

The feature does not install `az`. Select the plugin's `az-cli` system install command on the VM's
template so the CLI is there before the feature runs, then activate the feature for the user:

```yaml
apiVersion: agentworks/v1
kind: vm-template
metadata:
  name: cloud-vm
spec:
  system_install_commands: [az-cli]
---
apiVersion: agentworks/v1
kind: agent-template
metadata:
  name: cloud-agent
spec:
  features:
    azure:
      auth:
        method: service-principal
        tenant: 00000000-0000-0000-0000-000000000000
        client_id: 11111111-1111-1111-1111-111111111111
        client_secret: azure-agent-sp
      subscription: 22222222-2222-2222-2222-222222222222
```

`auth.method` is `service-principal`, the one method. `tenant` and `client_id` are the tenant ID and
the service principal's application (client) ID. `client_secret` names a declared secret that holds
the client secret. `subscription` is optional: a subscription ID or name to make the default.
`agw resource explain feature/azure` documents the fields.

At `agw agent create` and at every `agw agent reinit` (for the admin, `agw vm create` and
`agw vm reinit`) the feature:

1. Checks that `az` is on the user's path. If it is not, setup for this feature fails with a hint to
   add `az-cli` to the VM's template and run `agw vm reinit`.
2. Signs in as the service principal. The client secret is sent on the sign-in command's standard
   input. It is in no command line and no environment, and that command's output is kept out of the
   operation log. A service principal with no subscription signs in at tenant level.
3. Selects `subscription` as the default, when one is configured.
4. Verifies with `az account show` that the active account is that service principal in that tenant.
   Setup fails, naming the account it found, if selecting the subscription activated a different
   signed-in account. No access token is requested or printed.
5. Signs out the client an earlier config of this activation named, when the client changed. This
   happens only after the new sign-in verified. The Azure CLI signs out by client, so changing only
   the tenant of the same client leaves the old tenant's entry in place.

6. Emits a hint named `azure-cli` for the user's agent. It names the service principal, the tenant
   and the configured default subscription. It tells the agent to run `az` directly, not to sign in
   itself, and to tell the operator if `az` reports the sign-in missing or expired, since a reinit
   of the user is what repeats it. It holds identifiers only. To have the user's sessions receive
   it, activate their harness integration on the same template: see "Emitted hints" in the
   [features guide](features.md#emitted-hints). A hint you declare on the same template under that
   name replaces it.

If any step from the sign-in on fails, the feature signs the new client out again before it reports
the failure, unless the earlier config named the same client. If that sign-out fails too, setup says
so.

Signing in again on every reinit is deliberate, so a rotated secret is picked up. It has two costs:
a transient Microsoft Entra failure marks a working sign-in failed for that reinit, and without
`subscription` configured a new sign-in resets a default subscription someone changed by hand.

A reinit that fails keeps the hint from the last successful run, which can then describe a sign-in
the failure changed. Setup reports that, and the record keeps the note until a reinit succeeds.

Removing the activation signs the recorded service principal out at the user's next reinit and
removes the hint. If `az` is missing then, the removal stays pending and the secret `az` stored
stays on the VM until `az` is back or the user is deleted.

### What this protects, and what it does not

Agentworks keeps the client secret out of the VM's, the user's and every session's environment, out
of its own state, and out of its logs. It does not keep the secret off the VM. After a successful
sign-in the Azure CLI stores a service principal's secret in plaintext in
`~/.azure/service_principal_entries.json` in that user's home. For an agent that file is readable by
the agent, and so by every session that runs as it. Give the service principal only the access you
would give the agent itself, and rotate its secret as you would any credential an agent can read.

### Effect on Azure DevOps git credentials

The plugin's `azdo` git-credential provider has an `az-cli` mode that mints tokens from the same
user's `az` sign-in. Activating this feature for a user decides which identity that mode uses for
them. On an agent's first create the provider checks that sign-in before this feature has run, so
with `runup_git_credentials` on it warns once that the credentials are unavailable. They work once
the create finishes.
