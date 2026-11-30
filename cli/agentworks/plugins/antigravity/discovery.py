"""Bounded observations of Antigravity's standard discovery locations."""

from __future__ import annotations

import json
from dataclasses import replace
from importlib import resources
from typing import TYPE_CHECKING

from agentworks.artifacts import publication
from agentworks.artifacts.application import ArtifactApplication, ArtifactDeferral
from agentworks.capabilities.harness_integration.setup import UserSetupInvocation
from agentworks.errors import ExternalError
from agentworks.execution.requests import Bytes, CaptureOutput, PythonProgram
from agentworks.package_sources import DEFAULT_CAPTURE_LIMITS

if TYPE_CHECKING:
    from agentworks.capabilities.harness_integration.setup import WorkspaceSetupInvocation


# Only metadata names and policy outcomes return. Native bodies, MCP definitions,
# settings values and authentication files never enter this observation's output.
_PROBE = (
    resources.files("agentworks.artifacts").joinpath("publication_plan.py").read_text(encoding="utf-8")
    + r"""
import hashlib, json, os, pathlib, re, stat, sys
request = json.load(sys.stdin)
home = pathlib.Path(os.environ.get('HOME', ''))
root = pathlib.Path(request['root'])
user = request['home'] is not None
if user and str(home) != request['home']:
    raise SystemExit(2)
if user:
    for location in (root, home / '.gemini' / 'antigravity-cli'):
        if not location.resolve().is_relative_to(home.resolve()) or location.resolve() == home.resolve():
            raise SystemExit(3)

previous = {path: Placement(*row) for path, row in request['previous'].items()}
desired = {path: Placement(*row) for path, row in request['desired'].items()}
held = held_placements(previous, desired, frozenset(request['retain']))
observed = {}
available = request['bytes']
for spelling in dict.fromkeys((*previous, *desired)):
    path = pathlib.Path(spelling)
    try:
        info = path.lstat()
    except FileNotFoundError:
        observed[spelling] = None
        continue
    if not stat.S_ISREG(info.st_mode) or info.st_size > available:
        raise SystemExit(4)
    available -= info.st_size
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda: stream.read(65536), b''):
            digest.update(data)
    observed[spelling] = (digest.hexdigest(), stat.S_IMODE(info.st_mode))
plan = plan_files(previous, desired, observed, held, {})
retired = set(plan.retire)
published = set(plan.publish)
entries = request['entries']
kinds = {identity.split(':', 1)[0] for identity in entries.values()}
rejected = {}
unsafe = set()

def reject(kind, reason, unknown=False):
    for identity in entries.values():
        if identity.startswith(kind + ':'):
            rejected[identity] = reason
    if unknown:
        unsafe.add(kind)

def read_json(path):
    if not path.exists() and not path.is_symlink():
        return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError()
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError()
    return value

locations = [root]
if not user:
    workspace = pathlib.Path(request['workspace'])
    for anchor in (workspace, *workspace.parents):
        if anchor != workspace:
            locations.append(anchor / '.agents')
        for alias in ('.agent', '_agents', '_agent'):
            alternate = anchor / alias
            if alternate.exists() or alternate.is_symlink():
                for kind in kinds:
                    if (alternate / (kind + 's')).exists() or (alternate / (kind + 's.json')).exists():
                        reject(kind, 'Antigravity legacy discovery aliases require explicit native reconciliation.')
        standalone = anchor == workspace and not any((parent / '.git').exists() for parent in workspace.parents)
        if (anchor / '.git').exists() or standalone:
            try:
                personal = read_json(anchor / '.gemini' / 'config.json').get('personal_customization_dir')
                if personal:
                    for kind in kinds & {'skill', 'agent'}:
                        reject(kind, 'Antigravity repository personal customization directories '
                                     'require explicit native reconciliation.')
            except (OSError, ValueError, UnicodeError):
                for kind in kinds & {'skill', 'agent'}:
                    reject(kind, 'Antigravity repository discovery policy could not be read safely.', True)
            break

catalogs = []
for location in locations:
    for kind in kinds:
        folder = location / (kind + 's')
        try:
            if location.is_symlink() or folder.is_symlink():
                raise ValueError()
            manifest = read_json(location / (kind + 's.json'))
            if manifest.keys() - {'entries', 'inherits', 'exclude'}:
                raise ValueError()
            excluded = manifest.get('exclude', [])
            if not isinstance(excluded, list) or any(not isinstance(value, str) for value in excluded):
                raise ValueError()
            if manifest.get('entries') or manifest.get('inherits'):
                reject(kind, 'Antigravity discovery manifest entries/inheritance '
                             'require explicit native reconciliation.')
            for identity in entries.values():
                names = {value.removesuffix('.md') for value in excluded}
                if identity.startswith(kind + ':') and identity.split(':', 1)[1] in names:
                    rejected[identity] = 'Antigravity discovery manifest excludes this native name.'
            catalogs.append((kind, folder))
        except (OSError, ValueError, UnicodeError):
            reject(kind, 'Antigravity discovery policy could not be read safely.', True)
if user and 'skill' in kinds:
    catalogs += [('skill', home / '.gemini' / 'antigravity-cli' / 'skills'), ('skill', home / '.gemini' / 'skills')]

def native_name(path, fallback, required):
    if path.is_symlink() or not path.is_file():
        raise ValueError()
    with path.open('rb') as stream:
        first = stream.readline(65537)
        if first.strip() != b'---':
            raise ValueError()
        header = bytearray()
        while True:
            line = stream.readline(65537)
            if not line or len(header) + len(line) > 65536:
                raise ValueError()
            if line.strip() == b'---':
                break
            header.extend(line)
    fields = re.findall(r'^name:[ \t]*(.*)$', header.decode('utf-8'), re.M)
    if not fields:
        if required:
            raise ValueError()
        return fallback
    if len(fields) != 1:
        raise ValueError()
    value = fields[0].strip()
    if value.startswith('"'):
        value = json.loads(value)
    elif value.startswith("'") and value.endswith("'"):
        value = value[1:-1]
    else:
        value = value.split(' #', 1)[0].rstrip()
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', value) is None:
        raise ValueError()
    return value

inventory = {}
count = 0
for kind, folder in catalogs:
    if kind == 'rule':
        continue  # Native rules are cumulative, including equal basenames.
    try:
        if folder.is_symlink():
            raise ValueError()
        children = list(folder.iterdir()) if folder.exists() else []
        count += len(children)
        if count > 512:
            raise ValueError()
        for child in children:
            if child.is_symlink():
                raise ValueError()
            if kind == 'skill':
                entry = child / 'SKILL.md'
                if not child.is_dir() or not entry.exists():
                    continue
            else:
                entry = child / 'agent.md' if child.is_dir() else child
                if entry.suffix != '.md' or not entry.exists():
                    continue
            spelling = str(entry)
            if spelling in retired or spelling in published:
                continue
            name = native_name(entry, child.stem if kind == 'agent' else child.name, kind == 'agent')
            inventory.setdefault(kind + ':' + name, set()).add(spelling)
    except (OSError, ValueError, UnicodeError):
        reject(kind, 'Antigravity native catalog names could not be verified safely.', True)
for path, identity in entries.items():
    if path in published and not identity.startswith('rule:'):
        inventory.setdefault(identity, set()).add(path)
for path, identity in entries.items():
    if len(inventory.get(identity, ())) > 1:
        rejected[identity] = 'Another native Antigravity registration has the same skill or agent name.'
print('\nAGW_ANTIGRAVITY_DISCOVERY=' + json.dumps({'rejected': rejected, 'unsafe': sorted(unsafe)}))
"""
)


