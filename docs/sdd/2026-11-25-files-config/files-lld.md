# Files config: low-level design

<!-- cspell:ignore lstat kubeconfig unlogged -->

Status: merged with the design in #968, and amended in #1046 to match the build. Builds on the
accepted [FRD](./frd.md) and the [HLA](./hla.md). Code citations are `file:line` under
`cli/agentworks/` at `442c17a15` (0.21.0) unless a path says otherwise.

## 1. Modules

| Module                          | Holds                                                                                    |
| ------------------------------- | ---------------------------------------------------------------------------------------- |
| `declared_files/entry.py`       | `FileEntry` and its three arms, the per-scope table types, `file_references`             |
| `declared_files/paths.py`       | the key rules per scope, at load                                                         |
| `declared_files/record.py`      | the `files` payload codec: `encode_`, `decode_`, `canonicalize_`, `read_`, `write_files` |
| `declared_files/prepare.py`     | `FilesPlan` and `capture_files`: preparation before the lock, redactions                 |
| `declared_files/places.py`      | `FilesPlace` and its builders per scope: owner, group, forbidden places                  |
| `declared_files/permissions.py` | `Ownership`, `PermissionChanges` and `MODE_HINT`: the permission warnings                |
| `declared_files/apply.py`       | `apply_files`: observe, ownership, write, remove, record                                 |
| `declared_files/inspection.py`  | the describe comparison and the pending-change warning                                   |
| `applied_set.py`                | kind-neutral: `SetComparison`, `compare`, `warn_pending`                                 |

The package is named for what it holds and kept apart from `execution/files.py`. `applied_set.py`
imports nothing from it, so `env` can supply its own projection later (R10).

## 2. Schema

### Entry model

`declared_files/entry.py`, built as `env/entry.py:38-136` is:

