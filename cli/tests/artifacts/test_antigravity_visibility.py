"""Actual launch-user policy can hide otherwise handled workspace registrations."""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

from agentworks import output
from agentworks.artifacts.application import OwnedArtifactFile, SessionArtifactContext
from agentworks.artifacts.model import ArtifactInputs, ArtifactType
from agentworks.capabilities.base import RunContext
from agentworks.capabilities.harness_integration import HarnessLaunchIntent
from agentworks.errors import ExternalError, StateError
from agentworks.execution.requests import Bytes, PythonProgram
from agentworks.execution.results import Completed, Result
from agentworks.harness_setup.outcomes import Redactor
from agentworks.plugins.antigravity import harness_integration, visibility
from agentworks.plugins.antigravity.harness_integration import AntigravityIntegration
from tests.artifacts._fixtures import received
from tests.artifacts.test_native_delivery import artifact
from tests.native_setup_fixtures import LocalFixtureAccount
from tests.vm_access_support import Admin, RecordingVMAccess


def ancestor(kind="skill", name="review", *, root="/workspace/.agents", member=None) -> OwnedArtifactFile:
    package = f"{root}/skills/{name}" if kind == "skill" else None
    path = f"{package}/{member or 'SKILL.md'}" if package else f"{root}/{kind}s/{name}.md"
    return OwnedArtifactFile(
        path=path, sha256="a" * 64, origins=("b" * 64,), native_identity=f"{kind}:{name}", package_root=package
    )


def context(*files, redactor=None, environment=None) -> SessionArtifactContext:
    return SessionArtifactContext(
        inputs=ArtifactInputs(),
        home="/managed/fallback/home",
        directory="/managed/fallback/home/artifacts",
        session_uuid="e1bec3d6-1cec-4c4c-8418-23ae07929548",
        run_id="af4eb8eb-abdd-434e-9bb9-317586b4f878",
        ancestor_files=files,
        redactor=redactor or Redactor(),
        environment=environment or {},
    )


@pytest.fixture
def account(tmp_path):
    if sys.platform != "linux":
        pytest.skip("Runs Linux target observation programs")
    return LocalFixtureAccount(tmp_path / "guest")


def native_skill(
    account: LocalFixtureAccount, role: str = "shared", *, folder: str = "review", name: str | None = "review"
) -> Path:
    root = account.home / (".gemini/skills" if role == "shared" else ".gemini/antigravity-cli/skills")
    entry = root / folder / "SKILL.md"
    entry.parent.mkdir(parents=True)
    header = "" if name is None else f"name: {name}\n"
    entry.write_text(f"---\n{header}description: Fixture skill\n---\nNATIVE_PRIVATE_BODY\n")
    return entry


def manifest(account: LocalFixtureAccount, kind, policy) -> Path:
    path = account.home / ".gemini/config" / f"{kind}s.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(policy))
    return path


def observations(account: LocalFixtureAccount, *files) -> set[tuple[str, str]]:
    entries = visibility._registrations(context(*files))
    result = account.access().run(
        PythonProgram(
            visibility._PROBE,
            stdin=Bytes(json.dumps({"entries": entries}).encode()),
            login=True,
            interactive=True,
        )
    )
    assert result.require_completed("fixture") == 0
    value = next(
        line.split("=", 1)[1]
        for line in result.stdout.decode().splitlines()
        if line.startswith("AGW_ANTIGRAVITY_VISIBILITY=")
    )
    return {(entries[index][0], code) for index, code in json.loads(value)}


def test_no_confirmed_ancestor_registrations_does_not_inspect_the_account():
    access = RecordingVMAccess([], Admin())
    current = replace(context(), inputs=received(artifact(ArtifactType.SKILL)))
    visibility.warn_ancestor_visibility(access, current)
    assert access.calls == []


def test_elided_inputs_and_supporting_skill_members_still_identify_one_registration(account, monkeypatch):
    native_skill(account)
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    access = account.access()
    current = context(
        ancestor(member="resources/fixture.txt"),
        ancestor(member="scripts/tool.sh"),
        environment={"PUBLIC_FIXTURE": "forwarded"},
    )
    assert not current.inputs
    visibility.warn_ancestor_visibility(access, current)
    assert len(warnings) == 1 and "review" in warnings[0]
    assert len(access.calls) == 1
    request = access.calls[0].request
    assert request.env == {"PUBLIC_FIXTURE": "forwarded"}
    assert json.loads(request.stdin.data) == {
        "entries": [["skill:review", "/workspace/.agents/skills/review/SKILL.md"]]
    }


