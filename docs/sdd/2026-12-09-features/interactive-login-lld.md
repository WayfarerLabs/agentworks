# Forwarded interactive Azure login: feasibility

This is the feasibility pass the plan asks for before any implementation of an interactive arm for
`feature/azure`. It answers whether a guest user's Azure CLI can be signed in through the operator's
workstation browser, what Agentworks would have to gain for it, and which decisions are the
operator's. It ends with a recommendation and builds nothing.

Nothing here was run against a real `az` or tenant. Every statement about the Azure CLI comes from
reading its source at tag `azure-cli-2.94.1` and MSAL Python `1.39.0`, the version that tag pins.
The one experiment was Python's `webbrowser` module on Python 3.11.

## What the operator asked for

From the rulings in the FRD: "We could consider a port forwarded interactive login session, too. If
you set BROWSER for a login, that will receive the URL. You then have to forward that localhost port
and the link can be opened on the workstation."

The appeal is real. A service principal's client secret ends up in plaintext in the user's
`~/.azure`, which the security boundary in the HLA states plainly. An interactive sign-in leaves no
permanent secret on the VM and needs none in a secret backend.

## How `az login` behaves

- **`BROWSER` works as hoped.** MSAL opens the authorization URL through Python's `webbrowser`
  module, which runs the program `BROWSER` names with the full URL as its one argument and waits for
  it to exit. `az` itself prints only the authorization endpoint, so that program is the one
  reliable place to capture the URL.
- **Setting `BROWSER` also selects the flow.** With no browser available `az` silently falls back to
  the device code flow. With `BROWSER` set to anything, it takes the authorization code flow.
- **The callback port is random and cannot be set.** `az` passes no port for Microsoft Entra, so the
  guest's kernel picks one. The redirect address is always `http://localhost:<port>`.
- **The port is known before the operator acts.** MSAL binds its listener first and builds the URL
  with the real port, so the captured URL's `redirect_uri` carries it and `az` is already listening.
- **The listener binds IPv4 loopback only** (`127.0.0.1`), and the response arrives as an HTTP POST.
- **There is no timeout.** `az` waits forever for the browser. Whoever starts it must bound it and
  stop it, on the guest, since an Agentworks request deadline ends only the local wait.
- **The operator chooses the account.** `az` always asks the browser to show the account picker and
  passes no account hint. `--tenant` pins the tenant only, so the result must be verified.
- **A piped run skips the subscription picker**, which appears only when stdin and stdout are
  terminals.

So the sequence the operator described is sound, and it has one fixed order: start `az login` on the
guest, capture the URL, read the port from it, forward that same port number from the workstation,
show the URL, wait for `az` to finish, then verify.

## What it leaves on the VM

- A refresh token for the operator's own account, in plaintext in the user's
  `~/.azure/msal_token_cache.json`. The Azure CLI encrypts that cache only on Windows.
- It rolls: each use replaces it, it lasts 90 days without use by default, and it dies on password
  change or revocation.
- `az logout` and `az account clear` delete it locally. Neither path revokes it at Microsoft Entra,
  as far as the source shows.

This is a different trade from the service principal, not a strictly better one:

|                                 | Service principal          | Interactive                          |
| ------------------------------- | -------------------------- | ------------------------------------ |
| Permanent secret in a backend   | Yes                        | No                                   |
| On the VM, in plaintext         | The client secret          | A rolling refresh token              |
| Whose authority the agent holds | The principal's, as scoped | The operator's own                   |
| Survives without a human        | Indefinitely               | Until the token lapses or is revoked |

The third row matters most. An agent whose sessions can read that cache acts with the operator's
delegated permissions in that tenant, which is usually far more than a scoped principal's. The guide
would have to say so in those words.

## Device code, for comparison

`az login --use-device-code` needs no forward: it prints a URL and a code on stderr and the operator
signs in on any device within 15 minutes. It is also the flow Microsoft recommends tenants block
with Conditional Access, and a session it starts stays marked so that a later policy can invalidate
it. It would work in permissive tenants and fail in careful ones, so it cannot be the only
interactive method, and offering both doubles the surface. Recommendation: not now.

## What Agentworks lacks today

1. **A forward a program can start and stop.** `VMAccess.forward` runs `ssh -N -L` and blocks until
   the client dies. Its one caller is `agw vm port-forward`, held until Ctrl-C. It has no handle, no
   readiness signal and no stop. The sign-in needs a forward that starts after `az` is running,
   reports that it is up or failed, and ends with the login. Two details to settle in the same
   change: the forward targets the name `localhost` on the guest while MSAL listens on `127.0.0.1`
   only, and nothing in Agentworks configures the guest's sshd forwarding policy, so the default
   applies and is unverified per platform.
2. **Live output from a running request.** `run` returns only at the end. Reading the captured URL
   while `az` waits means either `stream` with a custom sink or a second request polling a file the
   `BROWSER` helper wrote.
3. **Any way for a setup operation to talk to the operator.** A facet invocation carries no prompt
   or interaction policy, and this is deliberate. Orchestration pins all prompting before work
   starts mutating anything (the walk-away point): secrets resolve once after preflight, and nothing
   asks the operator anything afterwards.
