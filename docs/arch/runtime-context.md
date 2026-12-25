# Runtime context and string interpolation

Agentworks substitutes explicit resource context in plaintext env values and workload commands using
`${agw:NAME}`. It does not read arbitrary shell variables or build references between env entries.
Secret reference names and secret contents are literal data.

## Supported fields

Interpolation is an opt-in contract declared on configuration model fields. Run
`agw resource explain KIND` or `agw resource explain harness-integration/NAME` to identify
interpolated values and list elements; generated samples carry the same fact.
`agw guide show concept-templating` introduces the syntax and normal inspection path.

Supported families include winning plaintext env values, selected Shell command source, Shell
required-command operands, native extra arguments, Codex writable directories, installer
commands/completion checks/PATH contributions and target-user dotfiles destinations/install
commands. Ordinary model construction keeps authored text intact. Each consuming invocation selects
its applicable values and supplies context before rendering them.

## Context values

| Name             | Meaning                            | Availability                         |
| ---------------- | ---------------------------------- | ------------------------------------ |
| `user_name`      | The consuming Linux username       | Every supported invocation           |
| `user_home_dir`  | That user's managed home directory | Every supported invocation           |
| `vm_name`        | The VM resource name               | Every supported invocation           |
| `agent_name`     | The agent resource name            | Agent execution and setup            |
| `workspace_name` | The workspace resource name        | Workspace-rooted execution and setup |
| `workspace_dir`  | The workspace root directory       | Same as `workspace_name`             |
| `session_name`   | The session resource name          | Session workload execution           |

The consuming identity determines the value, regardless of which template scope declares the
expression. Agent resource names and Linux usernames are different identifiers. Managed homes use
`/home/<Linux username>`, through the same rule used during initialization. Workstation `HOME` is
not consulted.

```yaml
env:
  TOOL_CONFIG_DIR: "${agw:user_home_dir}/.config/tool"
  PROJECT_DIR: "${agw:workspace_dir}"
```

An agent running as `agt-reviewer` receives `/home/agt-reviewer/.config/tool`; an admin shell
receives the admin user's home path. `PROJECT_DIR` requires workspace context. A winning reference
to an unavailable name fails rather than inventing a workspace, agent, or session.

## Syntax and literal text

A reference is `${agw:NAME}`, with an ASCII identifier as the name. Unknown names, missing context,
and malformed references within the reserved namespace fail with the owning field identified.
Whitespace inside a reference is not normalized.

Use `$${agw:user_name}` in a plaintext template to obtain literal `${agw:user_name}`. Escaping
applies only to the reserved namespace. In command source, this suppresses Agentworks expansion; the
resulting text still follows shell quoting rules. Ordinary `$HOME`, `${HOME}`, `${PATH:-default}`,
`$$`, Go-template text, and unrelated braces are unchanged by the default renderer unless a dollar
sign immediately precedes a reserved reference: `$$${agw:user_name}` becomes `$${agw:user_name}`
because the last two dollar signs start the namespace escape.

Rendering takes one pass. Namespace-looking text in a replacement value is not interpreted again.
There are no expressions, filters, ambient lookups, or references between env entries.

Shell's `command` and `resume_command`, and winning session-scope plaintext env values, temporarily
also accept `{{session_name}}` and `{{workspace_name}}`. They mean `${agw:session_name}` and
`${agw:workspace_name}` respectively. Only these two exact aliases are recognized; other brace text
remains literal. Both syntaxes render in one pass, so inserted values containing either syntax are
not scanned again. A dollar before an old token remains a literal dollar followed by its
replacement.

