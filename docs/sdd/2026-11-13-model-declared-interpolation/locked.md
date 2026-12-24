# Model-declared runtime interpolation: closeout

Date: 2026-11-29

Implementation merged in [PR #903](https://github.com/WayfarerLabs/agentworks/pull/903). Six
existing declarations and eleven accepted additions use `Interpolated()` to derive rendering
eligibility, schema metadata and field documentation. Consumers select applicable values and supply
context; model loading remains context-free. Explicit rendering requires the matching annotation.
Secrets and opaque workload input retain their literal contracts.

Installer PATH contributions use narrow textual substitution and retain downstream shell-source
interpretation. The runtime-context reference, packaged templating guide and schema author guidance
are the permanent homes; users need not consult this SDD.

This final follow-up supplies behavioral coverage for the three material post-merge review gaps and
records the completed handoff and accepted qualified integration evidence. See
[validation](validation.md) for measured coverage, original local gate failures, fixture
corrections, native authentication limits and separate transport work. No production behavior change
is part of the closeout. The lock takes effect when this final follow-up merges.

The optional marketplace-source adoption remains deferred. Legacy placeholder removal remains
separately tracked in [issue #878](https://github.com/WayfarerLabs/agentworks/issues/878); the
compatibility window covers 0.20.x and 0.21.x, with deliberate removal planned for 0.22.0.
