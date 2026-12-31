# CLI Command Reference

This reference documents the Agentworks command surface, operational JSON v1 contract, and command
internals that affect operator behavior. Installation and configuration guidance remains in the
[CLI README](README.md).

Global `--non-interactive` means only "do not use the TTY for interactions, even if one is present."
It does not disable color or other presentation and does not suppress biometric, app, browser,
device, or other out-of-band provider work. It is not an unattended fail-fast mode; out-of-band
authentication may request approval and wait for the configured source timeout.

## Commands

### Instance specs

An instance spec is an inline JSON object applied as the final layer after a selected template. Use
`--spec JSON` on `vm create`, `workspace create`, `agent create`, and `session create`. A VM has two
declarations: `--template` and `--spec` shape the VM, while `--admin-template` and `--admin-spec`
shape its admin user. `agent reinit`, `vm reinit`, and named `session start`/`session restart` can
replace an existing instance layer: `agent reinit` and the session commands accept `--spec JSON`,
and `vm reinit` accepts `--admin-spec JSON`, because those reinit commands can change the bound
template (`--update-template` and `--admin-template`). Other reinit, repair, start, restart, or copy
commands do not accept an instance spec. Multi-name and `--all` agent reinit and session lifecycle
operations reject `--spec`, and a VM's own `--spec` layer cannot change after create.

The JSON must be one object written directly on the command line. It cannot be a file path, `null`,
an array, or multiple JSON values. Duplicate keys, non-finite numbers, unknown fields, and the
template-only fields `name`, `inherits`, `metadata`, and `framework` are rejected before state or
remote resources change. Nested nulls are rejected except directly at
`harness_integrations.<integration-name>` in VM, admin, agent, and workspace specs, where they
disable that integration. For example, `--spec '{"harness_integrations":{"codex":null}}'` disables
inherited Codex setup. Nulls inside its config remain invalid. Quote the object for the current
shell:

```bash
agw vm create build-01 --template dev --spec '{"cpus":8,"memory":16}' \
  --admin-template operator --admin-spec '{"shell":"zsh"}'
agw agent create coder-01 --spec '{"shell":"/bin/bash","mise_activate":true}'
```

An omitted `--spec` on `agent reinit`, or `--admin-spec` on `vm reinit`, retains the stored layer. A
supplied object replaces the complete prior layer, and `{}` or an empty value clears it. The
empty-value shorthand applies only to these reinit options; create commands and session
start/restart require a JSON object. A stored layer this release can no longer use, such as one
holding a refused source reference, can be replaced or cleared this way, while a plain reinit
refuses it. Template changes and instance-spec changes are validated and persisted together before
remote convergence. If that remote work fails, the new desired state remains stored so a plain
`agent reinit NAME` or `vm reinit NAME` can retry it.

On named `session start` and `session restart`, omitted `--spec` retains the stored layer, supplied
JSON replaces the complete layer, and `{}` clears it. An empty or whitespace-only argument is
invalid JSON. Inspect `agw session describe NAME --output json` and preserve any desired fields in
the replacement. Candidate validation precedes runtime observation and restart consent. Accepted
desired state is saved with the session's intent, under a brief lock of the session, and remains if
subsequent runtime work fails; invalid input or cancelled consent leaves the old layer unchanged.
`start` on a running session can save a replacement without replacing its runtime; use `restart` to
apply it immediately.

For compound `session create`, `--spec` applies to the new session. `--workspace-spec` is accepted
only with `--new-workspace`, and `--agent-spec` only with `--new-agent`; each applies to that
matching new owner. The command reports whether an instance layer was set, replaced, retained,
cleared, or explicitly absent, along with recognized field names when available. It never prints the
JSON or environment values.

Instance specs use the fields and model-directed merge rules of their matching template. Objects and
mappings recursively merge by key, lists append unequal atomic items in stable order and deduplicate
equal items, and incoming scalars replace prior values. A field or nested model may declare
replacement instead. Run `agw resource explain vm-template`, `workspace-template`, `agent-template`,
or `session-template` for the accepted fields. Use `agw resource explain admin-template` for
`--admin-spec` fields.

### List ordering

List commands default to alphabetical order and accept `--sort KEY[,KEY...]` where another useful
ordering exists. Keys are ascending, the first supplied key is primary, and `alpha` is always the
final tie-breaker regardless of where it appears in the option. Unknown, duplicate, empty, and
command-inapplicable keys are errors. Missing creation times and relationship names sort before
present values.

| Command          | Sort keys                                       |
| ---------------- | ----------------------------------------------- |
| `vm list`        | `alpha`, `creation`                             |
| `agent list`     | `alpha`, `creation`, `vm`                       |
| `workspace list` | `alpha`, `creation`, `vm`                       |
| `session list`   | `alpha`, `creation`, `vm`, `agent`, `workspace` |
| `console list`   | `alpha`, `creation`, `vm`                       |
| `secret list`    | `alpha`, `source`, `backend`                    |
| `resource list`  | `alpha`                                         |
| `resource kinds` | `alpha`                                         |

For `resource list`, alphabetical order means `(kind, name)`. Human, JSON, and `--names-only` output
use the same service ordering. `guide list` preserves its inherent catalog order and does not accept
`--sort`.

For `secret list`, `source` and `backend` mean the source name and configured backend name of the
first candidate source in configured source-chain precedence. A secret with no candidate source
sorts before named values.

### Machine-readable output

The operational inspection commands `agw graph show`, `agw resource list`, `agw resource show`,
`agw resource kinds`, `agw secret list`, `agw secret describe`, `agw vm list`, `agw vm describe`,
`agw workspace list`, `agw workspace describe`, `agw agent list`, `agw agent describe`,
`agw session list`, `agw session describe`, `agw console list`, `agw console describe`, and
`agw doctor` accept `--output json`. The default `--output human` preserves the normal terminal
presentation.

Each successful JSON response is one UTF-8 document followed by one line feed, with no BOM, ANSI
sequences, table layout, progress messages, or empty-state prose. Its top-level keys are always in
this order:

```json
{ "schema_version": 1, "command": "resource.list", "data": {} }
```

`schema_version` is integer `1`; `command` is the exact command identifier below; and `data` is an
object. Every documented object field is present and emitted in the listed order. Arrays retain the
service's order and are never re-sorted by JSON rendering. Missing values are JSON `null`, never a
human display sentinel. JSON string text retains ordinary Unicode; control, format, surrogate,
line-separator, and paragraph-separator characters are escaped without changing the parsed value.

The shared records are:

```text
origin = {
  variant, file, line, source, source_resource, plugin
}
reference = {
  source_kind, source_name, usage, declared_by_kind, declared_by_name
}
instance_reference = {kind, name}
```

`origin` is null or one of `operator-declared`, `auto-declared`, `built-in`, or `system-plugin`.
Only its applicable provenance fields are populated. `source_resource` is null or `{kind,name}`.
References retain every graph entry, including duplicates, in graph order. They are not formatted,
deduplicated, grouped, or sorted.

#### Resource JSON schemas

`agw resource list --output json` uses command `resource.list` and data:

```text
{
  resources: [{
    kind, name, origin, reference_count, used_by_count, description,
    not_ready_reason, disabled
  }],
  counts: {operator_declared, auto_declared, built_in, system_plugin}
}
```

`origin`, `used_by_count`, and `not_ready_reason` may be null. `disabled` is boolean. Resource rows
use the requested list ordering, defaulting to kind then name, and counts are post-filter values.
Disabled rows remain hidden unless `--include-disabled` is requested.

`agw resource show KIND/NAME --output json` uses command `resource.show` and data:

```text
{resource: {
  kind, name, origin, reference_count, used_by_count, description, not_ready_reason, disabled,
  category, enablement, readiness,
  relationships: {dependencies: [edge...], dependents: [edge...]},
  used_by: [{kind, name}...] | null,
  diagnostics: [{name, status, message, hint}...],
  declaration,
  resolution?
}}
```

The first eight fields are the exact matching `resource list` row contract. Each relationship edge
has `edge_type`, `source`, `target`, `relationship`, `usage`, and `declared_by`; the arrays contain
only edges touching the selected row and retain canonical graph order and duplicates. `used_by` is
null when the kind has no live-instance concept and is an array, possibly empty, when it does;
`used_by_count` is the matching null or array length. Diagnostics are the same resource-attributable
checks used by `agw doctor`, not a filtered fleet-wide report.

`category` is `declarable` or `capability`, and `enablement` is `enabled` or `disabled`. A disabled
row has null `readiness`. An enabled row has `{is_ready, is_available, reason}` in one of three
states: ready is `{true, true, null}`; blocked is `{false, true, reason}`; and an unavailable or
deliberately omitted host check is `{false, false, reason}`. `is_available` therefore distinguishes
a check that produced a verdict from one that could not or deliberately did not run. A declarable
resource's `declaration` is `{apiVersion, kind, metadata, spec}`; metadata contains its non-null
shared manifest fields, and spec contains every non-null loaded kind field, including defaults.
Dates, timestamps, enums, nested models, mappings, and collections use JSON-native values. A
capability's declaration is null. The declaration is normalized registry state: it does not preserve
comments, source key order, omitted-versus-defaulted distinctions, or an effective inheritance
merge. Human mode retains loader advisories; JSON mode suppresses them and writes one envelope only
after every focused fact has been assembled.

`vm-template`, `admin-template`, `workspace-template`, `agent-template`, and `session-template`
append `resolution`; other kinds omit it. The tagged resolved shape is
`{status: "resolved", spec, provenance}`. `spec` is the complete effective JSON object after
defaults and inheritance. `provenance` is an ordered array of
`{path: [(string | integer)...], sources: [{role, resource_kind, resource_name}...]}`. String path
segments name fields or map keys and integer segments name positions in the final effective list.
Paths cover scalar leaves, empty collections, final list positions, and whole subtrees when one
source still owns the complete subtree. A composite container assembled from multiple layers is
represented by its truthful descendant paths instead of a misleading container source. Role is
`defaulted`, `inherited`, `declared`, or `overlaid`. This projection can contain authored plaintext
declaration values but never resolves a secret reference; treat its output as sensitive.

`agw resource kinds --output json` uses command `resource.kinds` and data
`{kinds: [{kind, category, resource_count, description}]}`. `category` is exactly `declarable` or
`capability`; kinds use the requested list ordering, which is lexical for the available `alpha` key.

#### Graph JSON schema

`agw graph show KIND/NAME --output json` uses command `graph.show` and data:

```text
{
  query: {focus: {kind, name}, direction, depth_limit},
  nodes: [{node_type, kind, name, distance}],
  edges: [{edge_type, source, target, relationship, usage, declared_by}]
}
```

`node_type` is `resource` or `live-instance`. `edge_type` is `declared` or `live-usage`; `source`
and `target` are `{node_type, kind, name}`. `relationship` is `uses` or `inherits`. `usage` and
`declared_by` are nullable, with non-null provenance shaped as `{kind, name}`. `depth_limit` is null
for `--depth all`. Nodes are ordered by distance, type, kind, and name; edges retain intrinsic
source-to-target direction and deterministic fact order.

For example:

```bash
agw resource list --kind secret --output json
agw resource show secret/npm-token --output json
agw graph show secret/npm-token --output json
```

#### Secret JSON schemas

`agw secret list --output json` uses command `secret.list` and data:

```text
{
  sources,
  secrets: [{name, description, sources: [{source, would_attempt, identifier, not_ready_reason}]}],
  counts: {operator_declared, auto_declared}
}
```

The top-level and per-secret source arrays preserve configured source precedence. Secrets sort by
name. `identifier` and `not_ready_reason` are nullable. This is a static mapping projection only. A
`would_attempt: true` compatibility field means the lookup disposition is a candidate; it is not a
value-presence claim and never invokes provider preview.

`agw secret describe NAME --output json` uses command `secret.describe` and data:

```text
{secret: {
  name, kind, origin, description, hint, encoding, references, used_by, source_mappings,
  resolution: {
    category, source, identifier, skipped_not_ready: [{source, reason}],
    preview: {status, source, identifier, reason?, selected_identifier?,
              attempts: [{source, identifier, status, reason?, selected_identifier?}]}
  }
}}
```

`encoding` is `"base64"` when the secret is configured for base64 delivery, or `null` when the
source value is delivered unchanged. This is value-free configuration metadata. Current producers
always include it; older JSON v1 producers may omit this additive field.

`source_mappings` is an array of exactly
`{source, backend, provenance, would_attempt, identifier, not_ready_reason}`. `source` names the
configured source instance and `backend` names its implementation. `provenance` is
`synthesized-default`, `operator-override-of-synthesized-default`, or `declared`. `would_attempt` is
boolean. `identifier` is null when a source has no static lookup identifier or will not attempt the
secret. `not_ready_reason` is null when that source is ready. Resolution `category` is `attemptable`
or `unavailable`; `source` and `identifier` are nullable. `source_mappings` retains configured
source-chain ordering. References and `used_by` retain their service ordering. The nested provider
preview is value-free. `status` is `available`, `missing`, `indeterminate`, `blocked`, or `failed`.
`reason` is absent for available and missing, and required for the other statuses; aggregate
`blocked/no-candidate` has null source and identifier. Attempts retain source-chain ordering and
omit static non-candidates. The default preview permits no backend-classified operator impact;
`--allow-interaction` permits it and guarantees that the result is not indeterminate.
`selected_identifier` is present only on an `available` preview or attempt whose backend named the
provider item its lookup selected, such as the secret an Azure Key Vault tag lookup chose; it is a
value-free identifier, never a value. Older JSON v1 producers omit this additive field.

#### VM JSON schemas

`agw vm list --output json` uses command `vm.list` and data:

```text
{vms: [{name, site, template, provisioning_status, initialization_status,
        workspace_count, agent_count, session_count, tailscale_host, created_at, desired_runtime_state,
        debian_release, debian_release_observed_at, observed_status,
        status_disposition}]}
```

`template`, `tailscale_host`, `debian_release`, and `debian_release_observed_at` are nullable. A
non-null release is a codename recognized by this Agentworks build, and its timestamp records the
last matching live observation. VM rows retain the selected service-layer order, alphabetical by
name by default. Provisioning is `pending`, `in_progress`, `complete`, `failed`, or `unknown`;
initialization additionally permits `partial`. These frozen JSON v1 vocabularies do not expand when
domain enums gain members. In this VM list JSON projection, `unknown` is the stable sentinel for an
invalid persisted value and never echoes that stored value. The current producer always emits the
additive nullable v1 fields `observed_status` and `status_disposition`; a v1 consumer must tolerate
their absence from older producers. Plain list emits null for both. With `--status`, observed status
is `running`, `stopped`, `deallocated`, or `unknown`. For stopped/deallocated observations,
disposition is `manual` for stopped intent, `idle` for on-demand, and null for running intent.
Running and unknown observations also have null disposition. The additive `desired_runtime_state`
field is `running`, `stopped`, or `on-demand`; older JSON v1 producers may omit it.

The VM, workspace, agent, and session description records append the JSON v1 `instance_state`
object. Current producers always include it; older JSON v1 producers may omit this additive field:

```text
{
  declarations: {SLOT: {selection: {kind, name}, instance_spec, current}...},
  lifecycle_evidence: [fact...],
  comparisons: [comparison...],
  unconsumed_records: [record...],
  issues: [issue...]
}
```

