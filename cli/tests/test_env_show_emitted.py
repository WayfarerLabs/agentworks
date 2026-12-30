"""``agw env show`` with env that features emitted: which value wins and which feature it names."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from agentworks.config import load_config
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.env.entry import SecretEnvEntry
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


def _emit(db: Database, kind: str, name: str, component: str, **features: dict[str, Any]) -> None:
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


@pytest.mark.parametrize("payload", [VersionedPayload(99, {"records": []}), VersionedPayload(2, {"records": 7})])
def test_an_unreadable_record_shows_authored_env_alone_and_says_whose_record_it_is(
    db: Database, tmp_path: Path, captured_output, payload: VersionedPayload
) -> None:
    config = load_config(
        _write_config(tmp_path, vm_template=ManifestDoc("vm-template", "default", {"env": {"AUTHORED": "vm"}})),
        warn_issues=False,
    )
    _seed_db(db, with_workspace=False, with_agent=True)
    _emit(db, "vm", "vm-1", "vm", cloud={"FROM_VM": "one"})
    db.instance_state.replace_applied_slices("agent", "claude", "fixture", {AppliedStateKey.FEATURE_SETUP: payload})

    rows = {row.key: row for row in show_env(db, config, agent_name="claude", interaction=TtyInteractionPolicy.REFUSE)}

    assert rows["AUTHORED"].rendered_value == "vm"
    assert not any(row.feature for row in rows.values())
    (warning,) = captured_output.warnings
    assert "claude" in warning


@pytest.mark.parametrize("resolve", [False, True])
def test_an_emitted_secret_name_shows_its_feature_and_its_value_only_when_asked(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, captured_output, resolve: bool
) -> None:
    monkeypatch.setenv("AW_SECRET_HANDED_ON", "handed-on-value")
    config = load_config(_write_config(tmp_path), warn_issues=False)
    _seed_db(db, with_workspace=False, with_agent=True)
    _emit(db, "agent", "claude", "agent", cloud={"TOKEN": SecretEnvEntry(secret="handed-on"), "PLAIN": "x"})

    rows = {
        row.key: row
        for row in show_env(
            db, config, agent_name="claude", reveal_secrets=resolve, interaction=TtyInteractionPolicy.REFUSE
        )
    }

    row = rows["TOKEN"]
    assert (row.scope, row.feature, row.is_secret) == ("agent", "cloud", True)
    assert (row.rendered_value == "handed-on-value") is resolve
    assert ("handed-on-value" in repr(captured_output.lines)) is resolve
    assert not rows["PLAIN"].is_secret
