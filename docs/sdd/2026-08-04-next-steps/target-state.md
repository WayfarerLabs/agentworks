# Target State

- Status: North star, accumulating settled rulings
- Last updated: 2026-12-28

This document describes where Agentworks is going across this saga effort, synthesized from the
perspectives in `inputs/`. It is the target of these waves, not a forever vision: when
`current-state.md` agrees with this document and every child SDD is locked, the saga is done. Every
phasing choice is tested against these destinations, and individual efforts must not paint over
them. Settled operator rulings are recorded here with dates; a child SDD builds on these rather than
reopening them.

Vocabulary (operator ruling, 2026-08-08): this construct is a **saga**, replacing the earlier
"roadmap" term ("program" was retired 2026-08-05). A saga is a grouping of related efforts that
overlap enough to require coordination; the distributed-systems borrowing is deliberate, since
children commit independently and completely, intermediate states stay visible on `main`, a lead
orchestrates rather than locks, and the whole runs to its lock or is deliberately unwound.
Historical text in immutable records (checked ledger boxes, locked SDDs, the frozen starting-state)
keeps the old words.

## Remaining scope (operator, 2026-12-27)

The operator asked for the scope to be "really well defined", so that the saga can "just start
marching towards completion". This section is that definition. Where an older passage in this
document disagrees about what remains, this section wins.

The operator approved the list of efforts, what moved out, and everything quoted. The finer detail
under each effort is the saga lead's, and the effort's own requirements may change it.

The saga is done when an operator can walk away from running sessions, come back from any client,
see what happened, and stop any session with certainty, and when outside plugins have a stable
contract to build on. Seven efforts deliver that, followed by closeout:

1. **Features.** One `feature` capability kind with vm, user, workspace and session facets, with
   `feature/azure` as its first implementation.
2. **Declarative env.** Env applied per scope, with secret references. It gates the lock. The
   operator: "I see this an fundamental to features".
3. **Verified session stop.** Stopping a session ends every process its run started, or reports that
   it could not confirm that. It lands in two steps, and it owns the shared
   [run contract](run-contract.md):
   - **Reliable stop** for ordinary workloads, including detached children.
   - **Closing the escape routes** a malicious process could use to leave its run. One is known: an
     agent account can start a process outside its session's group with `systemd-run --user`. No
     document may claim protection from malicious processes before this step is done. The work
     closes a written list of routes, which the operator approves, and documents the rest as open
     (operator, 2026-12-27). The list should be comprehensive from the start. The operator expects
     it to grow substantially, some of it before this saga closes and much of it afterwards, so
     later additions do not reopen the step. The [run contract](run-contract.md) has a starting
     list.
4. **Session transcripts and harness status.** A persisted transcript with replay, for Claude Code
   first and Codex second. It records prompts, replies and tool output by default, with a visible
   off switch. A transcript can therefore hold a secret that a tool printed. The operator accepted
   that with protections (2026-12-27): agents cannot read or change stored transcripts, secrets that
   Agentworks knows are masked, and transcripts expire. The operator, and only the operator, can
   also rewrite a transcript to remove a secret. That tool should stay simple. Session status also
   grows to include what the harness integration observes. The operator's examples: running but at a
   permission prompt, running but shut down by a security guardrail, and running but not
   authenticated. This effort builds the relay that owns the harness's terminal, which the operator
   called integral both to observing a harness and to holding user input while Agentworks acts
   (2026-12-28).
5. **A first client-server release.** It must provide always-on operation, more than one client, a
   base for a UI, one owner of state, and "an API for scoped programmatic control". Agentworks
   assumes nothing about where the server runs. The operator will use an always-on machine of their
   own, but "we shouldn't assume anything. Users will have to figure that out for themselves."
6. **Session instructions.** A connected product, such as Agention, can have a message that the
   operator approved in advance sent to a session, for example to nudge one that has stopped. It
   cannot send text of its own. A session that is not ready refuses it and says why, and parameters
   are typed and validated (operator, 2026-12-27). The operator put this in the saga on 2026-12-28,
   having called it what "might be the single biggest culminating value". They will send more
   detail, so the design waits for that. [Effort seeds](effort-seeds.md) records what is settled.
7. **The external plugin API.** Destination 7, on the terms already recorded here. The saga lead had
   proposed moving it out. The operator: "let's put the plugin API back in".

**Moved out of this saga.** Each can become its own effort later, and nothing here may foreclose
them:

- The distiller. The agentic artifacts half of destination 6 has shipped.
- Structured control and the ACP projection, apart from session instructions.
- The universal event vocabulary beyond what transcripts need, and OpenTelemetry export.
- VM auto-suspend.
- Resource limits on sessions.

### The walk-away test

The saga lead proposes this as the test of the whole saga, run on live VMs before closeout:

1. From a laptop, the operator starts Claude Code and Codex sessions through a server, with a
   feature that signs in to a cloud and env that uses secrets. They close the laptop.
2. A session ends its turn, and another waits at a permission prompt. A connected product with a
   scoped key sees both, and can tell them apart. It sends the first an approved instruction, and
   the agent takes another turn. The same request to the second is refused with the reason.
3. From a second client, the operator reads what happened in each transcript, attaches, and carries
   on.
4. The operator stops one session. Every process it started is gone, and the other session is
   untouched.
5. The server is restarted. No session, transcript or reported change is lost.

Transcripts must also show honestly where they are incomplete.

### When each effort is finished

Each effort writes its own "Done when" before implementation starts. These are the least it must
include:

| Effort                         | Finished when                                                                                                     |
| ------------------------------ | ----------------------------------------------------------------------------------------------------------------- |
| Features                       | Its plan is complete, with `feature/azure` proven on a live VM                                                    |
| Declarative env                | Its plan is complete                                                                                              |
| Verified stop, step 1          | Real Claude Code and Codex sessions stop completely, on every supported guest or with a clear refusal             |
| Verified stop, step 2          | Each route on the list the operator approved is closed or documented as open                                      |
| Transcripts and harness status | A finished conversation can be replayed after its VM restarts, and status shows the operator's three examples     |
| Client-server                  | The "Done when" in its architecture passes                                                                        |
| Session instructions           | A key that allows only one approved instruction can nudge an idle Claude Code and Codex session, and nothing else |
| Plugin API                     | A first-party plugin works from its own package, using only the published contract                                |

**Closeout** still gates the lock. The test trim now belongs to the standing simplification loop,
not to closeout (operator, 2026-12-27). The 2026-09-14 ruling says closeout may wait on that loop
existing and being proven. Because the loop now carries the trim, the saga lead plans on closeout
waiting for that, though never for the loop to finish.

## The destinations

Destination 1 is the priority; the rest are not strictly ordered. Destinations 5 and 6 were
narrowed, and 8 and 9 added, by the 2026-12-27 scope above.

1. **An operator experience that scales with the surface.** Onboarding, capability discovery, and
   schema discovery are derived from the same registries, schemas, and samples the framework makes
   authoritative, so they cannot go stale, and every surface serves humans and agents alike
   (discoverable CLI, machine-readable output, shipped skills). The user perspective's
   skills-plus-CLI pattern is one investment serving all of these.
2. **One declarative resource model.** Registration-time Pydantic models are the single authority
   for validation, reference extraction, schema emission, samples, and describe surfaces. One decode
   frontend (YAML manifests), no lockstep twins.
