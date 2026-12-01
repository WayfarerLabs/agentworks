"""Read-only launch-user diagnostics for confirmed ancestor native registrations."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.artifacts.native.common import ancestor_diagnostics
from agentworks.errors import ExternalError
from agentworks.execution.requests import Bytes, CaptureOutput, PythonProgram
from agentworks.plugins.antigravity.native_metadata import METADATA_SOURCE

if TYPE_CHECKING:
    from agentworks.artifacts.application import SessionArtifactContext
    from agentworks.execution.access import VMAccess


_PROBE = (
    METADATA_SOURCE
    + r"""
import json, os, pathlib, stat, sys
request = json.load(sys.stdin)
entries = request['entries']
home = pathlib.Path(os.environ.get('HOME', ''))
if not home.is_absolute() or not home.is_dir():
    raise SystemExit(2)
problems = set()
by_kind = {}
for index, (identity, path) in enumerate(entries):
    kind, name = identity.split(':', 1)
    by_kind.setdefault(kind, []).append((index, name, pathlib.Path(path)))

def guard(path):
    current = home
    for component in path.relative_to(home).parts:
        current = current / component
        try:
            info = current.lstat()
        except FileNotFoundError:
            return
        if stat.S_ISLNK(info.st_mode) or current != path and not stat.S_ISDIR(info.st_mode):
            raise ValueError()

def report(kind, code):
    problems.update((index, code) for index, name, path in by_kind[kind])

for kind, registrations in by_kind.items():
    manifest = home / '.gemini' / 'config' / (kind + 's.json')
    try:
        guard(manifest)
        policy = read_json(manifest)
        if policy.keys() - {'entries', 'inherits', 'exclude'}:
            raise ValueError()
        if any(not isinstance(policy.get(key, []), list) for key in ('entries', 'inherits')):
            raise ValueError()
        excluded = policy.get('exclude', [])
        if not isinstance(excluded, list) or any(not isinstance(name, str) for name in excluded):
            raise ValueError()
        if policy.get('entries') or policy.get('inherits') or any('/' in name or '\\' in name for name in excluded):
            report(kind, 'policy-unsupported')
        for index, name, path in registrations:
            names = {name, path.name, path.stem} if kind != 'skill' else {name, path.parent.name}
            if names.intersection(excluded):
                problems.add((index, 'excluded'))
    except (OSError, ValueError, UnicodeError, RecursionError):
        report(kind, 'policy-unreadable')

count = 0
for role, root in (
    ('cli', home / '.gemini' / 'antigravity-cli' / 'skills'),
    ('shared', home / '.gemini' / 'skills'),
):
    if 'skill' not in by_kind:
        break
    try:
        guard(root)
        if not root.exists():
            continue
        if not root.is_dir():
            raise ValueError()
        for child in root.iterdir():
            count += 1
            if count > 512:
                raise ValueError()
            guard(child)
            if not child.is_dir():
                continue
            entry = child / 'SKILL.md'
            guard(entry)
            if not entry.exists():
                continue
            name = native_name(entry, child.name, False)
            for index, managed_name, path in by_kind['skill']:
                if name == managed_name and entry != path:
                    problems.add((index, 'shadow-' + role))
    except (OSError, ValueError, UnicodeError, RecursionError):
        report('skill', 'catalog-unreadable-' + role)
