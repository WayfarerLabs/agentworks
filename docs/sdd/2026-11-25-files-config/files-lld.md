# Files config: low-level design

<!-- cspell:ignore realpath lstat fchown kubeconfig unlogged checkpointed -->

Status: draft. Builds on the accepted [FRD](./frd.md) and the [HLA](./hla.md). Code citations are
`file:line` under `cli/agentworks/` at `95065ebf6` (0.20.1) unless a path says otherwise.

This document fixes the schema, the applied-set record, the application step and where it runs, the
guest landing check, the claim protocol, ownership and removal, Git exclusion, pending-change
reporting, the re-checks under the lock, the tests and the collateral.

## 1. Modules

| Module                         | Holds                                                                                                                                    |
| ------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `declared_files/entry.py`      | `FileEntry` and its three arms, `FileMode`, the per-scope table types, `file_references`                                                 |
| `declared_files/paths.py`      | the load-time key and mode rules per scope, and the application-time workspaces-root check                                               |
| `declared_files/record.py`     | the `declared-files` payload codec: `encode_`, `decode_`, `canonicalize_`, `read_` and `write_declared_files`                            |
| `declared_files/prepare.py`    | `PreparedFiles`: resolution before the lock (sources captured, values rendered, secrets registered), redactions, the re-check inputs     |
| `declared_files/landing.py`    | the guest landing program and its parser                                                                                                 |
| `declared_files/apply.py`      | `FilesPlace`, `apply_files`: landing, ownership, claim, write, remove, prune, record                                                     |
| `declared_files/inspection.py` | `include_declared_files` for describe, and the pending-change warning at composition sites                                               |
| `applied_set.py`               | kind-neutral: `AppliedRef`, `DeclaredSet`, `SetComparison`, `compare`, `Redeclaration`, `require_declarations_unchanged`, `warn_pending` |

`declared_files/` is named for its record key and kept apart from `execution/files.py`. Nothing in
`applied_set.py` imports it; `env` supplies its own projection later (R10).

## 2. Schema

### Entry model

`declared_files/entry.py`, beside `env/entry.py:38-136` and built the same way:

```python
FileMode = Annotated[str, AfterValidator(_check_mode)]  # "0644": 3 or 4 octal digits, leading 4th digit 0

class ValueFileEntry(AgwModel):     # title "value"
    value: Annotated[str, Interpolated()]
    mode: FileMode | None = None

class SecretFileEntry(AgwModel):    # title "secret"
    secret: Annotated[str, SecretRef(usage="a file's content")]
    mode: FileMode | None = None

class SourceFileEntry(AgwModel):    # title "source"
    source: NonBlankStr             # validate_artifact_source, as artifacts/declarations.py:28-37
    mode: FileMode | None = None

class FileEntry(AgwRootModel[Annotated[ValueFileEntry | SecretFileEntry | SourceFileEntry, StructuralUnion()]]):
    def referenced_resources(self, key, source, declared_by=None) -> list[SecretReference]: ...

FilesTable = dict[str, Annotated[FileEntry, MergeStrategy.REPLACE]]
VMFiles = Annotated[FilesTable, AfterValidator(vm_files)]
AccountFiles = Annotated[FilesTable, AfterValidator(account_files)]
WorkspaceFiles = Annotated[FilesTable, AfterValidator(workspace_files)]
```

There is no scalar shorthand: `env`'s bare string is a value (`env/entry.py:43`), but a bare string
under `files` reads equally as content or as a path, so every entry names its form. Models set
`hide_input_in_errors`, as artifact specs do (`artifacts/declarations.py:25`). The mode is a string
because YAML 1.1 and 1.2 read `0600` differently; the record stores it as an integer.

Content size is bounded by `DEFAULT_CAPTURE_LIMITS.member_bytes` (16 MiB, `package_sources.py:31`)
for every form, checked at preparation.

### Where it attaches

| Model                                             | Field                                               | Resolved carrier                                         |
| ------------------------------------------------- | --------------------------------------------------- | -------------------------------------------------------- |
| `VMTemplate` (`vms/template.py:173`)              | `files: VMFiles = Field(default_factory=dict)`      | `ResolvedVMTemplate.files` (`vms/templates.py:47`)       |
| `AdminConfig` (`vms/admin.py:178`)                | `files: AccountFiles = Field(default_factory=dict)` | the model itself                                         |
| `AgentTemplate` (`agents/template.py:174`)        | `files: AccountFiles = ...`                         | `ResolvedAgentTemplate.files` (`agents/templates.py:48`) |
| `WorkspaceTemplate` (`workspaces/template.py:96`) | `files: WorkspaceFiles = ...`                       | `ResolvedTemplate.files` (`workspaces/templates.py:37`)  |

Each sits next to `env` with a docstring that becomes the schema reference and the generated sample
(`manifests/samples.py:1-15`). Instance specs carry `files` through the same models, since overlays
reuse them (`instance_overlay_codec.py:19`). `SessionTemplate` gains nothing, so `files` there stays
an unknown-field error (R1).

### Merge

`merge_resolved_template_layer` converts `env` to dumps before `merge_activation_layer` and back
after (`template_layers.py:45-48`, `:61-64`); admin's `_merge_template` does the second half
(`vms/admin_templates.py:191`). Both gain `files` the same way, through one table of entry-table
fields (`{"env": EnvEntry, "files": FileEntry}`) looped in both functions, so a third table kind
needs no third copy. Entries merge by key with whole-entry replacement, as `env` does. Keys are
canonical (below), so merging by key is merging by path.

