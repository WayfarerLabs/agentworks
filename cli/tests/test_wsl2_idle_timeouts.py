"""Read-only WSL idle advisories against isolated Windows-profile files."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from agentworks.capabilities.vm_platform import wsl2

if TYPE_CHECKING:
    from tests.conftest import CapturedOutput

# Real profile-file path, encoding and newline behavior also run on Windows CI.
pytestmark = pytest.mark.windows


@pytest.fixture
def wslconfig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path / ".wslconfig"


@pytest.mark.parametrize(
    "contents", [None, "", "[wsl2]\nmemory=4GB\n", "[DEFAULT]\ninstanceIdleTimeout=60000\n[general]\n"]
)
def test_missing_timer_uses_defaults_and_does_not_write(
    wslconfig: Path, captured_output: CapturedOutput, contents: str | None
) -> None:
    if contents is not None:
        wslconfig.write_text(contents, encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == 1
    assert wslconfig.exists() is (contents is not None)
    if contents is not None:
        assert wslconfig.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    ("instance", "vm", "warns"),
    [
        (59999, 60000, True),
        (60000, 59999, True),
        (60000, 60000, False),
        (60001, 60001, False),
        (0, 60000, True),
        (60000, 0, True),
        (-1, 60000, False),
        (60000, -1, False),
        (-1, -100, False),
        (-2, 60000, True),
        (0, 0, True),
    ],
)
def test_each_timer_independently_controls_one_warning(
    wslconfig: Path, captured_output: CapturedOutput, instance: int, vm: int, warns: bool
) -> None:
    contents = f"[general]\ninstanceIdleTimeout={instance}\n[wsl2]\nvmIdleTimeout={vm}\n"
    wslconfig.write_text(contents, encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == int(warns)
    assert wslconfig.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    ("instance", "vm", "warns"),
    [
        ("060000", "60000", True),
        ("60000", "060000", True),
        ("0165137", "60000", True),
        ("0165140", "0xea60", False),
        ("+0xEA5F", "60000", True),
        ("+0xEA60", "+60000", False),
        ("-01", "-0X2", False),
        ("+0", "60000", True),
    ],
)
def test_wsl_signed_base_zero_integers(
    wslconfig: Path, captured_output: CapturedOutput, instance: str, vm: str, warns: bool
) -> None:
    wslconfig.write_text(f"[general]\ninstanceIdleTimeout={instance}\n[wsl2]\nvmIdleTimeout={vm}\n", encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == int(warns)


@pytest.mark.parametrize(
    ("contents", "warns"),
    [
        ("[general]\ninstanceIdleTimeout=60000\n[WSL2]\nvmIdleTimeout=0\n", True),
        ("[GENERAL]\nINSTANCEIDLETIMEOUT=60000\n[wSl2]\nVMIDLETIMEOUT=60000\n", False),
        ("[general]\ninstanceIdleTimeout:60000\n[wsl2]\nvmIdleTimeout=60000\n", True),
        ("[general]\ninstanceIdleTimeout=60000\n[GENERAL]\ninstanceIdleTimeout=60000\n", True),
    ],
)
def test_section_case_and_equals_only_delimiter(
    wslconfig: Path, captured_output: CapturedOutput, contents: str, warns: bool
) -> None:
    wslconfig.write_text(contents, encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == int(warns)
    assert wslconfig.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    ("header", "warns"),
    [
        ("[general]garbage", True),
        ("[general];comment", True),
        ("[general] \t# comment", False),
        ("[GENERAL]#comment", False),
        ("[general] \t", False),
        ("[general ]", True),
        ("\u000b[general]", True),
        ("[general]\u00a0", True),
    ],
)
def test_complete_wsl_section_header(
    wslconfig: Path, captured_output: CapturedOutput, header: str, warns: bool
) -> None:
    contents = f"{header}\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout=60000\n"
    wslconfig.write_text(contents, encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == int(warns)
    assert wslconfig.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    ("key", "value", "warns"),
    [
        ("\u00a0instanceIdleTimeout", "60000", True),
        ("instanceIdleTimeout\u00a0", "60000", True),
        ("\u000binstanceIdleTimeout", "60000", True),
        ("instanceIdleTimeout", "\u00a060000", True),
        ("instanceIdleTimeout", "60000\u00a0", True),
        (" \tinstanceIdleTimeout \t", " \t60000 \t", False),
    ],
)
def test_timer_whitespace_matches_wsl(
    wslconfig: Path, captured_output: CapturedOutput, key: str, value: str, warns: bool
) -> None:
    contents = f"[general]\n{key}={value}\n[wsl2]\nvmIdleTimeout=60000\n"
    wslconfig.write_text(contents, encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == int(warns)
    assert wslconfig.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    ("indent", "timeout", "expected_warnings"),
    [("  ", 45000, 1), ("  ", 60000, 0), ("\t", 45000, 1), ("\t", 60000, 0)],
)
def test_indented_timer_after_unrelated_option_is_a_separate_key(
    wslconfig: Path, captured_output: CapturedOutput, indent: str, timeout: int, expected_warnings: int
) -> None:
    contents = (
        f"[general]\r\ninstanceIdleTimeout=-1\r\n[wsl2]\r\nmemory=4GB\r\n{indent}vmIdleTimeout={timeout}\r\n"
    ).encode()
    wslconfig.write_bytes(contents)

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == expected_warnings
    assert wslconfig.read_bytes() == contents


def test_unrelated_unicode_values_and_comments_are_preserved(wslconfig: Path, captured_output: CapturedOutput) -> None:
    contents = (
        "[general] # caf\u00e9\u00a0\ninstanceIdleTimeout=60000\n"
        "[wsl2]\nvmIdleTimeout=60000\nkernel=C:\\Users\\Ren\u00e9\\kernel\n"
    )
    wslconfig.write_text(contents, encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert captured_output.warnings == []
    assert wslconfig.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize("value", ["08", "0o165140", "0b1110101001100000", "0xEA60tail", "60000tail", "+", ""])
def test_non_c_or_partial_integer_is_uncertain(wslconfig: Path, captured_output: CapturedOutput, value: str) -> None:
    wslconfig.write_text(f"[general]\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout={value}\n", encoding="utf-8")

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == 1


@pytest.mark.parametrize(
    "contents",
    [
        "[general]\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout=60000\n",
        "[general]\ninstanceIdleTimeout=60000\n",
    ],
)
def test_utf8_bom_and_windows_newlines(wslconfig: Path, captured_output: CapturedOutput, contents: str) -> None:
    original = b"\xef\xbb\xbf" + contents.replace("\n", "\r\n").encode("utf-8")
    wslconfig.write_bytes(original)

    wsl2._warn_short_idle_timeouts()

    assert captured_output.warnings == []
    assert wslconfig.read_bytes() == original


@pytest.mark.parametrize(
    "contents",
    [
        b"not-an-ini-file PRIVATE-CONTENT",
        b"[general]\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout=PRIVATE-CONTENT\n",
        b"[general]\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout=60000\nvmIdleTimeout=PRIVATE-CONTENT\n",
        b"[general]\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout=60_000\n",
        b"[general]\ninstanceIdleTimeout=60000\n[wsl2]\nvmIdleTimeout=%(PRIVATE-CONTENT)s\n",
        b"[wsl2]\nvmIdleTimeout=\xffPRIVATE-CONTENT\n",
    ],
)
def test_uninterpretable_config_warns_without_disclosing_input(
    wslconfig: Path, captured_output: CapturedOutput, contents: bytes
) -> None:
    wslconfig.write_bytes(contents)

    wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == 1
    assert all("PRIVATE-CONTENT" not in message for message in captured_output.warnings)
    assert wslconfig.read_bytes() == contents


def test_read_error_warns_without_disclosing_exception(
    wslconfig: Path, captured_output: CapturedOutput, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", MagicMock(side_effect=PermissionError("PRIVATE-CONTENT")))
        wsl2._warn_short_idle_timeouts()

    assert len(captured_output.warnings) == 1
    assert all("PRIVATE-CONTENT" not in message for message in captured_output.warnings)
    assert not wslconfig.exists()
