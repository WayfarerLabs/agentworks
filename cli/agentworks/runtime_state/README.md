# SESSION lifecycle batches

The plural SESSION manager services select and validate the entire fixed set. Explicit operands keep
their order; filtered inventory is sorted by name. Multiple names, `--all`, or explicit `--jobs`
choose batching. One ordinary name retains its synchronous lifecycle behavior. Batch approval covers
the complete selected set, including replacement of running runtimes on restart.

`_session_batch_prepare` owns common work on the caller: local definitions, consent, brief
per-target intent acceptance, provider contexts and activation holds, guest preflight and one
all-or-nothing secret union. A common failure prevents dispatch. Accepted intent, repaired runtime
evidence and completed activation are not rolled back. Stop preparation observes an inactive parent
without starting it, opening guest transport or clearing persisted runtime evidence.

A launch under a parent with stopped desired state still accepts the child intent after consent,
then records that target as blocked. It performs no guest observation, gate credential collection
or provider preparation for that parent. Eligible targets continue through common preparation and
dispatch; the blocked result keeps the invocation unsuccessful.

A known completed VM start has a VM-associated notice before common preparation continues, including
when later activation, hold or readiness preparation fails. The notice reports the completed start,
not a guarantee of current power state or a compensating action.

Only declared target projections leave the secret boundary. Workers receive supplied values, never
the Resolver; provider observations use `ScopedSecrets.get` as a source-disabled lookup. A fresh
graph with a different declaration or secret footprint refuses execution. Every owned projection is
cleared, and provider contexts and the invocation Resolver close after consumers drain. Python
strings are not securely erased.

The common registry, Resolver and prospective `--spec` publisher use one manifest set. Authored
evidence is captured separately with host readiness probes disabled: the selected session's USES
dependencies and each member's inheritance ancestry contribute normalized specifications. Metadata,
source positions and unrelated valid declarations do not. Workers retain normal runtime host checks,
compare their own structural evidence, then reload structural evidence under native authority before
provider/guest work and at terminal validation. Stop compares before target-dependent access or PID
repair preparation, and at caller-owned admission and completion. These are freshness checkpoints,
not a filesystem transaction or permission to adopt changed inputs.

`orchestration.batch.dispatch` orders conflicting expanded native requests and bounds simultaneous
targets. This is scheduling, not authority: every target takes and rechecks its actual native set.
An external refusal is blocked and is not retried. Failure of one target never cancels a peer,
including with one job. Only coordinator interruption stops admission and requests active I/O
cancellation. Common and dispatch phases announce their wait and emit bounded periodic progress. The
progress reporter has presentation state only, no DB, graph, native authority or credentials, and is
joined on every exit.

A progress-reporter error after dispatch returns cannot discard its drained outcomes. The caller
renders the original ordered results before reporting a sanitized invocation error or interruption.
A success-coded exit cannot mask known target, cleanup or coordinator failures. An execution span
that never returned a batch result retains its original failure; unknown effects are not invented.

## Start and restart

`_session_batch_start` opens each worker's own SQLite facade, registry, VM node and harness graph.
Workers inspect and require an existing current schema, then use the canonical safe-open path; they
do not initialize or migrate state. The caller retains its database-use lease through dispatch, so
managed database replacement cannot race worker opens. Under its target set it compares session
UUID, route, VM identity, accepted intent, desired layers, launch inputs, native modes and secret
footprint. A worker observes prepared infrastructure but never activates a VM. Existing launch,
continuation, artifact and harness-persistence primitives do the work; restart's internal teardown
stays synchronous and adds no nested pool.

Terminal validation and persistence finish while the target set is held. The worker freezes a
sanitized value-free result before release, including the actual independent operation-log path when
one was created. Log-close failures are failures. The coordinator aggregates those receipts; it does
not observe a released target again to reclassify it after another command could change it.

Native-release or facade-close errors after that freeze are separate sanitized cleanup diagnostics;
they fail the invocation without replacing the target's status, reason or log. Each owned cleanup is
attempted even if another fails. A failed unlock is not proof that authority was released.

## Stop

`_session_batch_stop` owns its SQLite facade and each independent target set on the caller. Common
PID repair and identity checkpoints use brief per-target sets after complete secret success.
Duplicate dedicated socket/process authority is checked over the complete prepared set before wave
one. Public bulk stop retains the admin route; explicit names retain verified owner access.
Dedicated workers consume the existing immutable teardown plans. Legacy workers destroy and prove
absence of only the exact shared-server session, never the whole shared server or a numeric PID.

Admission acquires and rechecks local authority only, with no network I/O. Remote completion is not
release: the caller reconciles the existing receipt/CAS, acknowledges its immutable result and
closes its target log before releasing its set. An interrupted acknowledgement retries the same
receipt, not native teardown. CAS is identity-bound and idempotent after an already committed stop;
replacement or changed-runtime evidence remains intact. A failure after the receipt freezes,
including acknowledgement or cleanup, is a separate invocation diagnostic, not a replacement target
outcome. The invocation fails while submitted peers still drain.

An inactive-parent or already-stopped success needs a final validation read under its target set.
The caller observes the parent again through its prepared credentials. An inactive-parent premise
that changed or became unknown refuses without guest access or evidence clearing. A live stopped
premise also observes the exact guest session again. Interrupted completion may repeat these
read-only checks before freezing its receipt, never native mutation. Dedicated and legacy absence
receipts need no extra provider read.

Failed or blocked targets retain advisory intent-restoration commands only while the selected UUID
and accepted intent still match the stored row. The caller may refresh that advice after drain; this
local identity read cannot change frozen runtime outcomes or completed successes.

VM/console family reconciliation and ordinary single-name calls retain their existing separate
composition. They do not inherit explicit SESSION batch selection, consent or ownership by accident.
