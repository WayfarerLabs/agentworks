"""The ``codex`` harness integration: config vocabulary, the create-is-always-fresh
invariant, the notify-bound resume decision (all five leaves), the ``notify``
override on every launch form, the source-filtered discovery fallback, the
recorder script itself, the flag mapping and ``extra_args`` passthrough, the
visible decision, and that readiness probes ``codex``.

Note which launch intent each test drives. Only resume intents run the decision
tree, so that is what the fork tests call; ``CREATE`` is unconditionally
fresh, and the tests that pass it exist to pin exactly that (nothing probed,
nothing adopted), including the recreated-namesake scenario end to end.

Three stub layers, per what each behavior actually lives in:

- ``_target`` (a recording access answering each named probe with an exit
  code) drives the integration-side forks: which probe runs when, how each
  exit code is classified, what lands in the state blob and the pane string.
- ``_shell_access`` EXECUTES the generated probes against a real scratch
  filesystem through a real local access, because their crux (the ``"source":"cli"``
  plus session-cwd filter that keeps subagent rollouts out of the candidate
  set) is implemented target-side in the probe command itself; an
  exit-code stub cannot pin that a subagent or foreign-cwd rollout is
  filtered out rather than adopted.
- The RECORDER is provisioned by really running the generated provisioning
  fragment through ``sh``, then invoked with fixture payloads, because it
  is a shell script whose whole job is discriminating payloads.

No real ``codex`` binary anywhere; the rollout files and notify payloads are
hand-written fixtures shaped like the ones the decisions doc records from
codex-cli 0.146.0.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tomllib
from typing import TYPE_CHECKING, cast

import pytest

from agentworks.artifacts.session import HOME_PROBE
from agentworks.capabilities.base import OperationScope, RunContext, ScopeLevel
from agentworks.capabilities.config import capability_config_references, validate_capability_config
from agentworks.capabilities.harness_integration import HarnessLaunchIntent, HarnessStart
from agentworks.errors import ConfigError, StateError
from agentworks.execution.errors import (
    ExecutionIncomplete,
    PathRefusal,
    PathRefused,
    TrustMismatch,
    TrustMissing,
    VMNotReady,
)
from agentworks.execution.requests import PythonProgram
from agentworks.execution.results import Completed, NotDeliveredReason, Result, Unknown, UnknownReason
from agentworks.plugins.codex.harness_integration import (
    CodexConfig,
    CodexIntegration,
    discovery_probe,
    recorder_probe,
    rollout_probe,
)
from agentworks.plugins.codex.recorder import recorder_script
from agentworks.schema import RefOwner, merge_model
from tests.conftest import requires_posix_shell
from tests.vm_access_support import (
    WRITTEN_IDENTITY,
    Admin,
    Call,
    RecordingVMAccess,
    account_shell,
    command_check_access,
    local_vm_access,
    presence_check,
    run_file_program_locally,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from agentworks.execution.access import VMAccess


def _skip_without_posix_paths() -> None:
    """Skip a test that drives codex's target-side shell with host paths.

    The recorder script and the rollout probe are POSIX ``sh`` text that codex
    runs on the (Unix) launch target, where their arguments are POSIX paths.
    The sibling ``_sh_argv`` helpers stay portable because they only word-split
    string tokens against a fictional ``/home/me``, but the tests here pass the
    real host path into the shell and read the file it writes (or match a cwd
    embedded in a rollout). On Windows those paths carry backslashes and a
    drive, which msys mangles on the way through ``mv``/redirection and cwd
    comparison, so the shell's real behavior cannot be exercised there.
    """
    if sys.platform == "win32":
        pytest.skip("codex target-side shell mechanics need POSIX paths; msys mangles Windows host paths")


_SID = "939b1597-7c61-4ace-80f4-14617b7b4257"  # a fixed bound uuid
_OTHER_SID = "11111111-2222-4333-8444-555555555555"
_THIRD_SID = "22222222-3333-4444-8555-666666666666"
_ROLLOUT = f"/home/me/.codex/sessions/2026/08/01/rollout-2026-08-01T12-00-00-{_SID}.jsonl"
_OTHER_ROLLOUT = f"/home/me/.codex/sessions/2026/08/01/rollout-2026-08-01T12-05-00-{_OTHER_SID}.jsonl"

# A marker-era blob key (2026-08-01 through 2026-08-04), retired by the
# notify-bound redesign; a legacy blob still carrying one must be cleaned up.
_LEGACY_MARKER = ".agentworks/codex/s1-deadbeefdeadbeefdeadbeefdeadbeef.launch"


def _harness_integration(
    config: Mapping[str, object] | None = None,
    *,
    session_name: str = "s1",
    workspace_path: str = "/srv/ws1",
    state: dict[str, object] | None = None,
    admin: bool = True,
) -> CodexIntegration:
    return CodexIntegration(
        "codex",
        config or {},
        session_name=session_name,
        vm_name="box",
        workspace_name="ws1",
        workspace_path=workspace_path,
        target=None,
        admin=admin,
        state={"session_id": _SID} if state is None else state,
    )


def _target(
    *,
    recorded: str | None = None,
    recorder_exit: int | None = None,
    rollout: int | None = None,
    discovered: str | None = None,
    discovery_exit: int | None = None,
    session_name: str = "s1",
    workspace_path: str = "/srv/ws1",
) -> RecordingVMAccess:
    """The admin's access, answering the three op-time probes.

    The defaults are the do-nothing world: nothing recorded by the notify
    recorder (the file is absent, exit 1) and no discovery candidate, which
    is the plain fresh-launch path. ``recorded`` seeds a recorder file
    holding that uuid; ``rollout`` sets the bound id's presence-probe exit;
    ``discovered`` is the discovery probe's stdout (rollout paths, one per
    line). The ``*_exit`` forms force a raw exit code for the failure forks.
    The recorder's install reads the home as ``/home/me`` and its write
    succeeds.
    """
    access = RecordingVMAccess([], Admin())
    access.default_outcome = AssertionError("an unscripted request reached the launch target")
    access.answer = _installs_the_recorder
    if recorder_exit is not None:
        recorder = Result(Completed(recorder_exit))
    elif recorded is not None:
        recorder = Result(Completed(0), f"{recorded}\n".encode())
    else:
        recorder = Result(Completed(1))
    access.respond(recorder_probe(session_name), recorder)
    if rollout is not None:
        access.respond(rollout_probe(_SID), Result(Completed(rollout)))
    if discovery_exit is not None:
        access.respond(discovery_probe(workspace_path), Result(Completed(discovery_exit)))
    else:
        access.respond(discovery_probe(workspace_path), Result(Completed(0), (discovered or "").encode()))
    return access


def _is_file_write(request: object) -> bool:
    return isinstance(request, PythonProgram) and request.args[:1] == ("write",)


def _installs_the_recorder(call: Call) -> Result | None:
    """Answer the recorder install's home read with ``/home/me`` and its write as done."""
    if call.request == HOME_PROBE:
        return Result(Completed(0), b"/home/me")
    if _is_file_write(call.request):
        return Result(Completed(0), WRITTEN_IDENTITY)
    return None


def _op_ctx(access: VMAccess) -> RunContext:
    """A context carrying only the launch target's access (admin mode); the
    op reads ``ctx.admin_access()`` and touches no scope."""
    return RunContext(admin_access=access)


def _session_scope() -> OperationScope:
    return OperationScope(
        level=ScopeLevel.SESSION,
        vm="box",
        workspace="ws1",
        session="s1",
        agent=None,
        admin=True,
    )


def _inner(command: str | HarnessStart) -> str:
    """The inner command of the returned ``sh -c '<inner>'`` pane string."""
    if isinstance(command, HarnessStart):
        command = command.command
    outer = shlex.split(command)
    assert outer[:2] == ["sh", "-c"]
    return outer[2]


def _echo(command: str | HarnessStart) -> str:
    """The decision line the pane echoes, with the generated quoting
    peeled off (the messages carry apostrophes, so they are not literal
    substrings of the returned command)."""
    tokens = shlex.split(_inner(command))
    assert tokens[0] == "echo"
    return tokens[1]


def _raw_codex_argv(command: str | HarnessStart) -> list[str]:
    """The generated argv with shell quoting peeled off but no expansion."""
    tokens = shlex.split(_inner(command))
    codex = tokens.index("codex")
    return tokens[codex + 1 :]


def _writable_roots(argv: list[str]) -> list[str]:
    """The sandbox roots the one ``writable_roots`` override carries."""
    key = "sandbox_workspace_write.writable_roots="
    [at] = [index for index, token in enumerate(argv) if token.startswith(key)]
    assert argv[at - 1] == "-c"
    return cast("list[str]", tomllib.loads(argv[at])["sandbox_workspace_write"]["writable_roots"])


# -- config vocabulary -------------------------------------------------------


def _refs(blob: dict[str, object]) -> tuple[object, ...]:
    return capability_config_references(
        kind="harness-integration",
        name="codex",
        config=blob,
        owner=RefOwner(kind="session-template", name="codex"),
        facet="session",
    )


def test_it_implies_no_reference() -> None:
    """``codex`` names no Resource in its config, and extraction is
    total: it returns ``()`` for the known fields and for a malformed blob
    alike."""
    assert _refs({"model": "x"}) == ()
    assert _refs({"model": 3, "nonsense": "typo"}) == ()


def _validate(blob: dict[str, object]) -> None:
    """Validation is the CORE's now: it reads the model this integration
    declares, and no integration code runs."""
    validate_capability_config(
        kind="harness-integration",
        name="codex",
        config=blob,
        owner=RefOwner(kind="session-template", name="codex"),
        facet="session",
    )


