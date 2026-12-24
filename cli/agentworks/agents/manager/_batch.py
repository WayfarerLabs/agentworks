"""Public agent reinit selection, including the ordinary one-name path."""

from __future__ import annotations

from typing import TYPE_CHECKING

import agentworks.agents.manager as agents
from agentworks import output
from agentworks.errors import NotFoundError, ValidationError
from agentworks.name_filters import validate_name_filters
from agentworks.orchestration.batch import is_batch_request
from agentworks.secrets.policy import require_exact_tty_interaction_policy

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.config import Config
    from agentworks.db import AgentRow, Database
    from agentworks.secrets.policy import TtyInteractionPolicy


def _names(value: str | list[str] | None) -> tuple[str, ...]:
    return () if value is None else (value,) if isinstance(value, str) else tuple(value)


def _select(
    db: Database,
    config: Config,
    *,
    names: Sequence[str] | None,
    all_agents: bool,
    vm_name: str | list[str] | None,
    template_name: str | list[str] | None,
    inherits_from_template: str | list[str] | None,
    jobs: int | None,
    update_template: str | None,
    spec: str | None,
) -> tuple[AgentRow, ...]:
    """Validate an operator/service request completely before interaction or writes."""
    operands = tuple(names or ())
    if isinstance(names, str) or any(not isinstance(name, str) or not name for name in operands):
        raise ValidationError("agent names must be a sequence of nonempty names", entity_kind="agent")
    if bool(operands) == all_agents:
        raise ValidationError("select agent names or --all", entity_kind="agent")
    if len(operands) != len(set(operands)):
        raise ValidationError("duplicate agent names", entity_kind="agent")
    if jobs is not None and (type(jobs) is not int or jobs <= 0):
        raise ValidationError("--jobs must be a positive integer")
    if not all_agents and any(value is not None for value in (vm_name, template_name, inherits_from_template)):
        raise ValidationError("agent reinit filters require --all")
    if (spec is not None or update_template is not None) and (all_agents or len(operands) != 1):
        raise ValidationError("--spec and --update-template require exactly one named agent")
    if not all_agents:
        selected = []
        for name in operands:
            agent = db.get_agent(name)
            if agent is None:
                raise NotFoundError(f"agent '{name}' not found", entity_kind="agent", entity_name=name)
            selected.append(agent)
        return tuple(selected)
    validate_name_filters(db, vm_name=vm_name)
    rows = db.list_agents(vm_name=vm_name)
    if template_name is not None or inherits_from_template is not None:
        from agentworks.agents.templates import resolve_from_dict_with_provenance
        from agentworks.bootstrap import load_request_registry
        from agentworks.resources.access import kind_dict
        from agentworks.resources.inheritance import resolution_layers

        registry = load_request_registry(config, include_live_resources=False)
        templates = kind_dict(registry, "agent-template")
        exact, ancestors = _names(template_name), _names(inherits_from_template)
        for name in (*exact, *ancestors):
            if name not in templates:
                raise NotFoundError(f"unknown agent template '{name}'", entity_kind="agent-template", entity_name=name)
        if exact:
            rows = [row for row in rows if row.template in exact]
        if ancestors:
            matched = []
            for row in rows:
                # This resolver refuses dangling bindings; the shared walk
                # refuses cycles instead of turning them into an empty match.
                resolve_from_dict_with_provenance(templates, row.template)
                layers = resolution_layers(templates, row.template or "default", "agent-template")
                if any(layer.name in ancestors for layer in layers):
                    matched.append(row)
            rows = matched
    return tuple(sorted(rows, key=lambda row: row.name))


def reinit_agents(
    db: Database,
    config: Config,
    *,
    names: Sequence[str] | None = None,
    all_agents: bool = False,
    vm_name: str | list[str] | None = None,
    template_name: str | list[str] | None = None,
    inherits_from_template: str | list[str] | None = None,
    jobs: int | None = None,
    yes: bool = False,
    update_template: str | None = None,
    spec: str | None = None,
    interaction: TtyInteractionPolicy,
) -> None:
    """Reinitialize a fixed set with bounded execution, or preserve ordinary one-name behavior."""
    with output.batch_presentation(is_batch_request(names, all_targets=all_agents, jobs=jobs)):
        require_exact_tty_interaction_policy(interaction)
        selected = _select(
            db,
            config,
            names=names,
            all_agents=all_agents,
            vm_name=vm_name,
            template_name=template_name,
            inherits_from_template=inherits_from_template,
            jobs=jobs,
            update_template=update_template,
            spec=spec,
        )
        if not selected:
            output.info("No matching agents.")
            return
        if len(selected) == 1 and not all_agents and jobs is None:
            agents.reinit_agent(
                db, config, name=selected[0].name, update_template=update_template, spec=spec, interaction=interaction
            )
            return
        from ._reinit_batch import run_agent_batch

        with output.batch_selection(f"agent:{row.name}" for row in selected):
            run_agent_batch(
                db,
                config,
                selected,
                jobs=jobs or 4,
                yes=yes,
                update_template=update_template,
                spec=spec,
                interaction=interaction,
            )
