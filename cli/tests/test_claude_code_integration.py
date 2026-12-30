"""The ``claude-code`` harness integration: config vocabulary, the resume-vs-launch
detection (both directions), the flag mapping and ``extra_args``
passthrough, the visible decision, the stored-id persistence, the legacy
pre-namespacing state hoist, and that readiness probes ``claude``.

Detection is exercised with NO real ``claude`` binary by answering the one
request the op makes (the conversation probe), keyed on the stored session
id (``claude-code-lld.md`` "Test double").
"""

from __future__ import annotations

import json
import os
import shlex
from typing import TYPE_CHECKING, cast

import pytest

from agentworks.capabilities.base import OperationScope, RunContext, ScopeLevel
from agentworks.capabilities.config import capability_config_references, validate_capability_config
from agentworks.capabilities.harness_integration import HarnessLaunchIntent, HarnessStart
from agentworks.errors import ConfigError, StateError
from agentworks.execution.errors import ExecutionIncomplete
from agentworks.execution.requests import Script
from agentworks.execution.results import Completed, Result, Unknown, UnknownReason
from agentworks.plugins.claude.conversation_probe import conversation_request
from agentworks.plugins.claude.harness_integration import ClaudeCodeConfig, ClaudeCodeIntegration
from agentworks.schema import RefOwner, merge_model
from tests.conftest import requires_posix_shell
from tests.vm_access_support import (
    Admin,
    RecordingVMAccess,
    account_shell,
    command_check_access,
    local_vm_access,
    presence_check,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from agentworks.execution.access import VMAccess
    from agentworks.schema.reference import ConfigReference

_SID = "939b1597-7c61-5ace-80f4-14617b7b4257"  # a fixed stored uuid


def _harness_integration(
    config: Mapping[str, object] | None = None,
    *,
    session_name: str = "s1",
    state: dict[str, object] | None = None,
    admin: bool = True,
    last_started_at: str | None = None,
) -> ClaudeCodeIntegration:
    return ClaudeCodeIntegration(
        "claude",
        config or {},
        session_name=session_name,
        vm_name="box",
        workspace_name="ws1",
        workspace_path="/srv/ws1",
        target=None,
        admin=admin,
        last_started_at=last_started_at,
        state={"session_id": _SID} if state is None else state,
    )


def _launch_target(*, transcript: int | None = None) -> RecordingVMAccess:
    """The admin's access, answering the stored id's probe with a matching result and exit status.

    Any other request fails the test.
    """
    access = RecordingVMAccess([], Admin())
    access.default_outcome = AssertionError("an unscripted request reached the launch target")
    if transcript is not None:
        stdout = f"AGW_CLAUDE_TRANSCRIPT={int(transcript == 0)}\n".encode() if transcript in (0, 1) else b""
        access.respond(conversation_request(_SID), Result(Completed(transcript), stdout))
    return access


def _op_ctx(access: VMAccess) -> RunContext:
    """A context carrying only the launch target's access (admin mode); the op
    reads ``ctx.admin_access()`` and touches no scope."""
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


# -- config vocabulary -------------------------------------------------------


def _refs(blob: dict[str, object]) -> tuple[ConfigReference, ...]:
    return capability_config_references(
        kind="harness-integration",
        name="claude-code",
        config=blob,
        owner=RefOwner(kind="session-template", name="claude"),
        facet="session",
    )


def test_only_the_token_implies_a_reference() -> None:
    """Extraction is total: a malformed blob contributes no edge rather than raising."""
    assert _refs({"model": "x"}) == ()
    assert _refs({"model": 3, "nonsense": "typo", "auth": "claude-token"}) == ()
    (reference,) = _refs({"auth": {"oauth_token": "claude-token"}})
    assert (reference.kind, reference.name) == ("secret", "claude-token")


def _validate(blob: dict[str, object]) -> None:
    """Validation is the CORE's now: it reads the model this integration
    declares, and no integration code runs."""
    validate_capability_config(
        kind="harness-integration",
        name="claude-code",
        config=blob,
        owner=RefOwner(kind="session-template", name="claude"),
        facet="session",
    )


def test_validation_accepts_the_optional_fields_and_empty_config() -> None:
    _validate(
        {
            "permission_mode": "acceptEdits",
            "model": "opus",
            "reasoning_effort": "high",
            "goal": "Finish the migration",
            "initial_prompt": "Start with the failing tests",
            "agent": "reviewer",
            "append_system_prompt": "Keep changes focused",
            "remote_control": True,
            "vim_mode": True,
            "terminal_bell": True,
            "extra_args": ["--foo"],
        }
    )
    _validate({})


def test_validation_rejects_unknown_field() -> None:
    with pytest.raises(ConfigError, match="permision_mode: unknown field; expected one of:"):
        _validate({"permision_mode": "typo"})


@pytest.mark.parametrize(
    "field",
    ["model", "reasoning_effort", "goal", "initial_prompt", "agent", "append_system_prompt"],
)
def test_validation_rejects_non_string_flag_values(field: str) -> None:
    with pytest.raises(ConfigError):
        _validate({field: 3})


def test_validation_rejects_non_list_extra_args() -> None:
    with pytest.raises(ConfigError, match="extra_args: must be a list"):
        _validate({"extra_args": "just-a-string"})


def test_model_merge_replaces_extra_args_including_with_an_empty_list() -> None:
    raw, _ = merge_model(
        ClaudeCodeConfig,
        {"extra_args": ["--parent"]},
        {"extra_args": []},
    )
    assert cast("dict[str, object]", raw)["extra_args"] == []


@pytest.mark.parametrize("auth", ["claude-token", {}, {"oauth_token": ""}, {"oauth_token": "a", "api_key": "b"}])
def test_validation_rejects_an_auth_block_that_does_not_name_one_token(auth: object) -> None:
    with pytest.raises(ConfigError):
        _validate({"auth": auth})


@pytest.mark.parametrize(
    "field", ["remote_control", "vim_mode", "terminal_bell", "skip_onboarding", "trust_workspaces"]
)
def test_validation_rejects_non_boolean_preferences(field: str) -> None:
    with pytest.raises(ConfigError):
        _validate({field: "yes"})


def test_construct_revalidates_config() -> None:
    with pytest.raises(ConfigError, match="nope: unknown field"):
        _harness_integration({"nope": 1})


# -- detection: present -> resume, absent -> launch fresh --------------------


def test_present_transcript_resumes() -> None:
    target = _launch_target(transcript=0)  # found
    command = _harness_integration().start(_op_ctx(target)).command
    assert f"--resume {_SID}" in command
    assert "--session-id" not in command
    assert "resuming session s1" in command


def test_absent_transcript_launches_fresh() -> None:
    target = _launch_target(transcript=1)  # not found
    command = _harness_integration().start(_op_ctx(target)).command
    assert f"--session-id {_SID}" in command
    assert "--resume" not in command
    assert "starting new session s1" in command


def test_resume_only_resumes_an_existing_transcript() -> None:
    target = _launch_target(transcript=0)
    result = _harness_integration(state={"session_id": _SID}).start(
        _op_ctx(target), intent=HarnessLaunchIntent.RESUME_ONLY
    )
    assert _claude_argv(result)[:2] == ["--resume", _SID]


@pytest.mark.parametrize(
    ("state", "target", "expected_probe_count"),
    [
        pytest.param({}, _launch_target(), 0, id="no-stored-id"),
        pytest.param({"session_id": _SID}, _launch_target(transcript=1), 1, id="no-transcript"),
        pytest.param({"session_id": _SID}, _launch_target(transcript=255), 1, id="probe-failed"),
    ],
)
def test_resume_only_refuses_without_resumable_state_and_preserves_integration_state(
    state: dict[str, object],
    target: RecordingVMAccess,
    expected_probe_count: int,
) -> None:
    before = state.copy()
    with pytest.raises(StateError):
        _harness_integration(state=state).start(_op_ctx(target), intent=HarnessLaunchIntent.RESUME_ONLY)
    assert state == before
    assert len(target.requests()) == expected_probe_count


def test_resume_only_refuses_a_missing_target_without_state_mutation() -> None:
    state: dict[str, object] = {"session_id": _SID}
    with pytest.raises(StateError):
        _harness_integration(state=state).start(RunContext(), intent=HarnessLaunchIntent.RESUME_ONLY)
    assert state == {"session_id": _SID}


def test_launch_intents_report_distinct_decisions() -> None:
    target = _launch_target(transcript=1)
    missing = _harness_integration().start(_op_ctx(target))
    created = _harness_integration().start(_op_ctx(target), intent=HarnessLaunchIntent.CREATE)
    forced = _harness_integration().start(_op_ctx(target), intent=HarnessLaunchIntent.FORCE_NEW)

    assert None not in {missing.note, created.note, forced.note}
    assert len({missing.note, created.note, forced.note}) == 3


def test_repeated_start_uses_the_same_state_based_decision() -> None:
    target = _launch_target(transcript=0)
    harness_integration = _harness_integration()
    assert harness_integration.start(_op_ctx(target)) == harness_integration.start(_op_ctx(target))


def test_probe_failure_preserves_stored_conversation() -> None:
    state: dict[str, object] = {"session_id": _SID}
    with pytest.raises(StateError):
        _harness_integration(state=state).start(_op_ctx(_launch_target(transcript=6)))
    assert state == {"session_id": _SID}


@requires_posix_shell
def test_an_unreadable_projects_dir_raises_rather_than_launching_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads an unreadable directory")
    config_dir = tmp_path / "claude-config"
    unreadable = config_dir / "projects" / "unreadable"
    unreadable.mkdir(parents=True)
    home = tmp_path / "home"
    home.mkdir()
    (home / ".profile").write_text(f'export CLAUDE_CONFIG_DIR="{config_dir}"\n')
    access = local_vm_access(monkeypatch, home=home, shell=account_shell(tmp_path))
    unreadable.chmod(0)
    try:
        with pytest.raises(StateError):
            _harness_integration().start(_op_ctx(access))
    finally:
        unreadable.chmod(0o755)


def test_probe_that_could_not_execute_raises_rather_than_guessing() -> None:
    """A non-{0,1} exit (from a startup file that exits before the probe's
    own command, say) means the probe gave no answer. Guessing "fresh" would launch ``--session-id`` over a
    reserved id and the pane would fail; the op raises a typed error naming
    the target instead."""
    target = _launch_target(transcript=255)
    with pytest.raises(StateError) as exc:
        _harness_integration().start(_op_ctx(target))
    assert "exit 255" in str(exc.value)
    assert exc.value.entity_name == "s1"
    with pytest.raises(StateError) as find_failed:
        _harness_integration().start(_op_ctx(_launch_target(transcript=6)))
    assert find_failed.value.hint != exc.value.hint  # a failed find and the shell around it are told apart


def test_probe_that_may_not_have_run_raises_its_execution_error() -> None:
    access = RecordingVMAccess([], Admin())
    access.respond(conversation_request(_SID), Result(Unknown(UnknownReason.CONNECTION)))
    with pytest.raises(ExecutionIncomplete):
        _harness_integration().start(_op_ctx(access))


@requires_posix_shell
def test_probe_executes_against_the_projects_dir_login_startup_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = tmp_path / "claude-config"
    home = tmp_path / "home"
    home.mkdir()
    # CLAUDE_CONFIG_DIR comes from the account's login startup, as the pane's does.
    (home / ".profile").write_text(f'export CLAUDE_CONFIG_DIR="{config_dir}"\n')
    access = local_vm_access(monkeypatch, home=home, shell=account_shell(tmp_path))

    assert "--session-id" in _claude_argv(_harness_integration().start(_op_ctx(access)))
    transcript = config_dir / "projects" / "-srv-ws1" / f"{_SID}.jsonl"
    transcript.parent.mkdir(parents=True)
    (transcript.parent / "0a18a04b-d083-4dc8-961a-07f2151c9b35.jsonl").write_text(
        "{}\n"
    )  # another session's transcript
    assert "--session-id" in _claude_argv(_harness_integration().start(_op_ctx(access)))
    transcript.write_text("{}\n")
    assert "--resume" in _claude_argv(_harness_integration().start(_op_ctx(access)))


# -- the stored session id ---------------------------------------------------


def test_first_start_mints_and_records_the_session_id() -> None:
    state: dict[str, object] = {}
    harness_integration = _harness_integration(state=state)
    target = _launch_target()
    # Empty state means no id yet: the op mints one and then probes for its transcript.
    target.answer = lambda call: (
        Result(Completed(1), b"AGW_CLAUDE_TRANSCRIPT=0\n") if isinstance(call.request, Script) else None
    )
    command = harness_integration.start(_op_ctx(target)).command

    minted = state["session_id"]
    assert isinstance(minted, str) and len(minted) == 36  # a uuid
    assert harness_integration.state == {"session_id": minted}  # persisted via the property
    assert minted in command
    assert target.requests() == [conversation_request(minted)]  # the probe asked about the minted id


def test_resume_reads_the_stored_id_back_verbatim() -> None:
    """The round-trip the manager relies on: an id minted on create (in
    the state blob) is used verbatim on a later restart, never re-minted."""
    target = _launch_target(transcript=0)
    harness_integration = _harness_integration(state={"session_id": _SID})
    command = harness_integration.start(_op_ctx(target)).command
    assert f"--resume {_SID}" in command
    assert harness_integration.state == {"session_id": _SID}  # unchanged


# -- the legacy state hoist (compatibility, pre-namespacing) -----------------
# Compatibility (pre-namespacing harness_state): DELETE this section on the
# next major release, together with the hoist itself.


def test_hoist_moves_a_legacy_top_level_id_into_the_namespace() -> None:
    """A pre-namespacing blob stores ``session_id`` at the top level; the
    hoist adopts it into the ``claude-code`` namespace and removes the
    flat key, so the session keeps its id (and its resumable history)."""
    blob: dict[str, object] = {"session_id": _SID}
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    assert blob == {"claude-code": {"session_id": _SID}}


def test_hoist_is_idempotent() -> None:
    blob: dict[str, object] = {"session_id": _SID}
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    assert blob == {"claude-code": {"session_id": _SID}}


def test_hoist_never_clobbers_an_already_namespaced_id() -> None:
    """A VALID namespaced id is the one recent ops used (forward-only
    history), so it wins; the legacy top-level key is dropped either
    way."""
    blob: dict[str, object] = {
        "session_id": "00000000-0000-4000-8000-000000000000",
        "claude-code": {"session_id": _SID},
    }
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    assert blob == {"claude-code": {"session_id": _SID}}


def test_hoist_replaces_a_non_string_namespaced_id_with_the_legacy_one() -> None:
    """Hand-edited garbage in the namespaced slot does not get to discard
    a real legacy id: only a non-empty string namespaced value wins."""
    blob: dict[str, object] = {"session_id": _SID, "claude-code": {"session_id": 7}}
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    assert blob == {"claude-code": {"session_id": _SID}}


def test_hoist_sweeps_an_empty_flat_id_without_adopting_it() -> None:
    """An empty flat string is garbage this harness integration never wrote: it is
    swept off the top level but not adopted into the namespace."""
    blob: dict[str, object] = {"session_id": ""}
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    assert blob == {}


def test_hoist_leaves_a_non_string_top_level_value_alone() -> None:
    """A non-string top-level ``session_id`` is not this harness integration's legacy
    shape; the hoist does not guess at it."""
    blob: dict[str, object] = {"session_id": 7}
    ClaudeCodeIntegration.hoist_legacy_state(blob)
    assert blob == {"session_id": 7}


def test_base_hoist_is_a_no_op() -> None:
    """The base hook exists so the platform seam stays integration-agnostic;
    an integration that never wrote unnamespaced state leaves the blob as-is."""
    from agentworks.capabilities.harness_integration import ShellIntegration

    blob: dict[str, object] = {"session_id": _SID}
    ShellIntegration.hoist_legacy_state(blob)
    assert blob == {"session_id": _SID}


# -- the managed flags and extra_args ----------------------------------------


def test_permission_mode_model_and_reasoning_effort_map_to_their_flags() -> None:
    target = _launch_target(transcript=1)
    command = (
        _harness_integration({"permission_mode": "acceptEdits", "model": "sonnet", "reasoning_effort": "future-effort"})
        .start(_op_ctx(target))
        .command
    )
    assert "--permission-mode acceptEdits" in command
    assert "--model sonnet" in command
    assert "--effort future-effort" in command


def _claude_argv(command: str | HarnessStart) -> list[str]:
    if isinstance(command, HarnessStart):
        command = command.command
    outer = shlex.split(command)
    assert outer[:2] == ["sh", "-c"]
    inner = shlex.split(outer[2])
    claude = inner.index("claude")
    return inner[claude + 1 :]


def test_session_preferences_default_off() -> None:
    target = _launch_target(transcript=1)
    argv = _claude_argv(_harness_integration().start(_op_ctx(target)))
    assert "--effort" not in argv
    assert "--remote-control" not in argv
    assert "--settings" not in argv


def test_remote_control_uses_the_session_name_as_its_title() -> None:
    target = _launch_target(transcript=1)
    argv = _claude_argv(
        _harness_integration({"remote_control": True}, session_name="my-session").start(_op_ctx(target))
    )
    index = argv.index("--remote-control")
    assert argv[index + 1] == "my-session"


def test_fresh_workload_uses_native_controls_and_separates_the_prompt() -> None:
    target = _launch_target(transcript=1)
    goal = "Finish safely; printf 'done'"
    initial = "Begin with the failing test"
    argv = _claude_argv(
        _harness_integration(
            {
                "goal": goal,
                "initial_prompt": initial,
                "agent": "reviewer",
                "append_system_prompt": "Keep the diff focused",
                "extra_args": ["--future-flag"],
            }
        ).start(_op_ctx(target))
    )

    assert argv[argv.index("--agent") + 1] == "reviewer"
    assert argv[argv.index("--append-system-prompt") + 1] == "Keep the diff focused"
    prompt = next(token for token in argv if token.startswith("/goal "))
    assert prompt.index(goal) < prompt.index(initial)
    assert argv[argv.index("--") - 1] == "--future-flag"
    assert argv[-1] == prompt


@pytest.mark.parametrize("initial_prompt", ["doctor", "--version"])
def test_fresh_initial_prompt_cannot_be_parsed_as_a_command_or_option(initial_prompt: str) -> None:
    target = _launch_target(transcript=1)
    argv = _claude_argv(
        _harness_integration({"initial_prompt": initial_prompt, "extra_args": ["--model", "opus"]}).start(
            _op_ctx(target)
        )
    )

    assert argv[-2:] == ["--", f"\n{initial_prompt}"]
    assert argv.index("opus") < argv.index("--")


def test_resume_reapplies_process_controls_but_not_fresh_conversation_content() -> None:
    target = _launch_target(transcript=0)
    argv = _claude_argv(
        _harness_integration(
            {
                "goal": "Fresh goal",
                "initial_prompt": "Fresh prompt",
                "agent": "reviewer",
                "append_system_prompt": "Fresh instructions",
            }
        ).start(_op_ctx(target))
    )
    assert argv[argv.index("--agent") + 1] == "reviewer"
    assert argv[argv.index("--append-system-prompt") + 1] == "Fresh instructions"
    assert all("Fresh goal" not in token and "Fresh prompt" not in token for token in argv)


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        pytest.param({"vim_mode": True}, {"editorMode": "vim"}, id="vim-only"),
        pytest.param(
            {"terminal_bell": True},
            {"preferredNotifChannel": "terminal_bell"},
            id="bell-only",
        ),
        pytest.param(
            {"vim_mode": True, "terminal_bell": True},
            {"editorMode": "vim", "preferredNotifChannel": "terminal_bell"},
            id="combined",
        ),
    ],
)
def test_vim_mode_and_terminal_bell_share_session_local_settings(
    config: dict[str, object], expected: dict[str, str]
) -> None:
    target = _launch_target(transcript=1)
    argv = _claude_argv(_harness_integration(config).start(_op_ctx(target)))
    index = argv.index("--settings")
    assert json.loads(argv[index + 1]) == expected
    assert argv.count("--settings") == 1


