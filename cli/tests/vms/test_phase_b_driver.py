"""Phase B, both its sections, driven whole over a recording admin access.

Every request Phase B makes runs on the access, and its file operations are
answered from memory (nothing touches this machine's paths). What
run_initialization makes of a warning or a raise (partial or failed) is
covered by ``test_applied_state_checkpoint.py``.
"""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest

from agentworks.capabilities.vm_platform.cloud_init import INIT_SYSTEM_PACKAGES
from agentworks.capabilities.vm_platform.sudoers import repair_admin_sudoers_script
from agentworks.db import AppliedStateKey, VersionedPayload
from agentworks.debian import DebianRelease
from agentworks.declared_files.apply import DeclaredFileRefused
from agentworks.declared_files.prepare import PreparedFiles
from agentworks.declared_files.record import PlaintextContent, RecordedFile, read_files, write_files
from agentworks.errors import StateError
from agentworks.execution.errors import (
    CommandFailed,
    ExecutionIncomplete,
    FileConflict,
    FileLockTimeout,
    PathRefusal,
    PathRefused,
    RequestRefused,
    TrustMismatch,
    TrustMissing,
    VMNotReady,
)
from agentworks.execution.requests import Bytes, Command, PythonProgram, Script, Shell
from agentworks.execution.results import Completed, NotDelivered, NotDeliveredReason, Result, Unknown, UnknownReason
from agentworks.install_commands import SystemInstallCommandEntry, UserInstallCommandEntry
from agentworks.sessions.tmux import AGENT_SOCKET_ROOT, RETIRED_AGENT_SOCKET_GROUP
from agentworks.vms.admin import AdminConfig
from agentworks.vms.hardening import HARDENING_FSTAB_NEW_LINE
from agentworks.vms.initializer import driver
from agentworks.vms.initializer.packages import apt_install, install_run
from agentworks.vms.system_layout import (
    AGENTWORKS_ZPROFILE_PATH,
    HARDENING_FSTAB_PATH,
    RETIRED_SSHD_ACCEPT_ENV_PATH,
    RETIRED_SSHD_ACCEPT_ENV_RELOAD_PENDING_PATH,
    SKEL_BASHRC_PATH,
    SKEL_ZSHRC_PATH,
    SSH_PRESERVE_KEYS_PATH,
)
from agentworks.vms.templates import ResolvedVMTemplate
from agentworks.workspaces.retired_tmuxinator import _LINKS_SCRIPT, _PROJECTS_SCRIPT, PROJECT_NAME
from tests.declared_files._apply_support import ModeledGuest, no_files, plan, request_parameters
from tests.phase_b_support import StepGuest, is_file_operation
from tests.test_tailscale_dns import DNS_PROBE, READ_RESOLV, RESOLVED_ACTIVE

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from agentworks.db import Database
    from agentworks.declared_files.record import FilesComponent
    from agentworks.execution.requests import RunRequest
    from tests.conftest import CapturedOutput
    from tests.vm_access_support import Call

HOME = "/home/agentworks"
PROFILE = f"{HOME}/.agentworks-profile.sh"


def _file_operation(request: RunRequest) -> tuple[str, str] | None:
    """``(operation, path)`` for a file operation, or ``None`` for any other request."""
    if not isinstance(request, PythonProgram) or not is_file_operation(request):
        return None
    return request.args[0], str(request_parameters(request)[0].get("path", ""))


def _is_write_of(path: str) -> Callable[[RunRequest], bool]:
    def matches(request: RunRequest) -> bool:
        operation = _file_operation(request)
        return operation is not None and operation[1] == path and operation[0] != "read"

    return matches


def _is(expected: RunRequest) -> Callable[[RunRequest], bool]:
    return lambda request: request == expected


ADMIN_GROUP = Command(("id", "-gn", "agentworks"), deadline=60)


ABSENT = Result(Completed(0), json.dumps({"kind": "absent", "mode": None, "digest": None}).encode())

RETIREMENT_FINISHED = Result(Completed(0), b"AGW_TMUXINATOR_FINISHED\n")
"""What reinit's workspace tmuxinator project removal reports when it reaches every workspace."""