def check_discovery(
    invocation: UserSetupInvocation | WorkspaceSetupInvocation,
    application: ArtifactApplication,
    *,
    root: str,
) -> ArtifactApplication:
    """Validate proposed native entries against the guarded publication that will actually occur."""
    original = invocation.artifacts
    while True:
        roots = (invocation.home,) if isinstance(invocation, UserSetupInvocation) else (invocation.root,)
        group = "" if isinstance(invocation, UserSetupInvocation) else invocation.linux_group
        previous = () if invocation.prior is None else invocation.prior.artifact_files
        request = {
            "root": root,
            "home": invocation.home if isinstance(invocation, UserSetupInvocation) else None,
            "workspace": "" if isinstance(invocation, UserSetupInvocation) else invocation.root,
            "previous": publication.publication_placements(previous, roots=roots, group=group, root=False),
            "desired": publication.publication_placements(application.files, roots=roots, group=group, root=False),
            "entries": {
                file.path: file.native_identity
                for file in application.files
                if file.native_identity and (file.package_root is None or file.path.endswith("/SKILL.md"))
            },
            "retain": sorted(invocation.retain_artifact_origins),
            "bytes": DEFAULT_CAPTURE_LIMITS.total_bytes,
        }
        result = invocation.access.run(
            PythonProgram(
                _PROBE,
                stdin=Bytes(json.dumps(request).encode()),
                login=True,
                interactive=True,
                env=invocation.request_environment(),
                deadline=30,
            ),
            stdout=CaptureOutput(256 * 1024),
        )
        if result.require_completed(invocation.access.vm_name):
            raise ExternalError("Antigravity native discovery locations could not be verified safely.")
        try:
            lines = [
                line.removeprefix("AGW_ANTIGRAVITY_DISCOVERY=")
                for line in result.stdout.decode().splitlines()
                if line.startswith("AGW_ANTIGRAVITY_DISCOVERY=")
            ]
            observed = json.loads(lines[0]) if len(lines) == 1 else None
            if not isinstance(observed, dict):
                raise ValueError()
            rejected, unsafe = observed["rejected"], observed["unsafe"]
            if (
                not isinstance(rejected, dict)
                or any(not isinstance(key, str) or not isinstance(value, str) for key, value in rejected.items())
                or not isinstance(unsafe, list)
            ):
                raise ValueError()
        except (KeyError, ValueError, UnicodeError):
            raise ExternalError("Antigravity native discovery returned invalid observations.") from None
        if unsafe and any((file.native_identity or "").split(":", 1)[0] in unsafe for file in previous):
            raise ExternalError("Antigravity discovery policy is unavailable; existing artifact effects were retained.")
        origins = {origin for file in application.files if file.native_identity in rejected for origin in file.origins}
        if not origins:
            return application
        reasons = {
            origin: rejected[file.native_identity]
            for file in application.files
            if file.native_identity in rejected
            for origin in file.origins
        }
        for reason in dict.fromkeys(reasons.values()):
            invocation.report_incomplete(reason)
        application = replace(
            application,
            files=tuple(file for file in application.files if origins.isdisjoint(file.origins)),
            deferred=(
                *application.deferred,
                *(
                    ArtifactDeferral(
                        input_id=item.identity, destination="session", reason=reasons[item.origin_identity]
                    )
                    for item in original.items()
                    if item.origin_identity in origins
                ),
            ),
        )
