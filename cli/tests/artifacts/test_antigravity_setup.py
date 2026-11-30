"""Antigravity setup preserves native scopes, activation and guarded ownership."""

from __future__ import annotations

import json
import stat
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from agentworks.artifacts.application import OwnedArtifactFile
from agentworks.artifacts.model import ArtifactType
from agentworks.artifacts.native.common import persona_options
from agentworks.artifacts.native.mcp import apply_mcp, render_mcp
from agentworks.artifacts.publication import publish_artifacts
from agentworks.capabilities.harness_integration.settings import SettingsMapping
from agentworks.capabilities.harness_integration.setup import WorkspaceSetupInvocation
from agentworks.errors import ConfigError, ExternalError
from agentworks.harness_setup.model import NativeClaim, SetupRecord
from agentworks.plugins.antigravity.artifacts import outer_artifacts, session_artifacts
from agentworks.plugins.antigravity.setup import AntigravityUserConfig, user_init, workspace_init
from tests.artifacts._fixtures import received
from tests.artifacts.test_native_delivery import artifact, context
from tests.artifacts.test_native_mcp import server
from tests.native_setup_fixtures import LocalFixtureAccount, invocation


def test_native_files_keep_guidance_owners_and_complete_skill_packages():
    hint = artifact(ArtifactType.HINT)
    rule = artifact(ArtifactType.RULE)
    skill = artifact(ArtifactType.SKILL)
    agent = artifact(ArtifactType.AGENT, options={"antigravity": {"mainAgent": False, "subagent": True}})
    result = outer_artifacts(received(hint, rule, skill, agent), "/native")
    assert not result.deferred
    rules = [file for file in result.files if file.path.startswith("/native/rules/")]
    assert len(rules) == 2
    for file in rules:
        header, body = file.data.decode().split("---\n")[1:]
        assert yaml.safe_load(header)["trigger"] == "always_on"
        assert hint.content.text in body or rule.content.text in body
    members = {
        Path(file.path).relative_to("/native/skills/review").as_posix(): file
        for file in result.files
        if file.package_root
    }
    assert set(members) == {member.path for member in skill.content.members}
    for member in skill.content.members:
        assert members[member.path].data == member.data
        assert members[member.path].executable is member.executable
    persona = next(file for file in result.files if file.native_identity == "agent:review")
    header, body = persona.data.decode().split("---\n")[1:]
    assert yaml.safe_load(header) == {
        "name": "review",
        "description": agent.content.description,
        "mainAgent": False,
        "subagent": True,
    }
    assert body == agent.content.text


def test_unrepresentable_skill_activation_and_truncated_rule_defer_independently():
    skill = artifact(ArtifactType.SKILL)
    skill = replace(
        skill,
        content=replace(
            skill.content,
            metadata_json=json.dumps({"name": "review", "description": "Review", "disable-model-invocation": True}),
        ),
    )
    rule = artifact(ArtifactType.RULE)
    rule = replace(rule, content=replace(rule.content, text="a" * 24_000))
    agent = artifact(ArtifactType.AGENT)
    result = outer_artifacts(received(skill, rule, agent), "/native")
    assert {entry.input_id for entry in result.deferred} == {skill.identity, rule.identity}
    assert {origin for file in result.files for origin in file.origins} == {agent.origin_identity}


def test_session_inputs_remain_terminal_deferrals_without_files_or_argv():
    items = tuple(artifact(kind) for kind in ArtifactType)
    result = session_artifacts(context(*items), extra_args=["--add-dir", "/other"])
    assert not result.application.files and not result.argv
    assert {entry.input_id for entry in result.application.deferred} == {item.identity for item in items}
    assert {entry.destination for entry in result.application.deferred} == {"session"}


def test_persona_option_validation_distinguishes_false_from_zero_integer():
    agent = artifact(ArtifactType.AGENT, options={"antigravity": {"mainAgent": False}})
    assert persona_options(agent, "antigravity", {"mainAgent": bool}) == {"mainAgent": False}
    agent = artifact(ArtifactType.AGENT, options={"antigravity": {"limit": 0}})
    with pytest.raises(ConfigError):
        persona_options(agent, "antigravity", {"limit": int})


def test_unsupported_native_agent_controls_defer_without_losing_independent_rules():
    agent = artifact(ArtifactType.AGENT, options={"antigravity": {"unsupported": "value"}})
    rule = artifact(ArtifactType.RULE)
    result = outer_artifacts(received(agent, rule), "/native")
    assert [entry.input_id for entry in result.deferred] == [agent.identity]
    assert {origin for file in result.files for origin in file.origins} == {rule.origin_identity}


