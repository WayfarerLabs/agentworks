# Parallel lifecycle batches

Status: accepted requirements, with the later error-policy ruling below governing over the original
R3/R6 proposals. The operator authorized delivery of #778 and #992 on 2026-11-29, with #777
afterward. #936 is investigation-only and does not block this effort if its historical failure
cannot be established.

## Purpose

Applying a shared template or artifact change to several agents should be one operation, not a
succession of individually prompted commands. Starting, stopping or restarting several sessions
should accept the selected names and overlap independent work without making unrelated operator
commands wait.

Native locks already identify conflicting operations. This effort uses that authority rather than
introducing a second ownership model. Secret collection, confirmation, cancellation and useful
results remain properties of the whole command, even when target execution overlaps.

## Operator stories

- Reinitialize seven agents affected by a shared template change, approving each distinct secret
  once rather than once per agent.
- Select agents by VM, exact stored template, or inheritance from a mixin, and see the complete
  selected set before approving it.
- Start, stop or restart three explicitly named sessions without three commands.
- Let unrelated targets proceed when one target is busy or needs an unavailable secret, while
  receiving a truthful non-success result for the whole request.
- Stop dispatching new targets after an error, or interrupt the entire batch, without leaving
  unowned background work or claiming uncertain mutations failed without effects.

## Requirements

### R1. Explicit names and bulk selection

`agent reinit` accepts several agent names. `session start`, `session stop` and `session restart`
accept several session names alongside their existing `--all` forms. Explicit names and `--all` are
mutually exclusive. Validate names, duplicates, filters and incompatible modifiers before
confirmation, secret collection or mutation. Unknown names refuse the request rather than silently
producing a smaller batch.

One ordinary named target keeps its existing command behavior. A batch is a multi-name or `--all`
request; the batch controls also permit an explicitly requested one-target batch. Existing
per-target resume, `--force-new`, restart consent, force-recovery and instance-spec behavior remain
defined and supported. Any modifier requiring a single target is refused for larger selections, not
silently applied to an arbitrary member.

### R2. Agent filters

`agent reinit --all` supports VM, exact-template and inherited-template filters. The exact-template
filter matches the agent's recorded selected template. Inherited-template selection follows the
current declared template graph transitively, including the selected template itself. CSV values
within one filter are ORed; different filters are ANDed. Unknown filter names are errors.

Keep template replacement distinct from selection. The existing `--update-template` remains a
replacement operation, not a filter. Existing session bulk filters retain their meaning and compose
with the batch controls. Selection is deterministic and is shown before work begins; later changes
cannot silently add targets to an approved batch.

### R3. One interaction boundary

Show the selected targets and obtain one batch confirmation before work starts. Support the ordinary
non-interactive confirmation policy and `--yes`; a missing confirmation refuses without partial
work. Resolve the union of required secrets once at the batch boundary, before target execution,
using the existing source policy and scoped delivery contract. Each distinct secret has one
source-chain resolution attempt per invocation, including a cached failure.

Targets receive only their declared subset. Keep values in memory only for this invocation, never in
job arguments, temporary files, persistent caches or logs. No worker prompts or performs a new
source lookup. A required-secret failure names and skips its dependent targets while independent
targets may proceed. Provider, activation and workload dependencies participate in the same
ownership and no-double-resolution rules; activating a VM cannot introduce a late prompt. An
operator abort at any prompt cancels the invocation, not just one target.

### R4. Native ownership and independent progress

Build each target's request using the same native request builders as the single-target operation.
Nonconflicting targets may run together; targets whose expanded lock modes conflict are ordered
within the batch instead of racing to acquire the same lock. Each target acquires and releases its
own lock set while it executes. The batch does not retain a VM-family union that unnecessarily
blocks unrelated commands after one member finishes.

Recheck target identity, route, declaration and lock request after acquisition. Do not apply a
prepared operation to a same-name replacement. An external lock holder causes that target to be
reported as blocked, with the existing holder diagnostic; it does not cancel independent work.
Refusal remains fail-fast rather than an implicit lock wait or an unbounded retry loop.

### R5. Bounded execution

Provide `--jobs N` with a positive bound and a measured conservative default. Bound simultaneous
work for the invocation and for each VM; do not multiply the bound through nested teardown pools or
hidden per-target executors. `--jobs 1` uses the same selection, interaction and result contract
with serial execution. The implementation must demonstrate overlap for independent targets and
serialization for conflicting targets, rather than merely creating threads.

Each target owns its mutable runtime, database access, capability/harness state, operation log and
execution resources. Native entity locks do not make a shared SQLite connection or a mutable node
safe for concurrent use. Shared guest file and account updates must retain their existing
correctness and bounded-wait contracts under actual concurrent execution.

### R6. Results and failure policy

Output identifies the target while work proceeds and explains any wait before the first long
operation. End with one result per selected target, distinguishing success, failure, external
blocking, skipped dependencies and cancellation, with the reason and the operation log path when one
exists. Never invent a log for work that did not run or expose another target's secret in a
diagnostic.

Return success only when every selected target succeeded. A blocked or skipped target is a
non-successful batch outcome but is not a reason to abort unrelated targets by default.
`--stop-on-error` stops new dispatch after the first non-successful target; work already dispatched
may finish. A prerequisite failure discovered before dispatch obeys that policy too. Report
untouched targets explicitly, not as successes.

### R7. Interruption and resource lifetime

