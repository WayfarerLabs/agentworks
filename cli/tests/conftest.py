"""Shared test fixtures."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sqlite3
import subprocess
import tempfile
from collections.abc import Callable, Generator, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from textwrap import dedent
from types import SimpleNamespace
from typing import TYPE_CHECKING, Protocol

import pytest
import yaml

from agentworks.artifacts.declarations import ArtifactsConfig
from agentworks.db import Database
from agentworks.execution.trust import TrustBinding, TrustMode
from agentworks.manifests.envelope import API_VERSION
from agentworks.manifests.loader import RESOURCES_DIRNAME
from agentworks.output import Role, StatusStyle, Target, _render_header
from agentworks.resources.registry import Registry
from agentworks.schema import CapabilityBlock
from tests.secret_target_support import authored_target
from tests.ssh_fixtures import write_test_ssh_keypair

if TYPE_CHECKING:
    from agentworks.db import VMRow
    from agentworks.execution.results import Result
    from agentworks.sessions.multi_console import ConsoleAccess
    from agentworks.sessions.tmux import RunCommand
    from tests.vm_access_support import AccessRecorder, Call, RecordingVMAccess

# The orchestrated-command suites' shared fixture trio (proxmox
# section, make_config, resolve_counter) lives in its own module so it
# reads as the suites' vocabulary rather than universal machinery.
pytest_plugins = ["tests.orchestrated_fixtures"]


def _os_symlinks_available() -> bool:
    """Probe whether this host can create OS symlinks.

    Windows without Developer Mode (or the SeCreateSymbolicLink privilege)
    raises OSError (WinError 1314) from os.symlink, and some environments lack
    the call entirely. Tests that exercise real symlink behavior skip where it
    is unavailable rather than fail on a host limitation.
    """
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "target"
        target.write_text("probe")
        link = Path(tmp) / "link"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            return False
        return True


requires_symlinks = pytest.mark.skipif(
    not _os_symlinks_available(),
    reason="requires OS symlink support (Windows needs Developer Mode)",
)


# Gate for tests that spawn a POSIX ``sh``/``bash`` to model the Unix target a
# probe or guest payload runs against: ``bash -n`` syntax checks, ``bash -c`` /
# ``bash -lc`` wrapping, heredocs, and ``2>/dev/null`` stream handling. Most
# resolve the shell by name; the marker gates on ``/bin/sh`` presence purely as
# a host proxy. Windows has no ``/bin/sh`` (git-bash installs its shell
# elsewhere and cannot honor the POSIX chmod/exec the scripts use), and
# Git-for-Windows' bash diverges from the Unix target on exactly these
# constructs, so these skip there rather than fail. Linux CI still runs each one.
requires_posix_shell = pytest.mark.skipif(
    not Path("/bin/sh").exists(),
    reason="requires a POSIX shell (skipped on the Windows controller)",
)


@pytest.fixture
def bash_completion(tmp_path: Path) -> tuple[str, Path]:
    """Check the actual Bash and standard loader used by supported completion controls."""
    shell = shutil.which("bash")
    if shell is None:
        pytest.skip("requires Bash")
    loader = next(
        (
            path
            for path in (Path("/usr/share/bash-completion/bash_completion"), Path("/etc/bash_completion"))
            if path.is_file()
        ),
        None,
    )
    if loader is None:
        pytest.skip("requires the standard bash-completion loader")
    capability = subprocess.run(
        [
            shell,
            "--noprofile",
            "--norc",
            "-c",
            'type compopt >/dev/null && source "$1" && declare -F _init_completion',
            "bash",
            str(loader),
        ],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path)},
        capture_output=True,
        check=False,
        timeout=10,
    )
    if capability.returncode:
        pytest.skip("requires compopt and the standard bash-completion loader")
    return shell, loader


def current_user_name() -> str:
    """This process's account name from the passwd database, as a socket's owner reads.

    ``pwd`` is POSIX-only, so it is imported here: a module importing it at
    top level fails to collect on the Windows controller, even when every
    test in it is skipped there.
    """
    import pwd

    return pwd.getpwuid(os.getuid()).pw_name


class _Terminal(io.StringIO):
    """A text stream that reports itself as a terminal."""

    def isatty(self) -> bool:
        return True


def pretend_windows_console(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make this process look like a Windows one whose stdin and stdout are the console."""
    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr("sys.stdin", _Terminal())
    monkeypatch.setattr("sys.stdout", _Terminal())


@pytest.fixture(scope="session", autouse=True)
def _isolate_operation_logs(tmp_path_factory: pytest.TempPathFactory) -> Generator[None, None, None]:
    """Keep default operation logs in this worker's temporary directory."""
    from agentworks.execution import oplog

    prior = oplog.LOG_DIR
    log_dir = tmp_path_factory.getbasetemp() / "operation-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    oplog.LOG_DIR = log_dir
    try:
        yield
    finally:
        oplog.LOG_DIR = prior


@pytest.fixture(scope="session", autouse=True)
def _isolate_ssh_config_rebuild_lock(tmp_path_factory: pytest.TempPathFactory) -> Generator[None, None, None]:
    """Keep the SSH config rebuild lock in this worker's temporary directory."""
    from agentworks import ssh_config_lock

    prior = ssh_config_lock.LOCK_PATH
    ssh_config_lock.LOCK_PATH = tmp_path_factory.getbasetemp() / "locks" / "ssh-config"
    try:
        yield
    finally:
        ssh_config_lock.LOCK_PATH = prior


@pytest.fixture(scope="session")
def file_lock_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The guest file program's VM-wide lock for programs this worker runs on this machine."""
    directory = tmp_path_factory.getbasetemp() / "file-lock"
    directory.mkdir(exist_ok=True)
    return directory / "agentworks-files.lock"


@pytest.fixture(scope="session")
def _file_program_with_private_lock(file_lock_path: Path) -> str:
    from agentworks.execution import file_program, files

    source = files.program_source()
    declaration = f'LOCK_PATH = "{file_program.LOCK_PATH}"'
    if source.count(declaration) != 1:
        raise RuntimeError(f"the file program no longer declares {declaration}; update this fixture")
    return source.replace(declaration, f'LOCK_PATH = "{file_lock_path}"')


