"""Exercise Keychain text through the existing resolver, env, and file consumers."""

from __future__ import annotations

import base64
import json
import subprocess
from pathlib import Path

import pytest

from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import resolve_from_dict_with_provenance
from agentworks.bootstrap import build_registry
from agentworks.config import load_config
from agentworks.declared_files.prepare import PreparedFiles, files_plan
from agentworks.env.compose import compose_env
from agentworks.env.entry import EnvEntry
from agentworks.env.identity import ResourceContext
from agentworks.env.merge import EmittedEnv
from agentworks.errors import ExternalError, StateError
from agentworks.plugins.macos_keychain import backend, worker
from agentworks.plugins.macos_keychain.config import MacOSKeychainLookup, MacOSKeychainSourceConfig
from agentworks.plugins.macos_keychain.native import AUTH_FAILED, ITEM_NOT_FOUND
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.secrets.resolver import Resolver
from tests.conftest import ManifestDoc, write_cfg
from tests.plugins._keychain_support import FakeKeychain


def _config(tmp_path: Path, *, encoding: str | None = None):
    spec: dict[str, object] = {
        "backend_mappings": {
            "native": {"service": "test-service", "account": "test-user"},
            "env-var": "KEYCHAIN_SYNTHETIC_FALLBACK",
        }
    }
    if encoding is not None:
        spec["encoding"] = encoding
    return load_config(
        write_cfg(
            tmp_path,
            ManifestDoc("secret-source", "native", {"backend": {"name": "macos-keychain"}}),
            ManifestDoc("secret", "token", spec, description="synthetic fixture"),
            settings='[plugins]\nsystem = ["macos-keychain"]\n[secret_config]\nsources = ["native", "env-var"]\n',
        ),
        warn_issues=False,
    )


def _provider(monkeypatch: pytest.MonkeyPatch, api: FakeKeychain) -> list[dict[str, object]]:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(backend, "_native_available", lambda: True)

    def run(command, **options):
        request = json.loads(options["input"])
        calls.append(request)
        results = worker.run_batch(
            api,
            MacOSKeychainSourceConfig.model_validate(request["config"]),
            {name: MacOSKeychainLookup.model_validate(mapping) for name, mapping in request["lookups"].items()},
            preview=request["preview"],
            allow=request["allow"],
        )
        stdout = json.dumps({name: worker._encode(result) for name, result in results.items()}).encode()
        return subprocess.CompletedProcess(command, 0, stdout, b"")

    monkeypatch.setattr(backend, "_execute_worker", run)
    return calls


@pytest.mark.parametrize("encoding", [None, "base64"])
def test_shared_value_and_next_operation_rotation_reach_env_and_file_consumers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str | None
) -> None:
    api = FakeKeychain()
    calls = _provider(monkeypatch, api)
    config = _config(tmp_path, encoding=encoding)
    registry = build_registry(config)
    template = AgentTemplate.model_validate({"name": "team", "files": {".config/tool": {"secret": "token"}}})
    plan = files_plan(registry, "agent", "agent", resolve_from_dict_with_provenance({"team": template}, "team"))
    for value in ("  first\r\n雪\n", "rotated\n\r\n"):
        api.value = value.encode()
        resolver = Resolver(config, registry, interaction=TtyInteractionPolicy.REFUSE)
        resolver.register_name("token")  # The env consumer and file consumer share the declaration.
        plan.register_secrets(resolver)
        try:
            resolver.resolve()
            resolver.resolve()
            delivered = base64.b64encode(value.encode()).decode() if encoding else value
            env = compose_env(
                values=resolver.values,
                ctx=ResourceContext("vm", "lima", "local", "agent"),
                vm={"TOOL_CONFIG": EnvEntry.model_validate({"secret": "token"})},
                emitted=EmittedEnv(),
            )
            prepared = PreparedFiles(plan, {}).with_selected_identifiers(resolver.selected_identifiers)
            assert env["TOOL_CONFIG"] == delivered
            assert prepared.contents(resolver.values) == {".config/tool": delivered.encode()}
            assert resolver.selected_identifiers == {}  # Explicit addresses do not select an item dynamically.
        finally:
            resolver.close()
        with pytest.raises(StateError):
            _ = resolver.values
    assert len(calls) == 2
    assert api.reads == [(17, "test-service", "test-user")] * 2


@pytest.mark.parametrize("status", [ITEM_NOT_FOUND, AUTH_FAILED])
def test_only_confirmed_item_absence_falls_through_the_source_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    api = FakeKeychain()
    api.read_status = status
    _provider(monkeypatch, api)
    monkeypatch.setenv("KEYCHAIN_SYNTHETIC_FALLBACK", "synthetic-fallback")
    config = _config(tmp_path)
    resolver = Resolver(config, build_registry(config), interaction=TtyInteractionPolicy.REFUSE)
    resolver.register_name("token")
    try:
        if status == ITEM_NOT_FOUND:
            resolver.resolve()
            assert resolver.values == {"token": "synthetic-fallback"}
        else:
            with pytest.raises(ExternalError):
                resolver.resolve()
    finally:
        resolver.close()


@pytest.mark.parametrize(
    "reply,status,reason",
    [
        (b"malformed-private-reply", 0, "external"),
        (b'{"token":', 0, "external"),
        (b"\xff", 0, "external"),
        (b'{"token":{"kind":"resolved","value":"synthetic-private\\ud800"}}', 0, "external"),
        (b'{"token":{"kind":"available"}}', 0, "backend-protocol"),
        (b'{"other":{"kind":"missing"}}', 0, "backend-protocol"),
        (b"{}", 0, "backend-protocol"),
        (b'{"token":{"kind":"failed","reason":"backend-protocol"}}', 0, "backend-protocol"),
        (b'{"token":{"kind":"failed","reason":"unexpected"}}', 0, "backend-protocol"),
        (b"private-child-diagnostic", 1, "external"),
    ],
)
def test_worker_errors_remain_legal_failures_at_shared_resolver_boundary(
    monkeypatch: pytest.MonkeyPatch, reply: bytes, status: int, reason: str, capsys
) -> None:
    from agentworks.capabilities.secret_backend import FailureReason, TtyInteractionAccess
    from agentworks.plugins.macos_keychain.backend import MacOSKeychainBackend
    from agentworks.resources.graph import Readiness
    from agentworks.schema import CapabilityBlock
    from agentworks.secrets import SecretDecl, SecretSourceDecl
    from agentworks.secrets.outcomes import ResolutionFailed
    from agentworks.secrets.resolve import ActiveSource, resolve_batch

    monkeypatch.setattr(backend, "_native_available", lambda: True)
    monkeypatch.setattr(
        backend, "_execute_worker", lambda command, **options: subprocess.CompletedProcess(command, status, reply)
    )
    source = ActiveSource(
        source=SecretSourceDecl(name="native", backend=CapabilityBlock.of("macos-keychain")),
        backend_class=MacOSKeychainBackend,
        config=MacOSKeychainSourceConfig(name="macos-keychain"),
        readiness=Readiness.ready(),
    )
    declaration = SecretDecl(
        name="token",
        description="synthetic fixture",
        backend_mappings={"native": {"service": "test-service", "account": "test-user"}},
    )
    batch = resolve_batch([declaration], [source], tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
    assert batch.outcomes[0].result == ResolutionFailed(FailureReason(reason))
    with pytest.raises(ExternalError) as error:
        batch.complete_or_raise()
    assert "synthetic-private" not in repr(batch) + str(error.value)
    assert "synthetic-private" not in capsys.readouterr().out