### Graph edges

`file_references(files, source, declarers)` mirrors `env_references` (`env/entry.py:140-166`). Each
`effective_references` adds it beside its `env` line, attributing the declaring layer by provenance
at `("files", key)` (`vms/template.py:50-51`, `vms/admin.py:48-49`, `agents/template.py:50-51`,
`workspaces/template.py:44-45`), so a secret file auto-declares its secret as an `env` secret does.
`source` adds no edge, as artifact sources add none (`artifacts/declarations.py:183-205`).

### Load-time key and mode rules

`declared_files/paths.py` holds one function per scope, run by the table's `AfterValidator`. Every
key must be printable, hold no backslash (a Windows separator would otherwise become part of a guest
file name, as `preserve_bytes` patterns refuse at `artifacts/declarations.py:50`), no empty, `.` or
`..` component, and no trailing `/`. The component rule is the one `normalize_destination` applies
(`sources.py:214-226`); it moves into a shared predicate `path_components_ok(rest)` that both use,
and `_refuse_managed` (`sources.py:232-238`) becomes a predicate `managed_conflict(relative)` with
each caller keeping its own message.

| Scope     | Key form                 | Also refused                                                                                        |
| --------- | ------------------------ | --------------------------------------------------------------------------------------------------- |
| VM        | absolute                 | `/` itself; is or lies beneath `/home` (`linux_users.py:6-8`); `system_layout.SETUP_WRITTEN`        |
| Admin     | relative, no leading `~` | `home_layout.SETUP_WRITTEN`                                                                         |
| Agent     | relative, no leading `~` | `home_layout.SETUP_WRITTEN`                                                                         |
| Workspace | relative                 | any `.git` component, compared case-insensitively as artifact members are (`package_sources.py:70`) |

A declaration may not name a path Agentworks' own setup writes: two Agentworks writers on one path
contradict R4. A listed path matches when the key is it, holds it or lies inside it
(`managed_conflict`). Each list holds the writers' own constants, which the writers import from it,
as `home_layout` already works (`vms/home_layout.py:1-6`, imported at
`vms/initializer/shell_env.py:32`), so a new writer's path joins the list in the writer's own
change. A path that a later Agentworks change starts writing conflicts with a declared file until it
is listed.

`home_layout.SETUP_WRITTEN` is `MANAGED` (`vms/home_layout.py:40`) plus:

| Path                                                                 | Writer                                                                                               |
| -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `.profile`, `.bashrc`, `.zprofile`, `.zshrc`                         | the profile and rc source lines (`vms/initializer/shell_env.py:57-58`)                               |
| `.config/mise/config.toml`, `.config/mise/mise.lock`                 | the mise config and lockfile (`vms/initializer/mise.py:89`, `:121`)                                  |
| `.gitconfig`                                                         | `safe.directory` and the credential include (`git_config.py:19`, `git_credentials/reconcile.py:284`) |
| `.agentworks-git-cred-helper.sh`, `.agentworks-git-scopes.gitconfig` | retired paths reconcile removes (`git_credentials/reconcile.py:214-215`)                             |
| `.claude`, `.codex`, `.grok`, `.claude.json`                         | native harness setup's default homes (`artifacts/native/layout.py:22-26`, `:45`)                     |

`MANAGED` alone stays the dotfiles destination's rule (`sources.py:232-238`): dotfiles may own the
mise config, which is the operator's. The native defaults move from `artifacts/native/layout.py`
into `home_layout`; a home an integration relocates through its environment variable is not known at
load and is covered by publication's reserved set ([section 8](#8-ownership-and-removal)).

`vms/system_layout.SETUP_WRITTEN` is new, with the writers' constants moved into it:

| Path                                                                                                                                | Writer                                                                                                                                                                                                 |
| ----------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `/opt/agentworks`, `/var/lib/agentworks`, `/run/agentworks`                                                                         | detached runs, bootstrap stems, tmux sockets and config (`execution/detached_program.py:42`, `capabilities/vm_platform/lima.py:78`, `plugins/gcp/bootstrap.py:8`, `sessions/tmux.py:30`, `:44`, `:87`) |
| `/etc/claude-code`, `/etc/codex` (and `/opt/agentworks/artifacts`)                                                                  | elevated artifact publication (`artifacts/publication.py:31`)                                                                                                                                          |
| `/etc/profile.d/agentworks-identity.sh`, `/etc/zsh/zprofile`                                                                        | the identity profile (`vms/initializer/shell_env.py:282-283`)                                                                                                                                          |
| `/etc/skel/.bashrc`, `/etc/skel/.zshrc`                                                                                             | the skel seeds (`vms/initializer/shell_env.py:43-44`)                                                                                                                                                  |
| `/etc/sudoers.d`                                                                                                                    | the admin's grant and the retired fragments init removes (`capabilities/vm_platform/sudoers.py:8`, `vms/initializer/shell_env.py:287-292`)                                                             |
| `/etc/ssh/sshd_config.d/50-agentworks-accept-env.conf`, `/etc/ssh/agentworks-accept-env.reload-pending`                             | retired paths init removes (`vms/initializer/shell_env.py:284-285`)                                                                                                                                    |
| `/etc/sysctl.d/99-agentworks.conf`, `/etc/fstab`                                                                                    | hardening (`vms/hardening.py:35`, `:52`)                                                                                                                                                               |
| `/etc/systemd/system/tailscaled.service.d/10-after-network-online.conf`                                                             | the tailscaled DNS fix (`vms/tailscale_dns.py:64-65`)                                                                                                                                                  |
| `/etc/apt/sources.list.d`, `/etc/apt/keyrings`                                                                                      | apt sources and the mise repository (`vms/initializer/packages.py:36`, `vms/initializer/mise.py:28-30`)                                                                                                |
| `/etc/cloud/cloud.cfg.d/99-preserve-ssh-keys.cfg`, `/etc/default/grub.d/99-agentworks-nosve.cfg`, `/run/agentworks-reboot-required` | bootstrap and its Phase B repairs (`capabilities/vm_platform/bootstrap_script.py:47`, `:57`, `:65`)                                                                                                    |
| `/run/lock/agentworks-files.lock`                                                                                                   | the file program's lock (`execution/file_program.py:41`)                                                                                                                                               |

