"""Detached authored inputs for a selected runtime and composition closure."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from agentworks.declared_resource import DeclaredResource

if TYPE_CHECKING:
    from collections.abc import Sequence

    from agentworks.resources.registry import Registry


type DeclarationInputs = tuple[tuple[str, str, str | None], ...]
"""Sorted kind/name/spec evidence; ``None`` explicitly records an absent key."""


def declaration_inputs(registry: Registry, roots: Sequence[tuple[str, str]]) -> DeclarationInputs:
    """Project selected USES needs and each member's INHERITS ancestry, without I/O.

    Composition parents contribute their declaration, not a second standalone
    runtime walk. Existing graph queries own both traversals. Live/capability
    rows have other identity contracts and contribute no authored spec here.
    """
    from agentworks.artifacts.source_projection import project_declaration as bound_artifacts
    from agentworks.resources.show import project_declaration

    graph = registry.graph
    runtime = set(roots)
    for root in roots:
        runtime.update(graph.runtime_reachable_from(*root))
    selected = set(runtime)
    for key in runtime:
        selected.update(graph.composed_from(*key))
    evidence: list[tuple[str, str, str | None]] = []
    for kind, name in sorted(selected):
        try:
            resource = registry.lookup(kind, name)
        except KeyError:
            evidence.append((kind, name, None))
            continue
        if isinstance(resource, DeclaredResource):
            spec = project_declaration(kind, bound_artifacts(resource))["spec"]
            evidence.append((kind, name, json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)))
    return tuple(evidence)
