# Migration

Snapshot: main d33989171, 2026-11-30. Two merged mutation families use the shared dispatcher and
five joined preparation/dispatch progress spans. Current string targets are inserted before
renderer-owned indentation and severity labels; preflight and several deferred/result paths have no
target scope.

Move these existing consumers together in one new PR. Introduce the shared display
identity/rendering behavior, repoint both families and deferred paths, then replace their repeated
heartbeat lines. Adapt handler/test boundaries in the same change. There is no compatibility alias,
CLI flag, schema migration or capability-version change. Do not edit the already-merged batching SDD
or automatically lock it.

For a ten-target selection, a worker line becomes `[ 2/10 agent:agw-scot] Warning: ...`; a
different-length target retains its natural prefix length. Planning, consent and aggregate control
output have no prefix or color. Ordinals retain operand order or the existing sorted filtered order,
not completion order. A single-target explicit batch still uses `[1/1 ...]`; an ordinary singular
command retains its current output.

Dot lines terminate before other output and resume as unlabeled runs under the accepted append-only
rule. Preserve raw evidence from both terminal and redirected transcripts for review. Rollback is
the ordinary code revert, not state repair; this change must not alter persisted or native effects
in the first place.