The file program imports nothing, so `system_layout` imports `LOCK_PATH` from it rather than the
reverse. A declared apt source's `key_path` (`apt.py:80`) may lie anywhere, so `VMTemplate`'s
`validate_config` (`vms/template.py:226-238`) also refuses a key equal to one, reading the
`apt-source` rows its context carries (`resources/graph.py:404-410`). Staging directories under
`/var/tmp` are not listed: they take `mktemp` names (`sources.py:349-365`), which never reuse an
existing path.

A configured `paths.vm_workspaces` and the paths of the VM's workspace rows are not known at load:
`FinalizeContext` carries only rows and capability classes, and workspace rows are database state.
That check runs at preparation, on the workstation and before any prompt, against
`config.paths.vm_workspaces` and every `stored_workspace_path` (`workspaces/guest.py:55`) of the
VM's rows, and again on the guest by physical path ([section 6](#6-guest-landing-check)).

Account keys refuse a leading `~` so that `.kube/config` has one spelling; with `~/` allowed, two
keys could name one file and merge as two entries.

Modes, with defaults applied before any comparison so that writing the default is not a change:

| Scope     | Default | Secret default | Accepted              | Secret refused when |
| --------- | ------- | -------------- | --------------------- | ------------------- |
| VM        | `0644`  | `0600`         | `0000` to `0777`      | `o+r` (`0o004`)     |
| Admin     | `0600`  | `0600`         | `0000` to `0777`      | `g+r` or `o+r`      |
| Agent     | `0600`  | `0600`         | `0000` to `0777`      | `g+r` or `o+r`      |
| Workspace | `0660`  | `0660`         | `0660` or `0770` only | never (no `o` bits) |

Workspace modes are limited to what the canonical ACL keeps: repair and every VM init reapply it
recursively, forcing group `rw` (or `rwx` where any execute bit is set) and other `---` on every
file (`workspaces/acls.py:31-36`, `vms/initializer/workspaces_dir.py:74`). Any other declared mode
would be rewritten on the next ACL pass and reported current when it is not.

Refusals are `ValidationError`s naming the key, the scope and the rule, never the content.

## 3. The applied set

### Key

`AppliedStateKey.DECLARED_FILES = "declared-files"` (`db/instance_state.py:37-43`), added to
`_APPLIED_KEYS_BY_KIND` for `vm`, `agent` and `workspace`, not `session`
(`db/instance_state.py:61-74`). `db/README.md`'s key list gains it.

### Payload, version 1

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
      ],
      "created_dirs": [".kube"],
      "git_excludes": []
    }
  }
}
```

- `components`: `vm` and `admin` for a VM (each step replaces its own), `agent`, or `workspace`;
  absent until first applied.
- `key` is the declared key: absolute for `vm`, relative to the scope's root otherwise. Paths are
  rebuilt from the current root at each application, so a rehomed workspace keeps its record.
- `content` is `{"kind": "value", "sha256"}` (over the authored text, before interpolation),
  `{"kind": "secret", "name"}`, `{"kind": "source", "source", "sha256", "commit"?}` (the captured
  bytes' digest, and the resolved commit for a Git source), or `null` for a claimed path whose
  content is not yet confirmed ([section 7](#7-claim-protocol)).
- `created_dirs`: directories an application created that still hold a declared key. They are per
  component because a directory one entry created can outlive it under another entry.
- `git_excludes` (workspace only) holds the exclusion claims of
  [section 9](#9-workspace-git-exclusion), as `NativeClaim` dumps (`harness_setup/model.py:19-38`).

Entries are sorted by key and `created_dirs` by path, so equal sets encode identically.

### Codec

`declared_files/record.py`, outside the db package as `harness_setup/state.py:30-64` and
`artifacts/state.py:111-199` are. The decoder is a trust boundary (persisted state): it re-runs the
scope's key rules on every key and dir, checks modes are within `0o7777`, the content kind is
closed, and the components match the owner kind, and raises `StateError` naming no payload value.
`canonicalize_declared_files` joins backup's per-key dispatch (`vms/backup.py:188-198`), and the
fleet doctor read decodes it beside the other keys (`doctor_state.py:450-475`), reporting a claimed
(`content: null`) entry as a warning.

### Comparison

`applied_set.py`:

```python
@dataclass(frozen=True)
class AppliedRef:
    fields: tuple[tuple[str, JsonValue], ...]  # what a change is made of, in a fixed order