3. **A capability framework that scales by kind.** A core-owned capability-kind descriptor replaces
   the per-kind switchboard, so adding a kind is a registration, not a coordinated edit across
   adapter tables, graph stamps, publishers, and snapshot logic.
4. **Harness integration as one identity with per-scope contributions.** VM, admin, agent,
   workspace, and session contributions are explicitly selected at their owning level, applied by
   their owning lifecycle, and never smuggled through session operations.
5. **The session event stream as a platform.** This saga delivers its first consumer, transcripts;
   the rest of this destination is direction for later efforts. Every integration fuses its best
   available sources into one Agentworks-owned, best-effort event vocabulary. Transcripts, live
   frontends, ACP, structured control, audit sinks, the distiller, and the VM auto-suspend idle
   signal are all downstream consumers of that one representation.
6. **The memory-learning loop.** This saga delivered the artifacts layer; the distiller moved out.
   Learnings flow out of sessions over the event stream, a high-trust distiller curates them across
   all sessions and agents, and the agentic-artifacts layer (rules, skills, hooks) is the reviewed
   write-back path into future sessions. This was present as "distillation" in the harvested
   harness-transcripts FRD (`inputs/harness-transcripts-harvest.md`), was dropped in the
   observability reframe, and is restored as a first-class consumer. It is why the event vocabulary
   must stay analysis-friendly and Agentworks-owned.
7. **A stable plugin boundary, last.** External plugin promises come only after the internal
   contracts (descriptor, schema, scope participation) have been proven by first-party use.
8. **A session stop that can be trusted.** The operator can stop one session completely without
   disturbing another, and can tell confirmed cleanup from an interrupted attempt.
9. **Agentworks as a service with clients.** A server owns state and runs operations, so work
   continues with no client connected and every client sees the same thing.

## Settled contracts and rulings by area

### Operator experience (destination 1)

Plan A for onboarding: the operator's existing vanilla workstation harness drives setup, consuming
harness-specific plugins or marketplace entries published from the Agentworks repo. The onboarding
agent deliberately sits outside Agentworks (a managed agent must not modify the system it runs in),
so the agentic-artifacts layer is not the delivery path for onboarding skills. Onboarding is
idempotent and rerunnable, and conspicuously consent-first about examining the operator's machine:
Agentworks itself never probes, the agent does (instructed by guide content), and `agw` supplies
non-probing verification of configured state. The repository README leads with a single copy-paste
bootstrap block addressed to the agent (install from PyPI, run `agw guide`), a first-class
zero-plugin path beside the plugins, which are kept primarily for advertising and discoverability
(operator rulings, 2026-08-06). Discovery and schema help are derived from registries, schema
emission, live samples, and describe surfaces so they cannot drift.

