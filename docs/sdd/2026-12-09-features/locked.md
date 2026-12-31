# Features: locked

2026-12-31: The effort is complete. Its PRs:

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

[#1100](https://github.com/WayfarerLabs/agentworks/pull/1100), from the declarative env effort,
merged on 2026-12-31, just before this closeout. It replaced the composition code that
`emission-lld.md` describes, so read that part as history; the guide and the feature README describe
the current behavior. This effort's live reports predate that change.

Four pieces have no shipped user yet: private files, emitted env that names a secret, and the
workspace and session facets. The operator accepted the first two on that basis on 2026-12-25.

The permanent homes are:

- `docs/adrs/0029-features-one-kind-with-facets.md`, for the decisions, with amendments to ADRs 0013
  and 0028;
- `cli/agentworks/capabilities/feature/README.md`, for feature authors;
- `docs/guides/features.md` and `docs/guides/azure.md`, with their shipped guide topics;
- `cli/agentworks/db/README.md`: "Feature setup applied state";
- `cli/agentworks/owner_setup/README.md` and `cli/agentworks/artifacts/README.md`;
- `docs/guides/idempotency.md`, `cli/README.md` and `cli/agentworks/sample-config.toml`.

No permanent doc or code refers to this directory.

## Validation

- **Private review:** each PR had a project review and a complexity pass before its first handoff,
  and each code PR but #1129 a generic correctness pass too. Five later fixes have no private review
  on record: the third fix rounds of #1033 and #1034, #1093's fourth round, which the operator
  approved on 2026-12-28, and the related fixes in #1094 and #1099. The published complexity review
  covered them afterwards.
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
- **Other platforms:** rounds on earlier commits also ran on
  [AWS](https://github.com/WayfarerLabs/agentworks/pull/1033#issuecomment-8118290401),
  [Azure](https://github.com/WayfarerLabs/agentworks/pull/1033#issuecomment-8094058442),
  [GCP](https://github.com/WayfarerLabs/agentworks/pull/1112#issuecomment-8111821148),
  [Proxmox VE 9.2](https://github.com/WayfarerLabs/agentworks/pull/1093#issuecomment-8096940123),
  and
  [WSL2 and remote Lima](https://github.com/WayfarerLabs/agentworks/pull/1034#issuecomment-8113102390),
  from macOS, Linux and Windows workstations.

**Not validated live.** The main gaps, not a complete list:

- on the final commits, every platform but local Lima, and Windows and Linux workstations; Proxmox
  VE 8.4 at any commit;
- refusing an Azure CLI that is too old, and recovering from an interrupted install;
- moving an existing VM from the `az-cli` install command to the feature, and the error on a VM with
  no `az`;
- a change to a client with a wrong secret, which should leave the first one signed in;
- a session facet's failure refusing the launch;
- removing private files after an interrupted run;
- a failed change of client or certificate withdrawing the emitted env and hint, and a new
  certificate behind the same secret name.

No report says that the VM was searched for the first principal's secret or certificate after a
switch, or for the certificate file after retirement. Unit tests check the sign-out and the file's
removal against a stand-in `az` only, so what the real `az` leaves in its own files is unproven.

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