type DeclaredSet = Mapping[str, AppliedRef]

@dataclass(frozen=True)
class SetComparison:
    added: tuple[str, ...]
    changed: tuple[str, ...]
    removed: tuple[str, ...]

def compare(declared: DeclaredSet, applied: DeclaredSet) -> SetComparison: ...
```

Files project both sides to `(("mode", int), ("content", ref))` where `ref` is `["value", sha256]`,
`["secret", name]` or `["source", source]`. A source's captured digest is not compared, as a
secret's value is not: upstream content is not a declaration change (R9). A claimed entry projects
with `content` `None`, so it always compares as changed. `declared_by` is not compared: moving an
unchanged entry from a template to the instance spec changes nothing on the VM. An absent component
compares as the empty set.

## 4. Preparation, before the lock

`declared_files/prepare.py` builds one `PreparedFiles` per component from the resolved template and
its provenance (the `*_with_provenance` resolvers, `vms/templates.py:263`,
`agents/templates.py:134`, `workspaces/templates.py:129`, `vms/admin_templates.py:21`). It:

1. checks VM keys against the workspaces roots ([section 2](#load-time-key-and-mode-rules));
2. renders each `value` with the scope's context: VM and admin use the context VM setup already
   builds for install commands (`context_values(vm_name, user=admin)`,
   `vms/initializer/driver.py:545`); an agent uses its runtime context
   (`agents/initializer.py:342`); a workspace adds `workspace_name` and `workspace_dir`. An unknown
   or unavailable name refuses here (`interpolation.py:100-112`);
3. captures each `source` once with `PackageCapture.capture` (`package_sources.py:162-175`),
   requiring one member and no directory, so Git sources are fetched on the workstation as artifact
   sources are;
4. registers each secret name with `resolver.register_name` (`secrets/resolver.py:128-144`), so file
   secrets join the command's one prompt session;
5. reads the component of the `declared-files` slice, and keeps the declared set, the applied set
   and a `Redeclaration` for the re-check ([section 11](#11-re-checks-under-the-lock)).

After `resolver.resolve()`, `prepared.contents(values)` yields the bytes per key (secret values
encoded UTF-8; value and source bytes verbatim, no newline conversion) and
`prepared.redactions(values)` the file secrets' values.

The redactions join every operation log the step writes into, beside the setup values each caller
already passes: `vms/manager/lifecycle.py:472-479` (vm create), `vms/manager/reinit.py:376-380`,
`agents/realize.py:125-130`, `agents/manager/lifecycle.py:800-804` (agent reinit),
`workspaces/realize.py:138-140`, and `workspace repair`'s `operation_log`
(`workspaces/manager/repair.py:154`), which takes none today. They are added whenever the component
declares a secret, not only when native setup inputs exist.

Preparation runs where each command prepares native setup, before its gate resolves:

| Command                                      | Prepared beside                                                   |
| -------------------------------------------- | ----------------------------------------------------------------- |
| `vm create`                                  | `prepare_vm_setup`, `vms/manager/lifecycle.py:324-328`            |
| `vm reinit`                                  | `prepare_vm_setup`, `vms/manager/reinit.py:259-263`               |
| `agent create`                               | `prepare_agent_setup`, `agents/manager/lifecycle.py:175-182`      |
| `agent reinit`                               | `prepare_agent_setup`, `agents/manager/lifecycle.py:710-717`      |
| `workspace create`                           | `prepare_workspace_setup`, `workspaces/manager/create.py:277-282` |
| `session create --new-agent/--new-workspace` | `sessions/manager/_create_build.py:349-365`                       |
| `workspace repair`                           | new, after the row reads (`workspaces/manager/repair.py:122-137`) |

`workspace repair` resolves its live template with provenance before the gate. A template that no
longer resolves (deleted, or the `copied` marker `workspaces/manager/repair.py:446-450` already
tolerates) skips the files step with a warning when an applied set exists, and silently when none
does; nothing is removed on a declaration it cannot read. The gate needs the secrets before it
resolves, so `gated_vm_boundary` (`vms/manager/boundary.py:198-219`) gains
`secret_names: Sequence[str] = ()`, registered with `register_name` next to its `targets`
(`vms/manager/boundary.py:180-183`). Its existing `targets` parameter takes `SecretTarget`s, which
are `env` chains merged across scopes (`secrets/orchestration.py:70-118`); file secrets are neither.

## 5. The application step

```python
@dataclass(frozen=True)
class FilesPlace:
    component: Literal["vm", "admin", "agent", "workspace"]
    root: str                    # "/", the account home, or the workspace's addressable path
    group: str | None            # the workspace group
    elevated: bool               # VM files only
    forbidden: tuple[str, ...]   # VM only: /home, system paths, workspaces roots