print('\nAGW_ANTIGRAVITY_VISIBILITY=' + json.dumps(sorted(problems)))
"""
)

_POLICY_REASONS = {
    "policy-unreadable": "could not be inspected safely",
    "policy-unsupported": "uses discovery entries, inheritance or relative-path exclusions this check cannot resolve",
}
_CLI_ROOTS = {"cli": "~/.gemini/antigravity-cli/skills", "shared": "~/.gemini/skills"}
_CODES = {
    "excluded",
    *_POLICY_REASONS,
    *(f"shadow-{role}" for role in _CLI_ROOTS),
    *(f"catalog-unreadable-{role}" for role in _CLI_ROOTS),
}


def _registrations(context: SessionArtifactContext) -> list[tuple[str, str]]:
    """Use confirmed producer metadata, including skill identities on supporting members."""
    registrations = set()
    for file in context.ancestor_files:
        identity = file.native_identity
        if identity is None or ":" not in identity:
            continue
        kind, _ = identity.split(":", 1)
        if kind not in {"skill", "rule", "agent"}:
            continue
        path = file.path
        if kind == "skill":
            if file.package_root is not None:
                path = file.package_root + "/SKILL.md"
            elif not path.endswith("/SKILL.md"):
                continue
        registrations.add((identity, path))
    return sorted(registrations)


def _warning(identity: str, path: str, code: str) -> str:
    kind, name = identity.split(":", 1)
    manifest = f"~/.gemini/config/{kind}s.json"
    if code in _POLICY_REASONS:
        return (
            f"Antigravity ancestor {kind} visibility could not be verified: the launch user's {manifest} "
            f"{_POLICY_REASONS[code]}. Inspect that user's native discovery policy before relying on these artifacts."
        )
    if code.startswith("catalog-unreadable-"):
        root = _CLI_ROOTS[code.removeprefix("catalog-unreadable-")]
        return (
            f"Antigravity ancestor skill visibility could not be verified: the launch user's {root} "
            "catalog could not be inspected safely. Inspect that catalog before relying on ancestor skills."
        )
    if code == "excluded":
        return (
            f"Antigravity ancestor {kind} {name!r} at {path!r} is excluded by the launch user's {manifest}. "
            "Reconcile that native exclusion or rename the managed artifact before relying on it."
        )
    root = _CLI_ROOTS[code.removeprefix("shadow-")]
    return (
        f"Antigravity ancestor skill {name!r} at {path!r} is shadowed by the launch user's {root} catalog. "
        "Rename one registration or reconcile that user's native skills before relying on the managed skill."
    )


def warn_ancestor_visibility(access: VMAccess, context: SessionArtifactContext) -> None:
    """Advise without changing files, ancestor ownership or the native launch policy."""
    entries = _registrations(context)
    if not entries:
        return
    with ancestor_diagnostics("antigravity", redactor=context.redactor):
        if len(entries) > 512:
            raise ExternalError("Antigravity ancestor visibility exceeds the bounded registration inventory.")
        result = access.run(
            PythonProgram(
                _PROBE,
                stdin=Bytes(json.dumps({"entries": entries}).encode()),
                login=True,
                interactive=True,
                env=dict(context.environment),
                deadline=30,
            ),
            stdout=CaptureOutput(128 * 1024),
        )
        if result.require_completed(access.vm_name):
            raise ExternalError("Antigravity launch-user discovery policy could not be inspected safely.")
        try:
            prefix = "AGW_ANTIGRAVITY_VISIBILITY="
            lines = [
                line.removeprefix(prefix) for line in result.stdout.decode().splitlines() if line.startswith(prefix)
            ]
            problems = json.loads(lines[0]) if len(lines) == 1 else None
            if not isinstance(problems, list) or len(problems) > len(entries) * len(_CODES):
                raise ValueError()
            for row in problems:
                if (
                    not isinstance(row, list)
                    or len(row) != 2
                    or type(row[0]) is not int
                    or not 0 <= row[0] < len(entries)
                    or not isinstance(row[1], str)
                    or row[1] not in _CODES
                    or row[1].startswith(("shadow-", "catalog-unreadable-"))
                    and not entries[row[0]][0].startswith("skill:")
                ):
                    raise ValueError()
            messages = dict.fromkeys(_warning(entries[index][0], entries[index][1], code) for index, code in problems)
        except (ValueError, UnicodeError, RecursionError):
            raise ExternalError("Antigravity launch-user discovery returned invalid observations.") from None
        for message in messages:
            output.warn(context.redactor.sanitize(message))
