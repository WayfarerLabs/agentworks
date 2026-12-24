---
description: Select scoped agent content and MCP connections, and inspect delivery.
index-order: 45
---

# Agent artifacts

Artifact bundles supply hints, rules, standard skills, agents (agent personas), and MCP server
definitions without making producers depend on a particular harness. An owning scope selects bundles
or authors direct content with `artifacts.declare`; explicitly activated integration facets decide
native placement or defer to a later facet. For the scope/facet model, activation, environment, and
prerequisites, see `agw guide show concept-harness-integrations`.

Start with `agw resource explain artifact-bundle` and `agw resource sample artifact-bundle`. Use the
owning template's `resource explain` output for `artifacts.bundles`, `artifacts.declare` and
integration activation. `agw artifact show --help` lists read-only inspection selectors. Inspection
includes the chosen owner and its actual ancestors, including artifacts already handled upstream,
without showing bodies or fetching content. Recorded application is evidence of a past operation,
not current model context.

MCP application records registration only. It does not attest to authentication, a connection, tool
discovery or model use. Acquiring a source never executes its server. See the MCP format and native
support sections below before authorizing setup or native authentication.

<!-- agw:include path="artifacts/README.md" heading="Select an owner and a handler" -->

<!-- agw:include path="artifacts/README.md" heading="A minimal bundle and consumer" -->

<!-- agw:include path="artifacts/README.md" heading="Declare content at its owner" -->

<!-- agw:include path="artifacts/README.md" heading="Two concurrent sessions" -->

<!-- agw:include path="artifacts/README.md" heading="Composition and names" -->

<!-- agw:include path="artifacts/README.md" heading="Artifact formats" -->

<!-- agw:include path="artifacts/README.md" heading="Sources and refresh" -->

<!-- agw:include path="artifacts/bundle-sources.md" heading="Bundle sources" heading-offset="1" -->

<!-- agw:include path="artifacts/README.md" heading="Native delivery" -->

Native-home overrides for user artifact files must stay beneath that user's `HOME`. For example,
`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, or `GROK_HOME` can select another directory there. A user
artifact plan that would write outside `HOME` is refused before that integration changes settings or
plugins. Shared MCP registrations use a separate native role check: an unavailable or out-of-home
role leaves those MCP entries unhandled while independent setup continues. Session files use their
private run directory and, when explicitly enabled, narrowly owned native helper packages beneath
`HOME`. Codex/Grok home-skill discovery is shared with other sessions of that user.

Equal native names can coexist in separate scopes, where harness precedence applies. A deferred
artifact gets the original scope prefix, such as `vm-review`. Existing workspace placements keep
their prior names and new workspaces use the current naming rules. After an upgrade, check native
persona selectors for renamed placements. The Claude session `agent` selector uses the delivered
name, such as `vm-review` for a session-delivered VM persona. Artifact declarations keep their
canonical names.

Native preflight conservatively refuses relevant restrictions for new delivery in the configuration
files it inspects. Restrictions affecting existing ancestor placement warn without blocking session
launch, including when the session also supplies new artifacts. The check cannot verify that a later
native settings layer reenables an artifact, so new delivery through such a restriction is
unsupported even when the native tool would allow it. Inspect the effective native policy before
changing restrictions; the error does not establish that the tool itself disables the artifact.

<!-- agw:include path="artifacts/README.md" heading="Session workarounds" -->

<!-- agw:include path="artifacts/README.md" heading="Upgrade existing artifact setup" -->

<!-- agw:include path="artifacts/README.md" heading="Inspect before changing state" -->

Before reinitializing or recreating an owner, establish authorization for that operation and inspect
its current declaration and effects. Reinit can install, update, and remove owned files; workspace
recreation replaces a shared owner and needs its normal lifecycle review. If the requested setup is
not authorized, stop after inspection and report which owner needs a change. Reading this guide does
not authorize setup or running imported skill scripts.
