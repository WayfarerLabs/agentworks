# Declarative env

Status: accepted by the operator on 2026-12-20, with Q1 ruled (R10); R1, R6 and R9 amended by the
operator's rulings of 2026-12-21, and R1, R6 and Out of scope by those of 2026-12-24.

## Purpose

An `env` declaration takes effect today at the next shell-open: every site that opens a shell or
launches a session merges the scopes' `env` tables from the configuration as it stands at that
moment. Nothing records what a scope was given, so an edit to a template silently changes every VM,
workspace, agent and session that uses it, and no command can say whether a running scope matches
what is declared.

The files config effort built `files` declaratively: a scope's declared files take effect when the
scope is applied, each scope records what it applied as references, and a change not yet applied is
visible. Its FRD left `env` to follow once files had demonstrated that model, with "an applied set
of references, with secrets still resolved when they are used" (files config R10). This effort moves
`env` onto it.

The heart of it is secrets. An `env` entry may already reference a declared secret
(`TOKEN: {secret: npm-token}`), resolved on the workstation per command and carried to the VM only
inside the request, never resting on the VM (ADR 0013). The applied record keeps that property by
holding references, never values: applying a scope pins which secret each variable takes, and every
launch still fetches the secret's current value.

## Operator and stories

The operator declares VMs, workspaces, the admin, agents and sessions through templates and instance
specs, and uses secrets from their configured sources.

- Edit a template's `env` and see, before applying, which scopes have changes pending and what they
  are, without anything changing in the meantime.
- Apply a scope's `env` change without waiting on work the change does not need.
- Rotate a secret in the vault and have the next session pick up the new value, with no apply.
- Point a variable at a different secret, and have that change wait, visible, until applied.
- See which variables a scope applied, where each came from and whether it is current, without any
  command revealing a secret.
- See that a running session was launched with env its scopes have since changed, and how to pick
  the change up.

## Requirements

### R1. Applied at the declaring scope

The VM, the admin, a workspace, an agent and a session each record the `env` they applied. A scope's
`env` is applied when the scope is: `vm create` and `vm reinit` for the VM and the admin,
`agent create` and `agent reinit` for an agent, `workspace create` and `workspace repair` for a
workspace, and every launch of a session: `session create`, `session start`, `session restart` and
`session reconcile`, and `vm reconcile` when it starts a child session. Between applications, a
change to the declarations changes nothing any operation uses. Templates and instance specs are the
only producers of declared `env`. A future producer, a feature, hands `env` on to its scope; that
`env` is kept in the feature's own record, and the features effort owns it.

### R2. Launches use applied env

