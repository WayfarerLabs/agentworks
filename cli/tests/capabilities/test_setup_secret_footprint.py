"""Setup footprints validate declarations without consulting a secret source."""

from __future__ import annotations

import pytest

from agentworks.bootstrap import load_request_registry
from agentworks.env.entry import EnvEntry
from agentworks.errors import StateError
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from tests.conftest import ManifestDoc
from tests.orchestrated_fixtures import write_operator_config
from tests.secret_target_support import authored_target


@pytest.mark.windows
def test_setup_registration_uses_the_same_validated_source_free_footprint(tmp_path, monkeypatch):
    config = write_operator_config(
        tmp_path, manifests=[ManifestDoc("secret", "setup-token", {}, description="Setup input")]
    )
    registry = load_request_registry(config, include_live_resources=False)
    inputs = SetupInputs(
        "agent",
        "dev",
        "agent",
        {},
        authored_target(vm={}, agent={"TOKEN": EnvEntry.model_validate({"secret": "setup-token"})}),
    )
    monkeypatch.setattr(Resolver, "_resolve_declarations", lambda *a: pytest.fail("footprint resolved a source"))
    resolver = Resolver(config, registry, interaction=TtyInteractionPolicy.REFUSE)
    try:
        resolver.register(inputs.secret_declarations(registry))
        assert tuple(resolver._decls) == ("setup-token",)
        assert not resolver.resolved
    finally:
        resolver.close()


@pytest.mark.windows
def test_setup_footprint_does_not_auto_declare_a_missing_environment_secret(tmp_path):
    config = write_operator_config(tmp_path)
    registry = load_request_registry(config, include_live_resources=False)
    inputs = SetupInputs(
        "agent",
        "dev",
        "agent",
        {},
        authored_target(vm={}, agent={"TOKEN": EnvEntry.model_validate({"secret": "undeclared"})}),
    )
    with pytest.raises(StateError):
        inputs.secret_declarations(registry)
