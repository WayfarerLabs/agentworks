# Antigravity CLI architecture

Owner: effort lead `wf-agw-neon`. Requirements: [FRD](frd.md).

## Topology

One opt-in system plugin owns the Antigravity adapter, user installer, and bundled agent/session
templates. Its session facet returns a command and artifact application through the existing harness
contract. Agentworks core continues to own session runtime and lifecycle transactions.

The adapter has three responsibilities: native setup, native conversation binding, and launch
assembly. It uses the existing settings parser, guarded file publication, artifact ownership,
deferral, and capability registration mechanisms. Tool-specific discovery and formats stay with the
adapter. Shared helpers change only for concrete cross-tool mechanics this integration needs.

## Native locations

Antigravity has separate native roles. Do not model them as a single interchangeable config root:

| Role                     | Native location                           |
| ------------------------ | ----------------------------------------- |
| CLI preferences          | `~/.gemini/antigravity-cli/settings.json` |
| User customizations      | `~/.gemini/config/`                       |
| Workspace customizations | `<workspace>/.agents/`                    |
| User MCP                 | `~/.gemini/config/mcp_config.json`        |
| Workspace MCP            | `<workspace>/.agents/mcp_config.json`     |
| User hooks               | `~/.gemini/config/hooks.json`             |

Resolve the actual target user's home through the existing operation context. Do not invent a
native-home override variable. Native aliases, manifests, parent discovery and precedence matter
when establishing whether a registration will actually be visible; verify them instead of treating
file publication as proof of effective discovery.

## Setup and artifacts

The user facet supports generic JSON settings mapping to the CLI preferences role. It snapshots the
workstation source and uses existing merge policies and atomic publication. Removing a mapping
retains its current native values, matching the existing contract. It does not map authentication
files or apply user settings from session launch.

User and workspace facets render native artifacts with owner-aware names. Antigravity rules need
valid native trigger frontmatter. Skills retain complete packages and activation semantics. Agents
use a small documented native metadata projection. MCP translation uses the native JSON `mcpServers`
shape and only supported transports and reference semantics. Unsupported metadata or transports
defer explicitly rather than being silently discarded.

Round 1 corrects the actual-user discovery boundary. Workspace setup runs as admin and cannot
establish every future launch user's personal policy. Before installing recorder support or
replacing runtime, a new native launch checks confirmed ancestor registrations through its selected
user access. Existing native identities and package roots identify the registrations even when
handled ancestor inputs are absent from the session inputs. Bounded metadata inspection diagnoses
CLI-priority skill shadowing, personal manifest exclusions and policy it cannot verify. Diagnostics
use the existing redaction path, preserve native precedence and unrelated files, and do not create
new ownership, artifact carriers or shared context fields. Strict binding validation still precedes
this advisory check.

In the headless native fixture, MCP placeholder strings were literal, while stdio processes
inherited parent environment values. Canonical stdio references forward the variable named by the
environment key: omit those native assignments to inherit them and retain explicit literals. HTTP
header references defer until a supported native mechanism is verified. A signed-in native turn
using the actual production projection confirmed stdio inheritance and literal preservation. No
secret-resolving wrapper is needed.

VM artifacts defer to a supported scope. Session artifacts default to explicit terminal deferrals.
Add a session carrier only when observation proves a supported mechanism and the need earns its
complexity; any workaround follows the existing named opt-in model.

Do not expand the Claude/Codex marketplace reconciler to pretend Antigravity has the same native
layout. Reuse its lower-level settings and publication primitives instead.

## Conversation binding and launch

The integration owns a durable native conversation binding per Agentworks session, scoped to the
actual launch account and native state. It never discovers identity by selecting the latest file or
conversation. Exact identity and actual resumability are separate observations.

The [binding LLD](binding-lld.md) selects invocation-only title callbacks and private per-run
recording. Signed-in TUI observations proved exact content recovery after process loss and parent
callback isolation during real child activity. The recorder preserves an existing native title
command and never writes session overrides into shared preferences. No shared hook is needed.

The shared recorder/probe walker must support search-only ancestors without following symbolic
links. Traversal access and readable owned-directory access are separate needs: preparation and
pruning retain descriptors suitable for permission changes and enumeration. Round 1 corrects the
overly broad directory-read requirement without changing binding format or refusal semantics.

The API-provider protocol fixture observed exact IDs through a session-only title callback and
native SQLite conversation files, while advertised transcript paths did not exist. A callback path
is not itself resumability evidence. Signed-in observations confirmed exact SQLite state and found
that the callback transcript path differed from the CLI's actual transcript path. Probe the exact
database read-only, including WAL state, rather than relying on either transcript path or summaries.

A headless subagent fixture found distinct root/child summary nesting fields, but identical general
trajectory type/source values and empty parent-reference tables. Do not classify a conversation as
primary using those general fields. The signed-in child had the same summary distinction, but a
forced process loss also demonstrated stale summary status/counts. The selected mechanism needs no
summary-based root classifier.

The launch decision obeys all four existing intents. Fresh launches do not replay old startup
content. Resume launches reapply process controls while preserving native conversation history.
Strict resume fails before core replaces a running workload when identity or resumability cannot be
established. Discovery failure is not evidence of absence.

Generated argv uses ordinary shell quoting. `extra_args` values render before quoting. Reserve
arguments that would override managed identity or change execution to another target. Reject
artifact-disabling arguments only when they contradict delivery actually selected for that launch.

## Authentication and defaults

Native sign-in remains an operator action in the target user's CLI. Agentworks neither brokers nor
copies Google credentials. Experiments use an isolated filesystem home and a private fixture
workspace. Model calls use the subscription account and do not enable credit overages.

Omitted model and effort follow upstream preferences. Example templates make their permission
posture explicit. Native Auto/sandbox availability and fallback remain visible upstream behavior;
Agentworks does not silently escalate the posture when a prerequisite is absent.

## Delivery

Use one feature PR, initially draft for SDD review, then a complete implementation handoff on the
same branch. Leave the SDD unlocked at that merge. A small closeout PR records the post-merge
shipped-build validation and locks the completed effort. There is no sibling effort that currently
requires an early artifact merge. The lead owns requirements drafting, architecture, plan,
sequencing and disposition. Delegated developers own bounded implementation in isolated worktrees.
Independent project and complexity reviews precede each handoff; code handoffs add a generic
correctness/security lane. A final PR-level review and live validation remain separate obligations.