def apply_files(
    writer: Files, admin: VMAccess, place: FilesPlace, desired: Sequence[ResolvedFile],
    applied: AppliedComponent | None, checkpoint: Callable[[AppliedComponent], None],
) -> AppliedComponent: ...
```

In order:

1. **Land** every desired key and every applied key in one guest run
   ([section 6](#6-guest-landing-check)).
2. **Check ownership** for every key ([section 8](#8-ownership-and-removal)). Any refusal raises
   before step 3, so nothing is written.
3. **Claim** new paths and the directories they need, one checkpoint
   ([section 7](#7-claim-protocol)).
4. **Write** each desired entry whose observed digest and mode differ from its content and mode:
   `writer.write_if(path, data, expected=observed digest or None, mode, parent_mode, group, elevated)`
   (`execution/files.py:166-200`), then checkpoint that entry's confirmed reference. A secret entry
   is compared against the digest of its freshly resolved value, held in memory only, so a rotated
   secret is rewritten and an unchanged one is not.
5. **Remove** each applied key no longer declared: `remove_if(path, expected=observed digest)`
   (`execution/files.py:291-295`), prune, checkpoint.
6. **Exclude** workspace paths from Git ([section 9](#9-workspace-git-exclusion)).

Parent modes are those publication uses (`artifacts/publication.py:299-303`): `0755` as root, `0700`
in a home, `2770` in a workspace. Owners follow the writer: root for VM files, the admin, the agent,
and the admin with the workspace group for workspace files.

A refusal or a failed request raises in every scope, repair included, although Phase B and repair
otherwise warn and continue (`vms/initializer/steps.py:180-190`): everything after the step may rely
on its files (R2). Phase B marks the VM `failed` (`vms/initializer/driver.py:230-234`), creates roll
back their place, and reinit and repair stop with the confirmed prefix recorded.

| Scope     | Runs at                                                                                                                         | Writer                                       | Landing as       | Record                                             |
| --------- | ------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------- | ---------------- | -------------------------------------------------- |
| VM        | `_phase_b_setup`, after `_resolve_apt_sources` (`vms/initializer/driver.py:410-415`), before `_preserve_ssh_host_keys` (`:421`) | the admin's `files`, `elevated=True`         | admin, root      | checkpoint per change; the row exists (`:144-145`) |
| Admin     | first in `Admin Initialization` (`vms/initializer/driver.py:574`), before `_set_login_shell` (`:578`)                           | the admin's `files`                          | admin, root      | as VM                                              |
| Agent     | first in Phase 2, after `agent_files` (`agents/initializer.py:310-313`), before the profile write                               | `agent_files`                                | `admin` (`:213`) | create: buffered; reinit: checkpoint per change    |
| Workspace | after `create_vm_workspace` (`workspaces/realize.py:141`), before `apply_workspace_setup` (`:143`)                              | admin `Files`, `group=workspace_group(name)` | admin, root      | buffered                                           |
| Repair    | after step 2, admin in the group (`workspaces/manager/repair.py:202-212`), before ownership (`:214`)                            | as workspace create                          | admin, root      | checkpoint per change                              |

`run_initialization` (`vms/initializer/driver.py:151-170`) and `_phase_b_setup` (`:376-391`) gain a
`files: tuple[PreparedComponent, ...]` parameter; `create_agent_on_vm`
(`agents/initializer.py:160-171`), `realize_agent` (`agents/realize.py:59-78`) and
`realize_workspace` (`workspaces/realize.py:49-63`) gain one prepared component each. Repair's step
follows the admin joining the group, since a non-root writer can set only a group it belongs to.

## 6. Guest landing check

`declared_files/landing.py` holds a plain-stdlib program, like `native_locks/path_walk.py`, sent as
one `PythonProgram` run elevated through the admin's access with its request on stdin, a 30 second
deadline and `log_streams=False`, since its stdout carries digests (the reason
`execution/files.py:47-48` keeps `stat` unlogged). One run covers every key of the component.

Request: the root, each key with whether it is in the applied set, and for VM files the forbidden
roots (`/home`, `system_layout.SETUP_WRITTEN`, `config.paths.vm_workspaces` and every workspace
row's stored path on the VM).

For each key the program walks the path from `/` with `lstat`, one component at a time, as the file
program opens it (`execution/file_program.py:98-140`), and reports:

- `link` when any existing component, the root's own included, is a symbolic link. The file program
  refuses such a path at its first operation (`execution/file_program.py:13-15`, `:89-95`); refusing
  it here keeps the application all or nothing. With no link on the path, a destination's physical
  path is its spelling, so the load-time containment of a scoped key is containment on the guest;
- `missing`: the directories from the first absent component down to the parent;
- the destination's state: `absent`, `directory`, `other`, or `file`, with SHA-256 and mode computed
  only for keys in the applied set, so no unrecorded file is read;
- for VM keys, `forbidden` when the destination is, or lies beneath, the physical path of a
  forbidden root (`os.path.realpath`, a missing tail taken as spelled). This is the physical-path
  comparison of `resolve_user_layout` (`artifacts/native/layout.py:53-56`, `:109`); its `_inside`
  (`:148-150`) moves to `execution/files.py` as `is_beneath(path, root)`, used by both;
- for a workspace, whether `<root>/.git` exists.

The parser validates every returned path with `guest_path` (`execution/files.py:61-74`), as
`recorded_roots_outside_home` does (`artifacts/native/layout.py:138-144`). A link, a forbidden VM
path, or a root that is missing refuses with `FileDeclarationRefused` (a `ConfigError`) naming the
key, the scope, and what was found.

## 7. Claim protocol

A path enters the record before Agentworks creates anything at it.

- **New path** (not in the applied set): one checkpoint before any write adds an entry with
  `content: null` for every new key, and adds every `missing` directory to `created_dirs`. After the
  write is confirmed, a checkpoint sets the entry's reference.
- **Changed path** (already recorded): the path is already Agentworks'; it is written, then its new
  reference checkpointed. A failure leaves the old reference, which compares as a pending change.
- **Removed path**: removed and pruned, then dropped from the record. A failure before the
  checkpoint leaves the entry recorded; the next application observes `absent` and drops it.

A failure at any point therefore leaves every file Agentworks created at a recorded path, and every
recorded path either holding confirmed content or marked claimed.

Where the record goes:

- **Existing owner** (`vm create` after Phase A inserted the row, `vm reinit`, `agent reinit`,
  `workspace repair`): each checkpoint replaces the component and writes the slice with
  `replace_applied_slices` (`db/instance_state.py:533-577`).
- **Fresh agent or workspace**: the owner row does not exist yet, so the checkpoint keeps the latest
  component in memory, as native setup does with `buffered=True`
  (`harness_setup/dispatch.py:188-190`). The caller writes it in the transaction that inserts the
  row, beside `write_native_setup` (`agents/realize.py:176-194`, `workspaces/realize.py:162-176`). A
  failed create removes the place and its files with it (`agents/realize.py:106-115`,
  `workspaces/realize.py:97-128`). If that rollback fails, no row exists, and a retried create
  refuses the leftover home (`agents/initializer.py:66-83`) or occupied path, so no unrecorded
  Agentworks file sits inside a live scope.

Compared with publication: publication checkpoints after each confirmed change
(`artifacts/publication.py:203`, `:218`, `:268`) and covers a crash between write and checkpoint by
adopting a matching unowned file later (`:269-273`). Files cannot adopt: R4 refuses an unrecorded
file, and a secret entry has no recorded digest to match. So files claim first. Reused from
publication: the checkpoint-per-change callback shape, conditional `write_if` and `remove_if`
against the observed digest, refusal of a directory at a file destination (`_observe`, `:284-289`),
pruning with the retained-root warning (`:209-216`), and the parent modes.

## 8. Ownership and removal

Decided per key from the landing result, before any write:

| Applied set | Observed                       | Outcome                                                                      |
| ----------- | ------------------------------ | ---------------------------------------------------------------------------- |
| absent      | `absent`                       | claim and write                                                              |
| absent      | anything else                  | refuse: an existing file Agentworks did not write (R4)                       |
| recorded    | `file`                         | managed: rewrite when digest or mode differ; remove when no longer declared  |
| recorded    | `absent`                       | declared: write as new (no claim needed); undeclared: drop from the record   |
| recorded    | `link`, `directory` or `other` | refuse: nothing is written or removed through a link or over a non-file (R4) |

A refusal names the path and the scope. Removal prunes the removed file's empty parents with
`prune_empty_parents(path, root=<the highest recorded created dir above it>)`
(`execution/files.py:297-310`), which stops at the first non-empty directory. After an application,
`created_dirs` keeps only the recorded directories that still hold a declared key beneath them; one
that was not empty when pruned holds content Agentworks did not put there and is no longer claimed.

Artifact publication must not adopt a file this record owns. `publish_artifacts` adopts a matching
unowned file (`artifacts/publication.py:150-179`, `:269-273`); a user or workspace artifact whose
bytes equal a declared file at the same path would make both owners. `publish_artifacts` gains
`reserved: frozenset[str]`, the physical paths of the owner component's `declared-files` entries,
which its plan treats as differing unowned files (skipped with a reason, never adopted). The harness
setup dispatch passes them for the user and workspace facets; VM publication is confined to
`ROOT_FILE_DIRECTORIES`, which VM files may not enter.

## 9. Workspace Git exclusion

After writes and removals, when the landing check saw `<root>/.git` or the record holds exclusion
claims, the step calls `reconcile_workspace_excludes` (`artifacts/git_excludes.py:118-273`) with
`files=()`, `shared_paths` set to the declared paths, the component's `git_excludes` as `claims`,
and a checkpoint that stores them in the record. The function's owner identity becomes explicit:
`integration` is renamed `origin`, and it gains `role` and `label`, so the files call uses role
`files-git-exclude` and marker `# agentworks files <marker>` where artifacts keep
`artifact-git-exclude` and `# agentworks artifact <marker>` (`artifacts/git_excludes.py:24`,
`:58-61`, `:143`, `:193`, `:209`). The two owners can then never read each other's pairs. Exclusion
problems warn and leave the files applied, as they do for artifacts (`:172`).