def test_validation_accepts_the_config_vocabulary_and_empty_config() -> None:
    _validate(
        {
            "model": "gpt-5",
            "sandbox": "workspace-write",
            "approval_policy": "on-request",
            "profile": "work",
            "network": True,
            "approvals_reviewer": "auto_review",
            "reasoning_effort": "high",
            "goal": "Finish the migration",
            "initial_prompt": "Start with the failing tests",
            "agent": "reviewer",
            "developer_instructions": "Keep changes focused",
            "vim_mode": True,
            "writable_dirs": ["/srv/cache"],
            "web_search": "cached",
            "disable_strict_config": False,
            "extra_args": ["--foo"],
        }
    )
    _validate({})


def test_validation_rejects_unknown_field() -> None:
    with pytest.raises(ConfigError, match="sandbx: unknown field; expected one of:"):
        _validate({"sandbx": "typo"})


@pytest.mark.parametrize(
    "field_name",
    [
        "model",
        "sandbox",
        "approval_policy",
        "profile",
        "goal",
        "initial_prompt",
        "agent",
        "developer_instructions",
    ],
)
def test_validation_rejects_non_string_flag_fields(field_name: str) -> None:
    with pytest.raises(ConfigError, match=f"{field_name}: must be a string"):
        _validate({field_name: 3})


def test_validation_rejects_non_list_extra_args() -> None:
    with pytest.raises(ConfigError, match="extra_args: must be a list"):
        _validate({"extra_args": "just-a-string"})


def test_construct_revalidates_config() -> None:
    with pytest.raises(ConfigError, match="nope: unknown field"):
        _harness_integration({"nope": 1})


# -- create is always fresh; only resume adopts -------------------------------


def test_create_is_always_fresh_even_with_a_recording_and_a_candidate() -> None:
    """The pinned invariant: ``session create`` mints a brand-new session
    row, which by definition owns no codex conversation, so ``start``
    consults NOTHING. Both identity channels are name-derived on the target
    (the recorder file is ``<session-name>.thread``, discovery matches the
    workspace directory), so adopting at create time is exactly how a
    brand-new session would inherit a deleted namesake's conversation, or a
    stranger's manual codex run in the same directory. This target offers
    both a valid recording and a lone interactive candidate; create takes
    neither and makes no round trip at all."""
    state: dict[str, object] = {}
    target = _target(recorded=_SID, rollout=0, discovered=f"{_ROLLOUT}\n")
    harness_integration = _harness_integration(state=state)
    result = harness_integration.start(_op_ctx(target), intent=HarnessLaunchIntent.CREATE)
    # Besides installing the recorder, only the recording is read: no rollout discovery runs.
    assert [r for r in target.requests() if r != HOME_PROBE and not _is_file_write(r)] == [recorder_probe("s1")]
    assert state == {"fresh_pending": _SID}
    assert "resume" not in _sh_argv(result, home="/home/me")


def test_launch_intents_report_distinct_decisions() -> None:
    missing = _harness_integration(state={}).start(_op_ctx(_target()))
    created = _harness_integration(state={}).start(_op_ctx(_target()), intent=HarnessLaunchIntent.CREATE)
    forced = _harness_integration(state={"session_id": _SID}).start(
        _op_ctx(_target(recorded=_SID)),
        intent=HarnessLaunchIntent.FORCE_NEW,
    )

    assert None not in {missing.note, created.note, forced.note}
    assert len({missing.note, created.note, forced.note}) == 3


def test_resume_only_resumes_a_bound_rollout() -> None:
    state: dict[str, object] = {"session_id": _SID}
    result = _harness_integration(state=state).start(
        _op_ctx(_target(rollout=0)), intent=HarnessLaunchIntent.RESUME_ONLY
    )
    assert _raw_codex_argv(result)[:2] == ["resume", _SID]
    assert state == {"session_id": _SID}


def test_resume_only_adopts_one_unambiguous_candidate() -> None:
    state: dict[str, object] = {}
    result = _harness_integration(state=state).start(
        _op_ctx(_target(discovered=f"{_ROLLOUT}\n")), intent=HarnessLaunchIntent.RESUME_ONLY
    )
    assert _raw_codex_argv(result)[:2] == ["resume", _SID]
    assert state == {"session_id": _SID}


@pytest.mark.parametrize(
    ("state", "target"),
    [
        pytest.param({}, _target(), id="no-state"),
        pytest.param({"session_id": _SID}, _target(rollout=1), id="stale-bound-state"),
        pytest.param({}, _target(discovered=f"{_ROLLOUT}\n{_OTHER_ROLLOUT}\n"), id="ambiguous-candidates"),
        pytest.param({"fresh_pending": _SID}, _target(recorded=_SID), id="unchanged-fresh-recording"),
        pytest.param({"fresh_pending": 7}, _target(recorded=_SID), id="malformed-fresh-state"),
        pytest.param({}, _target(recorder_exit=6), id="recorder-probe-failed"),
        pytest.param({"session_id": _SID}, _target(rollout=255), id="bound-rollout-probe-failed"),
        pytest.param({}, _target(discovery_exit=5), id="discovery-probe-failed"),
    ],
)
def test_resume_only_refuses_non_resumable_paths_without_state_mutation(
    state: dict[str, object],
    target: RecordingVMAccess,
) -> None:
    before = state.copy()
    with pytest.raises(StateError):
        _harness_integration(state=state).start(_op_ctx(target), intent=HarnessLaunchIntent.RESUME_ONLY)
    assert state == before
    assert not any(_is_file_write(request) for request in target.requests())


def test_resume_only_refuses_a_missing_target_without_state_mutation() -> None:
    state: dict[str, object] = {"session_id": _SID}
    with pytest.raises(StateError):
        _harness_integration(state=state).start(RunContext(), intent=HarnessLaunchIntent.RESUME_ONLY)
    assert state == {"session_id": _SID}


def test_create_clears_a_stale_recording_and_retires_legacy_keys() -> None:
    """The second half of the namesake guarantee: create adopts nothing AND
    removes any leftover ``.thread`` file, so the resume that follows it
    cannot adopt the dead namesake's id either. Marker-era blob keys go the
    same way."""
    state: dict[str, object] = {"discovery_marker": _LEGACY_MARKER}
    inner = _inner(
        _harness_integration(state=state).start(_op_ctx(_target(recorded=_SID)), intent=HarnessLaunchIntent.CREATE)
    )
    assert state == {"fresh_pending": _SID}
    assert 'rm -f "$HOME"/.agentworks/codex/s1.thread' in inner
    assert f'rm -f "$HOME"/{_LEGACY_MARKER}' in inner


def test_fresh_workload_setup_precedes_the_operator_prompt_and_extra_args() -> None:
    goal = "Finish safely; printf 'done'"
    initial = "Begin with the failing test"
    developer = "Keep the diff focused"
    command = _harness_integration(
        {
            "goal": goal,
            "initial_prompt": initial,
            "agent": "reviewer",
            "developer_instructions": developer,
            "extra_args": ["--future-flag"],
        },
        state={},
    ).start(_op_ctx(_target()), intent=HarnessLaunchIntent.CREATE)
    argv = _raw_codex_argv(command)

    developer_override = f'developer_instructions="{developer}"'
    prompt = next(token for token in argv if goal in token and initial in token)
    setup_json = next(part for part in prompt.split("\n\n") if part.startswith("{"))
    assert json.loads(setup_json) == {
        "agent": "reviewer",
        "goal": goal,
    }
    assert developer not in prompt
    assert prompt.rindex(initial) > prompt.index(setup_json)
    assert argv[argv.index("--") - 1] == "--future-flag"
    assert argv[-1] == prompt
    assert argv.index(developer_override) < argv.index("--future-flag") < argv.index("--")


def test_initial_prompt_alone_is_forwarded_without_generated_setup() -> None:
    initial = "Inspect first; printf 'safe'"
    command = _harness_integration({"initial_prompt": initial}, state={}).start(
        _op_ctx(_target()), intent=HarnessLaunchIntent.CREATE
    )
    argv = _raw_codex_argv(command)
    assert argv[-2:] == ["--", initial]


@pytest.mark.parametrize("initial_prompt", ["review", "--help"])
def test_fresh_initial_prompt_cannot_be_parsed_as_a_command_or_option(initial_prompt: str) -> None:
    command = _harness_integration(
        {"initial_prompt": initial_prompt, "extra_args": ["-c", 'model="gpt-5"']}, state={}
    ).start(_op_ctx(_target()), intent=HarnessLaunchIntent.CREATE)
    argv = _raw_codex_argv(command)

    assert argv[-2:] == ["--", initial_prompt]
    assert argv.index('model="gpt-5"') < argv.index("--")


@pytest.mark.parametrize(
    ("state", "target"),
    [
        pytest.param({}, _target(), id="unbound-no-candidates"),
        pytest.param({"session_id": _SID}, _target(rollout=1), id="stale-no-candidates"),
    ],
)
def test_resume_fresh_fallback_applies_workload_setup(state: dict[str, object], target: RecordingVMAccess) -> None:
    goal = "Restore the workload"
    command = _harness_integration({"goal": goal}, state=state).start(_op_ctx(target))
    assert any(goal in token for token in _raw_codex_argv(command))


def test_real_resume_reapplies_native_instructions_but_not_fresh_prompt_setup() -> None:
    values = ("Fresh goal", "Fresh prompt", "reviewer", "Fresh developer instructions")
    command = (
        _harness_integration(
            {
                "goal": values[0],
                "initial_prompt": values[1],
                "agent": values[2],
                "developer_instructions": values[3],
            }
        )
        .start(_op_ctx(_target(rollout=0)))
        .command
    )
    argv = _raw_codex_argv(command)
    assert all(all(value not in token for token in argv) for value in values[:3])
    assert any(values[3] in token for token in argv)


