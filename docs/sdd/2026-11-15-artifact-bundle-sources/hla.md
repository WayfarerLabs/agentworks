# Artifact bundle sources: high-level architecture

## Approach

Respond to the [requirements and operator rulings](frd.md) with one ingestion boundary in front of
existing normalization. Resolve source addresses, select component locations and capture each type
directory with the existing reader. Discover artifacts from those captured members. A
whole-directory layout is shorthand for the same per-type selections. Native integration facets
receive existing owner maps.

```mermaid
flowchart LR
    L["Workstation source"] --> R["Bounded source addressing and metadata"]
    G["Git repository, ref and subpath"] --> R
    R --> D["Select known type locations"]
    R --> B["Capture selected bundle definition"]
    R --> P["Read Agent Plugins manifest/profile"]
    B -->|Relative selections| D
    P -->|Supported component selections| D
    D --> A["Capture selected type directories and explicit content"]
    B -->|Inline entries| A
    A --> N["Discover and normalize canonical per-type maps"]
    E["Effective explicit bundle maps"] -->|Capture explicit overrides last| A
    N --> C["Existing owner capture, routing and integration facets"]
```

This diagram shows source processing, not scope propagation or persistence. Every owning scope can
select a named bundle; no source is intrinsically VM-, user-, workspace- or session-scoped.

## Relative references

A relative reference retains the base of the document that declared it, including through
inheritance. Project relative artifact references from each declaring layer before the existing
inheritance fold: local paths become file-relative source addresses; Git members retain their
repository, document directory and requested ref. Keep the authored registry row and its spelling
for declaration views. Projection is lexical and does not read artifact content or follow filesystem
links. Never flatten raw relative strings and then resolve them against the last child document. A
temporary extracted package path is not a durable workstation declaration base.

Use the existing workstation capture boundary and Git object reader. Git ingestion does not need a
working checkout or execute repository code. Resolve each repository/ref once per operation and read
its definitions, discoveries and relative members from those committed objects. Rewritten member
addresses reuse that operation's repository/ref cache; they must not resolve a floating ref again.
Explicit independent Git sources in workstation-authored declarations remain within those budgets.
The accepted self-contained import boundary prohibits a Git-imported definition from introducing a
second repository, reading workstation absolute/home paths, nesting another definition import or
using registry inheritance. Relative sibling paths such as `../skills` remain inside the same pinned
repository. Local operator-authored definitions retain ordinary explicit local and Git sources.
Source text is data: loading it grants no commands, resource registration or integration activation.

Phase 2 applies the same file-relative interpretation to artifact references in bundles and owner
templates, including the existing `artifacts.declare`. Their shared `ArtifactDefinitions` remains
explicit maps; only `ArtifactBundle` gains collection-source selection. Define the transition for
existing relative strings, stored instance overlays and declarations without a file base before
implementation. Preserve authored/reference provenance where normalization changes the resolved
view. There is no silent cwd fallback. The recorded operator rulings settle containment.

Local capture retains the existing reader's two-pass changed-during-read checks for each selected
directory. Discovery uses that immutable captured set, with no separate enumeration or race check.
Capture does not promise an atomic filesystem transaction across separate type directories.

## Discovery profiles

Keep explicit format selection rather than guessing from whichever files happen to coexist. A
single-type selection takes an artifact type. A mixed Agentworks directory expands the following
proposed layout into the same per-type discovery path:

| Location                  | Discovery and canonical name                                                                  |
| ------------------------- | --------------------------------------------------------------------------------------------- |
| `hints/*.txt`             | One hint per immediate file, keyed by filename stem                                           |
| `rules/*.md`              | One canonical rule per immediate file, keyed by filename stem                                 |
| `skills/*/SKILL.md`       | One complete standard skill per immediate child directory; directory and metadata names agree |
| `agents/*.md`             | One persona per immediate file; filename stem and metadata name agree                         |
| `mcp.json` or `mcp.jsonc` | All named canonical MCP entries; both present is an ambiguity error                           |

Use bounded reader metadata to validate the explicit root and distinguish proven absence of optional
fixed children. Select those locations before content capture, then capture each selected type
directory once and split its captured members by the table's patterns. Preserve link, submodule and
unsafe-member-path rejection, including `.git` members. Every selected blob counts, including
non-artifact neighbors inside that directory. Unrelated mixed-root locations are not captured. The
[LLD](source-ingestion-lld.md) specifies that metadata/absence boundary.

For text/persona files, discovery considers the documented extension and canonical filename shape;
ordinary neighbors such as `README.md` and `.gitkeep` are not candidates. A skill candidate is an
immediate real directory with `SKILL.md`; a directory without it is ignored as an artifact. Once
selected, invalid content or name/metadata disagreement fails canonical validation. Skill support
files belong to their skill, not to recursive artifact discovery. Links/submodules anywhere inside a
selected type directory fail the preceding capture, even in a non-artifact neighbor. An explicitly
selected missing directory is an error; missing optional locations in the mixed layout are empty
maps. A valid empty collection can retire its previously managed entries.

Agent Plugins is a separate import profile, not an alternative spelling for this five-type layout.
Its published version supplies fixed skill and MCP locations. Unknown extension content does not
become Agentworks rules, hints or agents by inference. See [research](prior-art-research.md).

## Authoring and composition

Retain the five explicit type maps. Propose one optional whole-source selector on `ArtifactBundle`,
capable of selecting a directory profile or importing a definition. Ordinary offline inheritance
resolves that opaque selector and the explicit maps without acquiring its content. Omission inherits
the selector, replacement replaces it completely and null clears it. Multiple collections compose
through existing ordered owner bundle selection; no second source collection or capture-time
inheritance fold is needed.