def test_extra_args_appended_verbatim_last_and_quoted() -> None:
    target = _launch_target(transcript=1)
    command = (
        _harness_integration(
            {"model": "opus", "reasoning_effort": "high", "vim_mode": True, "extra_args": ["--foo", "bar baz"]}
        )
        .start(_op_ctx(target))
        .command
    )
    # One argv token stays one token: "bar baz" is quoted, not re-split.
    assert shlex.quote("bar baz") in command
    # Appended last: after the managed flag and settings override.
    assert command.index("--model") < command.index("--foo")
    assert command.index("--effort") < command.index("--foo")
    assert command.index("--settings") < command.index("--foo")


def test_raw_settings_in_extra_args_follow_generated_settings() -> None:
    target = _launch_target(transcript=1)
    raw_settings = '{"editorMode":"normal"}'
    argv = _claude_argv(
        _harness_integration(
            {
                "vim_mode": True,
                "extra_args": ["--settings", raw_settings],
            }
        ).start(_op_ctx(target))
    )
    settings_indexes = [index for index, token in enumerate(argv) if token == "--settings"]
    assert len(settings_indexes) == 2
    assert json.loads(argv[settings_indexes[0] + 1]) == {"editorMode": "vim"}
    assert argv[settings_indexes[1] + 1] == raw_settings


