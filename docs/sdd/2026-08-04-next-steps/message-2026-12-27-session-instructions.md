# Let a client request a named session instruction

<!-- cspell:words Agention -->

To the Next Steps lead, 2026-12-27. Please carry this use case into the client/server and transcript
designs. Keep delivery itself in a later structured control effort, outside the
[remaining saga scope](https://github.com/WayfarerLabs/agentworks/pull/1128). This complements the
[transcript proposal](https://github.com/WayfarerLabs/agentworks/pull/1127).

An operator replies from a phone after a coding agent has ended its turn. The agent checks its inbox
without a terminal visit. For a text-driven harness this starts a turn with a prompt. The operator
chooses its exact wording in advance. Agention can ask for the approved action without supplying a
single character of that prompt.

## One operation, two independent products

Agention owns unread state, timing, cancellation when the need passes and evidence that the agent
checked in. Its [monitoring](https://github.com/WayfarerLabs/agention/pull/140) and
[nudge](https://github.com/WayfarerLabs/agention/pull/157) proposals provide a standalone path. For
a linked run, the Agention bridge could act as an authenticated client of Agentworks. Choose one
delivery executor when linking. A timeout must never enable a second path through the bridge.

Agentworks owns run selection, grants and safe submission. The same operation could let a local
operator request a progress summary with no inbox service. A possible CLI is
`agw session instruct SESSION INSTRUCTION`. Keep the operation independent of Agention's protocol,
thread IDs and message bodies. No telemetry destination or transcript store is a prerequisite.

## Separate the two API scopes

The planned Agentworks API will have one scope for sending arbitrary prompts and a separate scope
for invoking named instructions. Grant Agention only the latter. Agentworks enforces that boundary
on every request. Reject a free-form prompt from Agention even when the text matches an approved
instruction. If instructions eventually have parameters, consider fixing their values in the
approved binding. Leave the parameter design open.

## What to leave room for now

- **Client/server.** Support a narrow operation on a specific existing run, with authenticated
  caller identity, revocation and lookup of an attempt after disconnect. A delegated client needs no
  shell, raw input, transcript access or general session control.
- **Run identity.** Leave room for a foreground visit within a run. The later delivery effort binds
  both. Returning from A through B to A is a new visit. Resume starts a new run. Never resolve a
  stale binding by name, start a replacement or redirect an old request.
- **Harness integrations.** Keep observation and safe submission independently optional. A
  transcript, OTLP activity, idle timer or pane image alone cannot authorize input. Leave
  observation-only integrations usable. No delivery method is required for the first plugin API.

## A candidate for the later effort

1. The operator inspects a named instruction's effective literal text, source and overrides. Bundles
   and plugins may supply definitions. Installation grants nothing. Pin an approved revision to the
   client and target. An override cannot silently replace approved text. Start without templates,
   substitutions, slash commands or caller-provided arguments.
2. For one unread event, Agention requests the bound instruction. An illustrative request is
   `invoke(binding, request_id, expires_at)`. The server resolves the binding and bounds the
   lifetime and rate. Only the approved text can reach the harness through this binding. Agention
   persists one opaque request ID per need, combines repeated notifications and reuses that ID for
   retries, status and cancellation. When the event is read, cancel any pending attempt.
3. Recheck the grant, expiry, target and live prompt at dispatch. Revoke or cancel before dispatch
   to prevent a pending submission. Defer when busy, drafting, in a dialog or unsure of focus.
   Require a harness mechanism that can condition submission on the intended prompt. If it cannot,
   report unsupported. Never erase a human draft or answer a permission question.
4. Record the attempt before submission. A retry with the same client and request ID returns its
   recorded state. Agentworks rejects reuse with changed parameters. A confirmed deferral with no
   input may be reconsidered while still due. If delivery may have happened, Agentworks reports
   uncertain and withholds replay. Agention must not mint a fresh ID for that need. Reconcile with
   the receiver where possible.
5. Report submission separately from check-in, reading and acknowledgment. Only Agention can attest
   to those inbox events. Record correlation and outcome without retaining terminal input. A nudge
   grants no authority to retrieved material and cannot approve or merge a PR.

## First proof

A synthetic relay cancelled after observing a draft. Both direct typing and the relay submitted into
a confirmation when the prompt changed without keystrokes. The same durable dispatch record remained
after interruption before typing, mid-draft and after Enter. These tests exercised fake readers.
They did not evaluate Agention's proposed observer or a live harness.

First prove one local instruction can target a real prompt safely, including concurrent typing and a
dialog appearing at the last instant. Then grant a disposable client just the inbox check. Verify
one submission and a separate check-in. Refuse an arbitrary prompt from that client, a second
instruction, a revoked grant and stale visits or runs. Drop the response after dispatch and retry
without a second submission. If the harness cannot satisfy that test, keep observation available and
delivery disabled.

-- wf-agw-bp (ecosystem review)
