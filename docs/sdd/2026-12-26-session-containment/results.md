# Session containment experiment results

Status: completed 2026-12-27. The operator dispatched the experiment on seed `2d338b3` and
authorized publishing these results in Agention thread #837. This is cooperative lifecycle evidence,
not a production implementation or hostile-workload security claim.

The full paired measurements remain in the tester's local `session-containment-spike-20261226/live`
evidence directory. This branch contains the completed record and sanitized fixture/driver source
only. The copied controller drivers depend on omitted local `record.py`, `stage2.py` and experiment
state. They are archival source for review, not a turnkey test runner. Names of local evidence below
are provenance references, not repository links. Historical preflight failures are preserved after
the final results; the independent closeout supersedes their temporary snapshot-retention
statements.

The transient **system service passed all nine cases**. The transient system scope passed five and
failed four. The scope kept original processes alive after startup failure, normal last-pane exit,
unexpected owner loss and unexpected tmux server loss. A separate exact unit stop removed the scope
survivors. The original sibling remained usable in all 18 formal cases.

Use the transient service as the candidate for the next design step. It provided verified cleanup
after owner exit using the guest system manager and a foreground owner that understood readiness and
the last pane. The tested scope would need an additional trusted guest mechanism to detect owner
exit and stop descendants independently.

## Apparatus and execution

- Operator dispatch through the tester lead. Tester identity
  `agw-test-codex/session-containment-spike`. Seed `2d338b340914c1b424b699a66143d575b417f8dc`,
  required CLI baseline `a35e3ad7e5f604a2b3c34225402031dc2f6c3595`, identical CLI tree
  `88c25480b202f63d55bc413cd88b4a27baca50fd`.
- Source-built CLI 0.21.0 using uv 0.14.0 and CPython 3.15.3. Wheel SHA256
  `53d5b1901a4229c9e706057f7a7bf0f85265b0d1621a4e7fa5208a8ca61a2eb8`. Verified all 607 package paths
  to source, 611 wheel RECORD entries and 617 installed RECORD entries. Installed proof
  (`evidence/verify-install-3153.json`, retained local evidence)
- Linux aarch64 controller, remote Lima 2.3.0 on msm4. Disposable `sc-d3b19909`, final boot
  `174cccea-6ef3-4928-8821-9307fd8fcab1`, one CPU, 1 GiB RAM, 10 GiB disk and zero swap. Debian 13.8
  Trixie, kernel 6.12.122+deb13-arm64, systemd 257.13-1~deb13u1, cgroup v2, tmux 3.5a and Python
  3.13.5. Guest facts (`evidence/limited-prerequisites-retry-4.json`, retained local evidence)
- The actual platform catalogue covered all six registered names. This experiment selected Linux to
  remote Lima. The other workstation and platform combinations are documented in the preflight
  matrix. CLI catalogue (`evidence/actual-platform-catalogue-limited-retry-4.json`, retained local
  evidence) Workstation matrix (`STAGE1.md#platform-matrix`, retained local evidence)
- Both candidates used a trusted executable tree, identical fixture and working directory, separate
  units, the same disposable UID 1001 and GID 1002, and a five-second stop timeout verified while
  active. A 12-second delayed child exercised forced stop. Scope used an independent synchronous
  guest launcher with setpriv before workload code. Service used Type=exec and Restart=no. Outside
  observers sampled independently at about three samples per second. Active scope threshold
  (`evidence/scope-timeout-smoke91.json`, retained local evidence)
- The safe profile envelope used cooperative SQLite use locks, exact inode and file inventory
  checks, and supervised closure of our CLI processes. Foreign same-UID descriptor visibility
  remained unverified. This is a qualification of the testing apparatus.
- Controller rollback clock began 2026-12-26 23:34:22.952 UTC. The matrix ran 2026-12-27 after guest
  verification at 00:12:21.845 UTC, preceded by scope calibration and two corrected smoke pairs.
  Final cleanup ended at 00:56:15.456 UTC, before the 01:04:22.952 cleanup reserve and 01:34:22.952
  hard deadline.

