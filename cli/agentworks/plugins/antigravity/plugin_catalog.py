"""Public Antigravity catalog capture, executed on the guest using its standard library."""

from __future__ import annotations

import hashlib
import io
import json
import re
import stat
import struct
import zipfile
from copy import copy
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

if TYPE_CHECKING:
    from pathlib import Path

if __package__:
    from .plugin_tree import unique

CATALOGS = {
    "antigravity-plugins-official": "https://www.gstatic.com/antigravity/plugins/marketplace.json",
    "antigravity-plugins-partners": "https://www.gstatic.com/antigravity/plugins-partners/marketplace.json",
}


def trusted_url(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or url.netloc not in {"www.gstatic.com", "www.gstatic.com:443"}
        or url.fragment
        or not value.isascii()
        or not value.isprintable()
    ):
        raise ValueError("unsupported catalog URL")
    return value


class CatalogRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Request | None:
        return super().redirect_request(req, fp, code, msg, headers, trusted_url(newurl))


def download(url: str, maximum: int, seconds: float) -> bytes:
    with build_opener(CatalogRedirect()).open(trusted_url(url), timeout=seconds) as response:
        length = response.headers.get("Content-Length")
        if length is not None and not 0 <= int(length) <= maximum:
            raise ValueError("catalog download exceeds bound")
        data: bytes = response.read(maximum + 1)
        if len(data) > maximum or (length is not None and int(length) != len(data)):
            raise ValueError("invalid catalog download")
        return data


def extract_archive(raw: bytes, package: Path, limits: dict[str, int]) -> None:
    # Bound the central directory before ZipFile allocates one object per entry.
    # The public feeds use ordinary, single-disk ZIPs without ZIP64 or comments.
    end = struct.unpack("<4s4H2LH", raw[-22:])
    if end[0] != b"PK\x05\x06" or end[1:3] != (0, 0) or end[3] != end[4] or end[7] != 0:
        raise ValueError("unsupported ZIP directory")
    count, size, pos = end[4:7]
    if raw[-42:-38] == b"PK\x06\x07" or count > limits["members"] or pos + size != len(raw) - 22:
        raise ValueError("invalid ZIP directory")
    for _ in range(count):
        if raw[pos : pos + 4] != b"PK\x01\x02":
            raise ValueError("invalid ZIP directory record")
        lengths = struct.unpack_from("<3H", raw, pos + 28)
        pos += 46 + sum(lengths)
    if pos != len(raw) - 22:
        raise ValueError("invalid ZIP member count")
    total = 0
    entries: set[str] = set()
    paths: set[tuple[str, ...]] = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        for info in archive.infolist():
            name = info.orig_filename
            parts = name.removesuffix("/").split("/")
            if (
                len(parts) > limits["depth"]
                or any(p in ("", ".", "..") or p.casefold() == ".git" for p in parts)
                or ":" in name
                or "\\" in name
                or not name.isprintable()
                or name in entries
                or info.flag_bits & 1
                or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
            ):
                raise ValueError("unsafe ZIP path")
            entries.add(name)
            paths.update(tuple(parts[:i]) for i in range(1, len(parts) + 1))
            if len(paths) > limits["members"]:
                raise ValueError("ZIP directory count exceeds bound")
            mode = info.external_attr >> 16
            folder = info.is_dir()
            kind = stat.S_IFMT(mode)
            if kind not in (0, stat.S_IFDIR if folder else stat.S_IFREG):
                raise ValueError("unsupported ZIP entry")
            total += info.file_size
            if (
                total > limits["total_bytes"]
                or len(raw) + total > limits["storage_bytes"]
                or info.file_size > limits["member_bytes"]
            ):
                raise ValueError("ZIP extraction exceeds bound")
            target = package.joinpath(*parts)
            if folder:
                if info.file_size:
                    raise ValueError("nonempty ZIP directory")
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                # ZipExtFile normally stops at the advertised size. Allow one
                # extra byte so underdeclared decompressed content is detectable.
                bounded = copy(info)
                bounded.file_size += 1
                with archive.open(bounded) as source, target.open("xb") as dest:
                    data = source.read(info.file_size + 1)
                    if len(data) != info.file_size:
                        raise ValueError("incomplete ZIP entry")
                    dest.write(data)
                target.chmod(0o644 | (mode & 0o111))


def catalog_capture(selector: str, package: Path, limits: dict[str, int]) -> tuple[str, str]:
    name, catalog = selector.split("@")
    feed = json.loads(
        download(CATALOGS[catalog], min(limits["member_bytes"], limits["storage_bytes"]), limits["seconds"]),
        object_pairs_hook=unique,
    )
    if feed["name"] != catalog or not isinstance(feed["plugins"], list) or len(feed["plugins"]) > limits["members"]:
        raise ValueError("invalid catalog")
    (row,) = (r for r in feed["plugins"] if r["name"] == name)
    version, source = row["version"], row["source"]
    if (
        not isinstance(version, str)
        or not version
        or source["type"] != "archive"
        or not urlsplit(trusted_url(source["url"])).path.endswith(".zip")
        or not re.fullmatch("[0-9a-f]{64}", source["sha256"])
    ):
        raise ValueError("unsupported catalog source")
    raw = download(source["url"], limits["storage_bytes"], limits["seconds"])
    if hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise ValueError("archive checksum mismatch")
    extract_archive(raw, package, limits)
    return name, version
