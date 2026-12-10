# Owner setup

`agentworks.owner_setup` is what an owning operation uses to run native setup for the VM, agent or
workspace it owns, and to report how that setup went. It holds two things: the outcome types every
setup run shares, which session commands also use to report an owner's setup, and the composition
the owning commands call.

| Module         | What it holds                                                                          |
| -------------- | -------------------------------------------------------------------------------------- |
| `outcomes.py`  | What a setup run produces, how it is reported, and what makes its text safe to print.  |
| `lifecycle.py` | The `prepare_*` and `apply_*` functions the owning commands call around harness setup. |

## Outcomes

`SetupFailure` records one entry of one owner's facet that failed, named by its capability kind and
its name. An engine collects them while it carries on with the owner's other entries, and the owning
command raises them together with `raise_setup_failures` once its independent work and state commits
are done.

`RECOVERABLE_SETUP_ERRORS` is the boundary between those two fates. A config, state, external or
connectivity error raised by an entry fails that entry only. Anything else aborts the operation, and
so does one of those four types when core's own work inside the entry raises it (persisting state,
reporting a warning): the engine wraps such an error in `SetupInfrastructureFailure`, catches that
ahead of the tuple and raises the original. An engine catches this tuple and does not keep its own
list of error types.

`setup_repair_hint` names the operation that reruns one owner component's setup.

`Redactor` and the `sanitize_setup_*` functions bound guest-derived text to something safe to print
and persist. Text an entry quotes from a guest goes through them before it reaches a failure, a
warning or applied state.

## Lifecycle

An owning command calls `prepare_vm_setup`, `prepare_agent_setup` or `prepare_workspace_setup`
before its single secret-resolution boundary, so the setup inputs join that resolution. After its
core mutation, and under the lock set it already holds, it calls `require_prepared_setup` and the
matching `apply_*` function with the prepared inputs and resolved values. `apply_*` builds the facet
invocation and runs the harness setup engine, `agentworks.harness_setup.dispatch.run_setup`.

The engine itself, its applied-state records and its readiness checks live in
`agentworks.harness_setup`.
