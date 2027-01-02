# QEMU platform architecture

The [requirements](frd.md) keep the VM as the unit of ownership. A new opt-in QEMU implementation of
the existing VM platform contract owns one remote boot disk per VM. No migration or independent disk
inventory is required. Existing sites continue to select their current platform.

## Where work runs

The CLI resolves a site, template and secret references through the existing capability interfaces.
For local placement it invokes a host worker directly. For remote placement it invokes the same
worker through the existing SSH transport. Send sensitive inputs over private standard input. The
workstation never connects to the storage portal or management API.

A supervised host process owns QEMU after the request ends. The host runs hardware-accelerated ARM64
guests and connects directly to an iSCSI target. Firmware, seed media, runtime sockets and a small
ownership record stay on the host. Stream a verified cloud image directly into newly allocated
storage. Never stage a full copy of a remote volume on local disk. Reserve space for bounded local
artifacts and fail before mutation when space is insufficient.

The host uses private QEMU monitor and guest agent sockets for lifecycle and root operations. The
guest sees a normal virtual block device. An administrator inside the guest must have no access to
host sockets, host directories or storage credentials. Treat guest output as untrusted. Use the
existing root script envelope to read host keys and bootstrap Tailscale. Never replay a script after
a lost response.

## Two storage choices

- **Prepared iSCSI.** The site maps a VM name to a prepared boot disk, expected device identity,
  initiator and authentication reference. Verify the device and exclusive access before starting.
  Accept only trusted fresh images with no prior guest identity. Reject blank or incompatible media.
  Never initialize, resize or destroy supplied media.
- **TrueNAS-managed iSCSI.** The site selects a verified API endpoint, secret reference, parent
  dataset, storage endpoint, existing portal and allowed host. The host provisions one volume,
  initiator restriction, authentication record, target, extent and mapping per allocation. Use a
  dedicated login per allocation. Leave shared services and portals under operator control.

Both paths require a storage-enforced single writer across hosts. A local lock or a list of current
sessions alone cannot prove exclusivity. Block activation until the selected storage system can
demonstrate a working fence. Keep storage authentication material out of arguments, logs, metadata
and guest images. Use a protected storage network because login authentication alone provides no
traffic confidentiality.

## Failure and recovery

Persist the original placement and an opaque allocation identifier in platform metadata. Record
intent on the host before each external mutation, then record verified resource identities. If an
operation might have succeeded, reconcile against those identities before another attempt. A name
match alone cannot authorize adoption or deletion. Use the platform's retained provisioning error to
keep a failed VM row reachable whenever cleanup is uncertain.

Start verifies ownership, placement, disk identity and the fence. Stop confirms shutdown and writer
release before reporting success. Report stopped only when the supervisor confirms that the
allocation has no running process and the writer has been released. An unreachable host or missing
evidence yields unknown state. Before every guest command, reject a placement or process identity
mismatch with a state error.

On delete, verify ownership again, remove managed resources in reverse dependency order and preserve
the record until cleanup is confirmed. A retry must tolerate resources already removed by that
allocation. External disks survive every path. Refuse to act on replacement resources.

The host keeps unresolved ownership records even if forced deletion removes the database row.
Tailnet logout is best effort and can be skipped on a stopped VM. Treat retained disks as containing
live credentials. Require the operator to revoke the old node and prepare a fresh image without old
SSH keys or other secrets before assigning supplied storage to a new VM.

## Network boundary

Use a host-enforced policy that permits required outbound bootstrap and Tailscale traffic and denies
guest access to private services, including host forwarders, storage and management, over both IP
families. Exercise recovery with guest networking unavailable. Fully disconnected networking is a
useful negative control. It cannot support normal Tailscale operation.
