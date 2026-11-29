"""The grant-all pass grants every workspace it reads, skipping one deleted while it runs."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.agents import grants
from agentworks.errors import NotFoundError

if TYPE_CHECKING:
    from agentworks.db import Database, VMRow


def _seed(db: Database) -> VMRow:
    vm = db.insert_vm("box", site="stub", hostname="box")
    for name in ("a", "gone", "z"):
        db.insert_workspace(name, f"/srv/{name}", "box", f"ws-{name}")
    db.insert_agent("bot", "box", "agt-bot", grant_all=True)
    return vm


def _grant_every_workspace(db: Database, vm: VMRow) -> None:
    grants.grant_every_workspace(db, object(), vm, "bot", "agt-bot")  # type: ignore[arg-type]


def test_a_workspace_deleted_before_its_membership_is_added_is_skipped(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    vm = _seed(db)
    added: list[str] = []

    def add(vm: object, config: object, db: Database, user: str, workspace: str, **kwargs: object) -> None:
        if workspace == "gone":
            db.delete_workspace("gone")
            raise NotFoundError("workspace 'gone' not found")
        added.append(workspace)

    monkeypatch.setattr(grants, "add_to_workspace_group", add)
    _grant_every_workspace(db, vm)

    assert added == ["a", "z"]
    assert db.list_granted_workspaces("bot") == ["a", "z"]


def test_a_workspace_deleted_before_its_grant_row_lands_is_skipped(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    vm = _seed(db)

    def add(vm: object, config: object, db: Database, user: str, workspace: str, **kwargs: object) -> None:
        if workspace == "gone":
            db.delete_workspace("gone")

    monkeypatch.setattr(grants, "add_to_workspace_group", add)
    _grant_every_workspace(db, vm)

    assert db.list_granted_workspaces("bot") == ["a", "z"]


def test_a_failure_on_a_workspace_that_still_exists_is_raised(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    vm = _seed(db)

    def add(vm: object, config: object, db: Database, user: str, workspace: str, **kwargs: object) -> None:
        raise NotFoundError(f"workspace '{workspace}' group lookup failed")

    monkeypatch.setattr(grants, "add_to_workspace_group", add)
    with pytest.raises(NotFoundError):
        _grant_every_workspace(db, vm)