## Formal case matrix

Each row used fresh same-UID A/B runs. Event times use the guest monotonic clock. The disconnect
column records the guest ACK barrier before the local client was closed. The lost-reply column
records guest barrier release after the fresh lookup. An early empty sample records the first
observed removal/emptiness and absence of the named roles. Final stopped verdicts also require the
complete tracked-identity check and a fresh unchanged B reply through the required window. Survival
verdicts refer to the original identities. Cleanup commands after failed observations are retained
separately in the row evidence.

| Candidate | Case       | Run A and unit             | Event time | Owner outcome                 | A population     | Surviving A roles                                    | B identity/reply            | Duration                  | Verdict and evidence                                                   |
| --------- | ---------- | -------------------------- | ---------- | ----------------------------- | ---------------- | ---------------------------------------------------- | --------------------------- | ------------------------- | ---------------------------------------------------------------------- |
| service   | startup    | `sc-d3b19909-v01a.service` | 897.246s   | owner 42                      | 7 to 0 (removed) | none                                                 | same PID 11665, fresh reply | first empty sample +0.63s | Pass (`evidence/sc-d3b19909-v01-result.json`, retained local evidence) |
| service   | disconnect | `sc-d3b19909-v02a.service` | 994.878s   | original PID 13341 alive      | 7 to 7           | detached, first, helper, owner, reader, second, tmux | same PID 13044, fresh reply | checked at +36.24s        | Pass (`evidence/sc-d3b19909-v02-result.json`, retained local evidence) |
| service   | helper     | `sc-d3b19909-v03a.service` | 1123.328s  | original PID 15273 alive      | 7 to 6           | detached, first, owner, reader, second, tmux         | same PID 14977, fresh reply | checked at +16.58s        | Pass (`evidence/sc-d3b19909-v03-result.json`, retained local evidence) |
| service   | last pane  | `sc-d3b19909-v04a.service` | 1239.505s  | owner 0                       | 7 to 0 (removed) | none                                                 | same PID 16685, fresh reply | first empty sample +0.63s | Pass (`evidence/sc-d3b19909-v04-result.json`, retained local evidence) |
| service   | explicit   | `sc-d3b19909-v05a.service` | 1343.116s  | original owner gone           | 8 to 0 (removed) | none                                                 | same PID 18316, fresh reply | first empty sample +0.56s | Pass (`evidence/sc-d3b19909-v05-result.json`, retained local evidence) |
| service   | grace      | `sc-d3b19909-v06a.service` | 1446.079s  | original owner gone           | 7 to 0 (removed) | none                                                 | same PID 19738, fresh reply | first empty sample +5.12s | Pass (`evidence/sc-d3b19909-v06-result.json`, retained local evidence) |
| service   | owner      | `sc-d3b19909-v07a.service` | 1556.858s  | manager exit code 2, status 9 | 7 to 0 (removed) | none                                                 | same PID 21153, fresh reply | first empty sample +0.40s | Pass (`evidence/sc-d3b19909-v07-result.json`, retained local evidence) |
| service   | terminal   | `sc-d3b19909-v08a.service` | 1667.918s  | owner 70                      | 7 to 0 (removed) | none                                                 | same PID 22687, fresh reply | first empty sample +2.56s | Pass (`evidence/sc-d3b19909-v08-result.json`, retained local evidence) |
| service   | lost-reply | `sc-d3b19909-v09a.service` | 1773.092s  | original PID 24511 alive      | 7 to 7           | detached, first, helper, owner, reader, second, tmux | same PID 24224, fresh reply | checked at +18.60s        | Pass (`evidence/sc-d3b19909-v09-result.json`, retained local evidence) |
| scope     | startup    | `sc-d3b19909-s01a.scope`   | 1879.309s  | owner 42, launcher 42         | 7 to 4           | detached, helper, second, tmux                       | same PID 26008, fresh reply | survived +16.36s          | Fail (`evidence/sc-d3b19909-s01-result.json`, retained local evidence) |
| scope     | disconnect | `sc-d3b19909-s02a.scope`   | 1974.578s  | original PID 27656 alive      | 7 to 7           | detached, first, helper, owner, reader, second, tmux | same PID 27359, fresh reply | checked at +36.45s        | Pass (`evidence/sc-d3b19909-s02-result.json`, retained local evidence) |
| scope     | helper     | `sc-d3b19909-s03a.scope`   | 2100.472s  | original PID 29570 alive      | 7 to 6           | detached, first, owner, reader, second, tmux         | same PID 29291, fresh reply | checked at +16.37s        | Pass (`evidence/sc-d3b19909-s03-result.json`, retained local evidence) |
| scope     | last pane  | `sc-d3b19909-s04a.scope`   | 2215.209s  | owner 0, launcher 0           | 7 to 2           | detached, helper                                     | same PID 30980, fresh reply | survived +16.40s          | Fail (`evidence/sc-d3b19909-s04-result.json`, retained local evidence) |
| scope     | explicit   | `sc-d3b19909-s05a.scope`   | 2321.105s  | owner gone, launcher -15      | 7 to 0 (removed) | none                                                 | same PID 32622, fresh reply | first empty sample +0.57s | Pass (`evidence/sc-d3b19909-s05-result.json`, retained local evidence) |
| scope     | grace      | `sc-d3b19909-s06a.scope`   | 2423.354s  | owner gone, launcher -15      | 7 to 0 (removed) | none                                                 | same PID 34036, fresh reply | first empty sample +5.10s | Pass (`evidence/sc-d3b19909-s06-result.json`, retained local evidence) |
| scope     | owner      | `sc-d3b19909-s07a.scope`   | 2534.908s  | owner gone, launcher -9       | 7 to 6           | detached, first, helper, reader, second, tmux        | same PID 35459, fresh reply | survived +16.31s          | Fail (`evidence/sc-d3b19909-s07-result.json`, retained local evidence) |
| scope     | terminal   | `sc-d3b19909-s08a.scope`   | 2649.166s  | owner 70, launcher 70         | 7 to 2           | detached, helper                                     | same PID 37030, fresh reply | survived +16.36s          | Fail (`evidence/sc-d3b19909-s08-result.json`, retained local evidence) |
| scope     | lost-reply | `sc-d3b19909-s09a.scope`   | 2757.039s  | original PID 38885 alive      | 7 to 7           | detached, first, helper, owner, reader, second, tmux | same PID 38591, fresh reply | checked at +18.61s        | Pass (`evidence/sc-d3b19909-s09-result.json`, retained local evidence) |