def test_extra_args_with_shell_metacharacters_cannot_inject() -> None:
    """``extra_args`` is operator-supplied and NOT name-validated (unlike
    ``session_name``), so an adversarial value with quotes/metacharacters
    must be ``shlex.quote``d into one inert argv token, never shell-active."""
    payload = "a'; touch /tmp/pwned #"
    target = _launch_target(transcript=1)
    command = _harness_integration({"extra_args": ["--append-system-prompt", payload]}).start(_op_ctx(target)).command

    # The command is `sh -c '<inner>'`; the payload is nested-quoted (once
    # into the argv, once into the sh -c wrapper). Peeling both quoting
    # layers back with shlex must yield the payload as exactly ONE inert
    # token, never a `touch` command the outer shell would run.
    outer = shlex.split(command)
    assert outer[:2] == ["sh", "-c"]
    inner_tokens = shlex.split(outer[2])
    assert payload in inner_tokens
    assert "touch" not in inner_tokens  # not a standalone command word


def test_name_is_set_on_both_branches_as_the_display_label() -> None:
    present = _launch_target(transcript=0)
    absent = _launch_target(transcript=1)
    assert "--name s1" in _harness_integration().start(_op_ctx(present)).command
    assert "--name s1" in _harness_integration().start(_op_ctx(absent)).command