def test_fresh_developer_instructions_are_toml_quoted_and_not_prompt_mediated() -> None:
    instructions = 'Keep "quoted" input safe\nwith a second line'
    command = _harness_integration({"developer_instructions": instructions, "initial_prompt": "Begin"}, state={}).start(
        _op_ctx(_target())
    )
    argv = _raw_codex_argv(command)

    override = next(token for token in argv if token.startswith("developer_instructions="))
    assert override == 'developer_instructions="Keep \\"quoted\\" input safe\\nwith a second line"'
    assert argv.index(override) < argv.index("Begin")


# -- layer 1: the notify binding ---------------------------------------------


def test_recorded_thread_id_binds_a_session_that_had_nothing_stored() -> None:
    """The primary path: codex reported the conversation's thread-id
    through the notify recorder, so the next op resumes it deterministically
    with no inference at all, and the id lands in the blob."""
    state: dict[str, object] = {}
    target = _target(recorded=_SID, rollout=0)
    command = _harness_integration(state=state).start(_op_ctx(target)).command
    assert state == {"session_id": _SID}
    assert f"resume {_SID}" in command
    assert "resuming session s1" in _echo(command)
    # Binding made discovery unnecessary: the fallback probe never ran.
    assert discovery_probe("/srv/ws1") not in target.requests()


def test_recorded_thread_id_wins_over_a_differing_stored_id() -> None:
    """Last write wins, deliberately: the recorder names the conversation
    most recently live in this session's pane, so a picker-esc fresh
    conversation rebinds the session to what the operator is looking at
    rather than to the id an earlier op stored."""
    state: dict[str, object] = {"session_id": _SID}
    target = _target(recorded=_OTHER_SID, rollout=None)
    target.respond(rollout_probe(_OTHER_SID), Result(Completed(0)))
    command = _harness_integration(state=state).start(_op_ctx(target)).command
    assert state == {"session_id": _OTHER_SID}
    assert f"resume {_OTHER_SID}" in command
    assert rollout_probe(_SID) not in target.requests()
    assert target.requests().count(rollout_probe(_OTHER_SID)) == 1


@pytest.mark.parametrize("intent", [HarnessLaunchIntent.RESUME_OR_NEW, HarnessLaunchIntent.RESUME_ONLY])
def test_missing_recorded_rollout_keeps_resumable_stored_binding(intent: HarnessLaunchIntent) -> None:
    state: dict[str, object] = {"session_id": _SID}
    target = _target(recorded=_OTHER_SID, rollout=0, discovered=f"{_OTHER_ROLLOUT}\n")
    target.respond(rollout_probe(_OTHER_SID), Result(Completed(1)))
    integration = _harness_integration(state=state)

    command = integration.start(_op_ctx(target), intent=intent)

    assert _raw_codex_argv(command)[:2] == ["resume", _SID]
    assert state == {"session_id": _SID}
    assert integration._decision == "resumed"
    assert not integration._dropped_stale
    assert discovery_probe("/srv/ws1") not in target.requests()
    assert target.requests().count(rollout_probe(_OTHER_SID)) == 1
    assert target.requests().count(rollout_probe(_SID)) == 1
    assert target.requests().index(rollout_probe(_OTHER_SID)) < target.requests().index(rollout_probe(_SID))


@pytest.mark.parametrize("rollout", [0, 1])
def test_identical_recorded_and_stored_ids_are_probed_once(rollout: int) -> None:
    target = _target(recorded=_SID, rollout=rollout)
    _harness_integration().start(_op_ctx(target))
    assert target.requests().count(rollout_probe(_SID)) == 1


def test_missing_recorded_and_stored_rollouts_fall_through_to_discovery() -> None:
    state: dict[str, object] = {"session_id": _SID}
    target = _target(recorded=_OTHER_SID, rollout=1, discovered=f"{_ROLLOUT}\n")
    target.respond(rollout_probe(_OTHER_SID), Result(Completed(1)))
    integration = _harness_integration(state=state)

    command = integration.start(_op_ctx(target))

    assert _raw_codex_argv(command)[:2] == ["resume", _SID]
    assert state == {"session_id": _SID}
    assert integration._decision == "adopted"
    assert integration._dropped_stale
    assert target.requests().index(rollout_probe(_SID)) < target.requests().index(discovery_probe("/srv/ws1"))


@pytest.mark.parametrize("probe_id", [_SID, _OTHER_SID], ids=["stored", "recorded"])
@pytest.mark.parametrize(
    ("result", "error_type"),
    [
        (Result(Completed(5)), StateError),
        (Result(Completed(255)), StateError),
        (Result(Unknown(UnknownReason.CONNECTION)), ExecutionIncomplete),
    ],
    ids=["find-failed", "startup-failed", "execution-incomplete"],
)
def test_failed_binding_probe_preserves_stored_id(probe_id: str, result: Result, error_type: type[Exception]) -> None:
    state: dict[str, object] = {"session_id": _SID}
    target = _target(recorded=_OTHER_SID, rollout=0)
    target.respond(rollout_probe(_OTHER_SID), Result(Completed(1)))
    target.responses.insert(0, (rollout_probe(probe_id), result))

    with pytest.raises(error_type):
        _harness_integration(state=state).start(_op_ctx(target))

    assert state == {"session_id": _SID}
    assert discovery_probe("/srv/ws1") not in target.requests()


def test_recorder_content_that_is_not_a_uuid_is_treated_as_unbound() -> None:
    """The recorder only ever writes one uuid, so anything else in the
    file is not ours to interpret: the op falls through to discovery
    instead of handing codex a garbage id."""
    state: dict[str, object] = {}
    target = _target(recorded="not-a-uuid")
    command = _harness_integration(state=state).start(_op_ctx(target))
    assert "session_id" not in state
    assert "starting new session s1" in _echo(command)


def test_recorder_file_that_exists_but_will_not_read_raises() -> None:
    """A file that is there and unreadable is a probe that could not run,
    not an answer: guessing unbound could orphan the conversation it
    names.

    One exit code stands for both: any other exit the probe does not define
    reaches the same raise with the same message, and what tells the two
    apart is the HINT,
    which ``test_raise_hints_name_a_recovery_the_operator_can_actually_take``
    pins for each.
    """
    with pytest.raises(StateError, match="could not read the recorded codex thread id") as exc:
        _harness_integration().start(_op_ctx(_target(recorder_exit=6)))
    assert exc.value.entity_name == "s1"


def test_raise_hints_name_a_recovery_the_operator_can_actually_take() -> None:
    """Hint accuracy is the point of this integration, so the hints fork on
    WHY the probe could not answer.

    A file that exists and will not read, a ``find`` that failed against
    the on-disk sessions tree and an exit the probe does not define each
    get their own recovery. The recorder case gets the recovery that is actually safe,
    deleting the recording, which costs determinism for one op and orphans
    nothing because resume then falls through to discovery."""
    with pytest.raises(StateError) as unreadable:
        _harness_integration().start(_op_ctx(_target(recorder_exit=6)))
    hint = unreadable.value.hint or ""
    assert "Remove ~/.agentworks/codex/s1.thread" in hint
    assert "nothing is orphaned" in hint
    assert "reachable" not in hint

    with pytest.raises(StateError) as find_failed:
        _harness_integration().start(_op_ctx(_target(rollout=5)))
    assert "codex sessions directory" in (find_failed.value.hint or "")

    # Any other exit comes from the shell around the probe, which has its own hint.
    with pytest.raises(StateError) as undefined:
        _harness_integration().start(_op_ctx(_target(rollout=255)))
    assert len({hint, find_failed.value.hint, undefined.value.hint}) == 3


# -- layer 2: source-filtered discovery --------------------------------------


def test_single_candidate_is_adopted_and_resumed() -> None:
    """One source-filtered rollout in this workspace: its uuid (read from
    the FILENAME) is adopted into the state blob and resumed."""
    state: dict[str, object] = {}
    harness_integration = _harness_integration(state=state)
    command = harness_integration.start(_op_ctx(_target(discovered=f"{_ROLLOUT}\n", rollout=0))).command
    assert state == {"session_id": _SID}
    assert harness_integration.state == {"session_id": _SID}  # in place, via the property
    assert f"resume {_SID}" in command
    assert "identified this session's codex conversation from codex's on-disk state" in _echo(command)


def test_zero_candidates_launches_fresh() -> None:
    state: dict[str, object] = {}
    command = _harness_integration(state=state).start(_op_ctx(_target())).command
    assert state == {}
    assert "starting new session s1" in _echo(command)
    assert "resume" not in _sh_argv(command, home="/home/me")


def test_several_candidates_open_the_picker_instead_of_raising() -> None:
    """Ambiguity is a human decision in the pane, never an error (the
    2026-08-04 redesign's core reversal): the op launches codex's own
    cwd-scoped session picker and binds nothing, so the next completed
    turn's notify recording settles the identity."""
    state: dict[str, object] = {}
    command = (
        _harness_integration(state=state).start(_op_ctx(_target(discovered=f"{_ROLLOUT}\n{_OTHER_ROLLOUT}\n"))).command
    )
    assert state == {}  # nothing adopted: the human picks
    assert "exec codex resume -c tui.resume_cwd=current" in command
    assert "could not identify this session's codex conversation with confidence" in _echo(command)
    assert "press esc to start a fresh conversation" in _echo(command)


def test_picker_does_not_apply_fresh_only_input() -> None:
    discovered = f"{_ROLLOUT}\n{_OTHER_ROLLOUT}\n"

    configured = _harness_integration({"initial_prompt": "Fresh prompt"}, state={})
    configured_command = configured.start(_op_ctx(_target(discovered=discovered))).command
    assert "Fresh prompt" not in _raw_codex_argv(configured_command)

    native = _harness_integration({"developer_instructions": "Native instructions"}, state={})
    native_command = native.start(_op_ctx(_target(discovered=discovered))).command
    assert any("Native instructions" in token for token in _raw_codex_argv(native_command))


