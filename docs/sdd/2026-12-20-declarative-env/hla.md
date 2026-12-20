# Declarative env: high-level architecture

Status: draft. The [FRD](./frd.md) is accepted (2026-12-20). "Today" below describes the code at
`44da527f7`; paths are under `cli/agentworks/`.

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
  `agent shell` and `exec` (`agents/manager/access.py:186,290`), session create, start and restart
  (`sessions/manager/_env.py:361-427`), console panes and the console's admin shell
  (`sessions/multi_console/secrets_env.py:323,339,362`), and harness native setup
  (`harness_setup/inputs.py:94-100`). Harness readiness, artifact routing and artifact inspection
  read the same live tables, and `env show` merges them without composing (`env/show.py:122`).
- **Secrets.** A command collects the secret names its targets need
  (`secrets/orchestration.py:163`), resolves them once before its lock, re-checks under the lock
  (`orchestration.py:135`), and sends the values inside the request on SSH stdin (ADR 0013, ADR
  0026). `compose_env` raises if a secret it meets was not pre-resolved (`env/compose.py:68-74`),
  which keeps the collected set and the composed set from drifting apart.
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
  decl["declared env<br/>(templates + instance spec)"] -- "vm create/reinit<br/>agent create/reinit<br/>workspace create/repair<br/>session launch" --> rec["applied env record<br/>(references)"]
  rec -- "compose at each launch" --> req["request env<br/>(secrets resolved now)"]
  decl -. "compare" .-> pend["pending (describe, env show, warning)"]
  rec -. "compare" .-> pend
  rec -. "recompose" .-> stale["session stale (describe)"]
