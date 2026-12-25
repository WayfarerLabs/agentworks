"""Tests for compose_env: scope env + identity + pre-resolved values."""

from __future__ import annotations

import pytest

from agentworks.env import EnvEntry, ResourceContext, SecretEnvEntry, compose_env
from agentworks.env.merge import EmittedEnv, EmittedScope
from agentworks.errors import StateConflictError, ValidationError


def _ctx(**overrides: object) -> ResourceContext:
    base: dict[str, object] = {
        "vm_name": "vm-1",
        "platform": "lima",
        "site": "lima-local",
        "user": "agentworks",
    }
    base.update(overrides)
    return ResourceContext(**base)  # type: ignore[arg-type]


def test_compose_env_returns_only_per_context_identity_for_empty_env() -> None:
    """No env scopes set: result is just the per-context identity subset.
    VM-stable (VM/VM_HOST/PLATFORM) and per-user (USER) are NOT in the inline
    prelude (they live in Phase 4 profile fragments)."""
    out = compose_env(
        values={},
        ctx=_ctx(session_name="s1", session_kind="admin"),
        vm={},
        emitted=EmittedEnv(),
    )
    assert out == {"AGENTWORKS_SESSION": "s1", "AGENTWORKS_SESSION_KIND": "admin"}


def test_compose_env_merges_scopes_with_identity_winning() -> None:
    """Identity vars override user env on collision: an operator who sets
    AGENTWORKS_SESSION_KIND in admin.env gets a warning at load time and
    no runtime effect (FRD R1)."""
    out = compose_env(
        values={},
        ctx=_ctx(session_name="s1", session_kind="admin"),
        vm={"EDITOR": EnvEntry({"value": "nvim"})},
        admin={"AGENTWORKS_SESSION_KIND": EnvEntry({"value": "bogus"})},
        emitted=EmittedEnv(),
    )
    assert out["EDITOR"] == "nvim"
    assert out["AGENTWORKS_SESSION_KIND"] == "admin"  # identity wins


def test_compose_env_precedence_session_over_agent_over_vm() -> None:
    out = compose_env(
        values={},
        ctx=_ctx(),
        vm={"K": EnvEntry({"value": "from-vm"})},
        agent={"K": EnvEntry({"value": "from-agent"})},
        session={"K": EnvEntry({"value": "from-session"})},
        emitted=EmittedEnv(),
    )
    assert out["K"] == "from-session"


def test_compose_env_renders_secrets_from_values() -> None:
    """Secret references render from the command's pre-resolved values
    dict -- the output of its one resolve_for_command call."""
    out = compose_env(
        values={"shared": "resolved-value"},
        ctx=_ctx(),
        vm={"API_KEY": EnvEntry({"secret": "shared"})},
        emitted=EmittedEnv(),
    )
    assert out["API_KEY"] == "resolved-value"


@pytest.mark.parametrize("value", ["line-one\nline-two\n", "line-one\r\nline-two\r\n"])
def test_compose_env_keeps_a_secret_with_line_breaks_whole(value: str) -> None:
    out = compose_env(
        values={"shared": value}, ctx=_ctx(), vm={"API_KEY": EnvEntry({"secret": "shared"})}, emitted=EmittedEnv()
    )

    assert out["API_KEY"] == value


def test_compose_env_raises_loudly_on_uncovered_secret() -> None:
    """A secret reference absent from values means the eager-resolve
    target and this compose site drifted apart -- a bug in the calling
    command, surfaced loudly rather than resolved on the fly."""
    with pytest.raises(RuntimeError, match="drift"):
        compose_env(
            values={},
            ctx=_ctx(),
            vm={"API_KEY": EnvEntry({"secret": "uncovered"})},
            emitted=EmittedEnv(),
        )


def test_compose_env_omits_vm_stable_vars() -> None:
    """The inline prelude does NOT include AGENTWORKS_VM / VM_HOST / PLATFORM.
    Those land in Phase 4 profile fragments on the VM."""
    out = compose_env(
        values={},
        ctx=_ctx(),
        vm={},
        emitted=EmittedEnv(),
    )
    for excluded in ("AGENTWORKS_VM", "AGENTWORKS_VM_HOST", "AGENTWORKS_PLATFORM"):
        assert excluded not in out, f"{excluded} should not appear in inline prelude"


def test_template_paths_use_the_consuming_user_after_scope_merging() -> None:
    source = {"CONFIG": EnvEntry("${agw:user_home_dir}/.config/tool")}
    for user, agent_name in (("operator", None), ("agt-review", "review")):
        out = compose_env(values={}, ctx=_ctx(user=user, agent_name=agent_name), vm=source, emitted=EmittedEnv())
        assert out["CONFIG"] == f"/home/{user}/.config/tool"
    assert source["CONFIG"].value == "${agw:user_home_dir}/.config/tool"


