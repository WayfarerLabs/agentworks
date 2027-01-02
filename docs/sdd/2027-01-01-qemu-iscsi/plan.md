# Delivery plan

Use one feature branch and draft PR for the initial design review. Keep implementation gated on the
host and storage experiments below. Reassess the PR boundary after review if the implementation
needs independently testable increments. This checkpoint changes no runtime behavior.

## Feasibility

- [x] Demonstrate a full remote boot, root script execution and checksum persistence on disposable
      hardware. Record [pilot evidence and limitations](prior-art-research.md).
- [ ] Select a supported host supervisor. Prove sustained guest writes after the initiating SSH
      session closes, then verify an explicit host-local start after host reboot with the
      workstation offline.
- [ ] Document the storage protocol in a low-level design. Verify that a competing process on the
      same host or another host cannot write to the disk through any portal while the first writer
      holds it. Test loss of the storage connection and safe recovery.
- [ ] Document a host network policy. Verify Tailscale enrollment, expected outbound access and
      blocked access to private destinations over IPv4 and IPv6, including from guest root.

## Implementation and release

- [ ] Add the site models, secret bindings and host worker for local and SSH placement. Test invalid
      configurations, bounded host disk use, secret redaction and worker compatibility.
- [ ] Implement prepared disks. Verify identity changes fail closed and compare storage before and
      after failed creation and deletion to exclude unintended initialization or destruction. Test
      failed logout, forced row removal and refusal to reuse stale guest credentials.
- [ ] Implement TrueNAS provisioning, ownership records and cleanup. Inject interruption before and
      after each mutation. Verify retained rows, retry safety and protection of shared resources.
- [ ] Implement lifecycle operations, root scripts and recovery. Test both storage modes through the
      shipped CLI, including duplicate requests, verified stopped state, identity mismatches,
      unavailable hosts and interrupted bootstrap.
- [ ] Register the platform with samples and guide coverage. Run project checks and exercise
      existing Lima sites for regressions. Record live outcomes, review findings and remaining gaps
      before requesting merge review.
