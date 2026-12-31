# Declarative env: locked

2026-12-31: The effort is complete. Its PRs are merged:

- the design PR, [#1059](https://github.com/WayfarerLabs/agentworks/pull/1059), on 2026-12-27;
- the implementation PR, [#1100](https://github.com/WayfarerLabs/agentworks/pull/1100), on
  2026-12-31 (merge commit `7a1baa4f0`);
- two that stood on their own, both on 2026-12-25: the removal of `agw workspace copy`,
  [#1090](https://github.com/WayfarerLabs/agentworks/pull/1090), and Windows backup of VMs with
  instance specs, [#1092](https://github.com/WayfarerLabs/agentworks/pull/1092).

## What shipped

Each VM (with its admin), workspace, agent and session records the `env` it last applied, and shells
and sessions compose from those records, as the FRD, HLA and LLD describe. A record holds a secret's
name, never its value, and each launch resolves the current value. Describe and `agw env show`
report a change that is waiting, with the command that applies it, and a running session whose
scopes have changed since it launched.

The `env` that features emit, which may name a secret, joins the same reader one step below its
scope's declarations. The operator chose on 2026-12-27 to merge the features series first, so #1100
includes that join. The HLA and LLD were amended there to match the build.

It will ship in 0.23.0, which the operator held for #1100.

The permanent homes are:

- `cli/agentworks/env/`: `record.py` (the record), `applied.py` (the one reader), `merge.py` (the
  one place precedence is decided), `inspection.py` and `show.py` (what the commands report), and
  `unrecorded.py` (the upgrade fallback);
- `docs/adrs/0030-operations-compose-env-from-applied-records.md`;
- `cli/README.md`: "Environment Variables and Secrets", and `cli/command-reference.md` for
  describe's JSON;
- `cli/agentworks/db/README.md`: the `env` applied state;
- the `concept-templating` and `concept-secrets` guide topics;
- `docs/guides/idempotency.md`, `docs/guides/features.md`, and `docs/guides/upgrading-to-0.23.md`.

No permanent doc refers to this directory.

## Validation

- **Private review:** four rounds on #1100 with project, complexity, and correctness and security
  lanes, plus reviews of the fixes they led to. No round found a blocker. Every material finding was
  fixed or accepted with its reason.
- **Published review:** a complexity review of `21bedbfab` found precedence decided in two places.
  `c30766d9e` fixed it, and the same reviewer confirmed that at `d239e57ce`.
- **Integration round 1**, on `21bedbfab`: the
  [report](https://github.com/WayfarerLabs/agentworks/pull/1100#issuecomment-8241086883) drove a
  local Lima VM from a macOS workstation, with two agents and live sessions, and found no product
  defect. It covered precedence, pending and applied changes, secret rotation and changed
  references, backup and restore, and the Azure certificate feature with two identities.
- **Integration round 2**, on the final head `d239e57ce`: the
  [report](https://github.com/WayfarerLabs/agentworks/pull/1100#issuecomment-8251611366) repeated
  that, added an admin-mode session, Azure client secret and Key Vault, found no product defect, and
  recommended merging as-is.
- **CI:** green on `d239e57ce`, on Linux (Python 3.12, 3.13 and 3.14) and Windows.

**Not validated live.** An upgrade of a released 0.22 install, so the fallback has run only in
tests; admin mode beyond that one session; Windows and WSL2; any VM platform but Lima; damaged
records, and batch starts and restarts, which the reports do not mention; and a feature that emits a
secret's name, which no stock feature does. The operator merged #1100 with these gaps. No issue
tracks them.

## Known and accepted

If a running session exits between a batch start's check and its launch, and its feature setup
record cannot be read, the batch stops after recording what it was asked to run. It prints the
commands that restore it.

## Follow-ups

- [#1147](https://github.com/WayfarerLabs/agentworks/issues/1147): remove the upgrade fallback in
  0.24.0.
- [#1146](https://github.com/WayfarerLabs/agentworks/issues/1146): a session deleted at the wrong
  moment can stop a whole runtime command. It predates this effort.
- [#1124](https://github.com/WayfarerLabs/agentworks/issues/1124): `scp` uploads into a workspace
  can be read-only for the agents that share it. It was found during this effort and is not part of
  it.