def _retirement_scripts(guest: StepGuest) -> list[str]:
    """The scripts of the workspace tmuxinator project removal's commands, in order."""
    return [
        request.argv[2]
        for request in guest.commands()
        if isinstance(request, Command) and request.argv[:2] == ("sh", "-c") and len(request.argv) > 2
    ]


class Guest(StepGuest):
    """A steady guest: a hardened ``/etc/fstab``, a private admin group, empty files, no retired sshd fragment
    and no workspace tmuxinator project left to remove.

    All else succeeds.
    """

    def __init__(self) -> None:
        super().__init__(local_files=False)
        self.failures: list[tuple[Callable[[RunRequest], bool], BaseException]] = []
        self.access.answer = self._steady

    def fail(self, matches: Callable[[RunRequest], bool], error: BaseException) -> None:
        self.failures.append((matches, error))

    def _steady(self, call: Call) -> Result | BaseException | None:
        for matches, error in self.failures:
            if matches(call.request):
                return error
        if _file_operation(call.request) == ("read", HARDENING_FSTAB_PATH):
            return Result(Completed(0), f"{HARDENING_FSTAB_NEW_LINE}\n".encode())
        if call.request == Command(("tailscale", "status", "--json"), deadline=60):
            return Result(Completed(0), b'{"Peer": {}}')
        if call.request == ADMIN_GROUP:
            return Result(Completed(0), b"agentworks\n")
        if _file_operation(call.request) in (
            ("stat", RETIRED_SSHD_ACCEPT_ENV_PATH),
            ("stat", RETIRED_SSHD_ACCEPT_ENV_RELOAD_PENDING_PATH),
        ):
            return ABSENT
        if isinstance(call.request, Command) and call.request.argv[:3] == ("sh", "-c", _PROJECTS_SCRIPT):
            return RETIREMENT_FINISHED
        return None


@pytest.fixture
def run_section(db: Database, monkeypatch: pytest.MonkeyPatch) -> Callable[..., frozenset[str]]:
    db.insert_vm("box", site="lima-local", hostname="box")
    monkeypatch.setattr("agentworks.vms.sites.site_platform_name", lambda site, registry: "lima")
    kinds: dict[str, dict[str, Any]] = {
        "system-install-command": {
            "sys-tool": SystemInstallCommandEntry(name="sys-tool", description="", command="install-sys-tool"),
            "sys-broken": SystemInstallCommandEntry(
                name="sys-broken", description="", command="install-sys-broken", path=["/opt/sys-broken/bin"]
            ),
        },
        "user-install-command": {
            "user-tool": UserInstallCommandEntry(
                name="user-tool", description="", command="install-user-tool", path=["/opt/user-tool/bin"]
            ),
            "user-broken": UserInstallCommandEntry(
                name="user-broken", description="", command="install-user-broken", path=["/opt/user-broken/bin"]
            ),
        },
    }
    registry: Any = MagicMock()
    registry.iter_kind_items.side_effect = lambda kind: iter(kinds.get(kind, {}).items())
    config: Any = MagicMock()
    config.paths.vm_workspaces = "/opt/agentworks/workspaces"

    def run(
        guest: Guest,
        admin: AdminConfig | None = None,
        operation: driver.VMInitializationOperation = driver.VMInitializationOperation.VM_REINIT,
        system_install_commands: tuple[str, ...] = ("sys-tool",),
        mise_enabled: bool = True,
        declared_vm_files: PreparedFiles | None = None,
        declared_admin_files: PreparedFiles | None = None,
        values: Mapping[str, str] | None = None,
        accept_routes: bool = True,
    ) -> frozenset[str]:
        log: Any = guest.log
        return driver._phase_b_setup(
            db,
            config,
            registry,
            ResolvedVMTemplate(
                name="default",
                apt=["jq"],
                system_install_commands=list(system_install_commands),
                mise_enabled=mise_enabled,
            ),
            admin or AdminConfig(user_install_commands=["user-tool"]),
            "box",
            guest.files,
            (),
            HOME,
            "agentworks",
            log,
            debian_release=DebianRelease.TRIXIE,
            operation=operation,
            declared_vm_files=declared_vm_files or no_files("vm"),
            declared_admin_files=declared_admin_files or no_files("admin"),
            values=values or {},
            accept_routes=accept_routes,
        )

    return run


