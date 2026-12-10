"""``agw env show`` with env that features emitted: which value wins and which feature it names."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.config import load_config
from agentworks.env.show import show_env
from agentworks.feature_setup.model import FeatureRecord, FeatureSetupState
from agentworks.feature_setup.state import write_feature_setup
from agentworks.secrets.policy import TtyInteractionPolicy
from tests.conftest import ManifestDoc
from tests.test_env_show import _all_platforms_supported, _seed_db, _write_config

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.db import Database

__all__ = ["_all_platforms_supported"]


def _emit(db: Database, kind: str, name: str, component: str, **features: dict[str, str]) -> None:
    records = tuple(
        FeatureRecord(component=component, feature=feature, config={}, complete=True, emitted_env=env)  # type: ignore[arg-type]
        for feature, env in features.items()
    )
    write_feature_setup(db, kind, name, FeatureSetupState(records=records), operation="fixture")  # type: ignore[arg-type]


def test_rows_name_the_emitting_feature_at_each_scope_and_authored_rows_name_none(db: Database, tmp_path: Path) -> None:
    config = load_config(
        _write_config(
            tmp_path, vm_template=ManifestDoc("vm-template", "default", {"env": {"AUTHORED": "vm", "OUTER": "vm"}})
        ),
        warn_issues=False,
    )
    _seed_db(db, with_workspace=True, with_agent=True, with_session=True)
    _emit(db, "vm", "vm-1", "vm", cloud={"AUTHORED": "emitted", "FROM_VM": "one", "SHARED": "vm"})
    _emit(db, "workspace", "ws-a", "workspace", repo={"FROM_WS": "two", "OUTER": "inner"})
    _emit(db, "agent", "claude", "agent", first={"SHARED": "first"}, second={"SHARED": "second", "FROM_AGENT": "three"})

    rows = {row.key: row for row in show_env(db, config, session_name="s1", interaction=TtyInteractionPolicy.REFUSE)}

    def shown(key: str) -> tuple[str, str, str | None]:
        return rows[key].rendered_value, rows[key].scope, rows[key].feature

    assert shown("AUTHORED") == ("vm", "vm", None)
    assert shown("FROM_VM") == ("one", "vm", "cloud")
    assert shown("FROM_WS") == ("two", "workspace", "repo")
    assert shown("OUTER") == ("inner", "workspace", "repo")
    assert shown("FROM_AGENT") == ("three", "agent", "second")
    assert shown("SHARED") == ("second", "agent", "second")
    assert not any(row.is_secret for row in rows.values())


def test_the_admins_emission_shows_without_an_agent_and_an_agents_never_does(db: Database, tmp_path: Path) -> None:
    config = load_config(_write_config(tmp_path), warn_issues=False)
    _seed_db(db, with_workspace=False, with_agent=True)
    write_feature_setup(
        db,
        "vm",
        "vm-1",
        FeatureSetupState(
            records=(
                FeatureRecord(
                    component="admin", feature="cloud", config={}, complete=True, emitted_env={"WHO": "admin"}
                ),
            )
        ),
        operation="fixture",
    )
    _emit(db, "agent", "claude", "agent", cloud={"WHO": "agent", "AGENT_ONLY": "x"})

    as_admin = {row.key: row for row in show_env(db, config, vm_name="vm-1", interaction=TtyInteractionPolicy.REFUSE)}
    assert (as_admin["WHO"].rendered_value, as_admin["WHO"].scope) == ("admin", "admin")
    assert "AGENT_ONLY" not in as_admin
    as_agent = {
        row.key: row for row in show_env(db, config, agent_name="claude", interaction=TtyInteractionPolicy.REFUSE)
    }
    assert (as_agent["WHO"].rendered_value, as_agent["WHO"].scope) == ("agent", "agent")
