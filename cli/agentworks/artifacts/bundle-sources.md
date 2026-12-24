# Bundle sources

## Discover a bundle directory

A bundle can select a collection instead of enumerating every artifact. `source` is one whole value:
omission inherits a parent's selector, a supplied selector replaces it completely, and `null` clears
it. Explicit type maps still inherit and apply after discovery. Direct `artifacts.declare` maps
remain explicit; they do not accept a collection selector.

```yaml
apiVersion: agentworks/v1
kind: artifact-bundle
metadata:
  name: team
spec:
  source:
    format: directory
    location: ./content
```

The mixed layout discovers immediate `hints/*.txt`, `rules/*.md`, `agents/*.md`, and
`skills/*/SKILL.md` packages. A root `mcp.json` or `mcp.jsonc` supplies every entry in its
`mcpServers` object; having both is an error. Artifact names come from filenames, skill directories,
and MCP keys, without a bundle prefix. Ordinary neighbors such as `README.md` are ignored as
artifacts but count toward acquisition limits. Selected malformed artifacts fail the capture.

To select one type directory, add `artifact_type: skill`, `rule`, `hint`, `agent`, or `mcp-server`
to a `format: directory` selector. An MCP-only directory uses those same fixed MCP filenames. Empty
valid directories are known-empty collections. Missing explicit roots, wrong filesystem kinds,
unsafe links, case-only aliases of fixed locations, permission errors, and Git failures are errors.
Only a proven missing optional fixed location contributes nothing.

The selector location accepts the same workstation and Git grammar as individual sources. Adding or
removing an artifact inside a selected directory changes the next owning capture without changing
the bundle definition. Existing scope routing and normal owned-file cleanup apply to that capture.

## Import a bundle definition

Use `format: definition` to read one ordinary artifact-bundle YAML manifest:

```yaml
apiVersion: agentworks/v1
kind: artifact-bundle
metadata:
  name: team
spec:
  source:
    format: definition
    location: git::https://github.com/example/agent-content.git//bundles/team.yaml?ref=main
```

The local wrapper supplies the selected bundle identity. The imported manifest can contain explicit
type maps and a directory or Agent Plugins selector. It cannot inherit registered bundles or import
another definition. YAML aliases, anchors, duplicate keys, extra documents, and excessive structural
expansion are refused before publication. The document is content, never another registered
resource.

References in an imported definition are relative to that definition. In a Git definition, relative
paths such as `../skills/review` stay inside the same repository and resolved commit. Workstation
absolute/home paths, another repository, or another requested revision are refused. An imported
local definition retains ordinary explicit workstation and Git sources. The local wrapper can
compose independent bundles with ordinary inheritance and owner bundle selection.

Composition is discovery, imported explicit entries, wrapper effective explicit entries, later
selected bundles, then direct owner declarations. Each override replaces a complete entry within its
artifact type map and owning scope. Different-content replacements warn; identical content remains
quiet and retains its winning provenance.

## Import Agent Plugins content

Use `format: agent-plugins` with a local or Git directory containing root `plugin.json`. Agentworks
recognizes portable Agent Plugins 1.0.0 and 1.1.0 schema identifiers locally. It imports standard
skills from `skills/` and MCP definitions from root `mcp.json`; it does not install a native
marketplace plugin. Hooks and client-specific extension behavior are outside this import profile.

Portable `stdio` MCP entries support bare executables such as `npx` and `uvx`, contained `./`
commands without `=`, package working directories, and `${PLUGIN_ROOT}` / `${PLUGIN_DATA}` expansion
in arguments, environment values, and working-directory configuration. Capture never runs those
commands or their installers. Their runtime dependencies must already be available to the receiving
user. Unknown placeholders in arguments/environment remain literal values, not references to
workstation or target secrets. Package text is normalized to Unix line endings and opaque supporting
bytes are retained.

A stdio import captures its bounded package files, omitting only root `.git` control metadata from a
workstation package. Nested `.git` paths, links, submodules, and unresolved LFS pointers remain
errors. Native handling publishes the package and a managed launcher before registering it. At
runtime, the launcher creates a missing declared contained working directory; a regular-file
collision fails the server launch. Mutable plugin data is separate from owned package files and
survives restart and artifact-file cleanup. Existing native trust/approval policy still controls
running the server.

Portable `streamable-http` entries map to canonical HTTP. Non-loopback endpoints require HTTPS; user
information, URL fragments, and reference-shaped HTTP headers are refused. Imported HTTP headers
remain literal values. Legacy SSE, OAuth configuration, tool filters, hook execution, and
extension-defined runtime behavior are unsupported. Agentworks validates its supported import
profile strictly instead of claiming complete Agent Plugins client conformance.

## Declaring-file-relative addresses

Artifact source addresses and collection locations without an explicit absolute, home-based, or Git
address are relative to their declaring manifest's containing directory. Inherited entries retain
the parent document's base, while child replacements use the child's document. Changing the
command's working directory never changes that meaning. Authored spellings remain available in
declarations.

When upgrading declarations that previously relied on the command's working directory, rewrite their
relative paths to the manifest's location or use an explicit absolute, home-based, or Git address.
Stored instance overrides have no durable declaring file and require an explicit absolute,
home-based, or Git source. Agentworks refuses ambiguous stored relative sources instead of guessing
a historical working directory. A failed refresh preserves its saved capture and ownership evidence.

## Inspect collection membership

`agw artifact show` reports each selected collection and its recorded membership, including a known
empty or wholly overridden collection. Before a matching capture exists, membership is unknown. A
changed selector does not imply that its old captured artifacts were removed from the source.
Inspection shows definition/collection provenance, resolved revisions and metadata without fetching,
enumerating the workstation, displaying bodies, or resolving connection values.
