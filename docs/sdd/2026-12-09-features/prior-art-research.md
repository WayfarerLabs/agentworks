# Prior art and research

<!-- cspell:ignore hidepid -->

## Summary

Two bodies of evidence shaped the design. Dev Container Features are the closest existing model of a
named, optional, composable unit of environment setup, and their history supports starting without a
dependency system. The Azure CLI's sign-in behavior, read from its source, decides which login
methods `feature/azure` offers first and what the documentation may honestly claim about secrets.

## Dev Container Features

- **A feature is a named unit with typed options, applied to an environment.** Options reach the
  feature's install step as environment variables, not as files or arguments. This matches giving a
  facet its inputs through its environment. Decision: private inputs are an `env` block.
- **Dependencies came later and brought real cost.** The format has a hard `dependsOn` and a soft
  `installsAfter`, plus a user override of install order. An open specification issue (#467) reports
  that a feature depending on another must restate the parent's options. Decision: no dependency
  mechanism between features; declaration order only (R5, R6).
- **A feature's `containerEnv` sets env for everything in the container.** That is emission, and it
  is the exposure private env exists to avoid for credentials. Decision: emission and private inputs
  are separate mechanisms; private env never joins the scope, and emitted values are never secret.
- **Dev Container Features have one level.** They apply to a container image. Agentworks has four
  owning levels, which is why one feature here carries up to four facets.

## Azure CLI sign-in

Read from the `azure-cli` source at tag `azure-cli-2.94.0` and Microsoft Learn on 2026-12-09.
Nothing was run against a live CLI or tenant; the plan's validation step does that.

| Method                       | Permanent secret left on the VM | What `az` stores under `~/.azure`                     |
| ---------------------------- | ------------------------------- | ----------------------------------------------------- |
| Service principal, secret    | Yes                             | The client secret, plaintext, in the SP entries file  |
| Service principal, cert      | Yes, as the key file            | The certificate path only                             |
| Service principal, federated | No                              | The short-lived assertion; `az` cannot renew it       |
| Managed identity             | No                              | Profile metadata only                                 |
| User, device code            | No, but a rolling refresh token | Refresh token, 90-day default lifetime; needs a human |

Findings and the decisions they drive:

- **Nothing is encrypted on Linux by default.** The token cache and service principal entries are
  plaintext files with mode 0600. An encryption setting exists, is marked experimental in the
  source, and depends on a secret service a headless VM is unlikely to have. Decision: do not rely
  on it; document the at-rest behavior (R11).
- **The secret can stay off the command line.** `az` expands an argument value beginning with `@` as
  a file and `@-` as standard input before parsing. Decision: the feature sends the secret on the
  request's standard input and passes `--password=@-`. Read in source, then confirmed offline on
  `az` 2.92.0 during design review: `=@-` reads standard input, trailing newlines are stripped, and
  a value read from standard input that begins with `@` is not expanded again. The sign-in itself
  still needs the live check.
- **Without that, the secret is visible to other local users.** `/proc/<pid>/cmdline` is world
  readable under the default `hidepid`. This is why the command-line form is refused outright.
- **`az` has no native environment variable for the client secret.** The Azure SDK names
  (`AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_CLIENT_SECRET`) are not read by `az` at login.
  Decision: the feature takes typed config fields, not ambient env names.
- **`az account show` reads local files only.** It proves what was recorded, not that the credential
  works. `az account get-access-token` would prove more, but it prints a bearer token, and setup
  requests log their output. Decision: a sign-in that exits zero has authenticated; verify the
  recorded identity with `az account show` and request no token.
- **A bare `az logout` fails when nothing is signed in; `az logout --username` does not.** The named
  form removes that client's stored credential and any listed account, and succeeds when there is
  neither (`_profile.py` and `identity.py`, read at 2.66.0 and 2.94.1). The account list is keyed by
  subscription alone, so it can lack a client whose credential is still stored. Decision: always
  sign the client out by name, without checking the list.
- **Repeating a service principal login replaces the matching entry.** Decision: apply is idempotent
  by simply signing in again; no separate "already signed in" path is needed.
- **Managed identity syntax changed.** `--identity` with `--client-id`, `--object-id` or
  `--resource-id` selects a user-assigned identity; `--username` with `--identity` has been an error
  since 2.73.0. Managed identity is not in the first version: no Agentworks-created VM is assigned
  an identity, so it could not be validated.
- **`AZURE_CONFIG_DIR` relocates all persisted state.** Not used in this version (the default
  location is what the user's sessions read), but it is how an isolated login would be built.
- **Newest stable release at least seven days old:** 2.94.0, published 2026-11-30. Microsoft's
  install script adds its apt repository and installs or updates the package from it.

## Considered and not relied on

- **Reading `AZURE_CLIENT_SECRET` natively in `az`.** It appears in the core only as a temporary
  workaround for one command group, not at login.
- **Invoking the CLI's Python entry point to avoid argv.** Works, but it is an internal API; the
  `@-` expansion is the documented argument syntax and needs no Python on the path beyond `az`.
- **Username and password user login.** Deprecated, and it fails for accounts with multi-factor
  authentication, which Microsoft requires for CLI user identities.

## Open questions

- Whether `--password=@-` behaves as read in source on the Debian-packaged CLI (plan: live check).
- Whether the target VMs change `hidepid`. Not relied on either way.
- How a federated token would be minted at setup time. It is the method that leaves no permanent
  secret anywhere on the VM, and it is out of scope here.

## Sources

| Source                                                                                       | Quality                | Used for                             |
| -------------------------------------------------------------------------------------------- | ---------------------- | ------------------------------------ |
| <https://containers.dev/implementors/features/>                                              | Official specification | Feature model, options, dependencies |
| <https://github.com/devcontainers/spec/issues/467>                                           | Primary, issue tracker | Cost of feature dependencies         |
| <https://learn.microsoft.com/en-us/cli/azure/authenticate-azure-cli-service-principal>       | Official               | Service principal syntax             |
| <https://learn.microsoft.com/en-us/cli/azure/authenticate-azure-cli-managed-identity>        | Official               | Managed identity syntax              |
| <https://learn.microsoft.com/en-us/cli/azure/msal-based-azure-cli>                           | Official               | Plaintext storage on Linux           |
| <https://learn.microsoft.com/en-us/cli/azure/account>                                        | Official               | Verification and sign-out            |
| <https://github.com/Azure/azure-cli/tree/azure-cli-2.94.0/src/azure-cli-core/azure/cli/core> | Primary, static read   | Persistence, `@` expansion, sign-out |
| <https://learn.microsoft.com/en-us/cli/azure/release-notes-azure-cli>                        | Official               | Version and login changes            |
| <https://man7.org/linux/man-pages/man5/proc.5.html>                                          | Reference              | Command-line visibility              |
