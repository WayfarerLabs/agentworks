"""Files a feature keeps at its owner's scope: what binding refuses, and the one table every reader uses."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any, cast

import pytest
from pydantic import Field

from agentworks.agents.template import AgentTemplate
from agentworks.agents.templates import resolve_from_dict_with_provenance
from agentworks.capabilities.feature.base import PrivateFileEntry, PrivateFileName
from agentworks.capabilities.feature.kinds import FeatureEntry
from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
from agentworks.declared_files.entry import FileEntry, SecretFileEntry, TextFileEntry, declared_mode
from agentworks.declared_files.features import scope_files_table, unavailable_features
from agentworks.declared_files.prepare import FilesPlan, files_plan
from agentworks.env.entry import EnvEntry, EnvTable, SecretEnvEntry
from agentworks.errors import ConfigError, StateError
from agentworks.feature_setup.inputs import bind_activations
from agentworks.feature_setup.scope_files import accepted_scope_files
from agentworks.origin import Origin
from agentworks.resources.graph import DisabledMark
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityConfig
from agentworks.workspaces.templates import ResolvedTemplate
from tests.conftest import ManifestDoc
from tests.feature_fixtures import DoubleConfig, DoubleFeature, doubles
from tests.orchestrated_fixtures import proxmox_site, write_operator_config

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.capabilities.descriptor import Facet
    from agentworks.capabilities.feature import FeatureFacet
    from agentworks.db import Database
    from agentworks.declared_files.features import DeclaresFiles
    from agentworks.declared_files.record import FilesComponent
    from agentworks.secrets.resolver import Resolver
    from tests.conftest import CapturedOutput

__all__ = ["doubles"]

pytestmark = pytest.mark.usefixtures("doubles")


def _registry(*, disabled: bool = False) -> Registry:
    registry = Registry.empty()
    origin = Origin.built_in(source="fixture")
    registry.add("harness-integration", "shell", HarnessIntegrationEntry("shell", origin), origin)
    for name in ("double", "second"):
        registry.add("feature", name, FeatureEntry(name, origin), origin)
    marks = {("feature", "double"): DisabledMark(reason="fixture", source="fixture")} if disabled else {}
    registry.finalize(enablement_sources=[lambda resources: marks])
    return registry


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _keeping(*, token: str | None = None, **keep: Any) -> dict[str, Any]:
    return {"token": token, "keep": keep}


def _bind(facet: FeatureFacet, config: dict[str, Any]) -> None:
    kind = {"vm": "vm", "user": "agent", "workspace": "workspace", "session": "session"}[facet]
    activations = {"double": CapabilityConfig.model_validate(config)}
    bind_activations(_registry(), activations, facet=facet, owner_kind=kind, owner_name="owner")


def _plan(files: dict[str, Any], features: dict[str, Any], *, disabled: bool = False) -> FilesPlan:
    """The plan of agent ``dev``, whose template ``team`` authors ``files`` and activates ``features``."""
    team = AgentTemplate.model_validate({"name": "team", "files": files, "features": features})
    resolution = resolve_from_dict_with_provenance({"team": team}, "team", instance_name="dev")
    return files_plan(_registry(disabled=disabled), "agent", "dev", resolution)


@pytest.mark.parametrize(("facet", "path"), [("vm", "/etc/tool/key"), ("user", ".config/tool/key")], ids=["vm", "user"])
def test_the_vm_and_user_facets_may_keep_files_that_hold_their_own_secret(facet: FeatureFacet, path: str) -> None:
    _bind(facet, _keeping(token="tool-key", **{path: {"secret": "tool-key"}}))


@pytest.mark.parametrize(
    ("facet", "path", "entry"),
    [
        ("vm", "etc/tool", {"text": "x"}),
        ("vm", "/home/admin/tool", {"text": "x"}),
        ("vm", "/etc/skel/key", {"secret": "tool-key"}),
        ("user", "/etc/tool", {"text": "x"}),
        ("user", ".ssh/authorized_keys", {"text": "x"}),
        ("user", ".config/tool/key", {"secret": "another-secret"}),
        ("workspace", "notes.md", {"text": "x"}),
        ("session", "notes.md", {"text": "x"}),
    ],
    ids=[
        "vm-relative",
        "vm-in-a-home",
        "vm-secret-in-skel",
        "account-absolute",
        "account-reserved",
        "foreign-secret",
        "workspace",
        "session",
    ],
)
def test_binding_refuses_files_the_owner_could_not_declare(
    facet: FeatureFacet, path: str, entry: dict[str, str]
) -> None:
    with pytest.raises(StateError) as refused:
        _bind(facet, _keeping(token="tool-key", **{path: entry}))
    assert "double" in str(refused.value)
    assert refused.value.entity_name == "owner"


@pytest.mark.parametrize("field", ["env", "files"])
def test_a_kept_secret_may_not_come_from_a_private_input(field: str) -> None:
    config = {field: {"KEY": {"secret": "private-only"}}, "keep": {".config/key": {"secret": "private-only"}}}
    with pytest.raises(StateError):
        _bind("user", config)
    # A config field that names the same secret is the declaration to keep it.
    _bind("user", {**config, "token": "private-only"})


def test_scope_files_cannot_read_the_private_inputs(monkeypatch) -> None:
    def from_private(self: DoubleFeature) -> dict[str, FileEntry]:
        config = self._config_as(DoubleConfig)
        return {name: FileEntry(TextFileEntry(text="x")) for name in (*config.env, *config.files)}

    monkeypatch.setattr(DoubleFeature, "scope_files", from_private)
    assert _plan({}, {"double": {"env": {"NOTES": "x"}, "files": {"key": {"text": "x"}}}}).files == {}


def test_private_inputs_a_model_defaults_read_as_empty_and_hand_on_no_secret() -> None:
    class DefaultedConfig(DoubleConfig):
        env: EnvTable = Field(default_factory=lambda: {"KEY": EnvEntry(SecretEnvEntry(secret="env-only"))})
        files: dict[PrivateFileName, PrivateFileEntry] = Field(
            default_factory=lambda: {"key": PrivateFileEntry(SecretFileEntry(secret="file-only"))}
        )

    class DefaultedFeature(DoubleFeature):
        @classmethod
        def config_for(cls, facet: Facet | None = None) -> type[DefaultedConfig]:
            return DefaultedConfig

        def scope_files(self) -> dict[str, FileEntry]:
            config = self._config_as(DefaultedConfig)
            assert (config.env, config.files) == ({}, {})
            return dict(super().scope_files())

    feature = DefaultedFeature("dev", {"token": "tool-key"}, facet="user", owner_kind="agent")
    assert set(feature.secret_names()) == {"tool-key", "env-only", "file-only"}
    assert feature.shareable_secret_names() == ("tool-key",)
    for secret in ("env-only", "file-only"):
        config = _keeping(token="tool-key", **{".config/key": {"secret": secret}})
        with pytest.raises(StateError, match=secret):
            accepted_scope_files(DefaultedFeature, config, facet="user", owner_kind="agent", owner_name="dev")


@pytest.mark.parametrize("error", [KeyError("config-value"), None], ids=["key-error", "invalid-entry"])
def test_an_exception_from_scope_files_is_a_refusal_that_quotes_no_config_value(monkeypatch, error) -> None:
    def failing(self: DoubleFeature) -> dict[str, FileEntry]:
        if error is not None:
            raise error
        return {"notes": FileEntry.model_validate({"text": "x", "mode": "config-value"})}

    monkeypatch.setattr(DoubleFeature, "scope_files", failing)
    with pytest.raises(StateError) as refused:
        _bind("user", {})
    assert "double" in str(refused.value) and "config-value" not in str(refused.value)
    assert (refused.value.entity_kind, refused.value.entity_name) == ("agent", "owner")


def test_an_entry_the_table_refuses_quotes_no_value(monkeypatch) -> None:
    entry = {"source": "config-value::nowhere"}
    monkeypatch.setattr(DoubleFeature, "scope_files", lambda self: {"notes": entry})
    with pytest.raises(StateError) as refused:
        _bind("user", {})
    assert "notes" in str(refused.value) and "config-value" not in str(refused.value)


@pytest.mark.parametrize("returned", [["notes"], {"notes": "text"}, {"notes": {"text": 1}}])
def test_binding_refuses_a_return_value_that_is_no_files_table(monkeypatch, returned: object) -> None:
    monkeypatch.setattr(DoubleFeature, "scope_files", lambda self: returned)
    with pytest.raises(StateError):
        _bind("user", {})


def test_the_plan_joins_feature_files_below_authored_ones_and_names_who_declared_each() -> None:
    plan = _plan(
        {"notes": {"text": "authored\n"}, "shared": {"text": "authored\n"}},
        {
            "double": _keeping(token="tool-key", key={"secret": "tool-key"}, shared={"text": "from double\n"}),
            # Both features also keep ``shared``, which the author settled.
            "second": _keeping(shared={"text": "from second\n"}, tool={"text": "t\n", "mode": "0700"}),
        },
    )

    assert {key: (planned.mode, planned.declared_by) for key, planned in plan.files.items()} == {
        "notes": (0o600, ("agent-template", "team")),
        "shared": (0o600, ("agent-template", "team")),
        "key": (0o600, ("feature", "double")),
        "tool": (0o700, ("feature", "second")),
    }
    registered: list[str] = []
    plan.register_secrets(cast("Resolver", type("_Resolver", (), {"register_name": staticmethod(registered.append)})))
    assert registered == ["tool-key"]


@pytest.mark.parametrize(
    ("files", "first", "second", "named"),
    [
        ({}, {"same": {"text": "x"}}, {"same": {"text": "x"}}, ("double", "second")),
        ({}, {"tool": {"text": "x"}}, {"tool/key": {"text": "x"}}, ("double", "second")),
        ({"tool": {"text": "x"}}, {"tool/key": {"text": "x"}}, {}, ("team", "double")),
    ],
    ids=["one-path", "features-nest", "nests-in-an-authored-file"],
)
def test_paths_that_collide_or_nest_are_refused_naming_both_sides(
    files: dict[str, Any], first: dict[str, Any], second: dict[str, Any], named: tuple[str, str]
) -> None:
    with pytest.raises(ConfigError) as refused:
        _plan(files, {"double": _keeping(**first), "second": _keeping(**second)})
    assert all(name in str(refused.value) for name in named)
    # Naming the authoring template is no remedy; naming each feature to deactivate is, where one was at fault.
    if files:
        assert "double" in (refused.value.hint or "")


def test_only_the_features_at_fault_are_unavailable() -> None:
    template = resolve_from_dict_with_provenance(
        {
            "team": AgentTemplate.model_validate(
                {"name": "team", "features": {"double": _keeping(notes={"text": "x"}), "second": {}}}
            )
        },
        "team",
        instance_name="dev",
    ).value
    assert unavailable_features(_registry(), "agent", "dev", template) == ()
    assert unavailable_features(_registry(disabled=True), "agent", "dev", template) == ("double",)


def test_a_feature_that_cannot_be_bound_refuses_the_plan_rather_than_leaving_its_files_out() -> None:
    with pytest.raises(StateError):
        _plan({}, {"double": _keeping(notes={"text": "x"})}, disabled=True)


def test_a_workspace_s_table_is_the_authored_one_whether_or_not_its_features_bind() -> None:
    features = {"double": CapabilityConfig.model_validate({})}
    template = ResolvedTemplate("default", files={}, features=features)
    assert scope_files_table(_registry(disabled=True), "workspace", "work", template) == {}


def test_a_vm_and_its_admin_read_as_current_with_their_features_files_and_pending_without(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, captured_output: CapturedOutput
) -> None:
    from agentworks.bootstrap import build_registry
    from agentworks.declared_files.record import PlaintextContent, RecordedFile, write_files
    from agentworks.plugins import SYSTEM_PLUGINS, Plugin
    from agentworks.vms.admin_templates import resolve_live_template as resolve_admin
    from agentworks.vms.manager._helpers import _resolve_vm_admin_env_scopes
    from agentworks.vms.manager.inspect import _vm_instance_state
    from agentworks.vms.templates import resolve_live_template as resolve_vm

    monkeypatch.setitem(SYSTEM_PLUGINS, "doubles", Plugin(name="doubles", capabilities={"feature": (DoubleFeature,)}))
    kept: dict[FilesComponent, str] = {"vm": "/etc/tool/kept", "admin": ".config/kept"}

    def registry(*, active: bool) -> Registry:
        features = {
            component: {"double": _keeping(**{path: {"text": "x\n"}})} if active else {}
            for component, path in kept.items()
        }
        return build_registry(
            write_operator_config(
                tmp_path,
                '\n[plugins]\nsystem = ["proxmox", "doubles"]\n',
                manifests=[
                    proxmox_site(),
                    *(
                        ManifestDoc(f"{component}-template", "default", {"features": features[component]})
                        for component in kept
                    ),
                ],
            )
        )

    def comparisons(registry: Registry) -> dict[str, tuple[str, list[str]]]:
        inspection = db.instance_state.inspect_owner_state("vm", "box")
        state, _ = _vm_instance_state(registry, vm, inspection)
        return {
            item.key: (item.state, [difference.field for difference in item.differences])
            for item in state.comparisons
            if item.key in ("vm-files", "admin-files")
        }

    vm = db.insert_vm("box", site="proxmox", hostname="box")
    active = registry(active=True)
    declared: dict[FilesComponent, DeclaresFiles] = {
        "vm": resolve_vm(db, active, "box", None),
        "admin": resolve_admin(db, active, "box", None),
    }
    for component, declaration in declared.items():
        entries = {
            key: RecordedFile(
                declared_mode(component, file.entry), ("feature", "double"), PlaintextContent(_sha256("x\n"))
            )
            for key, file in scope_files_table(active, component, "box", declaration).items()
        }
        assert set(entries) == {kept[component]}
        write_files(db, "vm", "box", component, entries, operation="vm-create")

    assert comparisons(active) == {"vm-files": ("match", []), "admin-files": ("match", [])}
    _resolve_vm_admin_env_scopes(db, active, vm)
    assert captured_output.warnings == []

    dropped = registry(active=False)
    assert comparisons(dropped) == {"vm-files": ("drift", [kept["vm"]]), "admin-files": ("drift", [kept["admin"]])}
    _resolve_vm_admin_env_scopes(db, dropped, vm)
    assert len(captured_output.warnings) == 2
