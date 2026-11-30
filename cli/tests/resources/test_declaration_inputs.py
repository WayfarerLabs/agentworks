"""Selected authored inputs follow the graph's runtime/composition distinction."""

from __future__ import annotations

import json
from dataclasses import replace

from agentworks.agents.template import AgentTemplate
from agentworks.bootstrap import load_request_registry
from agentworks.env.entry import EnvEntry
from agentworks.origin import Origin
from agentworks.resources.declaration_inputs import declaration_inputs
from agentworks.resources.graph import DisabledMark
from agentworks.resources.live import LiveResource
from agentworks.resources.reference import ResourceReference
from tests.conftest import ManifestDoc, registry_with_shell, write_manifests
from tests.orchestrated_fixtures import write_operator_config


def test_projection_adds_composition_ancestry_without_its_standalone_runtime_needs(tmp_path):
    config = write_operator_config(
        tmp_path,
        manifests=[
            ManifestDoc("vm-template", "grand", {"tailscale_auth_key": "unused-parent-secret"}),
            ManifestDoc("vm-template", "base", {"inherits": ["grand"], "env": {"TOKEN": {"secret": "used-env"}}}),
            ManifestDoc("vm-template", "child", {"inherits": ["base"], "tailscale_auth_key": "used-child-secret"}),
            ManifestDoc("vm-template", "unrelated", {"tailscale_auth_key": "unrelated-secret"}),
        ],
    )
    registry = load_request_registry(config, probe_host_readiness=False, include_live_resources=False)
    evidence = declaration_inputs(registry, (("vm-template", "child"),))
    keys = [(kind, name) for kind, name, _ in evidence]
    assert keys == sorted(keys)
    assert set(keys) == {
        ("vm-template", "grand"),
        ("vm-template", "base"),
        ("vm-template", "child"),
        ("secret", "used-env"),
        ("secret", "used-child-secret"),
        ("secret-source", "env-var"),
        ("secret-source", "prompt"),
    }
    assert all(isinstance(spec, str) and isinstance(json.loads(spec), dict) for _, _, spec in evidence)


def test_projection_ignores_description_source_position_and_key_order(tmp_path):
    docs = [
        ManifestDoc("vm-template", "child", {"cpus": 2, "tailscale_auth_key": "auth"}, description="Before"),
        ManifestDoc("vm-template", "unrelated", {}),
    ]
    config = write_operator_config(tmp_path, manifests=docs)
    before = declaration_inputs(load_request_registry(config, probe_host_readiness=False), (("vm-template", "child"),))
    rewritten = [
        replace(doc, description="After", spec=dict(reversed(list(doc.spec.items())))) for doc in reversed(docs)
    ]
    write_manifests(tmp_path, *rewritten)
    after = declaration_inputs(load_request_registry(config, probe_host_readiness=False), (("vm-template", "child"),))
    assert before == after


def test_disabled_referrers_retain_explicit_absence_and_live_capability_rows_are_not_specs():
    registry = registry_with_shell()
    origin = Origin.built_in(source="declaration-evidence-test")
    row = AgentTemplate(name="disabled", env={"TOKEN": EnvEntry.model_validate({"secret": "unmaterialized"})})
    registry.add("agent-template", row.name, row, origin)
    registry.add_live(
        LiveResource(
            "agent",
            "selected",
            (
                ResourceReference("disabled", "agent-template", "selected declaration", ("agent", "selected")),
                ResourceReference("shell", "harness-integration", "selected capability", ("agent", "selected")),
            ),
        )
    )
    registry.finalize(
        probe_host_readiness=False,
        enablement_sources=[
            lambda resources: {("agent-template", "disabled"): DisabledMark("disabled fixture", "fixture")}
        ],
    )
    evidence = declaration_inputs(registry, (("agent", "selected"),))
    assert [(kind, name) for kind, name, _ in evidence] == [
        ("agent-template", "disabled"),
        ("secret", "unmaterialized"),
    ]
    assert evidence[1][2] is None
