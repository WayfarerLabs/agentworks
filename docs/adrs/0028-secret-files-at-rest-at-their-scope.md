# 28. Secret Files at Rest at Their Scope

Date: 2026-12-16 (amended 2026-12-24)

## Status

Accepted. Amends [ADR 0013](0013-cli-side-secret-injection.md): its decision, CLI-side injection
with no VM-side secret storage, holds for `env`, and a declared secret file is the explicit
exception recorded here.

Amended: the applied record of a secret file also holds the name or ID of the provider item the
value was read from, when the secret's backend selected one by a lookup such as a 1Password or Azure
Key Vault tag lookup. A lookup like that can select a different item after a rotation while the
declaration stays the same, so the record shows which one the file on the VM came from. It is the
item's name or ID, not its value or a digest of it, so the decision stands; the description below
includes it.

Amended: the command that copied a workspace is gone, and the description below no longer names it.
The decision stands.

Amended: the operator's explicit declaration of a secret file may be a feature's config field as
well as a `files` entry. A tool can store a credential file's path and read the file again on every
use, as the Azure CLI does with a client certificate, so a feature that signs such a tool in must
keep the file for as long as it is active. The field's documentation says that the secret stays on
the VM and where, and naming a secret in it is the operator's choice to hold that secret at rest. A
feature can keep only a secret its own activation names. The file joins the owner's declared files,
so every bound below holds for it, and the record names the feature as what declared it. Requiring
the operator to declare the same file a second time under `files` was rejected: the path and the
lifetime are facts of the tool that the feature's author knows, and two declarations of one
credential can disagree.

Amended: a feature's private files are a second, narrower exception. An activation's `files` block
is given to one facet operation, and an entry may be a secret: the operator's declaration there puts
that secret on the VM for that operation only. It is outside the Decision below, which is about
files that rest for the life of a scope, and is bounded as follows.

- **In memory, for one operation.** The file is in a new `0700` directory under
  `/run/agentworks/feature-files/<user>`, owned by the user the operation runs as. `/run` is a
  tmpfs, so the file is on no disk filesystem and in no backup, though its pages can reach the VM's
  swap. Agentworks removes the directory when the operation ends, whether it succeeded, failed or
  was interrupted. A failed removal warns with the path.
- **What can outlast the operation.** When the workstation or the connection is lost, the command is
  killed or its terminal closed (SIGTERM, SIGHUP), or the removal fails, the directory stays until
  the VM restarts, readable by that user and root. Deleting an agent removes its own before the
  account goes, and keeps the account when that fails, so no later account with the same uid
  inherits it.
- **No value outside the file.** The value travels as a secret file's does and is redacted from the
  operation log. No record holds the entry at all, its secret's name included.
- **No isolation within the user.** Another process of the same user can read the file while the
  operation runs.

`/dev/shm` and `/run/user/<uid>` need no root step to create, but were rejected: when a user's last
login ends, systemd-logind removes what they hold there, and each Agentworks request is its own
login, so a file could vanish between two requests of the operation that needs it.

## Context

Under ADR 0013, a secret reaches a VM only through `env`: the workstation resolves it at each
shell-open and the value lives only in the processes that receive it
([ADR 0026](0026-environment-travels-inside-the-request.md) says how it travels). Many tools read a
credential from a path instead: a kubeconfig, a cloud service-account key, a certificate. Such
values are often multiline or larger than an environment variable comfortably carries, and the tool
looks nowhere else. Operators wrote those files by hand, through install commands or dotfiles, which
put the secret at rest anyway while bypassing secret resolution, log redaction, inspection and
cleanup.

`files` is a peer of `env` on the VM, admin, agent and workspace declarations, keyed by destination
path, and an entry's content can be a declared secret (`{ secret: <name> }`). Unlike `env`, which a
session composes from the scopes around it, a file is shared filesystem state applied during its own
scope's setup (create, reinit, and a workspace's repair), so that a tool the setup installs or runs
finds it. A secret file therefore rests on the VM between applications.

## Decision

Declaring a secret file, in a `files` entry or in a feature's config field documented to keep one,
is the operator's explicit choice to hold that secret at rest on the VM for the life of its scope,
or of the activation when a feature keeps it. `env` remains the way to deliver a secret that never
rests on the VM. A secret file is bounded as follows.

- **Only at the VM, admin and agent scopes.** A workspace's files hold literal text or a source,
  never a secret: a `secret` entry there is refused when the declaration loads, pointing to `env` or
  an admin or agent file instead.