def test_mcp_projection_forwards_environment_without_resolving_it(monkeypatch):
    monkeypatch.setenv("TOKEN", "private-value-not-to-publish")
    stdio = server(definition={"type": "stdio", "command": "server", "env": {"TOKEN": "${TOKEN}", "PUBLIC": "literal"}})
    http = server(definition={"type": "http", "url": "https://example.test/mcp", "headers": {"X-Public": "literal"}})
    assert render_mcp(stdio, "antigravity") == {"command": "server", "args": [], "env": {"PUBLIC": "literal"}}
    assert render_mcp(http, "antigravity") == {
        "serverUrl": "https://example.test/mcp",
        "headers": {"X-Public": "literal"},
    }
    unsupported = server(
        definition={"type": "http", "url": "https://example.test/mcp", "headers": {"Authorization": "Bearer ${TOKEN}"}}
    )
    with pytest.raises(ConfigError):
        render_mcp(unsupported, "antigravity")


@pytest.fixture
def account(tmp_path):
    if sys.platform != "linux":
        pytest.skip("Runs Linux guest file and discovery programs")
    return LocalFixtureAccount(tmp_path / "guest")


def prior(*, files=(), claims=()) -> SetupRecord:
    return SetupRecord(
        component="agent",
        integration="antigravity",
        destination_id="a" * 64,
        declaration={},
        artifact_files=files,
        claims=claims,
    )


def publish(call, result, previous=()) -> tuple[OwnedArtifactFile, ...]:
    return publish_artifacts(call.files, result.files, previous, lambda files: None, roots=(call.home,)).files


def test_user_mapping_and_mcp_use_separate_native_roles_and_retain_unrelated_values(account):
    source = account.root / "settings.json"
    source.write_text('{"model":"selected"}')
    settings = account.home / ".gemini/antigravity-cli/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"foreign":true}')
    claims: list[tuple[NativeClaim, ...]] = []
    item = server()
    call = replace(invocation(account, claims), artifacts=received(item))
    config = AntigravityUserConfig(settings=SettingsMapping(source=str(source), strategy="merge-overwrite"))
    result = user_init(call, config=config)
    assert not result.files and not result.deferred
    assert json.loads(settings.read_bytes()) == {"model": "selected", "foreign": True}
    path = account.home / ".gemini/config/mcp_config.json"
    assert json.loads(path.read_bytes()) == {"mcpServers": {"inventory": {"command": "server", "args": []}}}
    assert stat.S_IMODE(settings.stat().st_mode) == stat.S_IMODE(path.stat().st_mode) == 0o600
    before = settings.read_bytes()
    user_init(replace(call, artifacts=received(), prior=prior(claims=claims[-1])), config=AntigravityUserConfig())
    assert settings.read_bytes() == before
    assert json.loads(path.read_bytes()) == {"mcpServers": {}}


@pytest.mark.parametrize(
    "strategy, expected",
    [
        ("replace", {"model": "mapped"}),
        ("merge-overwrite", {"model": "mapped", "kept": True}),
        ("merge-preserve", {"model": "native", "kept": True}),
        ("skip-existing", {"model": "native", "kept": True}),
    ],
)
def test_user_settings_policies_use_native_preferences_only(account, strategy, expected):
    source = account.root / "mapping.json"
    source.write_text('{"model":"mapped"}')
    path = account.home / ".gemini/antigravity-cli/settings.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"model":"native","kept":true}')
    config = AntigravityUserConfig(settings=SettingsMapping(source=str(source), strategy=strategy))
    user_init(invocation(account, []), config=config)
    assert json.loads(path.read_bytes()) == expected
    assert not (account.home / ".gemini/config/mcp_config.json").exists()


def test_mcp_reference_deferral_retains_previous_claim_and_external_edits(account):
    claims: list[tuple[NativeClaim, ...]] = []
    item = server()
    call = replace(invocation(account, claims), artifacts=received(item))
    path = account.home / ".gemini/config/mcp_config.json"
    apply_mcp("antigravity", call, destination=str(path))
    previous = claims[-1]
    before = path.read_bytes()
    changed = server(
        definition={"type": "http", "url": "https://example.test/mcp", "headers": {"Authorization": "Bearer ${TOKEN}"}}
    )
    claims.clear()
    result = apply_mcp(
        "antigravity", replace(call, prior=prior(claims=previous), artifacts=received(changed)), destination=str(path)
    )
    assert [entry.input_id for entry in result.deferred] == [changed.identity]
    assert path.read_bytes() == before and claims == []
    document = json.loads(before)
    document["mcpServers"]["inventory"]["command"] = "operator-edit"
    path.write_text(json.dumps(document))
    baseline = path.read_bytes()
    reports: list[str] = []
    apply_mcp(
        "antigravity",
        replace(call, prior=prior(claims=previous), artifacts=received(), report_incomplete=reports.append),
        destination=str(path),
    )
    assert reports and path.read_bytes() == baseline and claims == []