## Observations behind the recommendation

- On startup, service reader and owner exited 42, readiness never appeared, and the sampled
  invocation's ExecMainStatus was 42. The group was removed. Scope reader, owner and synchronous
  launcher also returned 42 with no readiness, but original tmux, second pane, detached child and
  helper remained in the scope through the observation window.
- Through a real `agw vm shell` PTY, both candidates reattached to the original private socket. The
  verified guest boot, fresh reader response, normal tmux detach binding and successful guest shell
  exit are captured in the transcript receipts. Both remained usable after the launch client ended.
  Service PTY (`evidence/sc-d3b19909-v02-pty-attach.json`, retained local evidence) Scope PTY
  (`evidence/sc-d3b19909-s02-pty-attach.json`, retained local evidence)
- Targeting only the optional helper left both workloads usable in both candidates. The original
  helper was gone and no replacement was observed. During the pane test, the second pane and
  detached child both answered after the first pane quit. Service then cleaned up on the last pane's
  ordinary exit. Scope's owner and launcher returned 0, but its helper and detached child remained.
- Exact explicit stop succeeded in both candidates. The service ordinary stop completed in 0.345
  seconds. In the grace cases the delayed child recorded SIGTERM and the manager logged SIGKILL for
  the exact child. The service stop completed in 5.104 seconds for PID 20032 and the scope stop in
  5.094 seconds for PID 34330. Both ended with empty/removed groups, all tracked identities absent
  and B unchanged.
