---
description: Understand feature activation, private environment and files, and setup repair.
index-order: 43
---

# Features

Use this guide to decide where harness-independent setup belongs, such as signing a command-line
tool in for an agent, and to understand what an activation's private environment and files protect.
The sections below come from the canonical features guide shipped with this package. Run
`agw resource explain feature` for the features this installation has and
`agw resource explain feature/NAME` for one feature's config.

Activating or removing a feature changes what the owner's next create or reinit does on its VM. Edit
a template's `features` map, or run a reinit, only when the operator's instruction covers that
owner; otherwise report what the change would do and leave it.

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="What a feature is" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Activating a feature" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="When features run" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Session features" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Feature environment" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Feature private files" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Files a feature keeps" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Emitted environment" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Emitted hints" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Repair and removal" -->

<!-- agw:include path="_guide_sources/docs/guides/features.md" heading="Inspecting feature setup" -->
