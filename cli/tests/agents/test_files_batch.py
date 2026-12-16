"""A batch agent reinit's declared files: captured once by the coordinator, carried to each worker as bytes."""

from __future__ import annotations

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
from tests.declared_files._apply_support import applying_no_files
from tests.orchestrated_fixtures import proxmox_site

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.config import Config
    from agentworks.declared_files.prepare import PreparedFiles

pytestmark = pytest.mark.windows

KEY = ".config/tool/settings"


def _declare(config: Config, files: dict[str, Any]) -> None:
    write_manifests(
        config.source_path.parent,
        proxmox_site(),
        ManifestDoc("git-credential", "gh", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
        ManifestDoc("agent-template", "default", {"git_credentials": ["gh"], "files": files}),
    )


@pytest.mark.usefixtures("fleet")
def test_the_coordinator_captures_each_target_s_sources_once_and_workers_write_its_bytes(
    db: Any, config: Config, monkeypatch: pytest.MonkeyPatch, outcomes: list[Any], tmp_path: Path
) -> None:
    source = tmp_path / "settings.json"
    source.write_bytes(b'{"theme": "dark"}\n')
    _declare(config, {KEY: {"source": f"file::{source.as_posix()}"}})
    caller = get_ident()
    captured_on: list[int] = []
    capture = PackageCapture.capture

    def counting(self: PackageCapture, reference: str, *args: Any, **kwargs: Any) -> Any:
        captured_on.append(get_ident())
        return capture(self, reference, *args, **kwargs)

    monkeypatch.setattr(PackageCapture, "capture", counting)
    written: dict[str, dict[str, bytes]] = {}

    def apply(*args: Any, **kwargs: Any) -> None:
        declared: PreparedFiles = kwargs["declared_files"]
        written[kwargs["agent_name"]] = declared.contents(kwargs["values"])

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))

    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)

    assert captured_on == [caller, caller]
    assert written == {name: {KEY: b'{"theme": "dark"}\n'} for name in ("first", "second")}
    assert [outcome.status for outcome in outcomes] == ["success", "success"]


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
