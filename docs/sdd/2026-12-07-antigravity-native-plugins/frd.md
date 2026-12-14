# Native Antigravity plugin management

Status: Draft. Requirements owner: operator. Effort lead: `wf-agw-neon`.

## Purpose

Extend the existing Antigravity harness integration so Agentworks can declaratively install and
manage native `agy` plugins for administrators and agents. The operator requested this follow-up on
2026-12-07 after confirming that the initial integration excluded native plugin management. Work
starts from current `main`, `442c17a1537dd738a9e6a4ee0390f8436fbf21b0`.

This effort concerns plugins loaded by Antigravity, distinct from the Agentworks system plugin that
provides the harness integration. The earlier Antigravity integration SDD remains the historical
record of its original scope.

## Requirements

- **R1: Explicit user setup.** Extend activated Antigravity user facets with declarative native
  plugin selection for the actual administrator or agent account. Empty selection with no prior
  plugin claims performs no plugin work. Match the existing native-plugin list inheritance
  conventions. Existing session, settings, artifact and MCP behavior continues to work.
- **R2: Native sources.** Support the installed CLI's documented plugin sources: official and
  partner public-catalog selectors, documented credential-free HTTPS GitHub repository URLs and
  local plugin directories. Local paths refer to the selected account's guest filesystem, consistent
  with existing native setup. Native names and choices remain open. Do not expose custom marketplace
  registration unless the native CLI actually provides it. Unsupported or unverifiable requests fail
  explicitly without claiming successful installation.
- **R3: Convergence and ownership.** Observe actual installed identity before claiming success.
  Repeated setup leaves matching installations in place and enables requested owned plugins.
  Matching existing installations may be adopted with a notice. Preserve differing unowned or
  externally modified packages, unrelated plugins and their native configuration. Removing a
  declaration or activation safely retires only the unchanged owned installation. Record confirmed
  mutations individually so retry can recover from provable interrupted results. Where native
  evidence cannot establish an existing installation's origin or equivalence, preserve it and give
  explicit recovery guidance; a name or version alone never authorizes adoption. Native version
  changes alone do not prove a different source association. Selection does not promise tracking
  subsequent changes to a moving source.
- **R4: Honest boundaries.** Native command or observation failures leave setup incomplete with
  actionable, redacted diagnostics. Preserve prior ownership when safe retirement cannot be
  established. Independent setup work continues under existing facet failure handling. Do not add
  implicit workspace, machine or session plugin installation. Account-wide plugin installation must
  not be represented as workspace isolation.
- **R5: Native authentication and configuration.** Provisioning does not wait for login or
  interactive configuration. Public-catalog packages use verified public archive acquisition
  followed by native local installation, not account-authenticated catalog installation. Preserve
  native authentication, configuration and approval for plugin configuration and runtime use, and
  explain any separate steps needed to make an installed plugin usable. Do not copy or inspect
  credentials, resolve secrets into native plugin metadata, or change cloud permissions. Withdrawal
  uses native uninstall, which can remove the owned plugin's own configuration, including its
  configured variables; preserve unrelated configuration and explain this boundary. Execute through
  the actual account's native executable and setup environment. Treat source strings as literal data
  and reject native option injection. Reject credential-bearing repository URL forms before
  declarations can enter persisted state.
- **R6: Complete delivery.** Update permanent guides, sample configuration and affected discovery or
  schema collateral with behavior tests. Verify real native installation, inventory, idempotence,
  enablement, drift preservation, retirement and retry using isolated synthetic plugins, plus
  Agentworks setup integration on the configured test bed. Complete repository gates, independent
  private reviews and PR-level review. Report exact versions, heads, coverage gaps and remaining
  operator actions without substituting synthetic evidence for backend coverage.

## Boundaries

This change does not author or publish third-party plugins, migrate another harness's plugins,
introduce a new package manager, manage remote-agent subscriptions, or expand the session workload
argument escape hatch into a plugin installer. Native plugin credential setup remains native. A
plugin's packaged skills, agents, MCP servers and hooks remain one native unit rather than being
flattened into separate Agentworks artifacts.

## Acceptance evidence

1. Effective Antigravity user configuration exposes plugin selection with the established
   inheritance behavior; ordinary empty activation remains backward compatible.
2. The actual selected account receives the requested plugin and observed native identity. Each
   supported source form has real native evidence or an explicitly reported acceptance gap.
3. Repeating setup is stable; an owned disabled plugin is enabled; a conflicting external plugin is
   preserved and leaves the requested setup incomplete.
4. Withdrawal removes only the confirmed owned plugin. Drift, failed observation and an interrupted
   mutation retain sufficient evidence for safe retry without a false completion checkpoint.
5. Settings and existing artifact/MCP setup still compose, unrelated native content survives, and
   diagnostics expose no secret values.
6. The reviewed feature branch is based on current main, passes required gates, and has a concrete
   handoff distinguishing local native observations from actual backend validation.

## Operator rulings

2026-12-07: The operator directed: "K. Please get up to date on the latest main and build it." This
draft makes the native-plugin follow-up's acceptance boundary explicit; it is not yet recorded as an
accepted governing SDD.
