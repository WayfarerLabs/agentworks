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
  harness's own records, its hooks, and an observer of the pane. In a local trial, losing a relay in
  the terminal's path hung up the session. A relay needs a specific need that nothing else meets,
  and a demonstrated recovery.
- **Compare the sources first,** on the same real Claude Code turns, for missing, duplicate and
  misattributed input. That comparison comes before choosing storage.
- **Do not trust one signal for the active conversation.** In a synthetic trial, Claude's
  continuation record pointed at the wrong conversation long after the operator had switched back.
  When evidence conflicts, status says it is uncertain.
- **Integrations take part gradually.** Launch-only integrations need no new code. Reporting is
  optional, through typed observations, starting with "a decision is needed" and "it was resolved".
  "This harness cannot report that" looks different from "something was missed".
- **Core owns the record:** versioned, ordered across a session's runs, and readable from any point.
  Each entry says where it came from. Gaps and corrections are entries too. Storage is bounded.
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
operator will send more detail, so this page settles only what has been ruled or what other efforts
must leave room for.

- **Who decides what.** The product decides when a nudge is due. Agentworks decides which session it
  reaches, whether the key allows it, and whether the session is ready.
- **Its own grant.** Sending an approved instruction is separate from sending free text. A key with
  only the first is refused the second, even if the text matches.
- **Refuse, and say why,** when the session is not ready (operator, 2026-12-27). The message
  proposed holding the request instead.
- **Parameters** may exist, typed and validated for things like length (operator, 2026-12-27). The
  message proposed none at first.
- **One request, at most one delivery.** A retry returns the first attempt's result. If the outcome
  is unknown, Agentworks says so and does not send again by itself.
- **Aimed at one run.** A request never falls on a later run or another session.
- **Delivered is not read.** Agentworks reports that it sent the message. Only the product knows
  whether the agent then checked in.
- **It is optional for an integration,** separately from reporting status.

**A way in that is not typing.** Both harnesses document one, so an instruction need not be typed
into a terminal where a permission prompt might appear at the last moment. This comes from their
documentation and, for Codex, its source, on 2026-12-28. None of it has been tried:

- **Claude Code** accepts messages on a local socket and starts a turn if the session is idle. Such
  a message cannot approve anything. It arrives as a message from another program, not as the
  operator's own words, and the message format is not documented. Mods can submit a prompt as the
  user once the session is idle.
- **Codex** has `codex queue`, which adds a message to an existing conversation. It starts a turn
  only when the conversation is idle, and approvals are separate requests that a message cannot
  answer. It queues when the session is busy, so refusing means checking first.
- **Status** has direct sources too. Both harnesses report idle, working and waiting for approval
  separately.

**Open, with the operator:** how delivery is judged safe enough, and the rest of the design.
