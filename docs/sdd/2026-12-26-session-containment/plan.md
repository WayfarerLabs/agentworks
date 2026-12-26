# Session containment delivery plan

Owner: wf-agw-bp for the initial seed. The operator dispatches the tester. The effort lead owns
integration of the evidence and design response. Keep the experiment, results and implementation in
this SDD. No live work is implied by a checked-in brief.

## Evidence before implementation

- [ ] Operator designates tester and disposable guest budget. Tester follows the [brief](spike.md)
      on the exact handed-off revision.
- [ ] Add the dated [results](results.md), sanitized reproducer and independent cleanup
      verification. Account for both candidates and every case, including unknowns.
- [ ] Compare against [requirements](frd.md) and [prior art](prior-art-research.md). Resolve missing
      evidence, then record the candidate choice and limitations in [architecture](hla.md).
- [ ] Reconcile ownership of run identity with Next Steps and the earlier containment draft. Price
      guest compatibility, same-user assurance, caller identity and companion-shell behavior. Obtain
      operator rulings on scope, requirements and any incompatible changes.
- [ ] Apply the [controller portability test](hla.md#relationship-to-clientserver). Identify
      reusable guest operations and any server prerequisites before implementing the lifecycle.

## Design and delivery

Use this branch for the seed and tester handoff. Plan a design review PR before implementation, then
independently usable implementation increments from the accepted design. Preserve the same spec
directory across PRs. Use the label `sdd:session-containment` for effort PRs.

- [ ] Reconcile the follow-up scope with Next Steps. Record how agw-atc, protection profiles and
      resource limits (including disk usage) will be delivered. Resolve their scope with the
      operator before closing this effort.
- [ ] Write a lifecycle LLD covering launch identity, guest ownership, terminal readiness, normal
      and abnormal exit, verification after disconnect, concurrency and recovery.
- [ ] Write the protection and caller identity LLD. Document supported trust boundaries, explicit
      exclusions and the independent assurance review required for each claim.
- [ ] Write the migration strategy for running legacy sessions, VM reinitialization, guest
      prerequisites, rollback and mixed-version operation. Define unsupported behavior.
- [ ] Review the design and split implementation into complete increments with acceptance evidence
      per requirement. Confirm implementation direction before changing runtime code.
- [ ] Implement the selected guest boundary, run tracking and trusted lookup. Verify real identity,
      readiness failure handling and independence from SSH and optional helpers.
- [ ] Route create, start, stop, restart, delete, rollback, cascade and reconciliation through the
      same contract. Test stale and unknown outcomes as well as successful cleanup.
- [ ] Verify supported guests, migration, normal harness use, consoles and companion shells against
      the accepted design. Repeat the relevant experiment matrix through the shipped CLI and record
      live evidence. Distinguish prototype measurements from acceptance.
- [ ] Update permanent documentation, guides and affected configuration and completions. Complete
      project review, complexity review, implementation checks and live gates. Resolve material
      findings, trace requirements to evidence, then close and lock with the final delivery.
