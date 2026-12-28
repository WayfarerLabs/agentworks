# Emission low-level design

How a feature facet hands env and hints back to its scope (FRD R8). Paths are under
`cli/agentworks/` at `d2343d398`.

## What a facet returns

```python
@dataclass(frozen=True)
class FeatureEmission:
    env: Mapping[str, str] = field(default_factory=dict)
    hints: Mapping[str, str] = field(default_factory=dict)  # name -> text
```

Core validates an emission at the boundary where it arrives from feature code, before storing it:

- Env names pass the rule authored env names pass (`env/entry.py:25-31`), are not `AGENTWORKS_*` and
  are not the reserved `_AGW_` names a launch refuses (`sessions/manager/_env.py:383-392`). Name and
  value pass the request envelope's own check (`execution/envelope.py:181-191`), so an emission that
  is stored can always be delivered.
- No env value equals one of the activation's own secrets, those of its private `env` and `files`
  included. This is an exact comparison, and it catches one mistake: handing back a secret the
  feature was given. The operation's other secrets are not compared, because an operator may keep as
  a secret something a feature legitimately emits, such as a tenant ID. It cannot see a token the
  tool minted. A hint is held to the same equality: one whose name or whose whole text equals such a
  secret is refused. Hint text is otherwise not scanned, because substring matching against prose
  refuses legitimate text. That emitted values and hints carry no credential is the author's
  contract, stated in the feature README and review-enforced.
- Hint names are valid artifact entry names; hint text is non-blank UTF-8 without NUL, bounded (16
  KiB), and stored with its line endings normalized as a declared hint's text is captured.

A violation fails that feature's entry like any other recoverable facet failure and stores nothing.

For a failure's text to be redacted, the operation's redaction set must hold every resolved value
whenever features are prepared. Today it is built only when harness inputs exist
(`agents/realize.py:126-128`, `workspaces/realize.py:137`, `vms/manager/reinit.py:378`); the feature
kind's change makes it unconditional.

## Storage and lifetime

The feature's applied record carries `emitted_env` and `emitted_hints`. Each field arrives with the
change that consumes it, defaulted, so a record written before then still decodes; until core
consumes a part of an emission, it refuses a non-empty one loudly instead of dropping it. The
payload version rises with each field (`emitted_env` is version 2, `emitted_hints` version 3), and
every earlier version stays readable, so a release from before the field refuses the newer record as
unsupported instead of misreading it.

- **Success** replaces the record's emission with what the facet returned, including when the facet
  reported an entry incomplete and still returned.
