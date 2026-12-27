"""How workspace commands report a request that failed, and what they leave behind, over the recording access.

The orchestration fixtures are the lifecycle tests' own: a real config and
registry, and a guest double that answers the admin's typed requests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from agentworks.errors import ExternalError
from agentworks.execution.errors import CommandFailed
from agentworks.execution.requests import Command
from agentworks.execution.results import Result, Unknown, UnknownReason
from agentworks.secrets.policy import TtyInteractionPolicy
from agentworks.workspaces import manager as workspace_manager
from tests.secret_support import FAILURE, SECRET, assert_hidden, resolve_secret
from tests.workspaces._lifecycle_support import (
    FailingGuest,
    Guest,
    RehomeGuest,
    reachable,
    route,
    seed,
    seed_vm_only,
)
from tests.workspaces._lifecycle_support import make_config as make_config
from tests.workspaces._lifecycle_support import stub_ssh_identity as stub_ssh_identity

if TYPE_CHECKING:
    from pathlib import Path

    from agentworks.db import Database
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import Call


def _ready(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    seed(db)
    reachable(monkeypatch, True)


# -- Failure detail and the operation log -------------------------------------------------------


def test_a_failed_repair_step_warns_with_the_guests_stderr_and_repair_keeps_a_log(
    db: Database,
    make_config,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,  # noqa: ANN001
) -> None:
    _ready(db, monkeypatch)
    guest = FailingGuest({("which", "setfacl"): "", ("apt-get",): "E: fixture apt failure"})
    recorder = route(monkeypatch, guest)

    workspace_manager.repair_workspace(db, make_config(), "ws1", interaction=TtyInteractionPolicy.REFUSE)

    assert len([w for w in captured_output.warnings if "E: fixture apt failure" in w]) == 1
    assert recorder.logs and all(log is not None for log in recorder.logs)


def test_a_failed_rehome_names_its_log_and_where_the_workspace_now_is(
    db: Database,
    make_config,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    _ready(db, monkeypatch)
    guest = RehomeGuest(fails=(("chmod", "2770", "/dst/ws1"),))
    route(monkeypatch, guest)

    with pytest.raises(CommandFailed) as caught:
        workspace_manager.rehome_workspace(
            db, make_config(), "ws1", target_path="/dst/ws1", yes=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert caught.value.hint is not None
    assert "workspace-rehome" in caught.value.hint and "/srv/ws1" in caught.value.hint


def test_a_failed_rehome_shows_no_secret_it_resolved(
    db: Database,
    make_config,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
    captured_output: CapturedOutput,
    tmp_path: Path,
) -> None:
    _ready(db, monkeypatch)
    route(monkeypatch, RehomeGuest())
    resolve_secret(monkeypatch, tmp_path / "logs")

    def fail(*args: object, **kwargs: object) -> None:
        raise RuntimeError(FAILURE)

    monkeypatch.setattr("agentworks.workspaces.acls.apply_workspace_acls", fail)

    with pytest.raises(ExternalError) as caught:
        workspace_manager.rehome_workspace(
            db, make_config(), "ws1", target_path="/dst/ws1", yes=True, interaction=TtyInteractionPolicy.REFUSE
        )

    assert_hidden(caught.value, "box", "workspace-rehome")
    assert SECRET not in repr(captured_output.lines)


def test_a_failed_create_names_its_log(
    db: Database,
    make_config,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN001
) -> None:
    seed_vm_only(db)
    reachable(monkeypatch, True)
    route(monkeypatch, FailingGuest({("chmod", "2770"): "chmod: fixture failure"}))

    with pytest.raises(CommandFailed) as caught:
        workspace_manager.create_workspace(
            db, make_config(), name="ws1", vm_name="box", interaction=TtyInteractionPolicy.REFUSE
        )

    assert caught.value.hint is not None and "workspace-create" in caught.value.hint


# -- Repair's bounded output ----------------------------------------------------------------------


def _over_the_limit(guest: Guest, needle: str):  # noqa: ANN202
    def answer(call: Call) -> Result | None:
        request = call.request
        if isinstance(request, Command) and needle in request.argv:
            return Result(Unknown(UnknownReason.OUTPUT_LIMIT))
        return guest.answer(call)

    return answer


@pytest.mark.parametrize("needle", ["chown", "getfacl"])
def test_repair_output_over_its_limit_is_never_read_as_ok_or_fixed(
    db: Database,
    make_config,  # noqa: ANN001
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
    needle: str,
) -> None:
    """Each repair step reports one OK or Fixed detail, or one warning; the limited step's is a warning."""
    _ready(db, monkeypatch)
    guest = FailingGuest()
    recorder = route(monkeypatch, guest)
    workspace_manager.repair_workspace(db, make_config(), "ws1", interaction=TtyInteractionPolicy.REFUSE)
    details, warnings = len(captured_output.detail), len(captured_output.warnings)

    recorder.answer = _over_the_limit(guest, needle)
    workspace_manager.repair_workspace(db, make_config(), "ws1", interaction=TtyInteractionPolicy.REFUSE)

    assert len(captured_output.detail) - details == details - 1
    assert len(captured_output.warnings) - warnings == warnings + 1