Capture expands the one effective selector, then overlays the effective explicit maps. Thus a
parent's explicit rule still overrides discovery when a child replaces the source; the child can
replace that explicit rule normally. This is deliberately different from folding discovered entries
under every unflattened inheritance layer. It preserves ordinary bundle inheritance without a
source-leaf exception. The existing map contract cannot clear a single inherited explicit entry to
reveal discovery; a child must replace that entry. The LLD must include this worked precedence case
and the exact source schema.

An imported document has the same five explicit maps and at most one directory profile: one type,
the mixed layout or the accepted Agent Plugins profile. Its discovered entries are overlaid by its
own explicit entries, then by the importing wrapper's effective explicit maps. It cannot contain a
list of source selectors. Imported registry inheritance and further definition imports are refused.
Changed-content overrides retain the existing warning and replacement provenance, including
intentional explicit overrides of discovery; no second collision policy is added.

Owner bundle selections append and deduplicate across inheritance; omission or an empty list
inherits, and null clears the inherited selection. Later selected bundles replace earlier entries,
then owner direct declarations apply. Clearing the direct maps is independent of clearing bundles.
Preserve complete-entry replacement, diagnostics and each reference's declaring base. Reject
ambiguous discovery rather than using traversal order as precedence. The local wrapper's resource
name remains authoritative; imported names do not add native prefixes or per-resource namespaces.
The source selector does not change the explicit-map override contract.

## Capture, state and inspection

Extend the existing bounded acquisition operation, not each harness adapter. Enforce member, byte,
storage, depth and time limits across the whole owner operation, including definition documents and
discovery. Set a definition-import depth limit explicitly. A proposed one-level import can select
directories and artifacts but cannot import another definition, avoiding a second dependency graph
and cycles. If nested definition imports are accepted instead, they require bounded cycle rejection.
Parsing a document never executes it or reads workstation paths supplied by a Git definition.

Only a successful complete normalized group replaces the owner's captured inputs. Existing applied
state then handles changed or withdrawn entries idempotently. Source acquisition failures preserve
the previous capture as historical evidence, not as a successful fallback.

Offline declaration identity covers known selectors, explicit maps and normalized declaring bases.
Imported definition bodies, resolved commits and discovered membership are capture evidence, even
when the imported definition is a local file. Changing a remote branch cannot change offline
identity without acquisition. Omit an unset source selector from the hashed payload to preserve old
fingerprints for unchanged inline and absolute declarations; the relative-path transition must
specify its identity changes explicitly.

Record each discovered member's own subpath through existing `ArtifactProvenance`. The normalized
artifact-group format need not change for discovery. Complete capture evidence also has to represent
empty or wholly shadowed collections and imported definitions, which winning artifact entries cannot
express. The [LLD](source-ingestion-lld.md) separates that core capture evidence from runtime
artifact inputs and specifies the corresponding envelope-version transition. Retain supported older
capture reads.

Inspection explains current selectors and recorded members without fetching or walking sources. A
missing capture has unknown inventory, not a known empty collection. A recorded member absent from
the explicit maps is not automatically a removed declaration. Report the collection's captured
membership and whether selection changed without claiming the current remote inventory is known. No
new strict ancestor-freshness gate is introduced.

Collection ingestion is not a requirement for producing an artifact. Direct declarations and future
feature emitters can use the same normalized maps without creating synthetic bundle resources.
Feature execution and dependencies remain outside this effort.

## Refresh

New VM/admin source content is captured by authorized `agw vm reinit`; agent content by
`agw agent reinit`. A managed session start/restart captures its own sources. Existing workspaces
have no artifact reinit: use supported recreation when their setup must change, preserving work
first. Descendant setup consumes existing ancestor captures and does not refresh them implicitly.
These operations retain their ordinary authorization and effects; inspection remains read-only.

## Plugin MCP delivery

The operator requires ordinary plugin MCP behavior, including `npx` and `uvx` stdio definitions.
Preserve package-relative executables, the default plugin-root working directory, explicit contained
working directories and plugin root/data placeholders. Capture the required package bytes without
running them. Carry validated package context with the canonical MCP content, alongside its
immutable members; ordinary explicit MCP declarations keep their current representation.

Native adapters choose receiving-scope paths using the same delivery context in collision checks and
registration. A small managed POSIX launcher can supply cwd and literal environment values uniformly
across harnesses. It quotes command/argument tokens and expands only the plugin placeholders; it
does not interpret a shell command from the manifest. Native approval policies still govern actual
MCP execution. Native VM facets retain their existing deferral; shell publishes the package as
files.

Use the existing artifact publisher and ownership state for package files and launchers. User and
workspace setup stage required files before publishing the native server entry; a skipped required
file prevents that registration. Retained or unaddressable registrations hold their exact supporting
file origins through the existing publisher until a later update or removal resolves them. Session
publication already precedes launch and keeps package files inside its private run directory.
Runtime-created mutable data has a stable owner-specific directory separate from those files and is
retained across package updates. File cleanup never recursively removes untracked runtime data.

## Accepted implementation contract

The [recorded rulings](frd.md#operator-rulings) settle self-contained imports, uniform file-relative
references and normal plugin MCP behavior. There is no remaining operator profile-choice gate. The
[LLD](source-ingestion-lld.md) gives the bounded ingestion and publication response.

The plan's phases remain working cuts within this SDD, not independent approval gates or an
automatic PR series. Complete the accepted overall scope on this feature PR unless a concrete
reviewability reason warrants a separate cut.