These aliases remain supported through CLI 0.20.x and 0.21.x, with deliberate removal planned for
0.22.0 in [issue #878](https://github.com/WayfarerLabs/agentworks/issues/878). Affected operations
warn once per CLI request; `--no-deprecations` suppresses that notice. `agw doctor` reports affected
effective session templates and stored session overrides even when ambient warnings are suppressed.
Session env compatibility applies to every integration; other env scopes and native integration
arguments use only the namespaced syntax. Secrets and losing or identity-discarded entries bypass
the alias renderer. See the [compatibility and deprecation pattern](deprecations.md).

## Scope, lifecycle, and inspection

Template inheritance and stored instance overlays produce each scope's effective declarations. Merge
the applicable scopes before rendering their winning plaintext entries:

```text
VM < workspace < agent or admin < session
```

Later scopes win on a matching key. Agent and admin are alternatives selected by the consuming Linux
user. Applicable managed identity variables win before rendering or secret collection. Discarded
entries are neither rendered nor resolved.

| Invocation                   | Context                                                             |
| ---------------------------- | ------------------------------------------------------------------- |
| VM shell/exec                | VM admin; optional selected workspace                               |
| Agent shell/exec             | Agent's Linux user and resource name; optional authorized workspace |
| Session create/start/restart | Selected admin or agent; workspace and session                      |
| Console extra shell          | Selected admin or agent and workspace; no session                   |
| VM/admin setup               | VM admin; no workspace, agent, or session                           |
| Agent setup                  | Agent's Linux user and resource name                                |
| Workspace setup              | VM admin and workspace                                              |

Existing processes keep their initial environment. A new invocation recomputes values. Invalid env
references are checked before workload secret prompts and mutations where context is known. Shell
preflight checks that its selected `command` or `resume_command` renders, including for a planned
agent or workspace, before workload/env secret resolution. The existing VM activation gate may need
its own credentials before remote preflight.

The readiness path checks declared `required_commands` on an available target; a new target's probe
defers until that target exists. These checks cover whether the template renders and whether
declared commands are available. Command behavior is determined by execution. Launch renders the
selected field again from its declaration before launch or destructive replacement.

`agw env show --session NAME` previews the env that session's next launch gets, from what each scope
last applied and the session's current declaration, without connecting to the VM. It names each
variable's scope and declaring template, and lists changes not applied yet. `--vm`, `--workspace`,
and `--agent` select other contexts. Secrets remain redacted unless `--resolve` is explicit. Each
value prints on one row, with a backslash as `\\` and line breaks and other control characters
escaped (`\n`, `\r`, `\t`, `\x1b`). This is a managed-config preview, not an observation of a
process's live environment or user shell startup effects.

Every consumer that reaches the VM over SSH (VM and agent shell and exec, initialization and setup,
sessions, and console shells) uses the
[execution channel](../../cli/agentworks/execution/README.md), which sends environment values in its
stdin request envelope; a console shell's travel in the request its terminal handover parks. No
value is on a command line or in the client's `SetEnv` option, so the SSH client never expands one,
and literal `${...}` text in an escaped plaintext or a secret reaches the workload as written. A
value may hold line breaks, which arrive intact; a plaintext value with a NUL, which no process
environment can hold, is refused when it is rendered, before any request carries it. Operation logs
and diagnostics redact a secret's whole value in its usual spellings (see
[Value handling](../../cli/agentworks/secrets/README.md#value-handling)), but not one line of a
multi-line secret shown on its own.

## Secrets

Neither a secret reference name nor its resolved content is interpolated or unescaped. A secret
containing `${agw:user_name}` retains that text; a secret containing `$${agw:user_name}` retains
both dollar signs. Existing consumer safety checks still apply.

This differs intentionally from plaintext: a plaintext entry is a template, while a secret entry
provides literal data. Its declared type determines interpretation, independent of its contents.

## Commands and shell quoting

Env values are literal transport data. Commands are shell source, so substitution alone does not
quote an arbitrary value correctly for every position in a command.

```yaml
harness_integration:
  name: shell
  command: "tool --config '${agw:user_home_dir}/.config/tool'"
```

Managed Linux usernames make the home path suitable for that quoted example. For an arbitrary
workspace path, including spaces or apostrophes, use `"$AGENTWORKS_WORKSPACE_DIR"` in shell source.
The shell expands the variable as data within that argument. Raw substitution between single quotes
cannot represent an embedded apostrophe safely.

Native integration prompt/profile fields and other opaque workload input remain literal. The
integration quotes such values as argv data. Structured extra arguments render against the bound
invocation context before quoting, so a workspace path containing an apostrophe remains part of one
argument. Shell renders its selected command field as source. The manager consumes the integration's
returned command directly, so generated data and inserted namespace-looking text are not scanned
again. Shell variables and Go templates are processed only by their downstream consumers.

## Installer PATH contributions

An install-command resource's `path` list contributes directories to the target user's managed
profile. During initialization, Agentworks substitutes `${agw:NAME}` in each contribution before
checking or running that resource. It leaves `$HOME`, `${HOME}`, `$PATH` and other shell expressions
unchanged. No workstation or target-shell environment is read by the renderer.

VM/admin initialization knows `user_name`, `user_home_dir` and `vm_name`. Agent initialization also
knows `agent_name`. Neither has workspace or session context; references to those names fail with
the owning PATH element identified.

Contributions are declarations: each account's `~/.agentworks-profile.sh` is written from the
selected commands' rendered `path` lists before that account's dotfiles installer, mise install and
user install commands run their login shells, so those shells already find every declared directory,
including those of commands skipped by completion checks. A user install command that fails keeps
its paths for the rest of that batch, and they leave the profile when the batch finishes. A system
install command that fails contributes none. The contributions do not update the CLI's PATH. Later
shells that source the profile prepend them to PATH; child processes inherit the result. Changing a
declaration requires the applicable initialization or reinitialization operation to rewrite the
profile.

The profile writer converts a leading `~` to `$HOME` and writes each entry inside a double-quoted
assignment, followed by the shell's existing `$PATH`. For an agent running as `agt-demo`:

| Authored contribution              | Profile assignment                             |
| ---------------------------------- | ---------------------------------------------- |
| `~/.local/bin`                     | `export PATH="$HOME/.local/bin:$PATH"`         |
| `${agw:user_home_dir}/.tool/bin`   | `export PATH="/home/agt-demo/.tool/bin:$PATH"` |
| `${TOOLS_ROOT}/${agw:vm_name}/bin` | `export PATH="${TOOLS_ROOT}/devbox/bin:$PATH"` |

The last example assumes VM `devbox`. Agentworks resolves its name during initialization; the shell
expands `TOOLS_ROOT` when it sources the profile. Each assignment prepends its entry, so later
assignments take precedence over earlier ones.

Interpolation is textual substitution, not shell escaping or path normalization. Contributions
retain shell meaning inside that double-quoted position: variables and command substitutions may
expand, and quotes or backslashes can alter parsing. Authors must account for that destination when
writing contributions. `$${agw:NAME}` suppresses Agentworks substitution only; it does not escape
the resulting text for the shell. No restriction to a smaller shell grammar is imposed.

## Identity env delivery

The shared resource context also supplies `AGENTWORKS_*` identity variables:

| Group      | Variables                                                                                                            | Delivery                |
| ---------- | -------------------------------------------------------------------------------------------------------------------- | ----------------------- |
| VM         | `AGENTWORKS_VM`, `AGENTWORKS_PLATFORM`, `AGENTWORKS_SITE`                                                            | System profile fragment |
| User       | `AGENTWORKS_AGENT` for agent users                                                                                   | User profile fragment   |
| Invocation | `AGENTWORKS_WORKSPACE`, `AGENTWORKS_WORKSPACE_DIR`, `AGENTWORKS_SESSION`, `AGENTWORKS_SESSION_KIND`, when applicable | Runtime env injection   |

`env show` includes invocation identity. VM and user identity also reach login shells through their
profile fragments. Placeholder values come from explicit context rather than reading these exports.

## Adding a consumer

Declare `Annotated[str, Interpolated()]` on an eligible string, including the string element of an
opted-in list. The marker is exported by `agentworks.schema`. Unmarked values retain their existing
literal contract. The annotation feeds schema, field documentation and runtime eligibility; do not
maintain another eligible-field registry.

Use `render_scalar_field` or `render_list_field` from `agentworks.interpolation_fields` at the
consuming boundary. Supply the declaring model, field name, selected authored value, context mapping
and diagnostic location. The declaring model remains the policy source when a resolved dataclass
carries the value. For integration argv fields, `render_context_args` binds those facts to the
session. Helpers require the matching annotation, return separate values and never replace stored or
loaded declarations. Read unmarked values normally; an explicit render call for an unmarked field is
a programmer error.

Supply the managed identity and resource facts the invocation actually knows. Runtime callers use
the existing `ResourceContext`; preparation can supply planned facts before a full runtime context
exists. Both use the same finite catalogue and context projection. Session preparation binds those
facts and the explicit launch intent before preflight, so shell checks only its selected field.

Render only fields whose contract calls for interpolation. Render winning plaintext env entries
without requiring secret values; keep provenance independent. Validate before side effects when
context is available. Treat env strings, argv elements, and shell source as different destinations:
quote argv elements once if they must be serialized into shell source. Each integration owns the
rendering of its declared template fields; returned command strings are ready for execution and
receive no further interpolation. No consumer may reinterpret secret contents as expressions. Shell
command fields and winning session-scope plaintext env entries opt into the temporary exact-token
alias map. New consumers use the default namespaced grammar.

See the [CLI session-template reference](../../cli/command-reference.md#session-templates) for the
shell integration configuration.

The shared implementation lives in `cli/agentworks/interpolation.py`: `context_values` supplies
known facts, `runtime_values` projects `ResourceContext`, and `render_template` performs the pure
substitution. `cli/agentworks/env/render.py` supplies `render_plaintext` for winning env entries;
`cli/agentworks/linux_users.py` owns the managed-home rule.
