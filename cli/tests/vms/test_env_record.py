"""``vm create`` and ``vm reinit`` record the VM's and its admin's ``env`` together, at the step that commits them.

The commands run as in ``test_files_commands.py``: on the real config,
registry and resolver, with the platform, Phase A and initialization faked.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.capabilities.vm_platform.lima import LimaPlatform
from agentworks.env.record import EnvRecord, read_env, write_env
from agentworks.errors import AgentworksError, ExternalError, StateConflictError
from agentworks.execution.results import Completed, Result
from agentworks.secrets.resolver import Resolver
from agentworks.vms import manager as vm_manager
from tests.conftest import ManifestDoc
from tests.env_support import recorded
from tests.runtime_state.runtime_support import REFUSE
from tests.vms.test_files_commands import _create, _initialized, _seed_reinit
from tests.vms.test_files_commands import make_config as make_config

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config
    from agentworks.db import Database
    from tests.vm_access_support import AccessRecorder

TEMPLATES = (
    ManifestDoc("vm-template", "default", {"env": {"EDITOR": "vim", "TOKEN": {"secret": "vm-token"}}}),
    ManifestDoc("admin-template", "default", {"env": {"EDITOR": "emacs"}}),
)
APPLIED = EnvRecord(
    {
        "vm": {
            "EDITOR": recorded("vm-template", "default", "vim"),
            "TOKEN": recorded("vm-template", "default", {"secret": "vm-token"}),
        },
        "admin": {"EDITOR": recorded("admin-template", "default", "emacs")},
    }
)
EARLIER = EnvRecord({"vm": {"OLD": recorded("vm-template", "default", "1")}, "admin": {}})


def _reinit(db: Database, config: Config) -> None:
    vm_manager.reinit_vm(db, config, "box", interaction=REFUSE)


def test_create_records_both_scopes_before_the_platform_creates_the_vm(
    make_config: Callable[..., Config], db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    _initialized(monkeypatch)
    _create(db, make_config(*TEMPLATES), monkeypatch)
    assert read_env(db, "vm", "box") == APPLIED


def test_a_create_the_platform_refuses_leaves_no_record(
    make_config: Callable[..., Config], db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[EnvRecord | None] = []

    def refuse(*args: object, **kwargs: object) -> None:
        seen.append(read_env(db, "vm", "box"))
        raise ExternalError("no capacity")

    monkeypatch.setattr(LimaPlatform, "create", refuse)
    with pytest.raises(AgentworksError):
        vm_manager.create_vm(db, make_config(*TEMPLATES), name="box", interaction=REFUSE)

    assert seen == [APPLIED]
    assert (db.get_vm("box"), read_env(db, "vm", "box")) == (None, None)


def test_reinit_records_what_it_applies_and_keeps_it_when_initialization_fails(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    config = make_config(*TEMPLATES)
    _seed_reinit(db, monkeypatch, vm_access_recorder)
    write_env(db, "vm", "box", EARLIER, operation="vm-create")
    seen: list[EnvRecord | None] = []

    def fail(*args: object, **kwargs: object) -> None:
        seen.append(read_env(db, "vm", "box"))
        raise ExternalError("a package mirror is down")

    monkeypatch.setattr(vm_manager, "run_initialization", fail)
    with pytest.raises(AgentworksError):
        _reinit(db, config)

    assert seen == [APPLIED]
    assert read_env(db, "vm", "box") == APPLIED


def test_a_reinit_its_base_check_refuses_records_nothing(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    config = make_config(*TEMPLATES)
    _seed_reinit(db, monkeypatch, vm_access_recorder)
    write_env(db, "vm", "box", EARLIER, operation="vm-create")
    initialized = _initialized(monkeypatch)
    script = vm_access_recorder.access(vm_name="box").run_outcomes
    script[1] = Result(Completed(0), b"AGW-CHECK base-tools flock\nAGW-CHECK-END\n")

    with pytest.raises(AgentworksError):
        _reinit(db, config)

    assert initialized == []
    assert read_env(db, "vm", "box") == EARLIER


def test_a_reinit_refuses_when_another_applied_the_vm_while_it_resolved(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    config = make_config(*TEMPLATES)
    _seed_reinit(db, monkeypatch, vm_access_recorder)
    write_env(db, "vm", "box", EARLIER, operation="vm-create")
    initialized = _initialized(monkeypatch)
    newer = EnvRecord({"vm": {"NEWER": recorded("vm-template", "default", "1")}, "admin": {}})
    resolve = Resolver.resolve

    def resolve_then_another_reinit_finishes(self: Resolver) -> None:
        resolve(self)
        write_env(db, "vm", "box", newer, operation="vm-reinit")

    monkeypatch.setattr(Resolver, "resolve", resolve_then_another_reinit_finishes)
    with pytest.raises(StateConflictError):
        _reinit(db, config)

    assert initialized == []
    assert read_env(db, "vm", "box") == newer


def test_a_reinit_replaces_a_damaged_record(
    make_config: Callable[..., Config],
    db: Database,
    monkeypatch: pytest.MonkeyPatch,
    vm_access_recorder: AccessRecorder,
) -> None:
    config = make_config(*TEMPLATES)
    _seed_reinit(db, monkeypatch, vm_access_recorder)
    write_env(db, "vm", "box", EARLIER, operation="vm-create")
    with db.transaction():
        db._conn.execute("UPDATE instance_records SET value_json = '{\"trunc' WHERE record_key = 'env'")
    _initialized(monkeypatch)

    _reinit(db, config)

    assert read_env(db, "vm", "box") == APPLIED
