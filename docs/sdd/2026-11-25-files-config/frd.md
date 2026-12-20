# Files config

Status: accepted by the operator on 2026-11-28. R1 to R5 and R8 to R11 follow the operator's rulings
of 2026-11-25 to 2026-12-03.

## Purpose

A secret reaches a VM today only as an environment variable, through an `env` entry such as
`TOKEN: {secret: npm-token}`. Many tools want a file instead: a kubeconfig, a cloud service-account
key, a certificate, a settings file. Values like these are often multiline or larger than an
environment variable can carry, and the tool reads them from a path. Operators write such files by
hand today, which bypasses secret resolution, redaction, inspection and cleanup.

Agentworks should place declared files on a VM: named in the same declarations as environment
variables, with plaintext or secret content, owned by a scope, and inspectable without revealing
what they hold. Files are new, so they are built declaratively from the start: a scope's declared
files take effect when the scope is applied, and a change not yet applied is visible. Once files
have demonstrated that model, `env` moves onto it in a follow-up.

## Operator and stories

The operator declares VMs, workspaces, the admin and agents through templates and instance specs,
and uses secrets from their configured sources.

- Give every agent on a VM a CA certificate under `/usr/local/share/ca-certificates`.
- Give one agent a kubeconfig at `~/.kube/config` whose content is a secret.
- Give a workspace a shared, non-secret tool config at its root.
- Change a secret in the vault, re-apply the owning scope, and have the file follow.
- Remove a file from a template, re-apply, and have the file gone.
- Edit a template's files and see, before applying, which scopes have changes pending and what they
  are.
- See which files a scope declares, where they go, and whether they are current, without seeing
  their content.

## Requirements

### R1. A `files` block, a peer of `env`

The declarations that carry `env` for the VM, a workspace, the admin and an agent (templates and
instance specs) also carry `files`. Each entry names a destination path and its content, which is a
plaintext value, a declared secret, or a `source` in the forms agent artifacts already accept (a
workstation file or a Git reference). A workspace's entries are plaintext or `source` only: a secret
entry at workspace scope is refused when the declaration loads. Sessions carry no `files` in this
effort.

### R2. Applied immediately at the declaring scope, with no deferral

A file belongs to the scope that declares it and is applied as that scope's identity during the
scope's own setup: create, reinit, and the scope's repair. Files have no deferral: a file is never
routed to a later scope. The setup applies its files as soon as the scope's place exists, before the
rest of that setup, so a tool the setup installs or runs, and everything after it, finds them.

Unlike `env`, which a session composes from the scopes around it, files do not merge across scopes,
because a file is shared filesystem state rather than one process's view. Within a scope, templates
and the instance spec merge entries by key, as `env` and agent artifacts do.

### R3. Each scope has its own place

- **VM:** absolute paths, but none inside a user's home or a workspace root, which belong to those
  scopes. Written as root, so that system paths are reachable.
- **Workspace:** paths relative to the workspace root, shared with the workspace's group. A file
  lands where it is declared, inside a Git clone or not; Agentworks does not exclude it from Git,
  but warns, naming the path, when it writes one where the workspace's clone does not ignore it.
- **Admin and agent:** paths relative to that account's home, private to it. These are two scopes;
  they share only the shape of their place, as they share the harness `user` facet.

A path that leaves its scope's place is refused when the declaration loads. It is checked again
where it lands: a workspace or account path must resolve, with links followed, strictly beneath that
scope's root on the VM, as a harness tool home must beneath its account's home, and a VM path must
not resolve into a home or a workspace root. The check follows symbolic links and recognizes a root
bind-mounted elsewhere; it does not detect a directory beneath a root bind-mounted elsewhere. A path
that fails is refused, naming the path and the scope, and nothing is written. Because each scope has
its own place, two scopes cannot declare the same file, except where the VM aliases one scope's
place into another's: a directory bind-mounted elsewhere, or a workspace placed inside another.
There, R4 still refuses a file whose content differs from the declaration.

### R4. Agentworks changes only what it wrote

Agentworks replaces or removes only a file it recorded writing. A file Agentworks did not write that
already holds exactly the declared content is adopted and recorded; any other existing file at a
declared path is refused, naming the path and the scope, and nothing is changed. Nothing is written
or removed through a symbolic link.

### R5. Secret files are an explicit choice to hold a secret at rest