- **Failure** keeps the record's previous emission (an assumption awaiting the operator), with two
  exceptions: a feature that keeps scope files and whose config changed
  ([`files-lld.md`](files-lld.md)), and secret names its activation no longer holds
  ([below](#emitted-env-that-names-a-secret)). The record shows incomplete. The residual risk is a
  facet that failed after changing state: its old emission may describe something no longer true
  until the owner is repaired.
- **Retirement** clears the record's emission before the retire operation runs, so a retirement that
  stays pending never keeps emitting.
- **Workspaces** have no reinit, so a workspace facet's emission is fixed at creation for the life
  of the workspace.
- **Session facets** have no record. Their env is used for that launch only; their hints are stored
  where the session's other artifact inputs are, in the session's capture.

Records are rewritten in the owner's current declaration order on each apply, so "later in
declaration order wins" is also the order a later reader sees.

## Emitted env

### One rule for where emission is visible

**Everything that describes what the operator wrote reads authored env only. Emission is overlaid
where env is composed into values, where the secrets for that are collected, and in
`agw env show`.**

A `SecretTarget` (`secrets/orchestration.py:70`) is used for three things that must all describe
what the operator wrote: declaration hashes that decide whether setup evidence is stale
(`harness_setup/inputs.py:102-129`, also reached for sessions through `artifacts/session.py:121`,
`:186`), secret collection before the boundary, and placeholder validation. Mixing emission into a
target breaks each of them:

- Hash rebuilds read authored env (`harness_setup/readiness.py:159`, `artifacts/routing.py:645`,
  `artifacts/inspection.py:190`), so a target carrying emission would make every owner under it read
  as stale.
- An emitted literal that shadows an authored secret would remove that secret from collection; if
  the emission is gone by the time env is composed, `compose_env` raises for an unresolved secret
  (`env/compose.py:66-75`) in the middle of the operation.

So a target's authored tables never hold emission, and the cost is stated: a secret that an inner
emitted literal shadows is still resolved, and may prompt, although its value is not used.

Accepted consequence: when an ancestor's emission changes, descendants' harness evidence stays
`current` even though their integrations ran with the old value, as it does today for nothing else.
Declaration evidence answers "did the operator's declaration change", and emission is not a
declaration.

### Precedence

Within one scope, authored beats emitted. Across scopes the existing order is unchanged, so each
scope contributes one layer:

```text
vm layer        = vm emitted        < vm authored
workspace layer = workspace emitted < workspace authored
user layer      = user emitted      < user authored      (admin or agent)
session layer   = session authored
```

An authored entry wins whether it is a literal or a secret. An emitted value at an inner scope
replaces an authored one at an outer scope, as an inner authored value would. `agw env show` shows
which won; nothing else reports it.

Several features on one owner emitting the same name: declaration order, later wins, and the owning
operation warns, naming them. It warns only when the collision is new or its emitters or their order
changed since the owner's previous records, and also when the operation then aborts; `agw env show`
shows which feature's value is in use.

### Composition

`compose_env` (`env/compose.py:38`) gains the emitted layers as a parameter: one map per scope
(`EmittedEnv` in `env/merge.py`: `vm`, `workspace`, and `user` for the admin or the agent). It
merges authored entries as today, then decides each name's winner by the ladder above. An emitted
winner is used as is: emitted values are never interpolated, so there is nothing to escape, and they
are never in the session table, so legacy `{{session_name}}` rewriting (`env/render.py:43-50`)
cannot reach them.

`env/scopes.py` holds the readers, all over the owners' feature records:
`emitted_scope_env(db, kind, name, component)` returns one owner component's emitted map;
`emitters(db, vm=, workspace=, agent=)` returns, per layer of one shell, the record that wins each
name; `emitted_env` with the same arguments returns those layers as values. `agent` is required, so
a site states whether it composes for an agent or the admin. Sites that compose call them for the
live owners they read:

- Session launch (`_resolve_session_env`, `sessions/manager/_env.py:327`).
- VM and agent exec and shell (`vms/manager/exec.py`, `agents/manager/access.py`) and multi-console
  pane env (`sessions/multi_console/secrets_env.py`, the compose sites only).
- Both setup engines' invocation env (below).
- `agw env show` (`env/show.py`), which gains the emitting feature as a row's source.

### An unreadable record

A feature setup slice that is malformed or written by a newer release raises a `StateError` that
names the owner; the malformed case points at `agw doctor`. Every site that composes for execution
fails closed on it: a session, exec, shell or pane does not run without env its owner's setup relies
on. `prepare_agent_setup` and `prepare_workspace_setup` read the VM's emission, so an agent or
workspace create refuses an unreadable VM slice before any remote mutation; apply reads it again
under the lock. `agw env show` degrades instead: it reads the records once, and on an unreadable one
shows authored env alone with a warning naming the owner.

### Accepted limits

Emitted env has the bounds authored env has and no more. Each entry must fit a request, but there is
no bound on an owner's total emission. A stored emission is checked for name shape when its record
is decoded and is not otherwise re-validated when it is composed.

### Within one owning operation

`run_feature_setup` threads env forward. Feature `i` sees the emission of features declared before
it on this owner: this run's value for one that succeeded, the kept record for one that failed. It
never sees a later feature's emission from a previous run, so two identical runs behave alike.

The harness `SetupInputs` keeps its authored `target`, and its `environment()` takes the emitted
layers as an argument (the feature `FeatureInputs.environment()` does too), so the prepared inputs
stay what was captured before the secret boundary. Ancestor maps are read from records at apply,
under the owner's lock; the owner's own map is what this run's features produced. In
`apply_vm_setup`, the admin item's VM layer is the VM facet's emission from the same run, read from
the records that run just wrote. A retire operation sees every desired feature's emission.

### Session facet

After the session env is composed, session features run in declaration order, each seeing earlier
emission. An emitted name overrides the composed value unless the session template itself authors
that name. The result is the env the harness `start` and the pane receive. It is not stored, so
`agw env show --session` shows the session's env without it; the guide says so.

### What does not change

A running session keeps the env it launched with, as it does when authored env changes. Removing an
activation removes its emission at the next owning operation; sessions pick that up at their next
launch.

## Emitted env that names a secret

A feature may hand on a secret it was given, by name. `FeatureEmission.env` then maps a name to
either a string or a `SecretEnvEntry`, the secret arm a scope's `env` block uses (`env/entry.py`).

- **Acceptance.** The secret must be one that a config field outside the private `env` and `files`
  names (`Feature.shareable_secret_names()`), so what an operator declares private stays private: a
  feature hands on only what the operator gave it. A workspace facet may not name one: nothing runs
  it again, so retiring that secret would stop every session there with no repair. A string equal to
  one of the activation's own secrets is still refused, and the error now says to name the secret
  instead.
- **Storage.** The record holds `{"secret": <name>}`, under a new payload version. Never a value,
  and no source: each launch resolves the current value, so rotation needs no reinit.
- **Collection.** A `SecretTarget` keeps its authored tables and gains the emitted layers beside
  them. Its declaration view (`effective_env`), which hashes and placeholder validation read, stays
  authored only. Its secret names become those of the authored winners and of the emitted entries
  that win, and `compute_needed_secrets` and `require_targets_resolved` read that. `compose_env`
  takes the emitted layers from the same place, so the collected set and the composed set cannot
  drift.
- **When a record changes in between.** An emitted secret that was not resolved means the record was
  rewritten after the command collected its secrets. That is a conflict, not the drift bug an
  unresolved authored secret is: `compose_env` refuses with `StateConflictError`, asking to run the
  command again. Commands that rebuild their targets under the lock refuse earlier, before their
  first change, through `require_targets_resolved`. `recheck.layer_inputs` does not change: adding
  emission there would make a reinit refuse the records it has just written, and would refuse
  changes that need no new secret. Shell and exec, which hold no lock across composition, collect
  and compose from one read.
- **Setup.** An owner's prepare collects the secrets its ancestors' emission names, and never its
  own previous emission's. Resolution is all or nothing and comes first, so collecting those would
  let a retired secret block the one command that replaces the record. A failed feature therefore
  keeps only those of its emitted secret names that its current config still names outside the
  private `env` and `files`, whose values the operation has resolved. Two consequences:
  - `vm reinit` prepares the VM and its admin together, and the VM's record is one the command is
    about to replace. So the admin's plan collects nothing from it. The admin composes with what the
    VM's features emit in the same run, whose secrets the VM's plan has already registered.
  - The owner's previous emission is left out of deciding which entry wins as well. Otherwise an old
    literal could hide an ancestor's secret at collection that the first feature, which runs without
    that literal, then needs.
- **Setup conflicts are found before the first change.** Agent create, agent reinit (single and
  batch) and workspace create rebuild their setup plan's target under the lock with their ancestors'
  current emission, and call `require_targets_resolved` before they change the VM. Without that, a
  `vm reinit` that finished during a secret prompt would be noticed only once the account existed.
- **A secret no longer declared** resolves by name through the configured sources, under the secret
  kind's rule for undeclared names, and fails as an unresolvable secret does.
  `compute_needed_secrets` always accepts emitted names, so no collection site passes a flag for
  them. The prompt and the failure name the emitting owner, the variable and the reinit that
  replaces the entry.
- **Inspection.** `agw env show` shows the emitting feature and redacts the value, as for an
  authored secret.

## Emitted hints

### Joining the owner's inputs

`prepare_*` captures the owner's declared artifacts before the secret boundary
(`harness_setup/lifecycle.py:120`). After features run, `apply_*` builds an extended capture: the
declared capture plus one `ArtifactContent(HINT, name, text)` per emitted hint, with
`ArtifactOrigin` naming the same owner and `producer="feature/<name>"`. The origin check and the
codec already accept a producer other than `"core"` (`artifacts/state.py:47-60`,
`artifacts/codec.py:63`), and identity excludes the producer (`artifacts/model.py:157-170`), so
identities, recorded inputs and routing stay consistent provided **the extended capture is the one
persisted**:

- `run_setup` receives it as the inputs' snapshot, persists it and routes from it.
- `apply_*` returns the capture it used together with the setup state, and the buffered create paths
  persist that returned capture with the owner row. Today they write the snapshot prepared before
  the boundary (`agents/realize.py:189-194`, `workspaces/realize.py:182-190`), which would leave a
  new agent's record naming a hint its capture lacks.

Harness integrations at the owner then handle or defer emitted hints as declared ones, and
descendants and sessions resolve routes to them from the persisted capture
(`artifacts/routing.py:92`).

Hints come from the owner's feature records after this run, so a feature that failed contributes its
kept hint, consistent with env.

As built: `feature_setup/hints.py` (`capture_with_emitted_hints`) builds the extended capture in
`owner_setup/lifecycle.py` `_apply`, between the two engines. `AppliedSetup.capture` carries it
back, and `persist_buffered_setup` writes that one. The extended capture is checked against the
capture codec before harness setup runs; one that cannot be persisted aborts the operation with an
error naming the owner. Nothing new is read from persisted state to build it: the records are the
ones this run's feature engine returned.

An operation that stops between the feature records and harness setup leaves a capture older than
the records. So a read of the stored capture for routing or inspection (`artifacts/routing.py`
`_stored_capture`) leaves out an emitted hint unless its feature's record still emits that name with
that text. The stored capture itself keeps it: harness setup uses it to tell which placed files are
the owner's own to remove. A session's capture is read as stored, since a session keeps no feature
records. The capture holds only the winner of two features' hints of one name, so withdrawing the
winner leaves that name out until the next reinit.

### Consequences handled

- **An owner with only features.** `_needed` (`harness_setup/lifecycle.py:64`, now `_plan` in
  `owner_setup/lifecycle.py`) returns true when the owner has feature activations or records;
  otherwise a feature-only owner gets no capture and its hints route nowhere. Consequence: such an
  owner keeps a capture, empty once its last activation is retired, and so keeps preparing a harness
  part with nothing in it, as an owner whose last declared artifact was removed does.
- **Freshness.** `declaration_digest` (`artifacts/state.py:63`) hashes declared specs only and stays
  that way. Every owning operation recaptures and features run in every owning operation, so
  emission is rebuilt each time.
- **Name collisions.** A declared hint of the same name wins. Declared replacements are computed
  inside capture (`artifacts/capture.py:120-128`), before emission exists, so the append step has
  its own code: it drops the emitted entry and attaches a replacement record to the declared one.
  That replacement is silent: it is the operator deliberately overriding the feature. Between two
  features of one owner emitting the same name, the later in declaration order wins and keeps a
  replacement record of the earlier, and the operation warns when their texts differ, because that
  is an accidental collision that drops one feature's hint. A replaced emission is labeled by its
  producer wherever a replacement is printed (`ArtifactOrigin.declaration_label`).
- **Stable text.** A hint's text is part of its identity, so a hint whose text changes between runs
  makes descendants that delivered the old text read stale, as a changed declared hint does. The
  author contract therefore requires text derived from config, not from per-run output.
- **Bounds.** One emission holds at most 64 hints (`MAX_EMITTED_HINTS`), refused at acceptance so
  that too many fails only that feature's entry. The join still checks the whole capture against the
  codec and fails the operation, naming the owner, if it cannot be persisted. A stored record's
  hints are held to the same count, non-blank text and 16 KiB on decode, so a damaged record reads
  as malformed evidence pointing at `agw doctor`.
- **Retirement.** A hint that stops being emitted is absent from the next capture and is retired by
  the receiving integrations as a removed declaration is.
- **Inspection.** `agw artifact show` labels an entry by producer. Without that, an emitted entry
  prints as a direct declaration, or as a removed one (`artifacts/inspection.py:331`, `:456`). An
  emitted entry prints as `feature/<name>/<entry>` with the state `emitted`, and the JSON projection
  carries `producer` on every artifact.

### Session facet

A launch captures the session's declared artifacts before its features run.
`prepare_session_artifacts` then adds the hints those features emitted to that capture and joins
ancestor routes, so routing, the session context, staging and the stored capture all see them.

### Other artifact types

The mechanism appends captured content to an owner's inputs and is not specific to hints. Rules,
skills, agents and MCP servers need sources, packaging and validation that a returned string does
not carry; they are not built here.

## Tests

- Env emitted at each of vm, user and workspace reaches a later feature and a harness integration in
  the same operation (including the admin item seeing the VM facet's), a session launched
  afterwards, exec, and `agw env show` with its source.
- Authored beats emitted at the same scope, literal or secret; an inner scope beats an outer one
  either way.
- Emitting leaves harness evidence `current` for the owner, its descendants and a session.
- An authored secret shadowed by an inner emitted literal is still resolved, and composition
  succeeds after that emission is removed.
- An env value equal to one of the activation's own secrets, a reserved name, and an oversized value
  are each refused and nothing is stored.
- A hint emitted at the user facet on agent create is in the persisted capture, is delivered by a
  shell integration at that user, and is routed to the session when no integration is active there.
- Retiring the activation removes the env and the hint at the next owning operation.
