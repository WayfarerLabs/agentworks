# 30. Operations Compose Env from Applied Records

Date: 2026-12-24

## Status

Accepted. Builds on [ADR 0013](0013-cli-side-secret-injection.md), whose decision is unchanged: the
workstation resolves an `env` secret for each command and the value never rests on the VM.

## Context

A VM, its admin, a workspace, an agent and a session each declare `env` in templates and instance
specs. When every shell and session merged those declarations as they stood at that moment, an edit
to one template changed the next launch on every VM, workspace and agent using it, at once and
without a trace. Nothing could say what a scope had been given, or whether a running session still
matched it.

Declared files already worked differently. A scope's files change only when the scope is applied,
and the scope records what it applied.

## Decision

Each scope records the `env` it applied, and every operation that needs an environment composes it
from those records.

- **The scope's existing verbs apply it.** `vm create` and `vm reinit` apply the VM's and the
  admin's, `agent create` and `agent reinit` an agent's, `workspace create` and `workspace repair` a
  workspace's, and every launch of a session its own. No command applies `env` alone.
- **The record is authority, not only evidence.** Other applied records say what an operation did.
  This one is also the input to the next shell, session or harness setup. A record that cannot be
  read therefore stops the launch rather than being skipped, and applying the scope replaces it.
- **A record holds references.** For each variable it holds the layer that declared it and either
  the plaintext as written or a secret's name. It never holds a secret's value, a digest of one or
  the source that supplied it.
- **What a feature emits is applied state already.** It stays in its owner's feature setup record
  ([ADR 0029](0029-features-one-kind-with-facets.md)), and one reader takes both records, so every
  launch composes the two together. It is not a declaration, so it is never pending. It counts for a
  running session being stale, whose record holds the emitted values its launch took.
- **Secrets still resolve at each launch.** A value rotated under the same name reaches the next
  launch with nothing to apply. Naming a different secret is a change to the declaration, and waits
  for the scope to be applied.
- **Plaintext rests in the state database and in `vm backup`.** Plaintext `env` is not sensitive. A
  sensitive value belongs in a secret.

A change that is declared but not applied is **pending**. A running session launched before an
ancestor applied a change is **stale**. Describe reports the two separately, and a command that
composes a scope with pending changes warns.

## Consequences

- Editing a template changes nothing until each scope using it is applied, one at a time and when
  the operator chooses. A VM, agent or workspace takes its `env` change with the rest of its reinit
  or repair.
- A launch can use a secret, or a workspace template's `env`, that has since left the config. The
  resource registry lists what is declared, so `agw env show` is where to see what a launch gets.
- A scope last applied by a release without these records has none. Until 0.24.0 it composes from
  its current declarations. From then on it must be applied first.
