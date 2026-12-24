"""A batch agent reinit's declared files: captured once per batch by the coordinator, carried to each worker."""

from __future__ import annotations

import sys
from threading import get_ident
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.agents import initializer, manager
from agentworks.errors import StateError
from agentworks.package_sources import PackageCapture
from tests.agents.test_reinit_batch import REFUSE
from tests.agents.test_reinit_batch import config as config
from tests.agents.test_reinit_batch import fleet as fleet
from tests.agents.test_reinit_batch import outcomes as outcomes
from tests.agents.test_reinit_declaration_freshness import _after_common
from tests.conftest import ManifestDoc, write_manifests
from tests.declared_files._apply_support import applying_no_files, name_selected_identifiers
from tests.orchestrated_fixtures import proxmox_site

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.declared_files.prepare import PreparedFiles

pytestmark = pytest.mark.windows

KEY = ".config/tool/settings"


def _declare(config: Config, files: dict[str, Any], first: dict[str, Any] | None = None) -> None:
    """Declare ``files`` on the default template, and ``first`` on a template only agent ``first`` selects."""
    templates = [ManifestDoc("agent-template", "default", {"git_credentials": ["gh"], "files": files})]
    if first is not None:
        templates.append(ManifestDoc("agent-template", "only-first", {"git_credentials": ["gh"], "files": first}))
    write_manifests(
        config.source_path.parent,
        proxmox_site(),
        ManifestDoc("git-credential", "gh", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
        *templates,
    )


def _count_captures(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, str]]:
    """Record the thread and source of each capture."""
    captured: list[tuple[int, str]] = []
    capture = PackageCapture.capture

    def counting(self: PackageCapture, reference: str, *args: Any, **kwargs: Any) -> Any:
        captured.append((get_ident(), reference))
        return capture(self, reference, *args, **kwargs)

    monkeypatch.setattr(PackageCapture, "capture", counting)
    return captured


@pytest.mark.usefixtures("fleet")
def test_the_coordinator_captures_each_distinct_source_once_per_batch_and_workers_write_its_bytes(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch, outcomes: list[Any], tmp_path: Path
) -> None:
    source = tmp_path / "settings.json"
    source.write_bytes(b'{"theme": "dark"}\n')
    reference = f"file::{source.as_posix()}"
    _declare(config, {KEY: {"source": reference}})
    captured = _count_captures(monkeypatch)
    written: dict[str, dict[str, bytes]] = {}

    def apply(*args: Any, **kwargs: Any) -> None:
        declared: PreparedFiles = kwargs["declared_files"]
        written[kwargs["agent_name"]] = declared.contents(kwargs["values"])

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))

    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert captured == [(get_ident(), reference)]
    assert written == {name: {KEY: b'{"theme": "dark"}\n'} for name in ("first", "second")}
    assert [outcome.status for outcome in outcomes] == ["success", "success"]


@pytest.mark.usefixtures("fleet")
def test_each_worker_s_files_carry_what_their_secret_was_read_from(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AW_SECRET_TOOL_TOKEN", "tool-secret-value")
    name_selected_identifiers(monkeypatch, {"tool-token": "tool--20261211"})
    _declare(config, {KEY: {"secret": "tool-token"}})
    selected: dict[str, dict[str, str]] = {}

    def apply(*args: Any, **kwargs: Any) -> None:
        selected[kwargs["agent_name"]] = kwargs["declared_files"].selected_identifiers

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))

    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert selected == {name: {"tool-token": "tool--20261211"} for name in ("first", "second")}


@pytest.mark.usefixtures("fleet")
def test_nothing_is_captured_before_the_batch_is_confirmed(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / "settings.json").write_bytes(b"{}\n")
    _declare(config, {KEY: {"source": f"file::{(tmp_path / 'settings.json').as_posix()}"}})
    captured = _count_captures(monkeypatch)

    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=False, interaction=REFUSE)

    assert captured == []


@pytest.mark.usefixtures("fleet")
def test_a_blocked_targets_sources_are_not_captured(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch, outcomes: list[Any], tmp_path: Path
) -> None:
    from agentworks.agents.locks import agent_reinit_request
    from agentworks.native_locks import native_locks

    shared, own = tmp_path / "shared.json", tmp_path / "own.json"
    shared.write_bytes(b"{}\n")
    own.write_bytes(b"{}\n")
    _declare(
        config,
        {KEY: {"source": f"file::{shared.as_posix()}"}},
        first={KEY: {"source": f"file::{own.as_posix()}"}},
    )
    db.update_agent_template("first", "only-first")
    captured = _count_captures(monkeypatch)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: None))

    with native_locks(db.path, agent_reinit_request(db, db.get_agent("first"))), pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert [reference for _, reference in captured] == [f"file::{shared.as_posix()}"]
    assert [outcome.status for outcome in outcomes] == ["blocked", "success"]


@pytest.mark.skipif(sys.platform == "win32", reason="a Windows file has no executable bit to capture")
@pytest.mark.usefixtures("fleet")
def test_a_workers_plan_carries_its_sources_executable_bit_and_keeps_the_scopes_mode(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "tool"
    source.write_bytes(b"#!/bin/sh\n")
    source.chmod(0o755)
    _declare(config, {KEY: {"source": f"file::{source.as_posix()}"}})
    planned: dict[str, tuple[bool, int]] = {}

    def apply(*args: Any, **kwargs: Any) -> None:
        prepared = kwargs["declared_files"]
        file = prepared.plan.files[KEY]
        planned[kwargs["agent_name"]] = (prepared.captured[file.content.source].executable, file.mode)

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))

    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert planned == {"first": (True, 0o600), "second": (True, 0o600)}


@pytest.mark.usefixtures("fleet")
def test_a_worker_whose_rebuilt_plan_differs_from_its_target_s_refuses_under_its_lock(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch, outcomes: list[Any]
) -> None:
    from agentworks.agents.manager import _reinit_worker

    _declare(config, {KEY: {"text": "before\n"}})
    locked_results: list[str] = []
    execute_locked = _reinit_worker._execute_locked

    def recording(*args: Any, **kwargs: Any) -> Any:
        # Entered only once the worker holds its target's lock set.
        result = execute_locked(*args, **kwargs)
        locked_results.append(result.status)
        return result

    monkeypatch.setattr(_reinit_worker, "_execute_locked", recording)
    effects: list[bool] = []
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: effects.append(True)))
    _after_common(monkeypatch, lambda: _declare(config, {KEY: {"text": "after\n"}}))

    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)

    assert effects == []
    assert locked_results == ["failed"]
    assert [outcome.status for outcome in outcomes] == ["failed"]
