# Seeds for transcripts and session instructions

- Status: saga-owned input, written 2026-12-28 by the saga lead
- Applies to: session transcripts and harness status, session instructions, and what client-server
  must leave room for

This is what the saga takes from three messages by the ecosystem review session, merged in PR #1127,
PR #1130 and PR #1138. Those PRs hold the full text and the experiments behind it. Each effort's own
requirements take over once the operator accepts them, and this page then goes away. Rulings are in
`target-state.md`, and what a run is lives in the [run contract](run-contract.md).

## Transcripts and harness status

**The test.** After disconnecting and coming back, the operator can tell what happened, which
conversation is active, what needs them, and where evidence is missing.

- **A relay owns the harness's terminal** (operator, 2026-12-28): "The full solution here is a relay
  component that owns the harness' tty. This would be integral both to observing the state of the
  harness as well as shutting down user input when preparing to execute and executing instructions
  and other operations." The message had preferred watching from the side.
- **The relay must not make sessions fragile.** It sits in the path of every keystroke. In a local
  trial with a stand-in program, losing the only relay hung the program up, and a recovered one
  could still lose a byte it had already read. So it stays small, does no storage or network work in
  that path, and shows how it behaves when it crashes, stalls or is upgraded.
- **The relay sees bytes, not meaning.** The integration combines them with the harness's own
  records and hooks. Compare those sources on the same real Claude Code turns, for missing,
  duplicate and misattributed input, before choosing storage.
- **Do not trust one signal for the active conversation.** In a synthetic trial, Claude's
  continuation record pointed at the wrong conversation long after it had switched back. A late tool
  result or a background child must not change which one counts as active. How real switches,
  cancels and resumes behave is still to be checked. When evidence conflicts, status says it is
  uncertain.
- **Integrations take part gradually.** Launch-only integrations need no new code. Reporting is
  optional, through typed observations, starting with "a decision is needed" and "it was resolved".
  "This harness cannot report that" looks different from "something was missed".
- **Core owns the record:** versioned, ordered across a session's runs, and readable from any point.
  Each entry says where it came from. Core's own order is kept apart from the source's, whose
  sequence numbers can repeat after a resume. Gaps and corrections are entries too. Storage is
  bounded.
- **Replay never acts.** Replaying a decision does not make it again, and no entry grants permission
  to approve, merge or type.
- **No telemetry needed.** Transcripts work with no exporter configured, and never depend on reading
  history back from an outside service.

**Agention is the first read-only client** (PR #1138). The test: an operator away from the laptop
opens Agention on a phone and can tell why a session went quiet, with a status grant alone.

- **Observed once.** The harness integration interprets the harness's events, processes, files and
  terminal once. The CLI and every authorized client see the same status, so Agention needs no
  Claude Code or Codex parser of its own for a session Agentworks runs. It works with transcripts
  and telemetry export off.
- **Each product keeps its own facts.** Agentworks reports the VM, the run and the harness. Agention
  knows check-ins, its own connection, goals and unread messages. Neither stands in for the other: a
  harness at a permission prompt and a disconnected Agention can both be true.
- **A status answer** names the run, the workload's state, the harness's condition, where that came
  from, when it was seen and since when it has held. Unsupported, missing and out-of-date are each
  said plainly. Reasons are short, with no prompt text, tool output, credentials or terminal
  contents.
- **A snapshot first, then changes** through the server's change list. An old update can never
  replace a newer run's status. After a disconnect, the last state is shown with its age.
- **One status grant can cover all sessions** (operator, 2026-12-28), so a new session needs no
  extra step. The message proposed a grant per linked session; a fixed list of sessions can come
  later.
- **Revoking a grant** ends open streams and long polls, and drops what was queued for it.
- **A quiet session triggers nothing.** Restoring one is a separate operator action.

The proof: two sessions, one at the end of a turn and one at a permission prompt, watched by a
status-only client. Disconnect Agention, then the status stream, replace one run during the outage,
deliver an old update afterwards, and revoke access with an update queued. The client shows the
right run, keeps its uncertainty, can read no transcript and send no input, and stops receiving once
revoked.

**First demonstration,** with one Claude Code session: disconnect, then recover a completed turn,
the active conversation after switching away and back, a pending decision and its resolution, and
one visible gap. Restart the reader and get the same answer.

**Not taken:** the message makes sensitive content opt-in. The operator ruled that content is
recorded by default, with an off switch and the protections in `target-state.md`.

## Session instructions

The operator writes a message in advance. A connected product, such as Agention, can ask for it to
be sent to a session, without being able to choose a single character that was not approved. The
operator will send more detail, so the design waits. This page holds what is ruled and a starting
point.

**Ruled by the operator (2026-12-27):**

- **Refuse, and say why,** when the session is not ready. The message proposed holding the request.
- **Parameters** are typed and validated, for things like length. The message proposed none at
  first.

**Proposed by the message,** and accepted by the saga lead as the starting point:

- **Who decides what.** The product decides when a nudge is due. Agentworks decides which session it
  reaches, whether the key allows it, and whether the session is ready.
- **Its own grant.** Sending an approved instruction is separate from sending free text. A key with
  only the first is refused the second, even if the text matches. It needs no shell, raw input or
  transcript access.
- **Approval covers exact text.** It names one revision for one client and target. An override or a
  plugin update cannot quietly change what was approved, and installing an instruction grants
  nothing.
- **Checked again at the moment of sending:** the grant, which can be revoked, the request, which
  expires, and the session. How often a client may send is limited.
- **Not ready includes** a half-typed draft, an open dialog, and not knowing. A draft is never
  erased, and a permission prompt is never answered.
- **One request, at most one delivery.** A retry returns the first attempt's result, also after a
  disconnect. If the outcome is unknown, Agentworks says so and does not send again by itself. The
  product keeps one request ID for one need, and never makes a new one to get around that.
- **One way in.** A product with its own way to reach a session picks one when it is linked. A
  timeout never brings in the other.
- **Aimed at one run, and one visit to a conversation.** A request never falls on a later run, on
  another session, or on a conversation the operator has since switched to.
- **Delivered is not read.** Agentworks reports that it sent the message. Only the product knows
  whether the agent then checked in.
- **It is optional for an integration,** separately from reporting status.

**How it is delivered** is the terminal relay above: Agentworks turns the instruction and its
parameters into text, and the relay puts that text into the session. The steps proposed for one
delivery:

1. Hold the operator's keystrokes. Refuse if a draft, a dialog or a running turn is in the way.
2. Put the text in, and confirm from the screen that it reached the prompt and nothing else
   appeared.
3. Press Enter, confirm that a turn started, then release the held keystrokes in order.

Holding input removes the race with a person typing. A small one remains: the harness can show a
prompt by itself between the last look and Enter. The operator expected such a race (2026-12-28).
The saga lead proposes keeping it small and documenting it, rather than making it a gate.

**Other ways in, considered.** Claude Code's
[mods](https://code.claude.com/docs/en/plugins/mods/api) and
[local message socket](https://code.claude.com/docs/en/cross-session-messaging), and
[`codex queue`](https://learn.chatgpt.com/docs/developer-commands?surface=cli), can each start a
turn with any text, according to their documentation. None was tried. Each serves one harness, and
none observes the session or holds the operator's input, so they do not replace the relay.

**Open, with the operator:** the rest of the design.
