# Declarative env: high-level architecture

Status: draft. The [FRD](./frd.md) is accepted (2026-12-20), with R1, R6 and R9 amended by the
operator's rulings of 2026-12-21, which also fold #1048 into this effort and rule plaintext `env`
not sensitive. "Today" below describes the code at `44da527f7`; paths are under `cli/agentworks/`.

## Today

- **Declarations.** Five kinds carry an `env` table (`env/entry.py:136`): the VM template
  (`vms/template.py:180`), the admin template (`vms/admin.py:196`), the workspace, agent and session
  templates (`workspaces/template.py:99`, `agents/template.py:192`, `sessions/template.py:177`). An
  entry is plaintext, rendered with `${agw:NAME}` interpolation, or `{secret: NAME}`. Template
  chains merge per key, and a stored instance overlay (`--spec`, `--admin-spec`) is the last layer
  (`db/instance_state.py:435-495`).
- **Composition.** Every site that opens a shell resolves each scope's template **live**, from the
  config registry plus the stored overlay (`resolve_live_template` in `vms/templates.py:244` and its
  siblings), merges the scopes by the ladder (`env/merge.py:22`), and renders with `compose_env`
  (`env/compose.py:38`). The sites are `vm shell` and `exec` (`vms/manager/exec.py:142,303`),
  `agent shell` and `exec` (`agents/manager/access.py:186,290`), every session launch
  (`sessions/manager/_env.py:361-427`), console panes and the console's admin shell
  (`sessions/multi_console/secrets_env.py:323,339,362`), and harness native setup
  (`harness_setup/inputs.py:94-100`). Harness readiness, artifact routing and artifact inspection
  read the same live tables, and `env show` merges them without composing (`env/show.py:122`).
- **Secrets.** A command collects the secret names its targets need
  (`secrets/orchestration.py:163`), resolves them once, before its lock except in the runtime
  families, which resolve under final sets sanctioned to prompt
  (`runtime_state/_families.py:122-136`), re-checks under the lock (`orchestration.py:135`), and
  sends the values inside the request on SSH stdin (ADR 0013, ADR 0026). `compose_env` raises if a
  secret it meets was not pre-resolved (`env/compose.py:68-74`), which keeps the collected set and
  the composed set from drifting apart.
- **Records.** No record of applied `env` exists. The nearest is harness native setup's declaration,
  which keeps each scope's `env` as `{secret: NAME}` or the sha256 of the authored plaintext
  (`harness_setup/inputs.py:102-129`) and reports setup stale when it changes
  (`harness_setup/readiness.py:69`). The only `env` on the VM's disk is the managed identity
  variables in profile fragments (`vms/initializer/shell_env.py:222-298,454-510`).
- **The model to reuse.** `files` records a per-owner applied slice (`db/instance_state.py:37-44`,
  `declared_files/record.py`), compares it with the declarations through the kind-neutral
  `applied_set.compare` and `warn_pending` (`applied_set.py:33,42`), and calls its pending warning
  at every site that composes env (`declared_files/inspection.py:139`).

## Shape

`env` keeps its ladder, its identity variables, its interpolation and its secret delivery. Only the
source of each scope's table changes: a launch composes from what each scope last **applied**, not
from what the config says now.

```mermaid
flowchart LR
  decl["declared env<br/>(templates + instance spec)"] -- "vm create/reinit<br/>agent create/reinit<br/>workspace create/repair/copy<br/>session launch" --> rec["applied env record<br/>(references)"]
  rec -- "compose at each launch" --> req["request env<br/>(secrets resolved now)"]
  decl -. "compare" .-> pend["pending (describe, env show, warning)"]
  rec -. "compare" .-> pend
  rec -. "recompose" .-> stale["session stale (describe)"]
```

## The applied record

A new applied-state key, `env`, valid for VM, workspace, agent and session owners (the session kind
gains it beside its two existing keys, `db/instance_state.py:89`). Absent means never applied, and
deleting the owner removes it. Unlike the other slices, which are lifecycle evidence, this one is
authority: every launch composes from it, so `db/README.md`'s evidence wording is qualified for it
and the new ADR records the shift.

Its payload lists each variable with:

- the declaring layer, template or instance spec, as `files` records it;
- its content: `{plaintext: <authored text>}` or `{secret: <name>}`.

