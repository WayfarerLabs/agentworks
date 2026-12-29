# Features: locked

2026-12-29: The effort is complete. This file merges last, on top of the effort's PRs:

- the SDD, [#1031](https://github.com/WayfarerLabs/agentworks/pull/1031);
- the refactor, [#1032](https://github.com/WayfarerLabs/agentworks/pull/1032);
- the kind with `feature/azure`, [#1033](https://github.com/WayfarerLabs/agentworks/pull/1033);
- emitted env, [#1034](https://github.com/WayfarerLabs/agentworks/pull/1034), and hints,
  [#1035](https://github.com/WayfarerLabs/agentworks/pull/1035);
- the session facet, [#1036](https://github.com/WayfarerLabs/agentworks/pull/1036);
- files a feature keeps, with the Azure certificate,
  [#1093](https://github.com/WayfarerLabs/agentworks/pull/1093), and private files,
  [#1094](https://github.com/WayfarerLabs/agentworks/pull/1094);
- emitted env that names a secret, [#1099](https://github.com/WayfarerLabs/agentworks/pull/1099);
- the Azure CLI's install, [#1112](https://github.com/WayfarerLabs/agentworks/pull/1112), and
  `require_subscriptions`, [#1129](https://github.com/WayfarerLabs/agentworks/pull/1129);
- this closeout, [#1136](https://github.com/WayfarerLabs/agentworks/pull/1136).

## What shipped

The `feature` capability kind, with vm, user, workspace and session facets, as the FRD, HLA and LLDs
describe. A feature can take private env and files for its run, keep files at a VM's or user's
scope, and emit env and hints. `feature/azure` is the first: it installs the Azure CLI on the VM and
signs each user in as a service principal, with a secret or a certificate.

Two pieces have no shipped user yet, and the operator accepted them on that basis: private files,
and emitted env that names a secret. `feature/azure` implements the vm and user facets only.

The permanent homes are:

- `docs/adrs/0029-features-one-kind-with-facets.md`, for the decisions;
- `cli/agentworks/capabilities/feature/README.md`, for feature authors;
- `docs/guides/features.md` and `docs/guides/azure.md`, with their shipped guide topics;
- `cli/agentworks/db/README.md`: "Feature setup applied state";
- `docs/guides/idempotency.md`, `cli/README.md` and `cli/agentworks/sample-config.toml`.

No permanent doc or code refers to this directory.

## Validation

- **Private review:** each PR had the private quality loop before its first handoff. #1093's fourth
  fix round, which the operator approved on 2026-12-28, had no separate private review.
- **Azure, live:** the reports on
  [#1112](https://github.com/WayfarerLabs/agentworks/pull/1112#issuecomment-8183690240) and
  [#1129](https://github.com/WayfarerLabs/agentworks/pull/1129#issuecomment-8187090960) used real
  service principals from a macOS workstation against local Lima. They cover the CLI's install and
  update, sign-in with a secret and with a certificate, reinit, switching principals, retirement,
  and `require_subscriptions` with and without a visible subscription.
- **The other mechanisms, live:** a test feature exercised private files
  ([#1094](https://github.com/WayfarerLabs/agentworks/pull/1094#issuecomment-8164316336)), and
  emitted env and all four facets
  ([#1099](https://github.com/WayfarerLabs/agentworks/pull/1099#issuecomment-8179641522)). It was
  registered through the SDK, since features ship only with Agentworks.
- **Other platforms:** rounds on earlier commits of the stack also ran on AWS, Azure and GCP VMs, on
  WSL2 and on remote Lima.

**Not validated live.** On the final commits: every platform but local Lima, and Windows and Linux
workstations. At all: refusing an Azure CLI that is too old, and recovering from an interrupted
install. The reports do not say whether the VM was searched for the first principal's secret or
certificate after a switch, or for the certificate and the sign-in after retirement; unit tests
cover both.

## Follow-ons filed

- [#1087](https://github.com/WayfarerLabs/agentworks/issues/1087): forwarded interactive Azure
  login, parked by the operator.
- [#1097](https://github.com/WayfarerLabs/agentworks/issues/1097): retirement as its own operation
  for harness integrations.
- [#1098](https://github.com/WayfarerLabs/agentworks/issues/1098): managed identity and
  federated-token Azure login.
- [#1134](https://github.com/WayfarerLabs/agentworks/issues/1134): a feature's inner facets read its
  outer facets' config and state, with a once-per-system facet.
- [#1135](https://github.com/WayfarerLabs/agentworks/issues/1135): features emit artifacts other
  than hints.