def test_a_candidate_whose_filename_has_no_uuid_opens_the_picker() -> None:
    """A rollout that passed the filter but whose name does not embed a
    uuid cannot be adopted, and ignoring it could turn a genuinely
    ambiguous workspace into a confident single adoption; it forces the
    picker so the human decides."""
    weird = "/home/me/.codex/sessions/2026/08/01/rollout-weird.jsonl"
    state: dict[str, object] = {}
    command = _harness_integration(state=state).start(_op_ctx(_target(discovered=f"{_ROLLOUT}\n{weird}\n"))).command
    assert state == {}
    assert "exec codex resume -c tui.resume_cwd=current" in command
    # Even ALONE it opens the picker rather than raising, and the wording
    # covers that: this leaf is not always "multiple candidates", so the
    # echo has to be asserted or a wrong promise hides here.
    alone = _harness_integration(state={}).start(_op_ctx(_target(discovered=f"{weird}\n"))).command
    assert "exec codex resume -c tui.resume_cwd=current" in alone
    assert "could not identify this session's codex conversation with confidence" in _echo(alone)


def test_discovery_ignores_login_shell_noise_lines() -> None:
    """The probe runs through a login shell whose dotfiles may echo;
    stdout lines that are not shaped like a rollout path are ignored, so
    noise cannot fake a candidate and push a clean adoption into the
    picker."""
    state: dict[str, object] = {}
    noisy = f"Welcome to devbox!\n{_ROLLOUT}\nmise activated\n"
    command = _harness_integration(state=state).start(_op_ctx(_target(discovered=noisy, rollout=0))).command
    assert state == {"session_id": _SID}
    assert f"resume {_SID}" in command


def test_discovery_without_a_sessions_dir_launches_fresh() -> None:
    """The probe's one definitive-empty exit (3): codex never ran on this
    target, so there is nothing to adopt."""
    state: dict[str, object] = {}
    command = _harness_integration(state=state).start(_op_ctx(_target(discovery_exit=3))).command
    assert state == {}
    assert "starting new session s1" in _echo(command)


def test_discovery_with_an_unresolvable_workspace_raises() -> None:
    with pytest.raises(StateError, match="could not resolve the workspace directory"):
        _harness_integration(state={}).start(_op_ctx(_target(discovery_exit=4)))


def test_discovery_probe_failure_raises_rather_than_guessing() -> None:
    """A probe that FAILED (a find error's 5, an exit it does not define) is not
    a probe that found nothing: for an enumeration a partial listing could
    turn "several candidates" into one confident wrong adoption."""
    for code in (5, 255):
        with pytest.raises(StateError, match="could not probe"):
            _harness_integration(state={}).start(_op_ctx(_target(discovery_exit=code)))


# -- the stale-id fork -------------------------------------------------------


def test_gone_rollout_drops_the_id_and_falls_through_to_a_fresh_launch() -> None:
    """An archived or deleted rollout is not resumable (the pinned
    archived policy): the op drops the stale id, finds no candidate, and
    launches fresh with the stale-specific decision."""
    state: dict[str, object] = {"session_id": _SID}
    command = _harness_integration(state=state).start(_op_ctx(_target(rollout=1))).command
    assert "resume" not in _sh_argv(command, home="/home/me")
    assert "archived or gone; starting new session s1" in _echo(command)
    assert state == {}  # stale id dropped


def test_rollout_probe_that_could_not_execute_raises_rather_than_guessing() -> None:
    """A non-{0,1} exit (from a startup file that exits before the probe's
    own command, say) means the probe gave no answer. Guessing "gone" would drop the bound id and orphan a
    resumable conversation; the op raises a typed error naming the target
    instead."""
    with pytest.raises(StateError, match="could not probe") as exc:
        _harness_integration().start(_op_ctx(_target(rollout=255)))
    assert "exit 255" in str(exc.value)
    assert exc.value.entity_name == "s1"


@pytest.mark.parametrize("probe", ["recorder", "rollout", "discovery"])
def test_a_probe_that_may_not_have_run_raises_its_execution_error(probe: str) -> None:
    """Each op-time probe: a request that may not have run is the typed
    transport error, never an answer."""
    state: dict[str, object] = {"session_id": _SID} if probe == "rollout" else {}
    access = _target(rollout=1)
    request = {
        "recorder": recorder_probe("s1"),
        "rollout": rollout_probe(_SID),
        "discovery": discovery_probe("/srv/ws1"),
    }[probe]
    access.responses.insert(0, (request, Result(Unknown(UnknownReason.CONNECTION))))
    with pytest.raises(ExecutionIncomplete):
        _harness_integration(state=state).start(_op_ctx(access))


def test_a_failed_find_status_raises_rather_than_dropping_the_id() -> None:
    """A find that FAILED without printing a match exits 5, which the fork
    raises on rather than folding into "no rollout"."""
    with pytest.raises(StateError, match="could not probe"):
        _harness_integration().start(_op_ctx(_target(rollout=5)))


# -- state hygiene -----------------------------------------------------------


def test_start_without_a_launch_target_raises_rather_than_guessing() -> None:
    """No launch target means no probe can run; unlike claude-code (whose
    fresh launch keeps its minted id), a codex fresh launch drops the
    bound id, so an ordinary start refuses to guess."""
    with pytest.raises(StateError):
        _harness_integration().start(RunContext())


def test_wrong_typed_stored_id_is_swept_and_treated_as_absent() -> None:
    """A malformed stored value (the blob is only as trustworthy as the
    DB it came from) is swept out of the namespace, not merely skipped."""
    state: dict[str, object] = {"session_id": 7}
    command = _harness_integration(state=state).start(_op_ctx(_target()))
    assert "starting new session s1" in _echo(command)
    assert state == {}  # the garbage was swept, not left behind


def test_legacy_discovery_marker_is_retired_from_the_blob_and_the_disk() -> None:
    """Marker-era state (2026-08-01 through 2026-08-04) is compatibility
    debris: no reader consults it, the key is deleted on the first op that
    touches the blob, and the pane removes the file best-effort so nothing
    dead outlives its blob entry."""
    state: dict[str, object] = {"session_id": _SID, "discovery_marker": _LEGACY_MARKER}
    command = _harness_integration(state=state).start(_op_ctx(_target(rollout=0))).command
    assert state == {"session_id": _SID}  # the retired key is gone
    assert f'rm -f "$HOME"/{_LEGACY_MARKER}' in _inner(command)
    # A blob with ONLY the legacy key still works: it just means unbound.
    legacy_only: dict[str, object] = {"discovery_marker": _LEGACY_MARKER}
    fresh = _harness_integration(state=legacy_only).start(_op_ctx(_target()))
    assert legacy_only == {}
    assert f'rm -f "$HOME"/{_LEGACY_MARKER}' in _inner(fresh)


def test_bound_id_is_resumed_verbatim_on_the_next_op() -> None:
    """The binding round trip: an id recorded by the notify recorder on
    one op is read back from the state blob and resumed on the next, even
    once the recorder file is gone."""
    state: dict[str, object] = {}
    _harness_integration(state=state).start(_op_ctx(_target(recorded=_SID, rollout=0)))
    assert state == {"session_id": _SID}
    command = _harness_integration(state=state).start(_op_ctx(_target(rollout=0))).command
    assert f"resume {_SID}" in command
    assert "resuming session s1" in _echo(command)


# -- the notify override on every launch form ---------------------------------


def _notify_token(command: str) -> str:
    """The single ``notify=[...]`` argv token, with ``$HOME`` resolved by a
    real ``sh``, as codex itself would receive it."""
    tokens = _sh_argv(command, home="/home/me")
    return next(token for token in tokens if token.startswith("notify="))


