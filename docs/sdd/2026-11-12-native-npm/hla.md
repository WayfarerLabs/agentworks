# Architecture

## Declarations

Admin-template and agent-template expose `npm_enabled` (default true), `npm_packages` (default
empty), and `npm_min_release_age_days` (default seven). Agent declarations preserve the existing
omitted-value inheritance semantics. Registry package names, scopes, versions, tags, and ranges are
supported. File, Git, URL, alias, and option inputs are rejected at the declaration boundary so
package age filtering applies to the registry install path.

## Execution

A shared native npm runner operates through the target user's account-bound `VMAccess` and typed
`Command` requests that invoke the login shell. It installs into a stable directory under that
user's home, without sudo, using npm's native minimum release age and strict engine checks.
Unsupported npm versions fail closed before any package install. Errors use the existing nonfatal
initialization warning convention and never retry without the age filter. The runner consumes byte
streams through the current execution result API and uses the shared initialization log and failure
policy; trust, account, and VM-readiness failures retain their existing fatal boundaries.

Runtime provisioning remains explicit through existing apt or system install mechanisms, as selected
by the operator. npm does not invoke mise or bootstrap its runtime automatically. The npm version
gate enforces feature support; package engines enforce declared runtime requirements. Provisioning
owns npm's own supported Node.js range. Release age uses npm's registry publication timestamps,
including registry-resolved dependencies; Git, file, and tarball dependencies have no registry age
to enforce.

## Ordering and profiles

Both user flows run dotfiles setup, mise setup, npm setup, and then custom user install commands.
The managed profile publishes package paths and custom-command path declarations early, with
custom-command paths retaining their established precedence. Failed custom-command paths leave the
final profile. Shared `Files` operations preserve metadata and refuse unsafe file targets;
source-line repair remains in the established lifecycle. Each profile application removes existing
exact occurrences of its declared directories before prepending them in order, preserving unrelated
PATH entries and empty components. Historical source statements and chained startup files therefore
restore the declared lookup precedence without duplicating managed directories. A new login shell
loads the current managed environment after reinitialization.

Mise becomes optional at VM scope through `mise_enabled`, default true. Disabling it skips its apt
repository, package, admin setup, and agent setup, without uninstalling existing software.
User-level activation retains its current setting.

## Delivery

One feature branch and one complete change include schema, runners, ordering, behavioral coverage,
operator guidance, and live npm fixture evidence. No pnpm/Bun abstraction or new resource kind is
needed.