- **No archive reaches one.** `vm backup` archives only workspaces. A VM file is kept out of every
  workspace by the containment check where it lands, which recognizes each workspace by path and by
  device and inode. An account file is kept out by spelling: homes lie under `/home`, and the
  workspaces root may not (`paths.vm_workspaces`). The claim holds within that check's bounds: a
  workspace that `workspace rehome` places inside a home (issue #1022) and a directory bind-mounted
  elsewhere from beneath another scope's place are not detected.
- **Never beneath a skeleton source.** A VM secret file in `/etc/skel` or `/usr/etc/skel`, which
  every new account copies, is refused when the declaration loads.
- **No value outside the file.** The value is resolved on the workstation with the scope's other
  setup secrets, before the command takes its lock and before setup changes anything on the guest.
  It travels on the guest file program's stdin and is redacted from the operation log. Records,
  inspection output, logs and command lines carry the secret's name, never its value and never a
  digest of it, since a digest of a low-entropy secret is a fingerprint. The applied record holds
  the written file's device, inode and change time instead, and the name or ID of the provider item
  a backend's lookup selected for it, if any.
- **Rotation at re-application.** A secret file takes a changed value when its scope is re-applied,
  not at each shell-open. A value that changed in its source under the same name is not a pending
  declaration change. Nor is a lookup that now selects another provider item: describe shows the
  item the last application read and does not ask the provider what matches now.
- **Removal only of the file Agentworks holds.** When its declaration goes, a secret file is removed
  only while its device, inode and change time still match the record. A file edited or replaced
  since, or seen through an alias, is left in place with a warning naming it.

Adoption applies to every content kind, secrets included. A file Agentworks did not write that
already holds exactly the declared content (for a secret, compared in memory with the resolved
value) is adopted, and is Agentworks' from then on: removing its declaration removes the file. Any
other existing file at a declared path is refused, and nothing is changed.

## Positives

- Tools that read a credential from a path get it through the same declarations, secret sources,
  redaction and cleanup as `env`, rather than through a hand-written file nothing tracks.
- The exception is explicit and visible: a secret rests on the VM only where a declaration names a
  secret file, or a feature's config field that says it keeps one, and inspection shows it by path
  and by what declared it, never by value.
- Backups stay free of secret material, as they were under ADR 0013.

## Negatives

- ADR 0013's first positive does not hold for a secret file. Anyone who later reaches the VM, its
  disk or a platform snapshot of it finds the value for as long as the scope lives.
- There is no per-session isolation: every process running as the file's owner can read it, the cost
  ADR 0013's Alternative A named.
- A rotated value reaches the file only when its scope is re-applied; until then the file holds the
  previous one.
- A secret file whose identity changed (edited or replaced outside Agentworks, or its device number
  changed after a reboot on some filesystems) stays at rest after its declaration is removed, until
  the operator removes it.
- Aliases the containment check does not detect can place a secret file inside a workspace, and an
  archive of that workspace then carries it.
- A package that ships a declared VM secret file's path replaces it during initialization, and dpkg
  keeps the previous file, holding the secret, as `<path>.dpkg-old`. Setup rewrites the declared
  file after installing packages and warns, naming that copy, but leaves it in place, so the secret
  also rests there until the operator removes it.

## Alternatives considered

- **Per-launch delivery of a scope's files to a tmpfs under `/run/agentworks`**, written at each
  shell-open, which keeps ADR 0013's non-persistence. Not chosen: a file applies at the scope that
  declares it, with no deferral, so a tool that setup installs or runs finds it; per-launch delivery
  belongs to session-scope files, which this decision leaves out.
- **Secret files at workspace scope.** Rejected: a workspace is what `vm backup` archives and
  `workspace rehome` moves, and its tree is usually a Git clone. Keeping a secret out of all of
  those needs exclusion machinery that would be fragile, while `env` already serves a workspace's
  secrets.
- **Letting archives carry secret files**, and saying so here. Rejected: an archive leaves the VM
  and outlives the scope, which widens the exception beyond the scope it was declared for.
- **Recording a digest of the secret** to decide removal, as plaintext files do. Rejected: the
  digest would fingerprint the value in the state database. The file's identity says nothing about
  the value and fails safe, leaving the file in place, when it no longer matches.

## Consequences

- ADR 0013's decision is qualified as holding for `env`, by an amendment there.
- The sample configuration's statement that secrets are not persisted on disk holds for `env` and
  points to secret files.
- The `files` applied record stores a secret file's secret name, file identity and any selected
  provider item's name or ID, never its value or a digest of it.
