# Model-declared interpolation validation

## Delivered implementation

[PR #903](https://github.com/WayfarerLabs/agentworks/pull/903) merged on 2026-11-16. Its exact
handoff head was `6444bf58b7f2038a027e3435b898a0dd75e2b9d6`, against main
`432766fadd7b356c5b9ba8c5b8dce32d4f294833`.

The lead's full non-integration suite passed 13,766 tests with 58 skips and 15 nested checks. All
fourteen exact-head hosted checks passed, including Python 3.12/3.13/3.14, Windows, website and
CodeQL. The implementation received independent project, complexity and correctness reviews. Six
actual read-only CLI guide/reference/sample/schema operations passed under an isolated home.

## Independent integration evidence

The
[integration report](https://github.com/WayfarerLabs/agentworks/pull/903#issuecomment-6906609338)
recommends merge as-is for the exercised changes and identifies no new product fix. It used the
actual candidate wheel installed as a package and verified its payloads. Linux arm64 drove remote
Lima Debian 13 guests with actual admin and agent identities.

Measured coverage includes installer command/check/PATH fields, admin and agent dotfiles, completion
predicates, nine deliberate predicate removals and repairs, unchanged-reinit installer counts,
unavailable-context refusals and recovery, Shell lifecycle and interpolated required commands,
offline plaintext preview, literal secret delivery on the safe exec paths, and actual Codex argv
with ordered interpolated writable directories and opaque prompt text. The report records
independent cleanup of its four owned guests and local test state.

The evidence is qualified:

- Ten of twelve original local gates passed. Pytest returned 1 with 198 failures, 13,689 passes, 121
  skips and 24 errors; Python website tests returned 1 with eleven failures in 160 tests. Workspace
  ACL/group mismatch and long socket/browser paths affected that bed. Short private-path
  confirmations passed twenty representative pytest cases and all ten browser methods responsible
  for the website failures. These samples do not certify every failed pytest case. No full local
  corrective replay was performed; the hosted matrix passed independently.
- The first live attempt failed at the known legacy SSH SetEnv literal boundary, issue #873. Later
  attempts retained their original failed outcomes: an overly strict fixture status assertion and a
  compound command stopped by the existing tmux `exec` wrapper. Corrected fixture runs supplied the
  remaining measured coverage; they do not turn earlier attempts into passes.
- Native Codex argument delivery was measured without provider credentials. Authenticated model
  health was not established. Other platforms were not freshly driven for this field change.

The operator accepted closing out the effort with this qualified evidence on 2026-11-29. The later
transport cutover owns literal delivery across the production execution channel; it does not
retroactively broaden this report's coverage.

## Final review finding

The
[implementation complexity review](https://github.com/WayfarerLabs/agentworks/pull/903#issuecomment-6903668254)
reported three retained checking branches without behavioral coverage: unaddressable nested models,
root-model interpolation placement and capability registration after forward references resolve. The
closeout adds one focused regression test for each. Production validation is retained.

Closeout test, guard-removal and private-review evidence is recorded in the follow-up PR handoff.
Optional review suggestions and marketplace interpolation are not unfinished requirements.

## Permanent homes and separate work

- [Runtime context](../../arch/runtime-context.md) owns syntax, context availability, secrets,
  quoting and the current PATH contribution lifecycle. The packaged `concept-templating` guide
  imports its operator guidance.
- [Schema author guidance](../../../cli/agentworks/schema/README.md#runtime-interpolation) owns
  annotation placement and consumer adoption.
- [Compatibility policy](../../arch/deprecations.md) and
  [issue #878](https://github.com/WayfarerLabs/agentworks/issues/878) retain the two-minor-release
  warning window: 0.20.x and 0.21.x, with deliberate removal planned for 0.22.0. Patch releases do
  not advance the minor-release window.
- The transport rewrite subsequently changed profile preparation and installer ordering. Current
  permanent documentation describes that behavior; this effort's dated evidence records what its
  tested build did. Broader shell handling and installer predicate changes remain separate work.