Every site that composes env (`vm shell` and `exec`, `agent shell` and `exec`, session launch,
console panes and the console's admin shell, and harness setup) composes from the scopes' applied
records, merged by today's ladder, session over agent or admin over workspace over VM. The ladder,
the managed `AGENTWORKS_*` identity variables and `${agw:NAME}` interpolation behave as today;
interpolation is still rendered per launch, from the authored text.

### R3. References, never secret values

An applied record holds, per variable, the template or instance spec that declared it and its
content: a plaintext entry's authored text, or a secret's name. It never holds a secret's value or
anything derived from one, and it does not pin which configured source supplies a secret. ADR 0013
holds unchanged: no `env` secret rests on the VM, in a log, in a record or on a command line.

### R4. What waits for apply, and what does not

A change to what a scope asks for waits until the scope is applied: a variable added or removed, a
plaintext value changed, a variable moved between plaintext and secret, or a different secret named.
A change to what a reference resolves to takes effect at the next launch with no apply: a secret's
value rotating under the same name, a change to the configured secret sources, or the managed
context that interpolation reads.

### R5. Pending changes are visible

When a scope's declared `env` differs from its applied record, describe and `env show` report the
scope as having unapplied changes, naming each added, changed and removed variable and the command
that applies them, and a command that composes env from that scope warns once. Plaintext changes are
named by variable, and a secret by name, never by value. Reporting pending changes resolves no
secret.

### R6. A running session can be stale

A session records the env it was launched with, as references, per variable and winning scope. A
change to its own declaration since launch is pending, as for any scope (R5). When its ancestors'
applied env has changed since launch, whichever producer it came from, describe reports the running
session as stale. Both name `session restart` as the remedy. Attaching to a session does not change
its env. "Pending" (declared, not applied) and "stale" (applied, not in a running session) stay
distinct terms.

### R7. Inspection

`env show` shows, for a scope or a launch context, what a launch would get from the applied records,
each variable's winning scope and declaring template, and pending changes beside them; the declared
values remain available on request. Secret values stay redacted unless revealed, as today.

### R8. Upgrade changes nothing

Upgrading changes no instance's env and reports nothing as pending that the operator did not change.
A scope with no applied record yet is labelled as such, with the command that records it, until it
is applied.

### R9. Concurrent operations

Applying a scope's `env` follows the native lock hierarchy as the scope's other setup does. Applying
`env` adds no lock entity and changes no command's secret-resolution ordering.

### R10. Applied by the existing verbs only

`env` is applied only by the verbs in R1, with the rest of its scope, as files are. There is no
separate command that applies `env` alone, so an `env` change to a VM, agent or workspace takes that
scope's reinit or repair.

## Out of scope

- Writing authored `env` to the VM's disk, and any change to how `env` delivers secrets.
- A general `agw apply` across kinds.
- Producers of declared `env` other than templates and instance specs, and how a feature hands `env`
  on.

## Rulings

### 2026-11-25 to 2026-11-26 (recorded in the files config FRD)

[Asked during the files config effort about an emitter model, the operator wrote:]

> Properly done, I think the emitter model would change that. Init would basically collect all env
> (files). In my mind, these remain references where they are that (secrets, files). And then the
> operations would simply use the last applied set of env and files.
>
> While I think this is technically pure, it definitely could get confusing.

[And on 2026-11-26:]

> Let's do files in the proper declarative model. They're new so we're not breaking anything. And
> then once that is demonstrated, we port env over.

### 2026-12-20

[Asked whether to file an issue for porting `env` onto the declarative model, the operator chose
"File it" and wrote:]

> And then start work on it immediately.
>
> And I'm guessing you're already on this, but allowing these env vars to reference secrets is the
> real elegant part here. Please make sure you get that right. Consult Fable if you need to.

[The lead's reading: `env` already references secrets; getting it right means the applied record
pins which secret each variable takes while every launch still resolves its current value, so
rotation needs no apply and nothing a record holds can reveal a secret (R3, R4).]

[Asked to accept this FRD, R1 to R9, the operator chose "Accept". Asked whether `env` is applied by
the existing verbs plus a guest-free `agw env apply`, or by the existing verbs only (Q1), the
operator chose "Existing verbs only" (R10).]

[Asked when the upgrade fallback, under which a scope with no applied record composes from its live
declarations, should be removed, the operator chose "0.23.0".]

### 2026-12-21

[Asked whether to amend R1 and R10 so `workspace copy` applies `env`, a copy on the `copied` marker
recording its instance spec's `env` alone, and to note on #1048 the sites where copied workspaces
may already fail, the operator chose "Yes, both". Asked whether a session's own `env` change reads
as pending, with "stale" kept for ancestors' changes under a running session (R6), the operator
chose "Yes". Asked to accept that template-authored plaintext `env` now rests in the state database
and in `vm backup`, with secrets kept as names only (R3), the operator chose "Accept".]

[Asked to OK R1's verb list as "vm create/reinit, agent create/reinit, workspace create/repair,
session launch", the operator chose "Change it" and wrote:]

> It should be session start/restart, right?
>
> And also session reconcile, right?

[The lead's reading: yes to both. R1 now names each verb that launches a session. `vm reconcile`
starts a child session whose stored target is running through the same launch path, so R1 names it
too.]

[Asked whether R1 should also name `vm reconcile`, when it starts a child session, as applying that
session's `env`, the operator chose "OK".]

[Asked whether to reword R9 as "Applying env adds no lock entity and changes no command's
secret-resolution ordering", so the runtime families keep prompting under their sanctioned lock
sets, the operator chose "Reword as proposed". Asked how the `env` design should tell a copied
workspace from a real template named `copied` (#1048), the operator chose "Fold #1048 in". Asked
whether, on Windows, `vm backup` should refuse only for instance-spec or unknown-source plaintext in
`env` records, the operator wrote:]

> We need to simplify here. plaintext env should not be considered sensitive

### 2026-12-23

[Asked whether to file an issue to refuse an empty secret name (`{secret: ""}`) at config load,
rather than at resolve as today, the operator chose "File it" and wrote:]

> And then immediately create the PR

[Filed as #1072. Asked whether to keep Windows `vm backup`'s refusal for instance overlays,
restating its reason as other overlay plaintext such as file text, or to retire it too, the operator
chose "Retire it".]

[Asked the same day about existing copies in the #1048 design, the operator wrote:]

> Honestly, does `workspace copy` even make sense still? There was a time when Agentworks was all
> about workspaces. We've since moved on. Is there an opportunity to simplify here?

### 2026-12-24

[Asked whether to remove `agw workspace copy`, with its removal PR as the first implementation PR
and the no-template design dropped, the operator chose "Remove it". R1 no longer names the command,
and the 2026-12-21 rulings on copied workspaces are superseded. Filed as #1089.]

[Asked whether to amend R1 and Out of scope so a feature may hand `env` on under its own effort, the
operator chose "Amend as proposed" and wrote:]

> I mean, features don't technically exist yet. But they can be mentioned as a future producer.
>
> And really, the ultimate goal is that anything can emit env.

[Asked whether a running session should read as stale when `env` handed on by a feature changes, the
operator chose "Report stale" (R6) and wrote:]

> Yep, please keep this 100% consistent. We need to do everything we can to keep this understandable
> and intuitive.

### 2026-12-27

[Asked in which release the upgrade fallback should be removed, now that 0.22.0 has shipped without
this change and 0.23.0 is the first release that can contain it, the operator chose "0.24.0". It
supersedes the 2026-12-20 choice of 0.23.0.]
