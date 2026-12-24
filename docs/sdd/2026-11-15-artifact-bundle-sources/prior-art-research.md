# Artifact bundle sources: prior art

Research refreshed: 2026-12-24. These findings inform the draft; they do not authenticate
requirements.

## Findings and consequences

- [Agent Plugins 1.0](https://github.com/agentplugins/agent-plugins-spec/blob/main/spec/1.0.0.md) is
  published. It uses `plugin.json`, immediate skill directories and `mcp.json`. Its portable
  component types are skills and MCP, not Agentworks' five types. Use a named import profile rather
  than relabeling the internal bundle model or inventing portable rules/personas.
- The same specification gives stdio servers a package working directory and package-root/data
  variables. Those are runtime semantics, not just acquisition paths. Preserve them or reject the
  unsupported import; a temporary source path cannot become a native server's durable location.
- [Agent Plugins 1.1](https://github.com/agentplugins/agent-plugins-spec/blob/main/spec/1.1.0.md) is
  now published and adds hooks. The November claim that it was a working draft is superseded. This
  effort still excludes hook execution; select the supported skills/MCP profile explicitly.
  Published 1.0 remains available as an earlier version, not a claim of the latest release.
- [Rulesync](https://github.com/dyoshikawa/rulesync) demonstrates a shared authoring model
  translated for multiple agents. Retain our normalized pipeline; directory ingestion does not
  require a Rulesync process or accepting its full schema.

## Repository snapshot, main fb0f3c43 (2026-11-25)

| Existing boundary                                | Evidence                                 | Design consequence                                                               |
| ------------------------------------------------ | ---------------------------------------- | -------------------------------------------------------------------------------- |
| Five explicit maps and named bundle inheritance  | `cli/agentworks/artifacts/bundle.py:35`  | Add source ingestion; preserve map composition and owner identity                |
| Local/Git bounded acquisition                    | `cli/agentworks/package_sources.py:127`  | Reuse the existing source grammar, limits and revision cache                     |
| Git reads committed objects                      | `cli/agentworks/package_sources.py:403`  | Resolve once; no executable checkout is required                                 |
| File capture and canonical normalization         | `cli/agentworks/artifacts/capture.py:63` | Directory discovery feeds the current canonical entry validators                 |
| MCP file source selects one named server         | `cli/agentworks/artifacts/mcp.py:165`    | Discovery needs all-server selection while keeping the same definition validator |
| Local relative source currently uses process cwd | `cli/agentworks/package_sources.py:177`  | Define migration for declaration-relative bases explicitly                       |

Direct owner declarations have merged. Their shared `ArtifactDefinitions` remains explicit maps, and
collection selection belongs only to `ArtifactBundle`. Bundle selections append and deduplicate
across owner inheritance; null clears them independently of direct definitions.

The reader rejects links and unsafe captured member paths, including `.git` members; the Git reader
also rejects submodules in its selected tree. These checks must not be described as validation of
every local selected root and ancestor. A selected workstation submodule is a directory containing a
`.git` marker, not a Git tree entry with mode 160000. Select known type locations, capture each with
that reader, then discover from its captured members. Non-artifact neighbors count toward the
selected directory's limits. Whole-root capture cannot be fixed by filtering afterward. Current
bundle inheritance is already flattened offline before capture, so discovery should use one
effective selector and the existing explicit-map result instead of adding a second inheritance fold.
Definition contents and membership cannot enter offline fingerprints without reading a source.

## Claims not relied on

An external package format is not our wire format. No verified claim is made that every current
harness implements Agent Plugins, that every plugin MCP definition fits the current canonical model,
or that directory scanning alone preserves package execution semantics. A Git manifest does not
avoid enumeration unless it can select directories. Repo acquisition is not authorization to execute
code or read the operator's workstation through remote-authored absolute paths.

## Research questions resolved during implementation design

The December 24 operator ruling requires ordinary plugin MCP behavior. The response below preserves
its package context through existing artifact members and publication rather than adding a native
plugin manager. Declaring-document source bases are projected before inheritance, with a uniform
migration for stored relative values lacking a durable base.

## Refresh findings

The current reader exposes captured files and a directory flag, but generic failures do not
distinguish proven missing optional locations from permission, acquisition or unsafe-path failures.
The new reader boundary must supply that distinction; generic failure cannot mean an empty map.

Declaration locations exist before inheritance, while the current folds discard file bases from the
resolved value. Projecting copied artifact fields at the existing fold boundary preserves raw
registry declarations and avoids a second fold. Stored instance overlays have no recorded write-time
cwd. Packaged manifests may be decoded from temporary extracted files, so a physical decode path
alone cannot establish a durable operator file base.

Current v4 winning-entry captures cannot express every empty or fully shadowed collection or retain
all definition provenance. Preserve the normalized maps and keep additional evidence in the core
capture envelope. The [LLD](source-ingestion-lld.md) records the implementation response.

## December 24 resynchronization

The retained implementation worktree is still at `2ec0c381`, with no source-ingestion code. Its
ordinary `MCPStdioDefinition` already carries command, args and env, so standalone `npx` and `uvx`
registrations do not require a new transport. It does not carry cwd or a durable plugin package.

The external package contract defaults stdio cwd to the plugin root and supplies root/data paths. A
portable-command translation profile must explicitly disclose that it uses ordinary native MCP
launch context instead; it cannot claim to preserve implicit package-runtime semantics. The operator
has not accepted that limitation or a package-runtime expansion yet. See the
[recorded ruling](frd.md#operator-rulings). GitHub authentication prevented a current-main and PR
feedback refresh during this check; these local findings are not claims about December main.

## Current-main compatibility — 2026-12-24

Main `cbf894b7` adds declared files and extends schema constraint handling. Declared files still
pass source strings to the shared reader without a declaring-file base; there is no existing
relative-base implementation to adopt. Artifact bundle, capture, group codec and core capture APIs
are unchanged from the earlier snapshot. Native delivery gained an additional integration, which
remains a consumer of canonical inputs.

The files step reserves its destinations before harness setup. Existing artifact/MCP publication and
workspace exclusions receive those reservations and must keep honoring them. Source ingestion does
not change the files capability's source interpretation or publication authority.

Lifecycle final checks now reload manifests and compare `resources/declaration_inputs.py` evidence.
That evidence currently excludes declaration-file location. Reuse the artifact lexical projection
there so a source whose meaning changes after a declaration moves cannot pass the existing check
solely because its authored string is identical. No source acquisition or new gate is required.

## Ordinary plugin MCP response: December 24

[Agent Plugins 1.1, MCP definitions](https://github.com/agentplugins/agent-plugins-spec/blob/main/spec/1.1.0.md#72-mcp-servers)
requires package-aware stdio command/cwd behavior and root/data context. This makes immutable
package files and separately retained mutable data part of delivery, even for a bare command.
[Codex's portable-plugin parser](https://github.com/openai/codex/blob/main/codex-rs/codex-mcp/src/agent_plugin_config.rs)
implements that distinction directly before mapping to native MCP configuration. The operator's
[recorded ruling](frd.md#operator-rulings) accepts ordinary behavior rather than a reduced cwd
profile.

At main `54ba3adc`, the Agentworks MCP renderer takes no receiving-path context and user/workspace
setup writes its native MCP entries before returned artifact files are published. Therefore package
support needs a shared path/render plan and pre-registration file staging. Existing publication
already supplies guarded file changes, per-change ownership checkpoints, declared-file reservations
and safe retirement. Session staging already precedes launch. A small managed POSIX launcher adapts
cwd/env consistently without introducing subprocess execution during capture or a plugin manager.

Mutable runtime data is not a captured artifact member or an owned immutable file. Keep it separate,
stable across package updates and session restarts, and outside recursive cleanup. These are
delivery mechanics within normal plugin MCP behavior, not another operator profile-selection gate.