# -- the returned pane string shape ------------------------------------------


def test_returned_string_is_a_single_sh_c_that_echoes_then_execs() -> None:
    """A single ``sh -c`` (so it survives the pane's ``exec`` wrapping),
    echoing the visible decision before exec-ing claude."""
    target = _launch_target(transcript=1)
    command = _harness_integration().start(_op_ctx(target)).command
    assert command.startswith("sh -c ")
    assert "echo " in command
    assert "exec claude" in command


# -- readiness probes claude -------------------------------------------------


def test_readiness_probes_claude() -> None:
    harness_integration = _harness_integration()
    access = command_check_access()
    harness_integration.preflight(RunContext(operation_scope=_session_scope(), admin_access=access))
    assert [presence_check(request) for request in access.requests()] == ["claude"]


def test_readiness_missing_claude_is_a_typed_error() -> None:
    harness_integration = _harness_integration()
    ctx = RunContext(operation_scope=_session_scope(), admin_access=command_check_access(missing=("claude",)))
    with pytest.raises(StateError, match="'claude-code' harness integration.*requires 'claude'"):
        harness_integration.preflight(ctx)


_NEXT_SID = "af0980f9-1111-4222-8333-444444444444"


def _stub_observation(
    monkeypatch: pytest.MonkeyPatch,
    *,
    present: bool = True,
    candidates: tuple[str, ...] = (),
    parked: tuple[str, ...] = (),
    background: bool = False,
) -> list[tuple[str, bool]]:
    from agentworks.plugins.claude.conversation_probe import ConversationProbe

    calls: list[tuple[str, bool]] = []

    def probe(target: object, sid: str, *, detect: bool = True, **kwargs: object) -> ConversationProbe:
        calls.append((sid, detect))
        return ConversationProbe(
            transcript_exists=present, candidates=candidates, background_exists=background, parked_job_ids=parked
        )

    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.probe_conversation", probe)
    return calls


