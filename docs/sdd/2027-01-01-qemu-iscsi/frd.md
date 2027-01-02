# QEMU VMs with remote boot disks

An operator with spare compute on an Apple Silicon Mac and capacity on a storage server wants to
create development VMs without keeping another large disk image on the Mac for each VM.

1. Create fresh Debian Trixie ARM64 VMs on a selected QEMU host. Existing Lima VMs must remain
   usable without migration.
2. Run storage provisioning and compute operations on that host, including when the operator selects
   it through SSH. Use Tailscale for normal operator access and a private control channel for
   bootstrap and recovery.
3. Accept either an operator-supplied iSCSI logical unit or storage managed through TrueNAS. Keep
   storage credentials off guest disks. The operator retains supplied storage through deletion and
   rollback. Destructive initialization requires separate explicit authorization.
4. Store the whole guest filesystem remotely, including home and the configured workspace root.
   Refuse to run when disk identity cannot be verified. Prevent concurrent writers.
5. Keep guest networking independent of disk placement. Verify guest isolation and storage
   durability through reboot. Preserve at least 40 GiB of free space on the pilot host throughout
   testing.