```python
class _DeclaredFile(AgwModel):
    mode: FileMode | None = None    # quoted octal, "0755" or "755"; permission bits only

class TextFileEntry(_DeclaredFile): # title "text"
    text: str                       # literal: no interpolation

class SecretFileEntry(_DeclaredFile): # title "secret"; mode grants no group or other bit
    secret: Annotated[str, SecretRef(usage="a file's content")]

class SourceFileEntry(_DeclaredFile): # title "source"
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

`WorkspaceFiles`'s validator refuses a `SecretFileEntry`, naming the key, with a message pointing to
`env` or an agent or admin file (R1). Every secret file therefore lies at the VM, admin or agent
scope.

An entry's optional `mode` is a quoted string of three octal digits, optionally after a `0`, since
YAML reads an unquoted `0755` as a number and JSON has no octal; a number, setuid, setgid or the
sticky bit, and a mode its owner cannot read, are refused at load, naming the key, since accounts
and workspaces rewrite and remove their files as the owner, which must read a file to check it. A
`secret` entry's mode may grant no group or other bit, so a secret stays its owner's alone (ADR
0028), and a workspace entry's must be one the workspace ACL keeps (`workspace_file_mode`,
`workspaces/acls.py`), since every repair reapplies that ACL and would otherwise rewrite the file
each run. `declared_mode(component, entry)` gives the entry's mode, or by default its scope's: VM
`0644`, VM secret `0600`, admin and agent `0600`, workspace `0660` with the workspace group, which
is also what the canonical ACL keeps (`workspaces/acls.py:33-37`). An instance spec's entry replaces
the template's whole, so it restates the content beside the mode. Owners are fixed by scope:
`root:root` on the VM, the account and its primary group, read from the VM, for an admin or agent
file, and the admin with the workspace group in a workspace.

### Where it attaches, merge and edges

| Model                                             | Field                   | Resolved carrier                                         |
| ------------------------------------------------- | ----------------------- | -------------------------------------------------------- |
| `VMTemplate` (`vms/template.py:177`)              | `files: VMFiles`        | `ResolvedVMTemplate.files` (`vms/templates.py:48`)       |
| `AdminConfig` (`vms/admin.py:193`)                | `files: AccountFiles`   | the model itself                                         |
| `AgentTemplate` (`agents/template.py:189`)        | `files: AccountFiles`   | `ResolvedAgentTemplate.files` (`agents/templates.py:51`) |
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
(`vms/template.py:50-51`, `vms/admin.py:49-50`, `agents/template.py:51-52`,
`workspaces/template.py:44-45`), so a secret file auto-declares its secret as an `env` secret does.
`source` adds no edge, as artifact sources add none (`artifacts/declarations.py:183-205`).

### Key rules

At load, through the table's validator: every key is printable, holds no backslash (as
`preserve_bytes` patterns, `artifacts/declarations.py:52`), no empty, `.` or `..` component, no
trailing `/`, no component over 255 bytes and no key over 4095 bytes in UTF-8, the Linux name and
path limits. That component rule is `normalize_destination`'s (`sources.py:214-226`), moved into a
shared predicate both use, in `path_predicates.py` beside `conflicts`. `_refuse_managed`
(`sources.py:232-238`), which checks `MANAGED`, becomes a predicate `conflicts(path, paths)` over a
given set, all relative or all absolute (is, holds or lies inside one of `paths`): the dotfiles
destination passes `MANAGED`, files pass their scope's `SETUP_WRITTEN`, and each caller keeps its
message.

| Scope     | Key form                 | Refused at load                                                                                        |
| --------- | ------------------------ | ------------------------------------------------------------------------------------------------------ |
| VM        | absolute                 | `/`; is or lies beneath `/home` or `/root`; is, holds or lies inside `vms/system_layout.SETUP_WRITTEN` |
| Admin     | relative, no leading `~` | is, holds or lies inside `home_layout.SETUP_WRITTEN`; a component in the session-package namespace     |
| Agent     | as admin                 | as admin                                                                                               |
| Workspace | relative                 | is, holds or lies inside `workspaces/layout.SETUP_WRITTEN`                                             |

Account keys refuse `~` so that one file has one key. Each list holds every file core setup rewrites
or removes in its scope's place without consulting the `files` record, and the trees Agentworks
keeps there. A removal that checks the record first, as the retired tmuxinator cleanup does
([section 8](#8-ownership-and-removal)), needs no entry:

- `home_layout.SETUP_WRITTEN`: `MANAGED` (`vms/home_layout.py:40`), the profile and rc files that
  receive source lines (`.profile`, `.bashrc`, `.zprofile`, `.zshrc`;
  `vms/initializer/shell_env.py:57-58`; and `.bash_profile` and `.bash_login` where they exist,
  `:140`), `.gitconfig` (`git_config.py:19`, `git_credentials/reconcile.py:284`), and the mise
  config and lockfile (`vms/initializer/mise.py:89`, `:121`), and the four released Git credential
  files credential reconciliation removes: `.agentworks-git-cred-helper.sh`,
  `.agentworks-git-scopes.gitconfig` and `.agentworks-git-cred-warn.sh` on every run, whatever the
  desired credentials (`git_credentials/reconcile.py:214-216`), and `.git-credentials` while the
  released helper is registered (`:211-213`). That last removal is a one-time migration, but the
  files step runs before reconciliation, the admin's (`vms/initializer/driver.py:411-422`,
  reconciliation at `:638`) and the agent's (`agents/initializer.py:308-311`, reconciliation at
  `:393`), so an unreserved key there could be adopted or written and recorded, then removed by the
  same run. Those names become one tuple constant in `home_layout`, beside `SETUP_WRITTEN`, which
  `git_credentials` imports and renders into the reconciliation script as `@STATE_DIR@` is (`:291`),
  at each removal and registration string that names them (`:199-200`, `:211-218`), with the
  `.git-credentials` removal keeping its registration guard, so the two cannot drift. `MANAGED`
  alone stays the dotfiles destination's rule, since dotfiles may own the mise config.
- `vms/system_layout.SETUP_WRITTEN`: the trees `/opt/agentworks`, `/var/lib/agentworks` and
  `/run/agentworks` (`artifacts/publication.py:31`, `execution/detached_program.py:42`,
  `sessions/tmux.py:30`, `:44`), the account databases that `useradd`, `groupadd` and `usermod`
  rewrite whenever an account or workspace is created, granted or repaired (`/etc/passwd`,
  `/etc/group`, `/etc/shadow`, `/etc/gshadow`, `/etc/subuid` and `/etc/subgid`,
  `ACCOUNT_DATABASES`), and these files, each by the constant its writer uses:
  `/etc/profile.d/agentworks-identity.sh` and `/etc/zsh/zprofile`
  (`vms/initializer/shell_env.py:359-360`); the skeleton rc seeds `/etc/skel/.bashrc` and
  `/etc/skel/.zshrc` (`:43-44`, written each run by `_write_skel_seeds`, `:382-411`); the SSH
  host-key preservation drop-in `SSH_PRESERVE_KEYS_PATH`
  (`capabilities/vm_platform/bootstrap_script.py:47`, written by `_preserve_ssh_host_keys`,
  `vms/initializer/ssh_keys.py:117-139`); the sysctl baseline `HARDENING_SYSCTL_PATH`
  (`vms/hardening.py:35`, `:176-202`); the mount table `HARDENING_FSTAB_PATH`, `/etc/fstab`
  (`vms/hardening.py:52`), which core edits in place for `/proc`'s `hidepid` (`:206-245`) and the
  bootstrap appends a swap line to (`capabilities/vm_platform/bootstrap_script.py:215`), so it is
  shared and never a declared file's; mise's apt key and source `MISE_GPG_KEY_PATH` and
  `MISE_SOURCE_FILE` (`vms/initializer/mise.py:28`, `:30`, written by
  `vms/initializer/packages.py:193-197`); tailscaled's unit drop-in `TAILSCALED_DROPIN_PATH`
  (`vms/tailscale_dns.py:65`, made to match each run by `_ensure_tailscaled_dropin`, `:97-114`); the
  retired sudoers fragments `RETIRED_SUDOERS_FRAGMENTS` (`vms/initializer/shell_env.py:364-369`),
  which setup removes each run (`:557-573`, called at `vms/initializer/driver.py:467`); the retired
  sshd fragment and its pending name, `RETIRED_SSHD_ACCEPT_ENV_PATH` and
  `RETIRED_SSHD_ACCEPT_ENV_RELOAD_PENDING_PATH` (`vms/initializer/shell_env.py:361-362`), which
  setup removes each run (`:510-554`, called at `vms/initializer/driver.py:466`); the reboot
  sentinel `REBOOT_SENTINEL_PATH`, `/run/agentworks-reboot-required`, which the bootstrap script
  touches and the Lima platform probes after create
  (`capabilities/vm_platform/bootstrap_script.py:57`, `capabilities/vm_platform/lima.py:513`); and
  the GRUB SVE mask `SVE_NOSVE_GRUB_PATH` (`capabilities/vm_platform/bootstrap_script.py:65`), which
  `_apply_sve_mask` rewrites during reinit on an Apple-vz guest
  (`vms/initializer/ssh_keys.py:145-186`, called at `vms/initializer/driver.py:430`, after the VM
  files step). `vms/system_layout`, like `home_layout`, imports nothing: each constant moves into
  it, and its writers import it from there. `shell_env` moves the identity profile, zprofile,
  skeleton seed, retired sudoers and retired sshd paths; `bootstrap_script` moves
  `SSH_PRESERVE_KEYS_PATH` and `SVE_NOSVE_GRUB_PATH`, which it and `ssh_keys` import; `hardening`
  moves its sysctl and fstab paths; `mise` moves its apt key and source paths, which it and
  `packages` import; and `tailscale_dns` moves `TAILSCALED_DROPIN_DIR` and `TAILSCALED_DROPIN_PATH`.
  The guest file program's lock `LOCK_PATH` (`execution/file_program.py:41`), which every file
  writer opens, joins the VM's refused set from `declared_files/paths.py`, since that
  standard-library program cannot import it (`:20-23`).
- `workspaces/layout.SETUP_WRITTEN`: `.git/config`, where the clone's identity is written at create
  and at every repair (`workspaces/backends/vm.py:202`, `workspaces/manager/repair.py:490`), and
  `.git/info/exclude`, where artifact exclusions are written at create and again at rehome
  (`artifacts/git_excludes.py:118-273`, `harness_setup/cleanup.py:35-42`). Other paths under `.git`
  stay allowed.

A path a later Agentworks change starts rewriting conflicts with a declared file until it is listed.

An account key with any component in the session-package namespace is also refused at load. Session
start publishes a standalone skill package under the launch user's home whose directory name begins
with the session's bounded prefix, `agw-s-`, 32 lowercase hex digits and `-`
(`artifacts/session_paths.py:19-22`, used by `plugins/grok/artifacts.py:126` and
`artifacts/native/guidance.py:52`), anywhere a tool home reports
(`artifacts/session_paths.py:25-66`). Session start and restart retire an earlier run's packages
(`artifacts/session.py:244-300`) and session delete retires the rest (`:302-327`), each against the
session's own record and never against an account's `files` record, so a declared file adopted there
would be removed while still declared. The predicate, `is_session_package_name`, sits beside
`session_package_prefix`, built from the same prefix constant and digest length, and matches a
component beginning with that form, so it carries no session identity and needs no runtime state.
The session's private directory lies inside `AGENTWORKS_ARTIFACTS`, which `MANAGED` already holds
(`vms/home_layout.py:28`, `:40`).

A VM `secret` key at or beneath a skeleton source is also refused at load: `useradd -m`
(`agents/initializer.py:84`) copies each source into every new account and gives the account the
copy (shadow 4.17.4, `src/useradd.c:2655-2662`), which would carry a root-only secret out of its
scope. The sources are one list, `vms/system_layout.SKELETON_SOURCES`: `/etc/skel` and
`/usr/etc/skel`, shadow's `USRSKELDIR` default (`src/useradd.c:79-80`), which Debian trixie's
`useradd` copies too. Other plaintext skeleton files stay allowed.

The places a VM key may not enter that only the VM knows, the workspaces root from config
(`config.paths.vm_workspaces`), the existing workspaces and the admin's sudoers grant from the VM's
rows, each account home, each selected APT source's list and an admin dotfiles checkout outside the
home, are checked where the key lands ([section 5](#5-under-the-lock), [section 7](#7-observe)).
Harness setup and artifact publication choose their paths during setup, so they are guarded there
([section 8](#8-ownership-and-removal)).

## 3. The applied set

### Key and payload

`AppliedStateKey.FILES = "files"` (`db/instance_state.py:37-43`), valid for `vm`, `agent` and
`workspace` (`db/instance_state.py:64-76`). Payload version 1:

```json
{
  "components": {
    "agent": {
      "entries": [
        {
          "key": ".kube/config",
          "mode": 384,
          "declared_by": { "kind": "agent-template", "name": "dev" },
          "content": {
            "kind": "secret",
            "name": "kubeconfig",
            "identity": [2049, 131074, 1764930000123456789]
          }
        }
      ]
    }
  }
}
```

- `components`: `vm` and `admin` for a VM (each step replaces its own), `agent`, or `workspace`.
- `key`: absolute for `vm`, relative to the scope's root otherwise, so a rehomed workspace keeps its
  record.
- `mode`: the mode the entry was written with, its declared `mode` or its scope's.
- `content`: `{"kind": "plaintext", "sha256"}`, `{"kind": "secret", "name", "identity"}`, or
  `{"kind": "source", "source", "sha256"}`. A plaintext or source entry's `sha256` is the digest of
  the bytes written; a secret's `identity` is the device, inode and change time of the file the step
  wrote, adopted or healed, `[dev, ino, ctime_ns]`, which is no fingerprint of its value, so a
  secret still records no digest (HLA, Secrets). Retirement compares them (section 8); the
  comparison reads only the references.

Entries sort by key, so equal sets encode identically.

### Codec

`declared_files/record.py`, outside the db package as `harness_setup/state.py:30-64` is. The decoder
is a trust boundary: it checks each key's form (printable, no backslash, the length limits, no
empty, `.` or `..` component, absolute for `vm` and relative otherwise), but not the reserved lists,
checks the content kind (a `workspace` component holds no `secret`), that each `sha256` is 64
lowercase hex digits and each `identity` three non-negative integers, and that the components match
the owner kind, and raises `StateError` naming no payload value. A recorded key that a later release
reserves decodes and meets that list as a forbidden place at the step (section 7), so a release
never makes a record undecodable. `canonicalize_files` joins backup's per-key dispatch
(`vms/backup.py:188-198`) and the doctor read decodes it (`doctor_state.py:450-475`). `db/README.md`
lists the key.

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

`FilesPlan` is built per component from the resolved template and its provenance
(`vms/templates.py:264`, `agents/templates.py:137`, `vms/admin_templates.py:21`): each key, its mode
(`declared_mode`) and its content reference, and for a `text` entry its literal text, taken from the
immutable declaration already in memory. Sources and secrets carry only their references, and the
record persists only references, a `text` entry's as its digest ([section 3](#3-the-applied-set)). A
workspace's comes from strict selection, its binding with its stored overlay through
`resolve_template_with_provenance` (`workspaces/templates.py:102-116`), never through
`resolve_live_template_with_provenance`, which falls back to the overlay alone when the base is
missing (`:151-157`) and would leave the base's files undeclared, so removed. `capture_files(plan)`
then captures each `source` once with `PackageCapture.capture` (`package_sources.py:162-175`; one
member, no directory, fetched on the workstation as artifact sources are), in the command's own
flow, and the plan registers each secret by name with `resolver.register_name`
(`secrets/resolver.py:128-144`), joining the command's one prompt. `prepare_files(plan)` pairs the
plan with its captured sources as `PreparedFiles`, each `CapturedSource` keeping the member's bytes
and its executable bit, which the permission warnings read and which sets no mode. After
`resolver.resolve()`, `prepared.contents(values)` gives each key's bytes (a `text` entry's from the
plan's own text, secrets encoded UTF-8, sources verbatim) and `prepared.redactions(values)` the file
secrets' values.

Building the plan refuses a component whose merged keys include a key and another beneath it, such
as a template's `tool` and an instance's `tool/settings`: each passes the key rules alone, but one
path cannot be both a file and a directory, and in an empty destination either write order would
record one entry before the other fails. Merged keys are unique, so `conflicts(key, other keys)`
(section 2) is this test, and no other path predicate is added. The refusal names both keys and the
layers that declared them, from the provenance the plan already carries, and raises before the lock,
any secret is resolved or prompted for and any request, as every other preparation refusal does,
short of `workspace repair`, which holds it as below. A recorded key and a newly declared key
beneath it, or above it, are not a pair here: the step meets the declared key as `other` or
`directory` because of the recorded entry and refuses with the hint section 8 gives, and the
operator removes Agentworks' leftover file or changes the key. The check is per component: VM keys
lie outside `/home` and `/root`, and each account and workspace has its own root, short of a
workspace placed inside a home, which section 5 leaves undetected.

The redactions join every operation log the step writes into, whether or not native setup inputs
exist: `vms/manager/lifecycle.py:472-479`, `vms/manager/reinit.py:375-379`,
`agents/realize.py:123-128`, and agent reinit's `agents/manager/_reinit_single.py:85-93` and
`agents/manager/_reinit_worker.py:104` (a batch worker's log, which already redacts every value).
Workspace files hold no secret, so workspace create and repair add none.

| Command                                      | Prepared beside                                                       |
| -------------------------------------------- | --------------------------------------------------------------------- |
| `vm create`                                  | `prepare_vm_setup`, `vms/manager/lifecycle.py:324-328`                |
| `vm reinit`                                  | `prepare_vm_setup`, `vms/manager/reinit.py:258-262`                   |
| `agent create`                               | `prepare_agent_setup`, `agents/manager/lifecycle.py:170-177`          |
| `agent reinit`                               | `prepare_setup`, `agents/manager/_reinit.py:203-226`                  |
| `workspace create`                           | `prepare_workspace_setup`, `workspaces/manager/create.py:277-282`     |
| `session create --new-agent/--new-workspace` | `sessions/manager/_create_build.py:348-364`                           |
| `workspace repair`                           | after the lock probe, before the gate, `workspaces/manager/repair.py` |

Agent reinit builds the agent's `FilesPlan` with its candidate (`ReinitCandidate.files`, in
`prepare_candidate`), before single reinit saves an `--update-template` or `--spec`, so a refused
declaration saves nothing; `prepare_setup`, which single and batch reinit share, adds its secret
names to `ReinitSetup.secret_names` (`agents/manager/_reinit.py:216`), which both register. Capture
stays out of `prepare_setup`: the single flow captures after it, and the batch coordinator after its
confirmation, once per distinct source across the batch, skipping blocked targets. A batch carries
the captured bytes to its worker in `AgentTarget`, without the plan, as `snapshot` already carries
the setup inputs (`agents/manager/_reinit_batch_models.py:27-39`, `:61-74`). The worker prepares
again before it locks (`agents/manager/_reinit_worker.py:45-47`), which rebuilds the plan and
captures nothing, and writes the bytes the target carries. It adds no comparison of its own: the
plan's keys, modes and references come from the resolved template's `files` alone, which the
worker's existing comparison of `target.template` with its own covers (`:86`), and the declaring
layer it records, never compared, comes from the layers `:87` compares. A declaration changed since
the coordinator captured refuses there, and a source whose content changed behind an unchanged
reference is not re-read.

`workspace repair` already resolves its live template under the lock for git identity
(`workspaces/manager/repair.py:441-444`); it now resolves it with provenance before the gate and
captures its sources there. Its files register no secret, so the gate is unchanged. When strict
selection cannot resolve the binding, as when its base template is gone, the files step changes
nothing: it keeps every path and its record, and warns, naming the unresolved template, whenever a
record exists. Describe reports the same selection as `unverifiable`
([section 9](#9-pending-changes)). Anything else that fails while preparing repair's files is held
rather than raised before the gate: the hold catches the `AgentworksError` that preparation raises,
and since repair's files register no secret, no prompt or abort reaches it. That covers, for
example, the plan's refusal of merged keys that nest and a `SourceRefError` from `capture_files`
(`PackageCapture.capture`, `package_sources.py:162-175`, or its one-member refusal). A stored
overlay that no longer decodes never reaches it: repair's registry load decodes every stored
workspace overlay (`bootstrap.py:199`, `resources/live_publish.py`) and refuses before the gate, as
it did before files, with no step run and the record kept. Repair's files step then fails with it
under section 6, before it observes anything, with the failure's own message, so the access steps
still run and repair exits non-zero. Every other command still refuses before its lock.

No scope's `default` is ever gone. With no authored `default`, selecting that name resolves the
built-in empty template (`vms/templates.py:91-94`, `agents/templates.py:87-90`,
`workspaces/templates.py:79-82`), so removing an authored `default` is the same edit as emptying its
`files`: the next application retires what it declared, as it retires any undeclared key, and
describe shows those paths as pending removals until then.

## 5. Under the lock

Files add no lock entity. Right after each command's existing re-checks:

| Command            | After                                                                                                                                      |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `vm create`        | the vm exclusive (`vms/manager/lifecycle.py:387`)                                                                                          |
| `vm reinit`        | `require_unchanged` (`vms/manager/reinit.py:349-354`)                                                                                      |
| `agent create`     | `require_layers_unchanged` (`agents/manager/lifecycle.py:239-240`)                                                                         |
| `agent reinit`     | `validate_setup` (`agents/manager/_reinit.py:229-238`), in a batch worker after its comparisons (`agents/manager/_reinit_worker.py:82-89`) |
| `workspace create` | `_guard_vm_status` (`workspaces/manager/create.py:321-324`)                                                                                |
| `session create`   | `require_layers_unchanged` (`sessions/manager/_create.py:477-485`)                                                                         |
| `workspace repair` | `require_unchanged` (`workspaces/manager/repair.py:159-160`)                                                                               |

the command:

1. reads the component's `files` record, which is read nowhere before the lock, and returns at once,
   sending nothing, when both the desired and the recorded entries are empty;
2. for the `vm` component, builds its forbidden places from rows read now: `/home`, `/root`, the
   Agentworks trees, `config.paths.vm_workspaces`, every workspace row's path, each account home on
   the VM, the admin's and every agent's from their rows (`linux_users.py:6`), which `/home` already
   covers by spelling but which the identity check needs to recognize a whole home bind-mounted
   elsewhere, as R3 promises for a whole root, and the admin's grant `/etc/sudoers.d/<admin>`, named
   from the VM row (`capabilities/vm_platform/sudoers.py:29-33`). The grant is matched by exact
   name, since a byte-identical declaration would otherwise adopt it and delete it when the
   declaration is dropped; the operator's own sudoers fragments stay allowed. It adds each selected
   APT source's list, `APT_SOURCES_DIR/<source_file>` (`vms/initializer/packages.py:36`, written at
   `:114-126`), from the sources `_resolve_apt_sources` resolved before the step
   (`vms/initializer/driver.py:411-416`). Each workspace path is read through
   `addressable_workspace_path` (`workspaces/guest.py:78-98`); a stored path it refuses, such as a
   tilde path an earlier release kept, has no boundary to check, so the files step propagates
   `addressable_workspace_path`'s refusal and remedy, naming the workspace;
3. for an `admin` or `agent` component whose declaration has a `dotfiles_source`, adds a forbidden
   place: the dotfiles destination, rendered and expanded as setup renders it
   (`vms/initializer/driver.py:651-657`, `agents/initializer.py:408-414`, `sources.py:241-255`). A
   key that is, holds or lies inside it is refused, for either source kind: the later sync replaces
   a local source's destination whole (`sources.py:379-386`), so a declared file there would be
   removed after it is recorded, and a Git source refuses a destination that is not its clone or
   brings the clone to its ref (`:400-417`), so a declared file there would fail that sync or be
   overwritten by it. The admin's rendered destination, when absolute and outside its home, is a
   forbidden place of the `vm` component too, so a VM file cannot land in that checkout either. An
   admin destination's change takes effect only through `vm reinit`, whose VM files step sees the
   new destination, so a recorded VM key that is, holds or lies inside it is refused there while
   declared, and while not declared is dropped when at or beneath it or retired as usual when above
   it (section 7), all before the admin's sync. An agent's destination outside its home is guarded
   by agent setup instead: before its dotfiles sync (`agents/initializer.py:402-414`), when the
   rendered destination is absolute and outside the agent's home, agent create and reinit read the
   VM component's `files` record, which only a VM-exclusive operation changes and so holds still
   under the agent's lock, whose set holds the VM shared as an ancestor
   (`native_locks/_entities.py:69-73`, `:156-157`). They refuse, naming the path, if a recorded VM
   key conflicts with that destination by spelling (section 7), and refuse, naming the record, if it
   does not decode, as the VM files step does when section 3's decoder raises. A bind mount of an
   agent checkout is within R3's alias exception.
4. adds the scope's setup-written list to the component's forbidden places:
   `vms/system_layout.SETUP_WRITTEN` and `LOCK_PATH` for the VM, `home_layout.SETUP_WRITTEN` under
   the home for an account, and `workspaces/layout.SETUP_WRITTEN` under the root for a workspace. A
   desired key there is already refused at load; carrying the list here makes it apply to recorded
   keys too (section 7).

Beyond its setup-written list, a workspace component has no forbidden places, nor an account beyond
its dotfiles destination: their keys are relative, and the walk refuses a link on any component, so
they stay beneath their root. A workspace placed inside another workspace or a home, which
`workspace rehome` accepts today (`workspaces/manager/rehome.py:132`, #1022), is not detected, like
a bind-mounted directory; R4 still refuses an existing file whose content differs.

`workspace repair` now prepares files from its stored template binding and overlay before its gate,
so under its lock it also runs the layer re-check `session create` uses, `require_layers_unchanged`
(`recheck.py:152`).

`resolve()` already guarantees every registered secret has a value, so no secret re-check is added.
Files add no re-read of the config and manifest files. Agent reinit, single and in each batch worker
(`agents/manager/_reinit_worker.py:84`), already re-reads the manifest files under its lock and
refuses when its declaration inputs changed (`agents/manager/_reinit.py:229-238`, `:258-266`,
through `load_request_registry`, `bootstrap.py:184-199`), so it catches an edit to the `files` of a
manifest-declared resource it composes, a `text` entry's through the digest its projection keeps
(section 9); it reuses the config file it loaded. Elsewhere an edit made while the command prompts
is applied by the next application and shows as pending until then (R9), as for every other
declaration.

## 6. The application step

```python
@dataclass(frozen=True)
class FilesPlace:
    component: Literal["vm", "admin", "agent", "workspace"]
    root: str                   # "/", the account home, or the workspace's addressable path
    owner: str                  # "root", the account's user, or the admin for a workspace
    group: str | None           # "root", the workspace's linux_group, or None for an account,
                                # whose owner's primary group observe resolves
    elevated: bool              # VM files only
    forbidden: tuple[str, ...]  # section 5's forbidden places, the setup-written list included