- Both offline tests proved the original arming channel had no surviving recorded process identity
  before the exact signal went to A. After service owner PID 21434 got SIGKILL, the first
  empty/removed sample with all named roles gone was at +0.399 seconds. The manager recorded code 2,
  status 9, and 11 tracked identities were absent at the decision point. Killing only service tmux
  PID 22971 gave owner status 70 and the first empty/removed sample at +2.563 seconds. Ten tracked
  identities were absent at the decision point. Scope owner PID 35742 died with launcher wait status
  −9, but original tmux, both pane wrappers, reader, detached child and helper still populated the
  scope. Scope tmux-server loss gave owner and launcher status 70, with detached child and helper
  still present. Fresh exact unit stops cleared the survivors of both scope failures.
- In both lost-reply cases, the independent sampler first saw a populated original group before the
  acknowledgment barrier. The requesting CLI exited by signal and its captured SSH child was gone,
  with no ACK in the requesting transcript. A fresh CLI looked up the original run before barrier
  release and a later fresh CLI stopped that exact unit. Each run had one reservation and one
  observed invocation. No start was retried. The scope launcher was still waiting during the
  post-disconnect observation and returned only on explicit stop. The service and scope stop checks
  found all 19 and 12 tracked identities absent, respectively.

A replacement controller used persisted VM selection, the preallocated run ID, and guest-side
unit/boot/process evidence. It needed no original CLI process, controller live stream, or controller
watcher. In the prototype the guest records live in `/run`, so they do not establish reconciliation
across guest reboot. At server cutover the server can retain and coordinate the same durable run
selection and invoke the same typed lookup/stop operations. The VM still needs to own local
termination and evidence during a partition. The experiment exercised guest-only lifecycle mechanics
over the real transport. It did not implement an Agentworks session lookup contract or establish
security against an untrusted workload sharing the Linux UID.

The smallest unmet scope requirement is autonomous teardown on owner exit. A scope design would need
an independent guest watcher or equivalent lifetime authority, with its own availability,
installation and failure behavior assessed. Retest any proposed watcher against startup status 42,
ordinary last-pane exit and both offline loss cases before choosing it.

## Cleanup

- Guest teardown exited zero at 00:56:13 UTC and verified the scoped account, units/cgroups, sockets
  and staging paths were absent. Guest teardown (`evidence/guest-teardown-retry-4.json`, retained
  local evidence)
- Stock `agw vm delete` exited zero. The CLI list was empty, the native Lima witness returned zero
  rows, and the tailnet had no matching peer. Delete (`evidence/vm-delete-retry-4.json`, retained
  local evidence) CLI list (`evidence/cli-after-delete-retry-4.json`, retained local evidence)
  Network (`evidence/tailnet-after-delete-retry-4.json`, retained local evidence)
- Original controller profile inode 934602 and tracked file/path metadata exactly matched baseline
  after release. Original SSH and workspace inventory digests matched. The release verified 902
  supervised CLI commands waited and streams closed. Profile release
  (`evidence/profile-release-retry-4.json`, retained local evidence) Controller inventory
  (`evidence/access-boundary-final-retry-4.json`, retained local evidence)
- Tester cleanup recorded no issues. Cleanup status (`evidence/cleanup-status.json`, retained local
  evidence) Root subsequently verified exact controller/Mac originals and provider/network cleanup.
  The verified rollback snapshot and ended SDK/runtime/cache were then removed; every indexed
  evidence file remains unchanged.

## Reproduction material