def test_a_steady_section_runs_every_step_without_a_warning(run_section: Callable[..., None]) -> None:
    guest = Guest()

    run_section(guest)

    assert guest.log.warned == []
    # The section's last steps ran: the agent socket root (on this guest's empty probe it is
    # rebuilt), then the shared group's retirement.
    commands = guest.commands()
    root = commands.index(Command(("chmod", "00711", "--", AGENT_SOCKET_ROOT), elevated=True, deadline=60))
    [retirement] = _retirements(guest)
    assert root < commands.index(retirement)


@pytest.mark.parametrize(
    ("operation", "scripts"),
    [
        (driver.VMInitializationOperation.VM_REINIT, [_LINKS_SCRIPT, _PROJECTS_SCRIPT]),
        (driver.VMInitializationOperation.VM_CREATE, []),
    ],
    ids=["reinit", "create"],
)
def test_only_reinit_removes_the_workspace_tmuxinator_projects(
    db: Database, run_section: Callable[..., None], operation: driver.VMInitializationOperation, scripts: list[str]
) -> None:
    """A new VM has none; reinit removes them for every workspace on the VM, after the install commands."""
    db.insert_workspace("proj", vm_name="box", workspace_path="/srv/proj", template="default", linux_group="ws-proj")
    guest = Guest()

    run_section(guest, operation=operation)

    assert _retirement_scripts(guest) == scripts
    assert guest.log.warned == []
    if scripts:
        commands = guest.commands()
        [projects] = [
            request for request in commands if isinstance(request, Command) and _PROJECTS_SCRIPT in request.argv
        ]
        assert projects.argv[4:] == ("/srv/proj",)
        assert commands.index(install_run("bash", "install-user-tool")) < commands.index(projects)


def _projects_sent(guest: Guest) -> tuple[str, ...]:
    """The workspace paths reinit's project removal was sent."""
    [projects] = [
        request for request in guest.commands() if isinstance(request, Command) and _PROJECTS_SCRIPT in request.argv
    ]
    return projects.argv[4:]


def test_reinit_keeps_a_workspace_project_its_files_record_holds_and_still_removes_the_others(
    db: Database, run_section: Callable[..., None]
) -> None:
    db.insert_workspace("kept", vm_name="box", workspace_path="/srv/kept", template="default", linux_group="ws-kept")
    db.insert_workspace("proj", vm_name="box", workspace_path="/srv/proj", template="default", linux_group="ws-proj")
    project = RecordedFile(0o660, ("workspace", "kept"), PlaintextContent("a" * 64))
    write_files(db, "workspace", "kept", "workspace", {PROJECT_NAME: project}, operation="workspace-repair")
    guest = Guest()

    run_section(guest)

    assert _projects_sent(guest) == ("/srv/proj",)
    assert guest.log.warned == []


def test_reinit_leaves_out_with_a_warning_a_workspace_whose_files_record_does_not_decode(
    db: Database, run_section: Callable[..., None]
) -> None:
    db.insert_workspace("odd", vm_name="box", workspace_path="/srv/odd", template="default", linux_group="ws-odd")
    db.insert_workspace("proj", vm_name="box", workspace_path="/srv/proj", template="default", linux_group="ws-proj")
    db.instance_state.replace_applied_slices(
        "workspace", "odd", "workspace-repair", {AppliedStateKey.FILES: VersionedPayload(1, {"components": []})}
    )
    guest = Guest()

    run_section(guest)

    assert _projects_sent(guest) == ("/srv/proj",)
    assert len(guest.log.warned) == 1


def _retirements(guest: Guest) -> list[RunRequest]:
    return [
        request
        for request in guest.commands()
        if isinstance(request, Script) and f"groupdel {RETIRED_AGENT_SOCKET_GROUP}" in request.source
    ]


def _socket_dir_chmod(linux_user: str) -> Command:
    return Command(("chmod", "00700", "--", f"{AGENT_SOCKET_ROOT}/{linux_user}"), elevated=True, deadline=60)