def test_native_skill_publication_retries_and_retires_only_unchanged_members(account):
    skill = artifact(ArtifactType.SKILL)
    call = replace(invocation(account, []), artifacts=received(skill))
    plan = user_init(call, config=AntigravityUserConfig())
    owned = publish(call, plan)
    assert len(owned) == len(skill.content.members)
    script = account.home / ".gemini/config/skills/review/scripts/check.sh"
    assert stat.S_IMODE(script.stat().st_mode) & 0o111
    again = user_init(replace(call, prior=prior(files=owned)), config=AntigravityUserConfig())
    assert not again.deferred
    script.write_text("operator edit")
    retired = user_init(replace(call, prior=prior(files=owned), artifacts=received()), config=AntigravityUserConfig())
    remaining = publish(call, retired, owned)
    assert script.read_text() == "operator edit"
    assert {file.path for file in remaining} == {str(script), str(script.parents[1] / "SKILL.md")}
    assert not (script.parents[1] / "data/logo.bin").exists()


@pytest.mark.parametrize("name_header", ["review", '"review"', "'review'", '"review" # comment', "'review' # comment"])
def test_foreign_registration_names_are_observed_without_reading_bodies(account, name_header):
    path = account.home / ".gemini/config/agents/other.md"
    path.parent.mkdir(parents=True)
    path.write_text(f"---\nname: {name_header}\ndescription: Native agent\n---\nprivate-body-not-for-logs\n")
    agent, rule = artifact(ArtifactType.AGENT), artifact(ArtifactType.RULE)
    call = replace(invocation(account, []), artifacts=received(agent, rule))
    result = user_init(call, config=AntigravityUserConfig())
    assert [entry.input_id for entry in result.deferred] == [agent.identity]
    assert {origin for file in result.files for origin in file.origins} == {rule.origin_identity}
    assert all("private-body-not-for-logs" not in output for output in account.logged_output)


@pytest.mark.parametrize(
    "policy", [{"exclude": ["review"]}, {"entries": [{"path": "/shared"}]}, {"exclude": ["skills/review"]}]
)
def test_skill_manifest_policy_defers_skills_but_keeps_rules_and_mcp(account, policy):
    manifest = account.home / ".gemini/config/skills.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps(policy))
    skill, rule, mcp = artifact(ArtifactType.SKILL), artifact(ArtifactType.RULE), artifact(ArtifactType.MCP_SERVER)
    result = user_init(
        replace(invocation(account, []), artifacts=received(skill, rule, mcp)), config=AntigravityUserConfig()
    )
    assert [entry.input_id for entry in result.deferred] == [skill.identity]
    assert {origin for file in result.files for origin in file.origins} == {rule.origin_identity}
    assert (manifest.parent / "mcp_config.json").is_file()


def test_unreadable_policy_retains_prior_effects_and_prevents_other_native_writes(account):
    skill = artifact(ArtifactType.SKILL)
    call = replace(invocation(account, []), artifacts=received(skill))
    owned = publish(call, user_init(call, config=AntigravityUserConfig()))
    manifest = account.home / ".gemini/config/skills.json"
    manifest.write_text("malformed policy")
    source = account.root / "mapping.json"
    source.write_text('{"model":"new"}')
    config = AntigravityUserConfig(settings=SettingsMapping(source=str(source), strategy="replace"))
    with pytest.raises(ExternalError):
        user_init(replace(call, prior=prior(files=owned), artifacts=received(skill, server())), config=config)
    assert all(Path(file.path).is_file() for file in owned)
    assert not (account.home / ".gemini/antigravity-cli/settings.json").exists()
    assert not (manifest.parent / "mcp_config.json").exists()


def test_cli_priority_skill_root_does_not_let_user_setup_claim_a_shadowed_name(account):
    path = account.home / ".gemini/skills/review/SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: review\ndescription: Priority native skill\n---\nNative body\n")
    skill = artifact(ArtifactType.SKILL)
    result = user_init(replace(invocation(account, []), artifacts=received(skill)), config=AntigravityUserConfig())
    assert not result.files and [entry.input_id for entry in result.deferred] == [skill.identity]