def test_overridden_plaintext_is_not_interpolated() -> None:
    assert (
        compose_env(
            values={},
            ctx=_ctx(),
            vm={"CONFIG": EnvEntry("${agw:session_name}")},
            admin={"CONFIG": EnvEntry("${agw:user_home_dir}")},
            emitted=EmittedEnv(),
        )["CONFIG"]
        == "/home/agentworks"
    )


def test_secrets_bypass_substitution_and_escaping() -> None:
    for secret_value in ("${agw:user_home_dir}", "$${agw:unknown}", "${agw:unterminated"):
        out = compose_env(
            values={"credential": secret_value},
            ctx=_ctx(),
            vm={"TOKEN": EnvEntry({"secret": "credential"})},
            emitted=EmittedEnv(),
        )
        assert out["TOKEN"] == secret_value


@pytest.mark.parametrize("value", ["/srv/line\nbreak", "/srv/carriage\rreturn"])
@pytest.mark.parametrize("scope", ["vm", "session"])
def test_rendered_plaintext_keeps_its_line_breaks(value: str, scope: str) -> None:
    source = {"CONFIG": EnvEntry("${agw:workspace_dir}")}
    out = compose_env(
        values={},
        ctx=_ctx(workspace_dir=value),
        vm=source if scope == "vm" else {},
        session=source if scope == "session" else None,
        emitted=EmittedEnv(),
    )
    assert out["CONFIG"] == value


@pytest.mark.parametrize("scope", ["vm", "session"])
def test_rendered_plaintext_with_a_nul_is_refused(scope: str) -> None:
    value = "/srv/nul\0value"
    source = {"CONFIG": EnvEntry("${agw:workspace_dir}")}
    with pytest.raises(ValidationError) as caught:
        compose_env(
            values={},
            ctx=_ctx(workspace_dir=value),
            vm=source if scope == "vm" else {},
            session=source if scope == "session" else None,
            emitted=EmittedEnv(),
        )
    assert caught.value.entity_name == "env.CONFIG"
    assert value not in repr((caught.value.args, vars(caught.value)))


@pytest.mark.parametrize(
    "entry",
    [EnvEntry("${agw:agent_name}"), EnvEntry("${agw:unknown}"), EnvEntry({"secret": "ignored"})],
)
def test_managed_identity_discards_authored_entries_before_render_or_secret_use(entry: EnvEntry) -> None:
    out = compose_env(
        values={},
        ctx=_ctx(workspace_name="ws", workspace_dir="/srv/ws", session_name="s", session_kind="admin"),
        vm={
            "AGENTWORKS_WORKSPACE": entry,
            "AGENTWORKS_WORKSPACE_DIR": entry,
            "AGENTWORKS_SESSION": entry,
            "AGENTWORKS_SESSION_KIND": entry,
        },
        emitted=EmittedEnv(),
    )
    assert out == {
        "AGENTWORKS_WORKSPACE": "ws",
        "AGENTWORKS_WORKSPACE_DIR": "/srv/ws",
        "AGENTWORKS_SESSION": "s",
        "AGENTWORKS_SESSION_KIND": "admin",
    }


@pytest.mark.parametrize(
    "key", ["AGENTWORKS_WORKSPACE", "AGENTWORKS_SESSION_KIND", "AGENTWORKS_VM", "AGENTWORKS_CUSTOM"]
)
def test_authored_values_without_applicable_identity_remain_winners(key: str) -> None:
    assert (
        compose_env(values={}, ctx=_ctx(), vm={key: EnvEntry("${agw:user_name}")}, emitted=EmittedEnv())[key]
        == "agentworks"
    )
    with pytest.raises(ValidationError):
        compose_env(values={}, ctx=_ctx(), vm={key: EnvEntry("${agw:agent_name}")}, emitted=EmittedEnv())


@pytest.mark.parametrize("scope", ["vm", "workspace", "admin", "agent", "session"])
def test_legacy_placeholders_apply_only_to_session_scope(scope: str, warnings: list[str]) -> None:
    source = {"LABEL": EnvEntry("{{session_name}}/{{workspace_name}}/${agw:user_name}")}
    out = compose_env(
        values={},
        ctx=_ctx(workspace_name="project", workspace_dir="/srv/project", session_name="work", session_kind="admin"),
        vm=source if scope == "vm" else {},
        workspace=source if scope == "workspace" else None,
        admin=source if scope == "admin" else None,
        agent=source if scope == "agent" else None,
        session=source if scope == "session" else None,
        emitted=EmittedEnv(),
    )

    expected = "work/project/agentworks" if scope == "session" else "{{session_name}}/{{workspace_name}}/agentworks"
    assert out["LABEL"] == expected
    assert source["LABEL"].value == "{{session_name}}/{{workspace_name}}/${agw:user_name}"
    assert len(warnings) == (1 if scope == "session" else 0)