Actual [workload](spike-reproducer/fixture-next/workload.py),
[guest supervisor](spike-reproducer/fixture-smoke91/guest.py),
[setup](spike-reproducer/fixture-next/setup.sh),
[teardown](spike-reproducer/fixture-next/teardown.sh), [case driver](spike-reproducer/cases.py),
[PTY capture](spike-reproducer/connection.py) and
[scope calibration/validation driver](spike-reproducer/fixture-validation-smoke91.py). The fixed
apparatus has immutable hashes (`evidence/apparatus-20261227T001829Z.sha256`, retained local
evidence). For each matrix row, adjacent numbered receipts contain the exact CLI/guest argv, timing,
process status and compressed closed streams. The case's `export` receipt refers to its guest
sampler timeline, role records, launcher outcome and stimulus evidence. Relevant journal receipts
are adjacent. Private controller inventories, the rollback archive, credentials and unrelated
tailnet details are excluded from the export index.

## Limited preflight blocked before profile activation

At 2026-12-26 23:34:22 UTC, the exact repository snapshot command saved a mode-0600 archive in the
controller's ordinary snapshot directory. The next operation, acquiring the private experiment
profile lease, exited 1 before any rename. Its diagnostic was:

```text
PermissionError: [Errno 1] Operation not permitted: '/proc/645614/fd'
```

The failing same-UID process descriptor inspection was in the experiment's quiescence guard. The
command ran outside the filesystem sandbox. It did not reach the SQLite use lock, the stock CLI
catalogue or creation. No `create-attempted` marker or active profile lease was written.

Frozen cleanup matched the original controller profile inode 934602 and the preflight profile, SSH
and workspace metadata digests. The strict native Lima postcheck returned
`No instance matching sc-d3b19909 found.` and the scoped Tailscale postcheck returned zero matching
peers. No guest, fixture account, system unit, socket or model operation was created. All 18 rows
remain untested. No candidate recommendation is supported.

The snapshot is retained for lead verification. Its SHA256 is
`43c23261322eb85521f2b406260b0539147cb6a2a3e82e9097fd0aaf9c87099e`. The source freeze is
apparatus-20261226T232714Z.sha256 (`evidence/apparatus-20261226T232714Z.sha256`, retained local
evidence). The relevant command receipts are snapshot (`evidence/state-save.json`, retained local
evidence), lease (`evidence/profile-acquire.json`, retained local evidence), final controller
inventories (`evidence/access-boundary-final.json`, retained local evidence), native Lima postcheck
(`evidence/limited-blocked-provider-after.json`, retained local evidence) and Tailscale postcheck
(`evidence/limited-blocked-network-after.json`, retained local evidence).

## Second limited preflight blocked before profile activation

The retry reused the retained snapshot and the 23:34:22 UTC experiment clock. The installed SDK's
exclusive sidecar lock opened successfully. The follow-up inventory check detected the lock's
temporary filesystem side effect and stopped before renaming the profile or dispatching creation.

```text
RuntimeError: Original profile changed while arranging exclusive use
```

The independent post-attempt controller inventory isolated the persistent change to the original
directory mtime, from 1795141797000000000 to 1798328559428919170 ns. All four original files
retained their bytes, inode, mode and mtime. Original profile inode was 934602. SSH and workspace
inventories matched. The automatic retry inventory command errored because its leading-hyphen
receipt suffix was passed without the equals sign. The independent inventory used the accepted form.

The lead then authorized restoring only the demonstrated directory mtime. Before acting, the helper
checked all stable persistent metadata and hashes again. It restored mtime 1795141797000000000 ns on
inode 934602 and confirmed the entire profile inventory matched baseline. No original file content
was changed.

Owned scratch experiments reproduced a 512-byte SQLite use-lock journal under the default SDK
transaction and verified that its rollback after directory rename left the journal in escrow. A
connection-local memory journal with the same SQLite exclusive transaction blocked an independent
stock SDK shared caller while held. A second stock shared caller succeeded after release, with both
scratch profile directories retaining their exact persistent metadata and file hashes. Other
same-UID processes' FDs were outside the verified coverage.

No controller profile was swapped and no guest or fixture was created. The subsequent candidate
cases remain untested.

