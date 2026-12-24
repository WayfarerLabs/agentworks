"""Native Windows directory inheritance and existing destination ACL retention."""

from __future__ import annotations

import base64
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path
from typing import cast

import pytest

from agentworks.execution import copy_program

pytestmark = [pytest.mark.windows, pytest.mark.skipif(os.name != "nt", reason="native Windows DACLs")]


def directory_archive(mode: int) -> bytes:
    """Represent POSIX source modes that Windows source stat cannot express."""
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name in ("tree", "tree/nested"):
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE
            member.mode = mode
            archive.addfile(member)
        content = b"nested payload\x00\xff"
        member = tarfile.TarInfo("tree/nested/data")
        member.mode = 0o600
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return output.getvalue()


def native_acls(paths: list[Path]) -> list[dict[str, object]]:
    script = """
$ErrorActionPreference = 'Stop'
$result = @(foreach ($path in (ConvertFrom-Json $env:AGW_COPY_ACL_PATHS)) {
    $acl = Get-Acl -LiteralPath $path
    [pscustomobject]@{
        Protected = $acl.AreAccessRulesProtected
        Sddl = $acl.GetSecurityDescriptorSddlForm([System.Security.AccessControl.AccessControlSections]::Access)
        Inherited = @($acl.Access | Where-Object { $_.IsInherited } | ForEach-Object {
            "$($_.IdentityReference):$($_.FileSystemRights):$($_.InheritanceFlags):$($_.PropagationFlags):$($_.AccessControlType)"
        })
    }
})
ConvertTo-Json -InputObject $result -Depth 4 -Compress
"""
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    environment = {key: value for key, value in os.environ.items() if key.upper() != "PSMODULEPATH"}
    environment["AGW_COPY_ACL_PATHS"] = json.dumps([str(path) for path in paths])
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"returncode={result.returncode}\nstderr:\n{result.stderr}\nstdout:\n{result.stdout}"
    return cast("list[dict[str, object]]", json.loads(result.stdout))


@pytest.mark.parametrize("mode", [0o700, 0o750], ids=["0700", "0750"])
def test_incoming_directories_match_native_inheritance_and_retain_existing_acls(tmp_path, mode):
    control = tmp_path / "control"
    control.mkdir()
    (control / "nested").mkdir()
    (control / "nested" / "data").write_bytes(b"control")
    destination = tmp_path / "tree"
    data = directory_archive(mode)
    copy_program.receive(str(tmp_path), io.BytesIO(data), True)
    assert (destination / "nested" / "data").read_bytes() == b"nested payload\x00\xff"
    controls = [control, control / "nested", control / "nested" / "data"]
    received = [destination, destination / "nested", destination / "nested" / "data"]
    snapshots = native_acls(controls + received)
    for ordinary, incoming in zip(snapshots[:3], snapshots[3:], strict=True):
        assert not ordinary["Protected"] and ordinary["Inherited"]
        assert incoming == ordinary

    # Give existing owned destinations a distinguishable, protected DACL.
    for path in received:
        subprocess.run(["icacls", str(path), "/inheritance:d"], capture_output=True, check=True)
    before = native_acls(received)
    assert all(acl["Protected"] for acl in before)
    (destination / "nested" / "data").write_bytes(b"long previous file contents to truncate")
    copy_program.receive(str(tmp_path), io.BytesIO(data), True)
    assert native_acls(received) == before
    assert (destination / "nested" / "data").read_bytes() == b"nested payload\x00\xff"