@pytest.mark.parametrize("intent", [HarnessLaunchIntent.RESUME_OR_NEW, HarnessLaunchIntent.RESUME_ONLY])
def test_detachment_refuses_without_changing_pin(monkeypatch: pytest.MonkeyPatch, intent: HarnessLaunchIntent) -> None:
    _stub_observation(monkeypatch, candidates=(_NEXT_SID,))
    state: dict[str, object] = {"session_id": _SID}
    with pytest.raises(StateError) as error:
        _harness_integration(state=state).start(_op_ctx(_launch_target()), intent=intent)
    assert error.value.entity_name == "s1"
    assert _SID in str(error.value) and _NEXT_SID in str(error.value)
    assert _NEXT_SID in (error.value.hint or "")
    assert state == {"session_id": _SID}


@pytest.mark.parametrize(
    "intent", [HarnessLaunchIntent.CREATE, HarnessLaunchIntent.RESUME_OR_NEW, HarnessLaunchIntent.RESUME_ONLY]
)
@pytest.mark.parametrize("present,background", [(True, False), (False, True)])
def test_forced_adoption_is_exact_and_persists(
    monkeypatch: pytest.MonkeyPatch, intent: HarnessLaunchIntent, present: bool, background: bool
) -> None:
    calls = _stub_observation(monkeypatch, present=present, background=background)
    state: dict[str, object] = {}
    result = _harness_integration({"force_uuid": _NEXT_SID.upper(), "initial_prompt": "fresh only"}, state=state).start(
        _op_ctx(_launch_target()), intent=intent
    )
    assert _claude_argv(result)[:2] == ["--resume", _NEXT_SID]
    assert "fresh only" not in _claude_argv(result)
    assert state == {"session_id": _NEXT_SID}
    assert calls == [(_NEXT_SID, False)]


