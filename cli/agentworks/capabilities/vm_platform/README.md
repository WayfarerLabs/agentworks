# VM Platforms

> The detailed companion to the capability overview in [`../README.md`](../README.md), focused on
> the `vm-platform` kind. This guide covers the available platforms, the contract each
> implementation must honor, and the lifecycle, security, and resource-management patterns behind
> the shared interface.

## What Is a VM Platform?

A VM platform is a backend that provisions and manages virtual machines (VMs) for Agentworks. It
abstracts the underlying infrastructure, allowing operators to create and manage VMs on different
environments without changing the way they interact with Agentworks. The platform handles the
creation, starting, stopping, and deletion of VMs, as well as providing its own channel for running
core's root scripts on the VMs without Tailscale. On the full-control cloud platforms it also owns
the VM's network exposure, locking it down by default and opening access only in a controlled,
scoped way; on operator-managed hosts the existing perimeter stays authoritative and the platform
does not touch it (see Security Posture below).

### Relationship to VM Sites

VM platforms represent general capabilities. VM sites, declared as YAML manifests, bind a platform
to a specific configuration. The exact configuration surface depends on the platform, but generally
includes location, credentials, and other platform-specific settings.

## Available Platforms

Six platforms ship today. This list can change, so `agw resource explain vm-platform` is the
definitive set on any given install (it reads no config, so it answers even on a host that cannot
load one), and `agw resource explain vm-platform/<name>` is the definitive config for one.

- **`lima`** (built in) runs fast local VMs on the operator's machine (commonly macOS, but any host
  Lima supports). It can also connect to a remote Linux host over SSH and drive `limactl` there,
  creating and managing Lima VMs on infrastructure the operator administers.
- **`wsl2`** (built in) leverages the Windows Subsystem for Linux 2 to run Agentworks VMs on Windows
  hosts. It is a local platform that does not require external infrastructure and is available only
  on Windows hosts with WSL2 installed.
- **`proxmox`** (via the `proxmox` system plugin) runs VMs on a Proxmox hypervisor, a popular
  open-source virtualization platform. It is suitable for operators who want agent VMs on Proxmox
  infrastructure they administer.
- **`azure-vm`** (via the `azure` system plugin) runs VMs on the Azure Virtual Machines service,
  placing the workload on managed cloud infrastructure in an operator-selected subscription,
  resource group, and region.
- **`aws-ec2`** (via the `aws` system plugin) runs VMs on Amazon EC2 in an operator-selected region
  and optional subnet.
- **`gcp-gce`** (via the `gcp` system plugin) runs VMs on Google Compute Engine in an
  operator-selected project, zone, and optional subnet.

Per the Agentworks model, the choice of platform largely disappears once a VM is up and running. New
VMs run core's concrete current release (Debian Trixie) and are accessible via SSH over Tailscale.

## Security Posture

On the full-control cloud platforms (`azure-vm`, `aws-ec2`, and `gcp-gce`), Agentworks provisions
not just the VM but its whole network exposure surface, and it locks that surface down by default.
The baseline is no standing inbound access at all: a freshly provisioned cloud VM has nothing open
to the internet. When Agentworks genuinely needs to reach the VM (to bring it up, or to open a shell
for the operator), it opens a narrowly scoped hole for the workstation's detected public IPv4
address (as a `/32`) plus any configured `operator.ssh_allow_cidrs`. The hole exists only for that
operation and closes as soon as the work is done; this scoped, ephemeral behavior is the
cloud-platform default.

On platforms where the host is not Agentworks' to control (`proxmox` and remote Lima on
operator-administered hosts, or a local `lima` / `wsl2` VM on the operator's machine), the existing
perimeter stays authoritative and Agentworks does not touch it. The mechanism behind both cases is
described below.

## VM Platform Obligations

A vm-platform stands up a machine and hands Agentworks an administrative foothold on it. It:

- **MUST** provision exactly `ProvisionRequest.debian_release`, using platform-owned, release-keyed
  values. A missing mapping **MUST** fail clearly before mutation, without fallback or substitution.
  Core independently inspects the live VM during provisioning and records the release only when it
  matches.
- **MUST NOT** gate existing-VM operations on the current creation release or image catalog.
- **MUST** create the configured admin with passwordless `sudo`, SSH-key access, and no password.
- **MUST** deliver a VM that passes the VM contract (`agentworks.vms.contract`), which core checks
  over SSH before provisioning counts as complete: the requested Debian release, systemd as init,
  the admin's passwordless `sudo`, OpenSSH reachable at the returned tailnet address with the
  admin's key authorized, `python3` with its standard library (every request core sends runs it),
  and the tools `install`, `flock`, `setsid` and `tar`. `PROVISIONING_PACKAGES` (`cloud_init.py`)
  lists what a Debian image may lack, `openssh-server` and `python3` among them; the tools ship in
  every Debian base system.
- **MUST** implement `run_as_root`, core's channel for its own root scripts, which works without the
  VM's Tailscale state or identity, and declare `recovery_needs_guest_sshd` (below).
- A native interactive shell is optional: a platform offers one by overriding `native_shell`. A
  platform without one **SHOULD** declare `native_shell_unavailable_hint` with usable
  provider-console guidance.