```

## The applied record

A new applied-state key, `env`, valid for VM, workspace, agent and session owners (the session kind
gains it beside its two existing keys, `db/instance_state.py:89`). Like every applied slice it is
evidence: absent means never applied, and deleting the owner removes it.

Its payload, per component, lists each variable with:

- the declaring layer, template or instance spec, as `files` records it;
- its content: `{plaintext: <authored text>}` or `{secret: <name>}`.

**Why authored plaintext, not a digest.** For `files` the record is evidence of what was written;
here it is what every launch composes from, so it must carry the text. The text is stored
unrendered, so `${agw:NAME}` still renders per launch (for example a session's own name). This puts
template-authored plaintext in the local state database and in `vm backup`, where until now only an
instance spec's `env` rested verbatim and harness setup deliberately kept a digest of literal values
(`db/README.md:123`). R3, as accepted, takes that trade; the new ADR records it.

**Why only the secret's name (R3).** No value, no digest and no source binding. The secret source is
chosen per command from the configured chain; pinning it would turn a source reconfiguration into a
pending change, which R4 rules out.

Components follow the existing owners: the VM's slice carries `vm` and `admin`; the workspace's,
agent's and session's carry one each. A session's slice also carries its **launch set** (below).

The comparison projects each entry to a hashable reference: plaintext to the sha256 of its authored
text, a secret to its name. That is the projection harness setup already records, so the two agree
by construction.

## Applying

Each verb in R1 writes its scope's component from the declarations it resolved, with the rest of its
setup and under the same lock set, which adds no lock entities (R9):

| Verb                                   | Writes                         | Lock set (unchanged)           |
| -------------------------------------- | ------------------------------ | ------------------------------ |
| `vm create`, `vm reinit`               | `vm` and `admin`               | the VM, exclusive              |
| `agent create`, `agent reinit` (batch) | the agent                      | the agent's account, exclusive |
| `workspace create`, `workspace repair` | the workspace                  | the workspace, exclusive       |
| `session create`, `start`, `restart`   | the session and its launch set | the session, exclusive         |

- **When in the operation.** Harness setup's inputs are prepared before the lock, from the same
  declarations the operation records, so setup is declared against the `env` the operation applies,
  never against an unapplied edit. On a create the record is written with the new owner's row.
- **Batch.** Each `agent reinit` worker writes its own agent's record under its own lock; the
  coordinator's pending warning compares against applied records.
- **Nested creates.** A workspace or agent created inside `session create` (`--new-workspace`,
  `--new-agent`) records its `env` at that create, so the session's first launch composes from it.
- **`workspace copy`.** A copied workspace declares no `env` of its own, so the copy records an
  empty component, and the copy is declarative from the start.

Applying needs no guest work, but R10 keeps it inside these verbs: there is no `env`-only apply.

## Composing

One reader replaces the live resolution at every composition site: given the launch context, it
returns each scope's applied table, decoded from its record. Both the secret collection
(`SecretTarget`, `secrets/orchestration.py:72-98`) and `compose_env` are built from that one result,
so the needed-secret set and the composed set keep agreeing, and `compose_env`'s drift check still
holds.

- **Under the lock.** A site that prepares before its lock reads the records again under it and
  refuses, as other prepared inputs are re-checked (`recheck.py`), if an apply changed them in
  between.
- **Secrets.** Resolution is unchanged: per command, from the configured sources, before any lock,
  carried in the request. A recorded secret whose declaration has since been removed from config is
  still resolved by name. If its source no longer supplies it, the pending warning, which shell,
  exec and session launch give before resolving, has already named the removal and its remedy; the
  resolution error itself is unchanged.
- **Harness setup, readiness and artifacts.** Setup's inputs (`harness_setup/inputs.py:55-129`), its
  readiness check, artifact routing and artifact inspection all read applied tables, so setup's
  declaration hash only moves when applied `env` moves, and an unapplied edit neither marks setup
  stale nor blocks a launch.
- **Consoles.** Panes and the admin shell compose from the applied records of the VM, workspace and
  admin or agent, as today without session scope. A pane opened after an ancestor is re-applied can
  differ from its session's own launch set; that is reported nowhere and is documented as console
  behavior.
- **Attach.** `session attach` and `console attach` still compose nothing (ADR 0013, Negative 1).

## Sessions

A session is its own scope, applied at launch (R1). Each launch writes two things in the session's
slice:

- its own `session` component, the session template's `env` as declared at launch;
- its **launch set**: the composed result as references, per variable the winning scope, the
  declaring layer and the content reference. Identity variables are managed and not recorded.

**Stale (R6).** Describe recomposes the launch set from the ancestors' current applied records plus
the session's own component, connecting to nothing and resolving no secret. If it differs from the
recorded launch set, the session is stale, naming each variable, with `agw session restart` as the
remedy. A session whose own declaration changed since launch is **pending** in its own component,
and the same restart applies it. The two words stay distinct in every output.

## Pending changes

A scope's `env` is **pending** when its declared references differ from its applied record (R5),
through `applied_set.compare`, from the declarations and records alone.

- **Inspection.** `vm describe`, `agent describe`, `workspace describe` and `session describe` add
  an `env` comparison per component beside the `files` one: matching or drifted, naming each added,
  changed and removed variable and the remedy. A session's stale report is a separate `launch-env`
  comparison, so pending and stale stay distinct within describe's existing states. No describe
  prints a secret value or resolves one.
- **Warning.** Every site that composes env warns once per pending scope, through `warn_pending`,
  next to the `files` call already there. Agent and workspace create and reinit compose the VM's
  `env` into setup, so they warn for it too. A batch's coordinator warns and its workers stay
  silent.
- **Remedy.** VM and admin: `agw vm reinit`. Agent: `agw agent reinit`. Workspace:
  `agw workspace repair`. Session: `agw session restart`.

A secret rotated under the same name, a changed secret-source chain, or a changed interpolation
context is not pending (R4): the reference is unchanged, and the next launch resolves the new value.

## `env show`

By default `env show` shows what a launch in the given context would get from the applied records:
each variable, its winning scope and declaring layer, and beside it any pending change. A flag shows
the declared values instead. Secret values stay redacted unless `--resolve`, which resolves through
the source chain as today. `env show` takes its winners from the same applied result the launch set
is built from, replacing its own merge (`env/show.py:390-416`), so the two cannot disagree.

## Upgrade

A migration runs without the config registry, so it cannot honestly record what a scope applied, and
the applied-state rules forbid a synthesized record (`db/README.md`). R8 is met instead by a
fallback with a fixed end:

- **A scope with no `env` record composes from its live declarations,** exactly as today. It is
  never pending (there is nothing to compare), and describe and `env show` label it "env never
  applied" with its remedy. `agw doctor` lists such scopes.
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
- `db/README.md`: the `env` slice.
- The sample config's `env` comments.
- `docs/guides/idempotency.md`, beside its declared-files section.
- An ADR recording that operations compose `env` from applied records, and ADR 0013's note that it
  still holds for `env`.

## Delivery

One implementation PR after the design merges, since composing from records without writing them, or
writing them without composing from them, is useless and misleading on `main`:

- the `env` slice, its codec, backup and doctor support, and the session kind's new key;
- the writes in every verb of R1, including batch and nested creates;
- the reader at every composition site, the secret collection from it, and harness setup's inputs;
- the session launch set and stale comparison;
- the pending comparison and warning, describe and `env show`;
- the upgrade fallback, its label and the doctor check;
- collateral.

The LLD settles the record payload, the reader's interface, each site's insertion point and lock,
and the re-check, citing the code at HEAD.
