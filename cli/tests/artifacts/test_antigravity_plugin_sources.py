"""Offline native plugin source acquisition and package boundaries."""

from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import sys
import zipfile
from dataclasses import asdict
from unittest.mock import Mock
from urllib.request import Request

import pytest
from pydantic import ValidationError

from agentworks.errors import ConfigError
from agentworks.package_sources import CaptureLimits
from agentworks.plugins.antigravity import plugin_catalog, plugin_guest
from agentworks.plugins.antigravity.harness_integration import AntigravityIntegration
from agentworks.plugins.antigravity.plugin_tree import package_tree
from agentworks.plugins.antigravity.setup import AntigravityUserConfig
from agentworks.schema.merge import merge_model

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux guest filesystem operations")


def zip_bytes(*entries: tuple[str, int, bytes]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, mode, value in entries:
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, value)
    return data.getvalue()


@pytest.mark.parametrize("catalog", ["antigravity-plugins-official", "antigravity-plugins-partners"])
@pytest.mark.parametrize("failure", ["", "checksum", "manifest", "ambiguous", "source", "lfs"])
def test_capture_selects_verified_archive_and_compares_native_manifest(tmp_path, monkeypatch, catalog, failure):
    payload = b"version https://git-lfs.github.com/spec/v1\n" if failure == "lfs" else b"example"
    raw = zip_bytes(
        ("plugin.json", stat.S_IFREG | 0o644, b'{"name":"other","version":"1"}'),
        (".antigravity-plugin/plugin.json", stat.S_IFREG | 0o644, b'{"name":"sample","version":"1"}'),
        ("bin/tool", stat.S_IFREG | 0o755, payload),
    )
    archive_url = "https://www.gstatic.com/antigravity/fixtures/sample.zip"
    source = {"type": "archive", "url": archive_url, "sha256": hashlib.sha256(raw).hexdigest()}
    row = {"name": "sample", "version": "1" if failure != "manifest" else "2", "source": source}
    feed = {"name": catalog, "plugins": [row, row] if failure == "ambiguous" else [row]}
    if failure == "checksum":
        source["sha256"] = "0" * 64
    if failure == "source":
        source["type"] = "unsupported"
    transport = {plugin_catalog.CATALOGS[catalog]: json.dumps(feed).encode(), archive_url: raw}
    monkeypatch.setattr(plugin_catalog, "download", lambda url, bound, seconds: transport[url])
    limits = asdict(CaptureLimits())
    slot = tmp_path / "0"
    if failure:
        with pytest.raises(ValueError):
            plugin_guest.capture("sample@" + catalog, slot, tmp_path, tmp_path, limits)
    else:
        result = plugin_guest.capture("sample@" + catalog, slot, tmp_path, tmp_path, limits)
        digests = package_tree(slot, limits)
        assert result == {"name": "sample", "digest": digests.raw, "package_digest": digests.package}
        assert (slot / "bin/tool").read_bytes() == b"example"
        assert (slot / "bin/tool").stat().st_mode & 0o111 == 0o111


@pytest.mark.parametrize(
    "url",
    [
        "http://www.gstatic.com/plugin.zip",
        "https://attacker.invalid/plugin.zip",
        "https://token@www.gstatic.com/plugin.zip",
        "https://www.gstatic.com:80/plugin.zip",
    ],
)
def test_archive_or_redirect_cannot_contact_another_origin(monkeypatch, url):
    opener = Mock()
    monkeypatch.setattr(plugin_catalog, "build_opener", lambda *_: opener)
    with pytest.raises(ValueError):
        plugin_catalog.download(url, 100, 1)
    opener.open.assert_not_called()
    with pytest.raises(ValueError):
        plugin_catalog.CatalogRedirect().redirect_request(
            Request(plugin_catalog.CATALOGS["antigravity-plugins-official"]), None, 302, "", {}, url
        )


@pytest.mark.parametrize(("length", "content"), [(None, b"long payload"), ("2", b"long payload"), ("4", b"abc")])
def test_stream_limit_and_incomplete_responses(monkeypatch, length, content):
    class Reply(io.BytesIO):
        headers = {} if length is None else {"Content-Length": length}

    opener = Mock()
    opener.open.return_value = Reply(content)
    monkeypatch.setattr(plugin_catalog, "build_opener", lambda *_: opener)
    with pytest.raises(ValueError):
        plugin_catalog.download(plugin_catalog.CATALOGS["antigravity-plugins-official"], 4, 1)


@pytest.mark.parametrize(
    ("name", "mode", "limits"),
    [
        ("../outside", stat.S_IFREG, {}),
        ("a/link", stat.S_IFLNK, {}),
        ("pipe", stat.S_IFIFO, {}),
        ("dir/dir/file", stat.S_IFREG, {"depth": 2}),
        ("dir/file", stat.S_IFREG, {"members": 1}),
        ("payload", stat.S_IFREG, {"member_bytes": 100}),
        ("payload", stat.S_IFREG, {"total_bytes": 100}),
        ("payload", stat.S_IFREG, {"storage_bytes": 100}),
    ],
)
def test_archive_refuses_unsafe_or_oversize_payload(tmp_path, name, mode, limits):
    raw = zip_bytes((name, mode, b"a" * 16384))
    with pytest.raises(ValueError):
        plugin_catalog.extract_archive(raw, tmp_path, asdict(CaptureLimits(**limits)))
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("incoming", "expected"),
    [
        ({}, ["a"]),
        ({"plugins": []}, ["a"]),
        ({"plugins": ["a", "b"]}, ["a", "b"]),
        ({"plugins": None}, None),
    ],
)
def test_plugin_template_merge_uses_native_list_inheritance(incoming, expected):
    merged, _ = merge_model(AntigravityUserConfig, {"plugins": ["a"]}, incoming)
    parsed = AntigravityUserConfig.model_validate(merged)
    assert parsed.plugins == ([s + "@antigravity-plugins-official" for s in expected] if expected else None)


