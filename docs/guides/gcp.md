# Using Google Cloud with Agentworks

Agentworks provisions Debian 13 Trixie VMs on Google Compute Engine through the opt-in `gcp` system
plugin. Each site targets one project and zone and may select one subnet in that zone's region. The
same plugin provides the `gcp-secret-manager` backend for exact text secrets in a global project or
a regional Secret Manager parent.

## Enable the plugin

Add `gcp` to the system-plugin list in `~/.config/agentworks/config.toml`:

```toml
[plugins]
system = ["gcp"]
```

The plugin is installed but disabled by default. Without this opt-in, its `gcp-gce` capability row
is present but disabled and any site that names it is not-ready with an enable-plugin hint. Its
`gcp-secret-manager` backend is also disabled until the plugin is enabled.

## Secret Manager

Declare a `secret-source` selecting `gcp-secret-manager`, with an explicit `project` and optional
`location`, and put the source name in `[secret_config].sources`. The backend uses unattended ADC,
including checked file-based federation, without running gcloud or prompting for login. Direct
mappings read a secret's `latest` version or an explicit numeric version/alias. A labels-only
mapping selects the unique newest secret item matching all exact key/value pairs and reads its
`latest` version. It uses Secret Manager labels, not Resource Manager tags.

Enable the Secret Manager API (`secretmanager.googleapis.com`). Grant the identity
`secretmanager.versions.access` for the intended secrets; labels additionally need
`secretmanager.secrets.list` on the configured parent. Listing may lag changes and does not form an
atomic snapshot with access. Denials and selected-item read failures stop lookup without choosing an
older item. Preview validates and discards plaintext. Both environment and declared-file consumers
use the existing shared resolution batch; file application retains only the selected item identity.

