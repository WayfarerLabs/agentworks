# Files config: locked

2026-12-20: The effort is complete. Its PRs are merged:

- the design PR, [#968](https://github.com/WayfarerLabs/agentworks/pull/968), on 2026-12-16;
- the implementation PR, [#1046](https://github.com/WayfarerLabs/agentworks/pull/1046), on
  2026-12-19 (merge commit `8530cdb30`).

## What shipped

VM, admin, agent and workspace templates and instance specs take a `files` table of `text`, `secret`
or `source` entries, applied at their own scope early in that scope's create, reinit and repair, as
the FRD, HLA and LLD describe. Each scope records what it applied in a `files` slice, and describe
compares the declarations against that record, with the remedy for anything pending. The operator's
2026-12-16 rulings added an optional per-entry `mode` after the design merged, and the HLA and LLD
were amended in #1046 to match the build.

The permanent homes are:

- `cli/agentworks/declared_files/`, whose package docstring maps its modules;
- `cli/agentworks/applied_set.py`: the kind-neutral comparison of declared and recorded entries, to
  which `env` can supply its own projection;
- `cli/agentworks/vms/initializer/files_step.py` and `cli/agentworks/workspaces/files_step.py`: the
  scope steps;
- `cli/agentworks/execution/file_program.py`: the guest file program's `observe`, identity-reporting
  writes and `remove_if`;
- `docs/adrs/0028-secret-files-at-rest-at-their-scope.md`, and the 2026-12-16 amendment to
  `docs/adrs/0013-cli-side-secret-injection.md`;
- `cli/README.md`: "Declared Files";
- the `concept-templating` guide topic's "Declared files", and the `concept-secrets` guide topic;
- `docs/guides/idempotency.md`: "Declared files";
- `cli/agentworks/db/README.md`: "Declared files applied state";
- `cli/agentworks/sample-config.toml`.

No permanent doc refers to this directory.

## Validation

- **Private review:** three rounds on #1046, each with the project review and a complexity pass,
  plus a generic correctness pass in round 1. No round found a blocker, and every material finding
  was fixed or declined with its reason.
- **Integration round 1**, on `eb82276c8`: the
  [report](https://github.com/WayfarerLabs/agentworks/pull/1046#issuecomment-7793997058) drove the
  files feature live from a Linux workstation against remote Lima (all four scopes, write, adopt,
  refuse and retire, pending changes, permission repair, VM, admin and agent reinit including a
  batch, the second VM pass after packages, workspace ACLs across repeated repair) and from a macOS
  workstation against local Lima (declared files in every scope, with modes and ownership). A
  Windows workstation ran the CLI surface only. It found F1, a guide workflow that replayed
  describe's digest view of a `text` entry as a reinit spec, which `2ae6eaf88` fixed in the guide.
  It also confirmed F2, an existing defect on `main` (below).
- **Integration round 2**, on `2ae6eaf88`: the
  [report](https://github.com/WayfarerLabs/agentworks/pull/1046#issuecomment-7874649857) found F1
  resolved and recommended merging as-is. It reran no VM lifecycle for the docs-only change.
- **CI:** green on the PR's final head, `2ae6eaf88`, on Linux (Python 3.12, 3.13 and 3.14) and
  Windows.

**Not validated.** Seven guest lanes selected in round 1 did not run: Windows to remote Lima and to
WSL2, and Linux to AWS, Azure, GCP, Proxmox 8.4 and Proxmox 9.2. Automatic approval review refused
their credential operations before they ran, and the tester's request for those authorizations was
still open when #1046 merged. No VM was created on a cloud or Proxmox platform, and no Windows
workstation drove a guest. AI-provider inference and hostile link, race and exhaustion probes were
not run live. The operator merged #1046 without them, on round 2's merge-as-is recommendation, which
listed these gaps. No issue tracks them yet.

## Not done

Moving `env` onto the declarative model, which the FRD leaves out of scope, is the follow-up the
operator set on 2026-11-26, once files had demonstrated the model.
[#1054](https://github.com/WayfarerLabs/agentworks/issues/1054) tracks it.

## Follow-ups filed

- [#1048](https://github.com/WayfarerLabs/agentworks/issues/1048): `workspace copy` records its
  template as the literal name `copied`, which binds copied workspaces to a real template of that
  name, its `files` included.
- [#1049](https://github.com/WayfarerLabs/agentworks/issues/1049): `console delete` ends its member
  sessions' tmux servers (integration round 1's F2, present on `main` before #1046).
