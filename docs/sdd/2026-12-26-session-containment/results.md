# Session containment experiment results

Status: awaiting operator-dispatched test. No live evidence yet.

Append a dated section per attempt. Preserve earlier observations. Use the [brief](spike.md) for the
required cases. Deliver the completed record with sanitized fixture source, exact commands and
relevant output excerpts. No credentials, raw environment dumps, unrelated inventory or personal
transcripts.

## Attempt template

- Operator authorization reference, tester identity, UTC interval, seed SHA, CLI SHA and version.
- Guest provider, size, OS, kernel, systemd, cgroup mode, tmux, Python and boot identifier.
- Prefix, existing versus created guest, baseline and snapshot reference, effective unit properties,
  launcher details, process roles and membership before each event.
- Replace the placeholder with one row per candidate, case and repetition. Use pass, fail, unknown
  or untested. Explain missing evidence.

| Candidate | Case    | Run A and unit | Event time | Owner outcome | Population before and after | Surviving roles | B identity and fresh reply | Duration | Verdict and evidence |
| --------- | ------- | -------------- | ---------- | ------------- | --------------------------- | --------------- | -------------------------- | -------- | -------------------- |
| Pending   | Pending | Pending        | Pending    | Pending       | Pending                     | Pending         | Pending                    | Pending  | Untested             |

Report whether a fresh controller could inspect and stop the original run, which state it needed and
what would change at server cutover. Report fixture failures separately. Compare owner death,
explicit stop and controller loss. Identify smallest unmet requirement, any needed watcher,
compatibility costs and retest. State which observations support the recommendation and which claims
remain untested. Record cleanup at guest, controller, provider and network layers, independent
verifier and any remaining resources with disposition. Link the final evidence from the design
decision.
