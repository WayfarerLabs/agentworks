"""The answers to Claude's startup questions, written by the real programs into a scratch home.

``hasCompletedOnboarding`` is undocumented and
``projects[path].hasTrustDialogAccepted`` documented; both are Claude Code's
own keys, which is why they are pinned here.
"""

from __future__ import annotations

import json
import os
import subprocess
from typing import TYPE_CHECKING, Any

import pytest

from agentworks.errors import AgentworksError, ConfigError, StateError
from agentworks.execution.errors import FileConflict, PathRefused
from agentworks.execution.files import Files
from agentworks.plugins.claude.user_file import answer_first_run_prompts
from tests.conftest import requires_posix_shell
from tests.plugins.claude_guest import guest_access

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = requires_posix_shell


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = (tmp_path / "home").resolve()
    path.mkdir()
    return path


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A folder that is a repository's root, so no ``.git`` above the test's directory matters."""
    path = (tmp_path / "work").resolve()
    (path / ".git").mkdir(parents=True)
    return path


def _answer(
    home: Path,
    workspace: Path,
    *,
    onboarding: bool = True,
    trust: bool = True,
    environment: dict[str, str] | None = None,
) -> None:
    answer_first_run_prompts(
        guest_access(home),
        home=str(home),
        environment=environment or {},
        workspace=str(workspace),
        skip_onboarding=onboarding,
        trust_workspace=trust,
    )


def _trusted(path: Path) -> list[str]:
    projects: dict[str, Any] = json.loads(path.read_text())["projects"]
    return [name for name, project in projects.items() if project.get("hasTrustDialogAccepted") is True]


def test_a_missing_file_is_created_private_with_only_the_answers(home: Path, workspace: Path) -> None:
    _answer(home, workspace)

    path = home / ".claude.json"
    assert json.loads(path.read_text()) == {
        "hasCompletedOnboarding": True,
        "projects": {str(workspace): {"hasTrustDialogAccepted": True}},
    }
    assert path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("field", ["onboarding", "trust"])
def test_each_answer_is_recorded_alone(home: Path, workspace: Path, field: str) -> None:
    _answer(home, workspace, onboarding=field == "onboarding", trust=field == "trust")

    key = {"onboarding": "hasCompletedOnboarding", "trust": "projects"}[field]
    assert set(json.loads((home / ".claude.json").read_text())) == {key}


def test_an_existing_file_keeps_every_other_key_and_its_mode(home: Path, workspace: Path) -> None:
    path = home / ".claude.json"
    before = {
        "oauthAccount": {"emailAddress": "someone@example.com"},
        "hasCompletedOnboarding": False,
        "mcpServers": {"docs": {"type": "http", "url": "https://example.com"}},
        "projects": {
            "/elsewhere": {"hasTrustDialogAccepted": False, "history": ["one"]},
            str(workspace): {"allowedTools": ["Read"], "hasTrustDialogAccepted": False},
        },
    }
    path.write_text(json.dumps(before))
    path.chmod(0o640)

    _answer(home, workspace)

    expected = json.loads(json.dumps(before))
    expected["hasCompletedOnboarding"] = True
    expected["projects"][str(workspace)]["hasTrustDialogAccepted"] = True
    assert json.loads(path.read_text()) == expected
    assert path.stat().st_mode & 0o777 == 0o640


def test_answers_already_there_write_nothing(home: Path, workspace: Path) -> None:
    path = home / ".claude.json"
    # Spelled as this module would not, so a rewrite would show.
    path.write_text(
        '{"projects":{'
        + json.dumps(str(workspace))
        + ':{"hasTrustDialogAccepted":true}},"hasCompletedOnboarding":true}'
    )
    before = (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns)

    _answer(home, workspace)

    assert (path.read_bytes(), path.stat().st_ino, path.stat().st_mtime_ns) == before


@pytest.mark.parametrize(
    "content",
    [
        "",
        '{"cut":',
        "[]",
        '{"projects": []}',
        '{"projects": {"WORKSPACE": "yes"}}',
        '{"a": 1, "a": 2}',
    ],
)
def test_a_file_that_is_not_claudes_is_refused_and_left_alone(home: Path, workspace: Path, content: str) -> None:
    path = home / ".claude.json"
    content = content.replace("WORKSPACE", str(workspace))
    path.write_text(content)

    with pytest.raises(ConfigError) as refused:
        _answer(home, workspace)

    assert str(path) in str(refused.value) and refused.value.hint
    assert path.read_text() == content


def test_a_symbolic_link_at_the_file_is_refused(home: Path, workspace: Path) -> None:
    target = home / "dotfiles.json"
    target.write_text("{}")
    (home / ".claude.json").symlink_to(target)

    with pytest.raises(PathRefused):
        _answer(home, workspace)

    assert target.read_text() == "{}"


def test_the_config_directory_override_selects_the_file(home: Path, workspace: Path) -> None:
    _answer(home, workspace, environment={"CLAUDE_CONFIG_DIR": f"{home}/claude-work"})

    assert _trusted(home / "claude-work/.claude.json") == [str(workspace)]
    assert not (home / ".claude.json").exists()


def test_a_config_directory_outside_the_home_is_refused(home: Path, workspace: Path, tmp_path: Path) -> None:
    outside = tmp_path / "shared"
    with pytest.raises(AgentworksError):
        _answer(home, workspace, environment={"CLAUDE_CONFIG_DIR": str(outside)})
    assert not outside.exists()


@pytest.mark.parametrize("losses", [1, 100])
def test_a_concurrent_writer_is_retried_without_losing_its_change(
    home: Path, workspace: Path, monkeypatch: pytest.MonkeyPatch, losses: int
) -> None:
    path = home / ".claude.json"
    path.write_text("{}")
    update = Files.update
    writes: list[int] = []

    def raced(self: Files, *args: Any, **kwargs: Any) -> bool:
        if len(writes) < losses:
            writes.append(1)
            path.write_text(json.dumps({"numStartups": len(writes)}))
        return update(self, *args, **kwargs)

    monkeypatch.setattr(Files, "update", raced)
    if losses > 1:
        with pytest.raises(FileConflict):
            _answer(home, workspace)
        assert set(json.loads(path.read_text())) == {"numStartups"}
        return
    _answer(home, workspace)
    document = json.loads(path.read_text())
    assert (document["numStartups"], document["hasCompletedOnboarding"]) == (1, True)


# -- which folder is trusted ---------------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    environment = {
        "PATH": os.environ["PATH"],
        "HOME": str(cwd),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.com",
    }
    subprocess.run(["git", *args], cwd=cwd, env=environment, check=True, capture_output=True)


def _repository(path: Path) -> Path:
    path.mkdir(parents=True)
    _git(path, "init", "-q")
    _git(path, "commit", "-q", "--allow-empty", "-m", "first")
    return path


def _trust(home: Path, start: Path) -> list[str]:
    _answer(home, start, onboarding=False)
    return _trusted(home / ".claude.json")


def test_a_repository_is_trusted_at_its_root(home: Path, workspace: Path) -> None:
    repository = _repository(workspace / "repo")
    (repository / "src/deep").mkdir(parents=True)

    assert _trust(home, repository / "src/deep") == [str(repository)]
    # Starting at the root finds the same entry, not a second one.
    assert _trust(home, repository) == [str(repository)]


def test_a_nested_repository_is_trusted_on_its_own(home: Path, workspace: Path) -> None:
    _repository(workspace / "repo")
    inner = _repository(workspace / "repo/inner")

    assert _trust(home, inner) == [str(inner)]


def test_a_folder_outside_a_repository_is_trusted_itself(home: Path) -> None:
    if any((parent / ".git").exists() for parent in home.parents):
        pytest.skip("the test directory is itself inside a repository")
    (home / "notes/today").mkdir(parents=True)

    assert _trust(home, home / "notes/today") == [str(home / "notes/today")]


@pytest.mark.parametrize("bare", [False, True])
def test_a_linked_worktree_is_trusted_at_its_repository(home: Path, workspace: Path, bare: bool) -> None:
    repository = _repository(workspace / "repo")
    if bare:
        _git(workspace, "clone", "-q", "--bare", str(repository), "repo.git")
        repository = workspace / "repo.git"
    _git(repository, "worktree", "add", "-q", "-b", "side", str(workspace / "side"))
    (workspace / "side/src").mkdir()

    assert _trust(home, workspace / "side/src") == [str(repository)]


def test_a_folder_borrowing_another_worktrees_pointer_trusts_only_itself(home: Path, workspace: Path) -> None:
    repository = _repository(workspace / "repo")
    _git(repository, "worktree", "add", "-q", "-b", "side", str(workspace / "side"))
    borrower = workspace / "borrower"
    borrower.mkdir()
    (borrower / ".git").write_bytes((workspace / "side/.git").read_bytes())

    assert _trust(home, borrower) == [str(borrower)]


def test_links_on_the_way_are_resolved(home: Path, workspace: Path) -> None:
    repository = _repository(workspace / "repo")
    (repository / "src").mkdir()
    (workspace / "link").symlink_to(repository)

    assert _trust(home, workspace / "link/src") == [str(repository)]


def test_a_missing_folder_is_refused_before_any_edit(home: Path, workspace: Path) -> None:
    with pytest.raises(StateError):
        _answer(home, workspace / "gone")
    assert not (home / ".claude.json").exists()
