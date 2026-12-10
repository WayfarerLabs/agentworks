# `feature/azure` low-level design

Details the Azure feature sketched in [`hla.md`](hla.md), on the CLI behavior recorded in
[`prior-art-research.md`](prior-art-research.md).

## Placement

`cli/agentworks/plugins/azure/feature.py` defines `AzureFeature`, registered under the `feature`
kind in the `azure` plugin's descriptor (`plugins/azure/__init__.py`). Name: `azure`. It implements
the `user` facet; `config_for` returns `None` for the others.

## Config

```yaml
kind: agent-template
spec:
  features:
    azure:
      env:
        AZURE_TENANT_ID: 00000000-0000-0000-0000-000000000000
        AZURE_CLIENT_ID: 11111111-1111-1111-1111-111111111111
        AZURE_CLIENT_SECRET: { secret: azure-agent-sp }
      auth:
        method: service-principal
      subscription: 22222222-2222-2222-2222-222222222222
```

`AzureUserConfig(FeatureFacetConfig)`:

- `auth`: a tagged union on `method`.
  - `service-principal`: no further fields. Requires `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and
    `AZURE_CLIENT_SECRET` in the facet's environment.
  - `managed-identity`: optional `client_id` for a user-assigned identity; absent means the
    system-assigned one. Requires no environment.
- `subscription`: optional subscription ID or name to make the default.
- `allow_no_subscriptions`: default `false`; when `true`, a tenant-level login with no subscription
  is accepted.

`method` is required: there is no default identity an operator could select by accident.

The three names are read from the facet's environment, wherever the operator put them. Declaring
them in the activation's private `env` is the documented form. An operator who already carries the
identifiers in the agent's scope env need not repeat them; only the secret then has to be private.

## Apply (`user_init`)

Every request runs as the user being set up, with `AZURE_CORE_OUTPUT=json`,
`AZURE_CORE_ONLY_SHOW_ERRORS=true`, `AZURE_CORE_NO_COLOR=true` and
`AZURE_CORE_COLLECT_TELEMETRY=false` added through `request_environment`. The three credential names
are removed from every request's env: `az` does not read them, so the remote process never needs
them.

1. **Check inputs.** For `service-principal`, a missing or empty required name is a `ConfigError`
   naming the variable and `features.azure.env`. No request has been made yet.
2. **Probe.** `command -v az` in the user's login shell, by the helper harness integrations use for
   their binaries. Absent: a `StateError` whose hint names the shipped `az-cli` install command.
3. **Sign in.**
   - Service principal:
     `az login --service-principal --username <client> --tenant <tenant> --password=@-`, with the
     secret as the request's standard input.
   - Managed identity: `az login --identity`, plus `--client-id <id>` when configured.
   - Both add `--allow-no-subscriptions` when configured.
4. **Select the subscription** when configured: `az account set --subscription <value>`.
5. **Verify.** `az account get-access-token` must succeed and report the expected tenant for a
   service principal; `az account show` must report the expected `user.name` (the client ID) and
   `user.type`. A mismatch is a `StateError` and the record stays incomplete.
6. **Checkpoint** `{"method": ..., "tenant": ..., "client_id": ...}` as feature metadata. These are
   identifiers, not secrets.

A changed identity (the record's client differs from the desired one) signs the recorded identity
out before step 3, so a retired principal's secret does not linger in the entries file.

Guest output quoted in an error passes through the invocation's redactor.

## Retire (`user_retire`)

Read the recorded metadata. If `az` is absent, report the retirement incomplete with the reason and
leave the record pending. Otherwise, if `az account list` shows an account for the recorded client,
run `az logout --username <client>`; if not, there is nothing to do. Either way the record is then
removed.

## Secret handling

- The secret travels from the resolver to the invocation's `environment`, and from there into one
  request's standard input. It is in no command line, no remote environment and no Agentworks record
  or log.
- A secret beginning with `@` or `-` is safe: `--password=@-` fixes the argument, and the value is
  only ever read from standard input.
- A secret ending in newlines loses them, because `az` strips trailing newlines from `@` input. A
  client secret that ends in a newline is refused in step 1 with that explanation, instead of
  failing at Azure with a credential error.
- After a successful service principal login the secret is in
  `~/.azure/service_principal_entries.json`, written by `az`, readable by that user. The guide
  states this next to the example.

## Tests

Against a stand-in `az` on the transport test double:

- The request sequence for each method, including that no request argument or env value equals the
  secret, and that the secret is the sign-in request's standard input.
- Missing variable, missing `az`, failed sign-in, tenant mismatch, and identity change each produce
  the stated outcome and record state.
- Retirement signs out the recorded client, is a no-op when already signed out, and stays pending
  when `az` is missing.

Live, where an Azure test bed is authorized: service principal sign-in on a Debian VM with the
packaged CLI, confirming `--password=@-` behaves as read in source.
