# `feature/azure` low-level design

Details the Azure feature sketched in [`hla.md`](hla.md), on the CLI behavior recorded in
[`prior-art-research.md`](prior-art-research.md).

## Placement

`cli/agentworks/plugins/azure/feature.py` defines `AzureFeature`, registered under the `feature`
kind in the `azure` plugin's descriptor (`plugins/azure/__init__.py`). Name: `azure`. It implements
the user facet, described first, and the VM facet, described in [The VM facet](#the-vm-facet).

## Config

```yaml
kind: agent-template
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

`AzureUserConfig(FeatureFacetConfig)`:

- `auth`: a tagged union on `method`, required. The arms are named for the credential, as the Azure
  SDKs name them: `client-secret` and `client-certificate`. Both take `tenant` and `client_id`, and
  each its own secret name, all required. The steps below describe `client-secret`;
  [Client certificate](#client-certificate) says what differs.
- `subscription`: optional subscription ID or name to make the default.
- `require_subscriptions`: optional, `false` by default. When true, the sign-in omits
  `--allow-no-subscriptions`, so `az` refuses a principal that can see no subscription. It has
  stored the credential by then; Undo, below, applies.

Typed fields, not env names: the config validates when the declaration loads, a missing secret fails
prediction before anything runs, `agw resource explain feature/azure` documents the fields, and no
ambient `AZURE_CLIENT_ID` in a scope's env can select an identity nobody chose. The secret reaches
the feature through `invocation.secrets`, which holds only this activation's own, and is never in
any environment.

## Apply (`user_init`)

Every request runs as the user being set up with `invocation.request_environment()`, so with scope
env only. Commands whose output is parsed pass `--output=json`. Each `az` request runs in the user's
login and interactive shell, the mode the presence probe looks in, between marker lines that carry a
nonce fresh for the request on both output streams: startup output cannot pass for `az` output, the
status comes from the closing marker, and a failure quotes only the error text after the marker.
Operator-authored values are passed as `--option=value`.

1. **Probe.** `command -v az` in the user's login and interactive shell
   (`command_checks.check_required_commands`). Absent: a `StateError` whose hint says to activate
   `azure` on the VM's template and run `agw vm reinit`. A probe cannot tell a VM facet that was
   never activated from one that failed, so the hint covers both.
2. **Sign in**, with the secret as the request's standard input and stream logging off for the
   request. A principal with no subscription signs in at tenant level, unless
   `require_subscriptions` is set.

   ```sh
   az login --service-principal --username=<client> --tenant=<tenant> \
     --password=@- --allow-no-subscriptions --output=none
   ```

3. **Select the subscription** when configured: `az account set --subscription=<value>`.
4. **Verify.** `az account show --output=json` must report `user.name` equal to the client,
   `user.type` `servicePrincipal`, and the tenant. This runs after step 3 because `az account set`
   can activate a different signed-in account that holds the subscription. A mismatch is a
   `StateError` that names the account found, and the record stays incomplete. No token is
   requested: a login that exits zero has authenticated, and `az account get-access-token` would
   print a bearer token into the operation log, whose redaction set is fixed before the token exists
   (`execution/oplog.py:110-133`).
5. **Sign the previous identity out**, if the record's config names a different client. Only after
   the new login verified, so a new login that is refused leaves the earlier one working.
   `az logout` is keyed by client across tenants, so a tenant change for the same client signs
   nothing out and leaves the old tenant's entry.

6. **Emit** a hint named `azure-cli`: the Azure CLI is signed in as service principal `<client>` in
   tenant `<tenant>`, with default subscription `<name or id>` when one is set, and what that means
   for an agent (run `az` directly; do not sign in again; tell the operator when `az` reports the
   sign-in missing or expired, since the operator's reinit repeats it). Identifiers only.

**Undo.** The record keeps the config that last completed, so an attempt that fails must not leave
its own sign-in behind it. When any of steps 2 to 5 fails or is interrupted (Ctrl-C included) and
the client differs from the recorded one, the feature signs the new client out, whether or not the
sign-in is known to have stored anything, and then raises the original error. An undo that itself
fails is reported as incomplete.

The undo cannot give the earlier identity back. `az` lists one account per subscription, so a new
sign-in on the same subscription replaces the earlier client's entry, and one on another
subscription takes the default, which `az logout` does not return. So once the new sign-in may have
succeeded, a failure is also reported as incomplete, saying the earlier sign-in may no longer work
whatever a kept hint says. A sign-in that `az` refused leaves the earlier one as that attempt found
it, so nothing is said then, even when an attempt before it had displaced the earlier one. A sign-in
that was cut off (an interruption, a cancellation or a deadline) can still finish on the VM after
the undo, so that is reported too, with the remedy: complete a reinit with the new config before
changing or dropping it. Trying the new identity in a temporary `AZURE_CONFIG_DIR` first would keep
the earlier one through every failure, but it doubles each sign-in and puts the credential in a
second place to clean up.

If verification fails after `az account set` activated another account, the facet fails with that
other account active, and its previously emitted hint may be stale until the owner is repaired; the
failure message says which account is active. Any failure that leaves the recorded client signed in
is also reported as incomplete, saying the sign-in may differ from what the kept hint says, so the
note is stored with the record and not only printed.

Signing in again on every agent reinit is deliberate: a rotated secret is otherwise never picked up.
Its costs, stated in the guide: a transient Entra failure marks a working login failed for that
reinit, and without `subscription` configured, re-login resets a default subscription a session
changed by hand.

Guest output quoted in an error passes through the invocation's redactor.

## Retire (`user_retire`)

The retire invocation carries the validated prior config. If `az` is absent, report the retirement
incomplete and leave the record pending; the secret `az` stored stays on disk until `az` is back or
the agent is deleted, and the message says so. Otherwise run `az logout --username=<client>`. The
record and its emitted hint are then removed.

Neither retirement nor step 5 asks `az account list` first whether the client is signed in. Another
identity's sign-in can have replaced its entry there (above) while its secret stays in
`~/.azure/service_principal_entries.json`, which only a logout that names the client clears. That
form succeeds when there is nothing to remove, from 2.66.0 on; only a bare `az logout` fails when
nothing is signed in. `az` finds a stored credential by the exact text of its client ID, so config
keeps these IDs in lower case.

## Client certificate

The `client-certificate` arm takes `certificate` in place of `client_secret`.

```yaml
features:
  azure:
    auth:
      method: client-certificate
      tenant: 00000000-0000-0000-0000-000000000000
      client_id: 11111111-1111-1111-1111-111111111111
      certificate: azure-agent-cert
```

`certificate` names a secret whose value is a PEM holding the certificate and its unencrypted
private key.

**Why the file stays.** For a certificate login `az` persists only the path, and opens the file
again each time it builds the credential to get a token (azure-cli 2.94.1, `core/auth/identity.py`:
`build_credential`, `ServicePrincipalAuth.__init__`, `get_service_principal_credential`). A file
removed after sign-in breaks every later command once the cached token expires.

**The file.** `scope_files()` returns one secret entry at `.config/agentworks/azure/client.pem`,
mode `0600` ([`files-lld.md`](files-lld.md)). The name is fixed, since a user has one Azure
activation, so the path in the emitted env stays valid when the client changes. It is outside
`~/.azure`, which `az` owns and a user may clear or move with `AZURE_CONFIG_DIR`. The files step has
placed it before `user_init` runs.

**Sign in** replaces step 2's command, with no standard input:

```sh
az login --service-principal --username=<client> --tenant=<tenant> \
  --certificate=<home>/.config/agentworks/azure/client.pem \
  --allow-no-subscriptions --output=none
```

`--certificate` arrived in `az` 2.66.0; 2.67.0 stopped accepting a certificate through `--password`.
An older `az` refuses the unknown argument, and the failure quotes that. The guide names the
minimum.

**Emitted env**, all literals: `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and
`AZURE_CLIENT_CERTIFICATE_PATH`, the names the Azure SDKs' environment credential reads. Sessions
and shells of that user then reach the same identity through `az` and through an SDK. The
`client-secret` method emits none: a partial set selects nothing, and the full set would put the
secret in every session's environment.

**What differs in failure and change.** The files step replaces or removes the old file before the
new sign-in runs. So where the `client-secret` method leaves the old identity working when a change
fails, a failed change from one certificate to another leaves that user's `az` unable to get new
tokens until setup succeeds. A failed switch from a client secret to a certificate replaces no file
the old identity used, so that identity keeps working. When the config changed, the previous env and
hint are withheld as well ([`files-lld.md`](files-lld.md)), so core tells no new session that it is
signed in (a copy of the hint that an integration already placed is the exception in `files-lld.md`,
**Emission after a failure**). The failure is reported and recorded as any other, and when the
recorded config used a certificate it is also reported as incomplete that the earlier sign-in may
get no new tokens until setup succeeds. That covers a changed client, a switch to a client secret,
and a missing `az`. When both configs name the same certificate secret, the note says "unless the
certificate is still the one it used", since the feature cannot see whether the value changed. A
completed sign-in for the same client and tenant replaces the earlier one, so it needs no note.
Keeping the old file until the new sign-in verified would need a second lifetime for one file, which
one reinit does not justify.

**Retire** signs out as above. `az logout` reads no certificate (`logout_service_principal`), so it
does not matter that the file is already gone.

## The VM facet

```yaml
kind: vm-template
spec:
  features:
    azure: {}
```

It adds no config of its own. It runs as the VM's admin at `vm create` and at every `vm reinit`,
where the pipeline puts VM features: after core's own setup of the VM and of the admin, and before
the admin's features and any agent's setup. So one activation serves every agent, and the admin's
features and sessions. It is too late for the admin's own install commands and Git credential
checks: one of those that calls `az` needs the `az-cli` install command, and the guide says so.

**Why the VM facet.** `az` is one system package shared by every user of the VM, and only the admin
can elevate. An agent's setup could not install it, and an agent reinit should not change software
other agents are using.

**Whose `az` it is** decides everything else, and the VM holds the answer, because the applied
record holds config only and a feature has no other state there. The facet marks an install as its
own with an empty root-owned file, `/var/lib/agentworks/features/azure/az-installed`.

`vm_init`, in order:

1. Look for `az` on the standard system `PATH`, and for the marker. Not in the admin's shell, as the
   user facet does: an `az` in the admin's home or tool manager would count as the VM's, and every
   agent would then find none. An `az` for every user that only a shell startup file makes visible
   is not seen, and the feature installs its own beside it.
2. **`az` present, no marker**: something else installed it, such as the `az-cli` install command, a
   VM image or a person. Read `az version --output=json` and require 2.66.0, the oldest the feature
   supports in every method. Older is a `StateError` that gives both versions and says to update
   that install, or remove it so that the feature installs its own. Never change it.
3. **Otherwise** (`az` absent, or the marker present): write the marker, then run Microsoft's
   installer, `https://aka.ms/InstallAzureCLIDeb`, as root. It adds Microsoft's apt repository for
   the VM's distribution and installs `azure-cli`, and running it again installs a newer release
   when there is one. So one command serves both the install and the update. Then look for `az`
   again, since an installer that exits zero has not proved that there is one.

The marker goes first so that an interrupted install is still known to be the feature's, and the
next reinit finishes it: `dpkg --configure -a` runs before the installer, since `apt` refuses to
work after an interrupted run until that is done. The marker's cost is that the feature takes for
its own an `az` that a person puts in place of the one it installed, or installs by hand after its
own attempt failed. Deleting the marker hands the install back, and the guide says so.

The installer is downloaded in full over HTTPS, failing on an HTTP error or an empty answer, before
any of it runs. A pipe from `curl` to `bash` succeeds when the download fails, because an empty
script exits zero.

It is not checked against a checksum: Microsoft changes the script without notice, so a pinned one
would break installs. `apt` checks the packages it installs against Microsoft's key.

**The alternative** was core's own apt support: declare Microsoft's source and key, then install
`azure-cli`, so that no downloaded script runs as root. It would make Agentworks own what the script
decides, mainly which Debian release to use where Microsoft publishes nothing for the VM's own, as
for `trixie` in December 2026. Core's source and key steps also belong to VM initialization and only
warn when they fail, where the feature needs an error. The script is Microsoft's supported route and
the `az-cli` install command already uses it, so the feature uses it too.

**Environment.** The installer gets the proxy variables of the VM's env and of the activation's
private `env`, and nothing else from either. A root process that runs other people's code has no use
for the VM's secrets, and a scope's `PATH` or `HOME` must not decide what root runs. Core's own
package steps run without the scope's env too.

**Failure.** Every failure is an ordinary failed facet: recorded, reported, and retried by the next
`vm reinit`. It quotes the installer's last lines of output from both streams, since the installer
reports its own refusals on standard output. It claims nothing about the version that was there
before, which a package operation that stopped partway may have damaged. Nothing waits for apt's
locks: a held one fails the installer, and apt's message names it.

**`vm_retire`** does nothing. The CLI, its apt source and the marker stay, as every package
Agentworks installs does, and nothing updates the CLI until the feature is activated again. The
marker stays because it is still true, so a later activation resumes the updates.

**What changes in the user facet.** When `az` is missing, its hint says to activate `azure` on the
VM's template and run `agw vm reinit`. It checks no version: an `az` too old for a certificate
refuses the argument, and the failure quotes that.

**With the `az-cli` install command** selected as well, that command has already run, so the facet
only checks the version. The guide says to select one of them: the command installs once, and the
feature keeps its install current. It also says how to move an existing VM from the command to the
feature: stop selecting the command, remove the `azure-cli` package, and reinit.

## Secret handling

- The secret goes from the resolver to `invocation.secrets` and into one request's standard input.
  It is in no command line, no local or remote environment, and no Agentworks record or log.
- A secret beginning with `@` or `-` is safe: `--password=@-` fixes the argument, and input read
  from standard input is not expanded again (confirmed on `az` 2.92.0).
- `az` strips trailing newlines from `@-` input (confirmed on 2.92.0). A stored secret with a stray
  trailing newline therefore works, and the feature does nothing special.
- After a successful login the secret is in `~/.azure/service_principal_entries.json`, written by
  `az`, readable by that user and so by that agent's sessions. The guide states this next to the
  example.

## Interaction with `azdo`

The plugin's `azdo` Git credential provider has a mode that mints tokens from the same user's `az`
login (`plugins/azure/azdo.py:44`). Activating this feature for a user decides which identity that
mode uses. The guide says so in both places.

## Contract rule this design adds

The feature README states, for every feature: a request whose output can contain credential material
sets `log_streams=False` (precedent: `command_checks.py:39`).

## Tests

Against a stand-in `az` on the transport test double:

- The request sequence; that no request argument or env value equals the secret; that the secret is
  the sign-in request's standard input; that the sign-in request does not log streams.
- Missing `az`, failed sign-in, identity mismatch after `account set`, and an identity change (new
  login verified before the old one is signed out, also when `az` no longer lists it; a refused new
  login leaves the old one; a later failure or an interruption signs the new one out and reports the
  old one).
- The emitted hint names the identity and carries no secret.
- Retirement signs out the prior client, signs out a client `az` no longer lists, and stays pending
  when `az` is missing or the prior config no longer validates.
- The VM facet: each of the cases in its step list, that an `az` only the admin has does not count,
  that an install which is not its own gets no elevated request at all, that the marker precedes the
  installer, that no environment but the proxy variables reaches it, a failed download, a failed
  installer, an `az` still missing afterwards, and that dropping the activation and restoring it
  resumes updates.

Live, by the integration tester: the VM facet's install, a reinit that updates an older release of
its own, and an `az` it did not install; and, where an Azure test bed is authorized, service
principal sign-in with the installed CLI.