Workspace delete and rehome treat these claims as they treat artifact claims, beside
`cleanup_workspace_excludes` (`workspaces/manager/delete.py:256`) and `rehome_workspace_artifacts`
(`workspaces/manager/rehome.py:315`, `prior_workspace` at `harness_setup/cleanup.py:179-189`).
Record keys are relative, so rehome changes nothing else.

## 10. Pending changes

### Describe

`InstanceStateDescription` (`instance_description.py:141-148`) gains
`applied_sets: tuple[AppliedSetDescription, ...]`, kind-neutral:

```python
@dataclass(frozen=True, slots=True)
class AppliedSetEntry:
    key: str
    attributes: JsonObject   # files: destination, content kind, mode, declared_by
    status: Literal["current", "pending-add", "pending-change", "pending-remove"]

@dataclass(frozen=True, slots=True)
class AppliedSetDescription:
    kind: str                # "files"
    component: str           # "vm", "admin", "agent", "workspace"
    status: Literal["current", "pending", "unavailable"]
    remedy: str | None       # "agw vm reinit dev", when pending
    entries: tuple[AppliedSetEntry, ...]
```

`declared_files/inspection.include_declared_files(state, inspection, declared)` builds them from the
slice in the inspection and the declared set, beside `include_native_setup`
(`harness_setup/inspection.py:25-56`); a malformed or newer slice yields `unavailable` with the
existing issue codes. `single_declaration_instance_state` (`instance_description.py:231-354`) gains
a `declared_sets` callback called with the layered resolution it already computes, used by
`_agent_instance_state` (`agents/manager/inspect.py:288-315`) and `_workspace_instance_state`
(`workspaces/manager/create.py:420-447`); `_vm_instance_state` (`vms/manager/inspect.py:723`) calls
it for its vm and admin resolutions. Describe reads the record and the declarations only: it
resolves no secret, captures no source and connects to nothing.

