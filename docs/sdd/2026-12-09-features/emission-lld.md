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

- Env names are valid env var names and not `AGENTWORKS_*`. Values contain no NUL.
- Hint names are valid artifact entry names; hint text is bounded (16 KiB).
- No env value or hint text contains a value the operation resolved as a secret. The check uses the
  operation's redactor, so it covers every resolved secret, not only the feature's own.

A violation fails that feature's entry like any other recoverable facet failure and stores nothing.

## Storage

The feature's applied record (`feature_setup/model.py`) gains `emitted_env` and `emitted_hints`.
They are replaced when the facet completes, kept when it fails, and removed with the record at
retirement. Records on a fresh agent or workspace are buffered with the owner row, as harness
records are.

Session facets store nothing: their emission is used for that launch only.

## Emitted env

### Precedence

Within one scope, authored beats emitted. Across scopes the existing order is unchanged, so each
scope contributes one layer:

```text
vm layer        = vm emitted        < vm authored
workspace layer = workspace emitted < workspace authored
user layer      = user emitted      < user authored      (admin or agent)
session layer   = session authored                       (see below)
```

Several features on one owner emitting the same name: declaration order, later wins. The owning
operation warns, naming both features.

### One function for a live owner's scope env

No single function returns "the env of this live owner" today; about fifteen sites read
`resolve_live_template(...).env` directly. This change adds one, in `env/scopes.py`:

```python
def live_scope_env(db, kind, name, component, authored: EnvTable) -> EnvTable
```

It reads the owner's feature records, turns each emitted value into a plaintext entry, and returns
emitted entries overlaid by `authored`. Emitted values are literals, so `${agw:` is escaped to
`$${agw:` on the way in (`interpolation.py:80`); they never enter a session-scope table, so the
legacy `{{session_name}}` rewriting (`env/render.py:44`) cannot touch them.

Sites that compose env for execution or display call it for each scope they read:

- Sessions: `_resolve_session_env_scopes`, `_session_secret_target`,
  `_session_secret_target_pre_create` for owners that already exist (`sessions/manager/_env.py`).
- VM and agent exec and access (`vms/manager/_helpers.py`, `agents/manager/_common.py`), and the
  multi-console env (`sessions/multi_console/secrets_env.py`).
- Setup for descendants: the ancestor VM layer in `prepare_agent_setup` and
  `prepare_workspace_setup`, and both engines' invocation env.
- `agw env show` (`env/show.py`), which also gains the emitting feature as the source of a row.

Sites that hash declarations do not: `SetupInputs.declaration` (`harness_setup/inputs.py:102`) and
the rebuilds that compare against it (`harness_setup/readiness.py:69`, `artifacts/routing.py:185`,
`:218`, `artifacts/inspection.py`). A declaration is what the operator wrote. If emission entered
those hashes at execution but not at every rebuild, every owner would read as permanently stale;
keeping it out of all of them is the rule a test pins: applying a feature that emits env leaves the
owner's harness evidence `current`.

To keep the two uses from blurring, the harness `SetupInputs` keeps its authored `target` for
hashing and takes the emitted layer as a separate field used only by `environment()`.

### Within one owning operation

`run_feature_setup` threads env forward: each feature's invocation `environment` includes what
earlier features on this owner emitted in this run. After features finish, `apply_*` passes the
owner's emitted layer to harness setup, so integrations see it in the same operation.

### Session facet

After the session env is composed, session features run in declaration order, each seeing earlier
emission. An emitted name overrides the composed value unless the session template itself authors
that name. The result is the env the harness `start` and the pane receive.

### What does not change

A running session keeps the env it launched with, as it does when authored env changes. Removing an
activation removes its emission at the next owning operation; sessions pick that up at their next
launch.

## Emitted hints

### Joining the owner's inputs

`prepare_*` captures the owner's declared artifacts before the secret boundary
(`harness_setup/lifecycle.py:120`). After features run, `apply_*` extends that capture with one
`ArtifactContent(HINT, name, text)` per emitted hint, with `ArtifactOrigin` naming the same owner
and `producer="feature/<name>"` (`artifacts/model.py:109`; the field exists and only `"core"` is
used today). The extended capture is what `run_setup` persists and routes, so:

- Harness integrations at this owner handle or defer emitted hints exactly as declared ones.
- Descendants and sessions, which read the persisted capture (`artifacts/routing.py:299`), resolve
  routes to emitted hints.
- In the buffered create path the extended capture is the one written with the owner row
  (`agents/realize.py:189`, `workspaces/realize.py:182`).

Emitted hints come from the feature records, not from this run's return values alone, so a feature
that failed this run still contributes its last recorded hint, consistent with env.

### Consequences handled

- **An owner with only features.** `_needed` (`harness_setup/lifecycle.py:64`) must return true when
  the owner has feature activations or records, or a feature-only owner gets no capture and its
  hints route nowhere.
- **Freshness.** `declaration_digest` (`artifacts/state.py:63`) hashes declared specs only and stays
  that way. Every owning operation recaptures and features run in every owning operation, so
  emission is rebuilt each time and needs no digest.
- **Name collisions.** A declared hint with the same name replaces the emitted one through the
  existing replacement record (`artifacts/capture.py:117`), which reports it.
- **Retirement.** A hint that stops being emitted is absent from the next capture and is retired by
  the receiving integrations as a removed declaration is.
- **Inspection.** `agw artifact show` labels an entry by producer. Without that, an emitted entry
  would print as a direct declaration, or as a removed one (`artifacts/inspection.py:331`, `:456`).

### Session facet

`prepare_session_artifacts` captures the session's declared artifacts and then joins ancestor routes
(`artifacts/session.py:81-82`). Hints emitted by session features are added to that capture between
the two steps, so routing, the session context, staging and the stored capture all see them.

### Other artifact types

The mechanism appends captured content to an owner's inputs and is not specific to hints. Rules,
skills, agents and MCP servers need sources, packaging and validation that a returned string does
not carry; they are not built here.

## Tests

- Env emitted at each of vm, user and workspace reaches a later feature and a harness integration in
  the same operation, a session launched afterwards, `agw env show` with its source, and exec.
- Authored beats emitted at the same scope; an inner scope beats an outer one either way.
- Emitting does not change any owner's harness setup evidence status.
- A secret value in an emission is refused and nothing is stored.
- A hint emitted at the user facet is delivered by a shell integration at that user, and routed to
  the session when no integration is active there.
- Retiring the activation removes the env and the hint at the next owning operation.