Receipts retry lease (`evidence/profile-acquire-limited-retry-2.json`, retained local evidence),
independent controller inventory (`evidence/limited-retry2-controller-witness.json`, retained local
evidence), original directory mtime restoration
(`evidence/limited-retry2-original-dir-mtime-restored.json`, retained local evidence), stock lock
rename scratch experiment (`evidence/profile-lock-stock-rename-scratch.json`, retained local
evidence) and memory lock scratch experiment (`evidence/profile-lock-memory-scratch-no-reopen.json`,
retained local evidence).

## Third limited preflight provisioned and cleaned up one guest

At 23:56:58 UTC, the fresh leased profile had zero VM rows and an unset system slug. The actual
Agentworks catalogue listed aws-ec2, azure-vm, gcp-gce, lima, proxmox and wsl2 with disabled
platforms included. The selected VM site used the pinned msm4 Remote Lima host. Stock
`agw vm create` exited zero and reported the guest ready.

Independent native Lima observed `sc-d3b19909` running with one CPU, 1,073,741,824 B RAM and
10,737,418,240 B disk. Native boot and the ordinary `agw vm exec` path both observed
`8c77db4a-dc50-4bf3-80d4-51247fc9bb5f`. Agentworks observed Tailscale address `100.105.57.124`.
Guest output identified `sc-d3b19909`, Debian 13.8 Trixie and Linux `6.12.122+deb13-arm64`.

The read-only prerequisite command then failed before it reached the cgroup/systemd/tmux/Python
assertions.

```text
cat: /proc/1/comm: Operation not permitted
```

The normal AGW bootstrap output confirmed that it enabled `hidepid=1`. The preflight incorrectly
attempted even the PID 1 read directly under the unprivileged administrator. That is an apparatus
limitation. There are no service or scope outcome measurements. The corrective preflight would keep
the ordinary CLI boot witness, then use the ordinary, authorized guest-administrator sudo path for
the read-only PID 1 check after verifying the boot. No experiment file upload, test account, system
unit, probe or case was attempted.

Normal stock `agw vm delete sc-d3b19909 --yes` exited zero. The subsequent CLI list was empty,
native Lima had no matching VM, and the scoped Tailscale status had no matching peer. The
cooperative lease restored original controller profile inode 934602 and all captured profile, SSH
and workspace digests. Nineteen supervised CLI commands had completed with closed streams. The
qualification on non-observable foreign same-UID descriptors remains.

Receipts platform catalogue (`evidence/actual-platform-catalogue-limited-retry-3.json`, retained
local evidence), stock provision (`evidence/vm-create-limited-retry-3.json`, retained local
evidence), native sizing (`evidence/limited-retry3-provider-during-create.json`, retained local
evidence), native boot (`evidence/provider-boot-limited-retry-3.json`, retained local evidence),
guest prerequisite (`evidence/guest-observed-prerequisites-limited-retry-3.json`, retained local
evidence), stock delete (`evidence/vm-delete-retry-3.json`, retained local evidence), final
controller profile (`evidence/access-boundary-final-retry-3.json`, retained local evidence) and
post-delete network (`evidence/tailnet-after-delete-retry-3.json`, retained local evidence).

## Fourth limited preflight and bounded fixture validation

The replacement guest passed all nine prerequisite checks at 00:12:21 UTC on 2026-12-27. It reused
the original lease/snapshot clock and the fresh disposable name `sc-d3b19909` after the first
instance and its node were independently absent. The second guest had boot ID
`174cccea-6ef3-4928-8821-9307fd8fcab1`, node `nBpjWvGz1x11CNTRL`, Tailscale IPv4 `100.65.213.95`,
native 1 CPU, 1 GiB RAM, 10 GiB disk, swap zero, Debian 13.8 Trixie, kernel `6.12.122+deb13-arm64`,
systemd `257.13-1~deb13u1`, cgroup v2, tmux 3.5a and Python 3.13.5. Native Lima and ordinary CLI
boot/hostname pairs matched before the guest administrator read PID 1 using guarded `sudo -n`. The
system manager reported `running`.

