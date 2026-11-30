# Antigravity implementation validation

Owner: effort lead `wf-agw-neon`. Date: 2026-11-30. Trusted base: `782cdd79d`. Implementation and
correction head: `b29c635ad`. This record does not certify backend delivery or post-merge
shipped-build acceptance.

## Private review

Project, complexity and generic correctness/security lanes reviewed the complete implementation at
`7fd57dc7b`, then independently rechecked corrections at `96081d670`. All three were clean at the
corrected head. The material findings were native single-dash long-flag bypasses and stale permanent
integration catalogs. Both were corrected. The unused session-artifact argument was also removed.
The later `b29c635ad` changes only the existing registry test's expected disabled-integration
roster.

## Local checks

The workstation was Linux ARM64 with CPython 3.12.16. No Agentworks VM backend or operator
configuration was used for these checks.

| Check                           | Observed result                                                     |
| ------------------------------- | ------------------------------------------------------------------- |
| Ruff lint and format            | Exit 0; 1,254 Python files already formatted                        |
| Full mypy, package and tests    | Exit 0; 1,213 source files                                          |
| Repository file quality         | Exit 0; cspell checked 529 files                                    |
| Rulesync drift                  | Exit 0                                                              |
| Locked SDD check against main   | Exit 0                                                              |
| CI typer isolation check        | Exit 0                                                              |
| Website Node suite              | Exit 0; 103 passed                                                  |
| Website Python suite, final run | Exit 0; 160 passed                                                  |
| Deterministic website builds    | Two identical builds for each of `/` and `/agentworks/`             |
| Corrected Antigravity selection | 112 passed; final additional literal-argument assertion also passed |

The first complete CLI run at `7fd57dc7b` returned exit 1: 16,023 passed, 86 skipped, eight failed,
three setup errors and 15 passed subtests in 1,502.96 seconds. It is not a clean complete-suite
result. The new integration required one registry expectation update. Other failures exposed this
host's read-only `/var/tmp` and default backup location, the nonstandard initial virtual environment
layout, and unmapped supplementary group IDs.

The prepared conventional `cli/.venv` and private writable filesystem mounts addressed those path
and fixture requirements without changing HOME or the operator's configuration. The two group
failures reproduced on unchanged main; direct `fchown` to the sandbox's overflow group returned
`EINVAL`. Both passed with a valid primary-group mapping. All 11 originally failed/error cases then
passed together at the corrected head, in 5.63 seconds.

A broader namespace diagnostic returned 181 passed and three failed: the two unmapped-group cases
and a read-only-directory replacement case sensitive to that namespace. The replacement case passed
on the normal workstation account, and the group cases passed with the valid group mapping. These
diagnostics are not represented as a clean rerun of the entire suite. Full CI at the published head
remains required before marking the PR ready.

The first two website Python runs each had a different browser failure. The unchanged base's full
160-test suite passed, and the final feature run passed all 160. The base and feature landing page
plus seven JavaScript/CSS files were byte-identical. No website implementation was changed.

## Real CLI and native evidence

The real source `agw` CLI ran in a private filesystem profile at the unchanged HOME path. It listed
Antigravity as disabled with `--include-disabled`, hid it from ordinary listing, exposed it after
explicit enablement, listed exactly three bundled posture templates, and explained its fields with
exit 0. This is workstation command-surface coverage, not VM session coverage.

Native CLI 1.5.20 completed signed-in interactive prompts, exact-ID content recovery after process
loss, and a native child run. All 26 nonempty parent title callbacks among 30 retained the parent
ID. Four known synthetic databases passed structural checks and matched their filename IDs.
Summaries were stale after process loss; callback transcript paths differed from actual CLI storage.
See [native research](prior-art-research.md) and the [binding LLD](binding-lld.md).

The actual generated recorder bytes from `7fd57dc7b` were exercised in startup-only native probes.
Prepare returned exit 0, the native callback opened the helper, the private null record stayed
valid, and no title events occurred. No prompts were submitted. This validates empty startup, not
nonempty production binding or a full Agentworks launch. The generated helper SHA-256 was
`f087a65cd281884754011f4d9fe5077f62e308778714e18622fe9fc27238bf7d`.

The actual canonical MCP parser and production renderer omitted namesake stdio references and
retained literals. The server did not start in startup-only probes. A separate post-implementation
validation submitted one fresh native prompt at `b29c635ad`, using the unchanged production helper
and projection. The helper recorded `0907cbad-8093-4e17-822e-05fbbc403b4e`; an independent status
observer saw working-to-idle, the saved response contained the synthetic marker, its exact database
had one generation record, and its structural check passed. The stdio child initialized/listed
tools, inherited the named parent canary and retained the configured literal. No MCP tool was
invoked. These two native implementation gaps are closed; real Agentworks backend coverage remains
pending. Native `/goal` startup and UI navigation into other conversations remain unverified.

No credentials, OAuth codes or unrelated account history were inspected or copied. The model
research recorded eight completed generations plus an interrupted attempt; it does not establish
compliance with an eight-request cap. Startup follow-ups submitted no prompts; the separate final
production-validation task submitted one prompt and observed one completed generation record.
Research processes were reaped and introduced helper/MCP files removed; the isolated signed-in
profile remains for the active goal.

## Published-head CI and base refresh

Authenticated terminal direction authorized feature-branch publication and up to three PR
feedback/fix rounds. The push of `59c7f8f66` was a fast-forward to draft PR #1005. CI run
[`46371321060`](https://github.com/WayfarerLabs/agentworks/actions/runs/46371321060) passed all ten
jobs: Ruff/format/mypy/typer isolation, file quality, rulesync, locked SDD, website, the Linux
Python 3.12/3.13/3.14 matrix, Windows Python 3.13 and the aggregate gate. Each Linux run reported
16,264 passed and 273 skipped; Windows reported 685 passed and 23 skipped. These complete green runs
resolve the prior full-suite gate without changing the record of the failed constrained-host run.

The final freshness check found `main` had advanced to `0d9aa2fe8`, including native npm
initialization and batch session reconciliation. Merge `3600beef7` integrated it without conflicts.
The Antigravity production files are unchanged, but the refreshed head still requires supplemental
private review and its own complete green CI before Ready. No implementation feedback/fix round has
started.

At the refreshed head, the affected Antigravity, native npm/profile initialization and batch session
reconciliation suites reported 212 passed and one skipped locally. CI run `46373030777` then
reported a file-quality failure: Prettier required line wrapping in this record and the delivery
plan. Markdownlint and cspell passed. The lead corrected that documentation formatting before
another published-head run; the failed CI result is retained rather than claimed green.

## Remaining delivery gates

Obtain complete green CI at the refreshed head before ready handoff, then the operator's integration
tester supplies real backend setup/session, process-loss recovery, isolation, force-new, MCP and
cleanup evidence. Complete the independent PR-level review and authorized feedback rounds. After
merge, verify the intended shipped build in the selected operator environment before closing and
locking this SDD.