A secret file, at the VM, admin or agent scope, holds its value on the VM's disk for the life of its
scope, with the scope's private mode. Declaring one is that choice; `env` remains the way to deliver
a secret that never rests on the VM. A secret file's value changes when its scope is re-applied, not
at each shell-open. Its value never appears in logs, records, inspection output or a command line. A
secret a scope needs is checked as resolvable before the scope changes anything, as `env` secrets
are.

### R6. Lifecycle

Re-applying a scope writes what changed and removes the files of entries no longer declared.
Deleting the scope removes its files with it (the home, the workspace, or the VM). Inspection
reports a scope whose files are not current, by path, never by value.

### R7. Inspection

The operator can list a scope's declared files with each destination, content kind (plaintext,
secret or source), mode and status, without any command revealing content.

### R8. Declarative application

Applying a scope collects its file contributions into the scope's applied set and makes the VM match
it. Each entry records its owner (the template or instance spec that declared it), its destination
and mode, and a reference to its content: a plaintext value's digest, a secret's name, or a source
reference, never a secret's value. Between applications, a change to the declarations changes
nothing on the VM. Templates and instance specs are the only producers in this effort.

### R9. Pending changes are visible

When a scope's declared files differ from its applied set, inspection reports the scope as having
unapplied changes, naming each added, changed and removed path and the command that applies them,
and a command that runs against that scope warns once. A secret whose value changed in its source,
under the same name, is not a declaration change; applying the scope picks the new value up.

### R10. A model `env` can follow

The applied set, its comparison with the declarations, and its warnings are not specific to files,
so that `env` can later move onto the same model: an applied set of references, with secrets still
resolved when they are used.

### R11. Concurrent operations

Applying a scope's files is part of that scope's setup, so it follows the native lock hierarchy as
the setup does. An operation that changes the same scope refuses, or is refused, at once, naming its
holder. Operations on unrelated scopes of the VM proceed together. No lock is held while a secret
source prompts.

## Out of scope

- Files at session scope, and per-launch delivery to tmpfs.
- Moving `env` onto the declarative model, which follows once files have demonstrated it, and any
  producer other than templates and instance specs.
- Directories, archives, and syncing files back from the VM.
- Changing how `env` delivers secrets.

## Rulings

### 2026-11-25

[The operator raised the need:]

> I'd really like a way to mount a secret in the filesystem as an alternative to the existing env
> var path.
>
> Do you think we have a good way to do that? Obviously we can just write files but that seems
> inelegant.

[Offered a file delivery form of the existing `env` entry, written by the guest launcher to a tmpfs
file under the per-agent `/run/agentworks/...` area, the operator answered:]

> So first, I'd favor a new 'files' config as a peer to 'env'. Like env, there's a need to map both
> secret and non-secret files. This seems a better fit.
>
> And then I'm ok with the /run/agentworks/... placement you propose.

[After an assessment of session cgroups, the operator directed the SDD and set out the scope model:]

> That all makes sense. Let's start the files SDD. The only question I have is where the files go?
> Do we want to be able to mount them in any location accessible to the user? And do we have the
> same scope rollup for files like we do for env? Since these aren't injected, my thinking is that
> they apply immediately at the specified scope (VM/workspace as admin, user/session as user). And
> maybe we limit where workspace and user files can go? And maybe we just disallow them for
> sessions?
>
> And fwiw, my original thinking was that env and files could be "emitted" by other stuff, much like
> agent artifacts. In that model, env and files would just be an emitter. If there's an elegant play
> here, lmk.

[The lead's reading: applying files at their scope replaces per-launch delivery, so the
`/run/agentworks` tmpfs placement, which served per-launch session files, does not apply. VM files
are written as root through the admin's access, since system paths need it. R4 is the lead's
addition.]

[Asked whether to seed the containment follow-up split into two phases, the operator chose:]

> Not yet

[Asked whether to allow secret files at rest at their scope, as an opt-in with ADR 0013 amended and
rotation on re-apply, the operator chose:]

> Yes, at rest at scope

[Asked whether to accept the scope and path table as the FRD's starting shape (VM paths absolute but
outside homes and workspaces; workspace and user paths relative; no session files), the operator
chose:]

> Accept

[Asked whether to design files as owner-attributed contributions with templates as the only producer
in this effort, the operator asked:]

> How much bigger is the full emitter model?

[The lead sized the full model at roughly two to three times this effort, almost all of it in moving
`env` and its producers onto the model, and asked again. The operator answered:]