**Why authored plaintext, not a digest.** For `files` the record is evidence of what was written;
here it is what every launch composes from, so it must carry the text. The text is stored
unrendered, so `${agw:NAME}` still renders per launch (for example a session's own name). This puts
template-authored plaintext in the local state database and in `vm backup`, where until now only an
instance spec's `env` rested verbatim and harness setup deliberately kept a digest of literal values
(`db/README.md:123`). The operator accepted that trade on 2026-12-21 (R3), and ruled the same day
that plaintext `env` is not sensitive: a value that is belongs in `{secret: ...}`, which a record
holds by name only. So an `env` record adds no refusal to `vm backup` on a host that cannot give a
backup private file permissions. That host's refusal for instance overlays stays, its reason
restated as the other plaintext an overlay can hold, such as inline file `text` (the lead's
assumption, put to the operator on 2026-12-21). The new ADR records both.

**Why only the secret's name (R3).** No value, no digest and no source binding. The secret source is
chosen per command from the configured chain; pinning it would turn a source reconfiguration into a
pending change, which R4 rules out.

Components follow the existing owners: the VM's slice carries `vm` and `admin`, and the workspace's,
agent's and session's one each. A session's slice also lists its **ancestors** (below): each
variable an ancestor won with at its last launch, with its scope, in the same shape.

The comparison projects each entry to a hashable reference: plaintext to the sha256 of its authored
text, a secret to its name. That is the projection harness setup already records, so the two agree
by construction.

## Applying

Each verb in R1 writes its scope's component from the declarations it resolved, with the rest of its
setup and under the same lock set. It adds no lock entity and changes no command's secret-resolution
ordering (R9): the runtime families still resolve under their final sets sanctioned to prompt.

| Verb                                   | Writes                        | Lock set (unchanged)           |
| -------------------------------------- | ----------------------------- | ------------------------------ |
| `vm create`, `vm reinit`               | `vm` and `admin`              | the VM, exclusive              |
| `agent create`, `agent reinit` (batch) | the agent                     | the agent's account, exclusive |
| `workspace create`, `repair`, `copy`   | the workspace                 | the workspace, exclusive       |
| every session launch                   | the session and its ancestors | the session, exclusive         |

- **When in the operation.** Harness setup's inputs are prepared before the lock, from the same
  declarations the operation records, so setup is declared against the `env` the operation applies,
  never against an unapplied edit. On a create the record is written with the new owner's row, so a
  fresh owner's setup inputs take the planned table. A session's is written at the checkpoint just
  before its tmux spawn, with the evidence startup recovery keys on, so it always names the env of
  the latest spawn attempt, including one that recovery later finalizes.
- **Batch.** Each `agent reinit` worker writes its own agent's record under its own lock. The
  coordinator prepares each target's setup, so it gives the pending warning for the VM that setup
  composes; the workers stay silent.
- **Nested creates.** A workspace or agent created inside `session create` (`--new-workspace`,
  `--new-agent`) records its `env` at that create, so the session's first launch composes from it.
- **Session launches.** A session launches under `session create`, `start`, `restart` and
  `reconcile`, and under `vm reconcile` for a child session whose stored target is running. Each
  records the launch at the checkpoint before its tmux spawn, at `session create`'s spawn or at the
  shared start path's, whichever orchestrator reached it.
- **`workspace copy`** (R1, as amended on 2026-12-21). The copy records the workspace's `env`. A
  copy has no template ([below](#workspaces-with-no-template)), so copy and repair record its
  instance overlay's `env` alone, which is empty today, since nothing gives a copy an overlay. A
  copied workspace is declarative from the start, `agw workspace repair` is a working remedy for it,
  and it keeps composing after 0.23.0.

Applying needs no guest work, but R10 keeps it inside these verbs: there is no `env`-only apply.

## Workspaces with no template

The operator folded issue #1048 into this effort on 2026-12-21. `workspace copy` stores the marker
`copied` in the column that holds template names (`workspaces/manager/copy.py:324`). A real template
named `copied` therefore binds every copy, and without one the strict resolvers fail on a copy
(issue #946: `session create` on a copied workspace). The marker goes:

- **Representation.** A workspace's `template` is a template name, or NULL for no template, and
  `workspace copy` stores NULL. `workspace create` already stores a concrete name, `default`
  included (`workspaces/realize.py:192-198`), so NULL is free to carry this meaning. It differs from
  `vms.admin_template`, whose NULL deliberately means `default`, because a workspace can be made
  from copied content while every other instance is made from a template.
- **Why NULL.** #1048 also offers snapshotting the source's resolved template as the copy's instance
  spec. That changes what a copy gets (repair would start applying the source template's files and
  Git identity), fails when the source's template has left config, and still sits on some template,
  so it needs "no template" anyway. A provenance column beside a marker adds a second field every
  reader must check without settling what the template column holds.
- **Resolution.** Every reader of a persisted workspace's template reads NULL as no template layer:
  the persisted resolvers (`workspaces/templates.py:121-183`) resolve the stored overlay alone, or
  nothing, and the sites that read the column themselves (describe, `workspace list` and live
  publication) follow. `env`, `files`, Git identity, harness readiness and artifact routing then all
  give a copy what its overlay declares. Because the create-time resolvers keep reading `None` as
  `default`, a site that misses this binds a copy to `default` silently, so the test that guards the
  split declares a `default` workspace template and checks that no copy takes anything from it.
- **Migration.** One migration, in order: legacy NULL rows become `default`, which is what they
  resolve to today, then `copied` rows become NULL unless the state database proves the workspace
  was created. A copy never gets a proof, while a create can leave one of three: a session that
  created the workspace (`created_workspace`, set only by `session create --new-workspace` or its
  legacy `task create` predecessor, and deleted with the workspace), a stored instance overlay,
  which only a create with a spec writes, or a record a create applied, whose operation stays
  `workspace-create` until a later operation rewrites that record. A proven create keeps `copied`, a
  real template name, and changes nothing (R8). The rest are copies or creates without a proof, and
  the migration treats them as copies. Each loses the `env` a template named `copied` gave it, and
  its recorded `files` read as pending removal, so a later `agw workspace repair` removes those it
  finds unchanged, including where that template has since left config, whose files repair leaves in
  place today. That departs from R8, but only where a template literally named `copied` is or was
  declared: for a copy that inherited one, which is #1048's bug, and for an unproven create. The
  upgrade guide says so. That treatment, and showing a copy's template as none in describe, are the
  lead's assumptions, put to the operator on 2026-12-21.
- **Delivery.** It ships first, as its own PR, and closes issue #1048 and #946's copy case; `env`
  then reads a durable binding. #946's other case, a named template gone from config, is not this
  design's and stays with that issue.

## Composing

One reader replaces the live resolution at every composition site: given the launch context, it
returns each scope's applied table, decoded from its record. Both the secret collection
(`SecretTarget`, `secrets/orchestration.py:72-98`) and `compose_env` are built from that one result,
so the needed-secret set and the composed set keep agreeing, and `compose_env`'s drift check still
holds.

- **Under the lock.** The records join `recheck.layer_inputs`, which already holds what every
  environment composed for its entities reads, so every command that compares it under its lock set
  refuses, as for a moved binding, if an apply changed a record in between. `vm shell` and `exec`
  and `agent shell` and `exec` hold no set across composition and compose from their one read.
- **Secrets.** Resolution is unchanged: from the configured sources, carried in the request, at the
  point each command resolves today, most before any lock and the runtime families under their
  sanctioned final sets. Reading records instead of live templates moves no resolution. A recorded
  secret whose declaration has since been removed from config is still resolved by name. If its
  source no longer supplies it, the resolution error is unchanged; the pending warning, which shell,
  exec and session launch give before resolving, has already reported the scope's pending removal
  and its remedy, and describe names the variable.
- **Harness setup, readiness and artifacts.** Setup's inputs (`harness_setup/inputs.py:55-129`), its
  readiness check, artifact routing and artifact inspection all read applied tables, so setup's
  declaration hash only moves when applied `env` moves, and an unapplied edit neither marks setup
  stale nor blocks a launch.
- **Consoles.** Panes and the admin shell compose from the applied records of the VM, workspace and
  admin or agent, as today without session scope. A pane opened after an ancestor is re-applied can
  differ from its session's own launch; that is reported nowhere and is documented as console
  behavior.
- **Attach.** `session attach` and `console attach` still compose nothing (ADR 0013, Negative 1).

## Sessions

A session is its own scope, applied at launch (R1). Each launch records the session's whole applied
declaration as its component, like any scope's, keeping even the identity keys a launch discards,
since harness setup's declaration hashes the whole table and artifact evidence rebuilt from the
record must match what launch captured. Beside it, **ancestors** lists every variable an ancestor
won with, with its scope, declaring layer and content. Each comparison reads one part (R6):

- **Pending.** A session whose own declaration changed since launch is pending in its `env`
  comparison, the same comparison as any scope's: its declared table against its component.
  `agw session restart` applies it.
- **Stale (R6).** Reserved for ancestors' applied `env` changing under a running session. Describe
  recomposes from the ancestors' current applied records plus the session's component, connecting to
  nothing and resolving no secret. If the ancestors' winners differ from the recorded ones, the
  running session is stale, naming each variable, with `agw session restart` as the remedy. A
  stopped session is not reported stale: its next start applies everything. A session with an
  ancestor that has no record reads as not recorded, naming each such ancestor's apply command,
  before and after the fallback's removal in 0.23.0 alike: a change to a scope never applied is not
  reported as stale until it is applied, and since nothing reports staleness today, nothing is lost.

The two words stay distinct in every output.

## Pending changes

A scope's `env` is **pending** when its declared references differ from its applied record (R5),
through `applied_set.compare`, from the declarations and records alone.

- **Inspection.** `vm describe`, `agent describe`, `workspace describe` and `session describe` add
  an `env` comparison per component beside the `files` one: matching or drifted, naming each added,
  changed and removed variable and the remedy. A session's stale report is a separate `launch-env`
  comparison, so pending and stale stay distinct within describe's existing states. No describe
  prints a secret value or resolves one.
- **Warning.** Every site that composes env warns once per pending scope and kind, through
  `warn_pending`, giving the counts of added, changed and removed variables and the remedy; describe
  names them. One shared function resolves each composed scope's declaration once and runs both the
  `files` and the `env` comparison, replacing the `files` call already at each site. Agent create
  and reinit, and workspace create, compose the VM's `env` into setup, so they warn for it too. A
  batch's coordinator warns and its workers stay silent.
- **Remedy.** One function names it for both kinds. VM and admin: `agw vm reinit`. Agent:
  `agw agent reinit`. Workspace: `agw workspace repair`. Session: `agw session restart`.

A secret rotated under the same name, a changed secret-source chain, or a changed interpolation
context is not pending (R4): the reference is unchanged, and the next launch resolves the new value.

## `env show`

By default `env show` shows what a launch in the given context would get from the applied records:
each variable, its winning scope and declaring layer, and a mark on its row when that value has a
pending change. Below that, each scope's own status (its pending additions, changes and removals, or
never applied) shows whatever wins, so an addition or a change to a shadowed variable is still
visible. For a session it previews the next launch, which applies the session's current declaration
over its ancestors' records; describe reports what the running session has. A flag shows the
declared values instead. Secret values stay redacted unless `--resolve`, which resolves through the
source chain as today. `env show` takes its winners from the same applied result a session's launch
record is built from, replacing its own merge (`env/show.py:390-416`), so the two cannot disagree.

## Upgrade

A migration runs without the config registry, so it cannot honestly record what a scope applied, and
the applied-state rules forbid a synthesized record (`db/README.md`). R8 is met instead by a
fallback with a fixed end:

- **A scope with no `env` record composes from its live declarations,** exactly as today, each site
  keeping its own tolerance of a workspace binding that does not resolve. It keeps each variable's
  declaring layer, from the live resolution's provenance, and is never pending (there is nothing to
  compare), and describe and `env show` label it "env never applied" with its remedy. `agw doctor`
  lists such VMs, workspaces and agents; a session's scope is applied at every launch, so sessions
  are not listed. A session launched over such a scope records those variables with those layers, so
  its record stays whole through the upgrade.
- **Any apply records it,** after which the scope is declarative for good.
- **The fallback is removed in 0.23.0** (the operator's 2026-12-20 ruling), after which an
  unrecorded scope refuses to compose, naming its remedy. Until then this is a known half-migrated
  state, kept visible by the label and the doctor check, and the fallback lives in one module so its
  removal is one small change.

Treating an absent record as an empty set was rejected: it would strip `env` from every existing
instance at upgrade.

## Collateral

- `cli/README.md` and the `concept-templating` and `concept-secrets` guide topics, which teach
  `env`: when an `env` change takes effect, pending and stale, and the remedies.
- An upgrade guide entry: `env` edits now wait for the scope's apply.
- `db/README.md`: the `env` slice, and its evidence wording qualified for a slice that is authority
  for composition.
- The sample config's `env` comments.
- `docs/guides/idempotency.md`, beside its declared-files section.
- For the first PR, `cli/command-reference.md`'s `workspace copy` text (`:1131-1137`) and its
  `workspace list` and `describe` JSON contract (`:394-399`, with the instance-state `selection`
  shapes at `:310` and `:323`), where a null `template` or `selection` now means no template, and an
  upgrade guide entry: existing copies show no template, in JSON as null, and where a template named
  `copied` is or was declared, the repair consequence the migration bullet states.
- An ADR recording that operations compose `env` from applied records, so the slice is authority
  rather than evidence alone, and that authored plaintext rests in the state database because
  plaintext `env` is not sensitive; ADR 0013's amendment already says it holds for `env`.

## Delivery

Two implementation PRs after the design merges. The first gives copies
[no template](#workspaces-with-no-template), with its migration. The second is all of `env`, since
composing from records without writing them, or writing them without composing from them, is useless
and misleading on `main`:

- the `env` slice, its codec, backup and doctor support, and the session kind's new key;
- the writes in every verb of R1, including batch and nested creates;
- the reader at every composition site, the secret collection from it, and harness setup's inputs;
- the session launch record and its pending and stale comparisons;
- the pending comparison and warning, describe and `env show`;
- the upgrade fallback, its label and the doctor check;
- collateral.

The LLD settles the record payload, the reader's interface, each site's insertion point and lock,
and the re-check, citing the code at HEAD.
