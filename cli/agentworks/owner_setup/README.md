# Owner setup

`agentworks.owner_setup` is what an owning operation uses to run setup for the VM, agent or
workspace it owns, and to report how that setup went. Setup has two engines: feature setup
(`agentworks.feature_setup`) and harness setup (`agentworks.harness_setup`). This package holds what
they share, and the one place that composes them.

| Module         | What it holds                                                                         |
| -------------- | ------------------------------------------------------------------------------------- |
| `outcomes.py`  | What a setup run produces, how it is reported, and what makes its text safe to print. |
| `scope_env.py` | The env a setup facet runs with, built from its scope's authored and emitted env.     |
| `lifecycle.py` | The `prepare_*` and `apply_*` functions the owning commands call around setup.        |

Session commands also use `outcomes.py`, to report a session's harness setup.

## Outcomes

`SetupFailure` records one entry of one owner's facet that failed, named by its capability kind and
its name. An engine collects them while it carries on with the owner's other entries, and the owning
command raises them together with `raise_setup_failures` once its independent work and state commits
are done.

`RECOVERABLE_SETUP_ERRORS` is the boundary between those two fates. A config, state, external or
connectivity error raised by an entry fails that entry only. Anything else aborts the operation, and
so does one of those four types when core's own work inside the entry raises it (persisting state,
reporting a warning): the engine wraps such an error in `SetupInfrastructureFailure`, catches that
ahead of the tuple and raises the original. Publishing an entry's own files on the guest is that
entry's work, so a recoverable failure there fails the entry only. An engine catches this tuple and
does not keep its own list of error types.

`setup_repair_hint` names the operation that reruns one owner component's setup.
`collect_setup_failure` is how an engine turns an entry's recoverable error into a `SetupFailure`:
it sanitizes the reason, appends that repair sentence to the error's hint, has the engine persist
the reason against the entry, then collects the failure and logs it.

`Redactor` and the `sanitize_setup_*` functions bound guest-derived text to something safe to print
and persist. Text an entry quotes from a guest goes through them before it reaches a failure, a
warning or applied state.

## Scope env

`setup_environment` renders the env a facet operation inherits: the authored and emitted winners of
its scope's layers, with every `AGENTWORKS_*` name removed and core's identity values added. Both
engines build their invocations' `environment` with it, from the same `SecretTarget`, so a feature
and a harness integration of one owner see the same scope env.

A plan's `SecretTarget` holds the scope's authored env and, apart from it, the secrets that its
ancestors' emitted entries name (`handed_on`), so those are collected and no declaration changes.
The owner's own previous emission is left out, both as a source of secrets and in deciding which
entry wins: the operation replaces it, and a secret it still names may be gone. For the same reason
the admin's plan leaves out the VM's, which the same reinit replaces first. What the owner's
features emit in this run can name only their activations' secrets, which the plan registers.

## Lifecycle

An owning command calls `prepare_vm_setup`, `prepare_agent_setup` or `prepare_workspace_setup`
before its single secret-resolution boundary. Each returns an `OwnerSetupPlan` per owner component
(two for a VM: the VM and its admin), or nothing when the component has no setup to run. A plan
holds the feature engine's inputs, the harness engine's inputs, or both; a part is absent when that
engine has no activation, no declared artifact and no prior record for the component. The command
registers the plan's secrets with its resolver, so they join that resolution.

An agent's or a workspace's setup also composes the VM's applied `env`. Its command reads that
itself, with the layers it compares again under its lock set, and passes it to `prepare_*` as
`scopes`. It asks `needs_setup` first, so an owner with no setup to run does not read it.

Under the lock set it holds, and before it changes the owner on the VM, the command calls
`require_prepared_setup`, which refuses if setup records appeared for a part the plan skipped. An
agent or workspace operation also calls `require_setup_secrets_resolved`, which refuses when the
VM's record has come to name a secret the command did not resolve. A reinit then calls
`withdraw_outdated_emissions`, which ends what a dropped feature, or one whose kept files a changed
config replaces, last emitted, since the declared files change before any feature runs. After its
core mutation the command calls the matching `apply_*` function with the plan and the resolved
values. `apply_*` runs the component's features, then its harness integrations, as one identity and
on one access. That order is a property of this one function. A failed feature is collected and does
not stop the harness integrations.

`apply_*` returns an `AppliedSetup`: the records each engine produced. Agent and workspace creation
insert the owner's row last, so they run setup buffered: nothing is written until
`persist_buffered_setup` commits those records in the transaction that inserts the row. A VM's row
exists before its setup runs, so its records are written as each entry settles, as on reinit.
`read_applied_setup` reads an existing owner's records, and `setup_completion_suffix` turns either
into the note a command adds to its result when setup is unfinished.

The owning command builds its operation log with every value it resolved in the log's redaction set,
whether or not a plan was prepared, so guest output that echoes a secret is redacted.