4. **A defined behavior in batches.** `agw agent reinit` with several names, `--all` or `--jobs`
   runs agents in parallel workers whose contract forbids prompting. Each agent would need its own
   sign-in.

Items 1 and 2 are ordinary engineering. Items 3 and 4 are design decisions that reach beyond this
feature.

## Three shapes

### A. Sign in inside `user_init`

The feature starts `az login`, holds the forward, prints the URL and waits, in the middle of agent
create or reinit.

- Breaks the walk-away point: the operator must stay at the terminal until some unpredictable moment
  after the VM work has begun.
- Needs the facet contract to gain an interaction handle, which every later feature author will
  reach for.
- Must refuse in batch workers, under `--yes` and under `--non-interactive`, so the same template
  works for one agent and fails for four.
- The feature today signs in on every reinit, so that a rotated secret is picked up. With a human in
  the loop that means a browser round trip on every reinit, unless the facet first checks the
  existing sign-in and skips, which is a second behavior to specify.

### B. A separate sign-in command, with setup only verifying (recommended)

The interactive arm splits the work by who can do it:

- **`user_init` never signs in.** It checks that `az account show` reports a user account in the
  configured tenant (and the configured account name, when one is set). If so the facet is complete
  and emits its hint. If not, it reports incomplete with the exact command to run. It works the same
  alone, in batches and unattended, and it never waits on a human.
- **A dedicated command does the sign-in**, for one user at a time, at the operator's terminal, when
  the operator chooses: it starts `az login` with `BROWSER` set, captures the URL, opens the scoped
  forward, prints the URL, waits with a bound, verifies the identity, and reports. The operator runs
  it after create and whenever the token lapses.
- **`user_retire` signs out**, as today.

This keeps the walk-away point intact, adds no interaction to the facet contract, and matches how
Agentworks already treats guest sign-ins that need a person: the Antigravity guide tells the
operator to sign in natively and says provisioning does not wait for interactive consent.

What it needs that does not exist:

- The scoped forward (item 1) and live capture (item 2).
- A home for the command. A feature cannot contribute a CLI command today. The narrow option is one
  core command that runs a named feature's operator action for an owner, with the feature declaring
  the action; the plugin-specific option is a command the Azure plugin owns. This is the open design
  question.
- The record must be honest about expiry: a facet that verified a sign-in at reinit can be wrong an
  hour later. The hint already tells the agent to go to the operator when `az` reports the sign-in
  missing or expired.

### C. Sign in before the walk-away point

Resolve the sign-in during preflight, as secrets are resolved. This does not work: the guest user
may not exist yet at preflight on create, and the login has to run as that user on the guest.

## Recommendation

Feasible, and worth doing as shape B, but not as a small addition to this stack:

1. It needs a new transport capability (a scoped forward) with its own tests and README.
2. It needs a decision about how a feature offers an operator-run action, which is a contract change
   of the same weight as a new facet.
3. It should not merge without a live run. Three things are unverified and each could sink it: the
   POST arriving through the forward, the `BROWSER` behavior of the Python that `az` bundles on the
   guest, and how the guest resolves `localhost`.
4. The security trade (the operator's own delegated authority on the VM) deserves the operator's
   explicit acceptance, not a default.

The config shape already leaves room: `auth` carries a `method`, and an `interactive` method would
add `tenant` and an optional expected account name.

## Decisions for the operator

1. Shape A or B. This document recommends B.
2. For B, where the sign-in command lives: a general "feature action" in core, or a command the
   Azure plugin owns.
3. Whether the operator's own delegated authority on an agent's VM is acceptable for the intended
   use, or whether this method should be limited to the admin user.
4. Whether a test bed and tenant are available for the live spike that must precede implementation.

## Sources

- Azure CLI, tag `azure-cli-2.94.1`: `azure-cli-core/azure/cli/core/auth/identity.py` (interactive
  and device code calls, port, cache paths, logout), `core/_profile.py` (flow selection, account
  records), `core/util.py` (`can_launch_browser`, cache encryption default),
  `core/auth/persistence.py`, `command_modules/profile/custom.py` and `__init__.py`.
- MSAL Python `1.39.0`: `msal/application.py` (redirect URI, timeout, browser preference),
  `msal/oauth2cli/authcode.py` (listener address, browser launch, wait loop),
  `msal/oauth2cli/oauth2.py` (port substitution, response mode, device flow polling).
- Microsoft Entra documentation: the device authorization grant, authentication flows in Conditional
  Access, blocking authentication flows, refresh tokens, access tokens, configurable token
  lifetimes; and the Azure CLI pages on MSAL-based token storage and interactive sign-in.
- Agentworks at this stack's head: `execution/access.py`, `execution/forwarding.py`,
  `execution/ssh_process.py`, `execution/requests.py`, `orchestration/README.md`,
  `agents/manager/_batch.py`, `agents/manager/_reinit_worker.py`, `secrets/README.md`,
  `docs/guides/antigravity-cli.md`, `plugins/azure/azdo.py`.
