# Files config: low-level design

<!-- cspell:ignore lstat kubeconfig unlogged -->

Status: draft. Builds on the accepted [FRD](./frd.md) and the [HLA](./hla.md). Code citations are
`file:line` under `cli/agentworks/` at `95065ebf6` (0.20.1) unless a path says otherwise.

## 1. Modules

| Module                         | Holds                                                                                    |
| ------------------------------ | ---------------------------------------------------------------------------------------- |
| `declared_files/entry.py`      | `FileEntry` and its three arms, the per-scope table types, `file_references`             |
| `declared_files/paths.py`      | the key rules per scope, at load                                                         |
| `declared_files/record.py`     | the `files` payload codec: `encode_`, `decode_`, `canonicalize_`, `read_`, `write_files` |
| `declared_files/prepare.py`    | `PreparedFiles`: resolution before the lock, redactions                                  |
| `declared_files/apply.py`      | `FilesPlace`, `apply_files`: observe, ownership, write, remove, record                   |
| `declared_files/inspection.py` | the describe comparison and the pending-change warning                                   |
| `applied_set.py`               | kind-neutral: `SetComparison`, `compare`, `warn_pending`                                 |

The package is named for what it holds and kept apart from `execution/files.py`. `applied_set.py`
imports nothing from it, so `env` can supply its own projection later (R10).

## 2. Schema

### Entry model

`declared_files/entry.py`, built as `env/entry.py:38-136` is:

```python
class TextFileEntry(AgwModel):      # title "text"
    text: str                       # literal: no interpolation

class SecretFileEntry(AgwModel):    # title "secret"
    secret: Annotated[str, SecretRef(usage="a file's content")]

class SourceFileEntry(AgwModel):    # title "source"
    source: NonBlankStr             # validate_artifact_source, as artifacts/declarations.py:28-37

class FileEntry(AgwRootModel[Annotated[TextFileEntry | SecretFileEntry | SourceFileEntry, StructuralUnion()]]):
    def referenced_resources(self, key, source, declared_by=None) -> list[SecretReference]: ...

FilesTable = dict[str, Annotated[FileEntry, MergeStrategy.REPLACE]]
VMFiles = Annotated[FilesTable, AfterValidator(vm_files)]  # likewise AccountFiles, WorkspaceFiles
```

`text` is artifacts' term for inline content (`artifacts/declarations.py:60-61`) and is literal, so
the recorded digest is of the bytes written and describe cannot call a file current while it holds
stale rendered text. Its content kind, in records and describe, is `plaintext`, `env`'s word. There
is no scalar shorthand, since a bare string under `files` reads as content or as a path. Models set
`hide_input_in_errors` (`artifacts/declarations.py:25`). Content is bounded by
`DEFAULT_CAPTURE_LIMITS.member_bytes` (16 MiB, `package_sources.py:31`).

Modes are fixed by scope, with no per-entry field: VM `0644`, VM secret `0600`, admin and agent
`0600`, workspace `0660` with the workspace group, which is also what the canonical ACL keeps
(`workspaces/acls.py:31-36`).

### Where it attaches, merge and edges

| Model                                             | Field                   | Resolved carrier                                         |
| ------------------------------------------------- | ----------------------- | -------------------------------------------------------- |
| `VMTemplate` (`vms/template.py:173`)              | `files: VMFiles`        | `ResolvedVMTemplate.files` (`vms/templates.py:47`)       |
| `AdminConfig` (`vms/admin.py:178`)                | `files: AccountFiles`   | the model itself                                         |
| `AgentTemplate` (`agents/template.py:174`)        | `files: AccountFiles`   | `ResolvedAgentTemplate.files` (`agents/templates.py:48`) |
| `WorkspaceTemplate` (`workspaces/template.py:96`) | `files: WorkspaceFiles` | `ResolvedTemplate.files` (`workspaces/templates.py:37`)  |

Each sits beside `env`, defaulting to empty, with a docstring that is the schema reference and the
generated sample (`manifests/samples.py:1-15`). Instance specs carry it through the same models
(`instance_overlay_codec.py:19`); `SessionTemplate` gains nothing, so `files` there is an unknown
field (R1).

`merge_resolved_template_layer` converts `env` to dumps and back around `merge_activation_layer`
(`template_layers.py:45-48`, `:61-64`), and admin's `_merge_template` does the second half
(`vms/admin_templates.py:191`). Both loop over one table of entry-table fields
(`{"env": EnvEntry, "files": FileEntry}`) instead. Entries merge by key with whole-entry
replacement.

`file_references` mirrors `env_references` (`env/entry.py:140-166`). Each `effective_references`
adds it beside its `env` line, attributing the declaring layer by provenance at `("files", key)`
(`vms/template.py:50-51`, `vms/admin.py:48-49`, `agents/template.py:50-51`,
`workspaces/template.py:44-45`), so a secret file auto-declares its secret as an `env` secret does.
`source` adds no edge, as artifact sources add none (`artifacts/declarations.py:183-205`).

