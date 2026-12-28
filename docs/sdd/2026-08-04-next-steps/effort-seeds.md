# Seeds for transcripts and session instructions

- Status: saga-owned input, written 2026-12-28 by the saga lead
- Applies to: session transcripts and harness status, session instructions, and what client-server
  must leave room for

This is what the saga takes from two messages by the ecosystem review session, merged in PR #1127
and PR #1130. Those PRs hold the full text and the experiments behind it. Each effort's own
requirements take over once the operator accepts them, and this page then goes away. Rulings are in
`target-state.md`, and what a run is lives in the [run contract](run-contract.md).

## Transcripts and harness status

**The test.** After disconnecting and coming back, the operator can tell what happened, which
conversation is active, what needs them, and where evidence is missing.

- **Watch from the side.** Prefer sources that can come and go without harming the session: the
  harness's own records, its hooks, and an observer of the pane. In a local trial with a stand-in
  program, losing a relay in the terminal's path hung it up. A relay needs a specific need that
  nothing else meets, and a demonstrated recovery.
- **Compare the sources first,** on the same real Claude Code turns, for missing, duplicate and
  misattributed input. That comparison comes before choosing storage.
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

**A way in that is not typing.** Both harnesses document one, so an instruction need not be typed
into a terminal where a permission prompt might appear at the last moment. This comes from their
documentation and, for Codex, its source, on 2026-12-28. None of it has been tried:

- **Claude Code**
  ([cross-session messaging](https://code.claude.com/docs/en/cross-session-messaging), 2.1.224 or
  later) accepts messages on a local socket and starts a turn if the session is idle. Such a message
  cannot approve anything. It arrives as a message from another program, not as the operator's own
  words, and the message format is not documented.
  [Mods](https://code.claude.com/docs/en/plugins/mods/api) can submit a prompt as the user once the
  session is idle.
- **Codex** has [`codex queue`](https://learn.chatgpt.com/docs/developer-commands?surface=cli)
  (source read at 0.180.0), which adds a message to an existing conversation. It starts a turn only
  when the conversation is idle, and approvals are separate requests that a message cannot answer.
  It queues when the session is busy, so refusing means checking first.
- **Status** has direct sources too. Both harnesses report idle, working and waiting for approval
  separately.

**Open, with the operator:** how delivery is judged safe enough, and the rest of the design.
