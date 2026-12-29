# Feature files low-level design

How a feature is given files for its own run (FRD R4) and how it keeps files at its scope (R13).
Paths are under `cli/agentworks/` at `54ba3adcd`. ADR 0028 governs secret files. Its decision rests
on the operator explicitly declaring a secret file, so it is amended twice: a feature's documented
config field may be that declaration (scope files), and a private file may hold a secret in the VM's
memory-backed `/run` for one facet operation. ADR 0013 gains the matching reference.

## Files kept at the scope

### Contract

```python
class Feature(Capability):
    def scope_files(self) -> Mapping[str, FileEntry]:
        """Files this activation keeps at its owner's scope, derived from its config alone."""
        return {}
```

Keys and entries are those of the owner's own `files` block (`declared_files/entry.py`): absolute
paths at the VM and home-relative for the admin and agents. The method reads only the activation's
config, so it answers before any lock, secret or connection, and the same config always gives the
same files. Core enforces this for the private `env` and `files`, which no record holds: it calls
the method on a feature bound to the config without them, so a comparison with the recorded config
sees every input, and a change confined to them cannot change the files. Only the `vm` and `user`
facets may keep files. A session has no `files` block. A workspace has one, but no operation runs
its features again: `agw workspace repair` would write a changed file without running the facet, or
remove a dropped one while the emission that points at it lives on. An activation of either facet
whose feature returns files is refused where it is bound.

Core checks what the method returns, since the feature may be a plugin's:

- the table validates as the owner's own table type (`VMFiles` or `AccountFiles`), so reserved paths
  and modes apply unchanged;
- a `secret` entry names a secret the config without its private inputs references, so a feature
  hands on only what the operator gave it to keep, and a private input's secret is never at rest
  (R4).

A violation, or any exception the method raises, is an error naming the feature and quoting no
config value, raised where the activation is bound, before any change.

A refusal by the files step or for nesting names the feature that keeps the file, with a remedy the
operator has: move what is at the path, or remove the activation.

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

**Inspection.** Describe's listing of a scope's files gains each entry's declaring layer, which the
record already holds. It names the feature here, and the template for an authored file.

**A feature that cannot be bound.** Setup refuses it before any change, as it does now. Describe and
the warnings treat that component's files as unverifiable, as they do a declaration that does not
resolve, and never as removals. Describe adds a `feature-unavailable` issue naming the feature and
its declaration slot, since the declaration itself resolved and nothing else says why.

### Order and lifetime

The files step already runs first in VM and agent setup, so the files are in place when the facet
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

**Emission after a failure.** A failed feature normally keeps what it last emitted. For a feature
that keeps scope files that is wrong once its config has changed: the files step replaces its files
before the facet runs, so the old emission may describe an identity or a path that is gone. An
operation can also stop between the two. So a reinit decides it before the files step, under its
held lock and before its first change (`owner_setup.lifecycle.withdraw_outdated_emissions`). A
recorded feature's emission is cleared and its record marked incomplete when its activation was
dropped, or when it returns any scope files, now or for its recorded config, and its config differs
from the recorded one. Only success restores it. With an unchanged config, a rotated secret
included, the emission is kept as usual. A refusal by the files step itself, which changes nothing,
also leaves the emission withdrawn until the next successful reinit: the record claims less than is
true, never more.

Routing leaves out a withdrawn hint that the stored capture still holds (`emission-lld.md`,
**Joining the owner's inputs**). Withdrawal changes no file on the VM, so a copy that an active
integration placed stays until a reinit of the feature's owner reaches its integrations. Where
another owner's integration placed it, as an agent's does with a hint its VM's integration deferred,
that owner's reinit then removes it.

## Private files

### Contract

`FeatureFacetConfig.files` is `dict[PrivateFileName, TextFileEntry | SecretFileEntry]`. A name is
one path component: a private file has no destination, only a name its facet looks it up by. Entries
merge by key across layers, as `env` does. A `mode` is accepted under the rules a declared file's
has and defaults to `0600`; the directory that holds the file is what keeps it private.

`invocation.private_files` maps each name to an absolute path on the VM. It is separate from
`private_environment`: a tool that reads its file's path from env needs the feature to say so, for
example `request_environment({"TOOL_KEY_FILE": invocation.private_files["key"]})`.

As for private env, the applied record stores the activation's config without `files`, a secret's
value is resolved only by operations that run the facet, and every resolved value is in the log's
redaction set. A secret read from bytes that are not valid UTF-8 gives those bytes, as in a declared
file. A `text` that cannot be encoded is refused when its config is validated.

### Placement

One directory per activation per run: `/run/agentworks/feature-files/<user>/<nonce>`, mode `0700`,
owned by the user the facet runs as. The admin's access creates `<user>`'s directory, as it creates
that user's tmux socket directory in the same root-owned tree (`sessions/tmux.py:44`,
`agents/initializer.py:313`); the user then creates the rest. `/run` is a tmpfs, so the files are
not written to a filesystem on disk, though its pages can reach the VM's swap file.

`/dev/shm` and `/run/user/<uid>` need no elevated step but do not work: when a user's last login
ends, `systemd-logind` removes what they hold there, and Agentworks' requests are separate logins,
so a facet's files could vanish between two of its own requests.

Deleting an agent removes `/run/agentworks/feature-files/<user>` once its processes have stopped and
before the account goes, and a create that rolls back does the same. A later agent given the freed
uid would otherwise own whatever an interrupted run left there. So a removal that fails stops the
deletion: the account and its row stay, and deleting the agent again retries it.

Core writes the files just before the facet's operation and removes the whole directory after it
with one `rm -rf` of that exact path, on success, failure and interruption. An activation with no
private files makes no request at all. If removal fails, core warns, naming the directory. If the
workstation or the connection is lost mid-run, or the command is killed or its terminal closed
(SIGTERM, SIGHUP, which core does not handle), the directory survives until the VM restarts or the
agent is deleted, readable only by that user; the guide says so.

The user creates the run's directory in a request of its own, inside the block that removes it, and
each write then refuses a missing parent. The guest file program waits up to 30 seconds for the
VM-wide file lock after it has read its input, and `rm` takes no lock, so an interrupted write can
run after the removal. Were a write to create its parents, it would bring the directory back with
the secret in it. An interrupted directory request can at most leave an empty directory.

A retire operation receives no private files, as it receives no private env.

A session facet's private files follow the same rule within its launch.

## Tests

- A scope file declared by the test double at each of vm, admin and agent is on the VM before the
  facet runs; is recorded as declared by the feature; and is removed when the activation is dropped,
  before the retire operation.
- An authored entry at the same path wins. Two features at one path, nesting, a reserved path, a
  foreign secret, and a workspace or session activation are refused before any change.
- A failed attempt drops the previous emission when the config changed, and keeps it when it did
  not.
- After create, describe and every composing command report nothing pending; editing the activation
  so the file changes reports it, naming the feature's file.
- Deleting an agent, and rolling a create back, leaves nothing under `feature-files`. A removal that
  fails keeps the account.
- Private files are present during the operation with the right mode, are absent afterwards on
  success, failure and interruption, and appear in no record. No request is made when none are
  declared.