def test_local_source_preflight_reads_only_the_native_manifest(tmp_path, monkeypatch):
    source = tmp_path / "source"
    scratch = tmp_path / "scratch"
    source.mkdir()
    scratch.mkdir()
    (source / "unrelated-private-file").write_text("fixture")
    (source / "plugin.json").write_text('{"name":"/invalid"}')
    monkeypatch.setattr(plugin_guest, "package_tree", lambda *args: pytest.fail("unexpected package traversal"))
    with pytest.raises(ValueError):
        plugin_guest.capture(str(source), scratch / "0", tmp_path, scratch, asdict(CaptureLimits()))
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("change", ["directory-mode", "file-mode", "empty-directory", "name", "type", "content"])
def test_package_equivalence_and_legacy_claim_digest(tmp_path, change):
    tmp_path.chmod(0o751)
    empty = tmp_path / "empty"
    empty.mkdir()
    empty.chmod(0o710)
    task = tmp_path / "task"
    task.write_bytes(b"demo\0\n")
    task.chmod(0o651)
    limits = asdict(CaptureLimits())
    before = package_tree(tmp_path, limits)
    # Raw digest recorded with the shipping claim encoding at cc9c387d7.
    assert before.raw == "631dc55704a196bc72638a3865e4ac5f046ba215b27a38d9491259717eb89009"
    if change == "directory-mode":
        tmp_path.chmod(0o750)
        empty.chmod(0o700)
    elif change == "file-mode":
        task.chmod(0o641)
    elif change == "empty-directory":
        empty.rmdir()
    elif change == "name":
        empty.rename(tmp_path / "renamed")
    elif change == "type":
        empty.rmdir()
        empty.touch()
    else:
        task.write_bytes(b"changed")
    after = package_tree(tmp_path, limits)
    assert before.raw != after.raw
    assert (before.package == after.package) == (change == "directory-mode")


def test_installed_tree_observation_fingerprints_unresolved_pointers(tmp_path):
    resource = tmp_path / "resource"
    resource.write_bytes(b"version https://git-lfs.github.com/spec/v1\n")
    limits = asdict(CaptureLimits())
    digest = package_tree(tmp_path, limits)
    resource.write_bytes(resource.read_bytes() + b"oid sha256:" + b"a" * 64 + b"\nsize 16\n")
    assert package_tree(tmp_path, limits) != digest


@pytest.mark.parametrize("size", [1023, 1024])
def test_capture_uses_git_lfs_small_file_boundary(tmp_path, size):
    contents = (
        b"ext-0-filter sha256:"
        + b"0" * 64
        + b"\nversion https://git-lfs.github.com/spec/v1\n"
        + b"oid sha256:"
        + b"a" * 64
        + b"\nsize 1\n"
    )
    (tmp_path / "resource").write_bytes(contents.ljust(size))
    limits = asdict(CaptureLimits())
    if size < 1024:
        with pytest.raises(ValueError):
            package_tree(tmp_path, limits, reject_lfs_pointers=True)
    else:
        assert package_tree(tmp_path, limits, reject_lfs_pointers=True) == package_tree(tmp_path, limits)


@pytest.mark.skipif(os.geteuid() == 0 if hasattr(os, "geteuid") else True, reason="requires ordinary Linux permissions")
def test_guest_tree_walk_accepts_search_only_ancestors_and_refuses_unreadable_package(tmp_path):
    ancestor = tmp_path / "search-only"
    source = ancestor / "package"
    scratch = tmp_path / "scratch"
    source.mkdir(parents=True)
    scratch.mkdir()
    payload = b'{"name":"sample"}'
    (source / "plugin.json").write_bytes(payload)
    ancestor.chmod(0o111)
    try:
        assert (source / "plugin.json").read_bytes() == payload
        with pytest.raises(PermissionError):
            list(ancestor.iterdir())
        snapshot = plugin_guest.capture(str(source), scratch / "0", tmp_path, scratch, asdict(CaptureLimits()))
        assert snapshot["name"] == "sample" and (scratch / "0/plugin.json").read_bytes() == payload
        source.chmod(0o111)
        with pytest.raises(PermissionError):
            package_tree(source, asdict(CaptureLimits()))
    finally:
        ancestor.chmod(0o700)
        source.chmod(0o700)


@pytest.mark.parametrize(
    "entry",
    [
        "https://token:private-value@github.com/owner/repo",
        "https://github.com/owner/repo?token=private-value",
        "https://github.com/owner/repo#private-value",
        "https://github.com:443/owner/repo",
        "git@github.com:owner/repo",
        "http://github.com/owner/repo",
        "--flag",
        "name\n",
        "thing@elsewhere",
        "//host/path",
    ],
)
def test_invalid_declarations_never_echo_source(entry):
    with pytest.raises(ValidationError) as exc:
        AntigravityUserConfig(plugins=[entry])
    assert "private-value" not in str(exc.value)


@pytest.mark.parametrize(
    "source",
    [
        "./private-value/./../tools",
        "/a/private-value/../tools",
        "../a/../../tools",
        "https://github.com/owner/repo.git.git",
        "https://github.com/Owner/Repo.Git.gIT",
    ],
)
def test_ambiguous_sources_refused_at_facet_binding(source):
    with pytest.raises(ConfigError) as exc:
        AntigravityIntegration.for_setup(
            owner_kind="agent", owner_name="fixture", facet="user", config={"plugins": [source]}
        )
    assert "private-value" not in str(exc.value)
