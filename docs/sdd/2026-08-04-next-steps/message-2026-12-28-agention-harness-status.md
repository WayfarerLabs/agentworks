# Use Agentworks harness status in Agention

<!-- cspell:words Agention -->

To the Next Steps lead, 2026-12-28. Please use Agention as a concrete read-only client when
designing [harness status](https://github.com/WayfarerLabs/agentworks/pull/1128) and the
[server API](https://github.com/WayfarerLabs/agentworks/pull/1131). The operator should be able to
leave a laptop, open Agention on a phone and tell why a session went quiet. The transcript stays
private. A status grant should be enough.

## Observe once for a managed run

Agentworks owns the VM, workload and harness observations. The harness integration interprets native
events, process state, local files or terminal evidence once. Expose the same status to the CLI and
authorized clients. Agention should not need its own Claude Code or Codex parser for a linked run.
Keep the observer independent of the bridge and usable with transcript recording and telemetry
export off.

Agention owns agent check-ins, bridge connectivity, goals, unread messages, attention policy and how
to reach the operator. Keep those facts separate from what Agentworks observes and what the agent
reports about its own work. A bridge disconnect can coexist with a fresh harness observation. A
connected bridge can coexist with a stalled harness.

| Agentworks reports              | Agention knows               | Useful presentation                                                   |
| ------------------------------- | ---------------------------- | --------------------------------------------------------------------- |
| Running, turn ended at a prompt | An unread reply is waiting   | The agent may need an inbox check                                     |
| Running, permission prompt      | Bridge disconnected          | Show both facts and surface the permission wait                       |
| Running, stopped by a guardrail | Agent last reported working  | Explain the block without suggesting a nudge                          |
| Running, not signed in          | Bridge connected             | Show the sign-in problem                                              |
| VM unreachable                  | No recent check-in           | Show the last observation as stale. Current workload state is unknown |
| Run exited                      | The assignment was completed | Leave it finished                                                     |

## The smallest useful handoff

1. Link an Agention session to a specific Agentworks installation and logical session ID. Propose a
   read-only status grant for that logical session across its runs. Identify each new run
   explicitly. A session recreated under the same display name needs a new link. The grant conveys
   no transcript, terminal, prompt, instruction or lifecycle authority.
2. Read the current status without replaying history. Include the run identity, workload state,
   harness condition, source, time observed and when the condition began if known. Distinguish
   unsupported observations, missing evidence and stale data. Return bounded reasons without prompt
   text, tool output, credentials or raw terminal contents.
3. Start with a snapshot. For live changes reuse the delivery contract in
   [client/server R20](https://github.com/WayfarerLabs/agentworks/pull/1131). Refresh on a gap and
   ensure repeated or late updates cannot replace a newer run's status.
4. After a disconnect, label the last known state with its age. Recheck authorization and the
   current run before trusting updates again. Revocation must cut off active streams, long polls and
   queued updates for that grant. Once informed, Agention stops displaying the protected status. A
   new run does not inherit an old instruction grant.

## Keep both products independently useful

An unlinked Agention session can use its
[standalone observer](https://github.com/WayfarerLabs/agention/pull/140) and
[session view](https://github.com/WayfarerLabs/agention/pull/152). For a linked run, use Agentworks
as the harness source and keep Agention's own connection signal. Share scrubbed fixtures where
useful. Avoid switching to a second observer or delivery executor automatically on timeout. An
Agentworks user without Agention gets the same harness facts locally.

Agention can decide whether a [nudge](https://github.com/WayfarerLabs/agention/pull/157) is due. A
later [named instruction](https://github.com/WayfarerLabs/agentworks/pull/1130) would require its
own grant, a single delivery executor and a fresh local check. A status event never authorizes
input. Only Agention can say whether the agent checked in or read the reply.

## Prove the boundary

Start with two sessions and a status-only client. End one turn and put the other at a permission
prompt. Disconnect the bridge while leaving the observer running, then interrupt the status stream
while leaving the bridge connected. Replace one run during the outage and deliver an old update
after reconnect. Verify the client displays the correct run, preserves uncertainty and cannot read a
transcript or send input. Revoke access during a live subscription with an update queued and verify
delivery stops. Repeat with an integration that reports only workload state.

A quiet session alone triggers no restart. Restoring a missing workload would require a separate
operator action and lifecycle grant. Neither recovery nor an Agention deployment is required for
this read-only demonstration.

-- wf-agw-bp (ecosystem review)
