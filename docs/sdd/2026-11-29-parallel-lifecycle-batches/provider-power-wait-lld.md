# GCP power-operation wait ownership

This is the response to the accepted R7 scope and timeout rulings in [the FRD](frd.md). The operator
selected caller-owned power waiting in Agention thread 3, message 17.

## Boundary

Ordinary GCP activation currently reaches `_power`, which submits start/resume/stop and calls
`wait_for_extended_operation`. That helper runs `operation.result` on a daemon through
`wall_bound.call_within`; its timeout or interruption can leave the SDK poll consuming its
authenticated transport after its caller returns.

Make the power wait synchronous on its caller. Keep common provider preparation on the batch
coordinator, before target dispatch. Do not move it into an uninterruptible target future or copy
the coordinator's credential-bearing context into a new waiter thread. A common preparation error
still aborts the invocation before any target branch starts.

This change applies consistently to start, resume and stop through `_power`, including callers
outside batching. It does not change submission IDs, native instance/operation identity
verification, power-state classification, secret collection or the provider's already-submitted
action.

## Implementation shape

Add an authored `wait_for_power_operation` alongside the existing bounded
`wait_for_extended_operation` in `plugins/gcp/errors.py`. The power function calls
`operation.result(timeout=timeout)` directly. `_power` selects it explicitly, still passing 300. Do
not add an ownership boolean to the shared helper or change every extended-operation wait.

Share the current sanitized completion/failure classification between the two functions rather than
copying it. Preserve these existing rules:

- Read cached DONE/error evidence only; classification must not perform another refreshing RPC.
- Distinguish definitive capacity/general failures from an indeterminate unfinished wait.
- A timeout or unknown outcome must not cause a compensating power action, cleanup or success.
- `KeyboardInterrupt` and other `BaseException` values outside the ordinary exception class
  propagate exactly; do not turn them into a sanitized success/failure or retry the cloud mutation.
- Keep provider exception text, request payloads and credentials out of public error graphs/logs.

Keep the existing hard-wall helper and its create/delete/firewall/root-route consumers unchanged.
Its different invocation strategy remains necessary for those existing contracts. This is two
concrete wait paths sharing classification, not a provider framework or a new task interpreter.

## Timeout and interruption contract

The power wait retains a nominal polling timeout, not a strict end-to-end wall-clock return bound.
An in-flight refresh can exceed the polling budget. The bundled SDK's generated power operation
offers no handle to interrupt a running refresh; its cancellation callback does not cancel the power
action. A joined waiter thread would add machinery without making that request cancelable.

The accepted ownership guarantee is that this helper creates no escaped SDK waiter thread. It is not
a promise of instant Ctrl-C inside every synchronous SDK call. Local interruption does not prove the
cloud action was canceled; retain the existing unknown-outcome/reconciliation behavior. Do not
advertise a 300-second total command bound in help, errors or permanent documentation.

The batch coordinator identifies the VM/action before a potentially slow common provider phase and
owns periodic wait reporting through the invocation's presentation mechanism. This is later batch
presentation work, not output from this provider helper or a new ordinary-VM-command UI contract.
Presentation must not gain native authority, SDK access or secret ownership. End that reporting
before disposing the invocation.

## Validation

- Assert actual caller-thread identity at `operation.result`, with no provider helper thread.
- Use barriers to prove the wait has finished before caller-side consumer cleanup; do not use
  fabricated wall-clock delays as evidence of real provider latency.
- Retain nominal-timeout argument, DONE-only classification, sanitized exception graphs, capacity
  errors, exact interruption propagation and no-compensation regressions.
- Retain the shared helper's hard-wall/route-thread tests to prove those contracts did not change.
- Drive installed GCP VM start/resume/stop and activation through session start/restart and agent
  reinit on disposable owned resources in the independent lane. Name unavailable live cells rather
  than infer a backend pass from unit thread checks.
- Update the permanent GCP timeout/uncertainty documentation with the implementation. No capability
  version bump, schema migration or deprecation is required.

## Primary evidence

Baseline implementation: `cli/agentworks/plugins/gcp/{platform,errors}.py` and
`cli/agentworks/capabilities/vm_platform/wall_bound.py`, first inventoried at `716a3ec99`. The
installed SDK inventory was google-api-core 2.42.0 and google-cloud-compute 1.55.0. Google's
[polling future reference](https://googleapis.dev/python/google-api-core/latest/futures.html)
separates polling timeout from RPC timeout. The
[zone operations API](https://docs.cloud.google.com/compute/docs/reference/rest/v1/zoneOperations)
does not expose cancellation of an instance power action. These are SDK/API observations, not live
GCP timing measurements.