def apply_files(writer: Files, admin: Files, place: FilesPlace, plan: FilesPlan,
                contents: Mapping[str, bytes], recorded, checkpoint, *,
                dpkg_leftovers: bool = False) -> AppliedComponent: ...
# AppliedComponent: entries (the new record), written, adopted, removed, dropped, reserved
```

1. **Observe** every desired and recorded key in one request ([section 7](#7-observe)).
2. **Decide** each key ([section 8](#8-ownership-and-removal)). Any refusal raises before anything
   is written.
3. **Write** each entry whose observed digest, mode or owner differs from its content and the
   entry's mode and the scope's owner with
   `writer.write_if(path, data, expected=<observed digest or None>, mode, parent_mode, gid, elevated)`,
   passing the gid observe resolved, so a file under a setgid parent still converges
   (`execution/files.py:166-200`), with a checkpoint after each. For a secret the checkpoint records
   the written file's identity. `_replace` sets the owner and mode on its temporary file before the
   rename (`execution/file_program.py:315-321`) and changes no file metadata after it (`:329-337`
   only syncs the directory), so it keeps the temporary file's descriptor open across the rename
   (`:325-328`) and `fstat`s it then, since the rename updates the change time. Every write prints
   that `[dev, ino, ctime_ns]` as one JSON line, which the program's stdout contract (`:10-11`)
   gains, and `Files.write` and `Files.write_if` return it. A secret whose observed file holds the
   declared value, its observed digest equal to the resolved value's digest computed in memory as
   adoption does, is not rewritten, and its observed identity is recorded, so a lost checkpoint, an
   identical replacement or a renumbered device heals; a rotated one is rewritten and its new
   identity recorded. An adopted file that already matches is recorded without a write.
4. **Remove** each recorded key no longer declared: `remove_if(path, expected=<recorded digest>)`
   (`execution/files.py:291-295`), or for a secret `remove_if(path, identity=<recorded identity>)`,
   whose `_remove_if` (`execution/file_program.py:386-396`) opens the destination and compares its
   `fstat` device, inode and change time instead of its digest, with a checkpoint after each
   ([section 8](#8-ownership-and-removal)).
5. **Warn** (workspace only) about the paths step 3 wrote that the clone does not ignore (R3),
   leaving out any under `.git/`, which `check-ignore` never lists. One best-effort request runs
   `git -C <root> check-ignore --stdin -z` as the admin, who owns the clone
   (`workspaces/backends/vm.py:113`) and so is the user Git accepts, as repair's git identity step
   does (`workspaces/manager/repair.py:464-468`). The written keys, relative to the root, go
   NUL-separated on stdin (`Bytes`, `execution/requests.py:70`), and a deadline bounds the request.
   Exit 0 or 1 is an answer: the written paths the NUL-separated output does not list go in one
   `output.warn`, naming each. Git reports no tracked path as ignored, so a tracked file warns too,
   as `git status` would show it. Any other outcome (no clone, so exit 128; no Git; a timeout or a
   failed request) warns nothing, and the step never refuses or fails on it. A path inside a
   submodule makes Git exit 128 for the whole batch, so that run warns about none of its paths,
   which is accepted for a best-effort warning. Git runs with `-c core.fsmonitor=`, so a monitor
   named in a clone config the workspace group can write never starts.
6. **Report** one line per scope for each of written, adopted and removed, naming every path, as
   publication reports its changes (`artifacts/publication.py:236-237`); a dropped key already
   warns.

Before it writes anything, the step warns where it changes permissions, per the operator's
2026-12-16 rulings: at most one warning per situation per scope and pass (the VM's second pass after
packages may warn again), listing every path, and none for a situation that did not occur. There are
two situations: an existing file it rewrites whose mode or owner change and that was not as the step
last applied it (an adopted file, or a recorded one changed on the VM; a declared `mode` change, a
rewrite for content alone and an adoption that changes nothing draw none), and a file it writes from
an executable `source` whose entry declares no `mode`. Each warning's remedy, `MODE_HINT`, is to set
the entry's `mode` in its template or instance spec; owners stay fixed by scope. A new file and a
missing parent directory draw no warning: they take the documented modes.

The VM files step runs a second time right after Phase B installs its packages, with the same place,
plan and checkpoint: `apt-get install --force-confnew` replaces a declared file at a package's
configuration file path on that package's first install, so the second pass converges it, and is a
no-op otherwise. That pass adds each declared secret's `<path>.dpkg-old` to its observation and
warns, naming it, when one exists, since dpkg left the replaced value there; it never removes it.

Parent modes are publication's (`artifacts/publication.py:299-303`): `0755` as root, `0700` in a
home, `2770` in a workspace. VM files pass `group="root"`, so a file created under a setgid
directory still converges to `root:root`. Existing workspaces use the row's `linux_group`
(`recheck.py:86`), which repair already reads (`workspaces/manager/repair.py:162`); only workspace
create, which has no row yet, uses `workspace_group(name)`.

| Scope     | Runs at                                                                                                                         | Writer                               | Record                              |
| --------- | ------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------ | ----------------------------------- |
| VM        | `_phase_b_setup`, after `_resolve_apt_sources` (`vms/initializer/driver.py:411-416`), before `_preserve_ssh_host_keys` (`:422`) | the admin's `files`, `elevated=True` | direct; the row exists (`:145-146`) |
| Admin     | right after VM files: the admin home exists after Phase A, and system install commands run as the admin later                   | the admin's `files`                  | direct                              |
| Agent     | first in Phase 2, after `agent_files` (`agents/initializer.py:308-311`)                                                         | `agent_files`                        | create: buffered; reinit: direct    |
| Workspace | after `create_vm_workspace` (`workspaces/realize.py:141`), before native setup (`:143`)                                         | admin `Files` with the group         | buffered                            |
| Repair    | after step 2, admin in the group (`workspaces/manager/repair.py:202-212`), before ownership (`:214`)                            | as workspace                         | direct                              |

Observation runs as root through the admin's access in every scope (`agents/initializer.py:212` for
agents). `run_initialization` and `_phase_b_setup` (`vms/initializer/driver.py:152-171`,
`:377-392`), `create_agent_on_vm` (`agents/initializer.py:161-173`), `realize_agent`
(`agents/realize.py:61-78`) and `realize_workspace` (`workspaces/realize.py:49-63`) gain the
prepared components. Repair's step follows the admin joining the group, since a non-root writer can
set only a group it belongs to.

A refusal raises in create and reinit: Phase B marks the VM `failed`
(`vms/initializer/driver.py:231-235`), creates roll back their place, and reinit stops with its
confirmed prefix recorded. In `workspace repair` any files-step failure, a refusal, a request that
fails (connectivity, a write conflict) or a preparation failure section 4 holds, is reported, the
remaining recovery steps (ownership, mode, ACL, traversal, membership) still run, and repair then
exits non-zero by raising it.

## 7. Observe

`execution/file_program.py` gains one read-only batched operation, `observe`, beside `read` and
`stat` (`_READERS`, `execution/file_program.py:468`). For each path it walks with `_Walk`
(`:98-140`); a walk that fails re-reads the path's components with `lstat`, since a link on a parent
component and a file there both fail its `O_DIRECTORY|O_NOFOLLOW` open with `ENOTDIR`, so a link on
any component is reported as `link` and a file where a directory belongs as `other`. A path the walk
may not enter (`EACCES`, `EPERM`, as on some network or FUSE mounts) is reported as `denied`, and
one it cannot read for any other reason (an over-long name, an I/O error, a component vanishing
mid-walk) as `unreadable` with the error's name, each naming that path rather than failing the
batch. It reports the destination's state through `_stat`'s logic (`:214-241`): `absent`,
`directory`, `other` or `file` with digest, mode, uid, gid, device, inode and change time, which the
same `fstat` already reads (`:226-231`), taken before the digest is read, as `_stat` reads its mode
before its digest (`:231-232`); an adopted or healed secret records that observed identity. The same
request resolves the scope's owner and group names to the uid and gid the step compares against.
`Files.observe(paths, *, forbidden, owner, group, elevated)` (`execution/files.py:139-164` is its
sibling) adds `observe` to `_UNLOGGED_STREAMS` (`:47-48`), since its output carries digests.

The batch stays one request with no size of its own, so it travels on stdin: each argument is capped
at 131,071 bytes (`execution/envelope.py:46-50`, `:174-178`) and stdin is not. `observe` joins
`SEALED` (`execution/file_program.py:71-76`) with `paths` and `forbidden`, so they leave the logged
argument as digests do. The guest's `main` hands a reader off before it reads the sealed header
(`:490-498`), so it reads that header for a sealed reader too, before dispatching it and without
taking the lock. The module docstring (`:3-6`) and `SEALED`'s widen from content digests to any
parameter an argument cannot carry. `Files.observe` captures the reply with a fixed 64 MiB
`CaptureOutput`, as repair's tree listing does (`TREE_OUTPUT`, `workspaces/manager/repair.py:45`),
rather than the 1 MiB default (`execution/requests.py:21`). That holds about 250,000 states, well
past any component's declared files; a larger reply ends as `Unknown(OUTPUT_LIMIT)` before any
change.

A link on any component, the root included, is refused: the file program would refuse that path at
its first write (`execution/file_program.py:13-15`). A component's forbidden places are checked by
spelling and by identity; either match refuses a desired key, naming the forbidden place. They apply
to recorded keys too, the setup-written list among them, so a key a later release reserves is
handled alike: a recorded key that now lies in a forbidden place takes the ownership table's
forbidden outcome, so an undeclared one is dropped from the record with a warning and its path left
untouched. It is never deleted, so a retired key cannot remove another scope's file seen through it,
and it never refuses, so the operator is never stuck. By spelling, a desired key that is, holds or
lies inside a forbidden place's path, the key rules' `conflicts` (section 2), and a recorded key
that is or lies inside one. This covers a place that is missing, which observation cannot see. A key
at or beneath a missing workspace directory awaiting repair would create its place, since `write_if`
creates missing parents (`execution/file_program.py:291-292`); a desired key holding a missing
place, such as `/srv/team` when `vm_workspaces` is `/srv/team/workspaces`, would leave a file where
setup later needs a directory. An ancestor of a place that exists is a directory, which the
ownership table already refuses, so `holds` changes the outcome only for a missing place. A recorded
key holding a place is not forbidden: a regular file there has nothing beneath it to reach, so an
undeclared one is retired as any other, and Agentworks removes its own file from where setup needs a
directory. By identity: the request stats each existing forbidden place, following a link on the
place itself, and reports for each path the places whose device and inode equal a directory its walk
entered below `/` or the destination itself, so the reply stays one state per path rather than one
per component; a key whose way passes through a place's identity is refused. A place whose `stat`
fails has no identity and is checked by spelling alone. A link to a forbidden directory, or a bind
mount of one, such as the bind-mounted workspace storage the sample config describes
(`cli/agentworks/sample-config.toml:79`), shares its identity and is caught. A bind mount of a
directory beneath one, elsewhere, is not.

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
  written (`plugins/_harness_native/native.py:144`, `plugins/antigravity/setup.py:80`,
  `artifacts/native/mcp.py:336`), refuses a reserved path, so the integration's setup fails with a
  reason naming the declared file and joins the operation's setup failures.
- `publish_artifacts` (`artifacts/publication.py:129-274`) drops each reserved path from `previous`
  before it plans (`:150-152`), so it neither observes nor retires that file and its next checkpoint
  records it no longer, and it never adopts or publishes a reserved path (`:266-270`).
- Workspace Git exclusions reconciled during harness setup (`artifacts/git_excludes.py`) refuse a
  reserved path too, which covers a clone whose `.git` is a file pointing at an exclude file that is
  declared.

A path can already belong to the scope's artifact record, as when the operator moves an artifact to
a `files` entry. The files step takes it by the table below, as any other path, and never edits the
artifact record; publication drops the path from that record the next time harness setup runs. The
accepted cost: after a `workspace repair`, which runs no harness setup, artifact inspection may
still list the path. A workspace's harness setup runs only at create (`workspaces/realize.py:147`),
so the entry stays for the workspace's life, as any later change to its artifacts does. Session
launch reads it as an ancestor artifact (`artifacts/routing.py:442-445`), which refuses only a
session artifact at the same path (`artifacts/session.py:145-147`). The entry also keeps that path's
artifact Git exclusion, which `workspace rehome` sets up again at the new path
(`harness_setup/cleanup.py:35-42`, `_workspace_excludes`, `:83-98`), so a path taken from an
artifact can stay excluded from Git.

Since files run before harness setup in every operation, this catches a collision on the first
create. In the other order, harness setup having written the path in an earlier operation, the files
step meets an existing unrecorded file and refuses it unless it already holds the declared content
(R4). Plugin and marketplace contents are placed by the native CLI inside the tool home, at paths
Agentworks does not choose; a declared file there is not guarded.

| Recorded | Observed                                                          | Declared: outcome                                                                                                             | Undeclared: outcome                                                                                                                        |
| -------- | ----------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| no       | `absent`                                                          | write                                                                                                                         | (not applicable)                                                                                                                           |
| no       | `file` holding the declared content                               | adopt: record, rewrite if mode or owner differ                                                                                | (not applicable)                                                                                                                           |
| no       | anything else                                                     | refuse: no record of it (R4)                                                                                                  | (not applicable)                                                                                                                           |
| yes      | `file`                                                            | rewrite when digest, mode or owner differ; otherwise no rewrite, the observed digest or a secret's observed identity recorded | remove when it holds the recorded digest, or a secret the recorded identity; otherwise drop from the record with a warning, path untouched |
| yes      | `absent`                                                          | write                                                                                                                         | drop from the record                                                                                                                       |
| yes      | `link`, `directory`, `other`, `denied`, `unreadable` or forbidden | refuse (R4)                                                                                                                   | drop from the record with a warning, path untouched                                                                                        |

A refusal names the path, the scope and what blocks it, with a hint for each observed state:

- `file` or `other`: remove the named file, the one at the path or on the component where a
  directory is needed, or change the key.
- `directory`: remove it if its contents are not needed, or change the key.
- `link`: Agentworks never writes through a link, so remove the link, replace a linked directory
  with a real one, or change the key.
- forbidden: change the key or the declaration, since no removal makes that path eligible.
- `denied`: the path cannot be read as root there, so change the key or make the place readable.
- `unreadable`: the path failed with the named error, so fix the path or change the key.

Retiring a recorded key removes the file only while it still holds the recorded digest, or for a
secret the recorded identity, so a file seen through an alias the step does not detect, or edited or
replaced since, is dropped from the record with a warning and left in place, the outcome of a
forbidden path. The change time makes that true for a secret too: a file edited in place, or
recreated after a removal even on the freed inode, has a new change time once a clock tick has
passed since the write, so its identity differs. The tick is coarse on some filesystems (about 4 ms
for ext4 on Debian), so a writer acting within one tick of the rename, outside the lock, is not
distinguished; writers that bypass the lock are outside the file program's threat model
(`execution/file_program.py:17-18`). A changed identity fails safe the same way, whether another
writer edited or replaced the file or its device number changed after a reboot on some filesystems:
a secret left behind so stays at rest until the operator removes it, and the warning names its path.
By design under R4, retirement can remove a file Agentworks did not write only when that file holds
the recorded content: for `text` and `source`, a byte-identical file; for a secret, a file that held
the declared value at an application while it was declared, since adoption and healing record its
identity. If another scope holds it, that scope's next application writes it back.

A file holds the declared content when its observed digest equals the digest of the bytes the step
would write; for a secret that is the resolved value, hashed in memory and never recorded. An
adopted file is Agentworks' from then on: removing its declaration removes it, and it takes the
entry's mode and the scope's owner, so an executable bit is kept only when the entry's mode has one.

The step checkpoints after each confirmed write or removal, so a failure part way leaves at most the
one file being written in a state the record does not show, plus the temporary sibling a killed
write leaves (`execution/file_program.py:252-260`):

- a new file still holding its declared content is adopted by the next application;
- a new file whose content changed before the next application (an edited declaration, a rotated
  secret or a moved Git reference) is refused, naming the path, and removing it clears the refusal;
- a new file whose entry was removed from the declaration before the next application is never
  observed again and stays on the VM;
- a rewritten entry still carrying its old reference compares as changed and is rewritten, and a
  removed one still recorded is observed `absent` and dropped;
- an entry rewritten whose checkpoint was lost is recorded again by the next application while it is
  still declared, a secret's identity healing likewise, and once undeclared it no longer holds its
  recorded digest or identity, so it is dropped from the record with a warning and left in place.

`write_if` opens the existing file as the writer (`execution/file_program.py:311`), so a file the
scope's writer cannot read, such as a root-owned file in an account home, fails its write as a
denial naming the path, after the changes before it are recorded.

An existing owner (VM after Phase A, `vm reinit`, `agent reinit`, `workspace repair`) writes each
checkpoint, its `files` slice alone, with `replace_applied_slices` (`db/instance_state.py:533-577`).
A fresh agent or workspace has no row, so its checkpoints stay in memory, as native setup's do with
`buffered=True` (`harness_setup/dispatch.py:155-157`), and the caller writes the last one in the
transaction that inserts the row (`agents/realize.py:177-196`, `workspaces/realize.py:167-191`). A
failed create removes the place with its files (`agents/realize.py:105-114`,
`workspaces/realize.py:95-126`); if that rollback fails no row exists, and a retried create refuses
the leftover home (`agents/initializer.py:67-84`) or occupied path.

Reused from publication: a checkpoint after each change (`artifacts/publication.py:203`, `:218`,
`:268-273`), adopting a matching unowned file, conditional `write_if` against the observed digest
and `remove_if` against the recorded one, refusing a directory at a file destination (`_observe`,
`:284-289`), and parent modes.

Removal leaves parent directories in place, as R6 asks only for files. `vm reinit`'s cleanup of the
workspace tmuxinator projects releases up to 0.19 generated, which removes a workspace's
`.tmuxinator.yml` by its old header (`workspaces/retired_tmuxinator.py:11-13`), honors files
ownership: `_retire_workspace_tmuxinator_projects` (`vms/initializer/driver.py:298-313`, called at
`:716`) leaves out of the project removal each workspace whose `files` record holds
`.tmuxinator.yml`, so an adopted or declared file there stays. A workspace whose record does not
decode is left out too, with a warning, so the step stays non-fatal. The admin's discovery links are
retired as before. A workspace delete that keeps the tree, as it does when the stored path is
unknown (`workspaces/manager/delete.py:289-296`), leaves the declared files with the rest of the
tree.

## 9. Pending changes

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
| `_resolve_pane_env` (`sessions/multi_console/secrets_env.py:256`)                                           | vm, workspace, agent or admin | `console create`, `start`, `restart`, `attach`, `add-sessions`, `restore-session` |
| `_resolve_admin_env` (`sessions/multi_console/secrets_env.py:345`)                                          | vm, admin                     | the same console commands, for the admin's pane                                   |

`output.py`'s per-request dedupe (`output.py:920-953`) generalizes: `_warned_deprecations` becomes
`_warned_keys`, `reset_deprecation_warning_scope` becomes `reset_warning_scope` (called at
`bootstrap.py:58`), and `warn_once(message, *, key)` joins `deprecation`, which keeps its
suppression check. The key is `pending:<kind>:<owner kind>:<owner name>:<component>`. A scope the
same command creates has no row yet and is skipped; applying commands apply instead of warning.

A batch `session start` or `session restart` runs each target in a worker whose context starts empty
(`orchestration/batch.py:103-118`), so that dedupe would not span the batch. Its coordinator already
composes every launching target's scopes before dispatch, from the VM, workspace and agent rows it
snapshots for the target (`runtime_state/_session_batch_prepare.py:37-47`):
`prepare_session_definition` (`:84-96`, `:160-170`) builds the target's `_session_secret_target`
(`sessions/manager/_runtime.py:228`), which reaches `_resolve_session_env_scopes`
(`sessions/manager/_env.py:307`). The coordinator's own compositions therefore issue the warnings,
once per scope across the batch, and the workers stay silent: `_run`
(`orchestration/batch.py:103-110`) enters `output.worker()`, new since `output` has no such flag at
`442c17a15`, beside `operation_label`: a context flag under which `warn_pending` does nothing, so a
worker's repeat of the composition (`runtime_state/_session_batch_start.py:157-168`) adds no
warning. The coordinator resolves nothing it does not resolve today.

Remedies: VM and admin files `agw vm reinit <vm>`, agent `agw agent reinit <agent>`, workspace
`agw workspace repair <workspace>`.

## 10. Tests

Behavior at boundaries, no prose assertions; fakes follow `tests/phase_b_support.py`,
`tests/_initializer_support.py` and `tests/instance_state_support.py`.

| Requirement | Tests                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| R1          | each model accepts the three forms and refuses zero or two; a workspace template or instance spec refuses a `secret` entry at load; a session template refuses `files`; layers merge by key; a secret entry yields an auto-declared secret edge attributed to its layer                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| R2          | in request order, VM then admin files precede `_preserve_ssh_host_keys`, agent files precede the profile write, workspace files precede native setup, repair's follow group membership; no scope's files appear in another's set                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| R3          | the key table row by row, with one tree and one file from the setup-written lists; a VM secret beneath each skeleton source refused at load; `observe` run locally on POSIX against a temporary tree reports links (root included), owners and identities; an `observe` batch whose paths exceed one argument's cap, and whose reply exceeds 1 MiB, completes in one request with its paths absent from the logged argument; a VM key reaching a forbidden place, by spelling, through a linked root or through a bind-mounted alias, is refused, as is the admin's sudoers grant by exact name; an account or workspace key through a link is refused; a refusal issues no write; a written workspace file warns when Git exits 0 or 1 without listing it, is silent when Git lists it as ignored, and is silent on any other outcome; an account key that is, holds or lies inside its rendered dotfiles destination is refused, for a local and for a Git source, a missing destination included, and so is a VM key that is, holds or lies inside the admin's absolute destination outside its home, or at a selected APT source's list; a VM key through a whole account home bind-mounted elsewhere is refused; a VM key at the guest file lock `LOCK_PATH` is refused, and a recorded key at it is dropped with a warning; an account key with a component named by `session_package_prefix`, with and without a run id, or the Grok entry name, is refused at load and one merely resembling it is not; outside `workspace repair`, a component whose merged layers declare a key and another beneath it is refused with zero resolves, zero prompts and no request, naming both keys and layers; a desired VM key at the missing workspaces root's parent is refused by spelling with no write, and an undeclared recorded key there holding its recorded digest is removed                                                                                                           |
| R4          | an unrecorded file holding the declared content, a secret's included, is recorded, and rewritten only when its mode or owner differ; an unrecorded differing file refuses with no write; a recorded file edited or re-owned on the guest is rewritten; a VM file under a setgid directory converges to `root:root`; a declared settings or MCP document fails that integration's setup on the first create; publication never adopts or publishes a reserved path, and drops one from its previous record without touching the file, so agent reinit's harness setup leaves a file the files step took from an artifact in place; an undeclared recorded link is dropped untouched; `vm reinit` keeps a workspace `.tmuxinator.yml` with the old generated header that the workspace's `files` record holds, and still removes one it does not, and leaves out, with a warning, a workspace whose record does not decode                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| R5          | a VM secret file is written `0600` as root's; the record, operation log, describe output and request arguments hold no secret value; an unresolvable secret refuses before the scope changes anything on the VM                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| R6          | an undeclared entry is removed and its parent directories kept; owner delete leaves no `files` record; a failure after each write or removal leaves each case section 8 names behaving as it says; a file the writer cannot open fails as a denial naming the path, with the earlier changes recorded; `workspace repair` of a workspace whose base template is gone, with a stored overlay, removes no file, keeps its record and warns; `workspace repair` with a source it cannot capture changes no file, keeps its record, runs its access steps, reports the files step's failure once naming the key and its source, and exits non-zero, and so does repair whose template and overlay declare a key beneath another, naming both keys and their layers, while repair whose stored overlay no longer decodes refuses before its gate with no step run, and repair whose base template is gone still warns, when a record exists, and exits zero; removing an authored `default` retires the files it declared at the next application, shown pending in describe first; a component with no desired and no recorded entries sends no request, and a VM with files refuses a stored tilde workspace path and a stored path with a `..` component, naming the workspace; an undeclared recorded key that now lies in a forbidden place, or whose file no longer holds the recorded digest, or for a secret the recorded identity, is dropped from the record with a warning, its file untouched; a recorded key a later release reserves still decodes; agent setup refuses before its dotfiles sync when its destination outside the home is, holds or lies inside a recorded VM key, a recorded key at a missing destination's parent included, or the VM record does not decode; a secret edited in place or recreated at its path after the record was written is dropped with a warning, not removed, and a declared secret whose file holds its value records the observed identity |
| Permissions | a declared `mode` is accepted in its quoted forms and refused as a number, with special bits, with group or other bits on a secret, or where the workspace ACL would change it, each naming the key; it is written, recorded and compared, a change shows as drift and is applied by the next run, and an instance spec entry overrides the template's; an existing file whose mode or owner changes, and an executable source's file with no declared mode losing its execute bit, each warn once per scope listing every path with `MODE_HINT`; a declared mode change, a new file, a created parent directory, a rewrite for content alone and a second unchanged run draw no permission warning; a mode its owner cannot read is refused at load                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| R7, R9      | describe and `agw resource show`, its raw declaration included, never print a `text` value; describe shows the record with modes, `match` or `drift` with each added, changed and removed path and the remedy, and connects to nothing; a rotated secret or changed source content is not drift; two compositions of one scope warn once; a batch `session start` of targets that share a scope with pending changes warns once for it, and its workers issue no pending-change warning                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| R8          | codec round trip and canonical form; a `text` entry is written from the plan's text; decode refuses a bad key, content kind or component; editing a template and running `agent shell` issues no file request and leaves the record unchanged                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| R10         | `compare` and `warn_pending` driven by plain dicts                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| R11         | every command's lock request is unchanged by files; `workspace repair` re-checks its stored layers under its lock; a batch agent reinit captures each file source once, in the coordinator, and a worker whose rebuilt plan differs from its target's refuses under the lock                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |

Repair pins: a refusal before the gate (missing workspace or VM) makes zero resolves and zero
prompts, as repair promises today (`workspaces/manager/repair.py:107-108`), and captures no source.
A files refusal in repair still runs the later steps and exits non-zero.

Windows: the key rules are string-only and run in the Windows job, a backslash key included; a
`file::C:/...` source captures through the Windows path (`package_sources.py:177-180`, `:253`) with
its bytes, CRLF included, kept. `observe`'s local tests skip on Windows, as the file program's do.

## 11. Collateral

- ADR `docs/adrs/0028-secret-files-at-rest-at-their-scope.md`: secret files are an explicit,
  declared exception held at rest for the life of their scope, at the VM, admin and agent scopes
  only, and never placed under a skeleton source. No archive reaches one, since `vm backup` and
  `workspace copy` archive only workspaces and VM and account files are kept out of workspace trees,
  by the VM's containment check and by spelling. The claim holds within R3's bounds, since neither a
  workspace a rehome places inside a home (#1022) nor a bind-mounted directory is detected. It also
  says that an existing file adopted at a declared path is Agentworks' from then on. It qualifies
  ADR 0013's Status sentence "the decision itself remains CLI-side injection with no VM-side secret
  storage" (`docs/adrs/0013-cli-side-secret-injection.md:7-9`) as holding for `env`, and adds an
  Amended line there, as the earlier amendment did (`:11-17`).
- `cli/agentworks/sample-config.toml:163-168`: "never persists secret values to disk" holds for
  `env`, with a pointer to secret files.
- `docs/guides/idempotency.md`: a files row in the VM reinit, agent reinit and workspace repair step
  tables (`:49-202`, `:276-292`), and the repair section's "not full template convergence" and
  "never ... deletes workspace contents" (`:278-280`) qualified, since repair now applies files and
  removes undeclared ones.
- `cli/README.md:330`: a `files` subsection beside its environment variables and secrets section.
- `cli/agentworks/guide/guide-content/templating.md`, where `env` is taught: `files`, noting that
  `text` is literal and takes no `${agw:...}` references, that an entry may declare its `mode` and
  otherwise takes its scope's, that a workspace takes no `secret` entry, and that a matching file
  already at a declared path is adopted and removed with its declaration; and one line that
  workspace files are not excluded from Git, unlike workspace artifacts (`artifacts/README.md:624`),
  and that a written file the clone does not ignore draws a warning naming it.
- `cli/agentworks/secrets/guide-content/secrets.md`: secret files at rest, and that a VM secret file
  is root's alone, so a secret every agent needs is declared on each agent.
- `db/README.md`: the `files` key and its owners.
- The four models' field docstrings, the schema reference and the generated sample.
- Completions: none.