The first two explicit-stop smoke pairs were blocked before either candidate unit started. Their
outside launchers independently recorded
`UnboundLocalError: cannot access local variable 'launch' where it is not associated with a value`
in the test fixture. Both pairs cleaned up their outside samplers and launchers. The first scope
timeout witness was taken while the scope was inactive and is excluded. Both issues were corrected
in owned fixture code. Agentworks source remained unchanged.

The corrected scope probe measured the running exact scope under one snapshot with
`ActiveState=active`, `TimeoutStopUSec=5s`, `KillMode=control-group`, and Invocation ID
`38250851fb604d969f9689ddbbf58e2d`. Its post-probe state was inactive with empty ControlGroup. Both
corrected explicit-stop smoke pairs passed. For each candidate, the original A cgroup was empty or
removed, all eight tracked A identities were absent, and the original B identities answered a fresh
challenge. Each pair reported no cleanup errors. The lead-authorized conditional 18-case matrix
followed on this same guest.

Receipts guest prerequisites (`evidence/limited-prerequisites-retry-4.json`, retained local
evidence), initial smoke evidence (`evidence/fixture-validation-smoke.json`, retained local
evidence), service launcher journal (`evidence/sc-d3b19909-v90-010-b-journal.json`, retained local
evidence), scope launcher journal (`evidence/sc-d3b19909-s90-010-b-journal.json`, retained local
evidence), matched scope timeout (`evidence/scope-timeout-smoke91.json`, retained local evidence),
corrected smoke evidence (`evidence/fixture-validation-smoke91.json`, retained local evidence) and
actual frozen fixture and driver manifest (`evidence/apparatus-20261227T001829Z.sha256`, retained
local evidence).

## Independent lead closeout

Root reopened all 3,008 indexed files (6,957,973 bytes), all 974 actual capture receipts and paired
stream hashes/gzip CRCs, and the 18 formal results. Actual ephemeral provisioning-key and Base64
scans were clear. The original indexed producer report/proof remain preserved; this final copy
supersedes its historical snapshot-retention wording.

Independent controller witness at 01:03:29 UTC confirmed original profile inode 934602 and exact
profile/SSH/workspace inventories, own retired fixture database zero VM rows, and no exact recorded
peer. Independent Mac witness at 01:04:31 UTC confirmed original33-profile/SSH9 digest, exact
sc-d3b19909 Lima entry/directory/process absence and actual nBpjWvGz1x11CNTRL/name projection empty.
No original database was opened as SQLite.

At 01:23:33 UTC Root removed the exact verified rollback snapshot, ended
SDK/Python/tools/cache/source trees and retired empty fixture profile. All 3,008 indexed evidence
files were rehashed unchanged; 354,217,984 bytes were recovered. Original controller profile/SSH
identity and all Windows970 retained material were untouched. No live test environment remains.

- Root results acceptance (`ROOT-RESULTS-ACCEPTANCE.json`, retained local evidence)
- Independent controller witness (`evidence/ROOT-INDEPENDENT-CONTROLLER-CLEANUP.json`, retained
  local evidence)
- Independent Mac/native witness (`evidence/ROOT-INDEPENDENT-MAC-LIMA-CLEANUP.json`, retained local
  evidence)
- Runtime and snapshot cleanup (`ROOT-RUNTIME-CLEANUP-END.json`, retained local evidence)
- Exact reproduction-file hashes (`REPRODUCTION-SHA256.txt`, retained local evidence)

The frozen invocation scripts describe the historical deleted fixture and disallow replay against
its retired identities. Reproduction requires a fresh authorized guest/run identity, exact baseline
SDK installation and new measured clock as in the brief. The sanitized fixture source is included
under `spike-reproducer/`; all measured command/stream evidence remains local. No production code
edit, PR or merge was made for this experiment.

-- agw-test-codex (integration tester lead)
