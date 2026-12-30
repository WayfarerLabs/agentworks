# Declarative env: low-level design

Status: merged; implementation in progress. Builds on the accepted [FRD](./frd.md) and the
[HLA](./hla.md). Code citations are `file:line` under `cli/agentworks/` at `867cf42bf`, whose code
is `44da527f7`'s, unless a path says otherwise. Main has moved since, so the implementation checks
each citation again.

## 1. Modules

| Module                  | Holds                                                                                                                                             |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `env/record.py`         | the `env` payload codec: `EnvRecord`, `RecordedVar`, `EnvReference`, `env_reference`                                                              |
| `env/applied.py`        | `ScopeTable`, `planned_table`, `EnvScopes` and the reader `applied_scopes`                                                                        |
| `env/unrecorded.py`     | the upgrade fallback alone: `unrecorded_table`, removed in 0.24.0 ([section 6](#6-upgrade))                                                       |
| `env/inspection.py`     | the describe comparisons, the session's launch comparison and `env`'s pending comparison                                                          |
| `env/view.py`           | what `env show` shows, and how it prints it                                                                                                       |
| `scope_declarations.py` | each provisioned scope's current declaration, resolved once for the warning and `env show`                                                        |
| `pending_changes.py`    | `warn_if_pending`: one resolution, then `files`' and `env`'s warnings                                                                             |
| `applied_inspection.py` | how describe reads an applied record and reports a comparison, for `env` and `files` alike                                                        |
| `applied_set.py`        | `compare` (`:33`); `warn_pending` (`:42`), which names the remedy itself; gains `apply_remedy`, the remedy for both kinds, and `ProvisionedScope` |

`env/show.py` keeps the command and `recheck.layer_inputs` gains each owner's `env` record
([section 5](#5-composing)). Nothing in `env/` imports `declared_files`.

## 2. The applied record

### Key and payload

`AppliedStateKey.ENV = "env"` joins the enum (`db/instance_state.py:37-44`) and every kind's set in
`_APPLIED_KEYS_BY_KIND` (`:65-89`); the session kind gains it beside its two keys (`:89`). No
migration: `instance_records.record_key` is free text (`db/migrations.py:813`), and an absent slice
is what an existing instance already has. Payload version 1, for a VM, workspace or agent:

```json
{
  "components": {
    "agent": {
      "entries": [
        {
          "key": "NPM_TOKEN",
          "declared_by": { "kind": "agent-template", "name": "dev" },
          "content": { "secret": "npm-token" }
        },
        {
          "key": "TOOL_HOME",
          "declared_by": { "kind": "agent", "name": "builder" },
          "content": { "plaintext": "${agw:user_home_dir}/.tool" }
        }
      ]
    }
  }
}
```

and for a session, its last launch, its own applied table as a component beside the variables its
ancestors won with, what their features emitted included, and the names its own features set:

```json
{
  "components": {
    "session": {
      "entries": [
        {
          "key": "NPM_TOKEN",
          "declared_by": { "kind": "session-template", "name": "dev" },
          "content": { "secret": "npm-token" }
        }
      ]
    }
  },
  "ancestors": [
    {
      "key": "EDITOR",
      "scope": "vm",
      "declared_by": { "kind": "vm-template", "name": "default" },
      "content": { "plaintext": "vim" }
    },
    {
      "key": "CLOUD_REGION",
      "scope": "agent",
      "declared_by": { "kind": "feature", "name": "azure" },
      "content": { "plaintext": "north" }
    }
  ],
  "launch_only": ["CLOUD_PROFILE"]
}
```

- `components`: exactly the owner's: `vm` and `admin` for a VM, `agent`, `workspace`, or `session`.
  Unlike `files` (`declared_files/record.py:83-90`), an empty component is kept: a present record is
  what the scope applied, an empty table included, and an absent one means never applied
  ([section 6](#6-upgrade)).
- `session` (a session's component): the session's whole applied table, identity keys included, as
  harness setup's declaration hashes it (`harness_setup/inputs.py:111-128`), so artifact inputs
  rebuilt from the record match those captured at launch. An identity key a session declares is
  applied and recorded, and discarded at composition, as today.
- `ancestors`: a session's only: each variable an ancestor won with at its last launch, `scope` one
  of `vm`, `workspace`, `admin`, `agent`, never both `admin` and `agent`. Every entry is a winner:
  an ancestor's identity keys never win in a session context, and the session outranks every
  ancestor (`env/merge.py:47-57`), so no key is in both parts.
- `launch_only`: a session's only: the variables its own features set for that launch, sorted, by
  name alone. No name is also in its component or its `ancestors`.
- `key`: an env var name (`env/entry.py:25-31`), unique within its list, and for a session never in
  both its component and `ancestors`.
- `declared_by`: the last layer that contributed the key, template or instance spec, as `files`
  records it ([section 3](#3-planned-components)), always present: the upgrade fallback resolves
  with provenance too ([section 6](#6-upgrade)). A template layer's kind is one of `vm-template`,
  `admin-template`, `agent-template`, `workspace-template` or `session-template`; an instance spec's
  is the owner's kind (`vm` for the VM and the admin, `agent`, `workspace`, `session`). For an
  ancestor's value that a feature emitted it is `feature` and that feature's name, and a literal's
  `plaintext` is the value escaped ([What features emitted](#what-features-emitted)). A component
  holds declarations alone, so an entry there that names a `feature` is refused as malformed.
- `content`: `{"plaintext": <authored text>}`, unrendered, or `{"secret": <name>}`. Never a value, a
  digest of a value or a source binding (R3).

Entries sort by key, so equal records encode identically.

### Codec

`env/record.py`, outside the db package as `declared_files/record.py` is:

```python
@dataclass(frozen=True)
class RecordedVar:
    declared_by: tuple[str, str]          # (resource kind, name) of the declaring layer
    entry: EnvEntry                        # the authored plaintext arm or secret arm

def emitted_var(feature: str, value: EmittedValue) -> RecordedVar: ...   # ("feature", name), a literal escaped

type Winners = Mapping[str, tuple[EnvScope, RecordedVar]]   # each key's winning scope

@dataclass(frozen=True)
class EnvRecord:
    components: Mapping[EnvScope, Mapping[str, RecordedVar]]
    ancestors: Winners | None                                       # a session's only
    launch_only: frozenset[str]                                     # a session's only

class EnvReference(NamedTuple):            # what entries compare by
    kind: Literal["sha256", "secret"]
    value: str
    def data(self) -> JsonObject: ...      # {"sha256": hex} or {"secret": name}

def env_reference(entry: EnvEntry) -> EnvReference: ...
def encode_env(record: EnvRecord) -> VersionedPayload: ...
def decode_env(record: AppliedStateSlice) -> EnvRecord: ...
def read_env(db: Database, kind: InstanceKind, name: str) -> EnvRecord | None: ...  # None: never applied
def write_env(db: Database, kind: InstanceKind, name: str, record: EnvRecord, *, operation: str) -> None: ...
def canonicalize_env(record: AppliedStateSlice) -> VersionedPayload: ...
```

`EnvScope` is `vm`, `admin`, `agent`, `workspace` or `session`, a component's name and a ladder
position alike. `write_env` replaces the whole slice with `replace_applied_slices`
(`db/instance_state.py:547-590`) and never reads the old one: every verb writes the owner's complete
record, a VM's two components together, so an apply replaces a record that no longer decodes, or
whose stored JSON is damaged. `read_env` reads the `env` slice alone, so a damaged slice of another
kind stops nothing that composes `env`. A database that cannot be read is the backup and restore
path `db/README.md` describes.

The decoder is a trust boundary (persisted state). It checks the exact top-level field for the owner
kind (`components`, and `ancestors` and `launch_only` for a session only), the components against
the owner kind, the exact field sets above, each key's form and uniqueness within its list, each
`declared_by` as two non-empty strings, no key in both a session's component and its `ancestors`,
each `scope` one of the four ancestors with not both user scopes, and `content` as exactly one of a
string `plaintext` (empty allowed, as authored) or a string `secret`. It maps `{"plaintext": t}` to
`EnvEntry`'s `{"value": t}` and `{"secret": n}` to `{"secret": n}`, then calls
`EnvEntry.model_validate`, so a recorded entry is the type composition already takes
(`env/entry.py:62-89`). The decoder accepts exactly what `EnvEntry` accepts, so anything a
declaration can hold records and reads back, and it refuses an empty secret name, as config load
does (#1073). A different payload version raises `UnsupportedEnvVersionError(StateError)`; anything
else raises a `StateError`. Both name the owner, since a launch composes up to four records, and no
payload value; the malformed one has the owner's apply verb as its hint
([section 7](#7-pending-changes), Remedies).

`canonicalize_env` joins backup's per-key dispatch (`vms/backup.py:192-196`). An `env` record adds
no refusal on a host without private file permissions: the operator ruled on 2026-12-21 that
plaintext `env` is not sensitive, a value that is belongs in `{secret: ...}`, and a record holds a
secret by name only. Backup's refusal there for any desired overlay in the VM's owner tree is
retired too, in its own PR ([section 12](#12-windows-backup-refusal)). `doctor_state.py`'s
`_report_instance_state` gains an `ENV` branch beside `FILES` (`:469-477`): `decode_env`, `OK` "env
recorded", coverage fact, and `UnsupportedEnvVersionError` joins the unsupported tuple (`:493-498`).
`db/README.md` lists the key and, since this slice is what launches compose from rather than
evidence alone, says so beside the evidence wording (`:57-68`).

## 3. Planned components

Each verb builds the component it applies from the layered resolution it already makes for `files`,
beside its `files_plan` call:

```python
def planned_table(resolution: LayeredResolution[DeclaresEnv]) -> ScopeTable: ...
```

Each key's `declared_by` is the last source at `("env", key)` in the resolution's provenance, as
`files` takes it (`declared_files/prepare.py:231-235`): `env` tables merge per key with
`MergeStrategy.REPLACE` (`env/entry.py:136`), as `files` tables do. That helper moves to
`value_provenance.declaring_layer(provenance, path)` and both call it.

Every workspace plans by strict selection, `resolve_strict_template_with_provenance`
(`workspaces/templates.py:162-181`), as its `files` do (`declared_files/prepare.py:186`). A
workspace whose stored template is not in config, a legacy `copied` row included, does not resolve
there, so it has no plan ([section 4](#4-applying)), and with a record its comparison is
`unverifiable` ([section 7](#7-pending-changes)).

## 4. Applying

Each verb writes its scope's record under the lock set it already holds, adding no lock entity and
changing no command's secret-resolution ordering (R9): every write follows the command's resolve,
wherever that command resolves today, and the runtime families still resolve under their final sets
sanctioned to prompt ([section 5](#5-composing), Secrets).

| Verb                                   | Planned beside                                                                                       | Written                                                                                                                    | Under                                          |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------- |
| `vm create`                            | `files_plan`, `vms/manager/lifecycle.py:218-219`                                                     | in the row's insert transaction at the start of provisioning, `:442-460`, both components                                  | vm exclusive, `:403`                           |
| `vm reinit`                            | `files_plan`, `vms/manager/reinit.py:190-191`                                                        | in `persist_declarations` (`:312-334`), whose transaction now always runs, at `:418`, before `run_initialization` (`:419`) | vm exclusive, `:360`                           |
| `agent create`                         | `files_plan`, `agents/manager/lifecycle.py:87`                                                       | `realize_agent`'s insert transaction, `agents/realize.py:197-217`                                                          | the agent's set, `:241`                        |
| `agent reinit`, single and batch       | `ReinitCandidate.env`, beside `files` in `prepare_candidate` (`agents/manager/_reinit.py:150`)       | `execute_setup`, right after `require_prepared_setup` (`:326`), before `create_agent_on_vm`                                | `_reinit_single.py:84`, `_reinit_worker.py:48` |
| `workspace create`                     | `files_plan`, `workspaces/manager/create.py:209`                                                     | `realize_workspace`'s insert transaction, `workspaces/realize.py:189-212`                                                  | `create.py:328`                                |
| `workspace repair`                     | `planned_table`, beside `prepare_repair_files` (`workspaces/manager/repair.py:164`)                  | after `require_layers_unchanged` (`:181`)                                                                                  | `:174`                                         |
| `session create --new-workspace/agent` | `files_plan`, `sessions/manager/_create_build.py:172`, `:231`                                        | through the same `realize_workspace` and `realize_agent` (`_create_roll.py:77`, `:112`)                                    | session create's set, `_create.py:474`         |
| `session create`                       | `layered_session`, `_create_build.py:96`                                                             | in `before_spawn`, one transaction with the runtime-unknown evidence (`_create_roll.py:409-414`)                           | the same set                                   |
| `session start`, `restart`, reconciles | `SessionLaunchDefinition.env`, `prepare_session_definition` (`sessions/manager/_runtime.py:150-192`) | in `before_spawn`, one transaction with `_mark_runtime_unknown` (`_execute.py:317-318`, `_lifecycle.py:98-106`)            | the runtime family's set, or a batch worker's  |

- **Creates.** A fresh agent or workspace has no row until its insert, so its record joins that
  transaction, as its `files`, setup and capture records do; its setup runs before that insert
  (`agents/realize.py:179`, `:197`; `workspaces/realize.py:169`, `:190`), and a rolled-back create
  leaves no record. A VM's row is inserted at the start of provisioning, and its record joins that
  insert.
- **`vm reinit`.** `persist_declarations` is where reinit commits what it applies, after the base
  checks pass, so a contract refusal applies nothing, and the record stands if Phase B then fails,
  as the re-pointed binding does: applying `env` needs no guest work.
- **Batch agent reinit.** Each worker writes its own agent's record in `execute_setup`, the step
  single and batch reinit share, under its own lock (`_reinit_worker.py:48-49`). `ReinitExecution`
  gains the record it wrote, as stored ([section 5](#5-composing), Under the lock).
- **`workspace repair`.** When strict selection cannot resolve the binding, repair writes no `env`
  record and keeps an existing one. It warns once whether or not a record exists, naming the
  template, with the hint to declare a workspace template of that name, holding the files to keep,
  and repair again. The files step's own warning, given only when files are recorded
  (`workspaces/files_step.py:119-125`), folds into it.
- **Start, restart and reconciles.** A session spawns at one of two sites: `session create`'s
  (`_create_roll.py:416`) and `execute_session_start`'s (`_execute.py:321`). Two orchestrators reach
  the second. The runtime family (`runtime_state/_prepare.py:173`, `runtime_state/_execute.py:69`,
  rechecked by `require_launch_inputs_unchanged` at `runtime_state/_families.py:164`) serves one
  `session start` or `restart`, `session reconcile`, and `vm reconcile` for a child session whose
  stored target is running. The parallel batch (`runtime_state/_session_batch_start.py:157`, `:189`,
  rechecked at `runtime_state/_session_batch_models.py:93`) serves `start` and `restart` over
  several names, `--all` or `--jobs`, each worker under its own target's set. Both prepare through
  `prepare_session_definition` and record in the second site's `before_spawn`.
- **Sessions.** `session create` resolves `layered_session` with provenance always, today only for
  an overlay (`_create_build.py:90`), and keeps its `.value` as the template.
  `prepare_session_definition` resolves once through `resolve_live_template_with_provenance`
  (`sessions/templates.py:191`) instead of `_resolve_template` plus a conditional layered resolution
  (`_runtime.py:178-192`). The record is written in `before_spawn`, which `create_tmux_session`
  calls after every precheck and immediately before the spawn, in one transaction with the
  runtime-unknown evidence that startup recovery keys on. The record always names the env of the
  latest spawn attempt: a startup recovery that finalizes that attempt without spawning again
  (`_execute.py:146-184`) finds its record already matching and writes nothing. Any server on the
  session's socket therefore belongs to the attempt the record names, whether the spawn then
  succeeded, failed after dispatch, or was never acknowledged. A nested workspace or agent is
  recorded by its realize before the session composes (`_create_roll.py:266`), from the same planned
  table the pre-create target used ([section 5](#5-composing)).

**Ordering with harness setup.** Setup inputs are prepared before the lock
(`owner_setup/lifecycle.py`), so nothing written under the lock can precede their capture. The
owner's own scope in its inputs is the planned table the verb writes (`prepare_vm_setup` already
takes `template.env` and `admin.env`, `:117-130`), and an ancestor scope is the ancestor's record,
read once and re-checked under the lock ([section 5](#5-composing)), so setup and the record agree
whichever is written first.

## 5. Composing

### The reader

```python
@dataclass(frozen=True)
class ScopeTable:
    entries: Mapping[str, RecordedVar]
    emitted: Mapping[str, RecordedVar]     # what the scope's features emitted, the winning feature's
    emitter: tuple[str, str] | None        # the instance whose features those are, None with nothing emitted
    def env(self) -> dict[str, EnvEntry]: ...            # the declared entries
    def supplied(self) -> dict[str, RecordedVar]: ...    # the declared entries laid over the emitted ones

@dataclass(frozen=True)
class EnvScopes:
    vm: ScopeTable
    workspace: ScopeTable | None = None
    admin: ScopeTable | None = None
    agent: ScopeTable | None = None
    session: ScopeTable | None = None

    @classmethod
    def of(cls, tables: Mapping[EnvScope, ScopeTable]) -> EnvScopes: ...
    def target(self, *, label: str | None = None) -> SecretTarget: ...   # the declared tables, and handed_on
    def handed_on(self) -> tuple[HandedOnSecretDecl, ...]: ...
    def require_resolved(self, values: Mapping[str, str]) -> None: ...
    def compose(self, values: Mapping[str, str], ctx: ResourceContext) -> dict[str, str]: ...
    def winners(self) -> Winners: ...
    def with_current_emission(self, db: Database, *, vm: str | None = None, workspace: str | None = None,
                              agent: str | None = None) -> EnvScopes: ...
    def launch_record(self, launch_only: Collection[str]) -> EnvRecord: ...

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
    tolerant_workspace: bool = False,       # the fallback's, removed with it in 0.24.0
    emission: bool = True,
) -> EnvScopes: ...
```

`applied_scopes` returns each named scope's table: `applying`'s for a scope the calling operation
records itself, which needs no row (a session at launch, a nested create, an owner's setup);
otherwise its record's component. With no record it is `unrecorded_table`'s. A record that does not
decode raises its codec error, so nothing composes from a damaged record. Artifact inspection alone
goes on without it, since it only reports: each owner whose setup composes that record gets a
diagnostic and reads `unavailable`. `admin` and `agent` are exclusive, as `effective_env` requires
(`env/merge.py:42-43`). The registry is read only by the fallback.

`target` builds the `SecretTarget` from the declared tables. `winners` applies
`SecretTarget.effective_env`'s identity discard (`secrets/orchestration.py:100-121`) and walks the
ladder for each key's winning scope. It is the one merge of a launch's scopes: `compose` hands those
entries to `compose_env`, which takes them already merged, and a session record's `ancestors` and
`env show`'s rows come from it too. So what a launch gets is what its record says, and
`compose_env`'s drift check (`env/compose.py:68-74`) keeps holding.

### What features emitted

The features effort's emission joins here (the HLA's [Other producers](./hla.md#other-producers)).
Its storage is the owner's feature setup record (`feature_setup/state.py`), as it is.

- An emitted value becomes a `RecordedVar` through `emitted_var`, whose `declared_by` is
  `("feature", name)`. A literal's entry is plaintext, the value with `${agw:` written `$${agw:`
  (`interpolation.escape_literal`), which `render_template` turns back into exactly the value. A
  `SecretEnvEntry`'s is the secret arm, as a declaration's is (`env.entry.emitted_entry`). So
  `effective_env`, `render_plaintext`, `env_reference` and the codec need no second case.
- Precedence is decided in one place, `ladder_winners` (`env/merge.py`): in each scope the declared
  entries lie over the emitted ones, under the unchanged ladder. Launches use it through `winners`,
  and `setup_environment` uses it with what the owner's features have emitted so far.
- `with_current_emission` reads the named owners' feature setup records in one `db.snapshot()` and
  returns the scopes with each owner's emission. `applied_scopes` calls it for every owner that is
  not in `applying`, so an owner being applied never takes its earlier emission. A record that
  cannot be read raises, naming its owner. `read_feature_setup` reads that slice alone.
- `target` puts declared entries alone in the target's tables, which are all that placeholder
  validation and setup's declaration hashes read. `compose`, `winners` and `launch_record` take
  `supplied`.
- `handed_on` gives the secret of each emitted entry among `winners`, as a `HandedOnSecretDecl` that
  names the variable and the `emitter`. `target` carries those in `SecretTarget.handed_on`, which
  `compute_needed_secrets` and `require_targets_resolved` add to what the declared tables need. An
  entry that its own scope's declaration or an inner scope beats is no winner, so its secret is not
  resolved.
- `require_resolved` raises a `StateConflictError` naming the `emitter` when `values` lacks one of
  them, since a record changed after the command collected its secrets. `compose` calls it first, so
  such a secret never reaches `compose_env`'s drift check. `session create` and an agent's or a
  workspace's setup call it under their set, before their first change. It leaves out the declared
  entries, which are the very ones each command collected from. Consoles rebuild their panes'
  targets from the rows instead, and check them whole with `require_targets_resolved`.
- `emission=False` is for a caller a feature setup record must not stop: readiness, routing and
  artifact inspection, which compare declarations alone, and `env show`, which joins the emission
  itself and, when a record cannot be read, warns and goes on without any.
- **Owner setup** keeps passing emission on within its run (`owner_setup/lifecycle.py`, `_apply`):
  its ancestor is read under the lock set and its own is what its features just returned. Preparing
  an agent or a workspace refuses an unreadable VM record even with no setup to run. The plan keeps
  the `EnvScopes` it was prepared from, so `require_setup_secrets_resolved` can take the VM's
  emission again under the set and refuse before the first change. A VM's own plans collect no
  emission: the reinit replaces what both hold.
- **A session launch** calls `with_current_emission` for all its ancestors once it holds its lock
  set, before it composes and before the old runtime or anything of a new session is touched. What
  it returns is what the launch composes, hands to the session's own features and records.
  - `session create` calls it where it composes (`sessions/manager/_create_roll.py`), so the owners
    it just realized are included. Its preparation reads the existing owners' emission too, so an
    unreadable record refuses before a secret is collected. Under its set and before it creates
    either owner it takes that emission again and refuses one that needs a secret it did not
    resolve.
  - Start, restart and reconcile call it in `prepare_session_launch`
    (`sessions/manager/_runtime.py`), under the family's final set or a batch worker's, once the
    guest shows that a launch is needed. `prepare_session_definition` passes `emission=False`, so an
    unreadable record never refuses a session that is already running or whose startup only needs
    recovery. It does refuse a launch before `secret_targets` are collected. A single start resolves
    after that read, under the same set; a batch worker refuses when it needs a secret its
    coordinator did not resolve.
  - That read comes after the intent is recorded and the VM is running, too late to be the first to
    find a record it cannot read. So `require_launch_emission_readable`
    (`sessions/manager/_runtime.py`) reads the records earlier, only to refuse, for a session whose
    observed status says it needs a launch, or is unknown. A batch calls it before it asks for
    consent, where one refusal stops the whole batch. A single start or restart calls it before it
    accepts the session's intent and any `--spec`. A reconcile records no intent and calls it only
    for sessions on a VM that is off, before it starts that VM; on a running VM the later read
    refuses soon enough. `reconcile --dry-run` calls it for each session it would start.
- **A session's own features** emit after that. `SessionEmission.names` holds the variables they
  set, less those the session's template authors, and `launch_record` takes them as `launch_only`.

### Sites

Every site below replaces its live resolution of `env` with `applied_scopes`. A composition root
keeps resolving the live templates its pending warning compares ([section 7](#7-pending-changes)),
and stops reading `.env` from them.

| Site                                                                                                                | Context                                         | Commands                                                                     |
| ------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------- | ---------------------------------------------------------------------------- |
| `_resolve_vm_admin_env_scopes`, `vms/manager/_helpers.py:46-115`                                                    | vm, admin, workspace                            | `vm shell`, `vm exec` (`vms/manager/exec.py:119-148`, `:280-309`)            |
| `_resolve_agent_direct_env_scopes`, `agents/manager/_common.py:134-188`                                             | vm, agent, workspace                            | `agent shell`, `agent exec` (`agents/manager/access.py:161-191`, `:265-295`) |
| `_resolve_session_env_scopes`, `_session_secret_target`, `_resolve_session_env`, `sessions/manager/_env.py:134-427` | vm, workspace, admin or agent; session applying | every session launch                                                         |
| `_session_secret_target_pre_create`, `sessions/manager/_env.py:239-320`                                             | as above; a new workspace or agent applying     | `session create`                                                             |
| `_pane_secret_target`, `_resolve_pane_env`, `sessions/multi_console/secrets_env.py:46-133`, `:256-342`              | vm, workspace, admin or agent                   | console panes                                                                |
| `_admin_only_secret_target`, `_resolve_admin_env`, `secrets_env.py:133-160`, `:345-375`                             | vm, admin                                       | the console's admin shell                                                    |
| `prepare_agent_setup`, `prepare_workspace_setup`, `owner_setup/lifecycle.py`                                        | vm; the owner applying                          | agent create and reinit, workspace create, nested creates                    |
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

Resolution is unchanged and is carried in the request (ADR 0013, ADR 0026). Each command resolves
where it does today: most before any lock, and the runtime families under final sets acquired as
sanctioned to prompt (`runtime_state/_families.py:122-136`). Reading records instead of live
templates moves no resolution. A recorded secret whose declaration has since left the config has no
registry declaration, so every collection over recorded tables allows a transient one, as the launch
roots already do (`vms/manager/boundary.py:183`, `sessions/manager/_create_build.py:334-336`,
`runtime_state/_session_batch_prepare.py:95`): `SetupInputs.secret_declarations`
(`harness_setup/inputs.py:83`) gains `allow_transient_auto_declare=True`, since its ancestor tables
are records now. `env show --resolve` already resolves an undeclared name (`env/show.py:452-458`).
If the sources no longer supply such a secret, the resolution error is unchanged; the composition
root's pending warning, issued before resolution, has already reported the scope's pending removal
and its remedy, and describe names the variable.

### Under the lock

Records of what features emitted are not among the inputs compared here
([What features emitted](#what-features-emitted)).

`recheck.layer_inputs` (`:131-149`) already names its inputs as what every environment composed for
those entities reads; each entity's entry gains its `env` slice as stored, version and text, or
`None`. It is not decoded: the comparison asks only whether it changed, and a damaged record must
not stop the command that replaces it. A command that composes takes `layer_inputs` and its
ancestors' `applied_scopes` together, in one short `db.snapshot()`, so what it compares under its
set is what it composed from: separate reads would miss a record that changed between them and
changed back before the set. It then hands those scopes on, and nothing reads them again:

- **Setup.** `prepare_agent_setup` and `prepare_workspace_setup` take the ancestors' scopes as a
  parameter rather than reading them, since they also capture artifact sources, which can fetch from
  Git and must stay outside the snapshot. `agent create`, `workspace create` and `agent reinit` read
  them beside `layer_inputs`, and `agent reinit`'s existing snapshot around all of `prepare_setup`
  (`_reinit.py:219-245`) narrows to those reads. `session create` reads them beside `layers`
  (`_create.py:427`) and passes them into `_build_session_graph`, for its secret target and each
  nested owner's setup.
- **Session start, restart and reconcile.** `prepare_session_definition` reads them where it reads
  `launch_inputs` (`_runtime.py:170-173`), and adds the session's own planned table once its
  template resolves, since the launch applies that table and compares the session's overlay
  separately.

An apply changes a record only under its scope's exclusive entity (the VM, the workspace, the
account), and every composing set holds its ancestors at least shared
(`native_locks/_entities.py:81-121`), so the record cannot move once the set is held.

| Command                           | Read before the set                                   | Compared under it                                                                                                                                                 |
| --------------------------------- | ----------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `agent create`                    | `agents/manager/lifecycle.py:178`                     | `:248`                                                                                                                                                            |
| `agent reinit`, single and batch  | `ReinitSetup.layers` (`_reinit.py:240`)               | `validate_setup` (`:253`), which a worker runs (`_reinit_worker.py:85`) after comparing `target.layers` (`:88`); `validate_completion` (`:258-272`)               |
| `workspace create`                | `workspaces/manager/create.py:285`                    | `:330`                                                                                                                                                            |
| `workspace repair`                | `workspaces/manager/repair.py:163`                    | `:181`                                                                                                                                                            |
| `session create`                  | existing ancestors, `sessions/manager/_create.py:427` | `:477-485`                                                                                                                                                        |
| session start, restart, reconcile | `launch_inputs` (`_runtime.py:67-85`)                 | `require_launch_inputs_unchanged` (`_runtime.py:88-95`, `runtime_state/_families.py:164`) and the batch's `recheck` (`runtime_state/_session_batch_models.py:93`) |

- **Agent reinit** compares its layers again after it writes (`_reinit.py:258-272`), when its own
  record has moved. `validate_completion` patches the agent entry's `env` element with the record
  `execute_setup` wrote, as stored, as it patches the overlay element for a converted overlay
  (`:266-269`). A batch worker's comparison of `target.layers` with its own (`_reinit_worker.py:88`)
  covers a VM record moved since the coordinator prepared. The coordinator, accepting a target's
  declaration, rebuilds only the agent entry's declaration elements and keeps its original `env`
  element (`_reinit_batch.py:102-106`, which today replaces the whole entry with
  `candidate.declaration`), so an unchanged target's worker computes the same layers.
- **Workspace repair** composes no `env` (it runs no harness setup), so it needs no re-check for
  composition. It compares `layer_inputs(db, vm, ws)` already, and the records ride along: its own
  record moving means another apply raced its preparation, which it refuses as it refuses a moved
  binding, and the VM's can move only under a VM-exclusive operation, which the probe before its
  gate (`repair.py:161`) and its set exclude.
- **Consoles** build their panes' targets again under the set and refuse a secret no prompt asked
  for (`secrets_env.py:233-253`); their compositions read under the same set, so they read the same
  records.
- **Access commands.** `vm shell`, `vm exec`, `agent shell` and `agent exec` hold no set across
  composition, only the gate's admission (`vms/manager/boundary.py:156-160`), so they compose from
  their one read: a shell opened just before an apply is indistinguishable from one opened just
  after it, and `target` and `compose` still share that read.

## 6. Upgrade

The fallback is removed in 0.24.0, the release after the one this ships in, by the operator's
ruling.

- **Until 0.24.0.** An owner with no `env` record composes each of its scopes from
  `unrecorded_table`, built from today's live resolution with its provenance, so each entry has its
  declaring layer: `resolve_live_template_with_provenance` for the VM, an agent and a session
  (`vms/templates.py:266`, `agents/templates.py:139`, `sessions/templates.py:191`),
  `resolve_template_with_provenance` with the stored overlay for the admin, as its
  `resolve_live_template` already does (`vms/admin_templates.py:129-142`), and for a workspace
  `resolve_live_template_with_provenance` (`workspaces/templates.py:131`), which raises as it does
  today at the agent, session, console, setup and artifact sites, or, with
  `tolerant_workspace=True`, `vm shell` and `vm exec`'s and `env show`'s tolerant branches
  (`vms/manager/_helpers.py:69-93`, `env/show.py:300-328`), moved into `env/unrecorded.py`. The
  fallback is never pending ([section 7](#7-pending-changes)). Describe reports it `not-recorded`,
  `env show` labels its rows "never applied", both with the remedy, and doctor warns per owner. A
  session launched over such a scope records its `ancestors` entries from it with their live
  declaring layers, so the record stays whole through the upgrade. The stale comparison reads such a
  scope from the same live resolution a restart would compose ([section 8](#8-sessions)), so an
  unchanged scope reads `match` and an edit to it reads as stale, which it is.
- **Any apply records it**, and from then on that scope composes only from its record.
- **0.24.0.** `env/unrecorded.py` is deleted; `applied_scopes` raises `StateError` for an owner with
  no record, naming its remedy, as it does for one that does not decode, and loses `registry` and
  `tolerant_workspace`. Describe and doctor already label such scopes from their records. `env show`
  keeps its per-scope list and drops its table when any scope's status is never applied
  ([section 9](#9-env-show)). The one change in describe: `include_launch_env`, which already reads
  each ancestor's record, reports a running session with an unrecorded ancestor as `not-recorded`,
  its remedy naming each such ancestor's apply verb, since a restart cannot run until they are
  applied and an empty stand-in would otherwise read as drift. The 0.24.0 upgrade guide says to
  apply every scope doctor lists before upgrading, first declaring a template of the stored name for
  a workspace whose template is not in config.

Doctor's check is `_append_unrecorded_env(group, database, inspection)`, called after
`_report_instance_state` in `check_database` (`doctor_state.py:226`): `WARN` "env never applied" for
each VM, workspace and agent row without an `env` slice in the fleet inspection, with its remedy as
the hint. Sessions are left out: every launch applies a session's scope, so a session's missing
record needs no action of its own. The check reads only rows and that inspection.

## 7. Pending changes

### Projection

`env_reference` projects a plaintext entry to `("sha256", sha256(text.encode()).hexdigest())` of its
authored text and a secret to `("secret", name)`. `SetupInputs.declaration`
(`harness_setup/inputs.py:123-128`) calls it for the JSON it writes today, so setup's freshness
hashes and `env`'s comparison agree by construction and existing setup records stay current.
`compare` (`applied_set.py:33-39`) runs on the declared references against the recorded ones;
`declared_by` and `scope` are not compared. A rotated value, a changed source chain or a changed
interpolation context leaves every reference unchanged, so none is pending (R4).

The declared side resolves as the applying verb does: live with the stored overlay for the VM, the
admin, an agent and a session, and strict selection for a workspace
([section 3](#3-planned-components)). A declaration that does not resolve is `unverifiable`. Nothing
on this path resolves a secret or connects (R5).

A session's pending set is the same comparison as any owner's: its declared table against its
`session` component, both whole.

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
- `not-recorded` with the remedy when the owner has no record, whether or not its declaration
  resolves (the fallback, or a session not launched since this release);
- `unverifiable` when a recorded owner's declaration does not resolve or its record does not decode,
  with the existing applied-record issue codes. `applied_inspection.include_applied_record` reads
  the record for `env` and `files` alike, replacing `files`' `_inspected_record` (`:187-231`), and
  `compared` builds the `match` or `drift`. The reader tells an absent record from an unavailable
  one, since an absent one is an empty set for `files` and never applied for `env`.

The record also appears as lifecycle evidence (`env: recorded`), listing each key, its declaring
layer and its kind, and a secret's name; no text. A session's evidence lists its component, identity
keys included, since they were applied, and its `ancestors` with their scopes. A running session
adds `launch-env` ([section 8](#8-sessions)).

### Warning

`pending_changes.py` holds the one warning both kinds share:

```python
def warn_if_pending(db: Database, registry: Registry, vm: VMRow, *, workspace: WorkspaceRow | None = None,
                    agent: AgentRow | None = None, admin: bool = False) -> None: ...
```

It names the scopes the root composes and resolves their declarations itself, through
`scope_declarations`, since the root no longer resolves any template to compose. Each owner's
`files` and `env` records are compared with that one resolution, and it warns through
`applied_set.warn_pending` for each kind whose declared references differ. A root warns before it
validates the scopes' plaintext, because an apply may be what corrects a value the check refuses.
Until 0.24.0 an unrecorded scope resolves twice, once here and once for the fallback. An owner with
no `env` record draws no `env` warning, since describe and `env show` label it never applied.
`files` keeps its reading of an absent record as an empty set (`declared_files/record.py:128-133`),
so a first declared file still warns. A record that does not decode draws no warning of its kind;
describe reports it. A workspace's declaration resolves by strict selection
(`workspaces/templates.py:162-181`), for `env` and `files` alike. This replaces
`declared_files/inspection.py:139-184`, whose comparison becomes `pending_files`, which
`pending_changes.py` calls beside `env/inspection.py`'s `pending_env`.

`warn_pending` gives one line per scope and kind with the counts of added, changed and removed keys
and the remedy (`applied_set.py:42-72`); describe names the variables. Every call site of the files
warning is replaced, not doubled:

| Site                                                                                                   | Components                                                             |
| ------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------- |
| `vms/manager/_helpers.py:110-114`                                                                      | vm, admin, workspace                                                   |
| `agents/manager/_common.py:182-187`                                                                    | vm, agent, workspace                                                   |
| `sessions/manager/_env.py:202-207`, `:312-319`                                                         | vm, admin, workspace, agent; not the session, which the launch applies |
| `_pane_secret_target`, `_admin_only_secret_target` (`sessions/multi_console/secrets_env.py:46-160`)    | vm, admin, workspace, agent                                            |
| `prepare_agent_setup`, `prepare_workspace_setup` (`owner_setup/lifecycle.py`), when setup inputs exist | vm, the ancestor their setup composes                                  |

A console's warning moves from its pane compositions (`secrets_env.py:317-342`, `:354-373`) to the
target builders, which every console root calls before it resolves the panes' secrets (for example
`add-shell`, `crud.py:769` before `:777-779`), so every root warns before that resolution;
`_resolve_pane_env`'s and `_resolve_admin_env`'s docstrings (`secrets_env.py:288-289`, `:353`) move
with it. The last row is new: agent create and reinit, and workspace create, compose the VM's `env`
into native setup, so they warn of the VM's pending changes while applying their own, by the rule
`files` already follows that composing a scope's environment warns for that scope. A batch's
coordinator prepares each target's setup and warns; its workers re-prepare inside `output.worker()`
(`orchestration/batch.py:105`) and stay silent (`output.py:948`), as a batch `session start`'s do. A
scope the command creates is in `applying` and has no record to compare.

### Remedies

`applied_set.apply_remedy(owner_kind, owner_name)` replaces `files_remedy`
(`declared_files/inspection.py:84-92`) for both kinds: VM and admin `agw vm reinit <vm>`, agent
`agw agent reinit <agent>`, workspace `agw workspace repair <workspace>`, session
`agw session restart <session>`.

## 8. Sessions

Each launch records, from the scopes it composed (`definition.env_scopes` for start and restart and
the composing scopes for create), the session's whole applied table as its `session` component and
the ancestor entries of `EnvScopes.winners()` as its `ancestors`, less the names in `launch_only`.
Each comparison reads one part:

- **Pending** (`env`, [section 7](#7-pending-changes)): its declared table against its component.
- **Stale** (`launch-env`): `include_launch_env` reads the session's record and its ancestors', then
  recomposes `current`, the `applied_scopes` over the session's VM, workspace and agent or admin,
  with the session scope taken from the record's component, and compares the references of
  `current.winners()`' ancestor entries with `ancestors`, leaving out the names in the record's
  `launch_only`. The session outranks every ancestor and both sides use the same component, so a key
  the session won matches by construction. It is `match`, `drift` naming each variable with
  `agw session restart <session>`, or `not-recorded` for a session not launched since this release,
  with the restart remedy. Until 0.24.0 an ancestor with no record enters `current` as its fallback
  table, the live resolution a restart would compose, through
  `workspaces.templates.resolve_live_template_with_provenance` for the workspace; a binding that no
  longer resolves makes the comparison `unverifiable`, as does a session or ancestor record that
  does not decode, with the existing applied-record issue codes, as the `env` comparison reports it
  ([section 7](#7-pending-changes)). From 0.24.0 an unrecorded ancestor makes it `not-recorded`
  ([section 6](#6-upgrade)). It is reported only when the status describe already observed
  (`sessions/manager/_queries.py:186-201`) is running: a stopped session has no environment to be
  stale, and its next start applies everything.

Both comparisons read rows, records and, for an unrecorded ancestor, the registry: they connect to
nothing and resolve no secret. Describe's existing observation of a session's live status is
separate and unchanged. `_session_instance_state` (`_queries.py:236-255`) gains the database, the
rows and the observed status. A pending session edit shows under `env` and a re-applied ancestor
under `launch-env`, so the two keys keep "pending" and "stale" apart within describe's existing
states (`instance_description.py:34`). `session attach` and `console attach` compose nothing, as
today.

## 9. `env show`

By default `show_env` (`env/show.py:77-179`) shows what a launch in the context would get from the
applied records: `applied_scopes` over the flags' context, rendered as today. With `--session` it is
a next-launch preview: the ancestors' applied records plus the session's current declaration, passed
as `applying`, since every launch applies it; what the running session has is describe's
`launch-env`. Each row is a variable the launch gets, its winning scope from `EnvScopes.winners`,
which replaces `_per_key_provenance` (`env/show.py:390-416`). An emitted row names its feature and
has no mark, and the table shows a row's declaring layer or feature in one column. `ResolvedEnvRow`
gains `declared_by` and `mark`, taken from the status of the row's winning scope: `"changed"` or
`"removed"` when that key is pending there (R7's pending changes beside the values), or
`"never-applied"`. `show_env` returns an `EnvView` of the rows and the per-scope statuses below. A
session's scope in the preview is what the launch applies, so its rows carry no mark.

From 0.24.0 a context with an unrecorded scope has no table, and `--resolve` resolves nothing there:
a launch would refuse, and winners computed without that scope could name, and reveal, a value the
launch would not use. The per-scope list still shows, with each remedy. Until then the fallback
supplies such a scope's entries, so the table is whole.

Below the table, a per-scope list gives each composed scope's status whatever the winners, from the
comparison describe uses (`env/inspection.py`'s per-component comparison): its pending additions,
changes and removals by key with the remedy, or "never applied" with the remedy for a scope with no
record. A record that is malformed or needs a newer release reads as that; only the malformed one
names a command, since applying would overwrite a record a newer release understands. Additions,
changes to shadowed keys and an empty or fully shadowed unrecorded scope show there, and only there.
In the preview, the session's entry gives what its next launch changes from the last (describe's
`env`), or, for a session with no record, "not applied since the upgrade" with `agw session restart`
(R8). Rows are authored variables; the managed identity rows stay as today's `identity` scope
(`env/show.py:115-128`), and anything a harness artifact sets at launch is not `env`'s and is not
shown, as today.

`--declared` shows the declared tables instead, from the per-scope declared resolution the pending
comparison uses, so a workspace whose binding does not resolve shows as unresolved rather than
silently empty. It leaves emitted `env` out, since that is no declaration. Secrets stay redacted
unless `--resolve` (`cli/commands/env.py:48-57`).

## 10. Tests

Behavior at boundaries, no prose assertions; fakes follow `tests/phase_b_support.py`,
`tests/_initializer_support.py` and `tests/instance_state_support.py`. "Resolves nothing" means a
`Resolver` and a source chain that raise when called.

| Requirement | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R1          | each verb in [section 4](#4-applying) writes its owner's complete record once, at its row: a fresh agent's, workspace's and VM's in the insert transaction, so a rolled-back create leaves none; `vm reinit` refused by its contract check writes none, and one whose Phase B fails keeps the new record; each batch agent worker writes only its agent; a `session create --new-workspace --new-agent` records both before the session composes; a session's record is written in `before_spawn` by `session create`, `start`, `restart` and `reconcile` and by `vm reconcile` starting a child, so a spawn that fails after the checkpoint leaves that attempt's record; `workspace repair` of a workspace whose template is not in config writes no record and warns, keeps an existing record and warns, and records once a template of that name is declared; editing a template and running `vm shell`, `agent exec` or a console pane writes no record; a startup recovery that finalizes an attempt without spawning again leaves that attempt's record matching, and an injected failure between spawn and acknowledgement leaves the record naming the spawned env; the batch reinit coordinator accepting an unchanged target keeps its `env` element, so the worker proceeds                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| R2          | with an ancestor scope's template edited after apply, every site in [section 5](#5-composing)'s table composes that scope's recorded values, in one test over the table's rows built with R8's fixture builder and then applied, and `vm exec`, `agent exec`, a session start, a console pane and agent setup each send them in the request; `target` and `compose` of one `EnvScopes` never trip `compose_env`'s drift check; readiness after an unapplied `env` edit reports setup current, and after an ancestor's apply reports it stale; `${agw:session_name}` in a recorded entry renders per session                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| R3          | no encoded record, operation log, describe output or `env show` without `--resolve` holds a resolved value (asserted against the fake's values); the payload holds no source name; decode refuses a value-shaped field, both arms, an unknown field, a missing or extra component, `ancestors` off a session, a `session` ancestor, and ancestors with both user scopes, raising errors that echo no payload value; on a host without private file permissions, `vm backup` includes `env` records holding plaintext                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| R4          | a secret's value rotated under its name reaches the next launch with no record write (`recorded_at` and `operation` unchanged) and no pending warning; a changed source chain is not pending; a variable moved between plaintext and secret, a renamed secret, an added, removed or edited variable each are                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| R5          | the added comparisons and the warning resolve nothing and connect to nothing; a console `add-shell` over a pending scope warns before it resolves; one composition warns once per scope and kind, and two compositions of one scope warn once; a batch `session start` and a batch `agent reinit` over a pending VM warn once, from the coordinator; agent create over a VM with pending `env` and setup inputs warns once, and without setup inputs does not; projection parity: a committed fixture of a setup declaration persisted by the pre-change `SetupInputs.declaration` decodes, re-encodes byte for byte from the new code's inputs, and reads as current to readiness; a first declared file on an owner with no `files` record still warns; an owner with no `env` record draws no `env` warning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| R6          | for a running session, re-applying an ancestor with a changed value makes `launch-env` drift with the restart remedy, an unchanged re-apply does not, and a changed interpolation context does not; a stopped session reports no `launch-env`; a session declaration edit drifts `env` and leaves `launch-env` matching; restart brings both to `match`; a session declaring an ignored `AGENTWORKS_SESSION` key reads `launch-env` `match` and artifact inspection current right after launch; over an unrecorded workspace, an admin re-applied with a changed key reads `drift` for that key and an edit to the workspace's template reads `drift` too, while an unchanged one reads `match`                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| R7          | `env show` shows recorded values after a template edit, marking the row changed, and `--declared` the edit; an added key shows in the per-scope list and adds no row; `--resolve` resolves a recorded secret whose declaration was removed; without it nothing resolves; an edit to a VM key shadowed by the admin shows in the per-scope list with its remedy, and an empty unrecorded scope is labelled; `--session` previews the session's current declaration over the ancestors' records, with no marks on its rows and its last-launch changes in the list, or the restart label for a session with no record; at the 0.24.0 removal, a context with an unrecorded workspace that declares a key the VM also sets shows no table, and `--resolve` resolves nothing                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| R8          | over a state with no `env` records, every site of [section 5](#5-composing) composes exactly the env it composed before this change, from shared fixtures, a workspace whose binding does not resolve included at a tolerant and a strict site; a session launched there records its ancestors with their live declaring layers, and that record decodes and reads `match` while those scopes stay unchanged, on the fallback or after an unchanged apply; describe is `not-recorded` and never `drift`; no warning is issued; doctor lists each VM, workspace and agent once and no session; the schema version is unchanged                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| R9          | every command's lock request is unchanged; a VM record rewritten between preparation and the set refuses agent create, agent reinit, workspace create, session create and session start with `StateConflictError` and no record written; agent reinit's completion check passes over its own write; no record write precedes the command's resolve; a workspace record that changes and changes back around a session start's preparation, and a VM record that does so around `agent create`'s, never yields the value in between; artifact capture runs outside any snapshot                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| Producers   | at every composing site a value emitted at each ancestor scope reaches the environment as it is, beats an outer declaration and loses to its own scope's, and every setup and artifact fingerprint is unchanged by it; a running session's `launch-env` drifts when an ancestor's emitted winner changes, appears or goes, or when text holding a placeholder moves between a declaration and a feature, and matches when plain text does or when only a beaten value changes; an escaped value renders back to itself, whatever placeholder it spells; a variable a session's own feature set is recorded by name alone and an ancestor's change to it leaves `launch-env` matching; emission draws no pending warning and leaves every owner's `env` record as it was; an emission replaced, by another connection, while `session create`, `start` or a batch start resolves reaches the environment and the record as it then stands, one that goes uncovers a declared secret that is resolved, and a record that is or becomes unreadable refuses the launch with nothing recorded, no session feature run and the old runtime untouched, before the launch's secrets resolve when it was so from the start; an unreadable record refuses a start or restart, single or batch, with every target's stored state, any replaced spec and the VM's power as they were, and blocks a reconcile and its dry run alike without starting a VM for it; a start or reconcile of a running session and a startup recovery need no feature record; an owner `session create` makes contributes what its features emitted; an unreadable record refuses `agent exec` and a session start, leaves `launch-env` `unverifiable` with its issue, and `env show` warns and shows declared `env`; at every composing site an emitted secret name reaches the environment as its current value, one that its own scope's declaration or an inner scope beats is never resolved, and the record, describe and `env show` hold its name alone; an emission that comes to name a new secret while `session create` or a batch start resolves refuses with a conflict and changes nothing, and running the command again succeeds |
| Codec       | round trip and canonical form, an empty component kept; a missing `declared_by` and a key in both a session's component and `ancestors` are refused; `canonicalize_env` keeps a future version as it is; doctor reports a malformed record `FAIL` and a future one `INFO`; an apply over a malformed record succeeds without reading it; describe's `launch-env` over a malformed session or ancestor record reads `unverifiable` with the issue code; composing from a malformed record refuses                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |

R10 adds no command, so it has no test of its own.

## 11. Collateral

- `docs/adrs/0030-operations-compose-env-from-applied-records.md`: operations compose `env` from
  each scope's applied record of references, applied by the scope's existing verbs, so the slice is
  authority for composition and not lifecycle evidence alone; authored plaintext rests in the state
  database and its backups because plaintext `env` is not sensitive (the operator's 2026-12-21
  ruling), and a sensitive value belongs in a secret, which a record holds by name only. ADR 0013
  needs no edit: its amendment already says the decision holds for `env`
  (`docs/adrs/0013-cli-side-secret-injection.md:19-22`), and the new ADR cites it.
- `cli/agentworks/db/README.md`: the key and its owners (`:57-63`), the evidence wording (`:57-68`)
  qualified for `env`, and an `env` section beside "Declared files applied state" (`:104`).
- `cli/README.md:326-385`: when an `env` change takes effect, pending and stale, the remedies, and
  `env show`'s applied default and `--declared`.
- `cli/agentworks/guide/guide-content/templating.md` (`concept-templating`): `:38-40`'s preview is
  of applied values, and `:41-43`'s "affects future invocations" becomes: an `env` edit waits for
  its scope's apply, which `env show` and describe show as pending.
- `cli/agentworks/secrets/guide-content/secrets.md` (`concept-secrets`): a record pins a secret's
  name; rotating its value needs no apply, naming a different secret does.
- `cli/agentworks/sample-config.toml:163-172`: env values take effect when their scope is applied.
- `docs/guides/idempotency.md`: an `env` row in the VM reinit, agent reinit and workspace repair
  tables (`:49-202`, `:323-347`), and an `env` section beside "Declared files" (`:206`).
- The next release's upgrade guide, in the shape of `docs/guides/upgrading-to-0.20.md`: `env` edits
  now wait for the scope's apply; unrecorded scopes compose from their declarations until 0.24.0;
  apply every scope `agw doctor` lists before then, and for a workspace whose template is not in
  config, an existing copy included, declare one of that name first, holding the files it should
  keep, since repair removes unchanged files it no longer declares.
- Docstrings that describe live resolution: `env/compose.py:1-20`, `SecretTarget`
  (`secrets/orchestration.py:70-98`), `SetupInputs.declaration` (`harness_setup/inputs.py:102-103`),
  `recheck.layer_inputs` (`:131-142`), and the composition roots' "warns ... files" sentences.
- `cli/commands/env.py`: `--declared` and the command's docstring.
- `docs/adrs/0024-database-backed-live-resources-are-registry-publishers.md`: its parity promise
  (`:119-121`) is qualified, since a launch resolves a recorded secret even after its last desired
  reference has moved on; inspection users are pointed at `env show`. No registry scan is added.
- What `USED BY` claims for a secret (`agw secret describe`, `docs/guides/resources.md`): it follows
  current declarations, while a launch uses the applied records, which `env show` lists.
- `docs/guides/features.md` and `capabilities/feature/README.md`: emitted `env` is never pending,
  and a running session reads as stale when a value it took from an ancestor's feature changes.
- Completions: none; a flag flows from Typer (`completions/README.md:10-14`).

## 12. Windows backup refusal

Its own PR, by the operator's 2026-12-23 ruling: an overlay holds only plaintext and secret names,
as an `env` record does, so a host without private file permissions no longer refuses it.

- Both checks (`vms/backup.py:76-77`, `:124-125`), `_host_supports_private_backup_permissions` and
  `_raise_windows_overlay_backup_error` (`:481-494`) go, with the `NoReturn` import if unused.
- `has_vm_owner_tree_desired_overlay` (`db/instance_state.py:497-499`), whose only caller was the
  first check, goes, and `_vm_owner_tree_desired_overlay_rows` loses `limit_one` (`:506-514`).
- The two refusal tests (`tests/vms/test_backup_vm.py:380`, `:409`) and the assertion at
  `tests/db/test_instance_state.py:940` go, and the export test swaps its Windows skip
  (`tests/vms/test_backup_vm.py:239`) for `pytest.mark.windows`, which the Windows CI job selects
  by, so it covers the platform being enabled.
- Collateral: `cli/command-reference.md:995-998`, `cli/agentworks/sample-config.toml:86-88` and
  `db/README.md:35`.
