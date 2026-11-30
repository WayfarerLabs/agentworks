# Research and source assessment

## Findings

Terragrunt separates its working-directory prefix from message and severity placeholders. Its pretty
format assigns changing prefix colors, while message styling can remain independent. Adopt that
separation and variable prefix lengths, not its complete logger, configurable formatting language or
screen UI. Source:
[official formatting reference](https://docs.terragrunt.com/reference/logging/formatting/), read
2026-11-30. This is primary product documentation; it supports presentation precedent, not a claim
about Agentworks safety or performance.

At main d33989171, `output.py:449-492` uses context-local string targets but injects them into
message text before role rendering. The output lock covers a complete emission, not ownership
between heartbeat ticks. `orchestration/progress.py:18-67` owns the joined five-second reporter. The
independent source inventories identify the late overlay, result and mixed-stop-lane paths recorded
in the rendering LLD.

`orchestration/node.py:59-93` and `capabilities/base.py:479-521` define read-only, dependency-blind
preflight. That is not a reentrancy promise: harness readiness instances mutate probe state.
Preparation additionally holds thread-affine database facades and mutable VM contexts, resolves gate
secrets and can activate parents. `agents/manager/_reinit_batch.py:103-155` interleaves VM
activation and checks; `runtime_state/_session_batch_prepare.py:217-261` performs launch
classification and checks under each exact target set. Initial session observations already fan out.

## Rejected shortcuts

- A thread pool around the whole preparation loop would change state ownership and potentially which
  VMs start before a common failure. Read-only checks do not make their containing preparation loop
  pure.
- Prefixing message text cannot guarantee a leading physical prefix or independent target/severity
  colors when the renderer prepends its own decoration.
- Numbering each dispatch lane independently mislabels mixed legacy/dedicated stops.
- A lexical target scope at context-manager entry does not label deferred reporting.
- Leaving a heartbeat line open while another writer or prompt runs joins unrelated text. Prefix and
  partial-line ownership need the same serialization boundary.
- No requirement calls for a generic log-format DSL, new dependency, terminal screen manager,
  process-global stdout interception or preflight scheduling rewrite.

## Remaining decision

The append-only interrupted-dot rule is proposed rather than silently substituted for a permanently
reserved screen line. Obtain the operator's disposition before implementing it. No performance
benchmark or preflight speedup is claimed.