### Key rules

At load, through the table's validator: every key is printable, holds no backslash (as
`preserve_bytes` patterns, `artifacts/declarations.py:50`), no empty, `.` or `..` component and no
trailing `/`. That component rule is `normalize_destination`'s (`sources.py:214-226`), moved into a
shared predicate both use; `_refuse_managed` (`sources.py:232-238`) becomes a predicate
`managed_conflict(relative)` with each caller keeping its message.

| Scope     | Key form                 | Refused at load                                                                      |
| --------- | ------------------------ | ------------------------------------------------------------------------------------ |
| VM        | absolute                 | `/`; is or lies beneath `/home` or `/root`; is or lies inside an Agentworks tree     |
| Admin     | relative, no leading `~` | is, holds or lies inside `home_layout.SETUP_WRITTEN`                                 |
| Agent     | as admin                 | as admin                                                                             |
| Workspace | relative                 | any `.git` component, case-insensitive as artifact members (`package_sources.py:70`) |

Account keys refuse `~` so that one file has one key. The lists guard the major collisions, paths a
later setup step rewrites on every run and an operator might plausibly declare:

- `home_layout.SETUP_WRITTEN`: `MANAGED` (`vms/home_layout.py:40`), the profile and rc files that
  receive source lines (`.profile`, `.bashrc`, `.zprofile`, `.zshrc`;
  `vms/initializer/shell_env.py:57-58`), `.gitconfig` (`git_config.py:19`,
  `git_credentials/reconcile.py:284`), and the mise config and lockfile
  (`vms/initializer/mise.py:89`, `:121`). `MANAGED` alone stays the dotfiles destination's rule,
  since dotfiles may own the mise config.
- `vms/system_layout.SETUP_WRITTEN`: the trees `/opt/agentworks`, `/var/lib/agentworks` and
  `/run/agentworks` (`artifacts/publication.py:31`, `execution/detached_program.py:42`,
  `sessions/tmux.py:30`, `:44`), and `/etc/profile.d/agentworks-identity.sh` and `/etc/zsh/zprofile`
  (`vms/initializer/shell_env.py:282-283`). The two constants move here and `shell_env` imports
  them.

A path a later Agentworks change starts rewriting conflicts with a declared file until it is listed.

A VM `secret` key at or beneath `/etc/skel` is also refused at load: `useradd -m` copies the
skeleton into every new account (`agents/initializer.py:83`), which would carry a root-only secret
out of its scope. Plaintext skeleton files stay allowed.