- **MUST** complete the Tailscale join before returning from `create()`.
- **MUST** honor requested CPU, memory, and disk, rounding up to an available shape if needed. A
  backend that cannot set a per-VM shape **MUST** warn instead
  ([#369](https://github.com/WayfarerLabs/agentworks/issues/369)).
- **MUST** implement create, start, stop, delete, and status. Start, stop, and delete **MUST** be
  idempotent.
- Before mutation, create **MUST** fail clearly if its planned backend name or identifier already
  exists, or choose a collision-free one. Later operations **MUST** use the persisted backend
  identity.
- A platform **SHOULD** surface provider authorization failures clearly. Where a failure could leave
  unsafe exposure or leaked resources, it **SHOULD** use additional provider mechanisms to validate
  the resulting state.
- Stop **MUST** preserve filesystem and configuration state; platforms **SHOULD** release costly
  stopped resources where practical.
- A failed or interrupted create **MUST** attempt cleanup. Unconfirmed cleanup **MUST** retain the
  identifiers needed for deletion and report recovery guidance.
- Delete **MUST NOT** succeed until the backend VM is confirmed gone; failure **MUST** retain the
  Agentworks row for retry.
- Every VM-specific backend resource **that the platform manages** **MUST** belong to exactly one
  VM. That VM's delete and create rollback **MUST** attempt to remove the resource.
- **MUST NOT** mutate another VM, site, or shared operator infrastructure.
- A platform that manages public ingress **MUST NOT** configure standing inbound exposure. Any
  public ingress it opens **MUST** be narrowly scoped to an active Agentworks operation and it
  **MUST** attempt removal on every exit path. An unconfirmed removal **MUST** identify the
  remaining rule or known scope and provide a recovery action.
- **MUST NOT** alter operator-managed perimeter controls.
- **MUST NOT** share host paths by default or log or persist resolved secrets.

VM platforms do not create agent users, workspaces, groups, or sessions or manage their secrets.
Core owns those resources through platform-agnostic mechanisms.

## Technical Overview

Everything above this line is for operators. Everything below it is for engineers implementing or
extending a VM platform: the platform surface each backend implements, how an op gets its
dependencies, the exposure and credential machinery on the cloud platforms, the provisioning
timeline, and implementation pitfalls. If you are selecting or configuring a platform rather than
writing one, you can stop here.

Six platforms ship today and are the working references throughout this guide: `lima` (`lima.py`)
and `wsl2` (`wsl2.py`) as core built-ins, plus `proxmox`, `azure-vm`, `aws-ec2`, and `gcp-gce`,
which ship in opt-in system plugins (`agentworks/plugins/proxmox/platform.py`, with its REST client
in `api.py`; `agentworks/plugins/azure/platform.py`, with its network mechanics in `network.py`; and
`agentworks/plugins/aws/platform.py`, likewise split from its `network.py`; and
`agentworks/plugins/gcp/platform.py`, with request ownership and firewall mechanics in its sibling
modules). The rules below apply to a plugin-shipped platform exactly as to a core one; each plugin
re-seats its class into `VM_PLATFORM_REGISTRY` at import, so authoring a platform is the same either
way. When a rule below has a concrete example, it names the platform and file that demonstrates it.

### Technical Definition of a VM Platform

A VM platform is the code capable of running VMs on a specific VM provider. Each subclasses
`VMPlatform` (`base.py`), registers in `VM_PLATFORM_REGISTRY` (`__init__.py`), and publishes as a
read-only `vm-platform` capability resource. Operators never invoke a platform directly: a
declarable `vm-site` binds a platform to a config blob (one tagged `spec.platform` table whose
`name` key selects the platform), and all invocation goes through site resolution
(`agentworks.vms.sites`). ADR 0016 records the capability/declarable split; ADR 0019 records the
orchestration layer that now drives the lifecycle (below).

### Host Control and Platform Obligations

Platform patterns depend on who controls the machine and its surrounding network. The exposure model
below (baseline deny, ephemeral scoped allows) is a category-1 obligation, not a universal one;
replicating it in another category would cross the platform's ownership boundary.

1. **Full-control cloud platforms** (`azure-vm`, `aws-ec2`, and `gcp-gce` today). Agentworks
   provisions the host AND its network exposure surface (Azure: public IP, NSG, VNet, NIC; EC2:
   public IP, security group, ENI, launched into an existing subnet), so it owns the security
   posture end to end. The locked-down-by-default exposure model below applies in full, as do the
   rollback obligations for the remotely billed resources a failed create must not leak.
2. **Externally administered hosts** (`proxmox`; Lima via a site's `ssh` placement). The hypervisor
   belongs to the operator's infrastructure. Agentworks does not control host or network security
   there and must not try to: no firewall management, no exposure toggling. The operator's own
   perimeter is authoritative (Proxmox VMs get `ipconfig0: ip=dhcp` on the operator's bridge and the
   platform touches nothing else network-side). Agentworks' obligations shrink to the artifacts it
   created (the cloned VM, the Lima instance) and their cleanup. Do not cargo-cult the cloud
   exposure machinery onto a platform in this category; it would be overreach.
3. **Local platforms** (local Lima, `wsl2`). The host is the operator's own machine and exposure is
   inherently host-local (Lima forwards guest SSH to a local port, `localPort: 0` in
   `LIMA_TEMPLATE`; WSL2 traffic rides `wsl.exe` into a NAT'd virtual network). There is nothing to
   arm or lift, which is why `close_provisioning_access` correctly stays at its default here and the
   clouds' private route machinery has no counterpart.

### The Platform Surface

The authoritative contract is `base.py`. An implementation supplies the ops, overrides only the
hooks its backend needs, and fills in the class-level contract methods consumed by the site decoder
and DB migration.

**Ops** (the mutation surface). Every op except `display_backend_name` takes the op-start
`RunContext` after `vm` (see the next section for what that is and how to read from it):

- `create(request, ctx) -> ProvisionResult` is deliberately **not** `@idempotent_op`: it runs a
  pre-flight collision check, then either raises `StateError` (all six bundled platforms) or, for a
  soft-name backend, selects a different collision-free backend name and records that identifier in
  `platform_metadata`. A re-run must never target or replace an existing VM. Proxmox currently
  treats a failed collision query as absence
  ([#719](https://github.com/WayfarerLabs/agentworks/issues/719)). A create that cannot confirm
  rollback raises `RetainedProvisioningError` with addressable platform metadata; core persists that
  metadata and retains the provisional row so `vm delete` can finish cleanup. EC2, Proxmox, Lima and
  WSL2 implement this retained-cleanup handoff; Azure and GCE are tracked in
  [#718](https://github.com/WayfarerLabs/agentworks/issues/718).
- `start(vm, ctx)`, `stop(vm, ctx)`, `delete(vm, ctx)` are flagged `@idempotent_op` and must land in
  the same place run twice as run once. The marker is inherited through the MRO, so an override does
  not restate the decorator. `reinit` re-applies everything and failed commands are retried, so the
  guarantee has to be real: `start`/`stop` on Lima and Proxmox and `stop` on WSL2 check `status()`
  first and short-circuit, because the backend verb is not reliably a no-op on an already-in-state
  instance; WSL2's `start` needs no guard because running a command boots a stopped distro and is a
  plain exec on a running one; Azure and EC2 rely on idempotent provider verbs, while GCE uses live
  state guards; `delete` treats provider-confirmed absence as success. EC2 can confirm this only for
  an account-bound row; an ambiguous legacy `NotFound` retains the row. A delete that cannot remove
  the backend VM must raise because core drops the row only on success (#329). Azure confirms VM
  absence, GCE confirms instance absence before removing its lifetime deny, and EC2 verifies account
  and ownership before terminating, waiting, and deleting its security group. Proxmox first confirms
  the guest at the VMID carries the name its create gave it, since a freed VMID is reissued, and
  counts it gone when `/cluster/nextid` says nothing holds the VMID or another guest holds it, and
  Lima relies on `limactl delete --force`, which fails unless the instance is gone or was never
  there. WSL2 counts the distro gone only when `wsl --list` does not name it and either
  `wsl --unregister` or the listing exited 0, or the listing reports that no distro is installed at
  all; a listing that fails shows nothing.
- `status(vm, ctx) -> VMStatus` is a read-only query.
- `display_backend_name(vm) -> str` is pure display and takes no `ctx`.
- `run_as_root(vm, ctx, script, deadline) -> RawRun` **MUST** run `/bin/bash -s` as root through the
  platform's own channel, independent of the VM's Tailscale state, with `script` on its stdin and
  nowhere else, **MUST** run it once, and **MUST** return both streams without a status. The
  `deadline` starts at dispatch and bounds the script alone, so callers size it for their script.
  What a channel does before dispatch (opening a route, reading an address, confirming the guest,
  waiting for the VM to answer) **MUST** have bounds of its own: each cloud provider call a bound on
  the wall clock (`wall_bound.py`, since the SDKs' own timeouts bound only silence), each Proxmox
  request its socket timeout, and a wait for the VM about two minutes. A channel that waits for the
  VM to answer before it dispatches anything (the clouds' public SSH and Proxmox's guest agent)
  **MUST** raise `root_script.ChannelUnreachable` when that wait runs out, since nothing was
  dispatched: callers then stop instead of retrying, and do not try a logout they could not deliver.
  Any other channel failure raises another `AgentworksError`, which core treats as an unknown
  outcome and never dispatches again. Its docstring in `base.py` is the full contract. The clouds
  inherit theirs from `public_ssh.PublicAddressPlatform`, supplying how to read the live public
  address, the console hint for a VM without one, and their route (below).
- `read_host_keys(vm, ctx)` has a default over `run_as_root`; the clouds' base reads under an
  Unverified provisioning file and refuses a VM that already has a record.
- `native_shell(vm, ctx) -> int` is optional: the default offers no shell, and a platform offers one
  by overriding it to run an interactive login shell on the operator's terminal through its own
  channel and return the exit status. Core checks for the override on the class before the operation
  boundary (`base.require_native_shell`), so `vm shell --platform` on a platform without one is
  refused with `FeatureUnavailable` before any credential resolves, its hint the platform's
  `native_shell_unavailable_hint`. Core owns the terminal guard around the call. Lima runs
  `limactl shell` (through the placement host's `ssh -t` for an `ssh` placement), WSL2 runs
  `wsl.exe` as the admin, the clouds' base runs an interactive SSH to the public address inside its
  route, and Proxmox offers none.
- `recovery_needs_guest_sshd` **MUST** be declared (no default): `True` when the root channel goes
  through the guest's sshd, as the clouds' public SSH and Lima's do. A broken sshd then leaves no
  root script a way in, and `vm recover`'s failure hint points the operator at one that does not use
  it (a provider's serial console) or at recreation. Proxmox's guest agent and WSL2's `wsl.exe` do
  not need it, so their root scripts can repair sshd.

Vm-platform is the contract that third-party VM platforms implement, as the bundled ones do. Its
complete contract is version 2, and the six bundled implementations change atomically with the
descriptor. Exact registration conformance rejects an inconsistent version or missing abstract
implementation as a curation error. Returning unsupported or implementing a no-op still violates the
contract and must be caught by review and provider tests; registration does not attempt to infer
method semantics or ask a platform to interpret Debian's current release.

**The clouds' route.** `public_ssh.PublicAddressPlatform`, the clouds' shared base, opens its own
route around every `run_as_root`, `read_host_keys` and `native_shell` call and closes it before the
call returns, so no firewall allow outlives one call; `SIGTERM`, `SIGHUP` and, on Windows,
`SIGBREAK` (Ctrl-Break) unwind like Ctrl-C while the route may be open, so they close it too. Once
the route has closed, the base also calls `close_provisioning_access` (below). Each cloud supplies
it privately, as an abstract member of that base: `_transient_route(vm, ctx)`, a context manager
that opens this call's own SSH allow scoped to the operator's egress prefixes (widened by
`ctx.config.operator.ssh_allow_cidrs`) and removes exactly it in a `finally`, under
`interrupts_deferred`, so an interrupt that lands during the removal waits for it; every cloud
bounds that wait, warning that the rule may remain when the provider has not answered in time. The
route's removal and the close of the provisioning access that always follows it are separate held
steps, each sharing one bound of 300 s across its calls, so an interrupt that lands during the
removal can wait for both: at most 600 s on GCP and EC2, and 660 s on Azure, where a poke's accepted
create that had not finished is let settle for up to 60 s before its removal. When the VM never
answers, `PublicSSH.wait_until_answering` warns `public_ssh.PROBE_FAILURE_HINT`, the
`ssh_allow_cidrs` advice, unless the address refused the last probe's connection: the allow let it
through, and the `ChannelUnreachable` it raises names a restart for an SSH server that is not
running. Azure also heals a missing public IP and converges the NSG onto the baseline-deny model on
enter; concurrent operations on one VM each own an independent rule, so they never cross-remove. EC2
needs no public-IP heal (a running instance receives an address automatically), but its rule model
forces a divergence: an EC2 ingress rule's identity is its `(protocol, port, cidr)` tuple, not a
name, so two concurrent routes from one operator egress share ONE rule rather than owning
independent ones. The poke is therefore idempotent (tolerate `InvalidPermission.Duplicate`) and the
per-op remove tolerant (tolerate `InvalidPermission.NotFound`, or a success that lists the rule
under `UnknownIpPermissions`), failing CLOSED (the deny baseline), never open; see
`plugins/aws/network.py`. GCE uses a distinct UUID-suffixed firewall rule and provider ID for each
route, so concurrent routes close independently. The route's calls read the credential from `ctx`,
so a credentials-configured site authenticates as itself with no ambient fallback.

**Lifecycle hooks** have sensible defaults. All are entered by callers that gate first, so on entry
the VM is running or was just started:

- `vm_active(vm, *, config=None) -> context manager` (default `nullcontext()`). WSL2 returns a
  keepalive that holds the distro against Windows' idle-shutdown for the span of a command, with
  Win32 Job-Object orphan-proofing for a hard-killed `agw`. No `ctx`: every hold that exists is
  local and makes no backend call. A cloud hold that did would take `ctx` as the ops do. WSL2 create
  reads the Windows user's `.wslconfig` and warns once if either configured or default idle timer is
  below 60000ms (60s): `[general] instanceIdleTimeout` defaults to 15000ms, while
  `[wsl2] vmIdleTimeout` defaults to 60000ms. A distro value of `-1` or a negative VM value disables
  that timer. Unreadable or malformed configuration gives an uncertainty warning and provisioning
  continues. This advisory neither changes settings nor proves what WSL has loaded; support varies
  by WSL and Windows version. See
  [Microsoft's configuration reference](https://learn.microsoft.com/en-us/windows/wsl/wsl-config#wslconfig).
- `close_provisioning_access(vm, ctx) -> None` (default no-op). Phase A calls it once, from a
  `finally` around its span, so it runs whether the VM contract passed, Phase A failed (the row is
  marked FAILED) or the operator interrupted it (the row stays incomplete). The clouds' base calls
  it again each time a route closes, so an allow a failed close left is removed by the next
  `vm recover`, `vm rekey`, delete's logout or `vm shell --platform`; a close with nothing left to
  remove must therefore be a silent no-op. Both callers go through
  `close_provisioning_access_or_warn`, which holds Ctrl-C and the terminations until the close
  returns and then raises the interrupt, so one that lands mid-close cannot leave the allow open. A
  create that fails before it returns rolls back its own ingress inside the platform's rollback
  window and never reaches this hook. Azure deletes the ephemeral bootstrap SSH allow rule here,
  leaving the VM with zero inbound exposure behind its permanent deny-all-inbound baseline (the
  public IP itself stays attached for the VM's whole lifetime); EC2 revokes exactly the bootstrap
  allow's tuples (recorded in platform_metadata at create) to the same end, so a concurrent native
  route's distinct allow survives; GCE removes its provider-ID-owned stable allow and retains its
  priority-1 all-ingress deny. The asymmetry with the per-call route is intentional: the bootstrap
  ingress opens inside `create()` (cloud-init needs inbound SSH from the operator), and neither that
  nor this closing point is context-manager-shaped. The hook must not assume the VM is reachable or
  complete, and callers treat it as best effort: a failure warns with what the hook raised, so an
  error should name the rule it left, and the warning adds the command that finishes the close; an
  error or interrupt already propagating keeps going. The ordinary-command gate refuses a VM Phase A
  did not complete, `vm shell --platform` included, so debugging such a VM goes through the
  platform's serial console (not firewall-gated); `vm delete`'s logout opens its own per-operation
  allow.

The closing hook and the route take `ctx` because opening or closing the firewall route (an Azure
NSG rule, an EC2 security-group rule) is a backend call; Phase A (`phase_a.bootstrap`) passes the
closing hook the create's own scoped context, whose secrets are already resolved before Phase A
begins, so even the interrupt path never resolves a secret for the first time.

Callers must pass the context their composition root already built for the platform's ops
(`gated_vm_boundary` and `_live_vm_boundary` in `agentworks.vms.manager.boundary` both hand one out;
the activation gate builds its own from the gate's scoped reader), never a freshly constructed empty
one. `vm shell --platform` is the case that makes this load-bearing: on a running VM the gate's
happy path is a pure Tailscale reachability probe, so nothing has touched the platform with a
context before a cloud's route opens. A platform must never depend on an earlier op in the same
process having warmed a credential cache.

**Gates** (cheap, offline, distinct from preflight):

- `unsupported_reason()` is a class-level, zero-arg classmethod run at every registry build. It
  answers "could any config of this platform ever work on this host," and is the **platform node's
  own** readiness in the fold. WSL2 is the only platform that overrides it (`"Windows only"` off
  Windows). Lima deliberately does not: an ssh-placed site runs `limactl` on the placement host and
  needs only the local `ssh` client.
- `not_ready(config) -> Readiness` (inherited from `Capability`, default ready) is a
  **non-constructing classmethod**: "is a site with THIS config ready," host-introspection only, no
  network or secrets, no instance built. A local Lima site with no `limactl` and an ssh-placed site
  with no `ssh` are not-ready. WSL2 reports a site with no `wsl` on PATH not-ready even on Windows.
  The fold calls it off the graph-carried impl to fold into the vm-site's verdict.

**Class-level contract**. `contract_version`, `config_model`, `name`, and `description` are all
REQUIRED and none is defaulted, because a default would let an unmigrated implementation inherit a
claim it never made; registration refuses an implementation missing any of them as a curation bug.
`contract_version` must match exactly the version the vm-platform descriptor declares supported, so
the descriptor and every bundled implementation must change atomically.

- `config_model` declares what the platform's config IS (the keys a site writes beside `name` inside
  `spec.platform`), as an `AgwModel` carrying the platform's own name as a `Literal` tag plus one
  field per accepted key. The core validates against it (closed-world) and extracts the references
  its `SecretRef` / `ResourceRef` markers imply (total, never raising); no platform code runs for
  either. Proxmox marks its `token_secret` field; the marker is what later lets the op read that
  secret (below).
- `legacy_platform_metadata(cls, row, legacy) -> dict[str, str]` maps pre-migration DB rows into the
  `platform_metadata` shape, consumed only by the one-shot DB migration.

**Inputs and outputs** are uniform under vm-platform contract version 2. Every `create` receives the
same `ProvisionRequest`, including the concrete core-selected `debian_release`, a required resolved
Tailscale auth key, and a required value-free bootstrap-progress sink. The platform resolves the
release through its local artifact map before backend mutation. A missing code-owned mapping names
the out-of-date Agentworks build; a missing operator-owned mapping names the exact vm-site field.
Neither has a fallback. A successful `ProvisionResult` carries the required `tailnet_address` and
`platform_metadata`, and no transport. Core treats the result as a runtime conformance boundary:
after persisting the metadata, Phase A validates the address again before recording it, reaches the
VM over SSH there, and observes the live release as the VM contract's first check, persisting only
that observation. This is not a security sandbox for in-process plugin code. The metadata is written
verbatim to `vms.platform_metadata` and read back only by the owning platform (Lima stores
`instance_name`, WSL2 `distro_name`, Azure `resource_id`, Proxmox `vmid` + `node`, EC2
`instance_id` + `security_group_id` + `region` + `backend_name` + `account_id` as its
provider-identity subset, and never the public IP, which it reads live).

Before the create boundary resolves secrets, the pending VM node calls
`validate_create_release(release)` with that same concrete core selection. The hook is pure and
offline. Its default is a no-op for code-owned catalogs; a platform with an operator-owned catalog
overrides it so a missing create entry fails before authenticated `runup`. `create()` resolves the
mapping again before mutation. This timing does not make the current artifact a load-time config
requirement, so a legacy site can still load for operations on existing VMs.

Beside it, and as part of contract version 2, the pending node calls
`validate_create_hostname(hostname)` with the hostname core composed for the VM (`{slug}-{name}`, or
the bare name): lowercase letters, digits and hyphens, since core refuses a VM name holding an
underscore. It is pure and offline too, and its default accepts every hostname; a platform whose
backend would change some hostnames refuses them here with a `ValidationError`, before any secret
resolves or the VM's row exists. WSL2 refuses a hostname with consecutive hyphens, which a system
slug can carry and its init would collapse.

An operator-owned artifact is also untrusted until the live guest proves what it contains. Core
applies the same release check regardless of who owns the artifact map. A mismatch leaves the
backend identity addressable for explicit deletion. Do not add a configuration bypass for this
check.

Add a platform-specific **input** by adding a field to `ProvisionRequest`, not by changing the
protocol. But note the opposite pattern is also right: purely internal translation stays inside the
platform. Azure's VM-size selection (mapping the request's `cpus`/`memory_gib`/`disk_gib` onto a
concrete SKU, with a site-level `vm_sizes` override, per ADR 0018) lives entirely in
`plugins/azure/platform.py` and adds nothing to `ProvisionRequest`.

### How an Op Gets Its Dependencies

This is the part the orchestration-layer refactor (ADR 0019) changed most, and the part a platform
author most needs to get right.

**A platform instance never holds a value source of its own.** Construction binds only
`(owner_name, config)`. There is no resolver parameter, no bound secret reader, no client bridge
(all retired by ADR 0019). Everything a stage needs arrives through the `RunContext` handed to it.

`RunContext` (`../base.py`) is a frozen dataclass, rebuilt fresh per stage (never mutated, never
`replace()`'d). It carries `config` and `operation_scope` as plain fields, and grants power through
accessor methods rather than bare fields so a future permission model can gate them without changing
signatures: `admin_access()` / `agent_access()` return that user's `VMAccess`, and `secret(name)`
returns a resolved secret value. `ctx.secret(name)` raises a typed `ConfigError` if the context was
assembled without a resolve pass, and it is scoped: an op can read only the names its config model
marked.

What differs between stages is timing, not shape. `preflight` gets the command-start slice (existing
targets only, no resolved secrets, which is what makes it structurally dependency-blind); `runup`
and the ops get the op-start slice (current targets, resolved secrets). Central secret-resolvability
prediction happens above the platform AND above the `vm-site` node that holds it, in the operation's
preflight sweep (`orchestration.readiness.preflight_all`), which is why neither
`VMPlatform.preflight`/`runup` nor the node touches secret machinery. Whether a declared secret can
be attempted depends on the run (the active source chain and exact interaction policy), not on the
platform that named it. One visible consequence, and it is the intended one: `agw doctor` invokes
the node's preflight per row without a sweep, so a site whose credential is only obtainable by
prompting reads ok in the VM sites group, and resolvability is reported once, on that secret's own
row in the Secrets group.

**The pattern for a backend client:** memoize the _derived client_, never the raw secret. Proxmox's
`_api(ctx)` reads `ctx.secret(token_secret)` on first need; `_build_api` applies the line-oriented
consumer guard before `ProxmoxAPI` can construct a header, then `_api` caches only that client
(`self._api_cached`). GCE follows the same rule: its cache retains the derived credential and typed
Compute clients, never the service-account JSON.

### Credentials on a Cloud Platform: The Reference Shape

Azure is the worked example, and a new cloud platform should copy it rather than invent a variant.
The `aws-ec2` and `gcp-gce` platforms are copies of it. AWS's `access-key` arm is the AWS analogue
named below, with `access_key_id` as the plain identifier and `access_key_secret` naming the secret
that holds the secret access key (plus an optional `assume_role_arn`). Read it alongside GCE's
`service-account` arm, whose one secret is the complete service-account JSON document exactly as
downloaded, including its ordinary formatting and terminal line ending. Secret resolution preserves
that opaque text; platforms must not trim, compact, split, or re-encode it. A platform whose own
credential syntax is line-oriented must instead apply the shared consumer guard immediately after
delivery and before constructing its client or authentication header. Four rules, in
`plugins/azure/platform.py`:

**1. Authentication is a REQUIRED tagged union, one arm per mechanism.** The site's platform block
carries an `auth` table whose `mode` selects the arm:

```yaml
spec:
  platform:
    name: azure-vm
    subscription_id: "..."
    auth:
      mode: service-principal
      tenant_id: "..." # plain config: an identifier, not a secret
      client_id: "..." # plain config
      secret: azure-client-secret # the NAME of a secret, and the default
```

```yaml
spec:
  platform:
    name: azure-vm
    subscription_id: "..."
    auth: { mode: ambient } # the host's own credential chain, said out loud
```

Four deliberate choices. The field is REQUIRED with no omission alias, because the previous shape
(an optional credential table) expressed the choice by ABSENCE, and no document could tell "I
deliberately borrow the host's identity" from "nobody configured this yet"; neither could a
reviewer, `doctor`, or the dependency graph. The tag is a string `Literal` rather than a boolean,
because each mode carries its own fields and further mechanisms (azure managed identity, an AWS
profile or web identity) are new arms rather than another shape change. The identifiers are plain
config because they are identifiers, not credentials. And the field is `secret` and holds a NAME,
not `client_secret` holding a value, so nothing invites an operator to paste a live credential into
a plaintext file; the value resolves through the framework secret system like proxmox's
`token_secret`.

A union rather than an `auth_mode` enum beside nullable blocks, and the reason is mechanical:
pydantic emits a discriminated union directly as `oneOf` with a `discriminator` mapping and a
`const` per arm, so the loader and the emitted schema agree by construction. The enum alternative
needs a cross-field validator, and pydantic does not derive a validator's body into the schema it
emits, so the emitted schema would accept mixed-arm configs the loader rejects. The limit is that
derivation and not JSON Schema, which states such a constraint fine; it just has to be declared
rather than written as code. Under `manifests/emit.py`'s contract a schema may be more permissive
than the loader, so that is not unsound; what it forfeits is the DIAGNOSTIC, since a `tenant_id`
written under `mode: ambient` would draw no editor complaint and fail only at load.

Proxmox is deliberately NOT in this shape: it has one authentication mechanism, so it keeps its
required token fields with no mode selector. Add a union when there are two mechanisms to choose
between, not before.

**2. Mark the field, and let the core do both halves.** Extraction is total and non-throwing, so it
emits the edge whenever it can derive the secret NAME (even if the table's other fields are
malformed) and omits it only when the name itself is underivable. Validation is where every shape
error surfaces, including unknown keys inside the table. Marking the field is what puts the secret
in the site node's `secret_refs`, which is what gets it into the boundary resolve and therefore
delivered to `ctx.secret`, and the marker's `default_template` is where the well-known default name
lives.

**3. An explicit credential never falls back.** `_get_credential(ctx)` forks on the declared arm,
not on runtime luck: a `service-principal` site builds exactly that credential and a failure is
fatal; an `ambient` site gets the ambient chain (`DefaultAzureCredential` plus the browser
fallback). Falling back from a configured identity to an ambient one would run the operator's
command as somebody else, which is worse than failing. Cache the credential per instance: its
identity is fixed by the bound config, so one build and one probe serve every op.

**4. Probe once at build, and let runup pay for it.** Both credential paths make one live token
request when built, but they answer a failed probe differently, and the difference is the point. On
the SERVICE-PRINCIPAL path the probe is purely diagnostic: there is no fallback to choose, so a
failure becomes a typed error naming the site and the secret at the point of construction, rather
than a raw SDK exception from whichever call happened to be first. On the AMBIENT path the probe is
the fallback DECISION: a failure means nothing in the chain can authenticate, so it answers with an
unprobed interactive-browser credential and raises nothing. The platform's `runup` is where the
credential arm's error lands on the provisioning timeline, ahead of `create`, so a wrong credential
aborts `vm create` with nothing realized.

Two placement rules go with it. Client construction stays OUTSIDE the `try` that wraps SDK calls in
the platform error type: a typed credential failure is already the answer, and re-wrapping it strips
the hint (worse, a `status()` that degrades to UNKNOWN on any exception would swallow it entirely).
But keep the credential's own construction INSIDE the try that produces that typed error, alongside
its probe: SDKs validate constructor arguments eagerly, and a resolved secret that comes back empty
is reachable in a way config validation cannot catch.

Read `AzureAuth`, `_build_service_principal_credential`, and `_get_credential` together: that trio
is the whole pattern. On EC2 the analogous trio is `AwsAuth`, `_build_access_key_session`, and
`_get_session`; two things differ deliberately, both because the SDKs differ. First, `_get_session`
does NOT probe at build (boto3 sessions are inert), so runup makes the STS identity call after
secret resolution. That identity is the mandatory account binding for later destructive operations:
rejection, permission denial, transport failure, and an invalid response are all fatal before
create. Only an indeterminate optional subnet read warns. `status` still distinguishes structured
credential or authorization rejection from an unreachable endpoint, re-raising the former typed
rather than degrading it to UNKNOWN, so a misconfigured site never reads as UNKNOWN in `vm describe`
(the exact #303 hole). Second, an `assume_role_arn` builds AUTO-REFRESHING credentials (botocore's
`AssumeRoleCredentialFetcher` + `DeferredRefreshableCredentials`) rather than a one-shot assume, so
a long op cannot fail with `ExpiredToken` from a frozen cache. See `test_platform_runup.py` and
`test_aws_ec2_ops.py` (directly under `cli/tests/`) for the halves.

### Exposure on a Cloud Platform: Baseline Deny, Ephemeral Scoped Allows

This is the category-1 obligation from the host-control categories above: a full-control cloud
platform owns the exposure surface, so it owns keeping it shut. An externally administered or local
platform has no business here and does none of it.

Azure, EC2, and GCE share the firewall model, but not the address lifetime or provider rule shape.
Azure keeps a persistent public IP for the VM's whole lifetime. GCE keeps one lifetime ephemeral
external access config, although the address may change across power transitions. EC2 receives an
auto-assigned public IP while running, releases it on stop, and receives a different one on start,
so Agentworks always reads it live. In both cases, inbound exposure is controlled by firewall rules
rather than using address attachment as an access switch. The baseline is deny-all-inbound; SSH
happens only through ephemeral rules on TCP/22 scoped to the operator's detected public IPv4 address
as a `/32`, plus any addresses or CIDR ranges in `operator.ssh_allow_cidrs`. The rules open for the
bootstrap window and each root script or native shell and close afterward. The shared
operator-egress detection and the `ssh_allow_cidrs` fold live in
`capabilities/vm_platform/ssh_exposure.py` so all three platforms use one detector and one policy;
the per-platform rule mechanics stay in each plugin's `network.py`.

Two asymmetries are worth calling out. Azure must install an explicit `deny-all-inbound` rule (an
NSG carries permissive defaults, and the deny has to outrank any allow), so its baseline is a rule
it writes. GCE's shared VPC may also carry permissive default rules, so the instance tag receives a
priority-1 all-ingress deny and priority-0 scoped SSH allows. GCE requires classic rules to evaluate
before global/regional network firewall policies and rejects applicable priority-0 conflicts;
organization/folder terminal policies remain an operator-owned prerequisite. An EC2 security group
is the opposite: a group with no ingress rules already denies all inbound, so EC2's baseline is the
group's NATURAL empty state, with nothing to install. That is why `plugins/aws/network.py`'s
`create_security_group` authorizes no ingress at all. The close hooks use exactly the bootstrap
allow's recorded prefixes, not a blanket or a recomputed scope that could drift if the operator's
egress or `ssh_allow_cidrs` changed. EC2 revokes only those tuples. GCE reconstructs the complete
fixed-name allow from the persisted canonical prefixes, network, tag, and contract fields, then
requires both its persisted provider ID and that independent full shape before a name-based delete;
a same-ID rule whose shape changed is retained and reported. In both platforms a concurrent
`vm shell --platform` route's distinct allow survives (nothing serializes commands per VM). The
other EC2-native divergence (tuple-identity rules, so concurrent same-egress routes share one rule
and the poke/remove are idempotent/tolerant and fail closed) is covered under the clouds' route
above and in `network.py`.

### Resources on a Cloud Platform: Per-VM Resources and Shared State

Every platform-managed, VM-specific resource **MUST** belong to exactly one VM. That VM's delete and
create rollback **MUST** attempt its removal. If removal is unconfirmed, the platform **MUST**
report the resource or known scope that may remain and a recovery action. The shipped platforms
apply this per-VM model: Azure gives each VM its own NIC, public IP, NSG, OS disk, and even its own
VNet (`{name}-vnet`, its own `10.0.0.0/16`), and its delete and rollback sweeps target that set; EC2
gives each VM its own security group, instance, and ENI; GCE gives each VM one auto-deleted boot
disk, one stable deny, and scoped allow rules while reusing the operator's network/subnet. Exclusive
per-VM ownership bounds each cleanup attempt: it does not target resources managed for another VM or
owned by the operator.

Shared infrastructure gets the opposite treatment: assume it, do not manage it. The resource group a
VNet lives in, the VPC and subnet an instance launches into, and the GCE project network/subnet are
the operator's to provision, and the platform only READS them. Azure requires a `resource_group` in
config and its `runup` checks that the group EXISTS, failing with a hint to create it rather than
creating it silently; EC2 takes an optional `subnet_id` (falling back to the account's default
subnet) and existence-checks it the same way, deriving the VPC from it. GCE resolves and persists
canonical network identity but never creates or deletes it. None creates or deletes shared
infrastructure, because deleting one VM must never risk something another VM, or the operator, still
depends on.

If a platform genuinely must manage a shared resource itself (none of the shipped ones do; a future
backend might), two rules keep it safe:

1. **Agentworks owns it outright, and it is marked as such.** It carries the same `owner=agentworks`
   tag (or the backend's equivalent) that the per-VM resources carry, so it is unambiguously
   Agentworks-created and a future `doctor` sweep can find it. Never half-adopt a resource the
   operator also manages.
2. **It is re-ensured idempotently on every create, never created-once-and-remembered.** Every
   `vm create` runs the same get-or-create step, so a fresh account, a manually deleted shared
   resource, or a half-provisioned environment all converge on the next create. It is the same
   convergence shape Azure already runs for the NSG baseline on each transient route, just hoisted
   to a shared resource. Do NOT tear such a resource down on a single VM delete (another VM likely
   needs it); shared-resource teardown is an explicit operator action, not part of the per-VM
   lifecycle.

### The Provisioning Timeline: Create-Time Bootstrap vs Initialization

Standing up a VM splits into two stages with different owners and, crucially, different re-run
behavior. (These are a provisioning-timeline concept, orthogonal to the capability lifecycle stages
and the operator-facing command banners that the rest of the codebase calls "phases.")

- **Create-time bootstrap** is owned completely by `create()`, plus whatever the backend runs at
  creation time to get the VM reachable over Tailscale. The shared payload is `bootstrap_script.py`
  (admin user, packages, SSH key, swap, hostname, the Apple-vz SVE grub mask, Tailscale). Lima
  instance YAML, Azure `custom_data`, EC2 `UserData`, and GCE `Instance.metadata` retain
  credential-free forms of that payload; WSL2 and Proxmox run the same key-free script through
  `run_as_root`. Lima runs its provisioners and GCE its `startup-script` on every boot, so both
  carry the payload inside `run_once_script`, which checks a durable success marker before any
  mutation and sets it only after the payload succeeds: a later boot changes nothing in the guest.
  GCE's wrapper is rejected when its exact UTF-8 value exceeds 256 KiB. After the payload installs
  Tailscale, `create()` joins through its own `run_as_root` with `tailscale_join.join_tailscale`
  (the clouds through `complete_cloud_bootstrap`, which first waits for the provider's bootstrap).
  That join is the only script that carries the key. Pass `hostname=request.tailscale_hostname` for
  the Tailscale-only node name; `request.hostname` remains the OS/backend hostname. The join does
  not apply route policy: core configures subnet-route acceptance during create/reinit
  initialization and after rekey. The key travels inside the join script on the channel's stdin and
  reaches Tailscale through `--auth-key=file:/dev/stdin`, so it is in no argv on the workstation or
  the guest and absent from provider-retained configuration. `create()` then reads the address with
  `settle_tailnet_address`, which retries a failed read and, when the reads are exhausted, logs the
  node out over the same channel and raises: core never enrolled its host key, so nothing could log
  it out later. `create()` returns only after bootstrap succeeds, Tailscale joins and the address is
  read, or it raises after rolling back partial backend resources. **This stage runs once, at
  create.**
- **Phase A** (`agentworks.vms.initializer.phase_a`) receives the returned `tailnet_address`. It
  validates and records the address, makes the first contact over SSH there in Enroll mode (the only
  connections that may record the VM's host key), and runs the VM contract's base checks, release
  first; provisioning is complete only once they pass. Then it closes temporary provisioning access
  and syncs SSH config. It never receives the Tailscale key, generates a bootstrap script, or reads
  the address itself. A failure before the contract passes leaves the VM failed, and an interrupt
  leaves it incomplete; every ordinary command refuses either, and the guidance names delete.
- **Initialization** is `run_initialization` (`agentworks.vms.initializer`) plus VM hardening
  (`agentworks.vms.hardening`), run on the admin's `VMAccess` to the created VM. It is
  platform-agnostic. **It is re-runnable and is exactly what `agw vm reinit` re-runs.** The Phase A
  record-and-verify driver `bootstrap_vm` is provisioning, not this stage, and runs only at create.

The required `request.tailscale_auth_key` is a domain-owned operation input. The vm-template
declares its secret name and the VM manager resolves the value once, constructs the operation logger
with every secret the command resolved in its redaction set before platform dispatch, and passes
both the key and its value-free progress surface in the request. This is separate from
platform-config secrets delivered through `ctx.secret(name)`. The manager owns and closes the same
logger exactly once after platform bootstrap, Phase A, and initialization.

A platform-native configuration that the provider retains must never contain the resolved key, and
no generated bootstrap can: the generator takes no key. The provider-faithful test
(`cli/tests/test_create_auth_key_boundaries.py`) runs each of the six creates with its root channel
faked and inspects the retained surfaces (Lima instance YAML, Azure `OSProfile.custom_data`, EC2
`RunInstances.UserData`, GCE `Instance.metadata`), every argv, the progress sink and the errors: the
key appears in exactly one root script, the join's.

The seam between the two stages is the source of the most important gotcha below.

### What `reinit` Reaches and What It Does Not

Because create-time bootstrap is baked into the backend's create mechanism, **a change to it reaches
new VMs only.** `agw vm reinit` (`manager.reinit_vm`) re-runs initialization (`run_initialization`
-> the platform-agnostic setup and hardening) over the admin's `VMAccess`; it does not call
`platform.create()` again or re-run the backend's create-time user-data. So decide deliberately
where a fix belongs:

- **Must reach already-provisioned VMs?** Put it in initialization, as an idempotent reconciliation
  step. The models are `initializer._preserve_ssh_host_keys` and the sysctl / `hidepid` steps in
  `agentworks.vms.hardening` (ADR 0012): each is written at create and re-applied on `reinit`, the
  sysctl baseline through `Files.update` so a steady-state VM produces no change, and the host-key
  drop-in rewritten with the same content. Initialization is platform-agnostic, so weigh whether the
  fix is truly generic before putting it there.
- **Genuinely platform-specific, and new-VMs-only is acceptable?** Put it in the platform's
  create-time provisioning and remediate existing VMs out of band. The Lima `subuid` cap took this
  route on purpose (below).

A subtler instance of the same seam: `skel.py`'s shell rc content is seeded into the admin user's
home exactly once by `bootstrap_script.py` at create, but written to `/etc/skel` on every `reinit`
by `initializer._write_skel_seeds` so future `useradd -m` inherits it. Same content, two writers,
two different re-run behaviors, on purpose.

A platform-specific fix that must also reach existing VMs via `reinit` signals that the initializer
may need a platform hook. None exists today; adding the hook is preferable to placing
platform-specific logic in the shared initialization path.

### Things to Keep in Mind

#### The Backend Is Not a Blank Slate: Watch What It Injects

The single biggest surprise with a new platform is that the backend creates its own users, groups,
ID ranges, mounts, and network config before Agentworks touches the VM, and those can collide with
assumptions Agentworks makes. A platform cannot assume a clean Debian image containing only its
bootstrap changes. Initial platform development should inventory what the backend injects and check
it against what Agentworks needs (notably: agent-user creation allocates a subordinate uid/gid block
per agent).

**Worked example (Lima `subuid` exhaustion).** Lima creates a guest user matching the host username
and, in its `rootless-base` boot script, grants that user a **1 GiB** (`1073741824`) subordinate
uid/gid range for `rootless` container tooling:

```sh
# Lima's boot.Linux/20-rootless-base.sh (abridged)
grep -qw "${LIMA_CIDATA_USER}" "$f" || echo "${LIMA_CIDATA_USER}:${subuid_begin}:1073741824" >>"$f"
```

That single entry starts at `524288` and runs past `login.defs`' `SUB_UID_MAX` (`600100000`),
swallowing essentially the entire allocatable space. Agentworks creates each agent as its own Linux
user with a plain `useradd`, which auto-allocates a `65536` subordinate block; once Lima's giant
range has eaten the space, `useradd` can no longer find a free block and **agent creation fails**.
The symptom is far from the cause: a VM that provisioned fine simply stops being able to add agents
after a handful.

The fix Agentworks ships caps any oversized range back to the standard `65536` in `lima.py`'s create
provision block (see the `subuid`-cap step in `LIMA_TEMPLATE`). The general lessons, which apply to
any future platform:

- Enumerate backend-injected users and ID ranges early. `cat /etc/subuid /etc/subgid` and
  `cat /etc/passwd` on a freshly created VM with no agents yet is a five-minute check that would
  have caught this at design time.
- A working first VM does not prove the platform is correct. This bug only appears after N agents.
- Corrections to backend state must account for the backend's own re-run behavior so the fix sticks.
  Lima's `grep -qw <user>` guard means a corrected entry is not re-added on reboot; a different
  backend might overwrite the correction on every start, which changes where the fix has to live.

#### A Create-Time Step That Needs a Reboot: The Restart Sentinel

Some bootstrap steps only take effect after a reboot, and rebooting mid-provision is unreliable.
Currently only the Apple-vz SVE grub mask needs this. The convention (`vms/system_layout.py`'s
`REBOOT_SENTINEL_PATH`) is that such a step drops a sentinel file on tmpfs; the platform's
`create()` probes for it after provisioning and restarts the instance once if present (Lima does
this). The probe stays why-agnostic: the host restarts on the sentinel without needing to know which
step set it, and the sentinel clears itself on the restart. A backend step that only lands after a
reboot should reuse this convention rather than introduce a second one.

#### No Host File Sharing by Default

Agentworks VMs are self-contained. Do not mount host directories into a guest unless there is a
concrete need: it is an attack surface and a portability trap. Lima defaults to sharing the host
home; `LIMA_TEMPLATE` sets `mounts: []` explicitly to guarantee none. Hold the same line on any new
platform, and prefer an explicit "no sharing" over relying on a backend default.

#### Platform Cleanup on Failure or Interrupt Is Not the Orchestrator's Unwind

A platform's `create()` may build several backend resources before one fails. The platform cleans up
its partial work in a best-effort sweep and re-raises (Azure's `create()` wraps NIC / IP / NSG /
VNet / disk creation and calls `cleanup_vm_resources` on any exception). The same obligation covers
an operator interrupt (`KeyboardInterrupt`) across the whole create span, including any inline
readiness or bootstrap wait: warn with "Ctrl-C again to abandon" guidance, tear down what this
create made, and re-raise the ORIGINAL interrupt; a second Ctrl-C abandons the cleanup loudly,
naming the exact manual removal (Azure's `rollback_create_on_interrupt`). On Windows that second
Ctrl-C reaches Python only once a blocked native call returns, so the abandonment can lag it by
seconds. A platform that implements the retained-cleanup handoff (EC2, Proxmox, Lima and WSL2)
raises `RetainedProvisioningError` instead whenever its cleanup, after a failure or an interrupt, is
abandoned or cannot show the backend clean, so core keeps the row for `vm delete` to finish. That is
distinct from, and composes under, the orchestrator's DB-row unwind (ADR 0019's `RealizationLog` /
node `teardown`), which rolls back the persisted VM row. The platform's sweep undoes backend-side
resources created inside `create()`; the orchestrator undoes the Agentworks-side record on top of
it.

#### Quoting and Escaping in Embedded Scripts

Platforms embed shell into YAML or cloud-init, sometimes through several layers (Python `.format`,
YAML block scalar, remote shell). Two traps that have already occurred:

- `str.format` templates: any literal `{` / `}` in embedded shell (an `awk` program, a `${VAR}`)
  must be doubled to `{{` / `}}`, or `.format` will treat it as a field.
- Render and parse before trusting it: a quick `yaml.safe_load` of the rendered template in a test
  catches brace and indentation mistakes that are otherwise found only at provision time. See
  `cli/tests/vms/test_lima_template.py` for the pattern.

### Adding a New Platform

1. A new implementation subclasses `VMPlatform` and implements the ops. Every op except
   `display_backend_name` takes `ctx: RunContext`, as do `run_as_root` and `native_shell`; declared
   secrets are read via `ctx.secret(name)`, and the instance never holds a resolver or raw reader. A
   backend with a persistent client memoizes the derived client, not the secret (the Proxmox `_api`
   pattern). `create` is intentionally not `@idempotent_op`; the idempotent ops must land in-state
   themselves.
2. `config_model` declares the shape of the platform's own config block, with a `SecretRef` marker
   on each field naming a secret the implementation reads. Marking a field authorizes the op to read
   that secret later.
3. A core class is registered in `VM_PLATFORM_REGISTRY`; a separable platform is contributed by a
   `Plugin` descriptor and seated by the installed plugin index.
4. `unsupported_reason` identifies platforms that cannot run on some hosts (WSL2 off Windows), while
   the non-constructing `not_ready(config)` handles per-site tool checks (Lima with no `limactl`).
   `legacy_platform_metadata` is needed only when pre-migration rows must be mapped.
5. Only the lifecycle hooks required by the backend override their defaults, and `native_shell` only
   where the backend's own channel can give the operator a terminal. A cloud whose root channel is
   SSH to a public address subclasses `public_ssh.PublicAddressPlatform` and supplies its route.
6. An operator-owned release catalog overrides `validate_create_release(release)` with a pure
   lookup, while `create()` resolves `request.debian_release` again before mutation, completes
   Tailscale bootstrap, and returns the address at which core verifies and records the live release
   over SSH. Use `bootstrap_script.py` / `cloud_init.py` for the create-time payload instead of a
   platform-specific reinvention. Join with `tailscale_join.join_tailscale` over `run_as_root`, and
   return the address `settle_tailnet_address` reads over the same channel, inside the create's
   rollback window so an address that cannot be read rolls the backend back. Pass both
   `log=request.progress.record` (a cloud passes it to `complete_cloud_bootstrap`), so the join's
   redacted output lands in the create's operation log, which create's error names.
7. Dispatch, idempotency, and, where applicable, template-render tests belong under
   `cli/tests/vms/`; the next section lists the existing references.
8. The implementation is checked against the preceding platform-development considerations before it
   is considered complete.

### Testing

The existing tests under `cli/tests/vms/` are the templates to copy from:

- `test_platform_config_contract.py`: table-driven validation and edge extraction across all
  platforms, through the core entry points, plus a registry-name/class parity check. A good template
  for a new platform's registration test.
- `test_platform_support.py`: `unsupported_reason` (host-wide) vs. `not_ready` (per-site config) vs.
  the graph's stored `readiness_of` verdict (the fold composes the first two into the last). Uses
  the `stub_platform_support` fixture to pin platforms ready regardless of host, so dispatch-shape
  tests do not depend on local tooling.
- `test_platform_idempotency_guards.py`: patches `status` to an already-in-state value and asserts
  the backend verb is never called, proving the `@idempotent_op` contract.
- `test_platform_runup.py`: Proxmox's authenticated pre-check, distinguishing a definitive 401/403
  (fatal) from a transient error (warn and continue unverified). The template for any platform with
  a credential to verify.
- `test_create_vm_dispatch.py` and `test_create_reinit_orchestrated.py`: the `ProvisionRequest`
  shape handed to the platform, core's independent release attestation, the persisted row, and the
  orchestrated create/reinit graph including the `RealizationLog` unwind and the activation gate.
- `test_lima_create_flow.py`: create-time provisioning wiring with mocked `limactl` and transport,
  the pattern for pinning platform create steps without a real VM.
- `test_lima_template.py`: `yaml.safe_load` over a rendered template with tripwires for the baked-in
  hardening rules (`mounts: []`, subuid cap present and first).

### Cross-References

- [`../README.md`](../README.md): the capability lifecycle contract (read this first).
- `base.py`: the `VMPlatform` ABC, `ProvisionRequest`, `ProvisionResult`.
- `../base.py`: the `Capability` base and `RunContext`.
- `bootstrap_script.py`, `cloud_init.py`, `skel.py`: shared create-time payload.
- `tailscale_join.py`: the join, the address read and settle, and the clouds'
  `complete_cloud_bootstrap`, all over `run_as_root`.
- `agentworks.vms.initializer`: the two-phase init driver (`bootstrap_vm`, which runs `phase_a` for
  the address check, first contact and the VM contract; `run_initialization` for Phase B
  initialization).
- `agentworks.vms.contract`: the VM contract's base checks, which Phase A and reinit run.
- `agentworks.vms.hardening`: the hardening steps, and the model for idempotent reconciliation that
  reaches existing VMs via `reinit`.
- `agentworks.vms.sites`: how a `vm-site` binds a platform to config.
- `agentworks.vms.nodes`: the `vm-site` / live-VM nodes that hold and drive a platform instance
  under the orchestration layer.
- `public_ssh.py`: the clouds' shared base and their SSH to the public address.
- `wall_bound.py`: the wall-clock bound on each provider call a cloud makes before dispatch and in
  its held removals, which GCP also puts on every operation wait.
- `lima_host.py`: where Lima's `limactl` runs, its root channel and native shell.
- `docs/guides/idempotency.md`: the canonical table of what `vm reinit` reconciles.
- ADR 0012: VM hardening at init.
- ADR 0016: the `vm-platform` capability / `vm-site` declarable split.
- ADR 0018: Azure VM size from spec.
- ADR 0019: the orchestration layer (command plans over node graphs) that drives the lifecycle.
- ADR 0027: one SSH execution channel, with platforms keeping only a root channel.