@pytest.fixture(autouse=True)
def _private_file_lock(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Send the file program with its lock at :func:`file_lock_path` in every non-integration test.

    The L and S lanes and ``run_file_program_locally`` run the program on this
    machine, where the VM's lock path is the host's own ``/run/lock``.
    Integration tests reach a VM and keep its real lock.
    """
    if request.node.get_closest_marker("integration") is not None:
        return
    from agentworks.execution import files

    source = request.getfixturevalue("_file_program_with_private_lock")
    monkeypatch.setattr(files, "program_source", lambda: source)


# ---------------------------------------------------------------------------
# Resource manifest authoring
#
# config.toml is settings-only now (ADR 0022); resources are declared in
# ``resources/*.yaml`` manifests beside it. Roughly 28 test files already
# author those manifests inline (mkdir a ``resources/`` dir, write an
# enveloped YAML document); this is the shared form of that pattern, so a
# fixture only varies the kind, name, and spec.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ManifestDoc:
    """One resource-manifest document, in structured form.

    The envelope boilerplate (``apiVersion`` / ``kind`` / ``metadata``) is
    identical for every document, so a test only varies the resource
    ``kind``, its ``name``, the ``spec`` mapping, and an optional
    ``description`` (which belongs in ``metadata``, never in ``spec``).
    :func:`write_manifests` renders these into the ``resources/`` dir the
    framework auto-loads operator manifests from (``RESOURCES_DIRNAME``).
    """

    kind: str
    name: str
    spec: dict[str, object] = field(default_factory=dict)
    description: str | None = None


def render_manifest(doc: ManifestDoc | str) -> str:
    """Render one manifest document to YAML text.

    A :class:`ManifestDoc` is wrapped in the standard envelope; a raw
    string is dedented and returned unchanged, the escape hatch for tests
    that must author malformed or otherwise hand-shaped YAML.
    """
    if isinstance(doc, str):
        return dedent(doc)
    metadata: dict[str, object] = {"name": doc.name}
    if doc.description is not None:
        metadata["description"] = doc.description
    envelope = {
        "apiVersion": API_VERSION,
        "kind": doc.kind,
        "metadata": metadata,
        "spec": doc.spec,
    }
    return yaml.safe_dump(envelope, sort_keys=False)


def write_manifests(
    config_dir: Path,
    *docs: ManifestDoc | str,
    filename: str = "resources.yaml",
) -> Path:
    """Write resource manifests into ``<config_dir>/resources/`` and return
    that directory.

    Multiple ``docs`` are written as one multi-document YAML stream in
    ``filename``; call again with a distinct ``filename`` to spread
    declarations across files (e.g. to exercise load ordering, or to sit an
    unreadable file beside a good one).
    """
    resources_dir = config_dir / RESOURCES_DIRNAME
    resources_dir.mkdir(parents=True, exist_ok=True)
    stream = "---\n".join(render_manifest(doc) for doc in docs)
    (resources_dir / filename).write_text(stream)
    return resources_dir


def write_cfg(
    config_dir: Path,
    *manifests: ManifestDoc | str,
    settings: str = "",
    filename: str = "config.toml",
) -> Path:
    """Write a loadable settings-only config into ``config_dir``, with its
    ``resources/`` manifests beside it, and return the config path.

    The operator keypair is written here rather than taken as a parameter:
    ``load_config`` requires the two paths to exist and nothing reads their
    contents, so every caller wanted the same two throwaway files. A test
    that cares what is IN a key writes its own and points ``settings`` at
    it.

    ``settings`` is settings-only TOML appended after the ``[operator]``
    block (``[secret_config]``, ``[plugins]``, and so on). Resource
    declarations are ``manifests``, never settings: config.toml carries no
    resource declarations (ADR 0022).
    """
    pub = config_dir / "id.pub"
    priv = config_dir / "id"
    write_test_ssh_keypair(priv)
    path = config_dir / filename
    path.write_text(
        dedent(f"""\
        [operator]
        ssh_public_key = "{pub.as_posix()}"
        ssh_private_key = "{priv.as_posix()}"

        """)
        + dedent(settings),
    )
    if manifests:
        write_manifests(config_dir, *manifests)
    return path


@pytest.fixture(autouse=True)
def _restore_agw_debug() -> Generator[None, None, None]:
    """Snapshot and restore ``AGW_DEBUG`` around every test.

    A test that drives the CLI with ``--debug`` mirrors the flag into the
    ``AGW_DEBUG`` env var (see ``cli/_app.py`` ``_mirror_debug_to_env``,
    called from the root Typer callback), a process-global mutation pytest
    does not undo on its own. Without this,
    such a test would leak ``AGW_DEBUG=1`` into every later test in the
    process. That env var is the propagation vector for debug state: the CLI
    re-seeds its internal ``_debug`` flag from ``AGW_DEBUG`` on every
    invocation, and the azure-identity logger suppression reads it directly, so
    a leaked value would silently flip debug-gated behavior in later tests.
    Restoring it here keeps that contained.
    """
    had = "AGW_DEBUG" in os.environ
    prior = os.environ.get("AGW_DEBUG", "")
    try:
        yield
    finally:
        if had:
            os.environ["AGW_DEBUG"] = prior
        else:
            os.environ.pop("AGW_DEBUG", None)


@pytest.fixture(autouse=True)
def _reset_cli_request_flags() -> Generator[None, None, None]:
    """Keep process-global CLI request flags isolated between tests.

    A real CLI process handles one invocation, but ``CliRunner`` exercises
    several invocations in one pytest worker. The root callback seeds these
    flags for each invocation, so a test ending with either flag enabled must
    not affect a later test that calls the output layer directly.
    """
    from agentworks import output

    output.set_non_interactive(False)
    output.set_suppress_deprecations(False)
    output.reset_warning_scope()
    try:
        yield
    finally:
        output.set_non_interactive(False)
        output.set_suppress_deprecations(False)
        output.reset_warning_scope()


@pytest.fixture(autouse=True)
def _isolate_network_latency(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no network-latency allowance, whatever the developer's shell sets.

    The root callback seeds the allowance from the environment on each
    ``CliRunner`` invocation, so the variable is removed and the seeded value
    is restored after the test.
    """
    from agentworks import network_latency

    monkeypatch.delenv(network_latency.VARIABLE, raising=False)
    monkeypatch.setattr(network_latency, "_allowance", 0.0)


@pytest.fixture(autouse=True)
def _isolate_inherited_aw_secrets(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Remove conventional host secrets from each non-integration test.

    Integration-marked tests intentionally retain injected live credentials. This
    covers the ``AW_SECRET_*`` convention only, not arbitrary environment names an
    operator mapping may select. Tests may establish their own values with
    ``monkeypatch`` after this autouse fixture runs.
    """
    if request.node.get_closest_marker("integration") is not None:
        return
    for name in tuple(os.environ):
        if name.startswith("AW_SECRET_"):
            monkeypatch.delenv(name, raising=False)
    # And those an earlier test's run of the entry point withheld.
    from agentworks.capabilities.secret_backend import env_var

    monkeypatch.setattr(env_var, "_withheld", {})


@pytest.fixture
def db(tmp_path: Path) -> Generator[Database, None, None]:
    """Provide a fresh database for each test, closed automatically."""
    database = Database(tmp_path / "test.db")
    yield database
    database.close()


@contextmanager
def held_exclusive_lock(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on `path` for the with-block's duration,
    blocking every other reader and writer. Used to synthesize a busy
    database for tests, shared across test modules so each does not carry
    its own copy of the lock/rollback/close idiom.

    `PRAGMA locking_mode = EXCLUSIVE` before `BEGIN EXCLUSIVE` is what
    makes this reliably block a new reader in WAL mode, not only in
    rollback-journal mode: WAL's ordinary MVCC design otherwise lets a new
    reader see a stable snapshot even while another connection holds
    `BEGIN EXCLUSIVE`, but this is the same lock class SQLite itself takes
    during WAL recovery and checkpoint restart, so it is reachable on a
    real always-WAL state database, not just a synthetic rollback one."""
    locker = sqlite3.connect(path)
    locker.execute("PRAGMA locking_mode = EXCLUSIVE")
    locker.execute("BEGIN EXCLUSIVE")
    try:
        yield
    finally:
        locker.rollback()
        locker.close()


# ---------------------------------------------------------------------------
# Output capturing
# ---------------------------------------------------------------------------


@dataclass
class _CapturedProgress:
    label: str
    updates: list[tuple[int | None, str | None]] = field(default_factory=list)
    completed: bool = False
    done_message: str | None = None

    def update(self, current: int | None = None, message: str | None = None) -> None:
        self.updates.append((current, message))

    def done(self, message: str | None = None) -> None:
        self.completed = True
        self.done_message = message


@dataclass(frozen=True)
class CapturedLine:
    role: Role
    level: int
    message: str
    target: Target | None
    batch: bool


@dataclass
class CapturedOutput:
    """All output captured during a test."""

    emissions: list[CapturedLine] = field(default_factory=list)
    phase_fragments: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)
    detail: list[str] = field(default_factory=list)
    notices: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    progress_items: list[_CapturedProgress] = field(default_factory=list)
    confirm_response: bool = True  # what confirm() returns in tests
    choose_response: int = 0  # what choose() returns in tests
    prompt_response: str = "test-value"  # what prompt() returns in tests
    secret_response: str = "test-secret"  # what prompt_secret() returns in tests

    @property
    def lines(self) -> list[tuple[Role, int, str]]:
        return [(line.role, line.level, line.message) for line in self.emissions]


class _TestHandler:
    def __init__(self, captured: CapturedOutput) -> None:
        self._captured = captured

    def emit(self, role: Role, message: str, level: int, *, target: Target | None = None, batch: bool = False) -> None:
        self._captured.emissions.append(CapturedLine(role, level, message, target, batch))
        # Mirror into the legacy message lists so existing substring
        # assertions keep working. RESULT joins info so "final line"
        # checks still find the closing message. HEADER mirrors its
        # rendered form (e.g. "=== Preflight ===") into info so existing
        # phase()-header assertions keep passing until those call sites
        # move to section() (Phases 3-4); new tests read .lines instead.
        if role in (Role.BODY, Role.RESULT):
            self._captured.info.append(message)
        elif role is Role.HEADER:
            self._captured.info.append(_render_header(message, level))
        elif role is Role.DETAIL:
            self._captured.detail.append(message)
        elif role is Role.NOTICE:
            self._captured.notices.append(message)
        elif role is Role.WARNING:
            self._captured.warnings.append(message)

    def phase_fragment(self, text: str) -> None:
        self._captured.phase_fragments.append(text)

    def style_status(self, text: str, style: StatusStyle) -> str:
        # The test handler never colorizes: tests assert on plain text.
        return text

    def confirm(self, message: str, level: int, default: bool = False) -> bool:
        return self._captured.confirm_response

    def choose(self, message: str, options: list[str], level: int) -> int:
        return self._captured.choose_response

    def pause(self, message: str, level: int) -> None:
        pass  # no-op in tests

    def prompt(self, label: str, level: int, default: str | None = None) -> str:
        return self._captured.prompt_response

    def prompt_secret(self, label: str, level: int, hint: str | None = None) -> str:
        return self._captured.secret_response

    def progress(self, label: str, level: int, total: int | None = None) -> _CapturedProgress:
        p = _CapturedProgress(label=label)
        self._captured.progress_items.append(p)
        return p


@pytest.fixture
def captured_output() -> Generator[CapturedOutput, None, None]:
    """Capture all output emitted via agentworks.output.

    Usage::

        def test_something(captured_output):
            do_something()
            assert any("expected" in m for m in captured_output.info)
            assert len(captured_output.warnings) == 0
    """
    from agentworks import output
    from agentworks.output import get_handler, set_handler

    previous = get_handler()
    captured = CapturedOutput()
    set_handler(_TestHandler(captured))
    yield captured
    set_handler(previous)
    # Defense in depth: a test cannot leak a section level into the next,
    # even though section()'s reset-token discipline already prevents it.
    output._level.set(0)


@pytest.fixture
def warnings(captured_output: CapturedOutput) -> Generator[list[str], None, None]:
    """Capture warnings emitted via ``agentworks.output.warn``.

    Convenience wrapper for tests that only care about warnings.
    Reuses ``captured_output`` so both fixtures can coexist safely.
    """
    yield captured_output.warnings


# ---------------------------------------------------------------------------
# Fake guest (named-console and session tests)
#
# Several test modules drive the console and session layers against a stand-in
# guest that answers each request a recording access is asked, from its
# command line, rather than running it on a VM. Defined here so all test files
# that import the classes (or use the fixture) share the same implementation.
# ---------------------------------------------------------------------------


class _FakeResult:
    """What a guest command printed and exited with, as a test scripts it."""

    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def result(self) -> Result:
        """This as the completed ``Result`` a recording access returns."""
        from agentworks.execution.results import Completed, Result

        return Result(Completed(self.returncode), self.stdout.encode(), self.stderr.encode())


class _SupportsDispatch(Protocol):
    """The one method ``_ScriptedGuest`` needs from a stateful tmux model.

    Typed as a Protocol (rather than importing ``tests._tmux_model.TmuxModel``)
    because that module imports ``_FakeResult`` from here; a concrete import
    the other way would be circular. ``TmuxModel`` satisfies it structurally.
    """

    def dispatch(self, command: str) -> _FakeResult: ...


class _ScriptedGuest:
    """The guest a test's recording accesses reach: it answers each request from its command line.

    ``answer`` is a ``RecordingVMAccess`` answer (``install_scripted_guest``
    installs it for every access): a ``Command``'s line is ``shlex.join`` of
    its argv and a ``Script``'s is its source. ``commands`` records every
    line in order, and ``recorder`` is the access recorder, whose calls hold
    the typed requests, parks included.

    Supports a per-test override map that lets us simulate (e.g.)
    `has-session` returning nonzero on first probe. Optionally stateful: pass
    a ``model`` (a ``tests._tmux_model.TmuxModel``) and it answers from live
    tmux state instead of a fixed default. Resolution order is override map
    first, then the model, then default-OK, so a test can still force a
    specific failure (e.g. "make this one split-window fail") on top of an
    otherwise stateful guest.
    """

    def __init__(
        self,
        responses: dict[str, _FakeResult] | None = None,
        *,
        model: _SupportsDispatch | None = None,
    ) -> None:
        self.commands: list[str] = []
        # Substring -> response. First matching substring wins; default = ok.
        self.responses = responses or {}
        self.model = model
        self.recorder: AccessRecorder | None = None

    def dispatch(self, command: str) -> _FakeResult:
        """Record ``command`` and return what the guest answers for it."""
        from tests._runtime_probes import framed_runtime_result

        self.commands.append(command)
        for needle, response in self.responses.items():
            if needle in command:
                return framed_runtime_result(command, response)
        if self.model is not None:
            return self.model.dispatch(command)
        return framed_runtime_result(command, _FakeResult())

    def answer(self, call: Call) -> Result | None:
        """Answer a ``Command`` or ``Script`` from its command line; ``None`` for a command check and anything else."""
        from tests.vm_access_support import command_line, is_command_check

        line = command_line(call.request)
        return None if line is None or is_command_check(call.request) else self.dispatch(line).result()

    def admin(self) -> RecordingVMAccess:
        """The admin's recording access, whose requests this guest answers."""
        assert self.recorder is not None
        return self.recorder.access()

    def run_command(self) -> RunCommand:
        """The admin's tmux ``RunCommand``, as the console modules build it, for a helper that takes one."""
        from agentworks.sessions.tmux import access_run_command

        return access_run_command(self.admin(), deadline=None, elevated=False)

    def console_access(self, vm: VMRow, agents: dict[str, str] | None = None) -> ConsoleAccess:
        """A console operation's accesses on ``vm``: the admin's and, unchecked, ``agents``' (Linux user to name)."""
        from agentworks.execution.access import Agent
        from agentworks.sessions.multi_console import ConsoleAccess

        assert self.recorder is not None
        accesses = {user: self.recorder.access(Agent(name, user)) for user, name in (agents or {}).items()}
        return ConsoleAccess(vm, None, self.admin(), accesses)  # type: ignore[arg-type]

    def parks(self) -> list[Call]:
        """Every ``park`` the test's accesses were asked, in order."""
        assert self.recorder is not None
        return [call for call in self.recorder.calls if call.operation == "park"]

    def attaches(self) -> list[Call]:
        """Every ``attach`` the test's accesses were asked, in order."""
        assert self.recorder is not None
        return [call for call in self.recorder.calls if call.operation == "attach"]


class _StubPlatform:
    """Minimal bound-platform stand-in for the vm-sites gates.

    ``vm_active`` is a no-op hold and ``status`` reports RUNNING so the
    gate proceeds without shelling out (the gate's real fast path,
    ``confirmed_active`` / ``_is_tailscale_reachable``, runs
    ``tailscale ping``).
    """

    name = "stub"
    native_shell_unavailable_hint = None

    def preflight(self, ctx: object) -> None:
        return None

    def runup(self, ctx: object) -> None:
        return None

    def vm_active(self, vm: object, *, config: object | None = None) -> AbstractContextManager[None]:
        return contextlib.nullcontext()

    def status(self, vm: object, ctx: object) -> object:
        from agentworks.db import VMStatus

        return VMStatus.RUNNING

    def close_provisioning_access(self, vm: object, ctx: object) -> None:
        return None


def publish_all_platforms(registry: object) -> None:
    """Publish every installed platform's capability row, bypassing the
    host-support gate. For registry-shape tests that need the full
    four-platform graph regardless of the test host's OS."""
    from agentworks.capabilities.vm_platform import (
        VM_PLATFORM_REGISTRY,
        VMPlatformEntry,
    )
    from agentworks.resources import Origin

    origin = Origin.built_in(source="tests.conftest")
    for name, cls in VM_PLATFORM_REGISTRY.items():
        registry.add(  # type: ignore[attr-defined]
            "vm-platform",
            name,
            VMPlatformEntry(name=name, description=cls.description),
            origin,
        )


def stub_platform_support(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every platform (and every site bound to one) report
    supported and enabled, regardless of the test host's OS and
    tooling.

    Platform capability rows publish unconditionally (R13), but their
    readiness is host-gated for real (wsl2 is not-ready off Windows) and
    sites are not-ready for real (lima-local needs a local limactl), so
    tests that want the full four-platform graph READY must opt out of the
    host's actual state. Tests OF the readiness model itself patch the
    individual methods instead.
    """
    from agentworks.capabilities.vm_platform import VM_PLATFORM_REGISTRY
    from agentworks.resources.graph import Readiness

    for cls in VM_PLATFORM_REGISTRY.values():
        monkeypatch.setattr(cls, "unsupported_reason", classmethod(lambda c: None))
        monkeypatch.setattr(cls, "not_ready", classmethod(lambda c, config: Readiness.ready()))


def pin_wsl2_unsupported(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the wsl2 platform unsupported so orchestrated site resolution is
    host-independent. wsl2 is genuinely host-ready on a Windows test host but
    not on Linux, so a test resolving a single site otherwise sees "multiple
    sites are ready (lima-local, wsl2)" on Windows only."""
    from agentworks.capabilities.vm_platform.wsl2 import WSL2Platform

    monkeypatch.setattr(WSL2Platform, "unsupported_reason", classmethod(lambda c: "not this host"))


def windows_home_env(home: Path) -> dict[str, str]:
    """Env pairs that point ``Path.home()`` / ``expanduser`` at ``home`` on
    every platform: ``HOME`` governs POSIX; ``USERPROFILE`` and
    ``HOMEDRIVE`` + ``HOMEPATH`` govern Windows. Returned as pairs so a caller
    applies them however it needs (``monkeypatch.setenv`` or a subprocess env
    dict)."""
    drive, tail = os.path.splitdrive(str(home))
    return {"HOME": str(home), "USERPROFILE": str(home), "HOMEDRIVE": drive, "HOMEPATH": tail}


def isolate_home(monkeypatch: pytest.MonkeyPatch, home: Path) -> Path:
    """Create ``home`` and point ``Path.home()`` / ``expanduser`` at it for the rest of the test.

    For a test that runs a command which writes under the operator's home
    (the managed ``~/.ssh/config`` sync, say), so the write lands in the
    test's tmp directory instead of the real home."""
    home.mkdir(parents=True, exist_ok=True)
    for name, value in windows_home_env(home).items():
        monkeypatch.setenv(name, value)
    return home


def normalize_lf(data: bytes) -> bytes:
    """Normalize the platform newline to LF for a human-output byte compare.

    Human output goes through ``print()``, so on Windows it carries CRLF while
    the authored expectations are written with LF. The machine (JSON) path is
    unaffected: it writes LF straight to stdout's binary buffer."""
    return data.replace(b"\r\n", b"\n")


def change_after_probe(monkeypatch: pytest.MonkeyPatch, change: Callable[[], object]) -> list[object]:
    """Run ``change`` once, right after the command's first lock probe, as another command between probe and lock would.

    Every module that imported ``probe_locks`` sees the wrapper. Returns a
    list that records the change once it ran.
    """
    import sys

    from agentworks import native_locks

    original = native_locks.probe_locks
    ran: list[object] = []

    def probe_then_change(*args: object, **kwargs: object) -> None:
        original(*args, **kwargs)  # type: ignore[arg-type]
        if not ran:
            ran.append(change())

    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "probe_locks", None) is original:
            monkeypatch.setattr(module, "probe_locks", probe_then_change)
    return ran


class LockingNode:
    """A stand-in live VM node for a VM row: its ``row``, and :class:`LiveVMNode`'s own ``locked`` and ``held``.

    Attributes given at construction add whatever else the command under
    test reaches through the node (its ``site``, say).
    """

    from agentworks.vms.nodes import LiveVMNode as _LiveVMNode

    locked = _LiveVMNode.locked
    held = _LiveVMNode.held

    def __init__(self, db: Database, vm: VMRow, **attributes: object) -> None:
        self._db = db
        self._held = None
        self.row = vm
        for name, value in attributes.items():
            setattr(self, name, value)


def locking_node(db: Database, vm: VMRow, **attributes: object) -> LockingNode:
    """A :class:`LockingNode` for ``vm``, taking the real lock sets ``locked`` asks for."""
    return LockingNode(db, vm, **attributes)


def admitting_boundary(
    db: Database, _config: object, _registry: object, vm: VMRow, **_kwargs: object
) -> contextlib.AbstractContextManager[tuple[object, SimpleNamespace, None]]:
    """A stand-in for ``gated_vm_boundary`` that opens no gate and admits ``vm`` as it was read.

    It yields the boundary's shape: a node whose ``row`` is the admitted VM
    row, which a command compares again under its lock set, a resolver that
    resolved nothing, and no context.
    """
    return contextlib.nullcontext((locking_node(db, vm), SimpleNamespace(values={}), None))


def stub_vm_gates(monkeypatch: pytest.MonkeyPatch) -> _StubPlatform:
    """Stub the orchestrated activation gate so tests that exercise
    transport / rollback / env plumbing neither construct real platforms
    nor shell out to Tailscale.

    Three seams: the node factories bind their platform through
    ``resolve_site`` (the only constructor of platform instances), the
    activation gate's fast path probes Tailscale reachability, and
    prepared activation waits for the VM to answer over SSH. Stub all
    three so the gate fast-paths, activation answers at once, and holds
    go through the stub platform's no-op ``vm_active``. Returns the stub
    platform for assertions.
    """
    platform = _StubPlatform()

    def _fake_resolve_site(name: object, registry: object) -> _StubPlatform:
        return platform

    monkeypatch.setattr("agentworks.vms.sites.resolve_site", _fake_resolve_site)
    monkeypatch.setattr("agentworks.vms.manager._is_tailscale_reachable", lambda host: True)
    monkeypatch.setattr("agentworks.vms.manager._await_tailnet", lambda *args, **kwargs: None)
    stub_vm_ssh_identity(monkeypatch)
    return platform


def stub_vm_ssh_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the applied SSH precondition in tests focused on later VM work."""
    monkeypatch.setattr("agentworks.vms.manager.require_vm_ssh_boundary", lambda *args, **kwargs: None)
    monkeypatch.setattr("agentworks.vms.manager.boundary.require_vm_ssh_boundary", lambda *args, **kwargs: None)


def install_scripted_guest(monkeypatch: pytest.MonkeyPatch, guest: _ScriptedGuest) -> _ScriptedGuest:
    """Answer every ``VMAccess`` request from ``guest`` and stub the VM gates.

    Shared by the ``scripted_guest`` fixture (stateless) and the
    ``console_guest_factory`` fixture (stateful, model-backed), so both
    install the same seams and gate stubs. ``execution.vm_access`` builds
    recording accesses (``vm_access_support.route_vm_access_to_guest``) whose
    requests ``guest`` answers, every identity's alike; a required-command
    check finds its command. Returns ``guest`` for the caller to keep a
    reference.
    """
    from tests.vm_access_support import route_vm_access_to_guest

    # Late-bound, so a test that replaces ``guest.answer`` is answered by its replacement.
    guest.recorder = route_vm_access_to_guest(monkeypatch, lambda call: guest.answer(call))
    stub_vm_gates(monkeypatch)
    return guest


@pytest.fixture
def scripted_guest(monkeypatch: pytest.MonkeyPatch) -> _ScriptedGuest:
    """Install a stateless ``_ScriptedGuest`` that answers every ``VMAccess`` request, and stub the VM gates."""
    return install_scripted_guest(monkeypatch, _ScriptedGuest())


@pytest.fixture
def console_guest_factory(monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201 - returns a local factory
    """Return a factory that installs a stateful, model-backed ``_ScriptedGuest``.

    Usage::

        def test_x(db, console_guest_factory):
            model = TmuxModel()
            model.seed_session("aw-console-con", "a", pane_tags=(None, 0))
            guest = console_guest_factory(model)
            restore_session(db, _StubConfig(), console_name="con", session_name="a")
            assert model.has_session("aw-console-con")

    The installed guest answers through the same access seam and gate stubs
    as ``scripted_guest``; ``responses`` still layers per-test overrides
    on top of the model (override map wins), so a test can force one command
    to fail while the rest stay stateful.
    """

    def _make(
        model: _SupportsDispatch | None = None, responses: dict[str, _FakeResult] | None = None
    ) -> _ScriptedGuest:
        return install_scripted_guest(monkeypatch, _ScriptedGuest(responses=responses, model=model))

    return _make


class _StubSessionTemplate:
    """Minimal stand-in for ``ResolvedSessionTemplate`` used by the helper below.

    Carries the ``(harness_integration, harness_integration_config)`` pair the
    session-node factory builds the harness integration from: the default is
    the ``shell`` integration with an empty config (a plain login shell)."""

    name = "default"
    harness_integration = "shell"
    artifacts = ArtifactsConfig()
    harness_integration_config: dict[str, object] = {}  # noqa: RUF012 - mutable class attr is fine for a stub
    env: dict[str, str] = {}  # noqa: RUF012 - mutable class attr is fine for a stub
    features: dict[str, object] = {}  # noqa: RUF012 - mutable class attr is fine for a stub


def empty_secret_target(label: str = "test"):  # noqa: ANN201 - test helper
    """A real, empty ``SecretTarget``: the stub for the env-chain seam.

    The orchestrated session commands register their env target on the
    operation's REAL resolver (``register_targets``), so a bare ``None``
    or sentinel object no longer survives the seam; an empty target
    walks the same code with zero referenced secrets.
    """

    return authored_target(vm={}, label=label)


def stub_session_resolvers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the session-template, env, and eager-resolve helpers in
    ``sessions.manager``.

    Several tests construct a ``SimpleNamespace`` config that omits the
    ``vm_templates`` / ``agent_templates`` attributes (and can't publish
    the registry rows) the real resolvers read. Patching the resolvers
    themselves keeps those tests scope-correct (they exercise rollback /
    transport plumbing, not env composition) without expanding the fake
    config.

    Also stubs the Phase 6 eager-prompting orchestration: ``create_session``
    and ``restart_session`` call ``_session_secret_target`` +
    ``resolve_for_command`` before the first mutation. Tests that don't
    care about secret resolution patch both out.
    """
    from agentworks.resources.inheritance import LayeredResolution
    from agentworks.sessions import manager as session_manager

    monkeypatch.setattr(session_manager, "_resolve_template", lambda *a, **k: _StubSessionTemplate())
    monkeypatch.setattr(
        "agentworks.sessions.templates.resolve_template_with_provenance",
        lambda *a, **k: LayeredResolution(_StubSessionTemplate(), {}),
    )
    monkeypatch.setattr(session_manager, "_resolve_session_env", lambda *a, **k: {})
    monkeypatch.setattr(session_manager, "_session_secret_target", lambda *a, **k: empty_secret_target())
    monkeypatch.setattr(
        session_manager,
        "_session_secret_target_pre_create",
        lambda *a, **k: empty_secret_target(),
    )
    # ``resolve_for_command`` is imported locally inside create_session /
    # restart_session, so patch its module-level home; the import inside
    # the function picks up the patched version.
    monkeypatch.setattr("agentworks.secrets.resolve_for_command", lambda *a, **k: {})


#: The minimum config each platform needs to VALIDATE, for the built-in
#: same-named sites ``_StubRegistry`` serves below.
#:
#: Only platforms with a required field appear: lima's ``placement`` says
#: where limactl runs, and it is required precisely so that no site can
#: leave its execution mechanism unsaid, stub sites included. wsl2 takes
#: no configuration, and the cloud platforms' sites are never served here
#: (a stubbed VM's site is a local one).
_STUB_PLATFORM_CONFIG: dict[str, dict[str, object]] = {"lima": {"placement": {"mode": "local"}}}


class _StubRegistry:
    """Registry test double serving the consumer read surface from a
    (possibly ``SimpleNamespace``) config.

    The Phase 1 consumer repoint (resource-manifests SDD) routed all
    resource reads through Registry queries (``lookup`` /
    ``iter_kind`` / ``iter_kind_items``, usually via
    ``agentworks.resources.access``). Tests that fabricate minimal
    namespace configs can't feed the real ``build_registry`` (no
    ``publish_to``, rows aren't dataclasses), so this double answers
    the same queries straight off the config's attributes, falling
    back to real code-default singletons where the fake omits them.
    """

    _KIND_ATTRS = {
        "secret": "secrets",
        "artifact-bundle": "artifact_bundles",
        "vm-template": "vm_templates",
        "agent-template": "agent_templates",
        "workspace-template": "workspace_templates",
        "session-template": "session_templates",
        "git-credential": "git_credentials",
        "apt-source": "apt_sources",
        "apt-package": "apt_packages",
        "system-install-command": "system_install_commands",
        "user-install-command": "user_install_commands",
    }

    def __init__(
        self,
        config: object,
        manifests: object | None = None,
        *,
        warn: bool = True,
        probe_host_readiness: bool = True,
        include_live_resources: bool = True,
        live_database: object | None = None,
        pending_publishers: tuple[object, ...] = (),
    ) -> None:
        del manifests, warn, probe_host_readiness, include_live_resources, live_database
        self._config = config
        self._live_resources: dict[tuple[str, str], object] = {}
        for publisher in pending_publishers:
            assert callable(publisher)
            publisher(self)

    def add_live(self, resource: object) -> None:
        key = (resource.kind, resource.name)  # type: ignore[attr-defined]
        if key in self._live_resources:
            raise AssertionError(f"duplicate live-resource publication: {key[0]}/{key[1]}")
        self._live_resources[key] = resource

    def _kind_dict(self, kind: str) -> dict[str, object]:
        attr = self._KIND_ATTRS.get(kind)
        if attr is None:
            return {}
        return dict(getattr(self._config, attr, None) or {})

    def lookup(self, kind: str, name: str) -> object:
        # Mirrors the real Registry's miss semantics: ``lookup`` raises
        # KeyError on unknown kinds and names so stubbed tests fail the
        # same way production does. The singleton kinds fall back to
        # code-default rows only for the reserved name.
        live = self._live_resources.get((kind, name))
        if live is not None:
            return live
        if kind == "admin-template":
            from agentworks.vms.admin import AdminConfig

            if name != "default":
                raise KeyError(name)
            admin = getattr(self._config, "admin", None)
            return admin if admin is not None else AdminConfig()
        if kind == "named-console-template":
            from agentworks.sessions.template import NamedConsoleConfig

            if name != "default":
                raise KeyError(name)
            console = getattr(self._config, "named_console", None)
            return console if console is not None else NamedConsoleConfig(name="default")
        if kind == "vm-site":
            # Serve the built-in same-named sites so resolve_site /
            # lookup_site work against namespace configs (a stubbed
            # test VM's site is one of the four platform names).
            from agentworks.capabilities.vm_platform import VM_PLATFORM_REGISTRY
            from agentworks.vms.sites import VMSiteDecl

            if name not in VM_PLATFORM_REGISTRY:
                raise KeyError(name)
            return VMSiteDecl(name=name, platform=CapabilityBlock.of(name, **_STUB_PLATFORM_CONFIG.get(name, {})))
        from agentworks.capabilities.descriptor import capability_descriptors

        descriptor = next((item for item in capability_descriptors() if item.kind == kind), None)
        if descriptor is not None:
            implementation = descriptor.registry()[name]
            return descriptor.entry_factory(name, implementation, None)
        if kind not in self._KIND_ATTRS:
            raise KeyError(kind)
        return self._kind_dict(kind)[name]

    def iter_kind(self, kind: str):  # noqa: ANN201 - mirrors Registry
        return iter(self._kind_dict(kind).values())

    def iter_kind_items(self, kind: str):  # noqa: ANN201 - mirrors Registry
        return iter(self._kind_dict(kind).items())

    @property
    def graph(self) -> _StubGraph:
        """The dependency-graph read surface. Phase 4 routes edge / readiness
        reads through ``registry.graph``; the stub computes edges on demand
        from each row's ``dependencies`` (empty build context, since the stub
        publishes no backend rows) and reports every node ready (the namespace
        fixtures model runnable resources)."""
        return _StubGraph(self)


class _StubGraph:
    """Minimal ``DependencyGraph`` double over a :class:`_StubRegistry`.

    ``edges_of`` recomputes a row's outbound edges from its ``dependencies``
    (the stub is not finalized, so there is no frozen edge map to read); the
    two closures DFS-walk those, filtered by relationship exactly as the real
    graph does; readiness is always ready. Enough for the consumer reads the
    manager entries make against namespace fixtures.

    The double must carry EVERY closure the real graph offers, not only the
    ones today's consumers reach: a missing one surfaces as an
    ``AttributeError`` from a fixture rather than as behavior, which is a
    confusing way to learn that the double is behind.
    """

    def __init__(self, registry: _StubRegistry) -> None:
        self._registry = registry

    def edges_of(self, kind: str, name: str):  # noqa: ANN201 - mirrors DependencyGraph
        from agentworks.resources.graph import FinalizeContext

        row = self._registry.lookup(kind, name)  # KeyError on unknown, like the real graph
        method = getattr(row, "dependencies", None)
        if method is None:
            return ()
        return tuple(method(FinalizeContext()))

    def runtime_reachable_from(self, kind: str, name: str) -> list[tuple[str, str]]:
        from agentworks.resources.reference import RefRelationship

        return self._closure(kind, name, RefRelationship.USES)

    def composed_from(self, kind: str, name: str) -> list[tuple[str, str]]:
        from agentworks.resources.reference import RefRelationship

        return self._closure(kind, name, RefRelationship.INHERITS)

    def _closure(self, kind: str, name: str, crossing: object) -> list[tuple[str, str]]:
        # Tolerate a missing start node, exactly as the real graph does: the
        # DFS below catches the edges_of KeyError and yields an empty closure,
        # so a consumer that walks a template resolved off a namespace fixture
        # (not a registry row) gets [] rather than a KeyError. The recipe
        # use-gate (ensure_recipe_enabled) relies on this.
        visited: set[tuple[str, str]] = {(kind, name)}
        ordered: list[tuple[str, str]] = []
        stack: list[tuple[str, str]] = [(kind, name)]
        while stack:
            node = stack.pop()
            try:
                edges = self.edges_of(*node)
            except KeyError:
                continue
            for ref in edges:
                if ref.relationship is not crossing:
                    continue
                target = (ref.kind, ref.name)
                if target not in visited:
                    visited.add(target)
                    ordered.append(target)
                    stack.append(target)
        return ordered

    def readiness_of(self, kind: str, name: str):  # noqa: ANN201 - mirrors DependencyGraph
        from agentworks.resources.graph import Readiness

        return Readiness.ready()

    def is_ready(self, kind: str, name: str) -> bool:
        return True

    def enablement_of(self, kind: str, name: str):  # noqa: ANN201 - mirrors DependencyGraph
        # Every node is enabled in the stub (no plugin opt-out producer here),
        # matching the real graph's every-node-is-enabled default. The session
        # harness integration gate (``ensure_harness_integration_enabled``) reads this at
        # the build sites; a built-in harness integration (``shell``) stays enabled, so the gate is a
        # no-op under the stub.
        from agentworks.resources.graph import Enablement

        return Enablement.enabled


def stub_build_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub registry composition with ``_StubRegistry``.

    Manager entries call ``load_request_registry(config)`` before business
    logic and thread the result to every resource read (Phase 1 of the
    resource-manifests SDD). Tests that pass ``SimpleNamespace`` configs
    (which don't carry ``publish_to``) need this stub so those entries
    get a Registry-shaped object that answers reads from the fake
    config. Real ``Config`` flows still exercise the real
    the pure ``build_registry`` via ``tests/resources/`` and the integration
    suites.

    Usage: bind to an autouse fixture in each test module that uses
    mock configs::

        @pytest.fixture(autouse=True)
        def _stub_build_registry(monkeypatch: pytest.MonkeyPatch) -> None:
            stub_build_registry(monkeypatch)
    """
    monkeypatch.setattr("agentworks.bootstrap.build_registry", _StubRegistry)
    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", _StubRegistry)

    # Namespace configs lack secret_config_data (and the stub registry
    # carries no backend rows), so stub the orchestration seam: eager
    # resolution returns no values, and compose_env sites receive {}
    # (namespace-config tests carry no secret-referencing env entries).
    def _stub_resolve_for_command(*args: object, **kwargs: object) -> dict[str, str]:
        return {}

    # Production consumers import resolve_for_command function-locally
    # from agentworks.secrets; patch the defining module and the
    # re-export so both binding shapes see the stub.
    for site in (
        "agentworks.secrets.orchestration.resolve_for_command",
        "agentworks.secrets.resolve_for_command",
    ):
        monkeypatch.setattr(site, _stub_resolve_for_command)


@pytest.fixture(autouse=True)
def _no_network_token_verification(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite must never reach the real network. Token verification
    probes (git credential ``runup()``) hit provider APIs in
    production; here any unmocked probe raises OSError, which the
    providers treat as network indeterminacy (warn + continue
    unverified), so unrelated tests keep passing while never leaving
    the process. Verification tests monkeypatch ``_http_probe`` with
    their own fakes, overriding this guard.
    """

    def _refuse(*_a: object, **_k: object) -> object:
        raise OSError("network disabled in tests")

    monkeypatch.setattr("agentworks.capabilities.git_credential.base._http_probe", _refuse)


@pytest.fixture(autouse=True)
def _isolated_host_key_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The suite must never read or write the operator's real host-key store.
    Every test gets an empty store directory, so a VM-mode connection has no
    record until the test seeds one with ``seed_vm_trust``."""
    store = tmp_path / "host-key-store"
    monkeypatch.setattr("agentworks.execution.trust.STORE_DIR", store)
    return store


def fake_installed_programs(monkeypatch: pytest.MonkeyPatch, which: Callable[[str], str | None]) -> None:
    """Decide which workstation programs count as installed: ``which`` answers as ``shutil.which`` would.

    Both lookups get it: ``programs.is_installed``, which the presence checks
    ask, and ``shutil.which``, which WSL2 still asks about ``wsl.exe``'s fixed
    path.
    """
    monkeypatch.setattr("shutil.which", which)
    monkeypatch.setattr("agentworks.programs.is_installed", lambda name: which(name) is not None)


def provisioning_trust_for_tests(vm_name: str) -> TrustBinding:
    """An UNVERIFIED binding for a ``ProvisionRequest`` built by a test whose
    SSH is faked. The file is never opened."""
    return TrustBinding(TrustMode.UNVERIFIED, vm_name, Path(tempfile.gettempdir()) / f"provisioning-{vm_name}")


@pytest.fixture
def vm_access_recorder(monkeypatch: pytest.MonkeyPatch) -> AccessRecorder:
    """Route ``execution.vm_access`` and ``enrollment_access`` to a recording fake, and resolve ssh without a client."""
    from tests.vm_access_support import install_access_recorder

    return install_access_recorder(monkeypatch)


def seed_vm_trust(vm_name: str) -> None:
    """Give ``vm_name`` a host-key record in the (per-test) store, so VM-mode
    connections to it pass the missing-record check."""
    from agentworks.execution import trust
    from tests.ssh_fixtures import fake_host_key

    trust.write_records(vm_name, [fake_host_key()])


@pytest.fixture(autouse=True)
def _isolated_database(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The suite must never touch the operator's real database. Several
    CLI tests isolate CONFIG_PATH but the module-level DB_PATH default
    still pointed at the live DB; used-by counts in `resource list`
    were silently querying it (and started crashing the moment the
    operator's DB schema moved ahead of this branch). Every test gets a
    fresh empty DB path; fixtures that build explicit DB state pass
    their own path and are unaffected.
    """
    monkeypatch.setattr("agentworks.db.DB_PATH", tmp_path / "isolated-test.db")


def registry_with_shell() -> Registry:
    """Minimal registry with the capability selected by the synthesized default."""
    from agentworks.capabilities.harness_integration.kinds import HarnessIntegrationEntry
    from agentworks.origin import Origin

    registry = Registry.empty()
    registry.add(
        "harness-integration",
        "shell",
        HarnessIntegrationEntry(name="shell"),
        Origin.built_in(source="agentworks.capabilities.harness_integration"),
    )
    return registry
