"""R3 at load: where each scope's ``files`` keys may point.

The rules are string-only, so they run in the Windows job too, a backslash
key included. Each setup-written list is exercised by one tree and one file
spelled here rather than read back from the list, so dropping a path from a
list fails a test.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest
from pydantic import ValidationError

from agentworks.agents.template import AgentTemplate
from agentworks.artifacts.session_paths import session_package_prefix
from agentworks.vms.admin import AdminConfig
from agentworks.vms.template import VMTemplate
from agentworks.workspaces.template import WorkspaceTemplate

if TYPE_CHECKING:
    from agentworks.declared_resource import DeclaredResource

pytestmark = pytest.mark.windows

TEXT = {"text": "x"}
SECRET = {"secret": "token"}


def _accepts(model: type[DeclaredResource], key: str, content: dict[str, str] = TEXT) -> bool:
    try:
        model.model_validate({"name": "dev", "files": {key: content}})
    except ValidationError:
        return False
    return True


def _cases(accepted: list[str], refused: list[str]) -> list[Any]:
    return [pytest.param(key, True, id=f"accepts {key!r}") for key in accepted] + [
        pytest.param(key, False, id=f"refuses {key!r}") for key in refused
    ]


FORM_REFUSED_RELATIVE = ["a//b", "a/", "./a", "a/./b", "a/../b", "..", "", "a\\b", "a\nb"]


@pytest.mark.parametrize(
    ("key", "accepted"),
    _cases(
        accepted=["/etc/team.conf", "/opt/team/tool.conf", "/etc/skel/.vimrc", "/usr/local/etc/a b.conf"],
        refused=[
            "etc/team.conf",
            "/",
            "//etc/a",
            "/etc/a/",
            "/etc/./a",
            "/etc/../a",
            "/etc\\a",
            "/etc/\ta",
            # The homes belong to the account scopes.
            "/home",
            "/home/ada/.bashrc",
            "/root/.bashrc",
            # A tree Agentworks keeps, inside it and holding it.
            "/var/lib/agentworks",
            "/var/lib/agentworks/detached/x",
            "/var/lib",
            "/opt/agentworks/workspaces/team/a",
            "/run/agentworks/x",
            # Files setup writes, and a file holding one.
            "/etc/skel/.bashrc",
            "/etc/fstab",
            "/etc/apt/sources.list.d/mise.list",
            "/etc/sudoers.d/50-agentworks-env-keep",
            "/etc/cloud/cloud.cfg.d",
            # The account and group databases the shadow tools rewrite.
            "/etc/passwd",
            "/etc/group",
            "/etc/shadow",
            "/etc/gshadow",
            "/etc/subuid",
            "/etc/subgid",
            # The file program's lock.
            "/run/lock/agentworks-files.lock",
        ],
    ),
)
def test_vm_keys(key: str, accepted: bool) -> None:
    assert _accepts(VMTemplate, key) is accepted


@pytest.mark.parametrize("model", [AdminConfig, AgentTemplate], ids=["admin-template", "agent-template"])
@pytest.mark.parametrize(
    ("key", "accepted"),
    _cases(
        accepted=[".kube/config", ".config/tool/settings.json", "bin/tool", ".config/mise/conf.d/team.toml", "notes~"],
        refused=[
            *FORM_REFUSED_RELATIVE,
            "/home/ada/.x",
            "~/.kube/config",
            "~ada/.x",
            # What Agentworks keeps: a tree, inside it and holding it.
            ".agentworks",
            ".agentworks/git-credentials/x",
            ".agentworks-artifacts/session/a",
            ".ssh/config",
            # Files setup writes, and a directory holding one.
            ".bashrc",
            ".profile",
            ".bash_login",
            ".gitconfig",
            ".config/mise/config.toml",
            ".config/mise",
            ".config",
            ".git-credentials",
            ".agentworks-git-cred-warn.sh",
        ],
    ),
)
def test_account_keys(model: type[DeclaredResource], key: str, accepted: bool) -> None:
    assert _accepts(model, key) is accepted


@pytest.mark.parametrize(
    ("key", "accepted"),
    _cases(
        accepted=[".envrc", "config/local.json", ".git/hooks/pre-commit", ".git/info/attributes", ".gitconfig"],
        refused=[*FORM_REFUSED_RELATIVE, "/srv/x", ".git/config", ".git/info/exclude", ".git/info", ".git"],
    ),
)
def test_workspace_keys(key: str, accepted: bool) -> None:
    assert _accepts(WorkspaceTemplate, key) is accepted


@pytest.mark.parametrize(
    ("model", "prefix"),
    [(VMTemplate, "/etc/"), (AgentTemplate, ""), (WorkspaceTemplate, "")],
    ids=["vm-template", "agent-template", "workspace-template"],
)
def test_keys_are_held_to_linuxs_component_and_path_lengths_in_utf8_bytes(
    model: type[DeclaredResource], prefix: str
) -> None:
    assert _accepts(model, prefix + "x" * 255)
    assert not _accepts(model, prefix + "x" * 256)
    assert _accepts(model, prefix + "\u00e9" * 127)
    assert not _accepts(model, prefix + "\u00e9" * 128)
    assert _accepts(model, _sized(prefix, 4095))
    assert not _accepts(model, _sized(prefix, 4096))


def _sized(prefix: str, size: int) -> str:
    """A key of ``size`` bytes beginning ``prefix``, in components of 99 bytes and a last shorter one."""
    body = size - len(prefix)
    return prefix + ("a" * 99 + "/") * (body // 100) + "b" * (body % 100)


@pytest.mark.parametrize("source", ["/etc/skel", "/usr/etc/skel"])
def test_a_vm_secret_at_or_beneath_a_skeleton_source_is_refused(source: str) -> None:
    assert not _accepts(VMTemplate, source, SECRET)
    assert not _accepts(VMTemplate, f"{source}/.netrc", SECRET)
    assert not _accepts(VMTemplate, f"{source}/.config/tool/token", SECRET)
    assert _accepts(VMTemplate, f"{source}/.netrc", TEXT)


def test_a_vm_secret_beside_a_skeleton_source_is_allowed() -> None:
    assert _accepts(VMTemplate, "/etc/skeleton/.netrc", SECRET)
    assert _accepts(VMTemplate, "/etc/team/token", SECRET)


SESSION = "3f2b9a52-6a0e-4c4e-9d0f-2f7b6f1c9a11"
PREFIX = session_package_prefix(SESSION)
RUN_PREFIX = session_package_prefix(SESSION, "run-7")


@pytest.mark.parametrize("model", [AdminConfig, AgentTemplate], ids=["admin-template", "agent-template"])
@pytest.mark.parametrize(
    ("key", "accepted"),
    _cases(
        accepted=[
            ".claude/skills/review/SKILL.md",
            ".claude/skills/agw-s-review/SKILL.md",
            f".claude/skills/{PREFIX[:-2]}-x/SKILL.md",
            f".claude/skills/{PREFIX.upper()}x/SKILL.md",
            f".claude/skills/{PREFIX[:-1]}/SKILL.md",
        ],
        refused=[
            f".claude/skills/{PREFIX}0123456789/SKILL.md",
            f".claude/skills/{RUN_PREFIX}0123456789/SKILL.md",
            f".grok/skills/{PREFIX}entry/SKILL.md",
            f"{PREFIX}x",
        ],
    ),
)
def test_account_keys_in_the_session_package_namespace(model: type[DeclaredResource], key: str, accepted: bool) -> None:
    """A run id or none, and the Grok entry name, are all session packages; a near miss is not."""
    assert _accepts(model, key) is accepted