> Yeah, so I think the tough thing here is that the emitter model should move how changes land.
>
> Today, a change to an env declaration takes effect on the next operation.
>
> Properly done, I think the emitter model would change that. Init would basically collect all env
> (files). In my mind, these remain references where they are that (secrets, files). And then the
> operations would simply use the last applied set of env and files.
>
> While I think this is technically pure, it definitely could get confusing.
>
> This also really starts to raise questions about a move to being even more declarative with
> commands and warnings about unapplied changes.
>
> Thoughts?

### 2026-11-26

[Offered files landing on apply with env kept live and the declarative question left to its own
effort, seeding that effort first, or folding env into this one, the operator chose "Do the
declarative move first" and wrote:]

> Let's do files in the proper declarative model. They're new so we're not breaking anything. And
> then once that is demonstrated, we port env over.
>
> Does that make sense? Please push back if it doesn't.

[Asked how changes should be applied and whether to accept the FRD, the operator wrote first:]

> Further thoughts before answering questions.
>
> So I got to thinking about this, and I think we're overcomplicating this. The concept here is
> deferral, which we introduced explicitly in the harness facets topic, which is where you can't
> apply something at the scope that it's defined. Environment variables are inherently deferred,
> right? That's just the way they work. They're always deferred to the session, which is why you
> have this notion of, like, what are you getting from the higher scopes? I could be wrong, but I
> don't think files should have any notion of deferral, which means they're always applied in the
> scope that they're defined in. I think the only question is, are they applied immediately, or are
> they, you know, are they applied at the end of the re-init or create or whatever? And I think the
> honest answer is just to apply them immediately. That way they're there, they're available. If
> they're installed for a tool, things that use that tool, the tool works, et cetera. So I think
> this is probably simpler than we're making it and is inherently different than environment. But
> think through that and let me know.

[The lead's reading: in the harness-facets vocabulary, deferral belongs to facets, and what a
session gets from the scopes around it is `env` layering. Files are applied by core, not by a facet,
so they have neither: R2 applies them at their own scope, early in its setup. The question of how
changes are applied was withdrawn with the effort parked, and returns in the HLA.]

[Asked at the terminal whether the lock hierarchy and the files feature were both the lead's work,
the operator wrote:]

> Assuming so, it feels to me that waiting on the file feature until the lock is settled is the
> right move. That said, I think once the lock is settled, the file feature naturally follows, yeah?

### 2026-11-28

[With the lock hierarchy merged for 0.20.0 (#949, #972, #973), the operator directed:]

> Please update the files work based on where the lock stuff landed.

[The lead's reading: R11 is the lock hierarchy's consequence for files, and R3's landing check
reuses the confinement harness tool homes already have.]

[Asked whether files apply through the existing verbs (create, `vm reinit`, `workspace repair`,
`agent reinit`) with pending-change warnings, or through a dedicated `agw apply`, the operator
picked the existing verbs and wrote:]

> Yeah, apply is super interesting but I'd want it to apply to everything. It's a much bigger
> effort.

[Asked whether to accept this FRD, R1 to R11, as revised, the operator accepted it and wrote:]

<!-- cspell:ignore terminolog -->

> My only thing is that core operations should still embrace our terminolog. I could be wrong but I
> don't think it would incorrect to say that the new files operator would be a "multi-facet core
> operator", right?
>
> Again, check my work, though.

[The lead's reading, sent to the operator: a facet is a scoped part of a capability
(`docs/guides/harness-facets.md`, `capabilities/base.py`), and files is a core operation like `env`,
not a capability, so the design calls it a core operation applied at the VM, admin, agent and
workspace scopes, and R3 notes where it parallels the `user` facet.]

[Asked whether to use "a core operation applied at the VM, admin, agent and workspace scopes" for
files rather than "multi-facet core operation", the operator chose:]

> Core operation at scopes (recommended)

[A proportionality review found two requirements driving disproportionate machinery: R4's refusal of
every unrecorded file, which needs a claim protocol so a crash between writing and recording cannot
strand a scope, and R11's last sentence, which needs a digest of every loaded config and manifest
file compared under the lock. Asked whether to relax R4 so an existing file that already matches its
declaration is adopted and only a differing file is refused, the operator chose:]

> Relax (recommended)

[Asked whether to drop R11's last sentence ("If a scope's declarations, applied set or secret
bindings change while the operation prompts, the operation refuses rather than apply what it read
before."), so that an edit made during a prompt shows as pending afterwards, the operator chose:]

> Drop it (recommended)

[Asked whether VM-scope secret files are root-only (`0600`), so that a secret every agent needs is
declared per agent, or readable by a group the agents share, the operator chose:]

> Root-only (recommended)

[Asked whether to keep excluding secret files from `vm backup` and `workspace copy` archives, or to
let archives carry them and say so in the ADR, the operator chose:]

> Keep excluding (recommended)

### 2026-11-30

[Asked whether to amend R3 to state that a bind mount of a directory beneath another scope's root is
not detected (links and whole-root binds are), or to require detection, the operator chose:]

> State the bound (recommended)

[Asked whether to drop secret files at workspace scope, keeping workspace files plaintext or source
only and secrets at the VM, admin and agent scopes, or to keep workspace secrets, the operator
wrote:]

> So I'd like to understand more why secret files have problems that normal files do not.
>
> Clearly there's a security issue here. That said, if the user decides that some secret file is
> best scoped at the workspace level, who are we to prevent that. Workspaces are indeed (weak)
> isolation boundaries in terms of other stuff (including files).

[The lead explained that the extra cost came from two promises only secrets carried, never copied
out in an archive and never a tracked Git change, which a workspace alone has exits for. Asked
whether to keep workspace secrets and let them travel with the workspace, to drop them, or to keep
both guarantees, the operator chose "Drop workspace secrets" and wrote:]

> Yeah, so I want to make sure that we're not overcomplicating this. I get that, you know, since we
> back up workspaces and rehome them and all that, keeping secret files out of there just makes
> sense. But outside of that scope, I hope we're not doing any crazy logic to exclude them from Git
> or anything like that. I think that all just sounds very fragile to me. I would much rather just,
> like, place the files as the user operator dictates, and if that means that they end up in some
> Git repo and home directory or whatever, like, so be it, right?
>
> KISS

[The lead's reading: a secret entry at workspace scope is refused at load; files get no Git
handling, so the workspace exclude entry and the story's "kept out of `git status`" go; no archive
reaches a VM, admin or agent secret, since `vm backup` and `workspace copy` take only workspaces.]

### 2026-12-03

[Asked whether to drop the Git exclude entry for plain workspace files too, so that files land as
declared and may show in `git status`, the operator chose "Drop it (my reading)" and wrote:]

> Honestly, I feel like we should just warn if we detect we're dropping files into a repo where they
> won't be ignored. That is, provided that isn't much complexity.

[Asked whether to amend R3's last sentence to state its limit, as "Because each scope has its own
place, two scopes cannot declare the same file, except where the VM aliases one scope's place into
another's: a directory bind-mounted elsewhere, or a workspace placed inside another. There, R4 still
refuses a file whose content differs from the declaration.", the operator chose:]

> Use that wording (recommended)

[The lead's reading, sent to the operator: the warning covers the files the workspace step writes in
a run, checked against the workspace's clone, and names each path; it is best-effort, so a missing
clone or a failed Git query means no warning, never a refusal.]

### 2026-12-16

[At the lead's terminal, after the design merged, the operator wrote:]

<!-- cspell:ignore mssing -->

> Also, on the files stuff, any time we're mssing info/assuming about permissions, there should be a
> clear warning. And the cli should take args to force permissions, which would be the suggested
> path in those warnings.

[The lead's reading, sent to the operator: the step warns in each situation where it assumes a
file's or a directory's permissions, naming the paths, and each warning's suggested remedy names the
way to force permissions; that way, and whether it is a per-entry field, a command flag or a
confirmation flag, awaits the operator's answer.]

[Asked how permissions should be forced and which situations should warn, the operator wrote in the
inbox:]

> So I think I may have overcomplicated things here. If you feel that we were already good with
> perms, I'm good.

[The lead's reading, sent to the operator: fixed modes alone could not declare an executable script,
and adopting an existing executable silently dropped its execute bit, so each entry may declare an
optional `mode`, set in its template or through an instance spec; owners stay fixed by scope, and a
secret's mode grants no group or other access. The step warns only when it changes an existing
file's mode or owner, or drops an executable source's execute bit where no `mode` is declared, and
each warning points at `mode`.]

[Shown that reading, the operator replied in the inbox:]

> Love it! Make it happen!