Ctrl-C stops new submissions and requests cancellation of every in-flight target. Each target
retains its single-target cleanup and recovery semantics. Do not equate canceling a future with
interrupting its running I/O, or killing the local SSH client with proving that a remote mutation
did not happen. Preserve uncertain runtime and persistence evidence for supported recovery.

Drain or reconcile every submitted operation before releasing the locks and values it may still use.
Return the normal interrupted-command status with truthful per-target outcomes. No worker, execution
client, guest fixture or secret-bearing context may outlive the command without an explicit existing
runtime ownership contract. Secret copies and invocation caches are cleared on success, failure,
prompt abort and execution interruption.

### R8. Complete public surface and validation

Update service functions, CLI grammar, function/variable names, help, completions, guides, command
reference and permanent architecture documentation together. Do not leave the old serial path as an
unexplained alternate batch behavior. Preserve established single-name compatibility without adding
a gratuitous deprecation or bumping internal capability contracts.

Prove selection, one-collection/scoped secrets, lock scheduling, external refusal, per-target state
ownership, partial outcomes, stop-on-error and interruption with behavioral tests. Validate the
actual installed CLI and native locks on Linux and Windows workstations, including same-VM
concurrency and unrelated concurrent commands. Compare serial and bounded-parallel execution with
measured timings. The live lane must name unavailable beds and untested paths explicitly.

## Out of scope

- Fixing the separate console/member-session lifetime issue #936 here.
- Changing named-stop identity or absence proof to optimize latency (#777).
- Per-session security containment (#715), distributed locks across workstations, a daemon, a
  persistent job queue or automatic background retries.
- Replacing the existing orchestration layer with a generic plan interpreter.
- Eliminating one approval per distinct secret in a provider that authorizes each read (#370). This
  effort removes repeated reads across targets, not provider policy.

## Acceptance and rulings

The operator accepted a combined start/restart design in Agention thread 3 on 2026-11-26. On
2026-11-29 the operator authorized the broader #992 scope and parallel design work, retaining #936
first in the landing order. This draft states the resulting proposed requirements; acceptance will
be recorded here before implementation changes the public contract.

Later on 2026-11-29, the operator ruled on #936 in Agention thread 1:

> Let's get a full picture here before we make any changes.
>
> And if we can't reproduce (or make a reasonable guess as to the failure more), this can just sit.
> In that case, we should just focus on the session start changes.

Accordingly, an unresolved #936 does not hold this effort. Prioritize session start/restart in the
combined delivery; the approved broader agent-reinit and session-stop scope remains included.

### Acceptance and error-policy ruling, 2026-11-29

The operator accepted R1-R8 in Agention thread 3, message 10, together with the following ruling. It
supersedes the earlier partial-secret-success and stop-on-error proposals in R3 and R6:

> So the only thing I would add to this is that we want to make sure that we're not introducing
> non-deterministic behavior around errors. So in my mind, there's a common kind of setup path where
> we're resolving the filters, fetching secrets, that sort of stuff. Obviously, any failure there
> just aborts the whole thing. But once we actually get to the parallel work, if we were to let a
> failure on one branch, you know, stop or abort other branches, then that's inherently
> non-deterministic and racy. So in my mind, the honest, predictable answer here is that once we've
> decided to do the parallel work, we attempt each branch, kind of regardless of the success of
> other branches, and then we just have to aggregate the failures and status across all the
> branches. So please push back if that doesn't make sense, but to me, that's the right thing to do
> here.

The same operator message answered the feedback/fix budget question with "Three per PR".

### GCP activation ownership ruling, 2026-11-29

In Agention thread 3, message 13, the operator selected "Include GCP ownership fix" rather than
preserving the existing detached-wait exception, with this note:

> Yeah, unless you think this is risky or wrong, I'd rather make this all consistent now.

This includes the concrete ordinary-activation wait in the effort. It is not an approval to weaken
its existing timeout contract or redesign unrelated provider routes without a specific ruling.

In Agention thread 3, message 17, the operator supplied that specific ruling: "Caller-owned power
wait", answering whether to use caller-owned power waits with a nominal polling timeout or require
strict wall-clock isolation too. The accepted option retains the nominal 300-second polling budget,
with an in-flight refresh able to overrun it, and removes the escaped SDK thread for power waits.

### Implementation and checkpoint sequencing ruling, 2026-11-30

In Agention thread 3, message 23, the operator selected "Implement, then compare": preserve the
exact base artifact and compare it with the candidate through the normal independent handoff before
final default selection and readiness. The operator added:

> And we don't have to go crazy here. Any basic parallelism is going to help immensely. Start
> simple. We can always add more complexity as needed.

The same message selected "Publish design checkpoint", with the known #996 native baseline failures
explicitly recorded. This authorizes the draft checkpoint, not a claim that those tests passed or
that the complete implementation has received live acceptance.

### Agent incarnation and implementation-gate rulings, 2026-11-30

In Agention thread 3, message 43, the authenticated operator answered the agent identity question by
selecting "Add incarnation fencing" and wrote:

> Let's add the ID, similar to sessions and VMs. The name is still th PK but this lets us
> differentiate between incarnations.

The same message answered whether an implementation handoff could proceed with only the verified
issue #996 baseline failures remaining, selecting:

> Allow narrow #996 exception

The operator's accompanying message was:

> Lmk if any of this is really problematic.

In Agention thread 3, message 48, the operator answered the separate direct-access fencing scope
question by selecting:

> Add preparation-end guard