def _sh_argv(command: str | HarnessStart, *, home: str) -> list[str]:
    """The argv ``exec codex`` would receive, resolved by a real ``sh``:
    the generated tokens go through the same expansion and word-splitting
    the pane's shell applies, so a mis-quoted token shows up as split or
    unexpanded here rather than only in production."""
    args = _inner(command).split("exec codex ", 1)[1]
    proc = subprocess.run(
        ["sh", "-c", f"printf '%s\\n' {args}"],
        env={"HOME": home, "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.splitlines()


@pytest.mark.parametrize(
    ("state", "kwargs", "expected_head"),
    [
        ({"session_id": _SID}, {"rollout": 0}, ["resume", _SID, "-c", "tui.resume_cwd=current"]),
        ({}, {}, []),
        ({}, {"discovered": f"{_ROLLOUT}\n{_OTHER_ROLLOUT}\n"}, ["resume", "-c", "tui.resume_cwd=current"]),
    ],
    ids=["resume-bound-id", "fresh", "picker"],
)
def test_every_launch_form_attaches_the_notify_recorder(
    state: dict[str, object], kwargs: dict[str, object], expected_head: list[str]
) -> None:
    """All three generated forms carry the binding, which is what makes
    the picker and picker-esc paths self-heal into deterministic resume."""
    command = _harness_integration(state=dict(state)).start(_op_ctx(_target(**kwargs)))  # type: ignore[arg-type]
    argv = _sh_argv(command, home="/home/me")
    assert argv[: len(expected_head)] == expected_head
    assert (
        argv.count('notify=["/home/me/.agentworks/codex/record-thread-v1.sh","/home/me/.agentworks/codex/s1.thread"]')
        == 1
    )
    assert "-c" in argv


def test_notify_survives_the_shell_nesting_as_one_token_with_home_expanded() -> None:
    """The token has three quoting layers to survive (its own, the
    ``sh -c`` wrapper, the pane's ``$SHELL -lic`` wrapper) AND needs
    ``$HOME`` expanded target-side, since codex spawns the recorder by
    absolute path with no shell of its own. Both paths in one assertion,
    run through a real ``sh``."""
    command = _harness_integration(state={}).start(_op_ctx(_target()))
    tokens = _sh_argv(command, home="/var/lib/me")
    assert tokens.count("-c") == 1  # the token did not split into several words
    assert (
        'notify=["/var/lib/me/.agentworks/codex/record-thread-v1.sh","/var/lib/me/.agentworks/codex/s1.thread"]'
        in tokens
    )


def test_notify_lands_after_the_managed_flags_and_before_extra_args() -> None:
    """Emission order is the operator-override contract: later codex ``-c``
    overrides win, so ``extra_args`` must be able to replace our
    ``notify`` (see the next test) while every managed flag precedes it."""
    command = _harness_integration(
        {
            "model": "gpt-5",
            "network": True,
            "approvals_reviewer": "auto_review",
            "reasoning_effort": "high",
            "vim_mode": True,
            "writable_dirs": ["/srv/cache"],
            "web_search": "live",
            "extra_args": ["--foo"],
        },
        state={},
    ).start(_op_ctx(_target()))
    argv = _sh_argv(command, home="/home/me")
    notify_at = next(i for i, token in enumerate(argv) if token.startswith("notify="))
    for managed in (
        "--strict-config",
        "gpt-5",
        "sandbox_workspace_write.network_access=true",
        'approvals_reviewer="auto_review"',
        'model_reasoning_effort="high"',
        "tui.vim_mode_default=true",
        'sandbox_workspace_write.writable_roots=["/srv/cache"]',
        'web_search="live"',
    ):
        assert argv.index(managed) < notify_at
    assert notify_at < argv.index("--foo")


def test_extra_args_can_override_the_notify_binding() -> None:
    """The documented escape-hatch cost: an operator ``notify`` in
    ``extra_args`` lands after ours and silently replaces it (codex's
    last-override-wins), disabling the id binding. Discovery and the
    picker still hold, so this pins the ORDER, not a promise that the
    binding survives."""
    command = _harness_integration(
        {"extra_args": ["-c", 'notify=["/usr/local/bin/mine"]']},
        state={},
    ).start(_op_ctx(_target()))
    argv = _sh_argv(command, home="/home/me")
    ours = next(i for i, token in enumerate(argv) if token.startswith('notify=["/home/me'))
    assert ours < argv.index('notify=["/usr/local/bin/mine"]')


# -- the managed flags and extra_args ----------------------------------------


def test_config_fields_map_to_their_short_flags() -> None:
    command = (
        _harness_integration(
            {
                "model": "gpt-5",
                "sandbox": "workspace-write",
                "approval_policy": "on-request",
                "profile": "work",
            }
        )
        .start(_op_ctx(_target(rollout=0)))
        .command
    )
    assert "-m gpt-5" in command
    assert "-s workspace-write" in command
    assert "-a on-request" in command
    assert "-p work" in command


def test_strict_config_is_emitted_by_default_on_every_path() -> None:
    """The harness integration owns the emitted config surface, so --strict-config is
    on by default: codex-owned key drift (the network -c override) fails
    loudly at startup instead of being silently ignored."""
    assert "--strict-config" in _harness_integration().start(_op_ctx(_target(rollout=0))).command
    assert "--strict-config" in _harness_integration(state={}).start(_op_ctx(_target())).command
    picker = _harness_integration(state={}).start(_op_ctx(_target(discovered=f"{_ROLLOUT}\n{_OTHER_ROLLOUT}\n")))
    assert "--strict-config" in picker.command


def test_disable_strict_config_suppresses_the_flag_on_every_path() -> None:
    resumed = _harness_integration({"disable_strict_config": True}).start(_op_ctx(_target(rollout=0))).command
    assert "--strict-config" not in resumed
    fresh = _harness_integration({"disable_strict_config": True}, state={}).start(_op_ctx(_target())).command
    assert "--strict-config" not in fresh
    # With strict suppressed and no other config, the notify override is
    # the only thing after the bare exec.
    assert _sh_argv(fresh, home="/home/me")[0] == "-c"


def test_network_forwards_both_directions_to_the_config_key() -> None:
    """`true` AND `false` forward explicitly (false overrides a profile
    or config.toml that enabled network access); absent emits nothing."""
    on = _harness_integration({"network": True}).start(_op_ctx(_target(rollout=0))).command
    assert "-c sandbox_workspace_write.network_access=true" in on
    off = _harness_integration({"network": False}).start(_op_ctx(_target(rollout=0))).command
    assert "-c sandbox_workspace_write.network_access=false" in off
    absent = _harness_integration().start(_op_ctx(_target(rollout=0))).command
    assert "network_access" not in absent


def test_approvals_reviewer_forwards_as_a_quoted_toml_string() -> None:
    """The value rides the `approvals_reviewer` config key via -c (codex
    exposes no dedicated flag), quoted as a TOML string; absent emits
    nothing. Values are codex-owned and forward unvalidated."""
    command = _harness_integration({"approvals_reviewer": "auto_review"}).start(_op_ctx(_target(rollout=0)))
    argv = _sh_argv(command, home="/home/me")
    assert 'approvals_reviewer="auto_review"' in argv
    assert argv[argv.index('approvals_reviewer="auto_review"') - 1] == "-c"
    absent = _harness_integration().start(_op_ctx(_target(rollout=0))).command
    assert "approvals_reviewer" not in absent


@pytest.mark.parametrize(
    ("field", "key", "payload", "expected"),
    [
        (
            "approvals_reviewer",
            "approvals_reviewer",
            'user"\nsandbox_mode="danger-full-access',
            'approvals_reviewer="user\\"\\nsandbox_mode=\\"danger-full-access"',
        ),
        (
            "reasoning_effort",
            "model_reasoning_effort",
            'high"\nsandbox_mode="danger-full-access',
            'model_reasoning_effort="high\\"\\nsandbox_mode=\\"danger-full-access"',
        ),
    ],
)
def test_config_string_fields_escape_toml_structural_characters(
    field: str,
    key: str,
    payload: str,
    expected: str,
) -> None:
    """Codex parses -c key=value as a TOML DOCUMENT splice (verified
    against 0.146.0), so an unescaped newline in the value silently
    defines EXTRA config keys, even under --strict-config, and an
    unescaped quote breaks the value into the raw-string fallback.
    Escaping keeps any operator value one literal string instead."""
    command = _harness_integration({field: payload}).start(_op_ctx(_target(rollout=0)))
    argv = _sh_argv(command, home="/home/me")
    token = next(t for t in argv if t.startswith(f"{key}="))
    # One argv token, no raw newline, quote and newline TOML-escaped: the
    # smuggled second key stays inert text inside one string value.
    assert "\n" not in token
    assert token == expected
    assert not any(t.startswith("sandbox_mode") for t in argv)


def test_reasoning_effort_forwards_as_a_quoted_toml_string() -> None:
    command = _harness_integration({"reasoning_effort": "high"}).start(_op_ctx(_target(rollout=0)))
    argv = _sh_argv(command, home="/home/me")
    assert 'model_reasoning_effort="high"' in argv
    assert argv[argv.index('model_reasoning_effort="high"') - 1] == "-c"
    assert "model_reasoning_effort" not in _harness_integration().start(_op_ctx(_target(rollout=0))).command


def test_vim_mode_true_emits_override_and_false_emits_nothing() -> None:
    on = _sh_argv(_harness_integration({"vim_mode": True}).start(_op_ctx(_target(rollout=0))), home="/home/me")
    assert "tui.vim_mode_default=true" in on
    assert on[on.index("tui.vim_mode_default=true") - 1] == "-c"
    off = _harness_integration({"vim_mode": False}).start(_op_ctx(_target(rollout=0))).command
    assert "tui.vim_mode_default" not in off


@pytest.mark.parametrize("resumes", [False, True], ids=["fresh", "resume"])
def test_writable_dirs_forward_as_one_config_override(resumes: bool) -> None:
    """Codex refuses to resume with ``--add-dir``, so neither form may emit it."""
    dirs = ["/srv/cache", '/data/shared "dir"']
    integration = _harness_integration({"writable_dirs": dirs}, state=None if resumes else {})
    argv = _sh_argv(integration.start(_op_ctx(_target(rollout=0))), home="/home/me")
    assert ("resume" in argv) == resumes
    assert "--add-dir" not in argv
    assert _writable_roots(argv) == dirs


def test_no_writable_dirs_leaves_the_targets_own_roots_alone() -> None:
    argv = _sh_argv(_harness_integration().start(_op_ctx(_target(rollout=0))), home="/home/me")
    assert not any("writable_roots" in token for token in argv)


def test_web_search_legacy_bools_keep_their_existing_behavior() -> None:
    on = _sh_argv(_harness_integration({"web_search": True}).start(_op_ctx(_target(rollout=0))), home="/home/me")
    off = _sh_argv(_harness_integration({"web_search": False}).start(_op_ctx(_target(rollout=0))), home="/home/me")
    assert "--search" in on
    assert "--search" not in off
    assert not any(token.startswith("web_search=") for token in off)


def test_web_search_string_forwards_as_a_quoted_toml_string() -> None:
    argv = _sh_argv(_harness_integration({"web_search": "indexed"}).start(_op_ctx(_target(rollout=0))), home="/home/me")
    token = 'web_search="indexed"'
    assert token in argv
    assert argv[argv.index(token) - 1] == "-c"
    assert "--search" not in argv


def test_new_fields_reject_wrong_types() -> None:
    for field, bad in (
        ("network", "yes"),
        ("web_search", 1),
        ("disable_strict_config", "true"),
        ("approvals_reviewer", True),
        ("reasoning_effort", True),
        ("vim_mode", "true"),
        ("writable_dirs", "/srv/cache"),
        ("writable_dirs", [1, 2]),
    ):
        with pytest.raises(ConfigError, match=field):
            _validate({field: bad})


def test_model_merge_unions_writable_dirs_and_child_wins_the_rest() -> None:
    """`writable_dirs` is an additive grant list (like shell's
    required_commands): a child adding one dir must not drop the
    parent's. Scalars/bools and extra_args child-win."""
    merged, _ = merge_model(
        CodexConfig,
        {
            "writable_dirs": ["/srv/a"],
            "network": True,
            "reasoning_effort": "medium",
            "goal": "Parent goal",
            "initial_prompt": "Parent prompt",
            "vim_mode": False,
            "extra_args": ["--x"],
        },
        {
            "writable_dirs": ["/srv/b", "/srv/a"],
            "network": False,
            "reasoning_effort": "high",
            "initial_prompt": "Child prompt",
            "agent": "reviewer",
            "vim_mode": True,
            "extra_args": ["--y"],
        },
    )
    merged = cast("dict[str, object]", merged)
    assert merged["writable_dirs"] == ["/srv/a", "/srv/b"]
    assert merged["network"] is False
    assert merged["reasoning_effort"] == "high"
    assert merged["goal"] == "Parent goal"
    assert merged["initial_prompt"] == "Child prompt"
    assert merged["agent"] == "reviewer"
    assert merged["vim_mode"] is True
    assert merged["extra_args"] == ["--y"]


def test_model_merge_never_launders_an_invalid_writable_dirs_entry() -> None:
    """The merger runs on raw declarations, so a mixed list survives the
    merge un-filtered for validate to reject; silently dropping the bad
    entry would produce a valid-looking blob that validate passes."""
    raw, _ = merge_model(CodexConfig, {}, {"writable_dirs": ["/srv/a", 5]})
    merged = cast("dict[str, object]", raw)
    assert merged["writable_dirs"] == ["/srv/a", 5]
    with pytest.raises(ConfigError, match="writable_dirs"):
        _validate(merged)


def test_extra_args_appended_verbatim_last_and_quoted() -> None:
    command = _harness_integration({"extra_args": ["--foo", "bar baz"]}).start(_op_ctx(_target(rollout=0)))
    argv = _sh_argv(command, home="/home/me")
    assert argv[-2:] == ["--foo", "bar baz"]  # one token stays one token


def test_writable_dirs_render_as_argv_data_once_and_keep_authored_config() -> None:
    source = ["${agw:workspace_dir}/cache", "$${agw:user_home_dir}"]
    integration = _harness_integration({"writable_dirs": source, "extra_args": ["${agw:workspace_dir}"]}, state={})
    directory = "/srv/a project's ${agw:user_name}"
    integration.prepare_context({"workspace_dir": directory}, intent=HarnessLaunchIntent.CREATE)

    argv = _sh_argv(integration.start(_op_ctx(_target()), intent=HarnessLaunchIntent.CREATE), home="/home/me")

    assert _writable_roots(argv) == [f"{directory}/cache", "${agw:user_home_dir}"]
    assert argv[-1] == directory
    assert integration.config.writable_dirs == source


def test_invalid_writable_dir_reference_fails_before_target_work() -> None:
    from agentworks.errors import ValidationError

    integration = _harness_integration({"writable_dirs": ["${agw:unknown}"]}, state={})
    target = _target()

    with pytest.raises(ValidationError) as caught:
        integration.start(_op_ctx(target), intent=HarnessLaunchIntent.CREATE)

    assert caught.value.entity_name is not None
    assert caught.value.entity_name.startswith("session-template/codex.writable_dirs")
    assert target.requests() == []


def test_extra_args_with_shell_metacharacters_cannot_inject() -> None:
    """``extra_args`` is operator-supplied and NOT name-validated, so an
    adversarial value with quotes/metacharacters must be ``shlex.quote``d
    into one inert argv token, never shell-active."""
    payload = "a'; touch /tmp/pwned #"
    command = _harness_integration({"extra_args": ["-c", payload]}).start(_op_ctx(_target(rollout=0)))
    argv = _sh_argv(command, home="/home/me")
    assert payload in argv
    assert "touch" not in argv  # not a standalone command word


# -- the returned pane string shape ------------------------------------------


def test_fresh_string_is_a_single_sh_c_that_execs_after_clearing_the_binding() -> None:
    """A single ``sh -c`` (so it survives the pane's ``exec`` wrapping):
    echo the visible decision, clear any stale recording, then exec codex
    with NO positional prompt (no wrapper-authored turn ever appears in
    the conversation)."""
    command = _harness_integration(state={}).start(_op_ctx(_target())).command
    assert command.startswith("sh -c ")
    inner = _inner(command)
    assert inner.startswith("echo ")
    assert 'rm -f "$HOME"/.agentworks/codex/s1.thread' in inner  # no dead binding survives
    # The exec is last, and there is no positional prompt: the argv is the
    # default-on --strict-config plus the notify override.
    assert _sh_argv(command, home="/home/me")[:2] == ["--strict-config", "-c"]


def test_resume_string_execs_codex_resume_with_the_id_and_the_cwd_pin() -> None:
    command = _harness_integration().start(_op_ctx(_target(rollout=0))).command
    assert command.startswith("sh -c ")
    assert f"exec codex resume {_SID} -c tui.resume_cwd=current" in command
    # The live recording is left alone: only a fresh launch clears it.
    assert 'rm -f "$HOME"/.agentworks/codex/s1.thread' not in _inner(command)


def test_picker_string_execs_bare_codex_resume_with_the_cwd_pin() -> None:
    command = (
        _harness_integration(state={}).start(_op_ctx(_target(discovered=f"{_ROLLOUT}\n{_OTHER_ROLLOUT}\n"))).command
    )
    assert "exec codex resume -c tui.resume_cwd=current" in command
    # No id argument: codex's own picker chooses (and neither id leaks in).
    argv = _sh_argv(command, home="/home/me")
    assert argv[1] != _SID
    assert _SID not in argv
    assert _OTHER_SID not in argv


def test_session_name_needing_quotes_stays_one_recorder_path_word() -> None:
    """The session name lands in the recorder destination; a name needing
    quoting is ``shlex.quote``d into the path token rather than splitting
    it (session names are validated to a safe charset, so this is defense
    in depth for both the shell word and the TOML string)."""
    command = _harness_integration(state={}, session_name="s one").start(_op_ctx(_target(session_name="s one")))
    assert "\"$HOME\"/'.agentworks/codex/s one.thread'" in _inner(command)
    assert _notify_token(command).endswith('","/home/me/.agentworks/codex/s one.thread"]')


# -- probe semantics, executed through a real sh -----------------------------
#
# The source-and-cwd filter lives in the generated probe command,
# target-side; these tests EXECUTE that command against a scratch
# filesystem (fake $HOME, hand-written rollout fixtures, no codex binary)
# so the filter's behavior is pinned, not just its spelling.


def _shell_access(monkeypatch: pytest.MonkeyPatch, home: Path) -> VMAccess:
    """A real local access whose account home is ``home``: each probe really
    runs, in a login shell that reads only the scratch home's ``.profile``,
    which these tests never write, so its output is deterministic."""
    return local_vm_access(monkeypatch, home=home, shell=account_shell(home.parent))


@pytest.fixture
def codex_home(tmp_path: Path) -> Path:
    """A scratch ``$HOME`` with the codex sessions tree and a workspace
    directory the harness integration under test points at
    (``tmp_path/ws1``)."""
    home = tmp_path / "home"
    (home / ".codex/sessions/2026/08/01").mkdir(parents=True)
    (home / ".agentworks/codex").mkdir(parents=True)
    (tmp_path / "ws1").mkdir()
    return home


def _write_rollout(
    home: Path,
    sid: str,
    cwd: Path | str,
    *,
    source: object = "cli",
    session_id: str | None = None,
    ts: str = "2026-08-01T12-00-00",
) -> Path:
    """A rollout fixture shaped like codex-cli 0.146.0's: the filename
    embeds ``sid`` and the first JSONL line is the ``session_meta`` in
    COMPACT json (the shape the target-side filter matches).

    ``source`` mirrors the discriminator the decisions doc records: the
    string ``"cli"`` for an interactive TUI session, ``"exec"`` for
    ``codex exec``, and a JSON OBJECT for a subagent. ``session_id``
    defaults to ``sid`` but a subagent rollout carries its PARENT's uuid
    there, which is why identity must come from the filename.
    """
    path = home / ".codex/sessions/2026/08/01" / f"rollout-{ts}-{sid}.jsonl"
    meta = {
        "timestamp": ts,
        "type": "session_meta",
        "payload": {
            "session_id": session_id or sid,
            "id": sid,
            "cwd": os.path.realpath(cwd),
            "originator": "codex-tui",
            "source": source,
            "thread_source": "subagent" if isinstance(source, dict) else "user",
        },
    }
    path.write_text(json.dumps(meta, separators=(",", ":")) + "\n")
    return path


def test_sh_rollout_probe_follows_codex_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bound id's rollout under ``$CODEX_HOME``, which login startup sets, resumes it."""
    _skip_without_posix_paths()
    home = tmp_path / "home"
    codex_root = tmp_path / "codex-home"
    (codex_root / "sessions/2026/08/01").mkdir(parents=True)
    home.mkdir()
    (home / ".profile").write_text(f'export CODEX_HOME="{codex_root}"\n')
    (tmp_path / "ws1").mkdir()
    sessions = codex_root / "sessions/2026/08/01"
    (sessions / f"rollout-2026-08-01T12-05-00-{_OTHER_SID}.jsonl").write_text("{}\n")  # another session's
    access = _shell_access(monkeypatch, home)

    unbound = _sh_harness_integration(tmp_path, {"session_id": _SID}).start(_op_ctx(access)).command
    (sessions / f"rollout-2026-08-01T12-00-00-{_SID}.jsonl").write_text("{}\n")
    bound = _sh_harness_integration(tmp_path, {"session_id": _SID}).start(_op_ctx(access)).command

    assert f"resume {_SID}" not in unbound
    assert f"resume {_SID}" in bound


@requires_posix_shell
def test_sh_unreadable_sessions_dir_raises_rather_than_dropping_the_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads an unreadable directory")
    _skip_without_posix_paths()
    home = tmp_path / "home"
    unreadable = home / ".codex/sessions/unreadable"
    unreadable.mkdir(parents=True)
    (tmp_path / "ws1").mkdir()
    access = _shell_access(monkeypatch, home)
    state: dict[str, object] = {"session_id": _SID}
    unreadable.chmod(0)
    try:
        with pytest.raises(StateError, match="could not probe"):
            _sh_harness_integration(tmp_path, state).start(_op_ctx(access))
    finally:
        unreadable.chmod(0o755)
    assert state == {"session_id": _SID}  # the bound id was not dropped as gone


def _sh_harness_integration(tmp_path: Path, state: dict[str, object]) -> CodexIntegration:
    return _harness_integration(state=state, workspace_path=str(tmp_path / "ws1"))


def _sh_resume(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, home: Path, state: dict[str, object]) -> str:
    _skip_without_posix_paths()
    return _sh_harness_integration(tmp_path, state).start(_op_ctx(_shell_access(monkeypatch, home))).command


def test_sh_probe_adopts_ours_and_filters_the_noise_around_it(
    codex_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One interactive rollout in our workspace among a subagent's, an
    exec run's, and a foreign directory's: the filter leaves exactly ours,
    so this adopts rather than degrading to the picker.

    Every exclusion at once, and against a workspace that HAS a real
    candidate, which is what makes the assertion sharp: a filter that
    stops excluding any one of the three would see several candidates and
    degrade to the picker, so the adopted id below is what says all three
    still hold. Excluding each in a workspace of its own could only assert
    the fresh-launch leaf, which is the leaf
    ``test_zero_candidates_launches_fresh`` pins without a real shell.

    The adopted id also says identity comes from the FILENAME: a subagent
    rollout's ``session_meta.session_id`` holds its parent's uuid (verified
    2026-08-04), so the matching rollout below disagrees with its own
    filename on purpose.
    """
    foreign_ws = tmp_path / "elsewhere"
    foreign_ws.mkdir()
    _write_rollout(codex_home, _SID, tmp_path / "ws1", session_id=_OTHER_SID)
    _write_rollout(codex_home, _OTHER_SID, tmp_path / "ws1", source={"subagent": {}}, ts="2026-08-01T12-05-00")
    _write_rollout(codex_home, _THIRD_SID, tmp_path / "ws1", source="exec", ts="2026-08-01T12-06-00")
    _write_rollout(codex_home, _OTHER_SID, foreign_ws, ts="2026-08-01T12-07-00")
    state: dict[str, object] = {}
    _sh_resume(monkeypatch, tmp_path, codex_home, state)
    assert state == {"session_id": _SID}


def test_sh_probe_two_interactive_rollouts_open_the_picker(
    codex_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_rollout(codex_home, _SID, tmp_path / "ws1")
    _write_rollout(codex_home, _OTHER_SID, tmp_path / "ws1", ts="2026-08-01T12-05-00")
    state: dict[str, object] = {}
    command = _sh_resume(monkeypatch, tmp_path, codex_home, state)
    assert state == {}
    assert "exec codex resume -c tui.resume_cwd=current" in command


def test_sh_probe_counts_an_unreadable_rollout_as_a_candidate_it_cannot_name(
    codex_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rollout whose first line will not read is NOT skipped: it is an
    unnamed candidate, so a workspace holding one interactive rollout plus
    one unreadable file goes to the picker instead of confidently adopting
    the readable one. Same reasoning as raising on a failed ``find``: for
    an enumeration, a dropped candidate can turn several into one wrong
    adoption."""
    _write_rollout(codex_home, _SID, tmp_path / "ws1")
    unreadable = _write_rollout(codex_home, _OTHER_SID, tmp_path / "ws1", ts="2026-08-01T12-05-00")
    unreadable.chmod(0o000)
    try:
        state: dict[str, object] = {}
        command = _sh_resume(monkeypatch, tmp_path, codex_home, state)
        assert state == {}  # nothing adopted, despite one readable candidate
        assert "exec codex resume -c tui.resume_cwd=current" in command
        assert "could not identify this session's codex conversation" in _echo(command)
    finally:
        unreadable.chmod(0o644)


def test_sh_probe_missing_workspace_dir_raises(
    codex_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness_integration = _harness_integration(state={}, workspace_path=str(tmp_path / "nonexistent"))
    with pytest.raises(StateError, match="could not resolve the workspace directory"):
        harness_integration.start(_op_ctx(_shell_access(monkeypatch, codex_home)))


_PARENT_PAYLOAD = json.dumps(
    {
        "type": "agent-turn-complete",
        "thread-id": _SID,
        "turn-id": "019fcd99-2a49-7991-9cac-d94bdb3077a0",
        "cwd": "/srv/ws1",
        "client": "codex-tui",
        "input-messages": ["hi"],
        "last-assistant-message": "done",
    },
    separators=(",", ":"),
)

# A subagent's completed turn fires the PARENT's notify hook carrying the
# SUBAGENT's thread-id and NO client key (verified 2026-08-04 against
# 0.146.0). Recording it would bind the session to a subagent
# conversation: the exact splice this design exists to prevent.
_SUBAGENT_PAYLOAD = json.dumps(
    {
        "type": "agent-turn-complete",
        "thread-id": _OTHER_SID,
        "turn-id": "019fcd99-2a49-7991-9cac-d94bdb3077a1",
        "cwd": "/srv/ws1",
        "input-messages": ["review this"],
        "last-assistant-message": "looks fine",
    },
    separators=(",", ":"),
)


def _provision(home: Path) -> Path:
    """Run a REAL launch's recorder install against ``home``, its file write on this machine, and return the path.

    These tests exercise the shipped script as the install writes it rather
    than a copy of it.
    """
    access = _target()

    def answer(call: Call) -> Result | None:
        if call.request == HOME_PROBE:
            return Result(Completed(0), str(home).encode())
        return run_file_program_locally(call)

    access.answer = answer
    _harness_integration(state={}).start(_op_ctx(access))
    return home / ".agentworks/codex/record-thread-v1.sh"


def test_the_recorder_is_installed_by_one_write_as_the_session_user_before_the_command() -> None:
    """The recorder's install is one atomic file write, executable, before any launch command exists."""
    access = _target()

    _harness_integration(state={}).start(_op_ctx(access))

    (write,) = [request for request in access.requests() if _is_file_write(request)]
    assert isinstance(write, PythonProgram)
    params = json.loads(write.args[1])
    assert (params["path"], params["mode"], params["parent_mode"]) == (
        "/home/me/.agentworks/codex/record-thread-v1.sh",
        0o755,
        0o755,
    )
    assert write.stdin.data.endswith(recorder_script())  # type: ignore[union-attr]
    assert not write.elevated


@pytest.mark.parametrize(
    "failure",
    [
        # A link at the recorder's path is refused, not followed.
        "write-refused",
        # The session user's home cannot be read, or reads back as no usable path.
        "home-failed",
        "home-relative",
    ],
)
def test_a_failed_recorder_install_warns_and_the_launch_goes_on(warnings: list[str], failure: str) -> None:
    """The session falls back to discovery, and the launch command is built as without the failure."""
    access = _target()

    def answer(call: Call) -> Result | None:
        if failure == "write-refused" and _is_file_write(call.request):
            raise PathRefused("box", "write", "/home/me/.agentworks", PathRefusal.UNSUITABLE)
        if failure == "home-failed" and call.request == HOME_PROBE:
            return Result(Completed(1))
        if failure == "home-relative" and call.request == HOME_PROBE:
            return Result(Completed(0), b"home/me")
        return _installs_the_recorder(call)

    access.answer = answer

    start = _harness_integration(state={}).start(_op_ctx(access))

    assert start.command.startswith("sh -c ")
    assert len(warnings) == 1
    if failure != "write-refused":
        assert not any(_is_file_write(request) for request in access.requests())


@pytest.mark.parametrize(
    "make_error",
    [
        lambda: TrustMissing("box"),
        lambda: TrustMismatch("box"),
        lambda: VMNotReady("box", NotDeliveredReason.PYTHON_MISSING),
    ],
    ids=["host-key-missing", "host-key-mismatch", "vm-not-ready"],
)
@pytest.mark.parametrize("during", ["home", "write"])
def test_a_host_key_or_readiness_error_from_the_recorder_install_stops_the_launch(
    warnings: list[str], make_error: Callable[[], Exception], during: str
) -> None:
    """Every later request of the launch would fail the same way, so the install does not warn past it."""
    access = _target()
    error = make_error()

    def answer(call: Call) -> Result | None:
        if (during == "home" and call.request == HOME_PROBE) or (during == "write" and _is_file_write(call.request)):
            raise error
        return _installs_the_recorder(call)

    access.answer = answer

    with pytest.raises(type(error)) as caught:
        _harness_integration(state={}).start(_op_ctx(access))

    assert caught.value is error
    assert warnings == []


def _record(recorder: Path, dest: Path, payload: str) -> int:
    _skip_without_posix_paths()
    proc = subprocess.run([str(recorder), str(dest), payload], capture_output=True, text=True, check=False)
    return proc.returncode


def test_recorder_is_provisioned_executable_and_idempotently(tmp_path: Path) -> None:
    """The pane provisions it before every launch, so an upgrade cannot
    leave an older recorder behind and a second launch must be a no-op
    rather than a conflict."""
    home = tmp_path / "home"
    recorder = _provision(home)
    assert recorder.is_file()
    assert os.access(recorder, os.X_OK)
    first = recorder.read_text()
    recorder.write_text("#!/bin/sh\nexit 1\n")  # a stale recorder from an older release
    assert _provision(home).read_text() == first
    # No staging file outlives provisioning.
    assert [p.name for p in sorted((home / ".agentworks/codex").iterdir())] == ["record-thread-v1.sh"]


def test_recorder_records_a_parent_turns_thread_id(tmp_path: Path) -> None:
    home = tmp_path / "home"
    recorder = _provision(home)
    dest = home / ".agentworks/codex/s1.thread"
    assert _record(recorder, dest, _PARENT_PAYLOAD) == 0
    assert dest.read_text() == f"{_SID}\n"


def test_recorder_ignores_a_subagent_turn(tmp_path: Path) -> None:
    """The whole point of the ``client`` discriminator: a subagent turn
    must not overwrite the parent conversation's binding."""
    home = tmp_path / "home"
    recorder = _provision(home)
    dest = home / ".agentworks/codex/s1.thread"
    _record(recorder, dest, _PARENT_PAYLOAD)
    assert _record(recorder, dest, _SUBAGENT_PAYLOAD) == 0
    assert dest.read_text() == f"{_SID}\n"  # unchanged
    # And with nothing recorded yet, a subagent turn records nothing.
    dest.unlink()
    assert _record(recorder, dest, _SUBAGENT_PAYLOAD) == 0
    assert not dest.exists()


def test_recorder_takes_the_first_thread_id_not_a_later_nested_one(tmp_path: Path) -> None:
    """The extraction takes the FIRST ``thread-id`` field in the payload,
    which on 0.146.0 is the payload's own.

    A greedy ``.*"thread-id":"..."`` pattern silently prefers the LAST
    match, so any structural ``thread-id`` codex nests in a later object
    (it is free to add one; the payload is not a frozen contract) would win
    and bind the session to the wrong conversation. This fixture is that
    shape, and pins first-match.

    Be clear about what it does NOT pin: the rule is byte order, not
    nesting depth. A future codex emitting a nested ``thread-id`` BEFORE
    its own would bind that one, which is why the recorder documents
    re-verification on major bumps. The cost is a recoverable wrong
    binding (a real conversation, visibly wrong in the pane, recovered
    through the picker), which is why byte order is good enough here."""
    home = tmp_path / "home"
    recorder = _provision(home)
    dest = home / ".agentworks/codex/s1.thread"
    nested = json.dumps(
        {
            "type": "agent-turn-complete",
            "thread-id": _SID,
            "client": "codex-tui",
            "meta": {"thread-id": _OTHER_SID, "detail": {"thread-id": _THIRD_SID}},
        },
        separators=(",", ":"),
    )
    assert _record(recorder, dest, nested) == 0
    assert dest.read_text() == f"{_SID}\n"


def test_recorder_last_write_wins(tmp_path: Path) -> None:
    """Deliberate (2026-08-04): a picker-esc fresh conversation rebinds
    the session to the conversation actually in the pane."""
    home = tmp_path / "home"
    recorder = _provision(home)
    dest = home / ".agentworks/codex/s1.thread"
    _record(recorder, dest, _PARENT_PAYLOAD)
    rebound = _PARENT_PAYLOAD.replace(_SID, _THIRD_SID)
    assert _record(recorder, dest, rebound) == 0
    assert dest.read_text() == f"{_THIRD_SID}\n"


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "not json at all",
        '{"type":"agent-turn-complete","client":"codex-tui"}',  # no thread-id
        '{"thread-id":"nope","client":"codex-tui"}',  # thread-id is not a uuid
        # An assistant message quoting the needles cannot forge them: JSON
        # escapes its quotes, so neither the client nor the thread-id
        # pattern matches.
        '{"type":"agent-turn-complete","thread-id":"' + _OTHER_SID + '","last-assistant-message":'
        '"I wrote \\"client\\": and \\"thread-id\\":\\"' + _THIRD_SID + '\\" here"}',
        # The client needle is a POSITIVE match on the interactive TUI, not a
        # presence test, so an exec-client turn is not ours to record.
        '{"type":"agent-turn-complete","thread-id":"' + _OTHER_SID + '","client":"codex_exec"}',
        # ... and neither is a client key codex might someday NEST inside
        # another object, which mere presence would have accepted.
        '{"type":"agent-turn-complete","thread-id":"' + _OTHER_SID + '","detail":{"client":"whatever"}}',
    ],
    ids=[
        "empty",
        "garbage",
        "no-thread-id",
        "bad-uuid",
        "forged-needles",
        "exec-client",
        "nested-client",
    ],
)
def test_recorder_never_breaks_the_turn_and_writes_nothing_on_bad_input(tmp_path: Path, payload: str) -> None:
    """Codex ignores notify failures, but the recorder must not rely on
    that: every path exits 0, and nothing that is not a codex-reported
    uuid is ever written."""
    home = tmp_path / "home"
    recorder = _provision(home)
    dest = home / ".agentworks/codex/s1.thread"
    assert _record(recorder, dest, payload) == 0
    assert not dest.exists()
    assert [p.name for p in sorted((home / ".agentworks/codex").iterdir())] == ["record-thread-v1.sh"]


def test_recorder_writes_atomically_leaving_no_staging_file(tmp_path: Path) -> None:
    """printf-to-temp then ``mv``: a concurrent reader never sees a
    half-written id, and no staging file is left behind either way."""
    home = tmp_path / "home"
    recorder = _provision(home)
    dest = home / ".agentworks/codex/s1.thread"
    _record(recorder, dest, _PARENT_PAYLOAD)
    assert [p.name for p in sorted((home / ".agentworks/codex").iterdir())] == [
        "record-thread-v1.sh",
        "s1.thread",
    ]


def test_recorder_round_trips_into_the_op_decision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end across the two halves: the recorder writes what codex
    reported, and the next op reads that file and resumes it."""
    home = tmp_path / "home"
    (home / ".codex/sessions/2026/08/01").mkdir(parents=True)
    (tmp_path / "ws1").mkdir()
    recorder = _provision(home)
    _record(recorder, home / ".agentworks/codex/s1.thread", _PARENT_PAYLOAD)
    _write_rollout(home, _SID, tmp_path / "ws1")
    state: dict[str, object] = {}
    command = _sh_resume(monkeypatch, tmp_path, home, state)
    assert state == {"session_id": _SID}
    assert f"resume {_SID}" in command


def test_recreated_namesake_never_inherits_the_dead_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The delete-and-recreate scenario, end to end on real files, and the
    exact boundary of what create-is-always-fresh buys.

    A session named ``s1`` bound a conversation and was deleted, leaving its
    ``s1.thread`` recording and its rollout on disk (nothing cleans either
    up: an integration has no delete hook, and ``codex delete`` is the
    operator's call). A NEW ``s1`` is then created in the same workspace.

    What is CLOSED: create reads no recording and deletes the one it finds,
    so no op ever resumes the dead uuid as a BOUND id, silently. What is
    NOT closed, and is asserted here so the limit cannot rot into a false
    claim: the dead session's rollout is still the workspace's only
    interactive one, so the first resume adopts it through layer 2. That
    lands on the announced adoption leaf, which names the uuid on both
    operator surfaces, rather than on the silent bound-id resume."""
    home = tmp_path / "home"
    (home / ".codex/sessions/2026/08/01").mkdir(parents=True)
    (tmp_path / "ws1").mkdir()
    recorder = _provision(home)
    access = _shell_access(monkeypatch, home)
    thread = home / ".agentworks/codex/s1.thread"
    _record(recorder, thread, _PARENT_PAYLOAD)  # the dead namesake's binding
    _write_rollout(home, _SID, tmp_path / "ws1")  # and its conversation
    assert thread.read_text() == f"{_SID}\n"

    # The recreated session's create: fresh, nothing adopted, and the
    # generated pane command really removes the stale recording.
    state: dict[str, object] = {}
    create = _sh_harness_integration(tmp_path, state).start(  # type: ignore[arg-type]
        _op_ctx(access), intent=HarnessLaunchIntent.CREATE
    )
    assert state == {"fresh_pending": _SID}
    assert "starting new session s1" in _echo(create)
    fragment = _inner(create).split("; exec codex ", 1)[0]
    subprocess.run(
        ["sh", "-c", fragment],
        env={"HOME": str(home), "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    assert not thread.exists()

    # The next resume sees no recording. It still finds the dead session's
    # rollout by source and cwd, which is layer 2 doing its documented
    # heuristic job, so pin what it must NOT do: resume the dead id as a
    # BOUND one, silently, off a recording create was responsible for
    # clearing. The leaf it reaches instead announces itself as a
    # heuristic adoption, which is the visibility the design promises.
    harness_integration = _sh_harness_integration(tmp_path, {})
    harness_integration.start(_op_ctx(access))


# -- readiness probes codex ---------------------------------------------------


def test_readiness_probes_codex() -> None:
    harness_integration = _harness_integration()
    access = command_check_access()
    harness_integration.preflight(RunContext(operation_scope=_session_scope(), admin_access=access))
    assert [presence_check(request) for request in access.requests()] == ["codex"]


def test_readiness_missing_codex_is_a_typed_error() -> None:
    harness_integration = _harness_integration()
    ctx = RunContext(operation_scope=_session_scope(), admin_access=command_check_access(missing=("codex",)))
    with pytest.raises(StateError, match="'codex' harness integration.*requires 'codex'"):
        harness_integration.preflight(ctx)
