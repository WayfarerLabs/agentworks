# Using Proxmox with agentworks

Proxmox VE is a server virtualization platform based on KVM/QEMU. Agentworks provisions VMs by
cloning a Debian 13 Trixie cloud-init template that you prepare once on your Proxmox node.

> **Enable the proxmox plugin first.** The Proxmox VM platform ships as an opt-in system plugin, so
> before any proxmox site will work you must enable it in your `config.toml`:
>
> ```toml
> [plugins]
> system = ["proxmox"]
> ```
>
> Until you do, a proxmox `vm-site` is present-but-not-ready with an "enable plugin `proxmox`" hint
> and every VM command on it is refused (never an unknown-name error). `agw doctor` lists the plugin
> and its enable state. Step 2 below repeats this alongside the site declaration.

## Prerequisites

- A Proxmox VE 8.x or 9.x server accessible from your workstation
- Root SSH access to the Proxmox host for one-time setup
- A storage volume that supports VM disk images, including directory storage such as `local` or a
  block-backed pool such as LVM-thin or ZFS
- A working Proxmox subscription or no-subscription package repository if `libguestfs-tools` is not
  already installed. The setup script does not change package sources.

Run Tailscale on the Proxmox host to keep the API and provisioned VMs accessible over the tailnet
without exposing the Proxmox API or VM SSH ports to the public internet. Setting up Tailscale on the
Proxmox host is outside the scope of this guide; see the
[Tailscale Linux documentation](https://tailscale.com/kb/1031/install-linux) for instructions.

## Step 1: Run the setup script

Agentworks includes a setup script that handles all Proxmox-side configuration in one step:

- Creates a Debian 13 Trixie cloud-init VM template with `qemu-guest-agent`
- Creates an `agentworks` resource pool for VM isolation
- Creates Proxmox VE version-compatible, least-privilege custom roles and ACLs
- Creates a dedicated API user and token

Copy the script to your Proxmox host and run it as root:

```bash
scp scripts/proxmox-setup.sh root@<proxmox-host>:/tmp/
ssh -t root@<proxmox-host> bash /tmp/proxmox-setup.sh <vmid> <storage> <bridge>
```

For example:

```bash
scp scripts/proxmox-setup.sh root@pve.monkey-cat.ts.net:/tmp/
ssh -t root@pve.monkey-cat.ts.net bash /tmp/proxmox-setup.sh 9001 local vmbr0
```

To tear down all agentworks resources (template, pool, roles, user):

```bash
scp scripts/proxmox-teardown.sh root@<proxmox-host>:/tmp/
ssh -t root@<proxmox-host> bash /tmp/proxmox-teardown.sh <vmid>
```

| Argument  | Description              | Default     |
| --------- | ------------------------ | ----------- |
| `vmid`    | VMID for the template    | `9001`      |
| `storage` | Storage volume for disks | `local-lvm` |
| `bridge`  | Network bridge           | `vmbr0`     |

The script builds Agentworks' current Debian release; it does not expose an operating-system or
release selector. Bookworm-era setup used VMID 9000, so the Trixie script defaults to 9001. Do not
reuse a Bookworm template VMID: choose another unused value if 9001 is occupied. On a rerun the
script skips an existing template only when its name and Agentworks release tags match; otherwise it
stops before printing a misleading Trixie mapping. At the end it prints the config block and token
secret for your agentworks config. Both file-backed directory storage and block-backed storage are
supported; the script attaches the volume identifier that Proxmox records during import.

### Security model

The setup script follows least-privilege principles:

- **Custom roles** with only the privileges agentworks needs (no snapshots, backups, migrations,
  console access)
- **Pool-scoped ACLs** so the token can only manage VMs in the `agentworks` pool
- **Dedicated token** that inherits only the scoped user's permissions (`--privsep=0`)
- **Scoped storage/template/SDN access** to only the specific resources needed

**The token can:** Clone the template, configure/start/stop/delete VMs in the `agentworks` pool,
query the guest agent, and allocate disk space on the specified storage.

**The token cannot:** Manage VMs outside the pool, access other storage, take snapshots, create
backups, migrate VMs, access the console, or manage users/nodes/cluster config.

The `AgentworksVM` role uses `VM.Monitor` for QEMU Guest Agent access on Proxmox VE 8. On Proxmox VE
9 it uses `VM.GuestAgent.Unrestricted`, which is required for guest exec and also authorizes the
network inspection endpoint Agentworks uses. The setup script selects the matching role from the
installed Proxmox VE major version and refuses unknown major versions.

### Manual setup

If you prefer to set things up manually, see the script source for the exact commands. The key
components are:

- A Debian 13 Trixie cloud-init template with `qemu-guest-agent` pre-installed
- A resource pool (`agentworks`) to scope API permissions
- Custom roles: `AgentworksVM`, `AgentworksTemplate`, `AgentworksStorage`, `AgentworksSDN`
- ACLs on `/pool/agentworks`, `/vms/<template>`, `/storage/<storage>`, `/sdn/zones/localnetwork`

## Step 2: Configure agentworks

First enable the proxmox plugin in `config.toml` (see the note at the top of this guide), otherwise
the site you declare next is not-ready and refused at use:

```toml
[plugins]
system = ["proxmox"]
```

Then declare a `vm-site` resource for the cluster. Save this (any filename) under
`~/.config/agentworks/resources/`, filling in the values the setup script printed:

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: proxmox
spec:
  platform:
    name: proxmox
    api_url: "https://pve.example.com:8006"
    node: pve
    token_id: "agentworks@pam!agentworks"
    template_vmids:
      trixie: 9001
    storage: data
    bridge: vmbr0
    pool: agentworks
    verify_ssl: true
```

`agw resource explain vm-platform/proxmox` documents every field above with its type, whether it is
required, and its default; `agw resource sample vm-site` prints a commented starter to edit. Two
values map to things this guide produced rather than to anything Proxmox calls by that name:
`token_id` is the `full-tokenid` the setup script printed, and `template_vmids.trixie` is the VMID
you gave the current template. `node` is the node name in the Proxmox UI sidebar, usually `pve`. The
old `template_vmid` scalar remains readable only as a legacy Bookworm mapping and cannot satisfy
current Trixie creation.

A site without `template_vmids.trixie` remains loadable for best-effort operations on existing VMs.
New VM creation validates the concrete core-selected release during preflight and fails before the
command's secret-resolution phase or Proxmox API authentication when that mapping is missing. After
cloning and bootstrapping the mapped template, the platform returns the VM's Tailscale address, and
core reads the live guest's `/etc/os-release` over SSH at that address as the first check of the VM
contract. A missing, non-Debian, or wrong-release observation retains an addressable failed VM row
for explicit deletion. There is no configuration switch to skip the check.

For 0.13 configuration migration, see [Upgrading to 0.14](upgrading-to-0.14.md).

The API token value is an ordinary agentworks secret named `proxmox-token` (auto-declared; rename
per site via the `token_secret` key). The default env-var backend reads it from:

```bash
export AW_SECRET_PROXMOX_TOKEN="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
```

With no env var set, agentworks prompts for it when a command needs it.
`agw secret describe proxmox-token` shows how it resolves.

To use a different environment variable, declare a secret backend mapping:

```yaml
apiVersion: agentworks/v1
kind: secret
metadata:
  name: proxmox-token
spec:
  backend_mappings:
    env-var: PROXMOX_TOKEN_SECRET
```

## Step 3: Create a VM

```bash
agw vm create test-vm --site proxmox
```

Or set the site as your default:

```toml
[defaults]
site = "proxmox"
```

## Lifecycle commands

```bash
agw vm stop test-vm
agw vm start test-vm
agw vm describe test-vm
agw vm delete test-vm
```

On Proxmox, `vm stop` uses the platform's hard power-off operation. It does not request a graceful
guest shutdown. Save and flush work before stopping; request shutdown inside the guest when a
graceful shutdown is needed.

Proxmox gives a freed VM ID to the next VM created, so every command that reaches a VM by its ID
(`vm start`, `stop`, `describe`, `recover`, `rekey` and `delete`) first checks that the guest
holding the ID still carries the name its create gave it, the VM's hostname. A VM whose ID nothing
holds any more, or whose ID another guest now holds, is gone: `agw vm delete` removes its row and
host-key record without touching that other guest, warning with the ID and the guest's name, and
every other command refuses it and names `agw vm delete`. When the API token cannot audit the guest
holding the ID, every command refuses, since nothing shows whether that guest is the VM: check it in
the Proxmox web UI, and grant the token `VM.Audit` on `/vms/<vmid>` so agw can tell. Only
`agw vm delete`, whose aim is removing the guest, also suggests deleting it there yourself; or run
`agw vm delete --force` to remove the row once you know.

Otherwise `agw vm delete` stops and deletes the VM, and succeeds once Proxmox's destroy task
completes or a failed delete leaves the ID free. A delete that Proxmox refuses (a locked VM) or that
gets no answer keeps the VM's row and its host-key record, so run it again once the cause is fixed,
or delete the VM in Proxmox yourself and run `agw vm delete --force`. When a failed or interrupted
create cannot remove its clone, it names the VM ID and node and keeps the VM in a failed state for
`agw vm delete` to remove. A create rollback likewise touches only a guest carrying the new VM's
name, so a create that lost its ID to another create leaves that VM alone.

Delete logs the VM's node out of Tailscale through the guest agent before it deletes the VM, best
effort, and does not tear down guest sessions first. When the logout does not run or fails, delete
reports the VM and its recorded tailnet address, not a verified Tailscale device name. Identify and
confirm the VM's device in the Tailscale admin console before removing it. A VM whose site cannot be
bound, such as one whose API token secret is unset, is not deleted either: delete refuses, naming
its VM ID and node. `--force` also deletes dependent workspaces, agents and sessions, and removes
the row whenever the VM could not be deleted, naming its VM ID and node; it does not skip the
confirmation prompt, so pass `--yes` for that.

### Native recovery and interactive access

Agentworks uses QEMU Guest Agent as the root channel that works without Tailscale: create's
bootstrap and Tailscale join, `agw vm recover`, `vm rekey` and the logout during deletion run their
root scripts through it. Before each script, Agentworks waits up to about two minutes for the guest
agent to answer, since a VM that has just started has none running yet; a VM whose agent never
answers fails with nothing dispatched. That wait comes before the script's own time limit, so a VM
that is still starting never shortens it, and the limit takes `AGW_MAX_NETWORK_LATENCY_SECONDS` on
top for a slow link to the Proxmox API. Create's wait for cloud-init gives cloud-init seven minutes,
and when the agent answered and then lost the script, as when cloud-init restarts it, asks again
within them. A create from a template without the agent fails after that first two-minute wait, with
nothing dispatched. A started VM that does not answer over Tailscale SSH fails `vm start` with a
hint to check the path with `tailscale ping` before choosing more time for a slow link or
`agw vm recover`, which can also restart a broken SSH server here, since the guest agent does not
depend on it.

QEMU Guest Agent does not provide an interactive terminal, so `vm shell --platform` is unavailable
for Proxmox. Use the Proxmox web UI's serial console for interactive access. Normal Agentworks work
continues to use Tailscale SSH and never falls back to QGA automatically.

## How it works

When you run `agw vm create <name> --site proxmox`:

1. Clones the template into the `agentworks` pool via the Proxmox REST API
2. Configures CPU, memory, cloud-init user/SSH keys, and DHCP networking
3. Starts the VM
4. Waits for cloud-init and runs the bootstrap script through QEMU Guest Agent, which installs
   system packages and Tailscale and configures the admin user (the first of these waits for the
   guest agent to answer)
5. Joins Tailscale through QEMU Guest Agent, with the auth key on the script's stdin, and reads the
   VM's Tailscale address the same way
6. Returns that address to core, which connects over Tailscale SSH, records the VM's host key,
   checks the VM contract (the live Debian release first), and completes initialization

After provisioning, normal operations use Tailscale SSH, as they do on every platform.

## Troubleshooting

### The guest agent does not answer

A root script fails with
`the QEMU guest agent of Proxmox VM <vmid>@<node> did not answer, so no script was dispatched` when
the agent does not answer within about two minutes. Create's wait for cloud-init stops there too: it
asks again only when the agent answered and then lost the script, as when cloud-init restarts it.
Check:

- The guest agent is installed in the template (the setup script handles this via `virt-customize`)
- The guest agent is enabled in the VM config (`qm set <vmid> --agent enabled=1`)
- The VM has finished booting: connect with `qm terminal <vmid>` to check

### Create fails with `QGA status failed` during the bootstrap

A template whose `qemu-guest-agent` package has an upgrade pending fails every create: the bootstrap
upgrades the package, the agent restarts mid-script and forgets the script, and the next status poll
fails with the agent's own reason (`Agent error: PID <pid> does not exist`). Keep the template's
cloud-init `ciupgrade` option on, as it is by default, so the upgrade happens during cloud-init,
whose wait survives the restart, or build the template with its packages already upgraded.

### The token secret won't resolve

Set it for the env-var backend (`export AW_SECRET_PROXMOX_TOKEN="your-secret-here"`) or let the
prompt backend ask. `agw secret list` shows each source's static mapping.
`agw secret describe proxmox-token` and `agw secret verify proxmox-token` perform provider-aware,
value-free previews; add `--allow-interaction` when a definitive answer may prompt or authenticate.
`agw doctor` uses the no-impact preview, which may read and safely discard a provider value but
never returns it.

### "401 Unauthorized" from the API

- Verify `token_id` matches the `full-tokenid` from the setup script output
- Verify the `proxmox-token` value matches the token secret from the setup script
- Re-run the setup script to verify all ACLs are in place

### Permission denied on clone or network

Check that all four ACLs are set (re-run the setup script if unsure):

- `AgentworksVM` on `/pool/agentworks`: VM lifecycle within the pool
- `AgentworksTemplate` on `/vms/<template_vmid>`: clone permission on the template
- `AgentworksStorage` on `/storage/<storage>`: disk allocation
- `AgentworksSDN` on `/sdn/zones/localnetwork`: network bridge access

### Package metadata cannot be loaded during setup

When `libguestfs-tools` is absent, the setup script installs it before customizing the Debian image.
Configure either a working Proxmox subscription repository or the Proxmox no-subscription
repository, then rerun the script. The script does not alter package sources.

### Self-signed certificate errors

Keep certificate verification enabled and trust your Proxmox certificate authority on the
workstation. Python's TLS trust configuration also accepts `SSL_CERT_FILE` pointing to a PEM CA
bundle; set it in the environment running Agentworks. The certificate must still match the site's
API hostname.

`verify_ssl: false` in the site's `platform` table disables certificate verification entirely. Use
it only when that is the trust policy you intend for this site.