def test_one_agent_s_failed_socket_directory_keeps_the_group_and_the_others_are_still_repaired(
    db: Database, run_section: Callable[..., None]
) -> None:
    for name in ("a1", "a2", "a3"):
        db.insert_agent(name, "box", f"agt-{name}")
    guest = Guest()
    guest.fail(_is(_socket_dir_chmod("agt-a2")), CommandFailed("box", 1, Result(Completed(1)), streams_logged=True))

    run_section(guest)

    assert _socket_dir_chmod("agt-a1") in guest.commands()
    assert _socket_dir_chmod("agt-a3") in guest.commands()
    assert _retirements(guest) == []
    # The directory's own warning, then the kept group's.
    assert len(guest.log.warned) == 2


def test_a_failed_socket_root_keeps_the_group_and_every_agent_s_directory_is_still_repaired(
    db: Database, run_section: Callable[..., None]
) -> None:
    for name in ("a1", "a2"):
        db.insert_agent(name, "box", f"agt-{name}")
    guest = Guest()
    root_chmod = Command(("chmod", "00711", "--", AGENT_SOCKET_ROOT), elevated=True, deadline=60)
    guest.fail(_is(root_chmod), CommandFailed("box", 1, Result(Completed(1)), streams_logged=True))

    run_section(guest)

    assert _socket_dir_chmod("agt-a1") in guest.commands()
    assert _socket_dir_chmod("agt-a2") in guest.commands()
    assert _retirements(guest) == []
    # The root's own warning, then the kept group's.
    assert len(guest.log.warned) == 2


def test_the_group_is_retired_once_every_socket_directory_is_repaired(
    db: Database, run_section: Callable[..., None]
) -> None:
    for name in ("a1", "a2"):
        db.insert_agent(name, "box", f"agt-{name}")
    guest = Guest()

    run_section(guest)

    commands = guest.commands()
    [retirement] = _retirements(guest)
    assert commands.index(_socket_dir_chmod("agt-a2")) < commands.index(retirement)
    assert guest.log.warned == []


def test_skel_seeds_and_the_zprofile_block_are_written_after_apt_installs(
    run_section: Callable[..., None],
) -> None:
    """apt's ``--force-confnew`` would replace them with the packages' defaults if they came first."""
    guest = Guest()

    run_section(guest)

    requests = guest.access.requests()
    installs = [
        index
        for index, request in enumerate(requests)
        if request in (apt_install([*INIT_SYSTEM_PACKAGES, "mise"]), apt_install(["jq"]))
    ]
    seeds = [
        index
        for index, request in enumerate(requests)
        if any(_is_write_of(path)(request) for path in (SKEL_BASHRC_PATH, SKEL_ZSHRC_PATH, AGENTWORKS_ZPROFILE_PATH))
    ]
    assert len(installs) == 2 and len(seeds) == 3
    assert max(installs) < min(seeds)


def _local_dotfiles(tmp_path: Path) -> AdminConfig:
    (tmp_path / "dots").mkdir()
    (tmp_path / "dots" / "install.sh").write_text("#!/bin/sh\n")
    return AdminConfig(user_install_commands=["user-tool"], dotfiles_source=str(tmp_path / "dots"))


def test_no_request_carries_an_environment_but_apts_and_the_tree_upload_s(
    run_section: Callable[..., None], tmp_path: Path
) -> None:
    """Provisioning is hermetic: identity reaches installs only through the profile fragments."""
    guest = Guest()

    run_section(guest, _local_dotfiles(tmp_path))

    requests = guest.access.requests()
    assert install_run("bash", "install-sys-tool") in requests
    assert install_run("bash", "install-user-tool") in requests
    assert Command(("bash", "-lc", "./install.sh"), cwd=f"{HOME}/.dotfiles", deadline=120) in requests
    environments = {tuple(sorted(request.env)) for request in requests}
    assert environments == {(), ("DEBIAN_FRONTEND",), ("AGW_TREE_DEST",)}
    assert guest.log.warned == []


def test_the_source_lines_are_ensured_after_the_dotfiles_install(
    run_section: Callable[..., None], tmp_path: Path
) -> None:
    """A dotfiles installer that replaces an rc file cannot leave it without its source lines."""
    guest = Guest()

    run_section(guest, _local_dotfiles(tmp_path))

    requests = guest.access.requests()
    install = requests.index(Command(("bash", "-lc", "./install.sh"), cwd=f"{HOME}/.dotfiles", deadline=120))
    bashrc = [
        index for index, request in enumerate(requests) if _file_operation(request) == ("read", f"{HOME}/.bashrc")
    ]
    assert bashrc and max(bashrc) > install