def test_native_roots_outside_the_account_home_refuse_before_mapping_or_mcp_writes(account):
    external = account.root / "outside-native-home"
    external.mkdir()
    (account.home / ".gemini").symlink_to(external, target_is_directory=True)
    source = account.root / "mapping.json"
    source.write_text('{"model":"mapped"}')
    config = AntigravityUserConfig(settings=SettingsMapping(source=str(source), strategy="replace"))
    with pytest.raises(ExternalError):
        user_init(replace(invocation(account, []), artifacts=received(server())), config=config)
    assert list(external.iterdir()) == []


@pytest.mark.parametrize("outside_role", ["config", "antigravity-cli"])
def test_native_roles_are_checked_only_when_the_operation_uses_them(account, outside_role):
    external = account.root / "outside-role"
    external.mkdir()
    (account.home / ".gemini").mkdir()
    (account.home / ".gemini" / outside_role).symlink_to(external, target_is_directory=True)
    if outside_role == "config":
        source = account.root / "mapping.json"
        source.write_text('{"model":"mapped"}')
        result = user_init(
            invocation(account, []),
            config=AntigravityUserConfig(settings=SettingsMapping(source=str(source), strategy="replace")),
        )
        assert not result.files and not result.deferred
        assert json.loads((account.home / ".gemini/antigravity-cli/settings.json").read_bytes()) == {"model": "mapped"}
    else:
        rule = artifact(ArtifactType.RULE)
        result = user_init(replace(invocation(account, []), artifacts=received(rule)), config=AntigravityUserConfig())
        assert result.files and not result.deferred
    assert list(external.iterdir()) == []


def test_unfamiliar_catalog_yaml_name_forms_defer_without_guessing(account):
    path = account.home / ".gemini/config/agents/other.md"
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: >-\n  review\ndescription: Agent\n---\nBody\n")
    agent, rule = artifact(ArtifactType.AGENT), artifact(ArtifactType.RULE)
    result = user_init(
        replace(invocation(account, []), artifacts=received(agent, rule)), config=AntigravityUserConfig()
    )
    assert [entry.input_id for entry in result.deferred] == [agent.identity]
    assert {origin for file in result.files for origin in file.origins} == {rule.origin_identity}


@pytest.mark.parametrize("policy", ["parent-manifest", "legacy-alias", "personal-directory"])
def test_workspace_discovery_scopes_defer_only_affected_catalogs(account, policy):
    repo = account.root / "repo"
    workspace = repo / "workspace"
    workspace.mkdir(parents=True)
    (repo / ".git").mkdir()
    if policy == "parent-manifest":
        manifest = repo / ".agents/skills.json"
        manifest.parent.mkdir()
        manifest.write_text('{"exclude":["review"]}')
    elif policy == "legacy-alias":
        (repo / ".agent/skills").mkdir(parents=True)
    else:
        config = repo / ".gemini/config.json"
        config.parent.mkdir()
        config.write_text('{"personal_customization_dir":"people/{user}"}')
    skill, rule = artifact(ArtifactType.SKILL), artifact(ArtifactType.RULE)
    access = account.access()
    call = WorkspaceSetupInvocation(
        vm=object(),
        access=access,
        files=access.files(),
        prior=None,
        checkpoint=lambda claims: None,
        workspace_name="fixture",
        root=str(workspace),
        linux_group="",
        artifacts=received(skill, rule),
    )
    result = workspace_init(call)
    assert [entry.input_id for entry in result.deferred] == [skill.identity]
    assert {origin for file in result.files for origin in file.origins} == {rule.origin_identity}
    assert all(file.path.startswith(str(workspace / ".agents")) for file in result.files)


@pytest.mark.parametrize("modified", [False, True])
def test_unchanged_managed_rename_spends_retirement_but_external_name_edit_does_not(account, modified):
    first = artifact(ArtifactType.AGENT)
    call = replace(invocation(account, []), artifacts=received(first))
    owned = publish(call, user_init(call, config=AntigravityUserConfig()))
    original = Path(owned[0].path)
    if modified:
        original.write_bytes(original.read_bytes().replace(b"name: review", b"name: other"))
    other = artifact(ArtifactType.AGENT, name="other")
    result = user_init(
        replace(call, prior=prior(files=owned), artifacts=received(other)), config=AntigravityUserConfig()
    )
    if modified:
        assert not result.files and [entry.input_id for entry in result.deferred] == [other.identity]
    else:
        assert not result.deferred
        published = publish(call, result, owned)
        assert not original.exists()
        assert len(published) == 1 and Path(published[0].path).name == "other.md"
