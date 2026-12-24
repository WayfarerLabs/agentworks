# Feature files low-level design

How a feature is given files for its own run (FRD R4) and how it keeps files at its scope (R13).
Paths are under `cli/agentworks/` at `54ba3adcd`. ADR 0028 governs secret files; nothing here widens
it.

## Files kept at the scope

### Contract

```python
class Feature(Capability):
    def scope_files(self) -> Mapping[str, FileEntry]:
        """Files this activation keeps at its owner's scope, derived from its config alone."""
        return {}
```

Keys and entries are those of the owner's own `files` block (`declared_files/entry.py`): absolute
paths at the VM, home-relative for the admin and agents, root-relative at a workspace. The method
reads only the activation's bound config, so it answers before any lock, secret or connection, and
the same config always gives the same files. A session keeps no files, because no scope there has a
`files` block: a session activation whose feature returns any is refused when the session is built.

Core checks what the method returns, since the feature may be a plugin's:

- the table validates as the owner's own table type (`VMFiles`, `AccountFiles`, `WorkspaceFiles`),
  so reserved paths, modes and the refusal of workspace secrets apply unchanged;
- a `secret` entry names one of the activation's own secrets, so a feature hands on only what the
  operator gave it;
- `source` entries are refused: a feature derives its files from its config, and no feature needs
  one.

A violation is an error naming the feature, raised where the activation is bound, before any change.

### Joining the owner's declared files

One function, `declared_files.features.scope_files_table(component, declaration)`, returns the
owner's effective table with each entry's declaring layer: the authored entries, then for each key
no author declared, the feature's, declared by `("feature", <name>)`. Every reader of a component's
declared table goes through it:

- `files_plan` (`declared_files/prepare.py:158`), so the files step, secret registration, records
  and removal follow with no change of their own;
- the describe comparison and the pending-change warnings (`declared_files/inspection.py:88`,
  `:134`), whose callers pass the declaration rather than its `files` field. Missing one would
  report a feature's file as a pending removal forever, so the parameter's type changes and the type
  checker finds each caller.

**Collisions.** An authored entry at the same path wins, as for env. Two features declaring one
path, or two paths that nest, are refused as authored nesting is today (`files_plan`), naming both.

**A feature that cannot be bound.** Setup refuses it before any change, as it does now. Describe and
the warnings treat that component's files as unverifiable, as they do a declaration that does not
resolve, and never as removals.

### Order and lifetime

The files step already runs first in each scope's setup, so the files are in place when the facet
runs, in create and reinit alike.

| Event                        | What happens to the file                                                     |
| ---------------------------- | ---------------------------------------------------------------------------- |
| Secret's value rotated       | Rewritten at the next reinit, then the facet runs again                      |
| Activation dropped           | Removed by the files step, then the facet's retire operation runs without it |
| Facet's operation fails      | Stays: it is declared, and the record says so. The next reinit runs again    |
| Declaration or path conflict | Refused before the facet runs, by the files rules                            |

Two consequences the author contract states:

- A retire operation runs **after** its scope files are gone and must not need them.
- The rule that a failed init undoes what it added does not cover scope files, which core owns.

## Private files

### Contract

`FeatureFacetConfig.files` is `dict[PrivateFileName, TextFileEntry | SecretFileEntry]`. A name is
one path component: a private file has no destination, only a name its facet looks it up by. Entries
merge by key across layers, as `env` does. A `mode` is accepted under the rules a declared file's
has and defaults to `0600`; a `text` entry's mode may not grant group or other access either, since
private means private.

`invocation.private_files` maps each name to an absolute path on the VM. It is separate from
`private_environment`: a tool that reads its file's path from env needs the feature to say so, for
example `request_environment({"TOOL_KEY_FILE": invocation.private_files["key"]})`.

As for private env, the applied record stores the activation's config without `files`, a secret's
value is resolved only by operations that run the facet, and every resolved value is in the log's
redaction set.

### Placement

One directory per activation per run, `/dev/shm/agentworks-<nonce>`, mode `0700`, created and owned
by the user the facet runs as and holding that activation's files. `/dev/shm` is memory-backed on
every supported Debian release, so nothing reaches the disk, and any user can create a directory
there, so an agent's facet needs no elevated step. The nonce is random per run: another user can
neither guess the directory nor create it first, and creation refuses an existing one.

Core writes the files just before the facet's operation and removes the directory after it, on
success, failure and interruption. An activation with no private files makes no request at all. If
removal fails, core warns, naming the directory. If the workstation or the connection is lost
mid-run, the directory survives until the VM restarts, readable only by that user; the guide says
so.

A retire operation receives no private files, as it receives no private env.

A session facet's private files follow the same rule within its launch.

## Tests

- A scope file declared by the test double at each of vm, admin, agent and workspace is on the VM
  before the facet runs; is recorded as declared by the feature; and is removed when the activation
  is dropped, before the retire operation.
- An authored entry at the same path wins. Two features at one path, nesting, a reserved path, a
  foreign secret, a workspace secret, a `source` entry and a session activation are refused before
  any change.
- After create, describe and every composing command report nothing pending; editing the activation
  so the file changes reports it, naming the feature's file.
- Private files are present during the operation with the right mode, are absent afterwards on
  success, failure and interruption, and appear in no record. No request is made when none are
  declared.