`render_instance_state` (`instance_description.py:435-503`) renders one section per set after
"Lifecycle evidence" ("Declared files (agent):"), a line per entry, and the remedy when pending.
`instance_state_data` (`:357-432`) adds `"applied_sets"` with the same fields, additive to JSON v1,
reaching all three describes (`vms/manager/inspect.py:371-374`, `agents/manager/inspect.py:111-114`,
`workspaces/manager/create.py:137-140`).

### Warning

`output.py` generalizes its per-request dedupe (`output.py:724-757`): `_warned_deprecations` becomes
`_warned_keys`, `reset_deprecation_warning_scope` becomes `reset_warning_scope` (its one caller is
`bootstrap.py:58`), and `warn_once(message, *, key)` joins it; `deprecation` keeps its suppression
check and calls `warn_once`. `applied_set.warn_pending(owner, comparison, remedy)` warns once per
command under the key `pending:<kind>:<owner kind>:<owner name>:<component>`, naming the scope, the
counts of added, changed and removed paths, and the remedy.

A command runs against a scope when it composes an environment for it: these are exactly the sites
where a scope's declarations take effect for a process, and the same sites `env` will warn at. Each
composition root calls `declared_files/inspection.warn_if_pending` for every composed scope that has
a row, with the templates it has just resolved, so the check costs one slice read per scope:

| Composition root                                                                                            | Scopes                                  | Commands                                                                          |
| ----------------------------------------------------------------------------------------------------------- | --------------------------------------- | --------------------------------------------------------------------------------- |
| `_resolve_vm_admin_env_scopes` (`vms/manager/_helpers.py:46`)                                               | vm, admin, workspace with `--workspace` | `vm shell`, `vm exec`                                                             |
| `_resolve_agent_direct_env_scopes` (`agents/manager/_common.py:134`)                                        | vm, agent, workspace with `--workspace` | `agent shell`, `agent exec`                                                       |
| `_resolve_session_env_scopes`, `_session_secret_target_pre_create` (`sessions/manager/_env.py:132`, `:223`) | vm, workspace, agent or admin           | `session create`, `start`, `restart`                                              |
| `_resolve_pane_env`, `_resolve_admin_env` (`sessions/multi_console/secrets_env.py:256`, `:345`)             | vm, workspace, agent or admin           | `console create`, `start`, `restart`, `attach`, `add-sessions`, `restore-session` |

A scope created by the same command (`session create --new-agent`) has no row when its environment
is first composed and is skipped. Applying commands do not warn: they apply. Describe does not warn:
it shows the section.

### Remedy

VM and admin files: `agw vm reinit <vm>`. Agent: `agw agent reinit <agent>`. Workspace:
`agw workspace repair <workspace>`.

## 11. Re-checks under the lock

Files add no lock entity; each step runs inside its operation's set. Each command calls
`prepared.require_unchanged(db, config, values)` immediately after its existing re-checks:

| Command            | After                                                                |
| ------------------ | -------------------------------------------------------------------- |
| `vm create`        | the vm exclusive (`vms/manager/lifecycle.py:387`)                    |
| `vm reinit`        | `require_unchanged` (`vms/manager/reinit.py:350-355`)                |
| `agent create`     | `require_request_unchanged` (`agents/manager/lifecycle.py:242-247`)  |
| `agent reinit`     | `require_request_unchanged` (`agents/manager/lifecycle.py:763-767`)  |
| `workspace create` | `require_unchanged` (`workspaces/manager/create.py:327-330`)         |
| `session create`   | `require_layers_unchanged` (`sessions/manager/_create.py:486-495`)   |
| `workspace repair` | `require_request_unchanged` (`workspaces/manager/repair.py:158-160`) |

It runs three checks, each refusing with `require_unchanged`'s "changed since this command read it"
`StateConflictError` (`recheck.py:40-48`):

