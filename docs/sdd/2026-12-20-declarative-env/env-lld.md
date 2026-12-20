# Declarative env: low-level design

Status: draft. Builds on the accepted [FRD](./frd.md) and the [HLA](./hla.md). Code citations are
`file:line` under `cli/agentworks/` at `867cf42bf`, whose code is `44da527f7`'s, unless a path says
otherwise.

## 1. Modules

| Module              | Holds                                                                                                |
| ------------------- | ---------------------------------------------------------------------------------------------------- |
| `env/record.py`     | the `env` payload codec: `EnvRecord`, `RecordedVar`, `LaunchVar`, `EnvReference`, `env_reference`    |
| `env/applied.py`    | `ScopeTable`, `planned_table`, `EnvScopes` and the reader `applied_scopes`                           |
| `env/unrecorded.py` | the upgrade fallback alone: `unrecorded_table`, removed in 0.23.0 ([section 6](#6-upgrade))          |
| `env/inspection.py` | the describe comparisons, the session's launch comparison and the pending-change warning             |
| `applied_set.py`    | unchanged: `compare` and `warn_pending` take `env`'s projection as they take `files`' (`:33`, `:42`) |

`env/show.py` keeps the command; `recheck.py` gains `env_inputs` and `require_env_unchanged`
([section 5](#5-composing)). Nothing in `env/` imports `declared_files`.

## 2. The applied record

### Key and payload

`AppliedStateKey.ENV = "env"` joins the enum (`db/instance_state.py:37-44`) and every kind's set in
`_APPLIED_KEYS_BY_KIND` (`:65-89`); the session kind gains it beside its two keys (`:89`). No
migration: `instance_records.record_key` is free text (`db/migrations.py:813`), and an absent slice
is what an existing instance already has. Payload version 1:

```json
{
  "components": {
    "session": {
      "entries": [
        {
          "key": "NPM_TOKEN",
          "declared_by": { "kind": "session-template", "name": "dev" },
          "content": { "secret": "npm-token" }
        },
        {
          "key": "TOOL_HOME",
          "declared_by": { "kind": "session", "name": "build" },
          "content": { "plaintext": "${agw:user_home_dir}/.tool" }
        }
      ]
    }
  },
  "launch": [
    {
      "key": "EDITOR",
      "scope": "vm",
      "declared_by": { "kind": "vm-template", "name": "default" },
      "reference": { "sha256": "<64 lowercase hex>" }
    },
    {
      "key": "NPM_TOKEN",
      "scope": "session",
      "declared_by": { "kind": "session-template", "name": "dev" },
      "reference": { "secret": "npm-token" }
    }
  ]
}
```

- `components`: exactly the owner's: `vm` and `admin` for a VM, `agent`, `workspace`, or `session`.
  Unlike `files` (`declared_files/record.py:83-90`), an empty component is kept: a present record is
  what the scope applied, an empty table included, and an absent one means never applied
  ([section 6](#6-upgrade)).
- `key`: an env var name (`env/entry.py:25-31`), unique within its component.
- `declared_by`: the last layer that contributed the key, template or instance spec, as `files`
  records it ([section 3](#3-planned-components)).
- `content`: `{"plaintext": <authored text>}`, unrendered, or `{"secret": <name>}`. Never a value, a
  digest of a value or a source binding (R3).
- `launch`: a session's only, required there and refused elsewhere: the composed result of its last
  launch as references ([section 8](#8-sessions)). `scope` is the winning scope, one of `vm`,
  `workspace`, `admin`, `agent`, `session`, never both `admin` and `agent`. `reference` is the
  projection of [section 7](#7-pending-changes). Managed identity variables are not recorded.

Entries sort by key, `launch` too, so equal records encode identically.

### Codec

`env/record.py`, outside the db package as `declared_files/record.py` is:

```python
@dataclass(frozen=True)
class RecordedVar:
    declared_by: tuple[str, str]
    entry: EnvEntry                       # the authored plaintext arm or secret arm

class EnvReference(NamedTuple):           # what entries compare by
    kind: Literal["sha256", "secret"]
    value: str
    def data(self) -> JsonObject: ...     # {"sha256": hex} or {"secret": name}

@dataclass(frozen=True)
class LaunchVar:
    scope: EnvScope
    declared_by: tuple[str, str]
    reference: EnvReference

@dataclass(frozen=True)
class EnvRecord:
    components: Mapping[EnvComponent, Mapping[str, RecordedVar]]
    launch: Mapping[str, LaunchVar] | None   # a session's only

def env_reference(entry: EnvEntry) -> EnvReference: ...
def encode_env(record: EnvRecord) -> VersionedPayload: ...
def decode_env(record: AppliedStateSlice) -> EnvRecord: ...
def read_env(db: Database, kind: InstanceKind, name: str) -> EnvRecord | None: ...  # None: never applied
def write_env(db: Database, kind: InstanceKind, name: str, record: EnvRecord, *, operation: str) -> None: ...
def canonicalize_env(record: AppliedStateSlice) -> VersionedPayload: ...
```

`write_env` replaces the whole slice with `replace_applied_slices` (`db/instance_state.py:547-590`)
and never reads the old one: every verb writes the owner's complete record, a VM's two components
together, so an apply heals a record that no longer decodes.

The decoder is a trust boundary (persisted state). It checks the exact field sets above, the
components against the owner kind, each key's form and uniqueness, each `declared_by` as two
non-empty strings, `content` as exactly one of a string `plaintext` (empty allowed, as authored) or
a non-empty `secret`, `launch` present exactly for a session with each `scope` in the closed set and
not both user scopes, and each `sha256` as 64 lowercase hex digits. It builds each entry with
`EnvEntry.model_validate`, so a recorded entry is the same type composition already takes. A
different payload version raises `UnsupportedEnvVersionError(StateError)`; anything else raises
`StateError("stored env record is malformed")` naming no payload value, with the owner's apply verb
as its hint ([section 7](#7-pending-changes), Remedies).

`canonicalize_env` joins backup's per-key dispatch (`vms/backup.py:192-196`). `doctor_state.py`'s
`_report_instance_state` gains an `ENV` branch beside `FILES` (`:469-477`): `decode_env`, `OK` "env
recorded", coverage fact, and `UnsupportedEnvVersionError` joins the unsupported tuple (`:493-498`).
`db/README.md` lists the key.

## 3. Planned components

Each verb builds the component it applies from the layered resolution it already makes for `files`,
beside its `files_plan` call:

```python
def planned_table(resolution: LayeredResolution[DeclaresEnv]) -> ScopeTable: ...  # state "applying"
```

Each key's `declared_by` is the last source at `("env", key)` in the resolution's provenance, as
`files` takes it (`declared_files/prepare.py:231-235`): `env` tables merge per key with
`MergeStrategy.REPLACE` (`env/entry.py:136`), as `files` tables do. That helper moves to
`value_provenance.declaring_layer(provenance, path)` and both call it.

## 4. Applying

Each verb writes its scope's record under the lock set it already holds (R9), adding no lock entity
and holding nothing while a source prompts: every write follows the command's one resolve.

| Verb                                   | Planned beside                                                                                       | Written                                                                                                                        | Under                                          |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------- |
| `vm create`                            | `files_plan`, `vms/manager/lifecycle.py:218-219`                                                     | in the row's insert transaction, `:442-460`, both components                                                                   | vm exclusive, `:403`                           |
| `vm reinit`                            | `files_plan`, `vms/manager/reinit.py:190-191`                                                        | in `persist_declarations` (`:312-334`), whose transaction now always runs, at `:418`, before `run_initialization` (`:419`)     | vm exclusive, `:360`                           |
| `agent create`                         | `files_plan`, `agents/manager/lifecycle.py:87`                                                       | buffered: `realize_agent`'s insert transaction, `agents/realize.py:197-217`                                                    | the agent's set, `:241`                        |
| `agent reinit`, single and batch       | `ReinitCandidate.env`, beside `files` in `prepare_candidate` (`agents/manager/_reinit.py:150`)       | `execute_setup`, right after `require_prepared_setup` (`:326`), before `create_agent_on_vm`                                    | `_reinit_single.py:84`, `_reinit_worker.py:48` |
| `workspace create`                     | `files_plan`, `workspaces/manager/create.py:209`                                                     | buffered: `realize_workspace`'s insert transaction, `workspaces/realize.py:189-212`                                            | `create.py:328`                                |
| `workspace repair`                     | strict selection, beside `prepare_repair_files` (`workspaces/manager/repair.py:164`)                 | after `require_layers_unchanged` (`:181`)                                                                                      | `:174`                                         |
| `session create --new-workspace/agent` | `files_plan`, `sessions/manager/_create_build.py:172`, `:231`                                        | buffered, through the same `realize_workspace` and `realize_agent` (`_create_roll.py:77`, `:112`)                              | session create's set, `_create.py:475`         |
| `session create`                       | `layered_session`, `_create_build.py:96`                                                             | the session's insert transaction, `_create_roll.py:359-375`                                                                    | the same set                                   |
| `session start`, `restart`             | `SessionLaunchDefinition.env`, `prepare_session_definition` (`sessions/manager/_runtime.py:150-192`) | `_execute.py:304`, beside `update_session_harness_integration_state`, after teardown and before `create_tmux_session` (`:321`) | the runtime family's set                       |
| `workspace copy`                       | none                                                                                                 | an empty `workspace` component in the row's insert, `workspaces/manager/copy.py:320`                                           | copy's set                                     |

- **Creates.** A fresh agent or workspace has no row until its insert, so its record joins that
  transaction, as its `files`, setup and capture records do; a rolled-back create leaves no record.
  A VM's row exists from provisioning, and its record joins the row's own insert.
- **`vm reinit`.** `persist_declarations` is where reinit commits what it applies, after the base
  checks pass, so a contract refusal applies nothing, and the record stands if Phase B then fails,
  as the re-pointed binding does: applying `env` needs no guest work.
- **Batch agent reinit.** Each worker writes its own agent's record in `execute_setup`, the step
  single and batch reinit share, under its own lock (`_reinit_worker.py:48-49`).
- **Session create.** Its `layered_session` exists only for an overlay today
  (`_create_build.py:94`); it is resolved with provenance always and its `.value` kept as the
  template. A nested workspace or agent is recorded by its realize before the session composes
  (`_create_roll.py:266`), from the same planned table the pre-create target used
  ([section 5](#5-composing)).
- **Session start and restart.** `prepare_session_definition` resolves the template once through
  `resolve_live_template_with_provenance` (`sessions/templates.py:191`) instead of
  `_resolve_template` plus a conditional layered resolution (`_runtime.py:178-192`). A startup
  recovery that launches nothing (`_execute.py:146-183`) writes nothing.
- **`workspace repair`.** When strict selection cannot resolve the binding, the step writes nothing,
  keeps the record and warns once, as repair's files step does for `UnresolvedBinding`
  (`workspaces/files_step.py:89-92`).
- **`workspace copy`.** A copy declares nothing (`template="copied"`, no overlay), so it applies the
  empty table; without a record it would compose from the fallback until 0.23.0 and then refuse.

**Ordering with harness setup.** Setup inputs are prepared before the lock
(`harness_setup/lifecycle.py:103-198`), so nothing written under the lock can precede their capture.
The guarantee the HLA wants holds by construction instead: the owner's own scope in its inputs is
the planned table the verb writes, unchanged (`prepare_vm_setup` already takes `template.env` and
`admin.env`, `:117-130`), and an ancestor scope is the ancestor's record, read once and re-checked
under the lock ([section 5](#5-composing)). The record is written before setup runs.

## 5. Composing

### The reader

```python
type EnvScope = Literal["vm", "workspace", "admin", "agent", "session"]

@dataclass(frozen=True)
class ScopeTable:
    entries: Mapping[str, RecordedVar]
    state: Literal["applied", "applying", "unrecorded"]
    def env(self) -> dict[str, EnvEntry]: ...

@dataclass(frozen=True)
class EnvScopes:
    vm: ScopeTable
    workspace: ScopeTable | None = None
    admin: ScopeTable | None = None
    agent: ScopeTable | None = None
    session: ScopeTable | None = None

    def target(self, *, label: str | None = None) -> SecretTarget: ...
    def compose(self, values: Mapping[str, str], ctx: ResourceContext) -> dict[str, str]: ...
    def winners(self) -> dict[str, tuple[EnvScope, RecordedVar]]: ...
    def launch_set(self) -> dict[str, LaunchVar]: ...

def applied_scopes(
    db: Database,
    registry: Registry,
    vm: VMRow,
    *,
    workspace: WorkspaceRow | None = None,
    agent: AgentRow | None = None,
    admin: bool = False,
    session: SessionRow | None = None,
    applying: Mapping[EnvScope, ScopeTable] | None = None,
) -> EnvScopes: ...
```

`applied_scopes` returns each named scope's table: `applying`'s for a scope the calling operation
records itself, which needs no row (a session at launch, a nested create, an owner's setup);
otherwise its record's component, or, with no record, `unrecorded_table`'s. A record that does not
decode raises its codec error, so nothing composes from a damaged record. `admin` and `agent` are
exclusive, as `effective_env` requires (`env/merge.py:42-43`). The registry is read only by the
fallback.

`target` builds the `SecretTarget` and `compose` calls `compose_env` from the same tables, so the
collected and composed sets come from one value and `compose_env`'s drift check
(`env/compose.py:68-74`) keeps holding. `winners` applies `SecretTarget.effective_env`'s identity
discard (`secrets/orchestration.py:100-121`) and walks the ladder for each key's winning scope;
`env show` and the launch set both use it.

### Sites

Every site below replaces its live resolution of `env` with `applied_scopes`. Each keeps its live
template resolution where it still needs one, for `files`' warning and for `env`'s, and stops
reading `.env` from it.

| Site                                                                                                                | Context                                         | Commands                                                                     |
| ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- | ---------------------------------------------------------------------------- |
| `_resolve_vm_admin_env_scopes`, `vms/manager/_helpers.py:46-115`                                                    | vm, admin, workspace                            | `vm shell`, `vm exec` (`vms/manager/exec.py:119-148`, `:280-309`)            |
| `_resolve_agent_direct_env_scopes`, `agents/manager/_common.py:134-188`                                             | vm, agent, workspace                            | `agent shell`, `agent exec` (`agents/manager/access.py:161-191`, `:265-295`) |
| `_resolve_session_env_scopes`, `_session_secret_target`, `_resolve_session_env`, `sessions/manager/_env.py:134-427` | vm, workspace, admin or agent; session applying | `session create`, `start`, `restart`                                         |
| `_session_secret_target_pre_create`, `sessions/manager/_env.py:239-320`                                             | as above; a new workspace or agent applying     | `session create`                                                             |
| `_pane_secret_target`, `_resolve_pane_env`, `sessions/multi_console/secrets_env.py:46-133`, `:256-342`              | vm, workspace, admin or agent                   | console panes                                                                |
| `_admin_only_secret_target`, `_resolve_admin_env`, `secrets_env.py:136-160`, `:345-375`                             | vm, admin                                       | the console's admin shell                                                    |
| `prepare_agent_setup`, `prepare_workspace_setup`, `harness_setup/lifecycle.py:141-198`                              | vm; the owner applying                          | agent and workspace create and reinit, nested creates                        |
| `_applicable_evidence`, `harness_setup/readiness.py:106-173`                                                        | each setup facet's chain                        | setup readiness at session launch                                            |
| `_vm_inputs`, `_user_inputs`, `_workspace_inputs`, `artifacts/routing.py:605-660`                                   | each setup facet's chain                        | artifact routing                                                             |
| `_owner_inputs`, `artifacts/inspection.py:157-215`                                                                  | each owner's chain, session included            | artifact inspection                                                          |
| `_resolve_scope_envs`, `env/show.py:271-357`                                                                        | the flags' context                              | `env show` ([section 9](#9-env-show))                                        |

`_SessionEnvScopes`, `_VmAdminEnvScopes` and `_AgentDirectEnvScopes` give way to `EnvScopes`.
`SessionLaunchDefinition.env_target` (`_runtime.py:228`) becomes `env_scopes: EnvScopes`, and the
launch composes, validates (`_runtime.py:523-540`) and records from it rather than resolving again
under the lock. Readiness, routing and artifact inspection compare setup's recorded declaration with
inputs built the same way setup's were, so an unapplied `env` edit no longer reads as stale setup
and blocks a launch (R1); `prepare_vm_setup` keeps its applying tables. Doctor's session-template
check (`doctor_state.py:136-163`) inspects declarations for deprecated placeholders, composes
nothing and stays on them.

### Secrets

Resolution is unchanged: per command, before any lock, carried in the request (ADR 0013, ADR 0026).
A recorded secret whose declaration has since left the config has no registry declaration, so every
collection over recorded tables allows a transient one, as the launch roots already do
(`vms/manager/boundary.py:183`, `sessions/manager/_create_build.py:334-336`,
`runtime_state/_session_batch_prepare.py:95`): `SetupInputs.secret_names`
(`harness_setup/inputs.py:83`) gains `allow_transient_auto_declare=True`, since its ancestor tables
are records now. `env show --resolve` already resolves an undeclared name (`env/show.py:452-458`).

### Under the lock

Every command that reads an ancestor's record before its set compares it under the set. An apply
changes a record only under its scope's exclusive entity (the VM, the workspace, the account), and
every composing set holds its ancestors at least shared (`native_locks/_entities.py:81-121`), so the
record cannot move once the set is held.

```python
def env_inputs(db, vm: VMRow | None, workspace: WorkspaceRow | None = None,
               agent: AgentRow | None = None) -> Fields: ...   # each env slice's payload, or None
def require_env_unchanged(db, entity_kind, entity_name, read: Fields, *, vm_name: str,
                          workspace_name: str | None = None, agent_name: str | None = None) -> None: ...
```

Both sit in `recheck.py` beside `layer_inputs` (`:131-169`), which keeps guarding the bindings and
overlays the fallback resolves. They stay apart from it because agent reinit compares its layers
again after it writes (`agents/manager/_reinit.py:258-272`), when its own record has moved.

| Command                          | Read                                                                               | Compared                                                                                                                                                          |
| -------------------------------- | ---------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `agent create`                   | `env_inputs(db, vm)`, beside `layer_inputs` (`agents/manager/lifecycle.py:178`)    | beside `require_layers_unchanged`, `:248`                                                                                                                         |
| `agent reinit`, single and batch | `ReinitSetup.env`, in `prepare_setup` (`_reinit.py:212-244`)                       | `validate_setup` (`:246-256`), which a worker also runs (`_reinit_worker.py:84`)                                                                                  |
| `workspace create`               | beside `layer_inputs`, `workspaces/manager/create.py:285`                          | `:330`                                                                                                                                                            |
| `session create`                 | existing ancestors, beside `layer_inputs`, `sessions/manager/_create.py:427`       | beside `require_layers_unchanged`, `:477-485`                                                                                                                     |
| `session start`, `restart`       | `launch_inputs` gains `env_inputs(db, vm, workspace, agent)` (`_runtime.py:67-85`) | `require_launch_inputs_unchanged` (`_runtime.py:88-95`, `runtime_state/_families.py:164`) and the batch's `recheck` (`runtime_state/_session_batch_models.py:93`) |

A batch agent worker re-prepares before it locks and compares `target.inputs` with its own
(`_reinit_worker.py:88`), which already covers a VM record moved since the coordinator prepared.
Consoles build their panes' targets again under the set and refuse a secret no prompt asked for
(`secrets_env.py:233-253`); their compositions read under the same set, so they read the same
records. `vm shell`, `vm exec`, `agent shell` and `agent exec` hold no set across composition, only
the gate's admission (`vms/manager/boundary.py:156-160`), so they compose from their one read: a
shell opened just before an apply is indistinguishable from one opened just after it, and `target`
and `compose` still share that read.

## 6. Upgrade

The operator ruled that the fallback is removed in 0.23.0.

- **Until 0.23.0.** An owner with no `env` record composes each of its scopes from
  `unrecorded_table(db, registry, owner, component)`, state `unrecorded`: today's live resolution
  with provenance, `resolve_live_template_with_provenance` for the VM, agent and session
  (`vms/templates.py:266`, `agents/templates.py:139`, `sessions/templates.py:191`), a new
  `vms/admin_templates.resolve_live_template_with_provenance` mirroring its siblings, and for a
  workspace `_resolve_vm_admin_env_scopes`' tolerant branches (`vms/manager/_helpers.py:69-93`), its
  base-only branches attributing each key to the base template. The fallback is never pending
  ([section 7](#7-pending-changes)). Describe reports it `not-recorded`, `env show` labels the scope
  "never applied", both with the remedy, and doctor warns per owner.
- **Any apply records it**, and from then on that scope composes only from its record.
- **0.23.0.** `env/unrecorded.py` is deleted; `applied_scopes` gives an unrecorded owner empty
  `unrecorded` tables; `EnvScopes.target` and `EnvScopes.compose` raise `StateError` naming each
  unrecorded scope and its remedy. Describe, `env show` and doctor already label such scopes, so
  they are untouched, and inspection keeps working because it never calls `target` or `compose`. The
  0.23.0 upgrade guide says to apply every scope doctor lists before upgrading.

Doctor's check is `_append_unrecorded_env(group, database, inspection)`, called after
`_report_instance_state` in `check_database` (`doctor_state.py:226`): `WARN` "env never applied" for
each VM, workspace, agent and session row without an `env` slice in the fleet inspection, with its
remedy as the hint. It reads only rows and that inspection.

## 7. Pending changes

### Projection

`env_reference` projects a plaintext entry to `("sha256", sha256(text.encode()).hexdigest())` of its
authored text and a secret to `("secret", name)`. `SetupInputs.declaration`
(`harness_setup/inputs.py:123-128`) calls it for the same JSON it writes today, so setup's freshness
hashes and `env`'s comparison agree by construction and existing setup records stay current.
`compare` (`applied_set.py:33-39`) runs on `declared_references` against `recorded_references`;
`declared_by` is not compared. A rotated value, a changed source chain or a changed interpolation
context leaves every reference unchanged, so none is pending (R4).

The declared side resolves as the applying verb does: live with the stored overlay for the VM, the
admin, an agent and a session, and strict selection for a workspace (`workspaces/templates.py:162`),
as `files` does (`declared_files/inspection.py:167-184`). A declaration that does not resolve is
`unverifiable`. Nothing on this path resolves a secret or connects (R5).

### Describe

`include_declared_env` (`env/inspection.py`), called right after `include_declared_files` in
`single_declaration_instance_state` (`instance_description.py:370-382`, which gains an `env` reader
beside `files`, passed by the agent, workspace and session callers at
`agents/manager/inspect.py:301`, `workspaces/manager/create.py:434` and
`sessions/manager/_queries.py:246`) and in `_vm_instance_state`
(`vms/manager/inspect.py:1026-1036`), adds one `InstanceComparison` per component keyed `env`
(agent, workspace, session) or `vm-env` and `admin-env`:

- `match`, or `drift` with a `ComparisonDifference` per added, changed and removed variable, whose
  `recorded` and `current` are `EnvReference.data()` or `null`, and the remedy;
- `not-recorded` with the remedy when the owner has no record (the fallback);
- `unverifiable` when the declaration does not resolve or the record does not decode, with the
  existing applied-record issue codes, as `files`' `_inspected_record` does (`:187-231`).

The record also appears as lifecycle evidence (`env: recorded`), listing per component each key, its
declaring layer and its kind, and a secret's name; no text. A session adds `launch-env`
([section 8](#8-sessions)).

### Warning

`warn_if_env_pending(db, owner_kind, owner_name, declared)` and
`warn_if_workspace_env_pending(db, registry, ws)` mirror `files`'
(`declared_files/inspection.py:139-169`) and warn through `warn_pending("env", ...)`. An owner with
no record, or one that does not decode, draws no warning; describe reports it. They are called
beside every `files` call:

| Site                                                                                                                 | Scopes                                                                 |
| -------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| `vms/manager/_helpers.py:110-114`                                                                                    | vm, admin, workspace                                                   |
| `agents/manager/_common.py:182-187`                                                                                  | vm, agent, workspace                                                   |
| `sessions/manager/_env.py:202-207`, `:312-319`                                                                       | vm, admin, workspace, agent; not the session, which the launch applies |
| `sessions/multi_console/secrets_env.py:317-342`, `:354-373`                                                          | vm, admin, workspace, agent                                            |
| `prepare_agent_setup`, `prepare_workspace_setup` (`harness_setup/lifecycle.py:152`, `:184`), when setup inputs exist | vm, the ancestor their setup composes                                  |

The last row is new beside `files`: agent and workspace create and reinit compose the VM's `env`
into native setup, so they warn of the VM's pending change (R5) while applying their own. A batch's
coordinator prepares each target's setup and warns; its workers re-prepare inside `output.worker()`
(`orchestration/batch.py:105`) and stay silent (`applied_set.py:357`), as a batch `session start`'s
do. A scope the command creates is in `applying` and has no record to compare.

### Remedies

VM and admin `agw vm reinit <vm>`, agent `agw agent reinit <agent>`, workspace
`agw workspace repair <workspace>`, session `agw session restart <session>`. `env_remedy` extends
`files_remedy`'s match (`declared_files/inspection.py:84-92`) with the session.

## 8. Sessions

Each launch writes the session's record: its `session` component, the template's `env` as declared
at that launch, and its launch set, `definition.env_scopes.launch_set()` for start and restart and
the composing scopes for create: per winning key, its scope, declaring layer and reference.

`include_launch_env(state, recorded, current)` adds `launch-env` to a session's describe. `current`
is `applied_scopes` over the session's VM, workspace, agent or admin and its own **recorded**
component, the scopes a restart would compose but for a pending session edit; the comparison is
`compare` over the references of `current.launch_set()` and of the recorded launch set. It is
`match`, `drift` naming each variable with `agw session restart <session>`, or `not-recorded` for a
session launched before this release. It reads rows, records and, for an unrecorded ancestor, the
registry: no connection and no secret. A pending session edit shows under `env`, a re-applied
ancestor under `launch-env`, so the two keys keep "pending" and "stale" apart.
`_session_instance_state` (`sessions/manager/_queries.py:236-255`) gains the database and the rows
it needs. `session attach` and `console attach` compose nothing, as today.

## 9. `env show`

By default `show_env` (`env/show.py:77-179`) shows what a launch in the context would get from the
applied records: `applied_scopes` over the flags' context, the session's recorded component
included, rendered as today. `ResolvedEnvRow` gains `declared_by` and `pending`, `"changed"` or
`"removed"` when the row's winning scope has that change pending. Below the table, one line per
scope with pending changes names its added, changed and removed keys and its remedy, and one line
per unrecorded scope says it was never applied, with its remedy.

`--declared` shows the declared tables instead, from the same per-scope declared resolution the
pending comparison uses, so a workspace whose binding does not resolve shows as unresolved rather
than silently empty. `_resolve_scope_envs`' tolerant workspace branches (`:300-328`) leave with it
and survive only in the fallback until 0.23.0. Secrets stay redacted unless `--resolve`
(`cli/commands/env.py:48-57`). Rows' winning scopes come from `EnvScopes.winners`, which replaces
`_per_key_provenance` (`env/show.py:390-416`).

## 10. Tests

Behavior at boundaries, no prose assertions; fakes follow `tests/phase_b_support.py`,
`tests/_initializer_support.py` and `tests/instance_state_support.py`. "Resolves nothing" means a
`Resolver` and a source chain that raise when called.

| Requirement | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R1          | each verb in [section 4](#4-applying) writes its owner's complete record once, at its row: a fresh agent's, workspace's and VM's in the insert transaction, so a rolled-back create leaves none; `vm reinit` refused by its contract check writes none, and one whose Phase B fails keeps the new record; each batch agent worker writes only its agent; a `session create --new-workspace --new-agent` records both before the session composes; `workspace copy` records an empty component; editing a template and running `vm shell`, `agent exec` or a console pane writes no record |
| R2          | with a template edited after apply, `vm exec`, `agent exec`, a session start, a console pane and agent setup each send the recorded values in the request; `target` and `compose` of one `EnvScopes` never trip `compose_env`'s drift check; readiness after an unapplied `env` edit reports setup current, and after an ancestor's apply reports it stale; `${agw:session_name}` in a recorded entry renders per session                                                                                                                                                                 |
| R3          | no encoded record, operation log, describe output or `env show` without `--resolve` holds a resolved value (asserted against the fake's values); the payload holds no source name; decode refuses a value-shaped field, both arms, an empty secret, an unknown field, a missing or extra component, `launch` off a session and a launch set with both user scopes, raising errors that echo no payload value                                                                                                                                                                              |
| R4          | a secret's value rotated under its name reaches the next launch with no record write (`recorded_at` and `operation` unchanged) and no pending warning; a changed source chain is not pending; a variable moved between plaintext and secret, a renamed secret, an added, removed or edited variable each are                                                                                                                                                                                                                                                                              |
| R5          | describe and the warning resolve nothing and connect to nothing; two compositions of one scope warn once; a batch `session start` and a batch `agent reinit` over a pending VM warn once, from the coordinator; agent create over a VM with pending `env` and setup inputs warns once, and without setup inputs does not; projection parity: `env_reference(entry).data()` equals `SetupInputs.declaration`'s entry for every arm                                                                                                                                                         |
| R6          | re-applying an ancestor with a changed value makes the session's `launch-env` drift with the restart remedy, and an unchanged re-apply does not; a pending session edit drifts `env` and leaves `launch-env` matching; a changed interpolation context drifts neither; restart brings both to `match`                                                                                                                                                                                                                                                                                     |
| R7          | `env show` shows recorded values after a template edit, and `--declared` the edit; a pending change is marked on its row and listed with its remedy; `--resolve` resolves a recorded secret whose declaration was removed; without it nothing resolves                                                                                                                                                                                                                                                                                                                                    |
| R8          | over a state with no `env` records, every site of [section 5](#5-composing) composes exactly the env it composed before this change, from shared fixtures; describe is `not-recorded` and never `drift`; no warning is issued; doctor lists each owner once; the schema version is unchanged                                                                                                                                                                                                                                                                                              |
| R9          | every command's lock request is unchanged; a VM record rewritten between preparation and the set refuses agent create, agent reinit, workspace create, session create and session start with `StateConflictError` and no record written; no record write precedes the command's resolve                                                                                                                                                                                                                                                                                                   |
| Codec       | round trip and canonical form, an empty component kept; `canonicalize_env` keeps a future version as it is; doctor reports a malformed record `FAIL` and a future one `INFO`; an apply over a malformed record succeeds without reading it; composing from a malformed record refuses                                                                                                                                                                                                                                                                                                     |

R10 adds no command, so it has no test of its own.

## 11. Collateral

- `docs/adrs/0029-operations-compose-env-from-applied-records.md`: operations compose `env` from
  each scope's applied record of references, applied by the scope's existing verbs; plaintext
  authored text is held in the state database and its backups, secrets by name only. ADR 0013 needs
  no edit: its amendment already says the decision holds for `env`
  (`docs/adrs/0013-cli-side-secret-injection.md:19-22`), and the new ADR cites it.
- `cli/README.md:326-385`: when an `env` change takes effect, pending and stale, the remedies, and
  `env show`'s applied default and `--declared`.
- `cli/agentworks/guide/guide-content/templating.md` (`concept-templating`): `:38-40`'s preview is
  of applied values, and `:41-43`'s "affects future invocations" becomes: an `env` edit waits for
  its scope's apply, which `env show` and describe show as pending.
- `cli/agentworks/secrets/guide-content/secrets.md` (`concept-secrets`): a record pins a secret's
  name; rotating its value needs no apply, naming a different secret does.
- `cli/agentworks/sample-config.toml:163-172`: env values take effect when their scope is applied.
- `cli/agentworks/db/README.md:57-70` (the key and its owners) and an `env` section beside "Declared
  files applied state" (`:104`).
- `docs/guides/idempotency.md`: an `env` row in the VM reinit, agent reinit and workspace repair
  tables (`:49-202`, `:323-347`), and an `env` section beside "Declared files" (`:206`).
- The next release's upgrade guide, in the shape of `docs/guides/upgrading-to-0.20.md`: `env` edits
  now wait for the scope's apply; unrecorded scopes compose from their declarations until 0.23.0;
  apply every scope `agw doctor` lists before then.
- Docstrings that describe live resolution: `env/compose.py:1-20`, `SecretTarget`
  (`secrets/orchestration.py:70-98`), `SetupInputs.declaration` (`harness_setup/inputs.py:102-103`),
  and the composition roots' "warns ... files" sentences.
- `cli/commands/env.py`: `--declared` and the command's docstring.
- Completions: none; a flag flows from Typer (`completions/README.md:10-14`).

## Questions for the lead

1. **Plaintext at rest.** The HLA argues the record adds no new class of data because overlays
   already persist authored text. That holds for instance specs, but template-authored plaintext now
   enters the state database and `vm backup`, and the codebase chose the opposite once: native setup
   hashes literal env values "without storing env values" (`harness_setup/inputs.py:103`,
   `db/README.md:123`). Operators do put tokens in plaintext `env`. I designed for the HLA's text
   (launches need it) and put the trade in the ADR; please confirm the operator accepts it.
2. **`workspace copy`.** It inserts a workspace with no declaration
   (`workspaces/manager/copy.py:320`) and is not an R1 verb. Without a record, every copied
   workspace stays on the fallback and refuses to compose from 0.23.0. I record an empty component
   at copy, which applies nothing it did not declare. Agree, or should R1 name it?
3. **A recorded secret whose declaration is gone.** The HLA wants the resolution error to name the
   scope's pending removal. That error comes from the generic batch resolve
   (`secrets/orchestration.py:264-286`) at a dozen roots. I rely instead on the pending warning,
   which names the removed variable and the remedy and precedes resolution at the shell, exec and
   session roots; console panes warn at composition, after it, as `files` does. Changing the error
   means threading scope provenance into the resolver. Acceptable?
4. **HLA corrections**, for when you edit it: the reveal flag is `--resolve`, not `--reveal`
   (`cli/commands/env.py:48-57`); `compose_env`'s drift check is `env/compose.py:68-74`, not
   `:97-105`; "written before harness setup captures its inputs" cannot hold literally, since inputs
   are prepared before the lock ([section 4](#4-applying) states the equivalent); the composition
   list omits readiness, artifact routing and artifact inspection, which must move too or an
   unapplied edit makes setup read as stale and blocks launches; and agent and workspace create and
   reinit compose the VM's `env` into setup, so they warn too, which is where the HLA's batch
   coordinator warning lives.
5. **`env show`'s merge.** The HLA keeps `env show`'s own merge (`env/show.py:390-421`); I replace
   it with `EnvScopes.winners`, which the launch set needs anyway, so the two cannot disagree. Say
   if you want it kept.
6. **"Pending" and "stale" in describe.** I keep them apart by comparison key (`env` against
   `launch-env`) with the existing `drift` state, since adding states changes the closed JSON v1
   enum (`instance_description.py:34`). `env show` and the warning say "pending" outright.
7. **Tracking 0.23.0.** The fallback's removal needs a tracked issue or plan item with the release,
   per principle 13; that is yours to file.
