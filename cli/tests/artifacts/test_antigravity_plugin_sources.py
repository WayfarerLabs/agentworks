"""Offline native plugin source acquisition and package boundaries."""

from __future__ import annotations

import hashlib
import io
import json
import stat
import sys
import zipfile
from dataclasses import asdict
from unittest.mock import Mock
from urllib.request import Request

import pytest

from agentworks.package_sources import CaptureLimits
from agentworks.plugins.antigravity import plugin_catalog, plugin_guest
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
@pytest.mark.parametrize("failure", ["", "checksum", "manifest", "ambiguous", "source"])
def test_capture_selects_verified_archive_and_compares_native_manifest(tmp_path, monkeypatch, catalog, failure):
    raw = zip_bytes(
        ("plugin.json", stat.S_IFREG | 0o644, b'{"name":"other","version":"1"}'),
        (".antigravity-plugin/plugin.json", stat.S_IFREG | 0o644, b'{"name":"sample","version":"1"}'),
        ("bin/tool", stat.S_IFREG | 0o755, b"example"),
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
        assert result == {"name": "sample", "digest": package_tree(slot, limits)}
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
