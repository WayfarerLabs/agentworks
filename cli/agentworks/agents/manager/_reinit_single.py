"""Ordinary one-agent reinit over the shared declaration and setup stages."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import replace
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.capabilities.base import RunContext
from agentworks.harness_setup.outcomes import raise_setup_failures, setup_completion_suffix
from agentworks.instance_specs import report_overlay_outcome
from agentworks.native_locks import probe_locks
from agentworks.recheck import require_vm_unchanged
from agentworks.secrets.policy import require_exact_tty_interaction_policy

from ._reinit import (
    accept_candidate,
    execute_setup,
    prepare_candidate,
    prepare_setup,
    validate_completion,
    validate_setup,
)

if TYPE_CHECKING:
    from agentworks.config import Config
    from agentworks.db import Database
    from agentworks.secrets.policy import TtyInteractionPolicy


def reinit_one(
    db: Database,
    config: Config,
    *,
    name: str,
    update_template: str | None,
    spec: str | None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Preserve ordinary consent, source policy, setup, final refresh and recovery."""
    from agentworks.declared_files.prepare import prepare_files
    from agentworks.execution.oplog import OperationLogFile
    from agentworks.git_credentials import announce_git_credentials, credential_redactions
    from agentworks.orchestration.activation import activation_gate, gate_secret_resolver
    from agentworks.orchestration.readiness import preflight_all
    from agentworks.secrets.resolver import Resolver
    from agentworks.ssh_config import sync_ssh_config
    from agentworks.vms.manager import require_vm_ssh_boundary

    require_exact_tty_interaction_policy(interaction)
    candidate = prepare_candidate(db, config, name=name, update_template=update_template, spec=spec)
    probe_locks(db.path, candidate.request)
    candidate, overlay_outcome = accept_candidate(db, candidate)
    with ExitStack() as resources:
        resources.enter_context(report_overlay_outcome(overlay_outcome))
        setup = prepare_setup(db, config, candidate)
        declared_files = prepare_files(candidate.files)
        resolver = Resolver(config, candidate.registry, interaction=interaction)
        resources.callback(resolver.close)
        for secret in setup.secret_names:
            resolver.register_name(secret)
        require_vm_ssh_boundary(db, config, candidate.vm)
        resources.enter_context(
            activation_gate(setup.vm_node, gate_secret_resolver(config, candidate.registry, resolver))
        )
        prepared_vm = replace(candidate.vm, tailscale_host=setup.vm_node.row.tailscale_host)
        require_vm_unchanged(db, prepared_vm)
        candidate = replace(candidate, vm=prepared_vm)
        setup = replace(setup, candidate=candidate)
        with output.section("Preflight"):
            output.info(f"Checking agent-template/{candidate.template.name}...")
            announce_git_credentials(setup.template_node.credentials)
            preflight_all(
                setup.nodes,
                RunContext(config=config, operation_scope=setup.scope),
                registry=candidate.registry,
                interaction=interaction,
            )
        with output.section("Resolving Secrets"):
            resolver.resolve()
        values = resolver.values
        resources.callback(values.clear)
        with setup.vm_node.locked(candidate.request) as held:
            validate_setup(db, config, setup)
            with output.section("Agent Initialization"):
                redactions = tuple(
                    dict.fromkeys(
                        (
                            *credential_redactions(setup.template_node.credentials, values),
                            *(values.values() if setup.inputs is not None else ()),
                            *declared_files.redactions(values),
                        )
                    )
                )
                log = OperationLogFile(candidate.vm.name, "agent-reinit", redactions=redactions)
                try:
                    result = execute_setup(
                        db,
                        config,
                        setup,
                        declared_files=declared_files.with_selected_identifiers(resolver.selected_identifiers),
                        values=values,
                        held=held,
                        log=log,
                    )
                finally:
                    log.close()
                sync_ssh_config(config, db)
            raise_setup_failures(list(result.failures))
            validate_completion(db, config, setup, result)
            output.result(f"Agent '{name}' reinitialized{setup_completion_suffix(result.native_setup)}")