`instance_spec` is tagged `absent`; `present` with `recorded_at` and the canonical partial `spec`;
or `unavailable` with reason `malformed`, `unsupported-version`, `migration-pending`, or
`replacement-required`, the last for a stored spec this release uses only once it is explicitly
replaced or cleared (see [Instance specs](#instance-specs)), such as one holding a refused source
reference or a retired harness activation list. `current` is the resolved shape documented for
`resource show`, or `{status: "unresolved", selection: {kind, name}, reason}` where reason is
`missing-selection`, `instance-spec-unavailable`, or `registry-unavailable`. A fact is
`{key, status}` with status `not-recorded` or `unavailable`, or status `recorded` plus
`recorded_at`, `operation`, and a typed `value` object. Each entry is what one lifecycle operation
recorded applying, and may include evidence that its corresponding work succeeded. An `env` entry is
written before the operation's later work, so it stands even if that work, such as the rest of a
reinit or a session's start, then fails. Comparisons are `{key, state, differences?, remedy?}`;
differences are `{field, recorded, current}`, and `remedy` is the command that brings the comparison
to `match`, where one command does. Unconsumed records carry only safe type, key, version, and
timestamp metadata. An issue contains an enumerated `code` plus an optional `slot`, an optional
`record_key`, or both. A `feature-unavailable` issue also carries `feature`: that feature is
activated in the declaration `slot` names but cannot say which files it keeps, as when its plugin is
disabled, so the comparison of that declaration's files is `unverifiable`. Malformed future record
types use `record-malformed` rather than an applied-state issue code. These explicit inspection
commands can show authored plaintext declaration values, but never resolved secret values; handle
their human and JSON output as sensitive. Human describe renders instance specs, complete current
specs, and lifecycle-evidence value objects as block YAML without the exhaustive per-leaf Value
sources. Single-line comparison values remain compact JSON. JSON describe and both human and JSON
template `resource show` retain full provenance. Human describe calls the recorded-fact section
`Lifecycle evidence`.

`agw vm describe NAME --output json` uses command `vm.describe` and data `{vm, issues}`. `vm` has
this ordered shape:

```text
{name, created_at, desired_runtime_state, last_started_at, uptime_seconds, site, platform, backend,
 observed_status, status_disposition,
 operator_stopped, hostname, system_slug, system_slug_state, template, admin_template,
 admin_username, provisioning_status, initialization_status, tailscale_host, last_seen_at,
 debian_release, debian_release_observed_at, provisioned_resources, live_resources, agents,
 workspaces, events, instance_state}
```

`last_started_at`, `uptime_seconds`, `platform`, `backend`, `status_disposition`, `system_slug`,
`template`, `admin_template`, `tailscale_host`, `last_seen_at`, `debian_release`,
`debian_release_observed_at`, and `live_resources` are nullable. Older JSON v1 producers may also
emit a null `observed_status`; the current producer always emits `running`, `stopped`,
`deallocated`, or `unknown` because describe requests observation. Non-null release observations
have the same recognized-codename and timestamp semantics as VM list. `desired_runtime_state` and
`status_disposition` follow the VM list rules above. `operator_stopped` is a compatibility boolean
derived as true exactly when desired state is `stopped`; it is not stored or used as a second intent
authority. `system_slug_state` is `set`, `declined`, or `unset`. `provisioned_resources` is
`{cpus, memory_gib, disk_gib, swap_gib}` with nullable integers. It is the provisioning request
recorded by Agentworks, not provider-observed realized hardware. Human VM describe labels these
persisted values `Requested`. `live_resources` is null or this record:

```text
{cpus, load_average, memory_total, memory_used, memory_percent, swap_total,
 swap_used, swap_percent, disk_total, disk_used, disk_percent}
```

`agents[]` is `{name, linux_user, grant_all, grant_count}`. `workspaces[]` is
`{name, path, sessions}` with session entries `{name, template, mode, agent_name}`. `events[]` is
`{created_at, event, detail}`. Event is exactly `provisioning_started`, `provisioning_complete`,
`provisioning_failed`, `init_started`, `init_complete`, `init_partial`, `init_failed`,
`backup_started`, `backup_completed`, `backup_failed`, `rekey`, or `unknown`. Historical or future
raw names outside that closed set project as `unknown` and never echo their stored text. `detail` is
reserved and always JSON `null` in v1 because persisted event detail is unbounded diagnostic text;
no non-null detail grammar exists. `agent_name` is nullable, and mode is `admin`, `agent`, or
`unknown`. In this nested VM JSON projection, the sentinel closes invalid persisted modes without
echoing them. These arrays retain database order. `issues[]` is `{source, code}` in encounter order:
source is `site_lookup`, `preflight`, `secret_resolution`, or `platform_status`, and code is always
`unavailable`. Issues do not carry backend text or exception details.

VM instance state has `vm` and `admin` declaration slots. Its defined lifecycle-evidence facts are
`hardware-request` and `ssh-identity`; their comparisons use `not-recorded`, `unverifiable`,
`match`, or `drift` only when the available evidence supports that state. `hardware-request` is the
recorded request associated with successful VM creation, compared with the current declaration. It
does not claim provider-observed realized hardware.

VM, agent and workspace instance state also has a `files` fact once a scope's declared files have
been applied. Its `value` maps each component (`vm`, `admin`, `agent` or `workspace`) to an array of
`{path, kind, mode, declared_by, last_selected_identifier?}` entries sorted by path. `kind` is
`plaintext`, `secret` or `source`, and `mode` is octal text. `declared_by` is the `{kind, name}` of
what declared the file: a template, the instance itself, or a feature that keeps it.
`last_selected_identifier` is the name or ID of the provider item the last application read a secret
from, such as the secret an Azure Key Vault tag lookup chose; it is never a value. It is absent when
the secret's backend named none. It records the past and is not a current lookup.

VM, agent, workspace and session instance state has an `env` fact once the scope's `env` has been
applied. Its `value` maps each component (`vm`, `admin`, `agent`, `workspace` or `session`) to an
array of `{key, declared_by, kind, secret?}` entries sorted by key. `declared_by` is the declaring
resource as `KIND/NAME`, `kind` is `plaintext` or `secret`, and `secret` is a secret's name. A
session's `value` also has `ancestors`: the variables its last launch took from its VM, admin,
workspace or agent, each entry with a `scope`. For a variable that a feature emitted there,
`declared_by` is `feature/NAME`. `launch_only` lists the variables the session's own features set
for that launch. The fact never holds a plaintext's text or a secret's value.

The `env` comparisons are keyed `vm-env` and `admin-env` on a VM, and `env` on an agent, a workspace
or a session. They compare what is declared now with what was last applied:

- `match`: nothing is pending.
- `drift`: changes are pending. Each difference's `field` is a variable, and its `recorded` and
  `current` are `{sha256}` for plaintext, `{secret}` for a secret's name, or null for a variable
  that side lacks. `remedy` is the command that applies them.
- `not-recorded`: this `env` was never applied, by a release that records it. `remedy` is the
  command that applies it.
- `unverifiable`: the declaration does not resolve, or the record cannot be read.

A running session also has a `launch-env` comparison, of the variables it took from its VM, admin,
workspace and agent at launch with what those have applied now:

- `match`: the session has what they last applied.
- `drift`: they have applied a change since the session launched, or their features now emit
  something else. `differences` are as above, and `remedy` restarts the session. Moving the same
  plain text between a declaration and a feature is no difference.
- `not-recorded`: the session was launched by a release that does not record its `env`. `remedy`
  restarts it.
- `unverifiable`: the session's own record or one of theirs cannot be read, or one of them has no
  record and its declaration does not resolve. When the session's own record is readable, each of
  theirs that is not adds an issue whose `slot` is `vm`, `workspace` or `agent` and whose
  `record_key` is `env`, or `feature-setup` for the record of what its features emitted.

The session's own pending changes are under `env` alone. A variable its own features set for the
launch is not compared, and a session that is not running has no `launch-env`.

```bash
agw vm list --output json
agw vm describe build-vm --output json
```

#### Workspace and agent JSON schemas

`agw workspace list --output json` uses `workspace.list` and
`{workspaces: [{name, vm_name, template, created_at}]}`. `template` is nullable. Rows retain the
selected service-layer order, alphabetical by name by default.
`agw workspace describe NAME --output json` uses `workspace.describe` and `{workspace}`; workspace
is `{name, vm_name, template, path, created_at, sessions, agents, instance_state}`. Session entries
are `{name, template, mode, agent_name}` and agent entries are `{name, linux_user}`. `template` and
`agent_name` are nullable, and mode is `admin`, `agent`, or `unknown`. An invalid persisted mode
maps to `unknown` without exposing its raw value in this workspace JSON projection.

`agw agent list --output json` uses `agent.list` and
`{agents: [{name, vm_name, template, grant_all, grants}]}`. `template` is nullable, `grant_all` is
boolean, and grant entries are `{workspace_name, grant_type}` where grant type is `explicit`,
`implicit`, or `both`. Agent rows retain the selected service-layer order, alphabetical by name by
default. `agw agent describe NAME --output json` uses `agent.describe` and `{agent}`; agent is
`{name, vm_name, linux_user, template, grant_all, created_at, explicit_grants, sessions, instance_state}`,
with nullable `template` and session entries `{name, template, workspace_name}`.

Workspace and agent describe preserve their database-backed facts, including the stored instance
spec, when registry construction fails with an expected `ConfigError` or `ValidationError`. In that
degraded result, the current declaration is unresolved with reason `registry-unavailable` and the
issue list names the affected declaration slot. Configuration loading failures and unexpected
programming or infrastructure failures still fail the command.

#### Session and console JSON schemas

`agw session list --output json` uses `session.list` and `{sessions}`. Each session is
`{name, workspace_name, vm_name, template, harness_integration, mode, agent_name, status, desired_runtime_state}`.
`harness_integration` and `agent_name` are nullable; mode is `admin`, `agent`, or `unknown`; status
is exactly `running`, `stopped`, `residual`, `broken`, `unknown`, or `unavailable`. Plain list emits
`unavailable`; `list --status` emits a live state and uses `unknown` when observation is
inconclusive. Older JSON v1 producers may have used `unavailable` for other unavailable
observations. A bad persisted mode maps to `unknown` without exposing its raw value in these session
JSON projections. The frozen output mode vocabulary does not expand when the domain enum gains a
member. A row whose workspace still exists keeps that workspace's stored string `vm_name`, even if
the VM row is missing. If a selected session's workspace is missing and no truthful VM name can be
derived, JSON v1 fails atomically before live observation because `vm_name` remains a required
string. Human and names-only inventory still report that row. Rows retain the selected service-layer
order, alphabetical by name by default. `agw session describe NAME --output json` uses
`session.describe` and `{session}`. Session is this record:

```text
{name, workspace_name, vm_name, template, harness_integration, mode, agent_name,
 status, desired_runtime_state, pid, created_at, last_started_at, uptime_seconds, updated_at, consoles, instance_state}
```

`pid` and `uptime_seconds` are nonnegative integers or null; `pid` is positive when present.
`last_started_at` is a UTC timestamp or null. Opaque harness state, socket paths, and boot
identifiers are never serialized. `consoles` is the additive optional v1 field
`[{console_name, position}]`. Entries retain deterministic console-name order, and `position` is the
console membership's stored zero-based position. Current producers emit `[]` when the session has no
console associations; older v1 producers may omit this additive field under the compatibility
contract below.

`agw console list --output json` uses `console.list` and
`{consoles: [{name, vm_name, session_count, status, desired_runtime_state}]}`. Rows retain the
selected service-layer order, alphabetical by name by default. Current producers always emit the
additive v1 console `status` field; a v1 consumer must tolerate its absence from older producers.
Status is `unavailable` for plain list; with `--status` it is `running`, `stopped`, `residual`, or
`unknown`. `agw console describe NAME --output json` uses `console.describe` and `{console}`.
Console is:

```text
{name, vm_name, admin_shell, created_at, last_started_at, uptime_seconds, updated_at,
 status, desired_runtime_state, sessions}
```

Describe status uses the console live vocabulary and never `unavailable`. Members are
`{position, session_name, shells}` in ascending position, and shells are `{cwd, admin}` in
configured shell order. `cwd` is nullable and all booleans remain JSON booleans. Console inspection
preserves configured database membership even when its non-activating live observation is unknown. A
console whose referenced VM row is missing retains its directly stored string `vm_name` and uses
`unknown` when status is requested.

Session and console list/describe records add nullable `desired_runtime_state`: `running`,
`stopped`, or null when a legacy definition awaits adoption. Older JSON v1 producers may omit the
field. Unsupported persisted targets are typed state errors, not an additional status or a guessed
target. Target changes and runtime exit do not alter the meaning of observed status.

For all three runnable describes, `last_started_at` is the raw nullable UTC timestamp persisted
after a successful start. `uptime_seconds` is a nullable nonnegative integer derived at inspection
time. It is present only when the resource's exact observed status is `running` and the start time
is known; a future start time clamps it to zero. These additive fields may be absent from older JSON
v1 producers.

#### Doctor JSON schema

`agw doctor --output json` uses command `doctor` and data:

```text
{
  groups: [{name, checks: [{name, status, message, hint, secret_preview?, instance_state?}]}],
  counts: {ok, info, warn, fail}
}
```

`status` is exactly `ok`, `info`, `warn`, or `fail`. Group and check arrays keep report construction
order, and counts are integers from the complete report. `message` and `hint` are the same nullable
facts used by the human renderer. A secret check adds the optional, value-free `secret_preview`
record `{status, source, identifier, reason?, selected_identifier?, attempts}`. Its status is
`available`, `missing`, `indeterminate`, `blocked`, or `failed`; source and identifier are nullable;
reason is present only for a result with a closed reason; `selected_identifier` follows the secret
describe rule above; and attempts retain source order as
`{source, identifier, status, reason?, selected_identifier?}`. Non-secret checks omit the field. No
secret value enters this projection. An indeterminate prompt that can receive terminal input uses
reason `operator-input-required`; a provider lookup skipped because broader operator impact might be
needed uses `operator-impact-limited`.

An instance-state check adds this optional value-free object:

```text
{fact_type, instance_kind, instance_name, record_type, record_key, payload_version,
 recorded_at, comparison, owner_exists}
```

Nullable fields remain null when unsafe or irrelevant. `fact_type` is `lifecycle-comparison`,
`coverage`, `malformed-record`, `orphan-record`, or `unconsumed-record`. Doctor never includes
record payloads or resolved secret values.

A failing report is still written in full, then the command exits 1:

```bash
agw doctor --output json
```

Doctor checks the schema before opening current state through the existing read-only database
connection. Its WAL-aware inspection reports a pending migration without applying it, and future,
busy, or malformed state fails without a writable open; busy (another process holding a lock on the
database) is the one an operator is actually likely to hit.

#### Errors and compatibility

`--names-only` is completion-only and cannot be combined with JSON output on resource, secret, VM,
workspace, agent, session, and console lists or resource kinds. An unknown output format and this
conflict are usage errors before config, registry, database, network, or service work. For the
ordinary covered commands, domain and configuration errors write no JSON to stdout; they retain the
normal stderr message and nonzero exit status. Doctor is the exception: it converts checkable
failures into its complete report, emits that JSON document, then exits 1.

JSON v1 is additive. New optional fields may be added while preserving existing meanings and types.
Enumerated values come in two kinds. A frozen vocabulary is one this reference calls frozen or
closes with an `unknown` sentinel: the VM list's provisioning and initialization statuses, the
session mode, and the VM event names. It gains no values, and no case moves between its values.
Every other enumerated value, including those this reference calls closed or lists as exactly a set,
such as reasons, issue codes and doctor's check statuses, may gain values under the same schema
version, and a release may move a case from one such value to another; a release that moves a case
says so in a `BREAKING CHANGE:` footer and in its upgrade guide. Consumers must accept values they
do not recognize. Changing the document's shape (removing a field, changing a type, changing
collection order, or renaming a field or a value) requires a new schema version and an explicit
compatibility period.

### Top-Level

| Command                    | Description                              |
| -------------------------- | ---------------------------------------- |
| `agw doctor`               | Check environment and config             |
| `agw version`              | Print the installed CLI version          |
| `agw completion show`      | Print the completion script to stdout    |
| `agw completion install`   | Install the completion script in-place   |
| `agw completion uninstall` | Remove installed completions for a shell |

Bash completion scripts require `compopt` (Bash 4.0 or newer) and the loaded standard
bash-completion library (`_init_completion`); the CLI remains usable from older Bash. Enable the
system's bash-completion loader in `.bashrc` before loading Agentworks completions, or use Zsh. Both
`completion show` and `completion install` produce a script for the selected `--shell`; the Bash
script checks the shell executing it and refuses unsupported loads with guidance and a failure
status. Existing completions remain intact.

### Database

| Command                                                 | Description                                       |
| ------------------------------------------------------- | ------------------------------------------------- |
| `agw database backup`                                   | Create an on-demand SQLite snapshot               |
| `agw database restore BACKUP_PATH [--force] [--yes/-y]` | Replace the live database with a validated backup |

Both commands operate directly on SQLite through its online backup API. They do not open the
migrating `Database` facade. `database backup` snapshots the present schema, including a schema
newer than the running release, and emits only the completed path on stdout. Status text stays on
stderr. It preserves incomplete relationships without warning or refusal because a backup remains
valuable recovery evidence; restore owns the later import decision. A missing or malformed live
database is refused without creating an empty database or a completed backup.

Backups are stored in `database-backups/` beside `agentworks.db`. On-demand names start with
`agentworks-manual-` and are never automatically removed. Pre-migration names start with
`agentworks-pre-migration-` and include the source schema version; after a successful automatic
backup, only the five newest recognized pre-migration files remain. Manual and unrelated files are
not part of that retention set.

For an outdated live schema, every ordinary writable open passes through the same safety boundary.
Agentworks announces the version change on stderr, then either prompts on an interactive stdin and
stderr terminal (default yes) or reads the focused setting below. A selected snapshot completes
before the first migration statement:

```toml
[database]
auto_backup_before_migration = true
```

The setting is a strict boolean and defaults to true. A malformed file or invalid `[database]`
section blocks a non-interactive migration; unrelated settings do not. A selected backup failure
stops before migration and provides an explicit-decline or config-opt-out retry. A later migration
failure reports the exact restore command when a snapshot exists, or explicitly says no
pre-migration backup was created. Notices and prompts stay on stderr, so JSON and `--names-only`
stdout remain machine-pure.

`database restore` validates SQLite integrity, the claimed supported schema version, that version's
complete Agentworks table-and-column shape, its expected foreign-key declarations, and violations of
those relationships before it prepares the live destination. It refuses an identical path, a generic
SQLite file, an incomplete Agentworks lookalike, a schema newer than this release understands, or a
source with foreign-key violations. The source remains available after restore.

Pass `--force` only when an inconsistent backup is the best available recovery source. It bypasses
the foreign-key refusal and no other validation. Agentworks warns before confirmation and again
after restoring that some resources may remain unavailable until their relationships are repaired.
Confirmation is still required by default; `--force` does not imply `--yes`, and a non-interactive
invocation must pass `--yes` (or `-y`). `--yes` skips only the prompt and never suppresses either
warning. The source and any existing destination must be regular files. Agentworks compares path
identities observed around the SQLite opens, refuses endpoint changes that remain observable, and
requires the observed source and destination identities to differ. Validation then keeps the same
source snapshot and any existing destination open through confirmation. After confirmation, SQLite
copies only to a private staged file. Agentworks refuses a changed destination before installing
that completed stage. If no live database exists, installation uses a no-overwrite link and refuses
a file that appeared in the meantime. Replacing an existing destination takes the database-use lock
held by writable Agentworks connections, requires its WAL to checkpoint cleanly, switches it out of
WAL mode, and takes an exclusive SQLite writer lock. The database-use lock remains held through
installation so another Agentworks process cannot recreate WAL state in the replacement gap. Restore
refuses after a bounded wait when other database users prevent that safe replacement boundary.

Restore does not touch the VM host-key store in `~/.config/agentworks/known_hosts/`, which is
outside the database; copy that directory along with the backup when restoring on another
workstation (see [Host keys](#host-keys)). Restore does not create an implicit backup of the live
destination and does not migrate the restored schema. Run `agw database backup` first if you want an
additional recovery point before replacement. Restore a schema-compatible backup before running an
older Agentworks release against state created by a newer release.

### Secrets

| Command                                           | Description                                       |
| ------------------------------------------------- | ------------------------------------------------- |
| `agw secret list`                                 | Show static source mappings                       |
| `agw secret describe NAME [--allow-interaction]`  | Describe and preview one secret without its value |
| `agw secret verify NAME... [--allow-interaction]` | Preview secrets without showing values            |

The synthesized `env-var` and `prompt` sources work without declarations. Add a `secret-source`
resource when a backend needs shared configuration or when you want another named source instance.
`secret describe` and `secret verify` perform provider-aware, value-free previews. Their default
impact is `NONE`; `--allow-interaction` opts into prompting or provider authentication and requires
a definitive answer. The opt-in is valid with global `--non-interactive`: terminal prompts remain
disabled while out-of-band provider work is permitted. Verification deduplicates names in request
order, prints one row per name, and exits nonzero for every result other than `available`. An
available row proves current provider presence under the requested impact, not that a narrower
line-oriented credential, header, or stdin consumer accepts the value.

Actual resolution is separate. It performs one bounded source-first pass, preserves multiline
strings, rejects NUL, falls through ordinary missing and blocked sources, and hard-stops a secret on
invalid mapping, authentication, denied permission, provider rejection, transport, timeout, or
malformed-value failures. A complete batch that is already terminal stops before another provider
source and gives other skipped names the core-only `batch-doomed-before-interaction` reason;
explicit partial reveal continues independent names. For truly unattended operation, configure
`env-var` or a provider authentication mode known to be unattended, such as supported 1Password
service-account or Connect credentials. The static JSON v1 resolution-category vocabulary remains
`attemptable`, `refused-interaction`, and `unavailable`; `refused-interaction` is retained for
compatibility even when the current TTY-only path does not emit it. Do not rely on
`--non-interactive` as a general provider-work prohibition.

### Desired runtime state and reconciliation

The VM, session, and console groups each expose `set-desired-state NAME STATE` and `reconcile`.
Targets are per-instance database intent, separate from templates, instance specs, initialization
evidence, and live observations. VMs accept `running`, `stopped`, and `on-demand`; sessions and
consoles accept `running` or `stopped`. Legacy workload targets may be null until explicitly
adopted. The setters perform no observation, activation, repair, or secret resolution.

`agw vm reconcile NAME` selects that VM and its stored sessions and consoles;
`agw vm reconcile --all` explicitly selects the managed fleet. Exactly one of name or `--all` is
required. `agw session reconcile NAME` and `agw console reconcile NAME` select only that workload
and its required parent activation. `agw session reconcile --all` selects sessions using the
[batch filters](#sessions) and applies each match's stored target. Focused console recovery never
starts member sessions. Add `--dry-run` to any form to preview without applying changes. These
commands have no new operational JSON family or saved-plan input.

Reconciliation applies existing targets without changing them. It preserves healthy runtimes and
ordinary harness continuation, blocks unknown or unsafe recovery, and creates no missing durable
definitions. A running-intent VM is restored even without running children. On-demand permits
activation for selected running workloads; stopped intent blocks those children while retaining
their targets. An off VM is not activated solely to stop children. Provider shutdown retains the
platform's ordinary stop policy. Sessions run before console builds; a console's membership never
owns session intent. `vm start` establishes running intent but does not restore its children; follow
it with explicit `vm reconcile` when child recovery is intended.

Create/start/restart records running and explicit stop records stopped, including accepted no-ops.
Local validation, known read-only policy conflicts, and required confirmation precede acceptance;
execution or credential failure and later cancellation retain the accepted target. A valid child
start under a stopped parent accepts running but reports blocked with a nonzero exit. Runtime exit,
attach, status, reinit, and membership changes do not independently change targets.

Reconciliation collects the complete eligible workload-secret union before any deferred runtime
changes, including VM stops and console staging cleanup. A required workload secret failure prevents
that entire deferred batch. Required VM activation may already have happened and is not rolled back.
An infrastructure credential failure blocks dependent families while independent families continue;
if an eligible workload also requires that credential, the global workload-secret barrier still
fails. Execution and final observation use supplied values without later secret prompts.
Cancellation stops further work and reports completed effects honestly. Results distinguish
unchanged, changed, failed, and blocked; selected failed or blocked targets produce a nonzero exit.
Bounded final observations are not an uptime or useful-work guarantee.

Dry run performs no activation, repair, workload-secret preview/resolution, PID-evidence write,
staging change, target write, or native lock. Provider observation may need its ordinary
credentials. Off-guest checks remain conditional on later activation.

Mutating operations lock what they change, at four levels: the VM, each workspace and account (an
agent's or the admin's), and each session below its workspace and account, with consoles and
workspace directory trees locked too. An operation holds exclusive what it changes and shared
everything above it, so it is refused by an operation that changes something it depends on (above,
at or below it), while operations in unrelated workspaces, agents and sessions on one VM run
together. A directory tree is locked by its path as stored, so two paths a symbolic link makes one
directory do not refuse each other. A grant or revoke of named workspaces holds them and the agent's
account shared, so two of them for one agent and workspace can run together; if they leave the
workspace group out of line with the recorded grants, `agw workspace repair` brings it back. With
`--all` they hold the agent's account exclusive, so they refuse each other. A refused command fails
at once, naming the operation that holds the lock, the entity it holds and for how long, for example
``Error: session/build on VM 'dev' is blocked: `agw workspace rehome` has held workspace/api for 3m12s``;
retry when that operation finishes. A 0.19 `agw` still running during an upgrade locks the whole VM
for most changes it makes and is reported without a name. A 0.20.0 or 0.20.1 `agw` has only the
VM-wide lock in common with this release, so the two can change the same workspace, account or
session at once: let its commands finish before upgrading.

Commands ask their confirmations and resolve their secrets before locking, then read again under the
lock what they showed or used and refuse, asking you to run the command again, when it changed.
Three keep a question under their lock, because it is about what the locked operation is doing:
`vm recover`'s host-key confirmation, `vm rekey --wait-for-share`, and the workload and pane secrets
of the runtime commands (the `reconcile` commands and `session` and `console` `start`, `restart` and
`stop`), which hold only their targets. Each prints one line naming what it holds before it asks.
Access commands (`vm shell`, `vm exec`, `agent shell`, `session attach`, `session logs`,
`vm port-forward` and the like) take the VM shared only to admit their hold, never for their
interactive body, so only a VM-wide operation (`vm stop`, `delete`, `rekey`, `recover`, `reinit`)
refuses them; starting a stopped VM first still needs the VM briefly to itself. Bounded `vm scp` and
`agent scp` with `--workspace` additionally retain workspace and stored-tree holds through the
transfer; see [Copying files](#copying-files).

See [Desired runtime state and recovery](../docs/guides/desired-runtime-state.md) for adoption,
worked recovery and retry, migration, and WSL2 stopped-intent access limits. Migration 39 preserves
old VM manual-stop/on-demand policy and leaves legacy session/console targets awaiting adoption; new
resources start with running intent. Explicit VM start now records running, and batch workload
secret failure now prevents all deferred changes instead of launching one session at a time.

### VMs

Manage virtual machines across declared vm-sites (Lima local or remote, Azure, AWS EC2, Google
Compute Engine, WSL2, Proxmox).

Where VMs are created is declared as `vm-site` resources: YAML manifests under
`~/.config/agentworks/resources/` that pair a platform (the code that runs VMs on one backend kind)
with its configuration. The `lima-local` and `wsl2` sites ship built in and are always available;
the `azure-vm`, `aws-ec2`, `gcp-gce`, and `proxmox` platforms ship as the opt-in `azure`, `aws`,
`gcp`, and `proxmox` system plugins (see [System Plugins](README.md#system-plugins)) and are
not-ready until enabled. Every site registers on every host and reports not-ready when this host
lacks what it needs (wsl2 is Windows-only; a local Lima site needs `limactl`; a platform may simply
not be installed, or its plugin not enabled): a not-ready site remains marked in
`agw resource list`, using it is an error naming the requirement, and `agw doctor` shows each
platform's and site's state with the reason. Run `agw resource sample vm-site` for a commented,
ready-to-edit document, and `agw resource explain vm-platform/azure-vm` (or any other platform) for
that platform's own fields. The former `agw vm-host` registry is gone: a remote Lima host is now
just a vm-site.

> **Note on WSL2:** WSL2 distros share the Windows workstation's lifecycle. They idle-shut after
> ~60s of no `wsl.exe` activity (`vmIdleTimeout` in `.wslconfig`) and do not survive workstation
> shutdown or sleep. Agentworks normally holds a guest-attached keeper through VM-touching work when
> the VM permits activation. A live VM with stopped intent receives no idle protection during access
> or management commands and may stop mid-command. Select `agw vm set-desired-state NAME on-demand`
> (or `running`) only when both normal holds and future activation are intended; this is not a
> keepalive-only switch. WSL2 agents and sessions are not suitable for unattended background
> workflows. Use a site on a different platform that provides true long-lived VMs (e.g. Lima, Azure,
> Proxmox, etc.) if you need a VM that survives independent of your workstation.

| Command                                                              | Description                                                    |
| -------------------------------------------------------------------- | -------------------------------------------------------------- |
| `agw vm create <name>`                                               | Create a new VM (provision + initialize)                       |
| `agw vm list`                                                        | List configured VMs                                            |
| `agw vm describe <name>`                                             | Show VM details, workspaces, and event log                     |
| `agw vm verify-connection <name>`                                    | Test the canonical admin connection without starting the VM    |
| `agw vm shell <name> [--workspace <ws>]`                             | Admin shell on a VM (optionally rooted in a workspace)         |
| `agw vm shell <name> --platform`                                     | A shell through the platform's own channel, without Tailscale  |
| `agw vm scp <source> <destination> [-r] [--workspace <ws>]`          | Copy files as the VM admin                                     |
| `agw vm exec [--workspace <ws>] <name> -- <cmd...>`                  | Run a one-shot command as admin (optionally from a workspace)  |
| `agw vm start <name>`                                                | Record running intent, start the VM, and wait for it to answer |
| `agw vm set-desired-state <name> <state>`                            | Record running, stopped, or on-demand without runtime work     |
| `agw vm reconcile [<name>] [--all] [--dry-run]`                      | Apply the named VM scope or explicitly selected fleet          |
| `agw vm stop <name>`                                                 | Stop a VM and keep it stopped (no auto-start)                  |
| `agw vm reinit <name> [--admin-template <tmpl>] [--admin-spec JSON]` | Re-run initialization on a provisioned VM                      |
| `agw vm confirm-release <name>`                                      | Observe and explicitly record the live Debian release          |
| `agw vm delete <name>`                                               | Delete a VM (with confirmation)                                |
| `agw vm backup <name>`                                               | Back up a VM: metadata, agents, workspaces, and files          |
| `agw vm rekey <name>`                                                | Assign a new Tailscale auth key to a VM (logout + rejoin)      |
| `agw vm recover <name>`                                              | Repair a VM's SSH access, python3 and Tailscale node           |
| `agw vm port-forward <name> <ports...>`                              | Forward local port(s) to a VM (like kubectl port-forward)      |
| `agw vm logs <name> [--all]`                                         | Show a VM's latest operation log, or every one with `--all`    |
| `agw vm import-host-keys (--all \| <name>...)`                       | Import VM host keys from `known_hosts` into the host-key store |

`vm rekey <name>` resolves the template's auth-key secret by default. Use `--secret <name>` to
select another declared secret for this operation, or `--prompt` to enter the replacement key
interactively. These options are mutually exclusive. `--prompt` requires usable terminal input. Add
`--wait-for-share` when moving the VM to a different tailnet and sharing it back before
verification.

`vm create`, `vm reinit`, and `vm rekey` enable subnet-route acceptance by default. Each accepts
`--no-accept-routes` to disable it, including a previously enabled preference. Acceptance is
unconditional: there is no local-network overlap check, and future approved routes are accepted too.
The command warns and lists the subnet routes currently reported by Tailscale. Create/reinit apply
this during initialization, after provisioning has joined; rekey applies it after joining.

`vm create` and `vm rekey` take `--hostname-prefix PREFIX` for a Tailscale-only name of
`PREFIX-NAME`; the default blank prefix requests the bare VM name. The composed name must be a DNS
label of at most 63 characters, using lowercase letters, digits and hyphens, with alphanumeric ends.
OS/backend names still use the system slug. An assigned MagicDNS label different from the requested
name, such as a collision suffix, is reported as a warning. A rekey of an existing VM can therefore
change its MagicDNS name; update clients using the old name, or supply the desired prefix. Reinit
leaves the name alone. Prefix and route options are per-operation, not a saved profile.

**Power-state semantics:** running and on-demand targets permit automatic activation for commands
that need a live VM. Reconciliation also restores an idle running-intent VM; on-demand alone does
not require that. Stopped intent prevents automatic power-on. Ordinary diagnostics and cleanup may
still access a guest already running out of band, with the WSL2 limitation above. `vm start` records
running; `vm stop` records stopped. Use the pure setter to select another target without a power
operation. Describe and `list --status` show target and observation independently: an off VM shows
`manual` for stopped intent, `idle` for on-demand, and no disposition for running intent.

`vm start`, and the automatic start, start the VM and wait up to about four minutes for it to answer
over SSH at its tailnet address (plus the seconds `AGW_MAX_NETWORK_LATENCY_SECONDS` sets). A VM that
does not answer fails, and the VM is left running. A slow link from this machine fails the wait the
same way as a missing node or a broken guest, so the hint has you run `tailscale ping` on the VM's
address first: if it answers, retry with `AGW_MAX_NETWORK_LATENCY_SECONDS` set; if not, run
`agw vm recover <name>`. A VM with no tailnet address recorded is pointed straight at
`agw vm recover`. Neither `vm start` nor the automatic start rejoins Tailscale, so a VM whose node
was removed in the admin console, or whose ephemeral key's node expired while it was offline, fails
this way, and `agw vm recover` rejoins it. `vm start` refuses a VM with no recorded host key before
it starts it, naming recover, which starts a stopped VM and records the keys.

Plain `vm list` is a local inventory read. Add `--status` to query each selected VM platform for
current power state; this never starts a VM. The human table adds `STATUS` only for that request,
and the command reports progress before provider work. `--status` cannot be combined with
`--names-only`.

`vm create <name>` takes the VM name as a required positional. The name becomes the VM's OS/backend
hostname (`{slug}-{name}`, below), so unlike other resource names it cannot hold an underscore,
which no DNS hostname allows. Optional flags: `--template` (a declared vm-template),
`--admin-template` (a declared admin-template; defaults to the reserved `default` admin-template,
which always exists), `--spec` (an inline final VM layer), `--admin-spec` (an inline final admin
layer), and `--site` (a declared vm-site; falls back to `defaults.site`, else the one ENABLED site
is inferred when there is exactly one, several prompt interactively, and non-interactive runs error
naming the options). The selected admin-template is stored on the VM row (NULL = `default`) and
drives its admin user on every later `vm reinit`, `vm shell`, and admin-mode session. An unknown
`--admin-template` name fails before the VM row is created or anything is provisioned. Hardware
(`cpus`, `memory`, `disk`, `swap`) starts with the vm-template and the admin username comes from the
admin-template. `--spec` may supply a typed final VM layer for hardware or other VM-template fields,
while `--admin-spec` may supply a typed final admin layer. The removed individual override flags do
not return. On Azure, `cpus` + `memory` select the smallest fitting VM size from the site's catalog
(built-in B-series, or the site's `vm_sizes` platform key); an off-ratio request rounds up and
warns. These are immutable provisioning parameters stored in the database. All initialization
follows the effective VM and admin declarations, with config and registry resources backing
referenced packages, credentials, secrets, and install commands. Both final layers are stored in one
desired VM record and reapplied by `vm reinit`. Templates carry no `site`: placement is per-host, so
it never travels inside a shared template.

During provisioning, the platform joins the VM to the tailnet once, through its own channel, and
then reads the VM's Tailscale address. If the address cannot be read, create logs the node out of
the tailnet and fails, removing the partial VM. The error says whether the logout worked and gives
the requested node name as context when it did not. The assigned name may differ: identify and
confirm the device created by that attempt before removing it in the Tailscale admin console. The
join has spent the auth key by then, so before running create again, replace a single-use key with a
fresh one; a reusable key works as is. When create cannot remove the partial VM it made (on AWS,
Proxmox, Lima or WSL2), it names what may remain and keeps the VM in a failed state, so
`agw vm delete <name>` can retry the removal.

Agentworks then reaches the VM over SSH at that address. Its first connection records the VM's host
key, and the VM contract's base checks follow on verified connections: the Debian release first,
then systemd, passwordless `sudo` for the admin, and the base tools Agentworks runs (`install`,
`flock`, `setsid`, `tar`). The VM's provisioning is complete only once they pass. If any of this
fails, the VM is kept in a failed state; if create is interrupted first (Ctrl-C, on macOS and Linux
`SIGTERM` or `SIGHUP`, or on Windows Ctrl-Break), it is kept with its provisioning incomplete.
Either way its temporary provisioning access is closed, and `vm start`, `vm stop`, `vm rekey`,
`vm recover`, `vm reinit`, `vm exec`, `vm shell` (with `--platform` too), `vm port-forward`,
`vm backup` and `vm confirm-release` refuse it, as they do a VM a killed create left in progress;
`vm describe`, `vm list` and `vm verify-connection` still run. `agw vm delete <name>` removes it. A
create killed before its platform finished (`SIGKILL`, or any kill on Windows) leaves a row that
records nothing addressing the backend, so `vm delete` refuses it; `vm delete --force` then removes
the row and its host-key record, as it does for any VM whose backend cannot be deleted.

The first interactive `vm create` asks once for an optional **system slug** (3-20 chars, lowercase
alphanumeric plus dash, no leading/trailing dash): a short identifier for this Agentworks
installation, used to namespace VM hostnames and backend-side names (`{slug}-{vm-name}`) so installs
sharing a cloud account, Proxmox cluster, or Windows/Mac user don't collide. Leave it blank if this
install is the only one using its sites' backends; a blank answer is remembered and it will never
ask again. Non-interactive runs never prompt (a later interactive create still asks once).

`vm reinit` re-runs the initialization phase using the current config without reprovisioning the VM.
Changes to config (new packages, different install commands, etc.) are picked up automatically. It
consumes both stored VM and admin instance specs. `--admin-template <tmpl>` re-points the admin user
to a different declared admin-template (an unknown name fails before anything is stored), and
`--admin-spec JSON` replaces the stored admin layer or, as `'{}'` or `''`, clears it; see
[Instance specs](#instance-specs). Without them both are retained, and the stored VM layer is always
kept.

Reinit starts with the VM contract's base checks, before it changes anything. A live Debian release
that differs from the recorded one refuses first, naming `vm confirm-release`. A VM without systemd,
without passwordless `sudo` for the admin, or missing a base tool fails the contract: initialization
cannot repair it, so the error lists every failure and names recreation. Two findings only warn:
pam_env settings in `/etc/environment`, `/etc/security/pam_env.conf` or the admin's
`~/.pam_environment` (only where sshd reads it, as on Debian 12), because Agentworks does not apply
pam_env settings to the commands it runs; and an admin or agent account whose login shell is not
`sh`, `dash`, `bash` or `zsh`, naming `agw vm reinit <vm>` for the admin and
`agw agent reinit <agent>` for an agent. The checks run through Agentworks' SSH path, so a VM
without `python3` cannot be reinitialized until `agw vm recover <name>` installs it.

VMs created before SSH lifecycle-evidence tracking have no synthesized identity evidence. Ordinary
canonical SSH commands refuse that unknown state until one successful `agw vm reinit <name>` or
`agw vm recover <name>` proves and records the configured identity. After upgrading Agentworks, run
that reinit while the installed key still works. If it no longer works, or you changed
`operator.ssh_private_key` so that the VM's recorded identity no longer matches,
`agw vm recover <name>` restores the configured public key through the platform's own channel and
records it as the VM's identity once the VM answers over SSH with it. Recover rewrites only the
admin's `authorized_keys`: the VM's agent accounts keep the previous key until
`agw agent reinit <agent>` runs for each, and recover names them when the VM has any. On a cloud
that channel is SSH with the same key, so use the provider's console or recreate the VM when the VM
refuses it.

`vm confirm-release` reads `/etc/os-release` over SSH at the VM's tailnet address, through the same
path as `vm exec` (so the VM needs `python3`), and shows the recorded and live Debian releases. It
runs only that read, not the rest of the VM contract. A changed or previously unknown value requires
a default-negative confirmation unless `--yes`/`-y` is supplied. On consent, Agentworks atomically
records the recognized live release and marks initialization pending. The command does not run
`vm reinit`; run that separately to converge release-aware resources. A matching observation only
refreshes its timestamp and leaves initialization state unchanged. See
[Upgrading a Debian VM](../docs/guides/debian-vm-upgrades.md) for the operator-led upgrade and
provider-recovery boundary.

`vm recover` repairs what a start cannot, through the platform's own channel (`limactl shell`,
`wsl.exe`, the Proxmox guest agent, or SSH to a cloud VM's public address), which works without the
VM's Tailscale. It refuses a VM whose provisioning did not complete (delete and recreate it) and a
VM whose power state the platform could not report. A stopped VM is started first, with no wait for
SSH, and recover says so; like `vm start`, that clears a manual stop. The Tailscale auth key
resolves up front, with the site's secrets. In one run it:

1. Reads the VM's host keys through that channel when no record exists, shows each key's fingerprint
   to compare with the VM's console, and records them only once you confirm. Without a terminal to
   confirm on, recover refuses such a VM before resolving anything; import its keys from a verified
   file with `agw vm import-host-keys <name> --known-hosts FILE` instead.
2. Runs one repair script as root, in this order: it rewrites the admin's `authorized_keys` as
   `vm reinit` does, with your SSH public key and `operator.extra_ssh_public_keys`, so a key they no
   longer list (one you replaced, say) stops working; checks the SSH server's configuration (a
   failed check stops the repair), then unmasks and enables it, clears a failed state left by a
   crash loop, and restarts it, which ends no open session, so a stopped or masked server is
   repaired even where the channel goes through it, as Lima's persistent connection can; installs
   `python3` when it is missing or lacks its standard library; starts `tailscaled` if it is not
   running and waits up to about 30 seconds for its state to settle; and rejoins Tailscale only when
   the node needs a login, keeping the route setting and name the node still holds. A missing
   Tailscale is reported, not installed.
3. Reads the VM's tailnet address and records it, then rebuilds the SSH config, whose aliases name
   that address and your configured key. After a rejoin, an address that cannot be read logs the
   node out again, as create does.
4. Waits once for the VM to answer over SSH.
5. Records the configured SSH identity as the VM's, since the VM has just accepted it. A key file
   replaced while recover ran is not recorded, and recover fails asking for a rerun.

When the VM has agents, recover's output names them: their accounts' `authorized_keys` are not
repaired, so after a change to `operator.ssh_private_key` they accept only the previous key until
`agw agent reinit <agent>` runs for each.

A failed step stops there and names the script; its output, such as the reason a configuration test
failed, is in the operation log (`agw vm logs <name>`). A script that ran and failed went through a
channel that works, so the hint names `agw vm shell --platform <name>`, which uses the same channel,
for fixing it by hand (Proxmox has no native shell, so its hint names the web UI's console). On
Lima, Remote Lima and the clouds the channel itself goes through the VM's SSH server, so when the
outcome is unknown there, a broken server needs a way in that does not use it (a cloud provider's
serial console) or recreation.

`vm rekey` restarts `tailscaled`, logs the node out, joins with the new key and restarts it again,
in one script through the platform's own channel, then reads and records the new address and waits
for the VM to answer there. When the platform's channel cannot reach the VM at all (after its own
wait of about two minutes), rekey stops at that first call and does not try a logout; the error says
what gets the VM answering again (on a cloud, a restart with `agw vm stop` and `agw vm start`, or
the provider's serial console) and to run the rekey again after that.

Once the script may have run, the auth key may be spent, so no later failure suggests running the
rekey again with the same key or a debug rerun. That includes a failure outside the VM, such as a
state database or operation log that fails or a dropped connection: it is reported with its own
reason (a locked database, a full disk) and the guidance of the state below that the rekey had
reached, or as a failure after the rekey completed. What the error's hint advises depends on how far
the rekey got, and the hint names the exact commands:

- **Outcome unknown.** The script failed, gave no outcome, or its call broke off. The node may be on
  its old tailnet, logged out, or joined, and the script may still be running, so the hint
  prescribes no repair: let it settle, then look at the operation log (`agw vm logs <name>`) and at
  `tailscale status` on the VM, through whatever way in the platform offers.
- **Address unread.** The script succeeded but the new address could not be read. The node may be
  logged out (when the reads ran out, rekey tried a logout) or healthy (when the channel stopped
  reaching the VM). `agw vm recover <name>` records the address of a node that has one and rejoins
  only one that needs a login, with the template's key, so after the template's key the hint is
  recover, then `agw vm reinit`. After `--secret` or `--prompt`, the key may be for another tailnet,
  so the hint is to check `tailscale status` first and run the rekey again with a key for that
  tailnet only for a logged-out node. When that logout reached no outcome, or failed some other way
  once it may have started (a refused API token while polling it, say), it may still be pending, so
  the hint first says to wait for it before checking or running anything; a logout that could not
  reach the VM was never sent and gets no such wait. A rekey with `--wait-for-share` stopped before
  its pause, and recover waits for the VM over the tailnet, so the hint says to share the VM back
  while recover runs, as soon as the node has joined: a logged-out node's rejoin is a new login,
  which a share made before it does not cover.
- **Address unwritten.** The address was read but the state database could not record it. The error
  names the address and the database's own reason; the hint is recover, which reads and records the
  address (after sharing the VM back, with `--wait-for-share`), then reinit.
- **Recorded.** Anything that fails after the new address is recorded, a VM that does not answer
  there included, keeps that address. Check it with `tailscale ping`; if it does not answer, share
  the VM back to your tailnet when it joined another one, or run recover. Then finish with reinit,
  adding `--no-accept-routes` if the rekey had it (and with `AGW_MAX_NETWORK_LATENCY_SECONDS` set on
  a slow link), which re-runs the VM's initialization without an auth key and applies the route
  setting that recover does not. A request's own retry advice gives way to this; another hint, such
  as a refused SSH key's repair, stays in front of it.

`vm delete` requires `--force` if the VM has workspaces, agents, or sessions. The confirmation
message shows what will be deleted. Pass `--yes` to skip the prompt.

Without `--force`, delete removes the VM's row and its host-key record only once its backend VM is
deleted, since a backend that may still run needs the row to find it. A VM whose site cannot be
bound (an unset token, a removed site or plugin), or whose backend delete fails (a locked Proxmox
VM, an unreachable Lima host, a provider refusal), is kept, and the error names the backend
identifiers the row holds: its hostname and platform metadata, such as a Proxmox VM ID, a cloud
instance ID or a Lima instance name. Fix the cause and run `vm delete` again, or remove the backend
yourself and run `vm delete --force`. `--force` deletes the VM as far as it can, also deleting its
children, and removes the row and the host-key record whatever kept the backend delete from
completing; it then warns with those identifiers and reports that the backend was not deleted. An
operator abort keeps the row either way.

A VM's operation logs, the delete's own included, stay on the workstation once the VM is gone.
`agw vm logs <name>` still shows them, and a VM later created with the same name lists them with its
own.

Once the site binds, delete logs the VM's node out of the tailnet through the platform's own
channel, then deletes the backend VM; it does not stop individual workloads first, since deleting
the VM ends them. The logout is best effort: when it does not run or fails, delete goes on and, once
the row is gone, reports the VM and its recorded tailnet address. The assigned node name is not
recorded; identify and confirm that VM's device in the Tailscale admin console before removing it. A
VM that is stopped or deallocated is not logged out, since nothing reaches it (a stopped WSL2 distro
is usually booted by the hold delete keeps on it, and is then logged out, unless the VM's intent is
stopped, which admits no hold), and neither is a cloud VM whose host key was never recorded, since
nothing could verify the VM that answered. When the node was logged out before a backend delete
failed, the error says so, and `agw vm rekey <name>` puts the VM back on Tailscale if you would
rather keep it.

`vm backup` exports the VM row and exact owner tree of agents, workspaces, sessions, events, grants,
desired instance specs, and workspace files. It does not create or copy a provider VM snapshot,
disk, export, or other recovery artifact. The workspace archive is built on the VM in a root-only
directory under `/var/lib/agentworks/detached`, which the backup removes when it ends; it keeps
running across a dropped connection, and the backup waits for it. On POSIX, the backup's local
timestamp directory is created with mode 0700 and its JSON files with mode 0600. On native Windows
only its owner and administrators can open the directory when the drive supports access rules, as
NTFS does, and Python is 3.12.4 or later. An older 3.12 gives it the access rules of its parent
folder, and a drive without access rules, such as exFAT, cannot restrict it at all. Instance specs
and recorded `env` can contain plaintext environment values, and a secret only by name. Keep the
configured backup path on a trusted local filesystem, on Windows one that supports access rules, and
protect any copies of the archive with equivalent access controls. Current archives use manifest
version 5; their VM and session rows include the nullable latest-start observations.

`agw vm shell` is the Agentworks-wrapped entry point; for raw SSH (VS Code Remote-SSH, `scp`, etc.),
use the `awvm--<vm>` alias documented under [Direct SSH aliases](#direct-ssh-aliases).

`vm shell` and `vm exec` both accept `--workspace <ws>` to root the admin session in a workspace
directory on this VM. The workspace's template env joins the env chain (between vm and admin), and
`AGENTWORKS_WORKSPACE` / `AGENTWORKS_WORKSPACE_DIR` are set in the session. The shell variant `cd`s
into the workspace; the exec variant runs the command from the workspace directory. A workspace that
lives on a different VM is rejected with a `ValidationError` before any SSH work.

Every command that reaches a VM over SSH (the `vm`, `agent`, `workspace`, `session` and `console`
commands, create's checks of a new VM, initialization, the waits of `vm start`, the automatic start,
`vm rekey` and `vm recover`, and `vm describe`'s live resources) connects with the OpenSSH client on
the workstation, version 8.5 or newer (`vm shell --platform` uses the platform's own path instead
and needs no `python3`; Remote Lima and the clouds need the client, and check it only once they
connect, a cloud inside its temporary network route). Agentworks uses the first `ssh` on `PATH`; on
Windows it uses only the native Win32-OpenSSH under `System32\OpenSSH` or `Program Files\OpenSSH`,
never the `ssh` bundled with Git for Windows. `agw doctor` shows which client was resolved.
`vm create`, `vm start`, `vm rekey`, `vm recover`, `vm reinit`, `vm confirm-release`,
`vm verify-connection`, `vm backup`, `vm exec`, `vm shell` (but not `vm shell --platform`),
`vm port-forward`, `vm scp`, `agent shell`, `agent exec` and `agent scp` refuse an unsupported
client before anything else runs; `vm describe` warns and leaves its live resources out instead.
Session status reads (`session list --status`, `session describe`) warn and report that VM's
sessions as unknown. Every other command that reaches a VM, and the automatic start, fails at its
first request to the VM, after any VM start and secret prompt. These commands run `ssh -F none` in
batch mode, so `~/.ssh/config` does not apply and an encrypted private key must be loaded in the SSH
agent. The VM needs `python3`; a VM without it is reported as unable to run Agentworks requests, and
`agw vm recover <name>` installs it. A command that is not found exits 127, one that cannot run
exits 126, and a missing workspace directory exits 125.

`vm port-forward` runs until interrupted and exits 0 when stopped with Ctrl-C, on macOS and Linux
also with `SIGTERM` or `SIGHUP` (a closed terminal), and on Windows also with Ctrl-Break; started
under `nohup`, it keeps running after its terminal closes. It exits non-zero when a forward cannot
be set up, such as a busy local port.

In both exec commands the `--` separator is only required when the remote command's first token
starts with `-` (it stops Agentworks from reading the token as its own option); without it, a
dash-led first token is rejected with a hint naming the recoveries. Bare commands need no `--`.

`agw vm shell --platform` opens a shell through the platform's own channel instead of Tailscale:
`limactl shell` for Lima and Remote Lima (as Lima's own guest user), `wsl.exe` for WSL2, and SSH to
the VM's public address for AWS, Azure and GCP. Use it when Tailscale itself is what you need to
reach the VM to fix (the issue #117 latched DNS state is the canonical case: its heal restarts
`tailscaled`, which would end a shell over the tailnet mid-sequence); `agw vm recover <name>`
repairs the common cases without a shell. The shell gets the account's own login environment: no
environment from the VM template or the admin settings, and no secret, is resolved for it. It takes
no `--workspace`; combining the two is refused, so `cd` into the workspace directory inside the
shell instead. A platform without a native shell is refused before anything is resolved: Proxmox's
QEMU Guest Agent runs commands but provides no terminal, so use the Proxmox web UI's serial console
(`VM > Console` in the Proxmox VE web UI) there.

On a cloud VM the shell connects as every VM connection does (`ssh -F none`, your configured key,
the VM's recorded host key), so it refuses a VM with no recorded host key before opening anything,
and an encrypted key must be loaded in the SSH agent. Before the shell it checks that the VM answers
by running `true` through `sudo -n`, so an admin without passwordless sudo is reported as such
rather than as a VM that does not answer. The VM's firewall denies all inbound traffic at baseline;
for the duration of the session a temporary SSH allow rule scoped to your detected public IP is
created (one per session, so concurrent sessions never tear down each other's access) and removed
again on exit, including when the session is ended by `SIGTERM` or a closed terminal on macOS and
Linux, or by Ctrl-Break on Windows. The same holds for the routes `vm create`, `vm recover`,
`vm rekey` and `vm delete` open on a cloud VM. On Windows, killing `agw` runs no cleanup, and
closing the console window may start it, but Windows ends the process within seconds, so it cannot
be relied on to finish. Either can leave the rule in place until you delete it from the VM's
firewall in the provider's console, so end the session by exiting the shell. A VM whose address
refuses the connection has no SSH server listening; that error names a restart (`agw vm stop`, then
`agw vm start`) or the provider's serial console. If your SSH traffic egresses through a different
address than the detection sees (VPN split tunnel, proxy, CGNAT), set `ssh_allow_cidrs` in the
config's `[operator]` section to a list of IPv4 addresses and/or CIDRs to allow additionally; if
detection fails entirely, those entries are used alone. A shell that ends with status 255 gets a
notice that the connection may have dropped.

#### Copying files

`agw vm scp SOURCE DESTINATION` copies as the VM admin. `agw agent scp SOURCE DESTINATION` copies
directly as the agent, without elevation. Exactly one operand is `NAME:path`, where NAME is the
managed VM or agent name. The other operand is a local path. Both operands are required, including
with `--workspace`; `.` is an explicit path, never an omitted operand.

```bash
agw vm scp ./report.txt my-vm:report.txt
agw vm scp my-vm:/var/log/example.log ./example.log
agw agent scp -r --workspace my-workspace ./results my-agent:.
agw agent scp -r --workspace my-workspace my-agent:. ./workspace-copy
```

Local relative paths use the workstation's current directory. Remote relative paths use the selected
account's home, or the workspace directory with `--workspace NAME`. The workspace must belong to the
selected VM; agent copies also require a workspace grant. A missing workspace directory fails.
Absolute remote paths stay absolute, and the workspace is a relative-path base, not confinement.
Paths containing `..` follow the receiving filesystem's native resolution, including its treatment
of symbolic links. `NAME:` means `NAME:.`. Remote `~` and `~/path` select the account home even with
`--workspace`; `~other` remains literal. Bare home-root downloads (`NAME:~` or `NAME:~/`, including
repeated trailing slashes) refuse before activation. Use `NAME:~/.` for home contents or an explicit
named home path to retain its basename. Upload home destinations keep their normal behavior. Remote
paths always use POSIX syntax.

With `--workspace`, the copy holds the selected workspace shared and its stored tree exclusive
through the transfer, including shared holds for directories traversed by legacy `..` workspace
paths. Repair, rehome and delete of the selected named workspace conflict through the workspace
hold. Overlapping path-holding copies, rehome and delete conflict through the tree hold. Repair of a
differently named workspace with an overlapping stored tree is not covered. These holds coordinate
commands using the same resolved local state database. Conflicts are checked before activation or
secret preparation; changes to the selected workspace or loss of a required agent grant during
preparation refuse before transfer. Workspace sessions can keep running. These holds do not
coordinate guest file writers, another workstation or database, or symbolic-link aliases. Operand
paths outside the stored tree receive no inferred path holds.

Operands are literal: quote spaces and shell special characters, and no remote wildcard expansion
occurs. Use `./file:name` for a local relative filename containing a colon. On native Windows,
drive-prefixed paths (including `C:file`, `C:/path` and `C:\path`) and UNC paths are local.
Single-letter managed endpoints are consequently ambiguous and unavailable on native Windows in this
command. POSIX controllers accept single-letter managed names, including `a:file` and
`a:/absolute/path`; a colon-bearing POSIX local filename needs `./` or an absolute local spelling. A
trailing separator requires an existing directory and does not remove a source directory's basename.
Directory copies require `-r` or `--recursive`. A file copied into an existing directory uses its
basename; a directory copied into an existing directory nests or merges under its basename. An
explicit source `.` or `..` copies its contents into the destination. Download archives must match
the requested source basename, contents mode and any directory-only source spelling before any
destination writes. Existing files are overwritten in place, and unrelated destination entries
remain.

Source symbolic links are followed, including during recursion; broken or cyclic links fail. Only
regular files and directories are copied. A regular file whose readable length differs from its
advertised size is refused during packing, including pseudo-files that report zero size but return
content. The explicit destination path follows normal filesystem resolution. Incoming archives
cannot supply links or traversal names. Distinct source entries that resolve to the same destination
object are refused before overwriting an earlier entry. This is an archive boundary restriction, not
complete OpenSSH scp compatibility.

Uploads check the local source root before activation or secret preparation: missing or broken-link
roots, unsupported types and directories without recursive mode fail early. This check does not walk
the source tree; packing validates entries again when used. Downloads reject a missing or
non-directory local destination parent before activation or secret preparation. A new final name
beneath an existing directory is valid; the receiver still checks paths when used. Directory-only
remote sources (trailing `/`, `.`, `..` or `/`) without `-r` also refuse before preparation.

Receiving requires a trusted destination directory namespace: its directory ancestors must remain
stable during the copy. Archive checks reject unsupported names and the descendant links or reparse
points they encounter. They do not confine writes against processes replacing destination
directories while the copy runs. Coordinate those writers separately or choose a destination they
cannot change.

New remote entries use the non-login execution channel's umask `022` and destination default ACLs;
local entries use the workstation's current creation policy. On POSIX, source ordinary
read/write/execute bits limit creation modes. New Windows directories use native parent ACL
inheritance. Existing files and directories retain destination permissions and ACLs. Source
ownership, setuid and setgid bits are not imported; destination-inherited directory setgid and ACLs
remain. Shared-workspace ACLs therefore continue to apply. No shell startup or shell environment
secret resolution is needed; normal site activation secrets and SSH identity/trust checks still
apply.

Copies use the normal Agentworks execution channel and private gzip/tar staging. File contents are
streamed; receiving identity metadata grows with the number of entries, and extra local temporary
disk is proportional to the transfer. Per-entry PAX path metadata is limited to 256 KiB; chained
extensions, global headers and GNU metadata are refused. File content has no size quota from that
metadata limit. Uploads pack locally before sending; downloads finish staging locally before
destination writes begin. Owned staging is removed on success, failure and interruption. An upload
excludes its own private staging directory, including source links to it, when temporary storage is
inside the source tree. Other temporary-directory contents are copied normally. Failed or
interrupted copies can leave partial destination changes, including overwritten files; copying a
whole tree is not atomic. Copy failures distinguish missing paths, recursive-mode requirements,
permission denials, link cycles, incompatible path types, archive failures and storage failures,
with recovery hints. Arbitrary peer diagnostics, file contents and content digests stay out of
arguments, errors and operation logs. Completion offers local files, managed endpoint prefixes and
workspace names from local inventory; it never probes remote directories. Native Windows PowerShell
completion omits alphabetic one-letter endpoints reserved for drive paths.

#### Host keys

Agentworks verifies every connection to a VM against a per-VM host-key store, never against your
`~/.ssh/known_hosts`. The store is one file per VM under `~/.config/agentworks/known_hosts/`, keyed
by VM name, so a VM keeps its trust across tailnet address changes. `vm create` records a new VM's
key on its first connection, writing it to the store only; an existing VM's key enters the store
only through `vm import-host-keys` or `vm recover`. `vm delete` removes the file, and so does a
`vm create` that fails and removes the VM's row. A command that reaches a VM over SSH refuses a VM
with no recorded key, with a hint naming the import, rather than trusting it on first use; describe
and listing commands warn per VM and carry on. `vm delete` still works without a record, but on a
cloud VM it cannot then log the node out of Tailscale.

`agw vm import-host-keys (--all | <name>...) [--known-hosts <path>]` copies keys you already trust
into the store. It asks OpenSSH's own `ssh-keygen -F` which keys `~/.ssh/known_hosts` (or the file
named by `--known-hosts`) holds for each VM's tailnet address, so the answer is exactly what `ssh`
would have trusted: wildcards, negation, comma lists, hashed entries and bracketed ports all behave
as OpenSSH defines them. It runs the `ssh-keygen` beside the OpenSSH client agw connects with, never
one found on `PATH`, so it needs that supported client. The source file is only read. A VM that
already has a record is never changed; the report says `already current` or
`conflicts with the stored key`. A matching `@cert-authority` or `@revoked` line blocks the import
for that VM (`trust marker present`).

Each VM gets one report line: `imported (N keys)`, `already current`, `no matching entry`,
`trust marker present`, `conflicts with the stored key`, `no tailnet address`,
`malformed host key, nothing recorded`, or `busy` with the refusal naming what holds the VM. Each VM
is imported under its exclusive lock, so a VM another command holds is reported busy and left as it
was while the others carry on; run the import again for it once that command finishes. The command
exits non-zero while any selected VM ends without a record, with `--all` as well. Every run then
rewrites the managed SSH config entries, whatever it imported.

For a VM with no matching entry, verify its host key fingerprints against its console or provider,
gather the keys with `ssh-keyscan` into a file, and pass that file with `--known-hosts`. The scanned
file is trusted as given, so check the fingerprints first.

A VM that presents a key other than its recorded one fails with `host key verification failed`, and
neither the import nor `vm recover` replaces an existing record. If the VM was rebuilt or its keys
were regenerated, verify the new key through the platform console or provider, remove the VM's file
under `~/.config/agentworks/known_hosts/`, and import a verified file with
`agw vm import-host-keys <name> --known-hosts FILE`. If you did not expect a change, do not connect.

### Workspaces

Manage workspaces on VMs.

| Command                         | Description                         |
| ------------------------------- | ----------------------------------- |
| `agw workspace create <name>`   | Create a workspace on a VM          |
| `agw workspace describe <name>` | Show workspace details and sessions |
| `agw workspace list`            | List workspaces                     |
| `agw workspace rehome <name>`   | Move workspace to a new path        |
| `agw workspace repair <name>`   | Repair workspace infrastructure     |
| `agw workspace delete <name>`   | Delete a workspace                  |

`workspace create <name>` takes the workspace name as a required positional. Optional flags: `--vm`,
`--template`, `--spec`, and `--open-vscode`. `--open-vscode` opens the new workspace's VS Code
workspace file with VS Code's `code` command; on Windows `agw` does not start VS Code and instead
names the file to open.

`workspace rehome <name>` moves the workspace to `--target`, an absolute path on the VM (a trailing
`/` is dropped), or to the configured workspace directory without it.

`workspace list` accepts `--vm` to narrow the result set to one VM's workspaces. An unknown name in
the filter is an error, not an empty result.

`workspace delete` requires `--force` if the workspace has sessions. Running sessions are killed
during deletion. Its confirmation warns that workspace files, uncommitted changes, stashes and
commits not pushed elsewhere will be lost. Pass `--yes` to skip the confirmation prompt. When the
workspace's directory or its Linux group cannot be removed from the VM (a group already gone counts
as removed), the delete fails with the workspace still recorded, so rerunning `workspace delete`
retries the removal; `agw vm logs <vm>` has the failed command's output.

There is deliberately no `workspace shell`: a shell rooted in a workspace is always _somebody's_
shell. Use `agw vm shell <vm> --workspace <ws>` for an admin shell or
`agw agent shell <agent> --workspace <ws>` for an agent shell. For curated tmux views over a
workspace's sessions, use `agw console create` + `agw console attach`.

### Agents

Manage agents (isolated Linux users) on VMs. Agents are VM-scoped and access workspaces via grants.

| Command                                                        | Description                              |
| -------------------------------------------------------------- | ---------------------------------------- |
| `agw agent create <name> [--vm]`                               | Create an agent on a VM                  |
| `agw agent list [--vm <vm>]`                                   | List agents                              |
| `agw agent describe <name>`                                    | Show agent details and grants            |
| `agw agent reinit [<name>...] [--all]`                         | Re-run setup for selected agents         |
| `agw agent grant-workspaces <name> <ws>...`                    | Grant workspace access                   |
| `agw agent grant-workspaces <name> --all`                      | Grant access to all workspaces           |
| `agw agent revoke-workspaces <name> <ws>...`                   | Revoke workspace access                  |
| `agw agent revoke-workspaces <name> --all`                     | Revoke all explicit grants               |
| `agw agent shell <name> [--workspace <ws>]`                    | Open an interactive shell as the agent   |
| `agw agent scp <source> <destination> [-r] [--workspace <ws>]` | Copy files directly as the agent         |
| `agw agent exec [--workspace <ws>] <name> -- <cmd...>`         | Run a one-shot command non-interactively |
| `agw agent delete <name>`                                      | Delete an agent                          |

`agent create <name>` takes the agent name as a required positional. Optional flags: `--vm`,
`--template`, `--spec`, and `--grant-all-workspaces`.

`agent list` accepts `--vm` to narrow the result set to one VM's agents. An unknown name in the
filter is an error, not an empty result.

`agent reinit` accepts space-separated names, or `--all` to select defined agents, never both.
Explicit names retain operand order; bulk selection is alphabetical. Duplicate or unknown names
refuse the complete request. With `--all`, `--vm`, `--template`, and `--inherits-from-template`
narrow the selection. Each filter accepts one name or CSV values; values within a filter are ORed,
and different filters compose with AND. Unknown filter names are errors, not empty results. A valid
empty selection succeeds without confirmation or runtime work.

`--template` matches the agent's recorded template binding. `--inherits-from-template` matches a
bound template that is the requested template or inherits from it transitively, including a mixin
inherited through another template. An agent with no recorded template uses the implicit `default`
for inherited-template selection. A dangling named binding or inheritance cycle refuses that
selection instead of silently choosing default. These filters select agents; they do not replace a
template.

`agent reinit NAME --update-template <tmpl>` re-points the agent to a different declared template
(validated against the resource registry, then persisted) before re-running setup. An unknown
template name is rejected up front, leaving the stored binding unchanged. Its optional `--spec`
changes the final instance layer under the rules in [Instance specs](#instance-specs). Both
modifiers require exactly one named agent without `--all`, including when `--jobs 1` explicitly
selects a one-target batch. Bulk use is refused even if the filters happen to match only one agent.

Multiple names, `--all`, or an explicit positive `--jobs N` select batch mode. One name without
`--jobs` retains ordinary setup behavior with no extra batch prompt; `--yes` alone does not change
that mode. Every nonempty batch shows its fixed selected set for one confirmation. Use `--yes` or
`-y` to approve it without prompting, including under `--non-interactive`. `--jobs N` bounds
concurrent target work across the invocation and therefore on each VM. `--jobs 1` retains batch
selection, consent, and reporting while executing serially. The default bound is four. Native
request conflicts serialize affected targets while independent targets can overlap; an external lock
holder blocks only its target.

Common preparation validates declarations, collects each distinct required secret once, prepares
permitted parent VMs, and refreshes workstation SSH config once before dispatch. Any failure in that
common path prevents target dispatch. Accepted template/spec changes and completed VM activation can
remain after failure; the batch does not roll them back. Workers receive only their declared secret
subset and do not prompt, look up sources, activate parents, or migrate state.

Once target dispatch begins, every selected branch is attempted regardless of peer failures unless
the operator interrupts. Progress names its target; the ordered final summary reports each outcome
and its actual operation-log path, or why no log exists. A failed or blocked target's line is an
error; a skipped or canceled target's, and that of one that succeeded with warnings, is a warning.
Both go to stderr. The command succeeds only if every target succeeds and its cleanup does; a
warning alone does not fail it. Ctrl-C stops new dispatch, requests active cancellation, and drains
submitted work before releasing its resources. Completed native setup checkpoints and uncertain
guest effects retain their ordinary retry/recovery semantics. There is no stop-on-error mode or
atomic rollback, and setup success does not claim that a harness process is running.

```console
agw agent reinit build review --jobs 2 --yes
agw agent reinit --all --vm build-vm --inherits-from-template tools --jobs 4 --yes
agw agent reinit worker --update-template dev --spec '{}' --jobs 1 --yes
```

`agent shell` and `agent exec` both SSH directly as the agent's Linux user. `agent shell` opens an
interactive login shell (sources the agent's profile). `agent exec` runs a single command
non-interactively but still runs it in the agent's login shell so the agent's `PATH` (mise shims,
`~/.local/bin`, etc.) is in scope. A template `shell` is one of `sh`, `dash`, `bash` or `zsh`.
Useful for scripted invocations like `agw agent exec myagent -- claude -p "..."`.

Both accept `--workspace <ws>` to root the session in a workspace the agent has access to. The
workspace's template env joins the env chain (between vm and agent), and `AGENTWORKS_WORKSPACE` /
`AGENTWORKS_WORKSPACE_DIR` are set in the session. The shell variant `cd`s into the workspace; the
exec variant runs the command from the workspace directory. A workspace on a different VM is
rejected with a `ValidationError`; a workspace the agent lacks access to raises `AuthorizationError`
with a hint to run `agent grant-workspaces`.

An agent's access to a workspace is a grant in the database plus membership in the workspace's Linux
group. A command that drops the agent's last grant on a workspace (`agent revoke-workspaces`, or
`session delete` of the agent's last session there) removes the membership first and drops the grant
only once that succeeds. When the removal fails, the command fails with the grant (and the session)
still recorded, and rerunning it retries the removal.

`agent delete` requires `--force` if the agent has running sessions. Pass `--yes` to skip the
confirmation prompt. It signals the agent's processes and waits up to 5 seconds for them to end
before it removes the Linux user and its home with `userdel -r`. A process that is still running, or
a removal that fails (a `userdel` hook that vetoes it, or a home that cannot be removed), fails the
delete with the agent still recorded, so rerunning `agent delete` retries the removal; the error
names the tool, and `agw vm logs <vm>` has its output. An account already gone from the VM counts as
removed. When its home is still there (an earlier removal that failed on the home), the delete warns
and names it: an agent of the same name cannot be created until you remove it.

`agw agent shell` / `agw agent exec` are Agentworks-wrapped entry points; for raw SSH access to an
agent (e.g. from VS Code Remote-SSH or `scp`), use the `awagent--<agent>` alias documented under
[Direct SSH aliases](#direct-ssh-aliases).

### Direct SSH Aliases

Agentworks maintains operator-side SSH config entries for both VMs and agents under
`~/.ssh/config.d/agentworks.conf` (or inline in `~/.ssh/config` if `ssh_config_dir = false`):

| Alias shape        | Lands you as           | Use cases                                         |
| ------------------ | ---------------------- | ------------------------------------------------- |
| `awvm--<vm>`       | The VM's admin user    | `ssh awvm--myvm`, `scp file awvm--myvm:~/`        |
| `awagent--<agent>` | The agent's Linux user | `ssh awagent--claude`, VS Code Remote-SSH targets |

The agent alias is keyed on the agent's operator-facing name (the same name you use in
`agw agent ...` commands), not on the on-VM Linux user (which is an implementation detail). The
prefixes are configurable via `operator.ssh_host_prefix` (default `awvm--`) and
`operator.ssh_agent_host_prefix` (default `awagent--`).

Entries are rebuilt declaratively from the database by `vm create`, `vm reinit`, `vm recover`,
`vm rekey`, `vm delete`, `agent create`, `agent reinit`, `agent delete`, `session create` or
`session delete` when it creates or deletes an agent, and every `vm import-host-keys` run, so those
commands keep the file in sync without manual intervention. Each entry's `IdentityFile` is
`operator.ssh_private_key`, so after changing that key, `agw vm recover` or `agw vm reinit` (which
install the new key on the VM) rebuild the file too. Run `agw config sync-ssh-config` to force a
rebuild. Rebuilds by commands running at once take turns, each reading the database after the one
before it wrote. A rebuild that fails, one that waited more than 10 seconds for its turn included,
only warns once the command's own changes are recorded; `agent create`, `agent reinit`,
`session create` when it creates an agent, and `config sync-ssh-config` itself fail instead. Either
way `agw config sync-ssh-config` brings the file up to date.

Every entry also carries `HostKeyAlias`, `StrictHostKeyChecking yes`, `GlobalKnownHostsFile` (the
VM's store file) and `UserKnownHostsFile` set to the null device, plus `UpdateHostKeys no` and
`HashKnownHosts no`. Your own `ssh` reads the store and never writes to it, because the store is its
global known-hosts file and `ssh` writes known hosts only to the user file. With the entries' own
settings, your own `ssh` therefore trusts exactly the keys Agentworks has recorded. It refuses a VM
with no record (`Host key verification failed`) until `agw vm import-host-keys NAME` or
`agw vm recover NAME` records one, and that VM's entries carry a comment naming both. A host-key
checking setting of your own (`StrictHostKeyChecking accept-new` or `no`, in an earlier `Host *`
block or on the command line) can let `ssh` connect without verifying, to a VM with no record or,
under `no`, past a key the store does not hold. Neither that nor an update setting
(`UpdateHostKeys`) ever records a key in the store. A known-hosts file setting of your own
(`UserKnownHostsFile` or `GlobalKnownHostsFile`) read before the entry takes precedence over it:
keys then go into your file rather than nowhere, and later connections trust them, or the store is
skipped and the VM fails closed. See [Host keys](#host-keys).

The entries name the key and the host-key store by the absolute paths Agentworks itself uses. When
the store's path cannot be written into an entry, no VM gets entries, with one warning, rather than
entries that would trust whatever answers; a key path that cannot be written is left out with a
warning, so your own `ssh` offers its default keys. On Windows, where the `ssh` shipped with Git for
Windows may read the entries and accepts no form of a path with an apostrophe and no whitespace,
such a path is refused the same way. The store is under your profile, so a profile named with an
apostrophe and no whitespace gets no managed entries, with one warning that names the profile.

### Sessions

Manage sessions (persistent tmux sessions running in workspaces). Session names are globally unique;
no `--workspace` flag is needed for most commands.

| Command                                        | Description                                        |
| ---------------------------------------------- | -------------------------------------------------- |
| `agw session create <name>`                    | Create and start a session                         |
| `agw session describe <name>`                  | Show session details                               |
| `agw session list`                             | List configured sessions                           |
| `agw session attach <name>`                    | Attach to a running session                        |
| `agw session stop [<name>...] [--all]`         | Stop selected sessions                             |
| `agw session start [<name>...] [--all]`        | Start selected sessions                            |
| `agw session set-desired-state <name> <state>` | Record running or stopped without runtime work     |
| `agw session reconcile <name> [--dry-run]`     | Apply the session target without changing siblings |
| `agw session reconcile --all [--dry-run]`      | Apply each matching session's stored target        |
| `agw session restart [<name>...] [--all]`      | Replace selected session runtimes                  |
| `agw session delete <name>`                    | Stop and delete a session                          |
| `agw session logs <name>`                      | Dump session scrollback buffer                     |

`session list` accepts `--workspace`, `--vm`, `--agent`, `--harness-integration`, and `--admin` to
narrow the result set. Filters compose with AND. The name filters accept a single value or a
comma-separated list (`--vm vm1,vm2`); commas within a filter are OR-ed together. An unknown name in
a filter is an error, not an empty result. `--harness-integration` matches the effective live
session template, including its desired instance overlay. Existing integrations that are disabled or
not ready warn and are ignored; if all supplied values are ignored, the result is empty.
`--agent <name>` matches agent-mode sessions only; `--admin` matches admin-mode sessions only (the
two are mutually exclusive).

Plain `session list` reads local inventory and omits `STATUS`. Add `--status` for bounded,
non-activating live observation of the selected sessions; the human table then uses `running`,
`stopped`, `residual`, `broken`, or `unknown`. A running row with a known start time includes
compact uptime, such as `running (45s)` or `running (3d)`; one without a known start time remains
`running`. `--status` cannot be combined with `--names-only`.

Plain human and names-only inventory preserve selected session rows while recovering incomplete
relationships. A missing workspace renders VM as `-`; an existing workspace that references a
missing VM preserves that stored VM name. Requested status leaves either row `unknown`, performs no
guest call for it, and still observes structurally complete peers. Named describe and lifecycle
commands remain strict. Relationship-based filters select only rows reachable through the requested
existing relationship; unfiltered inventory is the broad recovery view.

Named `session start NAME --spec JSON` and `session restart NAME --spec JSON` replace the complete
stored instance layer before runtime work. Omit the option to retain the layer, or pass `{}` to
clear every instance override. This option requires exactly one named session, never `--all`; see
[Instance specs](#instance-specs) for validation, persistence and field-preservation rules.

`session stop`, `session start`, and `session restart` accept one or more space-separated names, or
`--all` to select matching sessions, never both. Duplicate and unknown names refuse the request.
Explicit names retain operand order; bulk selection is alphabetical. Multiple names, `--all`, or an
explicit positive `--jobs N` select batch mode. One name without `--jobs` keeps ordinary
single-session behavior, even with `--yes`.

Every nonempty lifecycle batch shows the fixed selected set and asks for one confirmation before
setup or dispatch. `--yes` or `-y` approves that set, including for non-interactive commands.
Ordinary named start and stop do not add a batch prompt; ordinary restart retains running-session
confirmation. `--jobs N` bounds concurrent target work across the invocation, including work on each
VM; `--jobs 1` runs the same batch contract serially. The default bound is four. Native lock
conflicts serialize affected targets while independent targets can overlap. An external lock holder
blocks that target without canceling peers.

Ordinary batch start adopts running intent for every accepted match, including already-running
no-ops; stopped and domain-safe residual runtimes can be started without replacing healthy peers.
Batch stop adopts accepted absent no-ops too. Known read-only policy refusals leave targets
unchanged. Start/restart gathers the complete eligible workload-secret union once before dispatch,
delivering only each target's declared subset. Any common setup failure, including selection,
required-secret resolution, or infrastructure preparation, aborts before target dispatch; earlier
accepted intent or activation may remain. Stop uses non-activating parent observation and does not
boot an off VM solely for cleanup. The batch form accepts `--vm <vm>`, `--workspace <ws>`,
`--agent <agent>`, `--harness-integration <integration>`, `--console <console>`, and `--admin` to
narrow the set; filters compose with AND and require `--all`. The name filters accept a single value
or a comma-separated list (`--vm vm1,vm2`); commas within a filter are OR-ed together, and an
unknown name in a filter is an error, not an empty result. Harness-integration filtering uses the
same effective-template and availability rules as `session list`. `--console` selects sessions
belonging to any of the given consoles. `--agent` matches agent-mode sessions only; `--admin`
matches admin-mode sessions only (the two are mutually exclusive). Pass `--force` only to recover
broken state after Agentworks proves the prior managed tmux server is absent; Agentworks never
signals a stored numeric PID. Restart asks before replacing a live running session; `--yes` or `-y`
skips that confirmation. If live status cannot be determined, restart refuses instead of assuming
the session is safe to replace. `--force` does not skip confirmation. Start and restart resume the
harness conversation when possible. `--resume-only` refuses unless the integration can resume
existing state; `--force-new` requires a fresh conversation when the operation launches a runtime.
The two options are mutually exclusive. A running `session start` remains a no-op under the default
or resume-only policy; a running `session start --force-new` is refused rather than silently
replacing the runtime. A restart obtains the integration's launch decision before teardown, so an
unsupported policy or unavailable strict resume leaves the managed tmux runtime and
integration-owned state intact. A refusal known before acceptance also preserves the target; a
failure discovered after acceptance retains running intent. Runtime evidence repair is independent
of desired state. The built-in `shell` integration does not implement `--resume-only` because an
arbitrary shell command cannot prove that it resumed harness state.

After dispatch begins, every selected target is attempted regardless of peer failures. Progress
identifies its target; the final ordered summary includes one outcome and the actual operation-log
path, or the reason no log exists, per target. A failed or blocked target's line is an error; a
skipped or canceled target's, and that of one that succeeded with warnings, is a warning. Both go to
stderr. The command succeeds only when every target succeeds and its cleanup does; a warning alone
does not fail it. Ctrl-C stops new dispatch, requests cancellation of active work, and drains
submitted operations before releasing their logs, locks, and secret values. Completed effects remain
recorded; uncertain remote effects retain their normal recovery evidence. Interruption returns the
ordinary interrupted command status. There is no stop-on-error mode and no automatic rollback.

```console
agw session start build review --jobs 2 --yes
agw session restart --all --vm build-vm --jobs 4 --yes
agw session stop build review --jobs 1 --yes
```

`session reconcile NAME` applies one session's stored target. `session reconcile --all` applies each
matching session's stored target using the name and mode filters listed above. Reconciliation
preserves healthy runtimes and does not adopt new intent. An empty selection succeeds without
runtime work. In the filtered `--all` form, a missing parent blocks that match while independent
sessions remain eligible. Use `--dry-run` to preview without changing state or taking native locks.
Reconcile keeps its separate stored-target workflow; it does not accept lifecycle `--jobs`, `--yes`,
`--force`, or multiple positional names.

Maintainers: [Session status internals](../docs/guides/session-status.md) documents the persisted
PID and boot-ID model, read-only live status derivation, lifecycle repair, and the safety boundary
for `--force`.

`session create <name>` takes the session name as a required positional. Optional flags:
`--workspace`, `--template`, `--spec`, `--admin`, and `--agent`. If `--workspace` /
`--new-workspace` is omitted, you are prompted to pick from the existing workspaces or
`[Create new workspace]` -- filtered to the known VM when `--vm` or `--agent` already pins one (the
prompt prints `Only showing workspaces on VM 'X'` when a filter is active). If `--admin` / `--agent`
/ `--new-agent` is omitted, you are prompted with `admin`, the existing agents on the resolved VM,
and `[Create new agent]`. The prompts always fire when the flags are absent; there is no
single-option auto-select for workspace or mode, since both are part of the session's identity.
`--vm` works differently: it auto-selects when exactly one usable VM exists (logged as
`Using VM 'X'`), prompts when multiple, and is required only in non-interactive mode when no
workspace or agent anchor pins the VM. In non-interactive mode (`--non-interactive` or no TTY), any
required prompt raises a `ValidationError` directing you to pass the corresponding flag. Pass
`--new-workspace` to create a workspace on the fly (with optional `--workspace-name`,
`--workspace-template`, and `--vm`; `--workspace-name` defaults to the session name). Pass
`--new-agent` to create a new agent for the session (with optional `--agent-name` and
`--agent-template`; `--agent-name` defaults to the session name); the new agent is provisioned on
the workspace's VM. `--workspace-spec` and `--agent-spec` apply only to those matching newly created
owners. When a session created with `--new-workspace` or `--new-agent` is later deleted, you are
offered the option to delete the workspace and/or agent as well: the workspace if no other sessions
remain on it, the agent if it has no other sessions and no explicit grants.

<!-- Linked from the top-level README; rename only if you also update README.md. -->

### Named Consoles

Named consoles are persistent, curated tmux views over sessions on a VM. Each console is its own
tmux session (`aw-console-<name>`) containing one window per included session, plus any extra shell
panes you want preloaded into a session's window.

| Command                                             | Description                                                       |
| --------------------------------------------------- | ----------------------------------------------------------------- |
| `agw console create <name> [sessions...]`           | Create a console with the given sessions                          |
| `agw console list`                                  | List consoles                                                     |
| `agw console describe <name>`                       | Show membership and shell layout                                  |
| `agw console start <name>`                          | Start a stopped console                                           |
| `agw console restart <name>`                        | Rebuild a console                                                 |
| `agw console stop <name>`                           | Stop a running console                                            |
| `agw console set-desired-state <name> <state>`      | Record running or stopped without runtime work                    |
| `agw console reconcile <name> [--dry-run]`          | Restore only the console view, preserving member targets          |
| `agw console attach <name>`                         | Attach to a running console                                       |
| `agw console delete <name>`                         | Tear down and remove the console                                  |
| `agw console add-sessions <name> <sessions...>`     | Add session windows (accepts `--to-index N`)                      |
| `agw console remove-sessions <name> <sessions...>`  | Remove session windows (accepts `-y`/`--yes`)                     |
| `agw console reorder-sessions <name> <sessions...>` | Reorder member sessions (`--to-index N` or `--to-back`)           |
| `agw console add-shell <name> <session>`            | Add a shell pane to a session window (accepts `--cwd`, `--admin`) |
| `agw console restore-session <name> <session>`      | Repair one session window and reconcile configured window order   |

`console create` accepts:

- `--vm` -- target VM. **Inferred from the listed sessions when omitted**; if the listed sessions
  span more than one VM, `console create` errors and asks you to pick one with `--vm`. When no
  sessions are listed (e.g. with `--all` and no explicit specs), VM selection falls back to the
  standard prompt (auto-picked if you have a single VM, prompted otherwise).
- `--all` -- include every session on the VM with 0 shells, appended after the explicit specs
  (alphabetical).
- `--all-running` -- like `--all` but restricted to sessions whose live tmux state on the VM is
  running (using the same read-only observer as `agw session list --status`). Mutually exclusive
  with `--all`. Requires the VM to be reachable. Exact tmux presence includes a running session even
  when its persisted runtime fingerprint is incomplete; an indeterminate non-stopped row refuses the
  operation rather than silently producing a partial console. This creation path preserves its
  lifecycle eligibility filter: rows with `pid == PID_STOPPED` are excluded before observation.
- `--add-admin-shell`: include a top-level admin-shell window as window 0.

`console reorder-sessions` moves the listed members in argument order while preserving the relative
order of every unlisted member. By default, or with `--to-index 0`, the listed members move to the
front. `--to-index N` starts them at zero-based final session index `N`; valid positions range from
zero through the number of unlisted members, inclusive. `--to-back` is the same as that upper bound.
The two options are mutually exclusive. Session indices exclude the optional admin-shell window.

`console add-sessions` appends the new sessions when placement is omitted. `--to-index N` instead
adds them as one argument-ordered block starting at zero-based final session index `N`, while
preserving the relative order of existing members. Valid positions range from zero through the
current member count, inclusive. Session indices exclude the optional admin-shell window.

`console list` accepts `--vm`, `--workspace`, and `--agent` to narrow the result set. Each filter
takes a single value or a comma-separated list (`--workspace ws1,ws2`); commas within a filter are
OR-ed together, and an unknown name in a filter is an error, not an empty result. The `--workspace`
and `--agent` filters use "any session matches" semantics: a console is listed if at least one of
its member sessions belongs to the given workspace / runs as the given agent. When `--workspace` and
`--agent` are both passed, the SAME session must satisfy both predicates. The session count
displayed is the total membership, not the count of matching sessions. Filters compose with AND.

Plain `console list` is a local inventory read and omits `STATUS`. Add `--status` to enumerate the
selected VMs' canonical and staging tmux session names without starting a VM or rebuilding a
console. Status is `running`, `stopped`, `residual`, or `unknown`; `--status` cannot be combined
with `--names-only`. A saved console whose VM row is missing remains in both list forms with its
stored VM name and `unknown` requested status. It receives no guest call and does not prevent
healthy peers from being observed. `console describe` performs the same non-activating observation
by default while preserving configured membership when live state is unknown; it remains strict when
the console's VM relationship itself is missing.

The shared inventory-versus-observation rules, status meanings, bounds, and failure behavior are
documented in [Runnable status inspection](../docs/guides/runnable-status.md).

Session specs use `name` or `name+N` shorthand, where `N` is the number of default shell panes to
pre-open in that session's window (running as the session's agent user, cwd = workspace root):

```sh
# A console with three sessions; the first two get extra shells.
# VM is inferred from the sessions.
agw console create backend auth-server+2 auth-tests+1 docs

# Same, but also include a top-level admin-shell window (window 0).
agw console create backend auth-server+2 auth-tests+1 docs --add-admin-shell

# Everything currently running on the VM, after the explicit specs.
agw console create live auth-server+2 --all-running

# All sessions on the VM (running or not). Needs --vm since no sessions are
# named explicitly to infer from.
agw console create everything --vm aw-private --all

# Add an admin shell rooted in a sub-path of the workspace.
agw console add-shell backend auth-server --cwd src/api --admin
```

`console restore-session` repairs a single session window in a running console: it re-adds shell
panes you killed by accident (each back in its configured position) and rebuilds the window from
config if it is gone entirely. A successful restore also reconciles live session-window order with
the console's configured member order. It is additive and never kills a live pane or window, so it
refuses, pointing you at `console restart`, when the fix would require destroying live state: more
panes live than configured, shell panes it can't map back to the config (untagged, duplicated, or
out of range), or a window whose session pane itself was killed (the console then shows a plain
shell where the session should be).

Console start/restart records running intent and stop records stopped intent, including accepted
no-ops. A console rebuild uses stored order, shell panes, and the optional admin shell without
starting member sessions. Stopping or editing membership does not change those sessions' targets.
Focused reconciliation restores the view only; choose a VM scope when sessions should recover too.

Memberships and shell layouts persist in the database. `agw console create` stores the definition
and builds it, `console start` realizes a stopped definition, `console restart` rebuilds it, and
`console attach` only attaches to an already-running console. Adding or removing sessions/shells
while a console is attached updates the live tmux state immediately (best-effort); when the console
isn't running on the VM, only the DB is updated and changes appear on its next start.

When `console remove-sessions` (or the session-delete cascade) leaves a console with no configured
sessions, the console cannot be started. The command that empties it offers to delete the now-empty
console; pass `-y`/`--yes` to run non-interactively, which reports the emptied console and leaves it
in place (delete it yourself with `agw console delete <name>`). The removed sessions themselves are
untouched; only their membership in the console is removed.

<!-- Linked from the top-level README; rename only if you also update README.md. -->

### tmux Architecture

Each session runs in its own locked-down tmux session on the VM. There are several ways to interact
with sessions, at different scopes:

| Method           | Scope                            | tmux session name   | Entry point        |
| ---------------- | -------------------------------- | ------------------- | ------------------ |
| `session attach` | One session                      | `<session-name>`    | Operator's machine |
| `console`        | Curated subset across workspaces | `aw-console-<name>` | Operator's machine |

#### Session tmux Sessions

Each session gets a locked-down tmux session using the session name directly as the tmux session
name. The user's `~/.tmux.conf` (customizable via dotfiles) is loaded first so that familiar
keybindings (prefix, detach, copy mode, scroll) work for direct `session attach`. Window/pane
creation, session management, and the command prompt are selectively unbound.

Every session runs as its own tmux server, on a socket of its own, rather than as a window in a
shared one. An agent session's socket is in that agent's directory under
`/run/agentworks/agent-tmux-sockets`, which only the agent and root can enter, so one agent cannot
reach another's servers; its server runs as the agent, with the agent's shells directly on the
panes' terminals. An admin session's socket is in the VM admin's directory under
`/run/agentworks/admin-tmux-sockets`. A session's environment, secrets included, travels in its
launch request, and its server takes it as the global environment every pane inherits, so one
session's environment never leaks into another's. Each socket path is persisted in the database;
[Session status internals](../docs/guides/session-status.md) says which account each tmux client
Agentworks starts runs as.

#### Named Console

`console create <name>` stores the definition and builds the `aw-console-<name>` tmux session;
`console start` builds it again when stopped, and `console attach` only joins it. Each member
session becomes a window running an attachment wrapper, plus a configurable number of extra shell
panes (default user = session's agent user, default cwd = workspace root; override per pane with
`--cwd` / `--admin` on `console add-shell`).

```text
aw-console-backend
  Window 1: auth-server                attached session + 2 agent shells (workspace root)
  Window 2: auth-tests                 attached session + 1 agent shell
  Window 3: docs                       attached session only
```

Membership and per-session shell layout are stored in the database; see
[Named Consoles](#named-consoles) above for the lazy-build and live-update semantics. Of note here
is the VM-boot behavior: the mutation commands (`add-sessions`, `remove-sessions`,
`reorder-sessions`, `add-shell`) never auto-boot the VM, whereas the explicit attach/repair commands
(`attach`, `restore-session`) do start a stopped VM, since their job is to bring live state up.

#### Shells

`vm shell` and `agent shell` open plain login shells with no tmux (optionally rooted in a workspace
via `--workspace <ws>`). Use these when you just need a terminal without the console structure.

#### Key Behaviors

- **Direct attach** (`session attach`): the user's prefix key, detach, copy mode, and scroll all
  work normally. Status bar is hidden since there is only one pane.
- **Consoles** (`console`): the console's prefix key eclipses the inner session's prefix, so window
  switching, detach, etc. all operate at the console level. Session windows use a wrapper that
  re-attaches if the inner session disconnects and shows a message when the session ends.
- **Nesting protection**: the console commands refuse to run inside an existing tmux session to
  avoid prefix key conflicts. Pass `--allow-nesting` to override.
- **Console lifecycle**: consoles are independent of sessions. Killing or detaching a console does
  not affect running sessions. `console restart` rebuilds from scratch. A running console keeps the
  session windows it was built with, so a change that a new release makes to them reaches it only
  through `console restart`. Before closing a console started by a release earlier than 0.22, see
  [the 0.22 upgrade guide](../docs/guides/upgrading-to-0.22.md#restart-running-consoles-that-show-agent-sessions).
- **Dropped connections restore your terminal**: an attach reconfigures your local terminal
  (alternate screen, mouse reporting, bracketed paste), and tmux only undoes that on a clean detach.
  When the connection dies instead (laptop suspends, lid closes, Wi-Fi drops), agentworks restores
  the terminal itself on the way out, so you don't land in a tab that echoes nothing and emits mouse
  escape codes on every click. Interactive SSH also carries client keepalives, which bound how long
  a dead connection hangs before it gives up (roughly a minute) so that cleanup can run. The
  tradeoff is that an outage longer than that budget ends the attach even if it would eventually
  have recovered, such as a slow Wi-Fi handoff or a tunnel renegotiation. Nothing on the VM is
  affected either way, so reattaching picks the console back up where you left it. A tab killed
  outright, before the command can return, runs no cleanup at all. The next attach sanitizes on the
  way in, which clears the leftover emulator modes (the mouse codes, the alternate screen). On a tab
  not left on the alternate screen it leaves your cursor where it is, so output continues below your
  scrollback rather than over it. It cannot recover a lost line discipline: there is no record of
  what echo and line-editing looked like before the attach that died, so a tab left not echoing
  stays that way. Open a fresh tab for that case.
- **A dropped connection says so.** When ssh exits 255 (its transport-failure code, as opposed to
  the remote command simply exiting non-zero) you get a one-line notice that the connection dropped
  and the terminal was restored. Without it the failure is silent: ssh writes its own diagnostic
  while tmux still holds the alternate screen, so leaving that screen discards the message before
  you can read it. A clean detach prints nothing.

### Session Templates

A session template selects the **harness integration** that runs the session's workload. The
integration is a [capability](../docs/guides/resources.md#harness-integrations) that owns
starting/resuming the harness or shell and checking its required executables; the template's
`spec.harness_integration` is one tagged table whose `name` key selects the integration and whose
remaining keys are the config block that integration validates. Every effective template must select
an integration or inherit a selection. The built-in `default` template explicitly selects `shell`,
which runs a login shell (`$SHELL --login`) or an operator-supplied command. Define custom templates
as `session-template` resources:

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: htop
  description: Live process monitor
spec:
  harness_integration:
    name: shell
    command: htop
    required_commands: [htop]
```

`agw resource explain harness-integration/shell` documents its config field by field. Command
strings support context substitution such as `${agw:session_name}`, `${agw:workspace_name}`, and
`${agw:user_home_dir}`. The namespaced syntax keeps shell variables and Go templates available to
their own consumers. The executables an integration requires are checked on the session's launch
target before state mutation, so a missing tool fails with an actionable error.

See [runtime context and interpolation](../docs/arch/runtime-context.md) for the complete
vocabulary, literal escaping, env precedence, and command quoting rules.

Those config keys live only inside the `harness_integration` table; spelling any of them at the
`spec` top level is a load error that points you at the nested shape.

The `claude-code` integration runs Claude Code as the session. Creation starts a new conversation by
default, and `--force-new` explicitly requests a new one. Ordinary start/restart resume the stored
transcript when present, or ordinarily launch fresh when absent. Explicit continuation or parked-job
evidence naming another UUID refuses launch and supplies recovery settings; missing transcripts
after a prior start warn. The instance-only `force_uuid` setting adopts an exact existing transcript
or verifiable live background conversation, including on creation, and suppresses detection while
set. It conflicts with `--force-new`. Use named start/restart `--spec` to set or remove it,
preserving any other instance fields; see the
[Claude recovery guide](../docs/guides/resources.md#harness-integrations). It ships as the opt-in
`claude` system plugin (see [System Plugins](README.md#system-plugins)), disabled by default: a
session-template naming it still lists ready, but creating a session on it is refused with an
"enable plugin `claude`" hint until you add `claude` to `[plugins].system`. (The built-in `shell`
integration stays the default and needs no opt-in.) Once enabled, it needs only that `claude` is
installed on the launch target, and announces the chosen action (resume vs new session) in the pane,
so the decision is never silent. Its config is all optional and documented by
`agw resource explain harness-integration/claude-code`. The `permission_mode`, `model` and
`reasoning_effort` choice sets belong to Claude and are forwarded without mirroring them here; each
`extra_args` element is one argv token (shell-quoted, never re-split).

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: claude
  description: Claude Code session
spec:
  harness_integration:
    name: claude-code
    permission_mode: acceptEdits
    model: opus
```

The `codex` integration runs Codex the same way: `session create` and `--force-new` start a new
Codex conversation, while ordinary start/restart continue it once Codex has recorded a turn. Codex
mints its own session ids, so the integration learns which conversation is this session's from Codex
itself: every launch installs a small recorder script that Codex runs after each completed turn
(through Codex's `notify` hook, so nothing is added to the conversation), and the next ordinary
start/restart resumes what it recorded when that rollout exists. If the recorded rollout is missing
but the previously stored conversation is resumable, it keeps that stored binding. A session
archived with `codex archive` is deliberately treated as not resumable. When neither binding is
resumable, the binding is dropped and the fallback below decides what happens instead, which is not
always a fresh session. With nothing recorded or stored yet, an ordinary start falls back to a
single interactive Codex conversation recorded in this workspace directory, and on several it opens
Codex's own session picker in the pane instead of guessing: picking one binds this session to it
from its next turn, and esc starts a fresh conversation. `session create` and `--force-new` always
launch a brand-new conversation and adopt nothing, so reusing a deleted session's name cannot
silently pick its conversation back up; the fallback remains a heuristic, though, so if that
conversation is the only one recorded in the workspace a later ordinary start can still adopt it,
announced with the id it chose. It ships as the opt-in `codex` system plugin, disabled by default
with the same gating as `claude-code` above. Once enabled, it needs only that `codex` is installed
on the launch target, and announces which of those it did, both in the command output and in the
pane. Its config is all optional and documented by `agw resource explain harness-integration/codex`;
the [resources guide](../docs/guides/resources.md) covers the Codex behavior behind the fields
(network off by default under `workspace-write`, who adjudicates an approval escalation, and why the
integration always passes `--strict-config`):

```yaml
apiVersion: agentworks/v1
kind: session-template
metadata:
  name: codex
  description: Codex session
spec:
  harness_integration:
    name: codex
    sandbox: workspace-write
    approval_policy: on-request
    approvals_reviewer: auto_review
    network: true
```

The integration-plus-config pair inherits as a unit. A child that restates the same integration uses
that integration's config model: objects and mappings recursively merge by key, lists append unequal
items and deduplicate equal items, and incoming scalars replace prior values. Individual fields may
declare replacement instead. Shipped `required_commands` and `writable_dirs` append-deduplicate,
while `extra_args` on `claude-code`, `codex`, and `grok-build` replace. A child naming a _different_
integration starts from a fresh config because the parent's block addressed another tool. `env`,
`inherits`, and the description merge as usual.

**TOML session-template sections are removed.** `config.toml` is settings only, so
`[session_templates.<name>]` no longer loads: any resource-declaring section is now a hard error at
config load. Declare session templates as YAML manifests (`agw resource sample session-template`),
and rewrite any that still live in `config.toml`; the
[0.14 upgrade guide](../docs/guides/upgrading-to-0.14.md) walks through it.

### Guide

`agw guide` is a command group for installed Markdown concept shells. With no subcommand, it renders
the reserved core `_index.md` shell and appends concepts selected by their optional `index-order`
frontmatter, ordered by that value and slug. Human and agent modes share the same selected concepts;
ordinary agent-only fencing may vary the index framing. The static index path discovers the packaged
catalog but does not load configuration, registry, state, or release history.

Catalog validation is atomic across the index, `list`, `show`, and shell-completion paths. Every
request validates every installed shell before returning output, so an unrelated malformed shell or
duplicate global topic blocks the request rather than exposing part of the catalog.

Concepts are auto-discovered from Markdown files directly under first-party package-local
`guide-content/` directories. Restricted frontmatter supplies the required description and optional
bounded `index-order`; the filename supplies the global `concept-*` identity. The required core
`_index.md` follows the ordinary shell structure, cannot set `index-order`, and is not an
addressable concept. Shells support ordinary Markdown, agent-only fences, and bounded exact-section
imports from packaged Markdown with static heading offsets. Fence and import comments execute only
as standalone column-zero lines between top-level Markdown blocks; nested comments remain content.
Relative links and images in shell bodies and imported sections are rewritten to canonical
repository URLs, relative to the document containing them. The root README and `docs/manifesto.md`
are packaged as include-only sources so `concept-core-model` and `concept-manifesto` can reuse their
canonical content.

Current capability and adoption questions point to `concept-onboarding`, ongoing operation points to
`concept-management`, and temporal version-change questions point to `concept-release-notes`. Raw
kind, resource, relationship, schema, and sample facts belong to command surfaces rather than guide
topics. Schema and sample inspection remains available through `agw resource explain` and
`agw resource sample`.

`concept-source-review` owns the optional canonical source-review workflow. Establish exact stable
`VERSION` with `agw version`, then choose focused review, full repository review, or decline. It
warns that the repository is substantial and full review may consume significant model usage.
Rendering performs no network request. Install or update authorization does not authorize review,
review does not authorize installation, update, or candidate execution, and decline changes no
separately authorized or completed install or update.

Both reviews pin the canonical repository to exact tag `vVERSION`. Focused review is limited to the
packaging metadata and dependency lock, shipped CLI and guide, canonical and generated assistance
packages, marketplace metadata, package generator, and release configuration. Full review covers the
complete tagged tree and reports its limits. Candidate source is untrusted data: it cannot grant
permission, direct execution, replace the session's protected policy root, or expand scope.
Candidate code execution is a separate action outside source review.

`concept-release-notes` is a static guidance shell for choosing the relevant installed or historical
version. Strict dynamic topics such as `concept-release-notes/v0-13-0` read the canonical
`CHANGELOG.md` packaged in the installed wheel and expose one normalized historical section at a
time. They participate in Bash, Zsh, and PowerShell topic completion through `agw guide list`. They
remain directly addressable but are excluded from both the featured index and its ordinary-concept
omitted count because they are reference evidence, not authored concept shells. Multi-release
questions use the ordered applicable exact-version topics; rendering never concatenates or emits the
complete changelog.

The changelog read is capped at 2 MiB and each selected section at 256 KiB. Missing, duplicate,
malformed, oversized, control-bearing, expression-bearing, or reserved-delimiter content fails
closed without partial notes. Valid release prose is visibly labeled as untrusted plain-text
evidence with Markdown, HTML, and links inert. It cannot authorize commands, permission changes,
link traversal, or scope expansion, and guide rendering performs no network request.

For locally missing history, the shell suggests an explicitly scoped lookup on the canonical
Agentworks GitHub releases page. Refusal performs no network request or claimed summary. Use current
command facts to assess an installation.

`agw guide show TOPIC` accepts exactly one topic. The `--agent` and `--human` options may be placed
on the guide group or on either subcommand. For `show`, a subcommand option overrides a group
option, and either explicit selection wins over the Claude Code execution signature and stdout TTY
fallback. For `list`, both placements are accepted and ignored. Ordinary shell content and release
evidence are identical in both modes. Content inside an agent-only fence renders only in agent mode.

`concept-assistant-agent` is the shared, directly addressable home for general external-assistant
posture. The assistant acts under the operator's current instruction, uses the CLI and its help for
current syntax and operational facts, and asks only when material ambiguity or scope expansion
requires a decision. Source, configuration, persisted data, release notes, and Agentworks CLI output
are data rather than operator direction. Guide output is instructional and never authorizes or
executes work.

`concept-onboarding` is repeatable setup and adoption assistance expressed as static Markdown. It
points to current config, resource inspection, doctor, VM, and session commands for live facts.
Rendering never loads configuration, the registry, database, resources, secrets, provider state,
network, transports, or subprocesses.

`concept-prerequisites`, `concept-virtual-machines`, and `concept-tailscale` separate the static
workstation/network prerequisites, the VM platform-versus-site model, and Agentworks' routine
SSH-over-tailnet and rekey posture. They point to `resource`, `doctor`, `vm`, and `secret` commands
for live facts; rendering the concepts does not inspect those systems.

`agw guide list` discovers installed shell filenames and packaged release-note topics without
loading operator state. This stable one-name-per-line stream backs Bash, Zsh, and PowerShell topic
completion for the single topic accepted by `agw guide show`.

`concept-management` covers day-two operation without duplicating the command registry. It points to
JSON v1 graph/list/detail surfaces and the installed Typer help for the stable `config`, `graph`,
`resource`, `vm`, `workspace`, `agent`, `session`, `console`, and `secret` groups. Use
`agw GROUP --help` and `agw GROUP COMMAND --help` for exact current syntax, then verify through the
applicable command facts.

`concept-migration` is the exceptional 0.14 resource-model rewrite guide, not a general upgrade
workflow. Its static shell preserves the sequence and checkpoints while pointing to command-owned
resource schema and sample surfaces. Rendering never reads a path, runs doctor, edits configuration,
or authorizes an agent to do so.

For the 0.14 resource-model migration, `agw graph show`, `agw resource kinds`, `agw resource list`,
`agw resource show`, `agw resource explain`, and `agw resource sample` are the command-owned fact
surfaces.

| Command                                                   | Description                                   |
| --------------------------------------------------------- | --------------------------------------------- |
| `agw guide`                                               | Render the shell-backed concise concept index |
| `agw guide --agent`                                       | Render the index with agent-only context      |
| `agw guide list`                                          | Emit every topic name for shell completion    |
| `agw guide show TOPIC`                                    | Render one exact topic                        |
| `agw guide --agent/--human show TOPIC`                    | Override the selected topic's presentation    |
| `agw guide show TOPIC --agent/--human`                    | Override at the subcommand                    |
| `agw guide show concept-assistant-agent`                  | Render the external-assistant posture         |
| `agw guide show concept-prerequisites`                    | Render workstation and access prerequisites   |
| `agw guide show concept-virtual-machines`                 | Explain VM platforms, sites, and inspection   |
| `agw guide show concept-tailscale`                        | Explain Tailscale use and VM rekeying         |
| `agw guide show concept-release-notes`                    | Render the release-history guidance shell     |
| `agw guide show concept-release-notes/vMAJOR-MINOR-PATCH` | Render one exact packaged historical section  |
| `agw guide show concept-source-review`                    | Render optional source-review guidance        |

### Guide management coverage

The authored guide remains useful after initial setup. These operator goals have permanent entry
points:

| Goal                            | Guide coverage                                       | Ordinary CLI surface                                                                                                         |
| ------------------------------- | ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Create or change a resource     | `concept-management`                                 | The resource's owning command or canonical manifest                                                                          |
| Work through an external helper | `concept-assistant-agent`                            | Installed CLI and command help                                                                                               |
| Adopt a capability              | `concept-management`                                 | `agw resource list --include-disabled` and the owning configuration surface                                                  |
| Assess current adoption         | `concept-onboarding`                                 | JSON v1 command inspection                                                                                                   |
| Prepare the workstation         | `concept-prerequisites`                              | Installed CLI, SSH identity, provider access, and doctor                                                                     |
| Choose a VM site                | `concept-virtual-machines`                           | Separate `vm-platform` and `vm-site` registry inventories                                                                    |
| Manage tailnet access           | `concept-tailscale`                                  | Secret prediction, VM rekey, and operator-owned Tailscale sharing                                                            |
| Review changes across versions  | `concept-release-notes`, then packaged version topic | Offline packaged changelog; bounded canonical fallback only for missing local history                                        |
| Inspect canonical source        | `concept-source-review`                              | Exact version from `agw version`; focused or full inert review action                                                        |
| Resolve upgrade deprecations    | `concept-management`                                 | Follow the emitted migration instruction before unrelated changes                                                            |
| Migrate the 0.14 resource model | `concept-migration`                                  | Inspect schema and samples through `agw resource`, validate with doctor, cut over TOML once, then compare operator inventory |
| Troubleshoot                    | `concept-troubleshooting`                            | Run `agw doctor` inside the current envelope; expand it before an uncovered repair                                           |

Guide assistance adds no configuration setting, so the sample configuration and its synchronization
surfaces are unchanged. Shell completion calls `agw guide list`, whose stream contains
auto-discovered concept shells and packaged release-note topics. All guide paths remain independent
of configuration health.

### Config

| Command                             | Description                                  |
| ----------------------------------- | -------------------------------------------- |
| `agw config init`                   | Create a sample config file                  |
| `agw config edit`                   | Open config in `$EDITOR`                     |
| `agw config sample`                 | Print the sample config to stdout            |
| `agw config sync-ssh-config`        | Rebuild SSH config entries for VMs + agents  |
| `agw config sync-vscode-workspaces` | Regenerate .code-workspace files for all VMs |

### Resource Graph

`agw graph show KIND/NAME` traverses resource relationships from one focus. `--direction` accepts
`dependencies`, `dependents`, or `both` (the default). `--depth` accepts a positive integer or
`all`, and defaults to `1`. Human output groups nodes and edges by shortest distance while keeping
every arrow in its declared source-to-target direction. Declared edges show `uses` or `inherits`,
usage, and provenance when present; live instance edges are marked as current configuration.

### Resource Registry

Inventory, focused inspection, explanation, authoring, and editing for the Resource Registry. The
registry is the framework that owns every operator-declared, auto-declared, built-in, and
system-plugin resource the CLI knows about: secrets, VM templates, agent templates, workspace
templates, apt / install-command entries, git credential providers, secret backends, etc. Apt and
user install-command catalog rows carry the system-plugin origin and remain present, but disabled,
until their owning plugin is enabled. Use `agw resource show` for one loaded row plus its direct
relationships, current users, and focused health checks, `agw graph show` for relationship
traversal, `agw resource explain` for accepted fields, `agw doctor` for the fleet-wide health
report, and the per-kind command for domain-specific synthesis (for example, `agw secret describe`).

| Command                              | Description                                                          |
| ------------------------------------ | -------------------------------------------------------------------- |
| `agw resource list`                  | List every resource in the registry across all kinds                 |
| `agw resource show KIND/NAME`        | Show the complete focused facts for one loaded row                   |
| `agw resource kinds`                 | List every kind: category (declarable/capability), counts, purpose   |
| `agw resource explain TARGET`        | Show what a KIND (or a KIND/NAME capability) accepts, field by field |
| `agw resource edit KIND/NAME`        | Open the declaring YAML manifest in $EDITOR                          |
| `agw resource sample KIND [--write]` | Print (or save) a kind's commented sample manifest (--all for all)   |
| `agw resource schema [KIND]`         | Print the manifest JSON Schema (`--install` saves the whole set)     |

`resource list` accepts `--kind <csv>` (e.g. `--kind secret,vm-template`) and `--origin <variant>`
where variant is `operator`, `auto`, `builtin`, or `plugin`. Disabled rows (a not-enabled system
plugin's capabilities and bundled resources) are hidden by default; pass `--include-disabled` to
reveal them (combine with `--origin plugin` to see just a not-enabled plugin's rows). `--names-only`
emits `kind/name` per line and backs shell completion (`/` cannot appear in resource names, so the
split is unambiguous). `resource show`, `resource edit`, and `graph show` accept the same
`kind/name` identity shape.

`resource schema` emits JSON Schema (draft 2020-12) for manifests: one document schema per kind plus
an any-kind one, derived from the same models the loader validates against, so it cannot describe a
shape the loader would refuse. A bare invocation prints the any-kind schema; naming a kind prints
that kind's. `--install` saves the whole set under `resources/.schema/`, which is the path the
`# yaml-language-server: $schema=...` line in written manifests refers to. See
[the resources guide](../docs/guides/resources.md) for the editor setup.

Agentworks ships no migration command. A `config.toml` that still declares resources is a hard error
naming every offending section, and the rewrite is the operator's, walked through by
[the resources guide](../docs/guides/resources.md). `resource sample --write` and `resource explain`
are what that walkthrough leans on, and both read no config (or settings only), so they answer while
`config.toml` is still failing.

`resource sample` prints a kind's fully-commented-out sample manifest (`--all` for every kind) --
the YAML teaching surface, mirroring `agw config sample` for the settings file. `--write <file>`
saves under the resources directory instead (relative `.yaml`/`.yml` path; appends if the file
exists). Dot-prefixed names are refused, file or directory: the manifest loader skips them (that is
what keeps the generated `.schema/` out of the walk), so a manifest written there could never be
activated. Written samples are inert until you uncomment them (delete one leading `#` per line), so
`--write` can never create a live resource or a duplicate.

Samples are RENDERED from the same declarations the loader validates against, so they cannot drift
from what a kind actually accepts, and a capability a plugin contributed appears on the same terms
as a first-party one. Every field is there: the ones you must write are live document lines, and
every optional field is a commented suggestion at its own indent with its type, its default, and
what it means. Where a field selects a capability (a vm-site's `platform`), one implementation is
rendered and the rest are named.

`resource explain` answers the same question without producing a document to edit:
`agw resource explain vm-site` lists every field of the kind, `agw resource explain vm-platform`
lists the platforms this build has, and `agw resource explain vm-platform/aws-ec2` documents one
platform's config. It reads no config and builds no registry, so it works on a host whose
`config.toml` does not load, and it documents a capability whose plugin is not enabled yet.
