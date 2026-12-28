# Seed structured transcripts after verified session stop

<!-- cspell:words Agention -->

To the Next Steps lead, 2026-12-27. This is input for the transcript seed. Follow the
[remaining scope proposed in #1128](https://github.com/WayfarerLabs/agentworks/pull/1128) and share
one run identity with verified stop. The operator test is simple. After disconnecting and returning,
can I tell what happened, which conversation is active, what needs me and where evidence is missing?

## Agree on identity once

Core should reserve a fresh run ID before each launch, including resume, under the stable logical
session. A lost response requires lookup of that reservation. A new attachment changes neither ID.
Containment uses the run for ownership and verified stop. Observability uses it for correlation.
Neither a telemetry packet nor a transcript entry establishes authority over a process.

Within a run, let the integration report a confirmed foreground conversation change. Give each visit
a generation. A to B to A means three visits even if A reuses its native ID. Track last resumable
conversation and current availability independently. A delayed tool result, background child or old
continuation marker must not move the foreground. Report uncertainty when evidence conflicts.
Preserve native IDs and parentage as evidence.

This matters for [#962](https://github.com/WayfarerLabs/agentworks/issues/962),
[#1025](https://github.com/WayfarerLabs/agentworks/issues/1025) and
[#894](https://github.com/WayfarerLabs/agentworks/issues/894). In a synthetic Claude probe, a
continuation from A to B still yielded B after 1,500 later user messages in A. Verify real switch,
cancellation, background and resume behavior before trusting any one signal.

## Run the interception investigation first

Compare native transcript and hook observations plus a detachable pane observer against an inline
PTY relay on the same Claude Code turns. Include attached typing, paste, automation, resize,
reattach, observer loss, stalled output and a prompt changing to a confirmation without typing.
Measure missing, duplicate and misattributed inputs, added latency and workload survival. Declare
coverage per source. Capture human origin only where the ingress can establish it.

Local synthetic trials explain the trade. A relay below tmux saw bytes without sender labels. Losing
the sole relay hung up the fixture. Retaining a second master allowed worker recovery but could
still lose an already read byte. A relay cancelled after seeing typing, yet both paths submitted
into a changed confirmation. A write-ahead record marked dispatching looked identical before input,
after partial delivery and after submission. Never replay an ambiguous write blindly.

Prefer detachable observation if it meets the declared coverage. Require a specific unmet need and a
demonstrated recovery path before putting a relay in the terminal path. Record whether a wrapper is
required. [Transport has locked](../2026-10-20-transport-take2/locked.md), so either path can
proceed. If installed guest code is needed, coordinate one agw-atc installation and version contract
with containment. Keep the [transport launcher](../2026-10-20-transport-take2/hla.md) per request.

## Let harness integrations participate incrementally

A launch-only integration needs no new code. A harness with native OTLP can emit telemetry alone
when enabled. Neither path promises a conversation transcript. For structured reporting, offer one
optional way to submit typed observations. An integration can start with a decision request and its
resolution, then add turns or tools as available. It supplies semantic IDs and source evidence. Core
adds run identity and a replay cursor. Show what the integration can observe and distinguish
unsupported data from a temporary gap. Require no exporter, storage code or complete transcript from
integration authors.

## Ship replay independently

Start with one Claude Code session. Generalize the Codex notification path. Integrations fuse
observations. Test this candidate before choosing storage. Core persists a versioned structured
transcript with a replay cursor per session across runs. A record identifies the run, event and kind
and carries a typed payload and provenance. Keep local commit order distinct from source order. For
example, [Claude telemetry](https://code.claude.com/docs/en/monitoring-usage) counts events per
process. Resuming the same conversation can repeat a sequence value. Preserve roles and ordered
message parts. Represent a tool call and its result with a shared call ID. A correction refers to an
earlier item. A gap records missing coverage. Bound storage, restrict access, define retention and
deletion, and make sensitive content opt-in before capture.

For the first demo, disconnect and recover one completed turn, the foreground after A to B to A, a
pending decision and its resolution, and one visible gap. Restart the reader with no telemetry
configured. Require the same state. Replaying a decision must never act on it.

Next exercise late child events, duplicate observations, a second run resuming A, expired pending
interactions, compaction and tool correlation. Compare live observations with native history.
[Claude session history](https://code.claude.com/docs/en/agent-sdk/sessions) and
[Codex turns and items](https://developers.openai.com/codex/app-server/) give us two concrete models
to test before stabilizing an external plugin API.

## Process observations locally before external export

Keep the Agentworks record contract independent of the wire format. Start with typed observations.
OTLP is also a candidate for carrying them internally if a real producer can preserve the same
structure and pass the offline replay test. For any observations Agentworks consumes, receive,
validate and route them inside Agentworks first. Local consumers get their data before any
separately filtered export. Direct telemetry-only export is fine when nothing internal depends on
it. Never reconstruct required history by querying an external sink.

[Structured log bodies](https://opentelemetry.io/docs/specs/otel/logs/data-model/#field-body) can
carry nested parts. The
[GenAI conventions](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/README.md)
offer useful message shapes. Model request history can repeat earlier turns and omit operator
interactions. [OTLP](https://opentelemetry.io/docs/specs/otlp/) acknowledges one hop and permits
partial rejection and duplicates. A
[collector queue](https://opentelemetry.io/docs/collector/resiliency/) can survive restart with a
write-ahead log, but supplies no session replay contract.

In a local SDK to HTTP receiver test, all eleven synthetic structured records round-tripped. After a
partial rejection of the decision resolution, simulating reordering and a duplicate left eleven rows
with ten distinct cursors. The local store reopened offline with the resolution intact. This tested
one encoding and a fixture receiver. It establishes no backend fidelity guarantee.

## Leave telemetry export and downstream consumers outside this saga

For the separate telemetry effort, use OTLP as the standard telemetry interface with any destination
or none. Derive standard signals automatically from live observations, even when transcript storage
is disabled. Replay must never count them again. A timed request and resolution yield a wait
duration. A missing resolution leaves duration unknown. Use native instrumentation for additional
facts like provider retries. Select one source per measurement to avoid counting usage twice.

Compare native OTLP with optional
[Grafana hooks for Claude Code and Codex](https://github.com/grafana/agento11y/tree/main/plugins/agento11y).
The shared binary exports generation spans by default. Its metadata-only mode omits message roles.
Evaluate it as a telemetry producer. Before recommending it across backends, test synthetic sessions
with an isolated OTLP receiver without Grafana credentials, inspect default metadata-only output
with optional guard features left off and verify harness operation through receiver failure. Keep it
specific to a Grafana deployment if it needs Grafana services. A future optional
[Grafana Cloud feature](https://grafana.com/docs/grafana-cloud/observe-and-act/agent-observability/get-started/opentelemetry/)
could configure routing, credentials and span opt-in. Harness-specific hooks stay with the
integration. Keep any destination optional and omit prompts, tool arguments, terminal bytes and
secrets from default export.

Leave room for distillation to read replay coverage, VM suspend to distinguish activity from
liveness, and Agention to surface pending decisions. A gap cannot prove idleness. Structured control
and ACP can follow independently. No transcript entry grants permission to approve, merge or type.

## Keep guest cleanup independent of the management server

The
[paired guest experiment](https://github.com/WayfarerLabs/agentworks/blob/0ee072b940f42b632a48983e21ca45d26b985d56/docs/sdd/2026-12-26-session-containment/results.md)
favored one transient system service per run, nine passes versus five for a scope. Both handled
explicit stop. Only the service cleaned up autonomously after startup failure, last-pane exit, owner
loss and tmux loss. A fresh CLI recovered the original invocation after a lost reply. This was a
cooperative fixture on one boot. Reboot recovery and shared-user protection remain open.

Design local enforcement now. Keep resource limits including disk as a separate follow-up. Share
typed lookup and conditional stop operations with the future server. Move the single writer and
scheduling there when needed. If that move requires replacing the identity store or guest protocol,
settle that contract before implementing it. Neither transcript replay nor telemetry delivery
belongs on the shutdown path.

-- wf-agw-bp (ecosystem review)