def _written(request: RunRequest) -> str:
    assert isinstance(request, PythonProgram) and isinstance(request.stdin, Bytes)
    return request.stdin.data.partition(b"\n")[2].decode()


def test_on_a_first_create_the_user_install_commands_profile_holds_mise_s_shims_behind_their_paths(
    run_section: Callable[..., None],
) -> None:
    """The profile the install commands' login shells source is complete before they run, as the agent's is."""
    guest = Guest()

    run_section(guest, operation=driver.VMInitializationOperation.VM_CREATE)

    requests = guest.access.requests()
    install = requests.index(install_run("bash", "install-user-tool"))
    (profile,) = [_written(request) for request in requests[:install] if _is_write_of(PROFILE)(request)]
    result = subprocess.run(
        ["/bin/sh", "-c", profile + '\nprintf "%s" "$PATH"'],
        env={"HOME": HOME, "PATH": "/usr/bin:/bin"},
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout == f"/opt/user-tool/bin:{HOME}/.local/share/mise/shims:/usr/bin:/bin"
    # Written once, so a steady reinit does not rewrite it after the install commands.
    assert not any(_is_write_of(PROFILE)(request) for request in requests[install:])


@pytest.mark.parametrize("failing", [True, False], ids=["failures", "no-failure"])
def test_a_failed_install_command_s_paths_leave_the_admin_s_profile(
    run_section: Callable[..., None], failing: bool
) -> None:
    """A failed system command never reaches the profile; a failed user command leaves it after the batch."""
    guest = Guest()
    if failing:
        for command in ("install-sys-broken", "install-user-broken"):
            guest.fail(
                _is(install_run("bash", command)), CommandFailed("box", 1, Result(Completed(1)), streams_logged=True)
            )

    run_section(
        guest,
        AdminConfig(user_install_commands=["user-tool", "user-broken"]),
        system_install_commands=("sys-tool", "sys-broken"),
    )

    writes = [_written(request) for request in guest.access.requests() if _is_write_of(PROFILE)(request)]
    if not failing:
        (only,) = writes
        assert "/opt/sys-broken/bin" in only and "/opt/user-broken/bin" in only
        assert guest.log.warned == []
        return
    first, last = writes
    assert "/opt/sys-broken/bin" not in first and "/opt/user-broken/bin" in first
    assert "/opt/sys-broken/bin" not in last and "/opt/user-broken/bin" not in last
    assert "/opt/user-tool/bin" in last
    assert len(guest.log.warned) == 2


def test_the_admin_writes_its_fragments_first_and_ensures_their_lines_around_its_install_commands(
    run_section: Callable[..., None], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fragments come before the dotfiles install, whose login shell reads them; their source lines
    again after it and mise, before the user install commands; and a final pass after those."""
    guest = Guest()

    def npm(access, packages, shell, home, age, log):  # noqa: ANN001, ANN202
        access.run(Command(("npm-probe",)))

    monkeypatch.setattr(driver, "run_npm_install", npm)
    admin = _local_dotfiles(tmp_path).model_copy(update={"mise_packages": ["jq@1"], "npm_packages": ["probe@1.0.0"]})
    run_section(guest, admin)

    requests = guest.access.requests()
    profile = next(index for index, request in enumerate(requests) if _is_write_of(PROFILE)(request))
    rc = next(index for index, request in enumerate(requests) if _is_write_of(f"{HOME}/.agentworks-rc.sh")(request))
    dotfiles = requests.index(Command(("bash", "-lc", "./install.sh"), cwd=f"{HOME}/.dotfiles", deadline=120))
    config = next(
        index for index, request in enumerate(requests) if _is_write_of(f"{HOME}/.config/mise/config.toml")(request)
    )
    mise = next(
        index
        for index, request in enumerate(requests)
        if isinstance(request, Command) and request.argv[-1].startswith("mise install")
    )
    npm_install = requests.index(Command(("npm-probe",)))
    install = requests.index(install_run("bash", "install-user-tool"))
    reads = [
        index for index, request in enumerate(requests) if _file_operation(request) == ("read", f"{HOME}/.profile")
    ]
    assert profile < rc < config < dotfiles < mise < npm_install < install
    assert any(mise < index < npm_install for index in reads)
    assert max(reads) > install


@pytest.mark.parametrize(
    "error",
    [
        CommandFailed("box", 1, Result(Completed(1)), streams_logged=True),
        ExecutionIncomplete("box", Result(Unknown(UnknownReason.CONNECTION))),
        PathRefused("box", "write", SSH_PRESERVE_KEYS_PATH, PathRefusal.UNSUITABLE),
        RequestRefused("box", "cwd", Result(NotDelivered(NotDeliveredReason.REFUSED, "cwd"))),
        FileConflict("box", "write", SSH_PRESERVE_KEYS_PATH),
        FileLockTimeout("box", "write", SSH_PRESERVE_KEYS_PATH),
    ],
    ids=["CommandFailed", "ExecutionIncomplete", "PathRefused", "RequestRefused", "FileConflict", "FileLockTimeout"],
)
def test_a_failed_step_warns_and_every_later_step_still_runs(
    run_section: Callable[..., None], error: BaseException
) -> None:
    steady = Guest()
    run_section(steady)
    guest = Guest()
    guest.fail(_is_write_of(SSH_PRESERVE_KEYS_PATH), error)

    run_section(guest)

    assert len(guest.log.warned) == 1
    assert guest.access.requests() == steady.access.requests()


def _runs_mise(request: RunRequest) -> bool:
    return isinstance(request, Command) and request.argv[-1].startswith("mise ")


@pytest.mark.parametrize("lockfile", ["refused", "published"])
def test_the_admin_s_declared_mise_lockfile_gates_its_mise_install(
    run_section: Callable[..., None], tmp_path: Path, lockfile: str
) -> None:
    """A declared lockfile that could not be published runs no mise at all; the later steps still run."""
    source = tmp_path / "mise.lock"
    source.write_text("[tools]\n")
    destination = f"{HOME}/.config/mise/mise.lock"
    guest = Guest()
    if lockfile == "refused":
        guest.fail(_is_write_of(destination), PathRefused("box", "write", destination, PathRefusal.UNSUITABLE))

    run_section(
        guest, AdminConfig(user_install_commands=["user-tool"], mise_packages=["jq@1"], mise_lockfile=str(source))
    )

    requests = guest.access.requests()
    assert any(_runs_mise(request) for request in requests) is (lockfile == "published")
    assert install_run("bash", "install-user-tool") in requests


ADMIN_GRANT_REPAIR = Script(repair_admin_sudoers_script("agentworks"), Shell.SH, elevated=True, deadline=60)


@pytest.mark.parametrize("operation", list(driver.VMInitializationOperation))
def test_the_admin_s_sudo_grant_is_repaired_and_a_failed_repair_only_warns(
    run_section: Callable[..., None], operation: driver.VMInitializationOperation
) -> None:
    steady = Guest()
    run_section(steady, operation=operation)
    guest = Guest()
    guest.fail(_is(ADMIN_GRANT_REPAIR), CommandFailed("box", 1, Result(Completed(1)), streams_logged=True))

    run_section(guest, operation=operation)

    assert steady.commands().count(ADMIN_GRANT_REPAIR) == 1
    assert len(guest.log.warned) == 1
    assert guest.access.requests() == steady.access.requests()


def _dns_latched(guest: Guest) -> None:
    guest.respond(DNS_PROBE, Result(Completed(2)))
    guest.respond(READ_RESOLV, Result(Completed(0), b"# resolv.conf(5) file generated by tailscale\n"))
    guest.respond(RESOLVED_ACTIVE, Result(Completed(0)))


@pytest.mark.parametrize(
    ("stop", "raised"),
    [
        (
            lambda guest: guest.fail(
                _is(apt_install([*INIT_SYSTEM_PACKAGES, "mise"])),
                CommandFailed("box", 100, Result(Completed(100)), streams_logged=True),
            ),
            CommandFailed,
        ),
        (_dns_latched, StateError),
        (lambda guest: guest.fail(_is_write_of(SSH_PRESERVE_KEYS_PATH), TrustMissing("box")), TrustMissing),
        (lambda guest: guest.fail(_is_write_of(SSH_PRESERVE_KEYS_PATH), TrustMismatch("box")), TrustMismatch),
        (
            lambda guest: guest.fail(
                _is_write_of(SSH_PRESERVE_KEYS_PATH), VMNotReady("box", NotDeliveredReason.PYTHON_MISSING)
            ),
            VMNotReady,
        ),
    ],
    ids=["system-packages", "dns-latch", "TrustMissing", "TrustMismatch", "VMNotReady"],
)
def test_what_stops_initialization_is_raised_not_warned(
    run_section: Callable[..., None], stop: Callable[[Guest], None], raised: type[BaseException]
) -> None:
    guest = Guest()
    stop(guest)

    with pytest.raises(raised):
        run_section(guest)

    assert guest.log.warned == []
    assert not any(_is_write_of(SKEL_BASHRC_PATH)(request) for request in guest.access.requests())


@pytest.mark.parametrize("enabled", [False, True])
def test_vm_mise_toggle_controls_admin_config_and_install(run_section: Callable[..., None], enabled: bool) -> None:
    guest = Guest()
    run_section(guest, AdminConfig(mise_packages=["jq@1"]), mise_enabled=enabled)
    requests = guest.access.requests()
    assert any(_is_write_of(f"{HOME}/.config/mise/config.toml")(request) for request in requests) is enabled
    assert any(_runs_mise(request) for request in requests) is enabled


# -- The VM's and the admin's declared files (R2, R6) ---------------------------------------


class FilesGuest(Guest):
    """A steady guest where a :class:`ModeledGuest` answers the files step: every observation, and each
    write or removal of a declared file's ``paths``."""

    def __init__(self, *paths: str) -> None:
        super().__init__()
        self.paths = paths
        self.modeled = ModeledGuest(
            users={"root": 0, "agentworks": 1000},
            groups={"root": 0},
            primary_groups={"root": 0, "agentworks": 1000},
        )
        self.access.answer = self._answer_files_step

    def _answer_files_step(self, call: Call) -> Result | BaseException | None:
        return self.modeled.answer(call) if self._is_files_step(call.request) else self._steady(call)

    def _is_files_step(self, request: RunRequest) -> bool:
        operation = _file_operation(request)
        return operation is not None and (operation[0] == "observe" or operation[1] in self.paths)

    def positions(self, name: str) -> list[int]:
        """Where each of the files step's requests of operation ``name`` falls among every request."""
        found = self.operations(name)
        return [index for index, request in enumerate(self.access.requests()) if any(request is f for f in found)]

    def operations(self, name: str) -> list[RunRequest]:
        """The files step's requests of operation ``name``, in order."""
        return [
            request
            for request in self.access.requests()
            if self._is_files_step(request) and (_file_operation(request) or ("",))[0] == name
        ]


VM_FILE = "/etc/tool/config"
ADMIN_FILE = f"{HOME}/.config/tool/settings"


def _declared(component: FilesComponent, key: str) -> PreparedFiles:
    return PreparedFiles(plan(component, {key: {"text": "x\n"}}), {})


def test_the_vm_s_then_the_admin_s_files_are_applied_first_each_in_its_own_place(
    db: Database, run_section: Callable[..., frozenset[str]]
) -> None:
    guest = FilesGuest(VM_FILE, ADMIN_FILE)

    reserved = run_section(
        guest,
        declared_vm_files=_declared("vm", VM_FILE),
        declared_admin_files=_declared("admin", ".config/tool/settings"),
    )

    requests = guest.access.requests()
    vm_observe, admin_observe, _after_packages = guest.operations("observe")
    vm_write, admin_write = guest.operations("write_if")
    [preserve] = [request for request in requests if _is_write_of(SSH_PRESERVE_KEYS_PATH)(request)]
    order = [requests.index(request) for request in (vm_observe, vm_write, admin_observe, admin_write, preserve)]
    assert order == sorted(order)
    assert [_observed_paths(vm_observe), _observed_paths(admin_observe)] == [[VM_FILE], [ADMIN_FILE]]
    assert vm_write.elevated and not admin_write.elevated
    assert reserved == {VM_FILE, ADMIN_FILE}
    record = read_files(db, "vm", "box")
    assert {component: set(entries) for component, entries in record.items()} == {
        "vm": {VM_FILE},
        "admin": {".config/tool/settings"},
    }


def test_a_refused_vm_file_stops_initialization_before_any_other_step(
    run_section: Callable[..., frozenset[str]],
) -> None:
    guest = FilesGuest(f"{HOME}/.profile")

    with pytest.raises(DeclaredFileRefused):
        run_section(guest, declared_vm_files=_declared("vm", f"{HOME}/.profile"))

    # The observation is the only request initialization made.
    [observe] = guest.access.requests()
    assert _observed_paths(observe) == [f"{HOME}/.profile"]


@pytest.mark.parametrize("replaced", [True, False], ids=["replaced", "untouched"])
def test_the_vm_files_are_checked_again_after_the_package_installs_and_before_the_seeds(
    run_section: Callable[..., frozenset[str]], replaced: bool
) -> None:
    """apt's ``--force-confnew`` replaces a declared file a package ships; the second pass puts it back."""
    guest = FilesGuest(VM_FILE)
    answer = guest.access.answer

    def installing(call: Call) -> Result | BaseException | None:
        if replaced and call.request == apt_install(["jq"]):
            guest.modeled.file(VM_FILE, b"the package's\n", mode=0o644)
        return answer(call) if answer is not None else None

    guest.access.answer = installing

    run_section(guest, declared_vm_files=_declared("vm", VM_FILE))

    requests = guest.access.requests()
    first, second = guest.positions("observe")
    writes = guest.positions("write_if")
    install = requests.index(apt_install(["jq"]))
    seeds = [index for index, request in enumerate(requests) if _is_write_of(SKEL_BASHRC_PATH)(request)]
    assert first < writes[0] < install < second < min(seeds)
    assert writes[1:] == ([writes[1]] if replaced else [])
    assert all(second < index < min(seeds) for index in writes[1:])
    assert guest.modeled.states[VM_FILE]["data"] == b"x\n"


@pytest.mark.parametrize("secret", [True, False], ids=["secret", "text"])
def test_a_dpkg_old_copy_beside_a_declared_vm_secret_file_warns_and_is_left_in_place(
    run_section: Callable[..., frozenset[str]], captured_output: CapturedOutput, secret: bool
) -> None:
    leftover = f"{VM_FILE}.dpkg-old"
    guest = FilesGuest(VM_FILE, leftover)
    guest.modeled.file(leftover, b"an earlier value\n", mode=0o600)
    entry = {"secret": "kube"} if secret else {"text": "x\n"}

    run_section(guest, declared_vm_files=PreparedFiles(plan("vm", {VM_FILE: entry}), {}), values={"kube": "k"})

    first, second = guest.operations("observe")
    assert _observed_paths(first) == [VM_FILE]
    assert _observed_paths(second) == ([VM_FILE, leftover] if secret else [VM_FILE])
    assert len([warning for warning in captured_output.warnings if leftover in warning]) == int(secret)
    assert leftover in guest.modeled.states
    assert guest.operations("remove_if") == []


def test_a_vm_without_files_sends_no_files_request_and_does_not_check_workspace_paths(
    db: Database, run_section: Callable[..., frozenset[str]]
) -> None:
    db.insert_workspace("old", "~/old", "box", "ws-old")
    guest = FilesGuest()

    assert run_section(guest) == frozenset()

    assert guest.operations("observe") == []


def _observed_paths(request: RunRequest) -> list[str]:
    assert isinstance(request, PythonProgram)
    return list(request_parameters(request)[0]["paths"])


@pytest.mark.parametrize("operation", list(driver.VMInitializationOperation))
@pytest.mark.parametrize("accept_routes", [True, False])
def test_create_and_reinit_apply_explicit_route_preference_without_rejoining(run_section, operation, accept_routes):
    guest = Guest()

    run_section(guest, operation=operation, accept_routes=accept_routes)

    settings = [
        request
        for request in guest.commands()
        if isinstance(request, Command) and request.argv[:2] == ("tailscale", "set")
    ]
    assert settings == [
        Command(("tailscale", "set", f"--accept-routes={str(accept_routes).lower()}"), elevated=True, deadline=60)
    ]
    assert all(
        not isinstance(request, Command) or request.argv[:2] not in [("tailscale", "up"), ("tailscale", "logout")]
        for request in guest.commands()
    )
    assert guest.log.warned == []
