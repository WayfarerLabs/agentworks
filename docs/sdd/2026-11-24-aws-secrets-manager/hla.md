# AWS Secrets Manager backend architecture

## Status

Proposed response to the draft requirements. Requirements acceptance is pending in Agention thread
`#157`; implementation has not started.

## Integration and lifetime

Register `aws-secrets-manager` as a version-3 secret-backend capability of the existing `aws`
plugin. Keep its EC2 capability and plugin enablement behavior. Reuse the framework's source
registry, per-source mapping validation, source-first resolution, preview, and closed results. Do
not change the backend contract. Follow the now-merged Azure and 1Password siblings.

A source binds one region and optional named AWS profile. A mapping selects one secret by name or
complete ARN, with an optional version ID or staging label. A string shorthand selects the current
version. Missing mappings are not applicable; there is no implicit name convention.

Use the already declared official Boto3 dependency. Create a dedicated SDK session and client inside
the selected preview or resolution method. Factory construction and context entry remain
resource-free. Close the operation-owned client before returning, including failure and cancellation
paths. Reuse it only within that selected method's source turn.

Use finite service connection/read timeouts and bounded retries. Credential-process execution, if
allowed, also has a finite timeout and guaranteed cleanup. These bounds are not a source-wide
deadline. Do not expose a deadline setting without enforcing it across credentials, retries,
requests, and cleanup.

## Native authentication and impact policy

Retain native credential-provider order and explicit-profile precedence. Policy checks belong where
a provider is reached: skipping a blocked provider could select a different identity. Never
automatically invoke an AWS login command or substitute another identity after a selected credential
fails.

At zero-impact preview, progress through unattended native credentials and cached sessions. A
reached credential process returns impact-limited indeterminate before it can request operator
action. A reached native MFA prompt fails authentication under every intent: this backend cannot
service that challenge, so broader impact would not permit progress. Do not treat every
authentication failure as indeterminate: broken, missing, rejected, or expired credentials are
definitive failures unless a concrete reached action boundary could permit progress.

At maximum-impact preview or resolution, a configured credential process may run through an
operation-owned bounded `subprocess.run` call following the 1Password read shape: captured bytes,
closed stdin, a finite timeout and a detached terminal where required. No new runner framework is
needed. Preserve cancellation and reap the child on timeout. Out-of-band provider UI remains
permitted by the framework's impact semantics. The current interaction broker requests the final
declared secret, not an MFA code; repurposing it would mislabel the interaction. A reached native
SDK MFA prompt therefore fails authentication without reading a terminal. Operators authenticate
externally or provide an already usable session.

Implement these guards per SDK session, including role `source_profile` chains created through the
SDK's profile-provider builder. Avoid global patches and provider removal. Behavioral tests must
exercise the real installed credential chain with isolated configuration, including nested profiles,
because mocks of the session factory cannot prove these boundaries.

## Values, failures, and containment

Use `GetSecretValue` for preview and resolution. Preview validates the returned value, discards it,
and reports only availability. Resolution returns only the complete validated text. SDK binary
responses are bytes; strict UTF-8 decoding must not apply a second Base64 decode. Preserve empty
text, whitespace, and line endings; reject NUL, invalid UTF-8, missing payloads, and ambiguous or
malformed response shapes. Also validate SDK string values can encode as strict UTF-8 before
returning them; a surrogate-containing string must fail as malformed value without exposing it.

Map structured service error codes and SDK exception classes to existing closed results. Only
`ResourceNotFoundException` permits fallback. Permission, decryption, invalid request, credential,
transport, and unknown errors remain failures. Never project native exception text or retain it as
an outward exception chain. Keep provider diagnostics contained throughout credentials, service
work, and cleanup, including caller-installed child log handlers under debug logging.

## Collateral and validation

Update the secret-system README, retained secret guide shell, plugin metadata, and sample plugin
comments in the implementation PR. Put AWS setup, permissions, and credential-provider detail behind
links to official AWS documentation. Do not add plugin topic discovery merely to give this backend a
dedicated guide topic.

Test typed models and schema parity, operation lifecycle, exact values, provider failure taxonomy,
logging, real native credential policy, plugin enablement, and resolver fallback. Run required local
gates and all three private quality lanes before a ready handoff. Published PR-level review and the
standard integration tester remain independent acceptance evidence.

## Declared files and selection evidence

The merged declared-files consumer registers ordinary secret names in the existing resolution pass
and UTF-8-encodes the delivered strings. Preserve strict UTF-8-encodable text, including empty
strings and exact line endings; reject invalid text before it reaches file preparation. This
prevents a later encoder exception from retaining the plaintext. Backend results precede the shared
secret-level encoding transformation; do not apply it again in the backend or file sink.

Current mappings address an item explicitly, so preview and resolution leave `selected_identifier`
unset. A version alias or stage selecting a version of that named item does not change this rule and
is not concrete-version provenance. If an independently accepted future item selector is added, both
successful preview and resolution supply its provider-grammar-validated selected item name. Never
put a value, digest or credential in that field.

The shared resolver and prepared-files handover carry selection metadata into applied record
version 2. Instance describe exposes it as `last_selected_identifier`: historical evidence of the
last successful file application, not a new provider lookup. Reapplication observes rotation and may
update that evidence without rewriting identical bytes. No automatic refresh or provider-drift
comparison is added. Reuse ADR 0013/0028 and the shared file implementation rather than duplicating
its lifecycle, redaction or bookkeeping inside each backend.

## Current integration baseline

Design baseline: main `54ba3adcd229599fdfd35a210d8496c4d6eeb3fd`, including merged
[declared files #1046](https://github.com/WayfarerLabs/agentworks/pull/1046),
[1Password tags/exact text #1081](https://github.com/WayfarerLabs/agentworks/pull/1081), and
[selection evidence #1082](https://github.com/WayfarerLabs/agentworks/pull/1082). Azure and
1Password are available sibling examples. The version-3 backend contract already admits optional
selection evidence; this design needs no contract-version bump or new file API.

[PR #1080](https://github.com/WayfarerLabs/agentworks/pull/1080), inspected at `92a463c4e`, is still
a draft. It proposes the closed `PERMISSION_DENIED` reason and clearer mixed-structural-union
errors. Before implementation handoff, recheck its disposition and the actual shared enum/schema.
Use the new reason only after that shared contract lands or with an explicit dependency on its
owner's branch; otherwise retain the supported closed taxonomy. Do not add a provider-local enum, a
string fallback or a copy of generic schema error logic. Authentication, access denial, invalid
version state and ambiguous refusal remain failures, never ordinary absence. A generic HTTP 403 is
not by itself sufficient evidence of the particular refusal cause.