@pytest.mark.parametrize("role", ["cli", "shared"])
@pytest.mark.parametrize("folder,name", [("other-folder", "review"), ("other-folder", '"review"'), ("review", None)])
def test_both_cli_priority_roots_can_shadow_workspace_skill_names(account, role, folder, name):
    native_skill(account, role, folder=folder, name=name)
    assert observations(account, ancestor()) == {("skill:review", f"shadow-{role}")}


@pytest.mark.parametrize(
    "kind,excluded",
    [("skill", "review"), ("rule", "review"), ("rule", "review.md"), ("agent", "review"), ("agent", "review.md")],
)
def test_personal_manifest_exclusions_apply_to_handled_workspace_registrations(account, kind, excluded):
    manifest(account, kind, {"exclude": [excluded]})
    assert observations(account, ancestor(kind)) == {(f"{kind}:review", "excluded")}


@pytest.mark.parametrize("kind", ["skill", "rule", "agent"])
def test_unrelated_exclusions_do_not_warn(account, kind):
    manifest(account, kind, {"exclude": ["another-name"]})
    assert observations(account, ancestor(kind)) == set()


@pytest.mark.parametrize("kind", ["skill", "agent"])
def test_normal_personal_registrations_do_not_shadow_higher_priority_workspace_ones(account, kind):
    path = account.home / ".gemini/config" / f"{kind}s" / ("review/SKILL.md" if kind == "skill" else "review.md")
    path.parent.mkdir(parents=True)
    path.write_text("---\nname: review\ndescription: Personal registration\n---\nPRIVATE_LOWER_PRIORITY_BODY\n")
    assert observations(account, ancestor(kind)) == set()


@pytest.mark.parametrize("kind", ["skill", "rule", "agent"])
@pytest.mark.parametrize(
    "policy",
    [
        {"entries": [{"path": "/external"}]},
        {"inherits": [{"path": "/external.json"}]},
        {"exclude": ["relative/review"]},
    ],
)
def test_complex_personal_policy_is_explicitly_unverified_for_its_catalog(account, kind, policy):
    manifest(account, kind, policy)
    assert observations(account, ancestor(kind), ancestor("agent" if kind != "agent" else "rule")) == {
        (f"{kind}:review", "policy-unsupported")
    }


@pytest.mark.parametrize("failure", ["malformed", "directory", "oversize", "symlink", "ancestor-symlink"])
def test_uninspectable_personal_manifest_reports_unknown_without_reading_outside_home(account, failure):
    outside = account.root / "private"
    outside.mkdir()
    path = manifest(account, "rule", {})
    if failure == "malformed":
        path.write_text("PRIVATE_MALFORMED_BODY")
    elif failure == "directory":
        path.unlink()
        path.mkdir()
    elif failure == "oversize":
        path.write_bytes(b"x" * 65537)
    elif failure == "symlink":
        secret = outside / "private.json"
        secret.write_text('{"exclude":["review"],"private":"PRIVATE_LINK_BODY"}')
        path.unlink()
        path.symlink_to(secret)
    else:
        path.unlink()
        path.parent.rmdir()
        path.parent.symlink_to(outside, target_is_directory=True)
        (outside / "rules.json").write_text('{"exclude":["review"],"private":"PRIVATE_PARENT_LINK_BODY"}')
    assert observations(account, ancestor("rule")) == {("rule:review", "policy-unreadable")}
    assert all("PRIVATE_" not in output for output in account.logged_output)


@pytest.mark.parametrize("role", ["cli", "shared"])
def test_uninspectable_priority_catalog_is_an_explicit_unknown(account, role):
    entry = native_skill(account, role)
    entry.write_text("---\nname: >-\n  review\n---\nPRIVATE_NATIVE_BODY\n")
    assert observations(account, ancestor()) == {("skill:review", f"catalog-unreadable-{role}")}


@pytest.mark.parametrize("role", ["cli", "shared"])
def test_priority_catalog_symlinks_are_reported_without_reading_external_metadata(account, role):
    outside = account.root / "private-skills/review/SKILL.md"
    outside.parent.mkdir(parents=True)
    outside.write_text("---\nname: review\ndescription: Private\n---\nPRIVATE_LINKED_SKILL_BODY\n")
    root = account.home / (".gemini/skills" if role == "shared" else ".gemini/antigravity-cli/skills")
    root.parent.mkdir(parents=True)
    root.symlink_to(outside.parent.parent, target_is_directory=True)
    assert observations(account, ancestor()) == {("skill:review", f"catalog-unreadable-{role}")}
    assert all("PRIVATE_LINKED_SKILL_BODY" not in text for text in account.logged_output)


def test_priority_catalog_inventory_is_bounded(account):
    root = account.home / ".gemini/skills"
    root.mkdir(parents=True)
    for index in range(513):
        (root / f"item-{index}").mkdir()
    assert observations(account, ancestor()) == {("skill:review", "catalog-unreadable-shared")}


