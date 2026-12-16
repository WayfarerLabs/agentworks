"""Harness setup leaves an owner's declared files to the files step, against an isolated real filesystem.

``publish_config`` refuses a reserved path, so the integration's setup fails
naming it; artifact publication never adopts or publishes one, and drops one
from its previous record without touching the file.
"""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from agentworks.artifacts.application import ArtifactFile, OwnedArtifactFile
from agentworks.artifacts.config_files import publish_config
from agentworks.artifacts.publication import publish_artifacts
from agentworks.errors import ConfigError
from tests.native_setup_fixtures import LocalFixtureAccount

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux guest filesystem operations")

ORIGIN = "a" * 64


@pytest.fixture
def target(tmp_path: Path) -> LocalFixtureAccount:
    return LocalFixtureAccount(tmp_path / "target")


def _artifact(path: Path, data: bytes = b"artifact\n") -> ArtifactFile:
    return ArtifactFile(str(path), data, (ORIGIN,))


@pytest.mark.parametrize("existing", [None, b"declared\n"], ids=["absent", "present"])
def test_a_reserved_settings_document_is_refused_naming_it_and_left_as_it_is(
    target: LocalFixtureAccount, existing: bytes | None
) -> None:
    path = target.home / ".claude/settings.json"
    if existing is not None:
        path.parent.mkdir(parents=True)
        path.write_bytes(existing)

    with pytest.raises(ConfigError) as refused:
        publish_config(
            target.files(),
            str(path),
            b"{}\n",
            observed=existing,
            group=None,
            operation="settings publication",
            reserved=frozenset({str(path)}),
        )

    assert str(path) in str(refused.value)
    assert (path.read_bytes() if path.exists() else None) == existing


def test_an_unreserved_document_beside_a_reserved_one_is_published(target: LocalFixtureAccount) -> None:
    path = target.home / ".mcp.json"

    assert publish_config(
        target.files(),
        str(path),
        b"{}\n",
        observed=None,
        group=None,
        operation="MCP publication",
        reserved=frozenset({str(target.home / ".claude/settings.json")}),
    )
    assert path.read_bytes() == b"{}\n"


@pytest.mark.parametrize("existing", [None, b"artifact\n"], ids=["absent", "matching"])
def test_publication_never_publishes_or_adopts_a_reserved_path(
    target: LocalFixtureAccount, existing: bytes | None
) -> None:
    reserved, free = target.home / ".config/tool/rules.md", target.home / ".config/tool/other.md"
    if existing is not None:
        reserved.parent.mkdir(parents=True)
        reserved.write_bytes(existing)
    before = reserved.stat().st_mtime_ns if existing is not None else None
    checkpoints: list[tuple[OwnedArtifactFile, ...]] = []

    result = publish_artifacts(
        target.files(),
        (_artifact(reserved), _artifact(free)),
        (),
        checkpoints.append,
        roots=(str(target.home),),
        reserved=frozenset({str(reserved)}),
    )

    assert [item.path for item in result.files] == [str(free)]
    assert [item.path for item in result.skipped] == [str(reserved)]
    assert all(str(reserved) not in {item.path for item in checkpoint} for checkpoint in checkpoints)
    assert (reserved.stat().st_mtime_ns if reserved.exists() else None) == before


def test_publication_drops_a_reserved_path_from_its_record_without_touching_the_file(
    target: LocalFixtureAccount,
) -> None:
    taken, added = target.home / ".config/tool/rules.md", target.home / ".config/tool/new.md"
    previous = publish_artifacts(target.files(), (_artifact(taken),), (), lambda _: None, roots=(str(target.home),))
    before = taken.stat().st_mtime_ns
    checkpoints: list[tuple[OwnedArtifactFile, ...]] = []

    result = publish_artifacts(
        target.files(),
        (_artifact(added),),
        previous.files,
        checkpoints.append,
        roots=(str(target.home),),
        reserved=frozenset({str(taken)}),
    )

    assert [item.path for item in result.files] == [str(added)]
    assert [[item.path for item in checkpoint] for checkpoint in checkpoints] == [[str(added)]]
    assert taken.read_bytes() == b"artifact\n" and taken.stat().st_mtime_ns == before


def test_a_reserved_path_alone_in_the_record_is_dropped_untouched(target: LocalFixtureAccount) -> None:
    taken = target.home / ".config/tool/rules.md"
    previous = publish_artifacts(target.files(), (_artifact(taken),), (), lambda _: None, roots=(str(target.home),))

    result = publish_artifacts(
        target.files(), (), previous.files, lambda _: None, roots=(str(target.home),), reserved=frozenset({str(taken)})
    )

    assert result.files == () and result.skipped == ()
    assert taken.read_bytes() == b"artifact\n"
