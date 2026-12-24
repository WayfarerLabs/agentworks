"""An empty secret name is refused when the config loads.

``SecretRef`` floors every field it marks, so the refusal reaches each
surface that names a secret without that surface opting in. Each case
below is a different route into the marker: an env entry and a file entry
(both a structural-union arm inside a keyed table) and a capability's own
config, which the capability validates rather than manifest decode.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from agentworks.bootstrap import build_registry
from agentworks.config import load_config
from agentworks.errors import ConfigError
from tests.conftest import ManifestDoc, write_cfg

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# Each case: the document naming ``secret``, and where an error in that
# name is located.
CASES: dict[str, tuple[Callable[[str], ManifestDoc], str]] = {
    "env": (
        lambda secret: ManifestDoc("vm-template", "dev", {"env": {"TOKEN": {"secret": secret}}}),
        "vm-template/dev.env.TOKEN.secret",
    ),
    "files": (
        lambda secret: ManifestDoc("vm-template", "dev", {"files": {"/etc/team/token": {"secret": secret}}}),
        "vm-template/dev.files./etc/team/token.secret",
    ),
    "capability-config": (
        lambda secret: ManifestDoc(
            "git-credential",
            "gh",
            {"provider": {"name": "github", "source": {"mode": "secret", "secret": secret}}},
        ),
        "git-credential/gh.source.secret",
    ),
}
_CASES = pytest.mark.parametrize(("document", "location"), CASES.values(), ids=list(CASES))


@_CASES
def test_an_empty_secret_name_fails_at_load_at_its_field(
    tmp_path: Path, document: Callable[[str], ManifestDoc], location: str
) -> None:
    with pytest.raises(ConfigError, match=rf"(^|\s){re.escape(location)}: "):
        build_registry(load_config(write_cfg(tmp_path, document("")), warn_issues=False))