Every other scope's root on the VM, the workspaces root and existing workspaces included, is known
only there, so a key is checked against them by identity where it lands ([section 7](#7-observe)).
Harness setup and artifact publication choose their paths during setup, so they are guarded there
([section 8](#8-ownership-and-removal)). Two more checks need facts known only when an operation
prepares, and run then, before any prompt ([section 4](#4-preparation-before-the-lock)):

- a VM key naming the admin's grant `/etc/sudoers.d/<admin>`
  (`capabilities/vm_platform/sudoers.py:29-33`) is refused by exact name, since a byte-identical
  declaration would otherwise adopt the grant and delete it when the declaration is dropped; the
  operator's own sudoers fragments stay allowed;
- an account key that is, holds or lies inside the effective dotfiles destination is refused,
  rendered and expanded as setup does (`vms/initializer/driver.py:641-660`,
  `agents/initializer.py:400-415`, `sources.py:241-255`), since the later dotfiles sync replaces a
  local destination whole (`sources.py:382-391`).

## 3. The applied set

### Key and payload

`AppliedStateKey.FILES = "files"` (`db/instance_state.py:37-43`), valid for `vm`, `agent` and
`workspace` (`db/instance_state.py:61-74`). Payload version 1:

```json
{
  "components": {
    "agent": {
      "entries": [
        {
          "key": ".kube/config",
          "mode": 384,
          "declared_by": { "kind": "agent-template", "name": "dev" },
          "content": { "kind": "secret", "name": "kubeconfig" }
        }
      ]
    }
  }
}
```

- `components`: `vm` and `admin` for a VM (each step replaces its own), `agent`, or `workspace`.
- `key`: absolute for `vm`, relative to the scope's root otherwise, so a rehomed workspace keeps its
  record.
- `mode`: the fixed mode the entry was written with, derived from its scope and content kind.
- `content`: `{"kind": "plaintext", "sha256"}`, `{"kind": "secret", "name"}`, or
  `{"kind": "source", "source"}`.
- `git_excludes` (workspace only): exclusion claims as `NativeClaim` dumps
  (`harness_setup/model.py:19-38`).

Entries sort by key, so equal sets encode identically.

### Codec

`declared_files/record.py`, outside the db package as `harness_setup/state.py:30-64` is. The decoder
is a trust boundary: it re-runs the scope's load-time key rules, checks the content kind and that
the components match the owner kind, and raises `StateError` naming no payload value.
`canonicalize_files` joins backup's per-key dispatch (`vms/backup.py:188-198`) and the doctor read
decodes it (`doctor_state.py:450-475`). `db/README.md` lists the key.

### Comparison

```python
@dataclass(frozen=True)
class SetComparison:
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]

def compare(wanted: Mapping[str, Hashable], recorded: Mapping[str, Hashable]) -> SetComparison: ...
```

Files project each entry to a tuple of mode and reference: `(mode, "plaintext", sha256)`,
`(mode, "secret", name)` or `(mode, "source", source)`. A secret's value and a source's content are
not compared: content behind an unchanged reference is not a declaration change (R9). `declared_by`
is not compared. An absent component is the empty mapping.

## 4. Preparation, before the lock

`PreparedFiles` is built per component from the resolved template and its provenance
(`vms/templates.py:263`, `agents/templates.py:134`, `workspaces/templates.py:129`,
`vms/admin_templates.py:21`). It applies those preparation-time key rules, captures each `source`
once with `PackageCapture.capture` (`package_sources.py:162-175`; one member, no directory, fetched
on the workstation as artifact sources are), and registers each secret by name with
`resolver.register_name` (`secrets/resolver.py:128-144`), joining the command's one prompt. After
`resolver.resolve()`, `contents(values)` gives each key's bytes (secrets encoded UTF-8, text and
sources verbatim) and `redactions(values)` the file secrets' values.

The redactions join every operation log the step writes into, whether or not native setup inputs
exist: `vms/manager/lifecycle.py:472-479`, `vms/manager/reinit.py:376-380`,
`agents/realize.py:125-130`, `agents/manager/lifecycle.py:800-804`, `workspaces/realize.py:138-140`,
and repair's `operation_log` (`workspaces/manager/repair.py:154`), which takes none today.

| Command                                      | Prepared beside                                                   |
| -------------------------------------------- | ----------------------------------------------------------------- |
| `vm create`                                  | `prepare_vm_setup`, `vms/manager/lifecycle.py:324-328`            |
| `vm reinit`                                  | `prepare_vm_setup`, `vms/manager/reinit.py:259-263`               |
| `agent create`                               | `prepare_agent_setup`, `agents/manager/lifecycle.py:175-182`      |
| `agent reinit`                               | `prepare_agent_setup`, `agents/manager/lifecycle.py:710-717`      |
| `workspace create`                           | `prepare_workspace_setup`, `workspaces/manager/create.py:277-282` |
| `session create --new-agent/--new-workspace` | `sessions/manager/_create_build.py:349-365`                       |
| `workspace repair`                           | after the row reads, `workspaces/manager/repair.py:122-137`       |

`workspace repair` already resolves its live template under the lock for git identity
(`workspaces/manager/repair.py:443-450`); it now resolves it with provenance before the gate. A
template that no longer resolves skips the files step, with a warning when a record exists, and
removes nothing. `gated_vm_boundary` (`vms/manager/boundary.py:198-219`) gains
`secret_names: Sequence[str] = ()`, registered beside its targets (`:179-183`): its `targets` are
`env` chains merged across scopes (`secrets/orchestration.py:70-118`), which file secrets are not.

## 5. Under the lock

Files add no lock entity. Right after each command's existing re-checks:

| Command            | After                                                                |
| ------------------ | -------------------------------------------------------------------- |
| `vm create`        | the vm exclusive (`vms/manager/lifecycle.py:387`)                    |
| `vm reinit`        | `require_unchanged` (`vms/manager/reinit.py:350-355`)                |
| `agent create`     | `require_request_unchanged` (`agents/manager/lifecycle.py:242-247`)  |
| `agent reinit`     | `require_request_unchanged` (`agents/manager/lifecycle.py:763-767`)  |
| `workspace create` | `require_unchanged` (`workspaces/manager/create.py:327-330`)         |
| `session create`   | `require_layers_unchanged` (`sessions/manager/_create.py:486-495`)   |
| `workspace repair` | `require_request_unchanged` (`workspaces/manager/repair.py:158-160`) |

the command:

1. reads the component's `files` record, which is read nowhere before the lock;
2. builds the component's forbidden roots from rows read now: every other scope's root on the VM.
   For the VM that is `/home`, `/root`, the Agentworks trees, `config.paths.vm_workspaces`, every
   workspace row's `stored_workspace_path` (`workspaces/guest.py:55`) and every account home; for a
   workspace, every other workspace and every account home; for an account, every workspace and
   every other account home. A root counts only where it lies beneath the component's own root,
   since only those can hold one of its keys: an inner workspace's files are its own, while the
   outer workspace's keys stop at the inner root. A workspace nested in another (rehome accepts a
   destination inside a different workspace, `workspaces/manager/rehome.py:132`) or a home holding a
   workspace therefore never puts one file in two scopes.

`workspace repair` now prepares files from its stored template binding and overlay before its gate,
so under its lock it also runs the layer re-check `session create` uses, `require_layers_unchanged`
(`recheck.py:152`).

`resolve()` already guarantees every registered secret has a value, so no secret re-check is added.
The config and manifest files are not re-read: an edit made while the command prompts is applied by
the next application and shows as pending until then (R9), as for every other declaration.

## 6. The application step

```python
@dataclass(frozen=True)
class FilesPlace:
    component: Literal["vm", "admin", "agent", "workspace"]
    root: str                   # "/", the account home, or the workspace's addressable path
    group: str | None           # "root" for the VM, the workspace row's linux_group, None for an account
    elevated: bool              # VM files only
    forbidden: tuple[str, ...]  # every other scope's root, from section 5

def apply_files(writer: Files, admin: Files, place: FilesPlace, desired, recorded,
                checkpoint) -> AppliedComponent: ...
```

1. **Observe** every desired and recorded key in one request ([section 7](#7-observe)).
2. **Decide** each key ([section 8](#8-ownership-and-removal)). Any refusal raises before anything
   is written.
3. **Exclude** a workspace's declared paths from Git, and refuse each secret path Git does not
   report untracked and ignored ([section 9](#9-workspace-git-exclusion)).
4. **Write** each entry whose observed digest, mode or owner differs from its content and the
   scope's fixed mode and owner with
   `writer.write_if(path, data, expected=<observed digest or None>, mode, parent_mode, group, elevated)`
   (`execution/files.py:166-200`), with a checkpoint after each; a workspace secret entry is
   recorded before its write instead ([section 10](#10-secret-files-stay-in-their-scope)). An
   unchanged recorded secret matches its observed digest and is skipped; a rotated one is rewritten.
   An adopted file that already matches is recorded without a write.
5. **Remove** each recorded key no longer declared: `remove_if(path, expected=<observed digest>)`
   (`execution/files.py:291-295`), with a checkpoint after each.

Parent modes are publication's (`artifacts/publication.py:299-303`): `0755` as root, `0700` in a
home, `2770` in a workspace. VM files pass `group="root"`, so a file created under a setgid
directory still converges to `root:root`. Existing workspaces use the row's `linux_group`
(`recheck.py:86`), which repair already reads (`workspaces/manager/repair.py:162`); only workspace
create, which has no row yet, uses `workspace_group(name)`.

| Scope     | Runs at                                                                                                                         | Writer                               | Record                              |
| --------- | ------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ | ----------------------------------- |
| VM        | `_phase_b_setup`, after `_resolve_apt_sources` (`vms/initializer/driver.py:410-415`), before `_preserve_ssh_host_keys` (`:421`) | the admin's `files`, `elevated=True` | direct; the row exists (`:144-145`) |
| Admin     | right after VM files: the admin home exists after Phase A, and system install commands run as the admin later                   | the admin's `files`                  | direct                              |
| Agent     | first in Phase 2, after `agent_files` (`agents/initializer.py:310-313`)                                                         | `agent_files`                        | create: buffered; reinit: direct    |
| Workspace | after `create_vm_workspace` (`workspaces/realize.py:141`), before native setup (`:143`)                                         | admin `Files` with the group         | buffered                            |
| Repair    | after step 2, admin in the group (`workspaces/manager/repair.py:202-212`), before ownership (`:214`)                            | as workspace                         | direct                              |

Observation runs as root through the admin's access in every scope (`agents/initializer.py:214` for
agents). `run_initialization` and `_phase_b_setup` (`vms/initializer/driver.py:151-170`,
`:376-391`), `create_agent_on_vm` (`agents/initializer.py:160-171`), `realize_agent`
(`agents/realize.py:59-78`) and `realize_workspace` (`workspaces/realize.py:49-63`) gain the
prepared components. Repair's step follows the admin joining the group, since a non-root writer can
set only a group it belongs to.

A refusal raises in create and reinit: Phase B marks the VM `failed`
(`vms/initializer/driver.py:230-234`), creates roll back their place, and reinit stops with its
confirmed prefix recorded. In `workspace repair` any files-step failure, a refusal or a request that
fails (connectivity, a write conflict), is reported, the remaining recovery steps (ownership, mode,
ACL, traversal, membership) still run, and repair then exits non-zero by raising it.

## 7. Observe

`execution/file_program.py` gains one read-only batched operation, `observe`, beside `read` and
`stat` (`_READERS`, `execution/file_program.py:468`). For each path it walks with `_Walk`
(`:98-140`), so a link on any component is reported as `link` (`ELOOP`, `:89-95`) and a file where a
directory belongs as `other`. It reports the destination's state through `_stat`'s logic
(`:214-241`): `absent`, `directory`, `other` or `file` with digest, mode, uid and gid, which the
same `fstat` already reads (`:226-229`). The same request resolves the scope's owner and group names
to the uid and gid the step compares against. `Files.observe(paths, roots, elevated)`
(`execution/files.py:139-164` is its sibling) adds `observe` to `_UNLOGGED_STREAMS` (`:47-48`),
since its output carries digests.

A link on any component, the root included, is refused: the file program would refuse that path at
its first write (`execution/file_program.py:13-15`). Containment is checked by spelling and by
identity, and either match refuses the key, naming the root. By spelling: a key at or beneath a
forbidden root's path (`_inside`, `artifacts/native/layout.py:148-150`, moving to
`execution/files.py` as `is_beneath`). This covers a root that is missing, such as a workspace
directory awaiting repair, whose place the step would otherwise create, since `write_if` creates
missing parents (`execution/file_program.py:291-292`). By identity: the request stats each existing
forbidden root, following links on the root itself, and the walk records the device and inode of
each directory it passes below the scope's root; a key whose way passes through a root's identity is
refused. A link to a root, or a bind mount of one, such as the bind-mounted workspace storage the
sample config describes (`cli/agentworks/sample-config.toml:79`), shares the root's identity and is
caught. A bind mount of a directory beneath a root, elsewhere, is not. A workspace adds
`<root>/.git` to the batch to learn whether it has a clone.

## 8. Ownership and removal

Harness setup's destinations are not known before it runs. The prepared plan, `SetupInputs`
(`harness_setup/inputs.py:38-48`), carries activations and the artifact snapshot, not paths; each
integration chooses its paths during setup: a workspace's settings and MCP documents at fixed places
under the root (`plugins/_harness_native/native.py:191-212`), a user's under the tool home a login
shell reports on the guest (`artifacts/native/layout.py:68-120`), and artifact files through the
integration's application (`artifacts/publication.py:47-95`). Settings mappings record no claims
(`harness_setup/model.py:23`), so no record names those documents either.

The files step therefore runs first and hands its component's paths to harness setup as `reserved`:
`SetupInvocation` (`capabilities/harness_integration/setup.py:22`) gains `reserved: frozenset[str]`,
filled by `apply_vm_setup`, `apply_agent_setup` and `apply_workspace_setup`
(`harness_setup/lifecycle.py:207`, `:267`, `:317`).

- `publish_config` (`artifacts/config_files.py:13-35`), through which settings and MCP documents are
  written (`plugins/_harness_native/native.py:144`, `artifacts/native/mcp.py:308`), refuses a
  reserved path, so the integration's setup fails with a reason naming the declared file and joins
  the operation's setup failures.
- `publish_artifacts` (`artifacts/publication.py:129-274`) never adopts or publishes a reserved path
  (`:266-270`).

A path can already belong to the scope's artifact record, as when the operator moves an artifact to
a `files` entry. Whenever the files step takes such a path, by adopting the file or by writing it
because the file is absent, it removes it from the artifact record, through the native setup codec,
in the same atomic `replace_applied_slices` call as its own checkpoint
(`db/instance_state.py:533-540`), under the same lock; dispatch re-reads its record after the files
step (`harness_setup/dispatch.py:149`), so the hand-off is never written back stale. The hand-off
holds whether or not harness setup runs afterwards, as it does not in `workspace repair`. One path
never has two Agentworks owners, and neither owner's retirement deletes the other's file.

Since files run before harness setup in every operation, this catches a collision on the first
create. In the other order, harness setup having written the path in an earlier operation, the files
step meets an existing unrecorded file and refuses it unless it already holds the declared content
(R4). Plugin and marketplace contents are placed by the native CLI inside the tool home, at paths
Agentworks does not choose; a declared file there is not guarded.

| Recorded | Observed                                  | Declared: outcome                              | Undeclared: outcome                                 |
| -------- | ----------------------------------------- | ---------------------------------------------- | --------------------------------------------------- |
| no       | `absent`                                  | write                                          | (not applicable)                                    |
| no       | `file` holding the declared content       | adopt: record, rewrite if mode or owner differ | (not applicable)                                    |
| no       | anything else                             | refuse: no record of it (R4)                   | (not applicable)                                    |
| yes      | `file`                                    | rewrite when digest, mode or owner differ      | remove                                              |
| yes      | `absent`                                  | write                                          | drop from the record                                |
| yes      | `link`, `directory`, `other` or forbidden | refuse (R4)                                    | drop from the record with a warning, path untouched |

A refusal names the path and the scope, and says that removing the file lets Agentworks write it.

A file holds the declared content when its observed digest equals the digest of the bytes the step
would write; for a secret that is the resolved value, hashed in memory and never recorded. An
adopted file is Agentworks' from then on: removing its declaration removes it, and it takes the
scope's fixed mode and owner, so an executable bit is not kept.

The step checkpoints after each confirmed write or removal, so a failure part way leaves at most the
one file being written in a state the record does not show, plus the temporary sibling a killed
write leaves (`execution/file_program.py:252-260`):

- a new file still holding its declared content is adopted by the next application;
- a new file whose content changed before the next application (an edited declaration, a rotated
  secret or a moved Git reference) is refused, naming the path, and removing it clears the refusal;
- a new plaintext, account or VM file whose entry was removed from the declaration before the next
  application is never observed again and stays on the VM;
- a workspace secret entry is recorded before its write; when the write is refused (a conflict,
  because someone else created the file since it was observed, or a denial) the step removes the
  entry from the record again, so Agentworks never claims a file it did not write. Only a failure
  whose outcome is unknown, such as a dropped connection, leaves the entry recorded: the next
  application then treats the path as its own, and describe reports it current meanwhile;
- a rewritten entry still carrying its old reference compares as changed and is rewritten, and a
  removed one still recorded is observed `absent` and dropped.

`write_if` opens the existing file as the writer (`execution/file_program.py:311`), so a file the
scope's writer cannot read, such as a root-owned file in an account home, fails its write as a
denial naming the path, after the changes before it are recorded.

An existing owner (VM after Phase A, `vm reinit`, `agent reinit`, `workspace repair`) writes each
checkpoint with `replace_applied_slices` (`db/instance_state.py:533-577`). A fresh agent or
workspace has no row, so its checkpoints stay in memory, as native setup's do with `buffered=True`
(`harness_setup/dispatch.py:188-190`), and the caller writes the last one in the transaction that
inserts the row (`agents/realize.py:176-194`, `workspaces/realize.py:162-176`). A failed create
removes the place with its files (`agents/realize.py:106-115`, `workspaces/realize.py:97-128`); if
that rollback fails no row exists, and a retried create refuses the leftover home
(`agents/initializer.py:66-83`) or occupied path.

Reused from publication: a checkpoint after each change (`artifacts/publication.py:203`, `:218`,
`:268-273`), adopting a matching unowned file, conditional `write_if`/`remove_if` against the
observed digest, refusing a directory at a file destination (`_observe`, `:284-289`), and parent
modes.

Removal leaves parent directories in place, as R6 asks only for files.

## 9. Workspace Git exclusion

When the workspace has a clone or the record holds exclusion claims, the step calls
`reconcile_workspace_excludes` (`artifacts/git_excludes.py:118-273`) before it writes anything, with
`files=()`, `shared_paths` set to the declared paths and the record's `git_excludes` as `claims`,
saving them in the record. `integration` is renamed `origin`, and a `label` selects the marker word
and message noun: files write `# agentworks files <marker>` where artifacts keep
`# agentworks artifact <marker>` (`:58-61`), so each pair's comment names what wrote it. The marker
digest already includes the origin (`:56-59`), so the two never read each other's pairs. For a
plaintext file, problems warn and leave it applied (`:172`).

A secret file needs Git's own answer. A tracked path is one a local exclude cannot hide (the helper
skips it, `:204-207`), and a rule elsewhere can re-include an excluded path. So before writing any
secret file, the step asks Git in the clone, as the admin who owns it (Git refuses a clone another
user owns), in one request, which secret paths are tracked (`git ls-files -z -- <paths>`) and which
are ignored (`git check-ignore -z -- <paths>`), and refuses a path that is tracked, not ignored, or
could not be checked, naming it, before any write.

Workspace delete and rehome treat these claims as artifact claims, beside
`workspaces/manager/delete.py:256` and `workspaces/manager/rehome.py:315` (`prior_workspace`,
`harness_setup/cleanup.py:179-189`).

## 10. Secret files stay in their scope

A secret file never leaves its scope's place on the VM (R5, R6). Account and VM places are never
archived off the VM; a workspace's tree is, by three commands.

**Recorded before written.** A workspace secret entry is recorded before its file is written. A
secret records only its name, so the record claims nothing about content, and whatever a failed
write leaves is covered by the exclusions below.

**Archives.** `vm backup` and `workspace copy` exclude every recorded secret file of the workspace
they archive and every temporary file the file program names (`.agentworks-tmp-`,
`execution/file_program.py:68`), and hold that workspace's lock shared from reading its record until
the archive is packed, so a repair cannot publish a secret between the two:

- `vm backup` takes no workspace lock today (`vms/backup.py:81`); it gains each archived workspace,
  shared, after its gate, so no lock is held while a secret source prompts. A workspace lock also
  holds the VM shared (`native_locks/__init__.py:12`), so backup is refused at once, naming the
  holder, while a repair, a `vm reinit` or another change holds either (R11). Its
  `tar ... -C / -- <members>` (`vms/backup.py:306-309`), each member the workspace path without its
  leading slash, gains `--wildcards --exclude=<member>/*.agentworks-tmp-*`, then
  `--anchored --no-wildcards` and one `--exclude=<member>/<key>` per recorded secret file, before
  `--`.
- `workspace copy` already holds the source workspace shared (`workspaces/manager/copy.py:336-353`).
  Its `tar czf - -C <workspace> .` (`:206`) gains the same options, with `./` in place of the
  member.

A recorded key is matched literally from the member's start, so a key holding `*` or `?` excludes
only itself. The source workspace's record still lists those paths, so restoring its tree from a
backup leaves them absent and its next `workspace repair` writes them again.

**Rehome.** `workspace rehome` copies the tree with `rsync` or `cp -a` and by default keeps the old
directory (`workspaces/manager/rehome.py:259-262`, `:328-336`). The secret files move with the
workspace; once the row is rebound, rehome removes each recorded secret file from the retained old
tree, conditional on the digest observed there, and warns naming any it could not remove. A crash
between the rebind and that removal leaves them in the old tree with no warning; the ADR names this,
and removing the old directory clears it. With `--remove-old` the old tree goes whole.

**Copies.** A copy excludes the source's recorded secret files. What its own next repair applies is
whatever its template binding (`workspaces/manager/copy.py:320`) resolves to. The new ADR states
these boundaries.

## 11. Pending changes

A scope's files are not current when its declared set differs from its record. Describe computes it
from the declarations and the record alone: it resolves no secret, captures no source and connects
to nothing.

Describe reuses `comparisons` (`instance_description.py:97-103`). `include_declared_files`, beside
`include_native_setup` (`harness_setup/inspection.py:25-56`), adds one `InstanceComparison` per
component, keyed `files` (agent, workspace) or `vm-files` and `admin-files`, in state `match` or
`drift`, with a `ComparisonDifference` per added, changed or removed path (`field` the path,
`recorded` and `current` the projected references or `null`). `InstanceComparison` gains
`remedy: str | None`, rendered after its differences and in JSON. A declaration that does not
resolve gives `unverifiable` with `CURRENT_DECLARATION_UNRESOLVED`; a malformed record gives
`unverifiable` with the existing applied-record codes. The record also appears as lifecycle evidence
(`files: recorded`), listing each path with its content kind and mode. A file's status is its
comparison's per-path difference: current unless listed.

No describe or show reveals content (R7). `project_resolved_spec`
(`resources/resolved_spec.py:84-103`) dumps every field, so it projects each `files` entry's `text`
as `{"kind": "plaintext", "sha256"}`; that covers describe's current declarations
(`instance_description.py:329`, `vms/manager/inspect.py:838`, `:851`) and `agw resource show`
(`resources/show.py:123`). `agw resource show` also model-dumps the raw declaration for its JSON and
human output (`project_declaration`, `resources/show.py:65`), which gets the same projection. The
stored instance spec shown beside them gets the same projection where it is built
(`instance_description.py:280`, `vms/manager/inspect.py:822`, `:831`).
`single_declaration_instance_state` (`instance_description.py:231-354`) passes the layered
resolution it already computes to the comparison, and `_vm_instance_state`
(`vms/manager/inspect.py:723`) its vm and admin resolutions.

A command runs against a scope when it composes that scope's environment. Each composition root
calls `warn_if_pending` for every composed scope that has a row, which reads that scope's record and
warns through `applied_set.warn_pending`:

| Composition root                                                                                            | Scopes                        | Commands                                                                          |
| ----------------------------------------------------------------------------------------------------------- | ----------------------------- | --------------------------------------------------------------------------------- |
| `_resolve_vm_admin_env_scopes` (`vms/manager/_helpers.py:46`)                                               | vm, admin, workspace          | `vm shell`, `vm exec`                                                             |
| `_resolve_agent_direct_env_scopes` (`agents/manager/_common.py:134`)                                        | vm, agent, workspace          | `agent shell`, `agent exec`                                                       |
| `_resolve_session_env_scopes`, `_session_secret_target_pre_create` (`sessions/manager/_env.py:132`, `:223`) | vm, workspace, agent or admin | `session create`, `start`, `restart`                                              |
| `_resolve_pane_env`, `_resolve_admin_env` (`sessions/multi_console/secrets_env.py:256`, `:345`)             | vm, workspace, agent or admin | `console create`, `start`, `restart`, `attach`, `add-sessions`, `restore-session` |

`output.py`'s per-request dedupe (`output.py:724-757`) generalizes: `_warned_deprecations` becomes
`_warned_keys`, `reset_deprecation_warning_scope` becomes `reset_warning_scope` (called at
`bootstrap.py:58`), and `warn_once(message, *, key)` joins `deprecation`, which keeps its
suppression check. The key is `pending:<kind>:<owner kind>:<owner name>:<component>`. A scope the
same command creates has no row yet and is skipped; applying commands apply instead of warning.

Remedies: VM and admin files `agw vm reinit <vm>`, agent `agw agent reinit <agent>`, workspace
`agw workspace repair <workspace>`.

## 12. Tests

Behavior at boundaries, no prose assertions; fakes follow `tests/phase_b_support.py`,
`tests/_initializer_support.py` and `tests/instance_state_support.py`.

| Requirement | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R1          | each model accepts the three forms and refuses zero or two; a session template refuses `files`; layers merge by key; a secret entry yields an auto-declared secret edge attributed to its layer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| R2          | in request order, VM then admin files precede `_preserve_ssh_host_keys`, agent files precede the profile write, workspace files precede native setup, repair's follow group membership; no scope's files appear in another's set                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| R3          | the key table row by row, one path per list entry; a VM secret beneath `/etc/skel` refused at load; the admin's grant and the dotfiles destination refused at preparation; `observe` run locally on POSIX against a temporary tree reports links (root included), owners and identities; a key reaching another scope's root through a nested workspace, a home holding a workspace, a linked root or a bind-mounted alias is refused; a refusal issues no write                                                                                                                                                                                                                               |
| R4          | an unrecorded file holding the declared content, a secret's included, is recorded, and rewritten only when its mode or owner differ; an unrecorded differing file refuses with no write; a recorded file edited or re-owned on the guest is rewritten; a VM file under a setgid directory converges to `root:root`; a declared settings or MCP document fails that integration's setup on the first create; publication never adopts or publishes a reserved path; adopting an artifact-owned path removes it from the artifact record in the same checkpoint, in repair too; an undeclared recorded link is dropped untouched                                                                 |
| R5          | a VM secret file is written `0600` as root's; the record, operation log, describe output and request arguments hold no secret value; an unresolvable secret refuses before the scope changes anything on the VM; a workspace secret is recorded before it is written; a tracked, un-ignored or uncheckable workspace secret path refuses before any write; real GNU tar, run locally on POSIX against a temporary tree with each command's exact options and members, omits the recorded secret files and the file program's temporary files, a key holding `*` included; backup and copy hold each archived workspace shared; rehome removes recorded secret files from the retained old tree |
| R6          | an undeclared entry is removed and its parent directories kept; owner delete leaves no `files` record; a failure after each write or removal leaves each case section 8 names behaving as it says; a file the writer cannot open fails as a denial naming the path, with the earlier changes recorded                                                                                                                                                                                                                                                                                                                                                                                          |
| R7, R9      | describe and `agw resource show`, its raw declaration included, never print a `text` value; describe shows the record with modes, `match` or `drift` with each added, changed and removed path and the remedy, and connects to nothing; a rotated secret or changed source content is not drift; two compositions of one scope warn once                                                                                                                                                                                                                                                                                                                                                       |
| R8          | codec round trip and canonical form; decode refuses a bad key, content kind or component; editing a template and running `agent shell` issues no file request and leaves the record unchanged                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| R10         | `compare` and `warn_pending` driven by a second, test-only projection                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| R11         | every command's lock request is unchanged by files except `vm backup`, which holds each archived workspace shared; `workspace repair` re-checks its stored layers under its lock                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |

Repair pins: file secrets prompt at repair's gate in the same session as its other gate secrets, and
a refusal before the gate (missing workspace or VM) makes zero resolves and zero prompts, as repair
promises today (`workspaces/manager/repair.py:105-108`). A files refusal in repair still runs the
later steps and exits non-zero.

Windows: the key rules are string-only and run in the Windows job, a backslash key included; a
`file::C:/...` source captures through the Windows path (`package_sources.py:177-180`, `:253`) with
its bytes, CRLF included, kept. `observe`'s local tests skip on Windows, as the file program's do.

## 13. Collateral

- ADR `docs/adrs/0028-secret-files-at-rest-at-their-scope.md`: secret files are an explicit,
  declared exception held at rest for the life of their scope, never archived off the VM by
  `vm backup` or `workspace copy`, removed from the old tree `workspace rehome` keeps, never carried
  by a copy, and never placed under `/etc/skel`; and an existing file adopted at a declared path is
  Agentworks' from then on. It qualifies ADR 0013's Status sentence "the decision itself remains
  CLI-side injection with no VM-side secret storage"
  (`docs/adrs/0013-cli-side-secret-injection.md:7-9`) as holding for `env`, and adds an Amended line
  there, as the earlier amendment did (`:11-17`).
- `cli/agentworks/sample-config.toml:159-164`: "never persists secret values to disk" holds for
  `env`, with a pointer to secret files.
- `docs/guides/idempotency.md`: a files row in the VM reinit, agent reinit and workspace repair step
  tables (`:48-182`, `:256-272`), and the repair section's "not full template convergence" and
  "never ... deletes workspace contents" (`:258-260`) qualified, since repair now applies files and
  removes undeclared ones.
- `cli/README.md:295-360`: a `files` subsection beside `env`, and the README's `vm backup` and
  `workspace rehome` entries: backup holds each archived workspace and excludes secret files, and
  rehome removes secret files from the old directory it keeps.
- `cli/agentworks/guide/guide-content/templating.md`, where `env` is taught: `files`, noting that
  `text` is literal and takes no `${agw:...}` references, that modes are fixed by scope, and that a
  matching file already at a declared path is adopted and removed with its declaration.
- `cli/agentworks/secrets/guide-content/secrets.md`: secret files at rest, and that a VM secret file
  is root's alone, so a secret every agent needs is declared on each agent.
- `db/README.md`: the `files` key and its owners.
- The four models' field docstrings, the schema reference and the generated sample.
- Completions: none.