1. **The applied set**: `read_declared_files` again; the component must equal what preparation read.
2. **The declarations**: `applied_set.require_declarations_unchanged(redeclarations, config)` builds
   one fresh registry from the configuration as it now stands,
   `build_registry(config, include_live_resources=False)` (`bootstrap.py:61-140`), which re-reads
   the manifests from disk (`config.toml` holds settings only and is not re-read). Each
   `Redeclaration` carries its kind, component, the `DeclaredSet` read before, and a function from a
   registry to the current `DeclaredSet`: an existing owner re-reads its row's binding and resolves
   its live template (stored instance spec included); a create resolves its template name and
   in-memory instance spec. All must be equal. The cost is one manifest load and finalize, the
   command's own first build without live resources, paid only when a component declares files or
   has an applied set (with neither, nothing stale can be applied). `Redeclaration` holds no files
   type, so `env` passes its own projection through the same call.
3. **Secret bindings**: `require_secrets_resolved(names, values, ...)`, factored out of
   `require_targets_resolved` (`secrets/orchestration.py:135-159`), which keeps its signature and
   calls it with the names its targets' effective env references. With check 2 passed the names are
   the ones registered, so this is the step's own precondition that it writes no secret the resolve
   did not supply, the files counterpart of `harness_setup/dispatch.py:145-147`. A secret whose
   source mapping changes during the prompt, under the same name, is not detected: a limit every
   command that resolves before its lock shares today.

## 12. Tests

Behavior at boundaries, no prose assertions. Fakes follow `tests/phase_b_support.py`,
`tests/_initializer_support.py` and `tests/instance_state_support.py`.

| Requirement | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R1          | each of the four models accepts the three forms and refuses zero or two; a session template refuses `files`; inherits and instance spec merge by key with whole-entry replacement; a secret entry yields an auto-declared secret edge attributed to its declaring layer                                                                                                                                                                     |
| R2          | in recorded request order, the VM step precedes `_preserve_ssh_host_keys`, the admin step precedes `_set_login_shell`, the agent step precedes the profile write, the workspace step precedes native setup, and repair's follows the group membership; VM files never appear in an agent's or workspace's set                                                                                                                               |
| R3          | the per-scope key and mode tables, row by row, with one path per writer of each `SETUP_WRITTEN` list and a declared apt `key_path`; a VM key under a configured `paths.vm_workspaces` or a workspace row's path refuses before any prompt; the landing program, run locally against a temporary tree on POSIX, reports links (in the root and below), missing directories and forbidden physical paths; any refusal issues no write request |
| R4          | an existing unrecorded file refuses with no write; a recorded file edited on the guest is rewritten; a link or directory at a recorded path refuses; publication skips rather than adopts a reserved path                                                                                                                                                                                                                                   |
| R5          | after an application, the slice, the operation log, describe's human and machine output, and every request's arguments hold no secret value (the value travels only on sealed stdin); an `o+r` secret mode refuses at load; an unresolvable secret refuses before any guest request                                                                                                                                                         |
| R6          | an undeclared entry is removed and its created parents pruned, a shared parent kept; agent, workspace and VM delete leave no `declared-files` record                                                                                                                                                                                                                                                                                        |
| R7          | describe lists each entry's destination, content kind, mode and status for all three owners, and connects to nothing                                                                                                                                                                                                                                                                                                                        |
| R8          | codec round trip and canonical form; decode refuses a bad key, mode, content kind or component; editing a template and running `agent shell` issues no file request and leaves the slice unchanged                                                                                                                                                                                                                                          |
| R9          | `compare` yields added, changed and removed; a claimed entry is changed; a rotated secret or changed source content is not pending; a command composing two scopes' environments twice warns once per scope; the remedy names the right command                                                                                                                                                                                             |
| R10         | `compare`, `warn_pending` and `require_declarations_unchanged` driven by a test projection of a second kind                                                                                                                                                                                                                                                                                                                                 |
| R11         | an applied slice or manifest changed between preparation and the lock refuses (the change made from a fake prompt); the lock requests of every command in section 11 are unchanged by files; a crash after the claim and after each write leaves a record the next application converges from                                                                                                                                               |

Implementation also measures the re-check's registry build (section 11) against the command's own
first build on a configuration with many manifests, and records the result in the PR.

Windows workstation: the key rules are string-only and run in the Windows CI job, including a
backslash key refused; a `file::C:/...` source captures through the existing Windows path
(`package_sources.py:177-180`, `:253`; `sources.py:57`) and keeps its bytes, CRLF included. The
landing program is guest code and its local tests skip on Windows, as the file program's do.

## 13. Collateral

- A new ADR, `docs/adrs/0028-secret-files-at-rest-at-their-scope.md`, amending ADR 0013: its
  decision stands for `env`; a declared secret file is an explicit exception held at rest for the
  life of its scope, with the protections of R5 and this design. ADR 0013's status gains an
  "Amended" line pointing to it, as its earlier amendment does
  (`docs/adrs/0013-cli-side-secret-injection.md:3-17`).
- `cli/agentworks/sample-config.toml:159-164`: "agentworks never persists secret values to disk"
  becomes true of `env` only, with a pointer to secret files.
- `cli/README.md:295-360`, the env section: a `files` subsection beside it (scopes, forms, modes,
  applying through the existing verbs, describe, the warning).
- `cli/agentworks/secrets/guide-content/secrets.md`: secret files and at-rest handling.
- `cli/agentworks/guide/guide-content/templating.md`: `value` interpolation and its context per
  scope.
- `db/README.md`: the `declared-files` key and its owners.
- The field docstrings on the four models, which are the schema reference and the generated sample.
- Completions: none. No command, option or completable name changes.