The teaching surface (operator rulings, 2026-08-05): `agw guide [topic ...]` serves skill-shaped
markdown for agents and humans alike, blending static authored content with dynamic content from the
live system. Topics span resource kinds (with live instance lists), specific resources, capability
implementations, and `concept-` prefixed meta topics (collision-free and discoverable by
completion). Output is markdown only. Every kind, implementation, and plugin contributes its own
topics through one generic contract, with built-in content living beside the kind it documents, and
contributed content is data rendered through declarative content blocks (a closed, core-owned block
vocabulary, not a template engine), never code, against a pared-down, read-only projection of the
resource graph anchored by `me` shorthand (the resource the topic documents), with rendering
side-effect-free. The published harness plugins reduce to thin bootstraps (install, disclose, run
`agw guide`), which makes cross-harness parity structural. The command is named `guide`, not
`skill`, reserving the skill noun for the artifacts layer (destination 6's rules, skills, hooks).
Reference surfaces (describe, schema, samples) and the teaching surface render the same underlying
sources: wave 2 owns the sources and the reference surfaces, the onboarding child owns the guide. A
live example of the artifact need (operator observation, 2026-08-05): this workspace authenticates
GitHub through a custom git credential helper serving fine-grained PATs by full HTTP path,
environment knowledge an agent currently must be told in conversation; a feature provisioning such a
helper should emit exactly that fact as a skill.

**Ruling (operator, 2026-08-12):** `agw guide` with no topic becomes a **trail sign** that points at
the topics rather than teaching, and the onboarding walkthrough it currently carries (the
source-review offer and the rest) moves into a dedicated onboarding topic. The same round takes
whatever other simplifications the onboarding and discovery track has accumulated; the operator's
own reading is that earlier phases of that effort landed tech debt while unattended. Shipped
2026-08-15 (PRs #519 and #537).

**Ruling (operator, 2026-08-17, the derived index and grammar-native guide; gates 0.14.0):** the
guide's no-topic response derives from the shell catalog instead of a hand-maintained tuple, and the
guide's final public grammar is `agw guide` (the index), `agw guide list`, and single-topic
`agw guide show TOPIC`, with no direct or variadic compatibility alias. Direction arrived in the
onboarding child session (its FRD, HLA, and LLD record it at PR #593 head `1d31beab`), with the gate
and scope confirmed through the saga lead's authenticated channel. A reserved `_index.md` shell
renders first, followed by ordered ordinary concept metadata (an optional bounded `index-order`
frontmatter features concepts; generated exact release-note topics stay listable but outside the
omitted-concept count), all still static and package-only with no config, runtime state, registry,
or release-history loading. This supersedes the 2026-08-12 trail-sign ruling's shipped
fixed-destination response (the catalog-free rendering of PRs #519/#537, later the corrected model's
shared destination tuple) and, in the onboarding effort's own record, the shells FRD's acceptance
that the no-topic path loads no shell catalog; the trail-sign intent (point, do not teach) survives
as `_index.md`'s content, now owned like any other shell. **This work gates 0.14.0**; the release
does not ship the retired guide grammar.

**Ruling (operator, 2026-08-17, the simplification pass no longer gates 0.14.0):** superseding the
2026-08-16 gate ruling below, the pass's remaining work (the sweep's execution, the gcp dedup, the
reassessment, and the lock) continues on its own merits but does not gate the release. The
distinction the operator drew: the remaining sweep estate is repository-internal test quality,
invisible in the shipped artifact, while the release's real gates are artifact-facing (the guide
grammar above; the changelog repair in issue #589). This also resolves `phasing.md`'s
test-consolidation soft gate, which the superseded ruling had subsumed: the operator's call is cut.
Separately, the operator holds a personal edit pass over guide content and website wording before
the cut; it rides the operator's own hands and needs no gate, since the operator cuts the release.

**Ruling (operator, 2026-08-17, markdown concept shells):** the guide's retained typed model is
replaced by auto-discovered Markdown concept shells, confirmed through the saga lead's authenticated
channel after the onboarding effort's design checkpoint (PR #580). One Markdown file per ordinary
`concept-` topic with required description frontmatter defines the catalog; the only additions to
ordinary Markdown are balanced agent-only fences and one bounded inert import of a uniquely named
section from the installed first-party package tree (whose named consumer is the packaged canonical
root README, carried through one Hatch build-hook lifecycle with repository-relative links and
images mapped to fixed GitHub URLs); there are no variables, loops, conditionals, live projections,
or template engine. Shells are static documentation: a subsequent same-day operator direction in the
child session removed the initially sanctioned `resource-kinds` and `resource-list` projections and
their entire state-loading and degradation subsystem, so anything live is command-owned and the
guide points at it. Typed guide blocks, actions, consent and evidence replay, the onboarding
assessment, and manual contribution registration are removed. Three older sentences are superseded
with it: the 2026-08-15 survey disposition's projector-parity clause served an assessment this
ruling removes and is discharged (the projector shipped with PR #556 and dies with the shells
cutover); the plugin-topic-namespacing sentence under the capability rulings no longer describes a
shape wave 8 inherits, since plugins do not contribute shells in this format version and a plugin
contribution API is out of scope; and the survey disposition's raw-aggregation principle now stands
without exception, the guide carrying no live composition at all. The consent posture survives the
machinery: guide text instructs and never authorizes (the effort FRD's R5 restates it over the new
surface), structural shell defects stay nonzero as repository defects, and with no live loading the
environmental-degradation surface is gone rather than failing soft. This supersedes the typed-block
and action-record retention in the 2026-08-05 teaching-surface rulings and the 2026-08-15 rubric's
"action records" keep clause; the corrected-guide-model ruling below otherwise stands (one catalog,
presentation-only modes, the few-line bootstrap). The 2026-08-16 corrected guide model shipped first
(PR #579, merged 2026-08-17), satisfying its 0.14.0 gate; no gate is minted here for the shells
implementation without separate operator direction.

**Ruling (operator, 2026-08-16, the corrected guide model; gates 0.14.0):** hands-on testing in the
operator's real environment found the shipped guide badly over-indexed on agents: the human trail
sign exposes two destinations while the agent trail sign exposes seven that are plainly useful to
humans, eight core topics carry separate agent-contract files, and the "simple" copy/paste bootstrap
prompt is 23 lines of defensive specification. The corrected model, proposed by the onboarding lead
and adopted by the operator: one topic catalog for everyone; human and agent modes show essentially
the same destinations and differ in presentation, never in access to ordinary information; one
agent-specific assistance topic explains how an external assistant behaves; individual topics carry
a short agent note only when genuinely necessary; and the bootstrap prompt shrinks to a few lines
that install the CLI and point at `agw guide --agent`, which is itself the specification. This
supersedes the 2026-08-12 trail-sign ruling's destination asymmetry (the trail-sign form itself
stands). The operator's words carry the bar: "I'd be embarrassed to ship this. It has to be included
in 0.14. This should all end up dramatically simpler." The onboarding child owns the work, and
0.14.0 does not ship without it.

The operator supplied a worked example of the agent-hint species and directed it recorded, since the
miss was large enough that everyone should know the intended shape (the wording may drift; the shape
may not). For VM platforms, the onboarding journey's agent hint should run along the lines of:
"Check out the available platforms and offer to guide the operator through a discovery and
configuration process, first determining which platform(s) they want to use, and then walking
through the configuration options to create actual sites." The operator expects roughly a dozen
journey hints of this species across the guide, developed by the onboarding effort, not just this
one. The saga lead's placement note, advisory: a hint of this shape describes a journey across kinds
and so belongs to the onboarding topic's agent note rather than being sprinkled per kind, which is
how the "only when genuinely necessary" clause and a dozen journeys coexist.

**Superseded (operator disposition, 2026-08-20, delivered through the onboarding session's
authenticated channel and published by that effort's lock, PR #615):** the roughly-dozen-hints
expectation is retired. The current sparse agent-only content is intentional: general posture stays
centralized in `concept-assistant-agent`, and other topics add agent-only context only where a
journey genuinely needs it. The worked example above stands as the species description for any hint
that is written, not as a quota. The onboarding effort locked against this disposition rather than
against the earlier expectation; a lead reading the paragraph above must read this one with it.

**Ruling (operator, 2026-08-16, the simplification pass gates 0.14.0):** the pass's remaining
deletion work, the assertion sweep's execution and the gcp fixture dedup behind it, plus the pass's
reassessment and lock, complete before 0.14.0 ships. The operator's rationale: "I don't want to
start really sharing this repo with a bunch of obviously shit code." This hardens and subsumes
`phasing.md`'s test-consolidation soft gate, whose carrying vehicle the sweep already is. Follow-on
efforts the reassessment proposes do not inherit the gate; the pass closing does.

**Ruling (operator, 2026-08-15, the guide-value rubric):** guide content earns its place only by
conveying concepts or higher-level synthesis not available from a single CLI command. A guide block
whose content is one command's output wearing guide clothes is removed, and the guide points at the
command instead, signpost-style all the way down. Kept by the rubric: `concept-` topics, the
onboarding sequence and adoption assessment, the agent contract, and action records with their
consent boundaries and refusal alternatives. The rubric executes survey-first: a read-only inventory
classifying every guide block with machinery consequences priced and reviewed before anything is
removed. If the survey finds the cuttable surface small, keeping it is an acceptable answer.

**Survey disposition (operator, 2026-08-15):** a raw aggregation of several command outputs is not
higher-level synthesis. The reviewed survey found 59 fixed blocks to keep and 141 to remove, plus a
dormant kind fallback and every runtime resource topic. Remove the full cut set in one effort after
corrected PR #548 rather than coordinating current-owner and future-owner phases. The onboarding
effort owns the combined content and directly orphaned machinery deletion as a one-time exception to
the ordinary content-versus-machinery boundary. A smaller projector with behavioral parity must
serve the retained onboarding assessment before `_dynamic_topic` or generic `GuideView` leaves.
Temporary loss of guide copies is accepted on unreleased `main`: `resource describe-kind` and
`resource describe` provide partial interim ownership, while the CLI grammar child lands the settled
`resource explain` and `graph show` destinations. This does not relax the release gate; 0.14.0 MUST
NOT ship until the CLI grammar rewrite restores those command surfaces.

**Ruling (operator, 2026-08-15):** `resource describe` is removed pre-0.14. Its relational facts
move to the grammar child's `graph` namespace; no generic replacement card is created. This retires
the A-or-B previously recorded in the ledger. The one shipped spelling requires the operator's
deprecation-runway waiver, pending on PR #491.

### Declarative model (destination 2)

Adopted from the declarative-schema effort as fixed input: the model-as-authority contract, the
two-walker split (a total, never-raising reference extractor plus a field-documentation walk), the
tagged-union capability config discriminated on `name` and assembled per kind at the
post-registration boundary, the error-framing bridge, and validation on effective (merged) config
keyed to the finalize fold. Phase 2 executes through the descriptor, not ahead of it.

Four doors stay open for per-instance configuration and the future living graph: source-agnostic
reference extraction, a general layer-stack merge rather than a template-only chain, graph
post-finalize immutability staying a registry/fold property rather than a model-layer assumption,
and one instance-state store designed once for instance specs, integration applied-state, and
artifact ownership records (three perspectives converge on that store).

**The variant-modeling contract** (operator rulings, 2026-08-07 and 2026-08-08) has three tiers.
First, config variants are explicit shapes: a genuine mechanism choice carries a discriminated union
on a string `Literal` discriminator (spelled `mode` on today's action-named fields; the README's
grammar rule governs the key), one arm per required-field shape (the discriminator tracks shape, not
concept), the union field named for what it selects (sibling capabilities may diverge, as `auth`
versus `placement` do), and new variants added as arms, never by pre-grouped mechanism awaiting a
consumer; when distinct required-key shapes discriminate themselves, an untagged structural union
emitted as plain `oneOf` is the sanctioned selector-free form. Second, anything that decides whether
a secret reference or resource edge exists must be model-visible to the walkers: extraction reaches
exactly what validation can select, a union may default only to the mode its omission historically
selected (never a new arm), and extraction reads declared defaults as if written so a defaulted
choice is graph-visible exactly like a written one. Third, cross-field validity among plain config
fields, where the combination touches no graph edge (mutual exclusions, dependencies), may be
enforced by validators failing loudly at load with the emitted schema under-constraining there; wave
2's soundness rule, that the schema must never reject what the loader accepts, sanctions exactly
that under-reporting.

Three tests precede any restructure. First, try dissolving the constraint by giving the forbidden
combination a meaning; one dissolution is ruled (operator, 2026-08-08): install-command entries
accept multiple test predicates with AND semantics, the install skipped only when at least one test
is declared and every declared test passes, so with zero declared tests the command always runs, and
previously invalid documents become valid, a pure widening. Second, the common spelling must not get
heavier; defaults, scalar shorthands, and untagged structural unions are the mitigations, and a
restructure that makes the common case more verbose fails its own test. Third, weigh who is actually
affected against what the payoff buys; an editor-validation gain does not justify heavier manifests
for everyone. Permanent homes: the complete rule in `cli/agentworks/capabilities/README.md`, the
extraction invariant in `schema/extract.py`'s docstring, the default posture's reasoning at the
union sites themselves; the retirement pattern for old shapes is the exact-rewrite hard error plus
the upgrade guide.

Two companion rulings (operator, 2026-08-08): **secret sources are simple KV stores with shared
config**; creation specifications (a minted credential's scopes, repos, permissions) belong to the
consuming capability's domain, never the source or per-secret mapping, so credential minting models
as a git-credential variant. Consequently **git-credential joins the variant contract before the
0.14.0 cut**: a one-arm union restructure (defaulting to the stored arm per the omission-history
rule, with the scalar shorthand as the stored arm's spelling) so minting later lands as a purely
additive arm. Executed: PR #455, merged 2026-08-08.

### Capability descriptor (destination 3)

A core-owned, typed capability-kind descriptor registered once per kind, from which graph stamping,
plugin registration, row publication, inspection, and consistency checks derive. Kinds remain
core-owned; domain operations remain on each kind's interface. The descriptor owns the config schema
contract and the per-kind tagged-union assembly.

**Secret backends are ordinary capabilities, full stop** (operator mandate, 2026-08-05). They live
in the `capabilities/` tree on the shared capability contract, and the descriptor work is free to
massage the base abstraction to make that true; the backend/source split is the mechanism for the
mandate, not an exemption from it (backend parallels `vm-platform`, source parallels `vm-site`). The
one piece the descriptor design must address deliberately is lifecycle layering: secret resolution
runs upstream of every other capability's runup, so a source's own lifecycle sits one stage earlier,
and a source's config must not depend on secrets served by another source unless the active chain's
ordering is explicitly promoted to a resolution order.

### Secrets (destinations 2 and 3)

The two-level `secret-backend` / `secret-source` model: a source exposes KV secrets and maps to one
backend with that source's config; per-source mapping to multiple backends is not required. The
settled reference shape (operator, 2026-08-05) is the synthesized-source model: every per-secret
reference names a source, and zero-config backends get synthesized sources under their current names
(`env-var`, `prompt`) so the simple case keeps its current spelling with only one concept in the
model. Direct backend references hard-error in 0.14 with the exact rewrite (operator ruling,
2026-08-08, superseding the earlier deprecated-compatibility-path posture): no warn window, because
prompt and env-var spellings cross unchanged through their synthesized sources and the affected
surface is effectively the operator's own onepassword config. The resolution API evolves in the same
effort: typed per-secret outcomes, explicit failure categories, policy-aware interaction
requirements, timeouts and cleanup, and bounded-lifetime source clients. The simple case must not
get more verbose.

**Non-TTY secret resolution (open problem, 2026-08-18, from the onboarding-run field evidence):** an
operator-approved, ready secret source is unreachable from a non-TTY caller: the field run's agent
could not resolve through the configured 1Password source and completed the run by resolving the
value itself with `op read` and handing it in through the env-var source, routing around the
configured source and its approval flow. (The env-var source itself is a supported named-secret
workflow per ADR 0013; the problem is the unreachable configured source, not the mechanism the
workaround used.) Two solution attempts (a generalized `--allow-interaction` flag, then an
interaction-channel split attempted as PR #608) were abandoned unmerged by operator direction; the
problem restarts from its statement alone in `task-2026-08-18-non-tty-secret-resolution.md`, with no
solution shape carried over. The restart runs as a new child SDD adopted into this saga (operator
direction, 2026-08-19), seeded by that problem statement.

**Workload-gated config issues (operator ruling, 2026-08-18, same evidence):** config problems are
classified by the fact, not by the commands that tolerate them. A workload-gated issue is one that
only matters when something provisions or interacts with a workload (today's one member: operator
SSH key files missing from disk, a filesystem fact rather than config shape); the loader records it,
one `load_config` parameter says whether it is fatal (default) or warn-only, and the read-only and
diagnostic commands pass warn-only. No severity taxonomy is built until a second class member
exists. Shipped as PR #604; the use-time refactor that retires the parameter is issue #603.

**Instance model and its storage (operator rulings, 2026-08-08 and 2026-08-19):** the database
evaluation, a light repository layer, instance applied-state, CLI instance-spec overlays, and
resolved-spec surfaces are one push rather than four, since they are one data-model arc from
declared spec through overlay and resolution to what was actually applied. The storage work is
assessment-first, and the repository layer is "something in that direction, not full ORM": its shape
is judged by the queries its consumers actually make, never by generality. Seeded as the
`2026-08-19-instance-model` child, which walks through the four open doors above rather than
reopening them; its store contract is what wave 4's applied-state slice depends on.

**Doctor's treatment of an indeterminate secret preview (open operator decision, 2026-08-24):** the
`2026-08-18-secret-preview-contract` lock maps `indeterminate` to WARN, stated in that SDD's
`operator-surfaces-lld.md` and pinned by a checked plan deliverable. PR #644 proposes OK with the
hint suppressed, on the reasoning that doctor deliberately declines operator interaction so
uncertainty caused solely by that ceiling is expected health, and a warning nobody can clear teaches
operators to ignore warnings. The lock is in force and no amendment is recorded, so the reversal
needs the operator's ruling; `check-locked-sdds.sh` structurally cannot catch this shape, because it
guards edits _to_ locked artifacts rather than code contradicting one, and its green must not be
read as coverage.

The merits are separately unresolved, and the saga lead's finding is that the flat mapping cannot
express what is needed: `prompt` returns `indeterminate` only after ruling out a block, so a TTY
genuinely exists and OK is honest, while `onepassword` returns it _before attempting any read_
whenever impact is `NONE`, app authentication is `operator-action`, and no unattended mode is
ambiently detectable; with a service-account or Connect configuration it proceeds to a real read.
Both emit the same reason code, so OK for the second reports health for a secret nothing ever
checked. Recommended shape if the operator reopens the decision: split `IndeterminateReason`, today
a closed core-owned enum with one member, so "would ask at command time" and "declined to look" are
distinct; the prompt case becomes a clean OK and the provider case keeps its actionable hint. That
resolution would also remove the need for the generic doctor-notes mechanism #644's later round
added to convey what suppressing the hint had hidden, which is why display machinery should wait on
the ruling rather than accrete ahead of it.

### Harness scopes (destination 4)

One registered integration identity with per-scope participation (operator simplification,
2026-08-05, superseding the earlier facet framing; see `scope-participation-contract.md`). The
integration API carries one init method per facet (vm, user, workspace, where `user_init` runs for
the admin during VM init and for each agent during agent init) alongside the session `start`, which
takes a launch intent rather than pairing with a separate resume, called by the per-scope
orchestrators at the end of each setup pipeline: core first, then features in declaration order
receiving env-to-date, then integrations receiving the scope's completed env plus its local
artifacts and the applicable inherited artifacts still deferred for that integration (the 2026-09-06
artifact-delivery ruling below; the filtering applies at every facet, not only at the session).
Templates at each owning level select their integrations and may attach per-scope config, which is
ordinary capability config belonging to the consuming resource, validated one blob at a time against
the chosen facet's schema (`config_for(facet)`, where a facet is the level a capability is driven
at: vm, user, workspace, session; core owns the scope-to-facet mapping, and per-facet config is a
harness-integration specialty, not framework machinery; `config_for` already exists as the declared
hook, and what wave 4 adds is its facet argument). Scope discipline is trust-based: core does not
enforce harness behavior; code review and testing gate system plugins, and wave 8's
distribution-trust model gates external ones. Sessions receive all ancestor env, and the integration
owns hoisted representation, deduplication, and double-provisioning avoidance (isolation, not
security); artifact delivery follows the 2026-09-06 ruling below rather than env. Session operations
diagnose upstream gaps but never repair them. Artifact conduct is conventional: smallest ownership
unit, no silent overwrite of repository or generator-owned content, applied state recorded, drift
reported. The Claude-specific template fields (`claude_marketplaces`, `claude_plugins`) migrate into
the Claude integration's user-facet config, which admin and agent share. Rulesync informs the
artifact design but is not a runtime dependency.

**Artifact delivery (operator, 2026-09-06).** Artifacts do not follow env. A session receives
accumulated ancestor env, but only the artifact payloads still deferred for its integration and
resource path; anything already handled upstream does not reach it. Agent artifacts are three typed
kinds, hint, rule, and skill, on a reduced Rulesync model, with native placement at the defining
scope as the ordinary case. An integration returns what it defers, with a reason for each, and
omission from a successful result means handled; there is no separate acknowledgment ledger. An
entry still deferred at the session facet must receive an explicit disposition; silent loss is never
one. Whether it blocks launch or is treated another way is deliberately open (operator, 2026-09-07)
and belongs to the artifacts successor SDD, which supersedes the earlier single-enforcement-point
wording recorded here. (Settled 2026-10-31: reported, never blocking; see the facet independence
ruling below.) Core attaches immutable origin metadata (owning scope, resource identity, producer),
and a facet is derived from core's fixed mapping rather than authored as a second origin. Limited
hooks and MCP server configurations are recognized as future artifact kinds this delivery model must
not foreclose. This ruling supersedes the earlier wording, here and in
`scope-participation-contract.md`, that every session receives all artifact payloads; both artifacts
are corrected in place. Their other constraints stand.

**One feature kind with four facets (operator, 2026-12-09).** This saga earlier anticipated a
separate feature kind per scope and no session feature. The operator considered that model and chose
a single `feature` kind with vm, user, workspace and session facets instead, because one feature's
contributions at different scopes are often tightly coupled. Features stay harness-agnostic, and the
order at every scope stays core, then features, then harness integrations. The
[features requirements](../2026-12-09-features/frd.md) carry the direction.

**Facets are independent and converge (operator, 2026-10-31).** Wave 4 and agent artifacts shipped
two kinds of hard gate the rulings above did not ask for. Session start refused unless every
upstream facet's artifact placement was current, so one changed template blocked every descendant
session. [Issue 841](https://github.com/WayfarerLabs/agentworks/issues/841) records that impact: a
bundle added to a widely inherited agent template made every descendant session refuse to restart,
and the reinit its hint named was itself failing for an unrelated reason. Native setup validated
existing state before applying and refused any entry it held no claim for, even an identical one,
failing whole VM initialization
([issue 840](https://github.com/WayfarerLabs/agentworks/issues/840)). The saga lead proposed the
following contract, and the operator accepted it:

> Yeah, I agree completely.

- **No facet blocks another.** A stale or incomplete upstream facet is reported at session start,
  naming its owner and repair command, and the session launches with what is placed.
- **Applying a facet converges what it owns** to its declaration rather than refusing on current
  state. Matching content is adopted, and an interrupted run heals on retry.
- **Refusal is reserved** for the facet's own failures and for overwriting content Agentworks does
  not own that differs from the declaration. Such a refusal is scoped to that entry, not to the
  whole initialization.
- **"Never silently lost" means reported, not blocked**, which settles the 2026-09-07 open question
  above.

The operator also confirmed the unsupported-facet rule that wave 4 shipped:

<!-- cspell:ignore existant asomething IIRC -->

> Fwiw, IIRC, the decision was that activating a non-existant facet would be an error. That seems
> like asomething the user should know. The core underlying problem we were trying to solve with
> that was allowing for stuff to be passed through, but that's now handled by the core when a facet
> isn't activated.

Activating a facet an integration does not implement is an error the operator should see;
pass-through for a facet that is not activated is core's routing (an inactive VM facet hands its
inputs to user, inner facets to session), not a reason for the base class to accept every facet
silently. This supersedes the base no-op defaults in `scope-participation-contract.md`, corrected in
place.

The required/recommended setup readiness gate stays for now (operator, 2026-11-01). It has no
producers today, and a `required` gap is a block between facets, but the operator is keeping it and
will settle its future with the harness scope framework's lead:

> I'm not ready to abandon that recommend/required thing yet. I'll discuss it with the harness facet
> lead.

**A facet's failure does not stop its siblings (operator, 2026-11-04; recorded 2026-11-29).** The
2026-10-31 refusal bullet left open whether a facet's own failure ends the whole initialization. The
harness scope framework's lead and the saga lead both recommended fail-fast. The operator chose
continuation instead
([recorded on PR #862](https://github.com/WayfarerLabs/agentworks/pull/862#issuecomment-6638116414)),
and it shipped with that PR:

- **Independent facets continue** after a facet fails, keep the progress they confirmed, and report
  every failure in one terminal report at the end. The command then exits unsuccessfully.
- **Only an explicit `required` prerequisite blocks dependent work**, per the 2026-11-01 ruling
  above. A `recommended` one warns.
- **Some failures still abort:** shared persistence failures, cancellation, and unexpected internal
  errors.
- **Activating an unsupported facet is still refused up front**, before the owner's setup changes
  any native state, as the 2026-10-31 confirmation above requires. It is not collected as a facet
  failure.

**Explicit integration enablement (operator, 2026-09-06).** A harness integration is enabled only by
being selected on the resource, even when its config is entirely default. An available plugin, a
default config, or an implemented method never attaches one implicitly. The generic shell stays
selectable and is selected explicitly rather than substituted when a session's effective selection
is absent, which is a config error instead.

**Chartered (operator, 2026-09-06).** Wave 4 is chartered and awaits an effort lead; the seed FRD is
`docs/sdd/2026-09-06-harness-scope-framework/frd.md`. The prerequisite is discharged: the
instance-model child locked with the applied-state store shipped in 0.16.0, so the interim
state-home question `scope-participation-contract.md` left open is closed rather than delegated. Two
of that contract's statements are stale against the code and the FRD corrects them: session start
and resume are one method taking a `HarnessLaunchIntent`, and the harness-integration contract is at
version 3.

**Session cgroups adopted as an adjacent standalone child (operator, 2026-09-14).** The
session-cgroups effort (`docs/sdd/2026-09-06-session-cgroups/`, PR #770) is a saga child, seeded and
reviewed by the saga lead, but it is not a numbered wave and does not gate the saga lock. It sits
with the other adjacent standalone efforts recorded in `child-sdds.md`. It was considered for wave 8
and deliberately not folded in: wave 8 is the external plugin API (registration conformance,
discovery, namespacing, versioning), while this effort is OS-level containment of what an agent can
do on the VM. Trust is a shared theme, not a shared deliverable, and folding them would make wave 8
mean two things. Nothing downstream waits on this effort, and it depends on no wave before it.
(Superseded 2026-09-19, and that ruling in turn on 2026-10-20; see below.)

**Transport and SSH rebuilt in parallel, then cut over and deleted (operator, 2026-09-14).** The
execution layer is replaced rather than cleaned up in place, by two coordinated adjacent standalone
children: transport-improv (`docs/sdd/2026-09-12-transport-improv/`, PR #795) owning one shared
execution contract through permission-scoped views, and ssh-connection-contracts
(`docs/sdd/2026-09-05-ssh-connection-contracts/`, PR #796) owning an independent installed-OpenSSH
carrier. The new stack must not import, wrap, subclass, or call legacy execution code, directly or
indirectly; that constraint is what keeps the rebuild from inheriting the assumptions it exists to
replace. Cutover across resources and physical deletion of the old stack are transport-owned
deliverables, not cleanup deferred past the interesting work. (Superseded 2026-10-20 by the
transport reset below, which keeps the cutover and deletion deliverables and narrows the no-legacy
constraint to the execution layer.)

The rationale is that this layer's defect is a missing contract rather than accumulated mess.
Behavior was discovered rather than specified, repeatedly: the Windows-only forced-TTY workaround
nobody could remove until it was investigated (PR #737), `fetch_file`/`fetch_dir` fusing acquisition
and delivery so that artifacts had to route around them rather than reuse them, and native execution
transport having to be required after the fact (PR #746). In-place cleanup preserves the assumptions
being discovered.

**These are adjacent standalone children, but unlike the others they bear prerequisites.** Nothing
waits on session-cgroups; waves 5 and 7 wait on this. Wave 5's session-level PTY observation and
input interception, and wave 7's structured control, both build on the execution contract this work
defines. Neither wave should be chartered against today's transport. (Reopened 2026-10-23; see the
ruling on waves 5 and 7 below.)

**Saga-lead condition recorded at adoption (2026-09-14):** the old stack's tests carry
incident-derived knowledge that exists nowhere else, including the forced-TTY versus closed-stdin
finding, Windows stdin `TextIOWrapper` newline rewriting, and the Git-for-Windows POSIX toolchain
dependency. Permission to copy useful tests does not protect that. Inventory those behaviors before
deletion and re-prove each against the new stack, rather than discovering after the fact that a
lesson was deleted with the code that encoded it. (Carried forward as transport-take2's R10, which
starts from the inventory in the transport-improv migration strategy.)

**Simplification becomes a standing loop (operator, 2026-09-14).** One-shot sweeps of a moving
codebase race themselves: a survey starts going stale the moment it is written, which is why the
simplification pass recut its map at least once as `main` moved. The replacement is an
operator-directed standing loop, in the shape of the smol-dev loop, pointed at idle parts of the
codebase to analyze and clean up code, docs, and tests. Pointing it at idle code is the structural
fix, since findings about code that is not moving do not go stale underneath the work.

**Establishing the loop is saga work; running it is not.** The saga's closeout may wait on the loop
existing and being proven, and must not wait on the loop finishing, because it does not finish. The
loop outlives the saga by design. Recorded explicitly because a standing mechanism recorded as a
saga deliverable would otherwise look like an item the lock waits on forever.

The loop needs the smol-dev gate to be safe: the operator names the area, the loop proposes, and the
operator blesses before anything is deleted. Without that gate it wanders, and it re-litigates
choices that were already settled deliberately.

**Containment is an execution option, not a session feature (operator, 2026-09-19).** Cgroups are a
generic execution option provided through the transport layer, which sessions then use, rather than
session-specific machinery. The session-cgroups effort is closed and its lane shut down; the work
continues in the transport-improv SDD. This supersedes the 2026-09-14 ruling that adopted
session-cgroups as an adjacent standalone child.

The rationale is recorded because it generalizes: the question was whether containment is a property
of the session as a resource or of execution itself. Once the transport rework made execution a
first-class owned layer, the session-specific framing became the narrower special case of something
the execution layer has to provide anyway.

**A preservation consequence, recorded because it is easy to miss.** PR #770 never merged, so
`docs/sdd/2026-09-06-session-cgroups/` is not on `main`. The only copy of those requirements on
`main` is the transport effort's pinned snapshot,
`docs/sdd/2026-09-12-transport-improv/inputs/session-cgroups-frd-2c406948.md`, captured verbatim at
`2c406948`, which is the exact head at which the effort closed. Nothing was lost, and that is luck
rather than design: the snapshot existed to let transport consume requirements without editing
another effort's artifacts, and it became the surviving record by accident. Its own header
anticipates this disposition and says to "carry accepted requirements into their designated home
before retiring either record." Under the 2026-10-20 reset below, that transfer belongs to the
follow-up containment effort, and the transport-improv directory must not be wiped until it is done.

**Transport reset to one successor, transport-take2 (operator, 2026-10-20).** The operator stopped
both rebuild efforts and replaced them with one,
[transport-take2](../2026-10-20-transport-take2/frd.md), whose FRD records the rulings verbatim.
Both predecessors are locked as superseded. The successor's shape:

- Installed OpenSSH to the VM's tailnet address is the only full transport, and it carries no
  platform-specific behavior.
- Every VM satisfies one machine-checked contract after create or reinit; platform differences are
  fixed in provisioning, not carried as branches in core.
- Each platform supplies one native capability, recovery of canonical SSH access; its other native
  needs stay private to it.
- The execution layer is still built in parallel and still may not import, wrap, subclass, or call
  the current execution modules, but platform and provisioning code are not rebuilt.
- The new surface reaches consumers as new `RunContext` accessors and lands together with its first
  migrated consumers, not after every workflow is validated. Cutover and deletion of the old stack
  remain this effort's deliverables.

The rationale, in the operator's words: "part of the original flaw was wanting to have a full-blown
native Transport." Treating every platform's native channel as a full execution target forced every
operation to fit the tightest channel limits. Together with a validate-everything-first gate, that
produced a large unmerged stack with no shippable increment.

transport-take2 is an adjacent standalone child, the standing its predecessors had. Whether it also
bears prerequisites depends on the waves 5 and 7 ruling below.

**Containment moves to a follow-up effort (operator, 2026-10-20).** Session containment, resource
limits, and an installed VM program, `agw-atc`, form a separate follow-up effort, not yet seeded. It
takes the session-cgroups snapshot preserved in the transport-improv directory as input, together
with two earlier rulings: the 2026-09-19 containment ruling above, and the 2026-09-18 ruling that
the execution boundary is an escalating set of protection profiles, recorded in the
[transport-improv FRD](../2026-09-12-transport-improv/frd.md#operator-rulings-2026-09-18). Resource
limits are in scope because disks filling with agents' worktrees and caches has been a recurring
operational problem. When seeded it is an adjacent standalone child, as session-cgroups was.
(Superseded in part 2026-12-27: verified session stop is saga scope and gates the lock; resource
limits are not. See the remaining scope above.)

**Waves 5 and 7 wait on transport-take2 only if observability needs a VM-side wrapper (operator,
2026-10-23).** The operator left the dependency open:

> Yeah, I just don't know. I think there's good chance we'll need wrapper program to properly
> implement transcripts and observability. If that's the case, I wouldn't want to develop that on
> the old transport. But if not, we can probably start on the old transport and then migrate once
> the new one is available. Decide later.

Wave 5 already contains the question that decides it, its input-interception investigation. That
investigation needs no new transport, so it may run first, on today's transport. It also tests the
successor lead's read (`message-2026-10-20-transport-reset.md`): that the waves need nothing beyond
transport-take2's R4, because interception belongs to core's session runtime, which owns tmux and
the PTY on the VM. If the investigation concludes that transcripts and observability need a wrapper
program on the VM, wave 5's implementation waits for transport-take2 and wave 7 follows it. If not,
both waves build on today's transport and migrate with every other consumer. A wrapper program would
be an installed VM program, the same kind of thing as `agw-atc`. If both prove necessary they should
be one program, with one install path and one place in the VM contract, so a wrapper finding is a
reason to coordinate with the containment effort rather than to build a second guest program.
(Closed 2026-12-27: transport-take2 merged and locked, so nothing waits on it, and wave 7 left the
saga. The one-program rule stands for verified stop and transcripts. On 2026-12-28 the operator
settled the wrapper question: a relay on the VM owns the harness's terminal.)

### Observability (destinations 5 and 6)

The universal event vocabulary is Agentworks-owned and independently versioned; ACP is a projection,
never the system of record. Integrations own fusion of every useful source (PTY parsing is
legitimate); core owns identity, primitives, transport, and persistence. Session/run identity
distinguishes the stable logical session from one workload incarnation. Heartbeats are liveness, not
activity: the vocabulary must keep "the workload is alive" and "someone is doing something"
distinguishable, because VM auto-suspend, now a later effort, keys on the latter. The layered threat
model (observation fidelity, collector survivability, adversarial assurance) frames what any slice
may honestly claim. The distiller consumes the record store and proposes reviewed PRs, never direct
commits; harness memory is a cache, the repository is the system of record, and distillation is the
flush.

### Core surface: installer plugins (operator ruling, 2026-08-07)

The miscellaneous built-in installers in core VM initialization (the package installers and similar
setup steps; authoritative inventory owned by the child effort) move behind one or more system
plugins before the 0.14.0 cut, as a child of this saga (`docs/sdd/2026-08-07-installer-plugins/`).
The ruling deliberately accepts the reopened current-equals-target gap that a late target addition
costs; the child's ledger entry and the 0.14.0 release gate are the catch-up plan. The core keeps
only what is essential to what a VM is. An existing config referencing a moved surface without the
owning plugin enabled fails with a crisp disabled error naming the surface, the plugin, and the
exact remediation, per the remediation posture below. This gives the internal plugin boundary
first-party exercise ahead of wave 8's external promises.

**Scope correction (operator, 2026-08-13):** the effort is the bucketing and nothing more. "I
literally just wanted to bucket the existing installers." The disabled-error experience described
above is a nice-to-have, not this effort's work, so the paragraph's crisp-disabled-error requirement
is deferred rather than dropped.

### Core surface: subtraction before the cut (operator rulings, 2026-08-13)

Six days of high-velocity agentic development left a scaffolding tax around sound core models:
119,584 lines of tests against 83,151 lines of `cli/` code, adversarial validation of first-party
content, tests that police form rather than behavior, and generality with no shipped consumer. Three
rulings follow, recorded here as settled; `phasing.md` carries the ordering detail.

**The simplification pass is a child of this saga** (`docs/sdd/2026-08-12-simplification-pass/`),
not standalone work. It touches every wave's output, its deferred findings route through the saga
lead, and adopting it collapses ledger structure rather than adding it: the pre-0.14
test-consolidation child and the prose-test-purge child are both absorbed into it, and the closeout
wave's test-consolidation item shrinks to a verification sweep.

**Deletion precedes the grammar rewrite.** Rewriting the CLI grammar over a surface that still
carries the deletable scaffolding means the rewrite carries it too, so the pass's wave 0 and its
wave 1 deletions land first. Wave 0 leads in turn, because establishing that always-on rules
actually reach the agents they bind (issue #511) has to precede adding deletion criteria to those
rules. Wave 2, the process and rule subtraction, runs in parallel rather than on that spine; the
pass's reassessment and lock wait for both waves (`phasing.md` carries the detail).

**Ownership ruling (operator, 2026-09-06):** the operator takes the simplification pass personally
and is prioritizing it. The pass stalled on 2026-08-24 and the saga lead had recommended closing the
effort rather than restarting it; that recommendation is withdrawn. No lane picks it up, and the
saga lead does not re-derive its sweep map. The dependency above stands: the closeout wave's
test-consolidation item stays shrunk to a verification sweep only while this pass performs the
actual trim, and the closeout wave gates the saga lock.

**Sequence amendment (operator, 2026-08-15):** corrected PR #548 is the only remaining
simplification-pass prerequisite for the grammar rewrite. The onboarding-owned one-wave guide
deletion follows it, then the grammar rewrite proceeds. Other wave 1 deletions and wave 2 run
independently; the simplification pass's reassessment and lock still wait for both waves.

**The 0.14 breaking-truth items travel separately.** The four contract-truth fixes that are free
only while 0.14 is unreleased (the secret mapping key that names sources, the one-arm token union,
the env-entry compat flag, the compat layers missing from the retired-shapes inventory) run as their
own dispatched task rather than as a rider on the grammar rewrite, which is already large. Migration
guidance for them flows through `BREAKING CHANGE:` footers, the packaged changelog, and the guide
release-notes topics rather than through compat code.

### Plugin namespace and name stability (operator ruling, 2026-08-07)

**One name, one source.** In-repo contributions (built-ins and system plugins) share one curated
namespace in which a collision is a defect, caught at registration seat time with attribution, never
a runtime policy question. Third-party plugins (wave 8) MUST NOT collide with in-repo names, and use
their unique plugin name as a namespace so cross-plugin uniqueness is structural rather than
policed; the guide's plugin-topic namespacing with its ownership gate (settled in the onboarding
child's design, landing with its phase 1) is the shape wave 8 inherits. How operator declarations
interact with provided names is **open, not settled** (correction, 2026-08-13): the collision
semantics recorded here (name-is-the-contract; silent collision a hard error naming both
remediations; disable-and-redeclare as the sanctioned replacement with provenance surfaced) came
from the installer-plugins child's broader design, which the same day's scope correction cut back to
bucketing the existing installers. That child now preserves current same-name override behavior
unchanged, so collision redesign is deferred to whichever effort next needs it, wave 8 being the
likely home. Defaults-with-override remains reserved for surfaces that declare it, wave 3's
synthesized sources being canonical.

### Compatibility posture (all destinations)

Breaking changes are acceptable across this saga provided each ships with a deprecation runway: warn
in one release, reject in the next (the 0.13 to 0.14 pattern). The runway is a default, not an
absolute: an operator ruling may waive the warn release where the affected population is known and
near-zero, as with wave 2's settings-reference hard errors (2026-08-07) and the secret-sources
direct-reference break (2026-08-08). Deprecations are dropped on their scheduled release rather than
accumulating: wave 1 restores that baseline by clearing every expired surface, and each later
breaking wave clears its own runway on schedule so the target state carries no expired
compatibility. The generic deprecation framework survives every cleanup.

**Remediation is precise errors plus the guide, not automated migrators** (operator ruling,
2026-08-07). A breaking change ships with hard errors that name the offending input and the exact
remediation, and with guide content that walks the operator or their agent through the rewrite;
Agentworks does not maintain automated migration tooling. The ruling came from the wave 2 review:
`agw resource migrate` required a frozen re-implementation of the old shapes as a verification
oracle, and every divergence between oracle and model surfaced as a self-blaming failure. Its
deliberate deletability (the separability guard) let it be removed before release rather than
maintained until a scheduled expiry. The agent-led path verifies with real surfaces (`agw doctor`,
loading the result) instead of an oracle, and the guide teaches it in the same release that breaks
the old inputs. One consequence stays on the ledger: the manifest surface currently has no
deprecation warn-window channel, so a future manifest-shape deprecation must rebuild one or ship as
a hard break with guide coverage.

**Requirements are priced like code** (operator rulings, 2026-08-09, from the twin scope
corrections). Two efforts grew multi-thousand-line defensive subsystems from requirements no owner
had priced: doctor's hostile-filesystem snapshot protocol (defending a diagnostic read against
threats outside the workstation trust model) and wave 3's frame-erasure machinery (attempting to
prove a Python string never survives in any traceback frame, when immutable strings make the process
the only real trust boundary). Both were unwound to simple, honest contracts: doctor reads state
through an ordinary read-only open and says so, and secret handling promises no persistence, no
argv/logs/exception-objects, late resolution, and stdin delivery, with in-memory retention
explicitly best-effort. The durable posture: adversarial verification verifies the contract and
never expands it; a finding that survives two or three fix rounds indicates a contract to re-price
with the operator, not machinery to grow; and where absolute in-memory elimination is ever truly
required, the sanctioned design is an isolated short-lived process, not application-layer cleanup.

### Cross-cutting: anchored projections (all destinations)

A recurring principle, now named (operator agreement, 2026-08-05), that child SDDs should test
designs against: contributions declare rather than do, and access arrives as an anchored, typed
projection rather than ambient authority. Instances already settled across this saga: the `me`
anchored template projection, per-integration state namespacing, declared secret references resolved
at the operation boundary, core performing tmux and PTY operations on integrations' behalf, and the
universal event representation. The principle governs surfaces where enforcement is real; trusted
in-process integration code is governed by trust, review, and disclosure instead (operator ruling,
2026-08-05), which is why harness scope discipline is a reviewed convention, not a grant system. The
review question for any new contribution surface: what does the contribution see, and where is that
view enforced, and if it cannot be, who reviewed the trust?

The template projection is expected to be the resource graph itself in a gated access mode, not a
second structure kept in lockstep: powers (secret readers, run targets, capability API objects) sit
behind callables a mode can gate, while universal facts are plain data on the nodes. Gated modes
expose only already-materialized data; nothing lazily computes through a power while wearing
attribute syntax. Gating by permission check or by leaving powers unwired are both legitimate
mechanisms, chosen per surface and done properly. Authored content still carries the teaching; the
graph carries the dynamic truth, and no effort should over-index on pushing everything into the
graph. Where a projection is impossible (the workstation agent sits outside the platform), the
principle inverts to disclosure, per the onboarding security disclosure.

### Cross-cutting: shared traversal discipline (all destinations)

Traversals of operator-controlled graphs (inheritance chains, reference graphs, nested model walks
over operator data) go through shared, iterative or memoized, cycle-safe helpers rather than each
module hand-rolling recursive descent (operator agreement, 2026-08-07, from the wave 2 review: the
registry's cycle detector was deliberately iterative while a finalize-pass walker upstream of it was
hand-rolled, unmemoized, and exponential on diamond inheritance). Bounded walks over code-shaped
structures (a model class's own fields) may stay naturally recursive; the discipline applies where
the input size or shape is the operator's to choose. The closeout wave checks this property across
everything the saga touched.

## Explicitly out of scope

These are not part of this saga's target state. They are recorded so their triggers are not lost,
and so no wave accidentally forecloses them:

- **The living graph** (per-instance specs introducing post-finalize graph updates). A future SDD;
  the four open doors under destination 2 keep it unblocked.
- **The herdr rendering backend.** Gated on its spike per the 2026-07-30 ruling; the
  ephemeral-agents direction and observability's authoritative state reporting are the revisit
  triggers.
- **The named-console-template selector SDD** (`2026-07-19`, drafted pre-saga) and the
  companion-shell and resilient-attach wins unbundled from the herdr FRD. Standalone work that
  proceeds independently of this saga.
- **The agentworks.build website** (`docs/sdd/2026-08-07-website/`, seeded 2026-08-07 at operator
  request as a standalone SDD, deliberately not a child: it consumes saga outputs rather than gating
  any wave, and adding it late would reopen the current-equals-target gap). Relationship: the site
  renders from the same authoritative sources as the guide and reference surfaces, never a
  hand-maintained second copy, and its growth path (web-rendered guide topics, schema-derived
  reference) consumes wave 2 and onboarding surfaces as they land on `main`. Launch timing may pair
  with the 0.14.0 cut as an operator call without structural coupling. **Ruling (operator,
  2026-08-11):** one coupling does exist, at the end of the sequence rather than at launch. The
  Lander and onboarding both gate the **final custom-domain cutover**, so the interim activation the
  website plan's Phase 6 describes may not proceed while onboarding is pending. Rationale: the
  domain is the front door, and the operator will not point it at a site whose onboarding path is
  unfinished. This qualifies the no-structural-coupling statement above without creating a saga-lock
  edge: the website still gates no wave and no lock, `phasing.md` acquires no reverse dependency,
  and the gate binds two adjacent efforts to each other. The website effort owes the matching
  updates to its Phase 6, 8 and 9 definitions of done, its activation runbook, and
  `website/README.md` (flagged on PR #486).