def test_discarded_session_aliases_and_secret_values_do_not_warn(warnings: list[str]) -> None:
    secret = "{{session_name}}/${agw:session_name}/$${agw:unknown}"
    out = compose_env(
        values={"credential": secret},
        ctx=_ctx(session_name="work", session_kind="admin"),
        vm={
            "SECRET": EnvEntry("{{workspace_name}}"),
            "OVERRIDDEN": EnvEntry("{{workspace_name}}"),
            "VM_ONLY": EnvEntry("{{workspace_name}}"),
        },
        session={
            "SECRET": EnvEntry({"secret": "credential"}),
            "OVERRIDDEN": EnvEntry("literal"),
            "AGENTWORKS_SESSION": EnvEntry("{{workspace_name}}"),
        },
        emitted=EmittedEnv(),
    )

    assert out["SECRET"] == secret
    assert out["OVERRIDDEN"] == "literal"
    assert out["VM_ONLY"] == "{{workspace_name}}"
    assert out["AGENTWORKS_SESSION"] == "work"
    assert warnings == []


# ---------------------------------------------------------------------------
# Emitted env
# ---------------------------------------------------------------------------


def test_emitted_env_sits_below_authored_env_of_its_scope_and_above_outer_scopes() -> None:
    out = compose_env(
        values={"token": "resolved"},
        ctx=_ctx(),
        vm={
            "VM_LITERAL": EnvEntry({"value": "authored"}),
            "VM_SECRET": EnvEntry({"secret": "token"}),
            "OUTER": EnvEntry({"value": "authored-vm"}),
        },
        workspace={"WS": EnvEntry({"value": "authored-ws"})},
        agent={"USER": EnvEntry({"value": "authored-agent"})},
        session={"SESSION": EnvEntry({"value": "authored-session"})},
        emitted=EmittedEnv(
            vm={"VM_LITERAL": "emitted", "VM_SECRET": "emitted", "ONLY_VM": "emitted-vm", "LADDER": "vm"},
            workspace={"OUTER": "emitted-ws", "WS": "emitted", "LADDER": "workspace"},
            user={"USER": "emitted", "SESSION": "emitted", "LADDER": "user"},
        ),
    )
    # Same scope: authored wins, literal or secret.
    assert (out["VM_LITERAL"], out["VM_SECRET"], out["WS"], out["USER"]) == (
        "authored",
        "resolved",
        "authored-ws",
        "authored-agent",
    )
    # An inner scope's emission replaces an outer scope's authored entry, and the session's own entry beats all.
    assert out["OUTER"] == "emitted-ws"
    assert out["SESSION"] == "authored-session"
    assert out["ONLY_VM"] == "emitted-vm" and out["LADDER"] == "user"


def test_an_emitted_winner_is_literal_and_its_shadowed_secret_is_not_needed() -> None:
    out = compose_env(
        values={},
        ctx=_ctx(session_name="s1", session_kind="admin"),
        vm={"KEY": EnvEntry({"secret": "never-resolved"}), "BROKEN": EnvEntry({"value": "${agw:session_name"})},
        admin={},
        emitted=EmittedEnv(
            user={"KEY": "${agw:vm_name} {{session_name}}", "BROKEN": "fine", "AGENTWORKS_SESSION": "forged"}
        ),
    )
    assert out["KEY"] == "${agw:vm_name} {{session_name}}"
    assert out["BROKEN"] == "fine"
    assert out["AGENTWORKS_SESSION"] == "s1"


def test_an_emitted_secret_name_takes_the_resolved_value_by_the_same_ladder() -> None:
    named = SecretEnvEntry(secret="handed-on")
    out = compose_env(
        # A resolved value is used as it is, like an authored secret's.
        values={"handed-on": "${agw:vm_name}"},
        ctx=_ctx(),
        vm={"OUTER": EnvEntry("vm")},
        agent={"MINE": EnvEntry("agent")},
        emitted=EmittedEnv(
            vm={"FROM_VM": named, "OUTER": named},
            user={"MINE": named, "OUTER": named},
            owners={"vm": ("vm", "vm-1"), "user": ("agent", "a1")},
        ),
    )
    assert (out["FROM_VM"], out["OUTER"], out["MINE"]) == ("${agw:vm_name}", "${agw:vm_name}", "agent")


@pytest.mark.parametrize(
    ("layer", "owner"), [("vm", ("vm", "vm-1")), ("workspace", ("workspace", "ws")), ("user", ("agent", "a1"))]
)
def test_an_emitted_secret_nobody_resolved_is_a_conflict_that_names_the_emitting_owner(
    layer: EmittedScope, owner: tuple[str, str]
) -> None:
    emitted = EmittedEnv().with_scope(layer, {"TOKEN": SecretEnvEntry(secret="handed-on")}, owner=owner)
    ctx = _ctx(workspace_name="ws", agent_name="a1")
    with pytest.raises(StateConflictError) as refused:
        compose_env(values={}, ctx=ctx, vm={}, workspace={}, agent={}, emitted=emitted)
    assert (refused.value.entity_kind, refused.value.entity_name) == owner