@pytest.mark.parametrize("intent", list(HarnessLaunchIntent))
def test_failed_force_preserves_old_state(monkeypatch: pytest.MonkeyPatch, intent: HarnessLaunchIntent) -> None:
    _stub_observation(monkeypatch, present=False)
    state: dict[str, object] = {"session_id": _SID}
    with pytest.raises(StateError):
        _harness_integration({"force_uuid": _NEXT_SID}, state=state).start(_op_ctx(_launch_target()), intent=intent)
    assert state == {"session_id": _SID}


def test_direct_force_new_conflict_refuses_before_probe_or_artifacts(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub_observation(monkeypatch, present=True)
    state: dict[str, object] = {"session_id": _SID}
    monkeypatch.setattr(
        "agentworks.plugins.claude.harness_integration.prepare_session_delivery",
        lambda *args, **kwargs: pytest.fail("prepared artifacts"),
    )
    with pytest.raises(StateError):
        _harness_integration({"force_uuid": _NEXT_SID}, state=state).start(
            _op_ctx(_launch_target()), intent=HarnessLaunchIntent.FORCE_NEW
        )
    assert calls == []
    assert state == {"session_id": _SID}


def test_force_without_launch_target_fails_without_minting() -> None:
    state: dict[str, object] = {}
    with pytest.raises(StateError):
        _harness_integration({"force_uuid": _NEXT_SID}, state=state).start(RunContext())
    assert state == {}


@pytest.mark.parametrize("previously_started", [True, False])
def test_missing_transcript_warns_only_after_prior_start(
    monkeypatch: pytest.MonkeyPatch, previously_started: bool
) -> None:
    _stub_observation(monkeypatch, present=False)
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.output.warn", warnings.append)
    result = _harness_integration(last_started_at="2026-11-01T00:00:00Z" if previously_started else None).start(
        _op_ctx(_launch_target())
    )
    assert _claude_argv(result)[:2] == ["--session-id", _SID]
    assert len(warnings) == int(previously_started)


def test_unresolved_parked_job_warns_and_preserves_launch_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_observation(monkeypatch, present=True, parked=("af0980f9",))
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.output.warn", warnings.append)
    result = _harness_integration().start(_op_ctx(_launch_target()))
    assert _claude_argv(result)[:2] == ["--resume", _SID]
    assert len(warnings) == 1


def test_force_warns_on_every_use(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_observation(monkeypatch)
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.output.warn", warnings.append)
    harness = _harness_integration({"force_uuid": _NEXT_SID})
    harness.start(_op_ctx(_launch_target()))
    harness.start(_op_ctx(_launch_target()))
    assert len(warnings) == 2


def test_forced_background_without_transcript_emits_only_force_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub_observation(monkeypatch, present=False, background=True)
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.output.warn", warnings.append)
    result = _harness_integration({"force_uuid": _NEXT_SID}, last_started_at="2026-11-01T00:00:00Z").start(
        _op_ctx(_launch_target())
    )
    assert _claude_argv(result)[:2] == ["--resume", _NEXT_SID]
    assert calls == [(_NEXT_SID, False)]
    assert len(warnings) == 1


@pytest.mark.parametrize("value", ["", "af0980f9", "../a", "not-a-uuid", 42])
def test_force_uuid_rejects_invalid_address(value: object) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ClaudeCodeConfig.model_validate({"force_uuid": value})


def test_force_uuid_rejected_by_template_declaration() -> None:
    with pytest.raises(ConfigError):
        _validate({"force_uuid": _NEXT_SID})


def test_force_uuid_allowed_by_instance_declaration() -> None:
    validate_capability_config(
        kind="harness-integration",
        name="claude-code",
        config={"force_uuid": _NEXT_SID},
        facet="session",
        owner=RefOwner(kind="session", name="s1"),
    )


def test_detection_runs_before_artifact_preparation(monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.artifacts.native.common import NativeSessionArtifacts
    from agentworks.plugins.claude.conversation_probe import ConversationProbe

    events: list[str] = []

    def detect(*args: object, **kwargs: object) -> ConversationProbe:
        events.append("detect")
        return ConversationProbe(True)

    def prepare(*args: object, **kwargs: object) -> tuple[NativeSessionArtifacts, None]:
        events.append("artifacts")
        return NativeSessionArtifacts(), None

    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.probe_conversation", detect)
    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.prepare_session_delivery", prepare)
    _harness_integration().start(_op_ctx(_launch_target()))
    assert events == ["detect", "artifacts"]


def test_command_validation_failure_does_not_adopt_forced_conversation(monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks.artifacts.native.common import NativeSessionArtifacts

    _stub_observation(monkeypatch)
    monkeypatch.setattr(
        "agentworks.plugins.claude.harness_integration.prepare_session_delivery",
        lambda *args, **kwargs: (NativeSessionArtifacts(argv=("--plugin-dir", "/fixture")), None),
    )

    def refuse(command: str) -> None:
        raise StateError("fixture command rejected")

    monkeypatch.setattr("agentworks.plugins.claude.harness_integration.validate_native_command", refuse)
    state: dict[str, object] = {"session_id": _SID}
    with pytest.raises(StateError):
        _harness_integration({"force_uuid": _NEXT_SID}, state=state).start(_op_ctx(_launch_target()))
    assert state == {"session_id": _SID}