def snapshot(root: Path) -> dict[str, tuple[int, str | bytes | None, int]]:
    return {
        str(path.relative_to(root)): (
            stat.S_IMODE(path.lstat().st_mode),
            os.readlink(path) if path.is_symlink() else path.read_bytes() if path.is_file() else None,
            path.lstat().st_mtime_ns,
        )
        for path in root.rglob("*")
    }


def test_visibility_warning_is_redacted_and_never_mutates_native_files(account, monkeypatch):
    secret = uuid4().hex
    name = "review-" + secret
    native_skill(account, name=name)
    manifest(account, "rule", {"exclude": [name]})
    before = snapshot(account.root)
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    visibility.warn_ancestor_visibility(
        account.access(), context(ancestor(name=name), ancestor("rule", name=name), redactor=Redactor((secret,)))
    )
    assert len(warnings) == 2
    assert all(secret not in text and "NATIVE_PRIVATE_BODY" not in text for text in warnings)
    assert all("\x1b" not in text and "\n" not in text and len(text.encode()) <= 2048 for text in warnings)
    assert all(secret not in output and "NATIVE_PRIVATE_BODY" not in output for output in account.logged_output)
    assert snapshot(account.root) == before


@pytest.mark.parametrize("stage", ["transport", "status", "protocol"])
def test_failed_observation_remains_redacted_and_advisory(monkeypatch, stage):
    secret = uuid4().hex
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    access = RecordingVMAccess([], Admin())
    if stage == "transport":
        access.default_outcome = ExternalError(secret, hint=secret)
    elif stage == "status":
        access.default_outcome = Result(Completed(3), b"", secret.encode())
    else:
        access.default_outcome = Result(Completed(0), secret.encode())
    visibility.warn_ancestor_visibility(access, context(ancestor(), redactor=Redactor((secret,))))
    assert len(warnings) == 1 and secret not in warnings[0]


def integration(current, *, admin, state=None) -> AntigravityIntegration:
    return AntigravityIntegration(
        "antigravity",
        {},
        session_name="s1",
        vm_name="box",
        workspace_name="ws1",
        workspace_path="/workspace",
        target=None,
        admin=admin,
        state={} if state is None else state,
        artifact_context=current,
    )


@pytest.mark.parametrize("admin", [False, True])
def test_launch_observes_the_selected_account_after_binding_and_before_recorder(tmp_path, monkeypatch, admin):
    if sys.platform != "linux":
        pytest.skip("Runs Linux target observation programs")
    accounts = [LocalFixtureAccount(tmp_path / "admin"), LocalFixtureAccount(tmp_path / "agent")]
    targets = [account.access() for account in accounts]
    selected = 0 if admin else 1
    native_skill(accounts[selected])
    events = []
    warnings: list[str] = []
    monkeypatch.setattr(output, "warn", warnings.append)
    monkeypatch.setattr(
        harness_integration, "resumable_conversation", lambda access, **kwargs: events.append(("binding", access))
    )
    native_check = visibility.warn_ancestor_visibility

    def check(access, current):
        events.append(("visibility", access))
        native_check(access, current)

    monkeypatch.setattr(harness_integration, "warn_ancestor_visibility", check)
    monkeypatch.setattr(
        harness_integration, "install_recorder", lambda access, **kwargs: events.append(("recorder", access))
    )
    result = integration(context(ancestor()), admin=admin).start(
        RunContext(admin_access=targets[0], agent_access=targets[1]), intent=HarnessLaunchIntent.CREATE
    )
    assert len(warnings) == 1
    assert events == [(stage, targets[selected]) for stage in ("binding", "visibility", "recorder")]
    assert len(targets[selected].calls) == 1 and not targets[1 - selected].calls
    assert not result.artifacts.files and not result.artifacts.deferred


@pytest.mark.parametrize("invalid_state", [False, True])
def test_strict_binding_refusals_still_precede_visibility_and_recorder(monkeypatch, invalid_state):
    events = []
    monkeypatch.setattr(harness_integration, "resumable_conversation", lambda *args, **kwargs: events.append("binding"))
    monkeypatch.setattr(harness_integration, "warn_ancestor_visibility", lambda *args: events.append("visibility"))
    monkeypatch.setattr(harness_integration, "install_recorder", lambda *args, **kwargs: events.append("recorder"))
    state = {"recording_run_id": "invalid"} if invalid_state else {}
    with pytest.raises(StateError):
        integration(context(ancestor()), admin=True, state=state).start(
            RunContext(admin_access=RecordingVMAccess([], Admin())), intent=HarnessLaunchIntent.RESUME_ONLY
        )
    assert events == ([] if invalid_state else ["binding"])