See
[secret source configuration](../../cli/agentworks/secrets/README.md#configuring-google-secret-manager)
for manifest examples, supported credential forms, regional addresses and exact payload rules.

## Optional guest Google Cloud CLI

A VM template may request the plugin's `gcloud-cli` apt package:

```yaml
spec:
  apt_packages: [gcloud-cli]
```

The package depends on the plugin's `apt-source/google-cloud-cli` resource, which declares Google's
official Debian repository, signing key, and `/usr/share/keyrings/cloud.google.gpg` keyring. Normal
VM initialization configures that source and installs the `google-cloud-cli` Debian package through
the shared apt path. No install-command or embedded installer script is involved.

This is guest tooling only. GCE provisioning uses the Python SDK with the selected host-side
credential, either ADC or the declared service-account secret. Neither enabling `gcp` nor selecting
the guest package runs `gcloud auth`, changes host credentials, configures a guest account, or makes
`gcloud` a lifecycle dependency.

## Google Cloud prerequisites

Before declaring a site:

1. Enable the Compute Engine API (`compute.googleapis.com`) in the target project.
2. Give the selected host identity permission to read the project, zone, machine/image/disk types,
   network and firewall state, and to create, start, resume, stop, and delete instances, their boot
   disks, and classic VPC firewall rules. The predefined `Compute Instance Admin (v1)` and
   `Compute Security Admin` roles are a straightforward starting point. The list below is the
   effective permission set, plus one network-mode addition. A target-project custom role covers
   target resources; Google's public-image access supplies `compute.images.getFromFamily` and
   `compute.images.useReadOnly` on `debian-cloud`.

   ```text
   compute.diskTypes.get
   compute.disks.create
   compute.firewalls.create
   compute.firewalls.delete
   compute.firewalls.get
   compute.firewalls.list
   compute.globalOperations.get
   compute.images.getFromFamily
   compute.images.useReadOnly
   compute.instances.create
   compute.instances.delete
   compute.instances.get
   compute.instances.resume
   compute.instances.setMetadata
   compute.instances.setTags
   compute.instances.start
   compute.instances.stop
   compute.machineTypes.get
   compute.networks.get
   compute.networks.updatePolicy
   compute.projects.get
   compute.zoneOperations.get
   compute.zones.get
   ```

   For a site that uses the project's `default` network, add:

   ```text
   compute.networks.use
   compute.networks.useExternalIp
   ```

   For a site that names a configured subnet, add:

   ```text
   compute.subnetworks.get
   compute.subnetworks.use
   compute.subnetworks.useExternalIp
   ```

   Agentworks creates the boot disk as part of `instances.insert` and marks it for automatic
   deletion with the instance. It makes no separate disk-delete request. No guest service-account
   impersonation permission is required because Agentworks attaches no guest service account or
   OAuth scopes.

3. Provide either the project's `default` network or a subnet in the zone's region. The subnet and
   network must belong to the target project; this version does not support Shared VPC host-project
   indirection.
4. Ensure quota exists for the instance, vCPU, balanced persistent disk, ephemeral external IPv4,
   two create-time firewall rules, and one additional rule per simultaneous native SSH route.
5. Allow outbound HTTPS from the VM so Debian packages and Tailscale can be reached.

The selected VPC network must report
`networkFirewallPolicyEnforcementOrder = AFTER_CLASSIC_FIREWALL`. Agentworks installs a classic
priority-1 all-ingress deny for the VM tag and opens only priority-0 TCP/22 allows scoped to the
operator's current public IPv4 plus `operator.ssh_allow_cidrs`. It refuses applicable classic
priority-0 allows and conflicting priority-0 SSH denies before mutation.

Organization or folder firewall policies evaluate outside the ordinary project Compute boundary.
This release does not inspect them. The project is supported only when no higher-level policy
terminal-allows ingress around the VPC deny or denies the operator's scoped SSH route.

## Authenticate the host

Ambient mode uses Google Application Default Credentials (ADC), including credentials produced by:

```bash
gcloud auth application-default login
```

A workload identity or other ADC source is preferable to a long-lived key where your environment
supports one. Declare the site with ambient auth (the `auth` table may also be omitted because this
is its declared default):

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: gcp-dev
spec:
  platform:
    name: gcp-gce
    project_id: agentworks-dev
    zone: us-central1-a
    auth: { mode: ambient }
```

To use one explicit service account, store the complete JSON document as one Agentworks secret. Do
not put a key-file path or split credential fields in the site. The default secret name is
`gcp-service-account-key`:

```yaml
spec:
  platform:
    name: gcp-gce
    project_id: agentworks-dev
    zone: us-central1-a
    subnet: app-subnet
    auth:
      mode: service-account
      secret: gcp-service-account-key
```

For the default `env-var` secret source, put the whole downloaded file into the expected environment
variable unchanged. Bash command substitution normally removes terminal newlines, so append one
marker inside the substitution and remove only that marker afterward:

```bash
AW_SECRET_GCP_SERVICE_ACCOUNT_KEY="$(cat /secure/path/agentworks-key.json; printf x)"
export AW_SECRET_GCP_SERVICE_ACCOUNT_KEY="${AW_SECRET_GCP_SERVICE_ACCOUNT_KEY%x}"
```

In native PowerShell (not a Bash-compatible shell), read the file as one exact string:

```powershell
$env:AW_SECRET_GCP_SERVICE_ACCOUNT_KEY = [System.IO.File]::ReadAllText(
    "C:\secure\agentworks-key.json"
)
```

Protect the source file and environment as credentials. Agentworks parses this value only to build
the selected derived credential; it does not persist the JSON, attach it to the guest, or fall back
to ADC if the explicit document is rejected. Ordinary LF or CRLF formatting, including a terminal
line ending, is accepted without compaction, base64 encoding, or rewriting.

## Choose machine capacity

The built-in catalog is the E2 standard ladder starting at `e2-standard-2` (2 vCPUs, 8 GiB), so an
ordinary two-vCPU template receives two sustained vCPUs. To opt into lower-cost shared-core types,
replace the site's catalog with an explicit override such as:

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: gcp-shared-core
spec:
  platform:
    name: gcp-gce
    project_id: agentworks-dev
    zone: us-central1-a
    machine_types:
      - cpus: 2
        memory: 2
        type: e2-small
        arch: x86_64
      - cpus: 2
        memory: 4
        type: e2-medium
        arch: x86_64
```

The `cpus` values describe the two vCPUs visible to the guest. They do not describe sustained
capacity: `e2-small` sustains 0.5 aggregate vCPU and `e2-medium` sustains 1 aggregate vCPU, both
with automatic bursting. An override replaces the built-in catalog, so include every type the site
may select. Selection is independent of declaration order. Agentworks chooses the smallest entry
that satisfies both requested CPU and memory, then uses provider type and architecture as stable
tie-breakers for equal shapes.

Before mutation, Agentworks requires the live machine's guest CPU and memory fields to be present
and positive, then verifies that they match the declaration. Missing fields, non-positive fields,
and positive declaration mismatches are distinct configuration errors. It also verifies optional
architecture, Persistent Disk capacity, and required accelerators. A machine with no Persistent Disk
capacity explicitly reported by the provider, or a required guest accelerator, is outside the
current CPU-only Debian 13 and `pd-balanced` boot-disk boundary and fails as a configuration error.
An omitted disk-capacity field remains unknown and proceeds to `instances.insert`. This check uses
provider fields, not the machine-type name.

Compute Engine has no read-only validator for every machine-type and boot-disk pair. A remaining
definitive `instances.insert` rejection therefore names the selected machine type and asks you to
verify IAM, quota, and request prerequisites first, then its CPU-only Debian 13 and `pd-balanced`
compatibility, while Agentworks performs bounded rollback. It never renders the provider's message,
code, or object.

## Create and operate a VM

Validate the declared surface before creating anything:

```bash
agw resource explain vm-platform/gcp-gce
agw doctor
agw vm create build-1 --site gcp-dev
```

Create resolves the project, zone, network, operator prefixes, live machine type, Debian image,
balanced disk type, and every stable name before its first insert. The final instance request has an
auto-deleted boot disk, no guest service account, an explicit IPv4-only interface, and one lifetime
ephemeral external access config. The retained startup metadata contains no Tailscale or Google
credential. After its durable success marker appears, Agentworks joins the VM to the tailnet once,
as root (`sudo` behind the admin's SSH to the external address), with the Tailscale key only on the
join script's stdin (`tailscale up --auth-key=file:/dev/stdin`), and then reads the VM's Tailscale
address the same way. If the address cannot be read, it logs the node out and the create fails and
rolls back. The resulting VM row records the original canonical operator SSH source prefixes so
later cleanup can reconstruct the create-time allow independently; it still does not store the VM's
external IPv4.

Starting a GCE VM resumes a suspended instance and starts a terminated instance. If shutdown or
suspension is still in progress, Agentworks waits within the power-state timeout for it to settle
before choosing the operation. An instance that is already running needs no power operation. Each
read verifies the stored provider instance ID; operation responses must match the expected request
and provider target. Power operations preserve the VM's identity and initialization state.

Start, resume, and stop operation waits run synchronously on their caller with a nominal 300-second
SDK polling timeout. An in-flight status refresh can exceed that budget, so it is not a total
command wall-clock bound. These waits create no background SDK waiter that can outlive the caller.
Ctrl-C propagates when the synchronous SDK call permits it; local interruption does not cancel the
cloud action or prove it did not happen. A timeout or interruption does not trigger an opposite
power action or resource cleanup. Inspect the named instance before retrying an uncertain operation.

Create, delete, firewall, and native SSH-route operation waits use the separate hard-wall wait.
Those waits stop waiting when their wall-clock budget expires, but the underlying SDK call can
continue on its bounded-call thread. Their existing reconciliation and cleanup rules still apply; a
local timeout does not establish that the cloud mutation failed without effects.

If Google Cloud reports insufficient zonal instance capacity, Agentworks treats that completed
operation as a definitive failure, names the selected zone, and rolls back the partial create. Retry
later or select another zone that is compatible with the configured subnet, network, and machine
type. A global operation capacity failure says only to retry later and does not attribute the
failure to the VM zone. This differs from an indeterminate wait: when Agentworks cannot establish
the operation outcome, inspect the named resource before retrying. Agentworks does not render the
provider's error message, details, or raw error code in either case.

The external IPv4 is an outbound and recovery route, not standing inbound exposure. Agentworks reads
it live after power transitions and never stores it. After Tailscale is ready, Agentworks closes the
bootstrap allow; if closure cannot be proven, it retains and reports the rule. After a successful
close only the priority-1 deny remains. Every script Agentworks runs over the external address
(`vm recover`, `vm rekey`, and the Tailscale logout at `vm delete`) and every `vm shell --platform`
session opens a fresh UUID-named scoped SSH allow and removes only its own rule when that script or
session ends, then tries again to close a bootstrap allow that create could not prove closed; an
unproven close is retained and reported rather than sweeping another rule. Every one of these
allows, create's bootstrap allow included, is also removed when the command is ended on macOS and
Linux by `SIGTERM` or `SIGHUP`, or on Windows by Ctrl-Break; an interrupted create rolls back as it
does on Ctrl-C. Closing the console window on Windows may start that cleanup, but Windows ends the
process within seconds, so it cannot be relied on to finish: end the command with Ctrl-C or
Ctrl-Break instead, and delete a rule a closed window left behind from the VM's firewall in the
provider's console.

## Recovery and safe cleanup

Use `agw vm delete <name>` first. It closes the stable allow only when both its persisted provider
ID and its independently reconstructed full create-time shape still match, verifies the persisted
instance provider ID, deletes that exact incarnation, proves the instance absent, and only then
removes the lifetime deny. A same-ID allow whose shape changed is retained and reported, never
adopted as the expected shape. If reading or closing the allow is unavailable, instance deletion is
still attempted; the allow remains for inspection. A failed or indeterminate instance deletion keeps
the database row and deny for a retry. The boot disk is removed by the instance's explicit
auto-delete setting.

If create rollback or delete cannot prove cleanup, Agentworks prints the project, zone, resource
names, expected provider IDs, and safe next action. A create stopped while an insert's outcome was
still unknown (its operation unfinished, or no answer to the insert received) cannot treat that
resource as gone, whether it read as not found or could not be read at all, until it sees the
resource it owns: the insert may still create it. Rollback then keeps the owned deny while the
instance may still appear and prints, for each such resource, the insert's operation to watch when
one is known. Wait until that operation reports `DONE` before checking the resource: a resource that
reads as not found before then can still be created by an unanswered insert. When no operation is
known, the printed steps say the resource may still appear, and the deny is kept and its removal
escalated. Verify each provider ID before any manual name-based deletion:

```bash
gcloud compute operations describe OPERATION \
  --project PROJECT --zone ZONE   # --global for a firewall rule's operation
gcloud compute instances describe INSTANCE \
  --project PROJECT --zone ZONE --format='value(id)'
gcloud compute firewall-rules describe RULE \
  --project PROJECT --format='value(id)'
```

Only when the observed ID still equals the expected ID printed by Agentworks may you run the exact
delete command it recommends. Close an owned allow first; delete an owned instance next; remove the
owned deny only after `instances describe` reports not found and, when the instance insert's outcome
was unknown, that insert's operation reports `DONE`. With no operation known for it, keep the deny
and escalate. This ordering preserves fail-closed exposure around a possible survivor.

If the expected ID is unknown, the observed ID differs, or a same-name resource has a different
shape, treat it as a collision: inspect ownership and escalate. Do not delete it by name. Matching
shape alone never proves that Agentworks owns a resource, and changing the site's subnet or project
does not change the cleanup target because existing rows retain their canonical project, zone,
network, subnet, original allow-source prefixes, and provider IDs.
