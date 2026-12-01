# Antigravity CLI integration

Status: Accepted. Owner: operator. Effort lead: `wf-agw-neon`.

## Purpose

Run Google's standalone Antigravity CLI as an Agentworks session workload, with the same declarative
setup, durable recovery, and artifact ownership expectations as the existing native harness
integrations. The operator approved the research plan in Agention thread 1 and authorized shipping
support through the standard development process with up to three feedback/fix cycles per PR. This
FRD makes the acceptance boundary concrete. The operator accepted it and designated this governing
SDD in authenticated Agention thread 3, message 7, on 2026-11-30.

## Requirements

- **R1: Opt-in integration.** Ship an `antigravity` system plugin and harness integration. Enabling
  the plugin makes its resources available; installing or running the CLI still requires a selected
  template or operation. Existing plugins and sessions retain their behavior.
- **R2: Native interactive workload.** Run `agy` in the normal Agentworks session runtime, as the
  selected agent or admin user in its workspace. Core retains transport, tmux, account, workspace,
  and session lifecycle ownership.
- **R3: Durable conversation identity.** A session resumes its own native conversation after
  workload/process loss. Create and force-new start fresh; resume-only refuses before runtime
  replacement when the conversation cannot be resumed. Missing state and unreadable or ambiguous
  state are distinct. Never silently select another session's conversation, including a subagent
  conversation or the latest conversation in a shared workspace.
- **R4: Focused configuration.** Expose model, reasoning effort, native execution mode, native
  sandboxing, explicit permission bypass, custom agent selection, and a fresh initial prompt. Keep
  upstream choice sets open. Expose a fresh native goal only if the CLI supports reliable startup
  dispatch; otherwise report that limitation explicitly rather than simulating native goal behavior.
- **R5: Argument escape hatch.** Provide `extra_args` as argv tokens with existing context
  interpolation and replacement inheritance. Values remain literal shell data. The escape hatch does
  not bypass managed conversation identity or make false artifact-delivery claims.
- **R6: Defaults and examples.** Preserve native model and effort choices when omitted. Permission
  bypass remains explicit. Bundle ordinary, Auto, and permission-bypass examples with the native
  behavior and fallback limitations explained. An unavailable sandbox or Auto mode does not cause
  Agentworks to enable permission bypass.
- **R7: Installation and readiness.** Bundle the official user-scoped CLI installation command and
  an example agent template. Verify the executable on the actual launch target and give actionable
  errors for missing prerequisites. Provisioning never waits for a login or installer prompt.
- **R8: Native setup.** Activated user/workspace facets deliver representable hints, rules, complete
  skills, custom agents, and MCP servers through documented native locations. Add generic mapping to
  the native user settings role. Preserve scope, native activation semantics, existing unrelated
  content, conflict handling, and guarded retirement. Unsupported placements or semantics produce
  explicit deferrals. Session carriers remain explicit opt-ins; no blanket claim of session artifact
  delivery is made. Machine inputs defer to a supported later scope.
- **R9: Authentication.** Support the CLI's normal per-user Google sign-in, including remote SSH
  OAuth, without copying, logging, or rewriting login credentials. Document API-key setup through
  existing settings and environment/secret mechanisms. Session launch does not alter shared login
  state. Validate with the operator's AI Pro account through an isolated test login.
- **R10: Complete delivery.** Ship matching permanent documentation, sample configuration,
  discovery/completion collateral where affected, behavior tests, independent review, and live
  evidence. Complete the repository gates and a PR-level review. After merge, verify that the
  intended shipped build exposes and runs the integration in the operator's selected environment.

## Scope boundaries

Native marketplace management, Antigravity Remote Agents, ACP server operation, account switching,
and a separate headless orchestration API are outside this effort. Native features remain usable
through ordinary tooling or compatible additional arguments. This effort does not add database
schema changes, refactor the existing harness framework, or change the existing integrations'
settings and artifact semantics unless implementing a requirement makes a bounded shared change
necessary.

## Acceptance evidence

1. Resource discovery shows the disabled plugin, and explicit enablement exposes its templates.
2. The bundled installer makes `agy` visible to readiness and session login shells.
3. An authenticated live session accepts an initial prompt, preserves a recognizable conversation
   fact across process loss and resume, and obtains a new identity with force-new.
4. Two sessions sharing a user/workspace and a native subagent do not cross-bind identities.
5. Strict resume with missing, corrupt, or unreadable state refuses without replacing the runtime.
6. Native files contain the requested behavior, correct complete skill members, ownership and modes;
   conflicts preserve unrelated files and retirement removes only unchanged owned effects.
7. Configuration inheritance, quoting, interpolation, and argument restrictions are verified at
   behavior boundaries. Native model/effort/mode strings are not frozen into Agentworks enums.
8. Live coverage reports distinguish the Linux workstation and target backend, authenticated
   observations, unauthenticated checks, and genuine untested paths.
9. The final handoff identifies its exact head, checks, review evidence, live evidence, and
   remaining operator actions. At most three authorized published feedback/fix cycles occur per PR.

## Operator rulings

2026-11-30: The operator accepted this FRD and designated `docs/sdd/2026-11-29-antigravity-cli` as
governing the implementation in authenticated Agention thread 3, message 7. Requirements R1-R10 and
the acceptance evidence above are unchanged from the reviewed draft at `5a005c59d`.
