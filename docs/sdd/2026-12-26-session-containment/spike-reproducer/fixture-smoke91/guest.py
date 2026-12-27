#!/usr/bin/python3
"""Guest-side test harness. Root ownership and verified guest identity are prerequisites."""

import argparse
import json
import os
from pathlib import Path
import pwd
import re
import signal
import subprocess
import time

from workload import BOOT, PYTHON, TMUX, get, identity, put, wait_for

TREE = Path(__file__).resolve().parent
PREFIX = TREE.name
assert re.fullmatch(r"sc-[0-9a-f]{8}", PREFIX)
RUNTIME = Path("/run") / PREFIX
SYSTEM_RUN = "/usr/bin/systemd-run"
SYSTEM_CTL = "/usr/bin/systemctl"
PROPERTIES = (
    "Id", "LoadState", "ActiveState", "SubState", "ControlGroup", "InvocationID",
    "Result", "MainPID", "ExecMainPID", "ExecMainCode", "ExecMainStatus",
    "ExecMainStartTimestampMonotonic", "ExecMainExitTimestampMonotonic",
    "ActiveEnterTimestampMonotonic", "InactiveEnterTimestampMonotonic",
    "TimeoutStopUSec", "KillMode", "Restart", "User", "Group", "Type",
    "WorkingDirectory", "Slice",
)
SHOW_ARGS = tuple(f"--property={name}" for name in PROPERTIES)
CGROOT = Path("/sys/fs/cgroup")
ROLE_NAMES = ("owner", "tmux", "first", "reader", "second", "detached", "helper")


def emit(data):
    print(json.dumps(data, sort_keys=True), flush=True)


def note(path, **data):
    with path.open("a") as log:
        log.write(json.dumps({"time_ns": time.monotonic_ns(), **data}, sort_keys=True) + "\n")


def command(*argv, timeout=6, cwd=None):
    start = time.monotonic_ns()
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          cwd=cwd, start_new_session=True, text=True) as child:
        try:
            out, err = child.communicate(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            out, err = child.communicate()
            timed_out = True
    return {"argv": argv, "cwd": str(cwd) if cwd else None, "pid": child.pid, "start_ns": start,
            "end_ns": time.monotonic_ns(), "exit": child.returncode, "stdout": out, "stderr": err,
            "timed_out": timed_out, "waited": True, "streams_closed": True}


def must(result):
    if result["exit"] != 0:
        emit(result)
        raise RuntimeError("Guest fixture command failed")
    return result


def userargs(uid):
    account = pwd.getpwuid(uid)
    return (f"HOME={account.pw_dir}", f"USER={account.pw_name}", f"LOGNAME={account.pw_name}",
            "PATH=/usr/bin:/bin", "LANG=C.UTF-8", "TERM=xterm-256color", "SHELL=/bin/sh")


def user_prefix(uid, gid):
    return ("/usr/bin/setpriv", f"--reuid={uid}", f"--regid={gid}", "--init-groups",
            "/usr/bin/env", "-i", *userargs(uid))


def show(unit):
    result = command(SYSTEM_CTL, "show", "--no-pager", *SHOW_ARGS, unit, timeout=3)
    props = dict(line.split("=", 1) for line in result["stdout"].splitlines() if "=" in line)
    return result, props


def mkdir(path, mode, uid=0, gid=0):
    path.mkdir(mode=mode, exist_ok=False)
    os.chown(path, uid, gid)
    path.chmod(mode)


def allocate(run, candidate, mode, match, grace_delay):
    account = pwd.getpwnam(PREFIX)
    uid, gid = account.pw_uid, account.pw_gid
    spec = {"boot": BOOT, "run": run.name, "uid": uid, "gid": gid, "mode": mode,
            "candidate": candidate, "match_timeout": match, "unit": f"{run.name}.{candidate}"}
    mkdir(run, 0o700, uid, gid)
    put(run / "grace-delay", grace_delay)
    (run / "grace-delay").chmod(0o644)
    measure = RUNTIME / "e" / run.name
    mkdir(measure, 0o700)
    put(measure / "spec", spec)
    emit(spec)


def read_props(spec, previous_group):
    result, props = show(spec["unit"])
    seen_group = props.get("ControlGroup")
    if seen_group and previous_group and seen_group != previous_group:
        raise RuntimeError("Run control group changed; refusing to adopt another group")
    group = previous_group or seen_group
    if group and (not group.startswith("/") or Path(group).name != spec["unit"]):
        raise RuntimeError(f"Unexpected control group {group!r}")
    return result, props, group


def group_state(group):
    if not group:
        return None
    path = CGROOT / group.lstrip("/")
    try:
        events = (path / "cgroup.events").read_text()
    except FileNotFoundError:
        return {"group": group, "exists": path.exists(), "events": None, "pids": []}
    pids = set()
    for filename in path.rglob("cgroup.procs"):
        try:
            pids.update(int(pid) for pid in filename.read_text().split())
        except FileNotFoundError:
            continue
    return {"group": group, "exists": True, "events": events, "pids": sorted(pids),
            "members": [observed for pid in sorted(pids) if (observed := identity(pid))]}


def role_state(run):
    roles = {}
    for role in ROLE_NAMES:
        original = get(run / f"role-{role}.json")
        if original is None:
            continue
        current = identity(original["pid"])
        same = current is not None and all(original[key] == current[key] for key in ("boot", "pid", "start"))
        tty_fds = None
        if same and role == "detached":
            tty_fds = []
            for fd in (0, 1, 2):
                try:
                    tty_fds.append(os.readlink(f"/proc/{original['pid']}/fd/{fd}"))
                except FileNotFoundError:
                    tty_fds.append(None)
        roles[role] = {"recorded": original, "same_identity": same,
                       "current": current if same else None, "terminal_fds": tty_fds}
    return roles


def snapshot(run, measure):
    spec = get(measure / "spec")
    result, props, group = read_props(spec, get(measure / "group"))
    if group:
        put(measure / "group", group)
    return {"time_ns": time.monotonic_ns(), "show": result, "props": props,
            "group_state": group_state(group), "roles": role_state(run),
            "ready": get(run / "ready"), "pre_ready": get(run / "pre-ready"),
            "reader_exit": get(run / "reader-exit"), "owner_exit": get(run / "owner-exit"),
            "launcher": get(measure / "launcher"),
            "launcher_outcome": get(measure / "launcher-outcome")}


def descriptors(pid):
    links = {}
    for fd in Path(f"/proc/{pid}/fd").iterdir():
        try:
            links[fd.name] = os.readlink(fd)
        except FileNotFoundError:
            continue
    return links


def supervisor(unit, op, run, *extra):
    return command(SYSTEM_RUN, f"--unit={unit}", "--service-type=exec", "--property=Restart=no",
                   "--property=TimeoutStopSec=4s", "--property=StandardInput=null",
                   "--property=StandardOutput=journal", "--property=StandardError=journal", "--", PYTHON, "-B", str(TREE / "guest.py"),
                   op, run.name, *extra)


def finish_observer(signum, frame):
    raise SystemExit(0)


def observe(run, measure, duration):
    signal.signal(signal.SIGTERM, finish_observer)
    put(measure / "observer", {"self": identity(os.getpid()), "all_fds": descriptors(os.getpid()), "terminal_fds": [
        os.readlink(f"/proc/self/fd/{fd}") for fd in (0, 1, 2)], "started_ns": time.monotonic_ns()})
    end = time.monotonic() + duration
    try:
        while time.monotonic() < end:
            row = snapshot(run, measure)
            group = row["group_state"]
            if group and group["exists"] and not (measure / "first-group-sample").exists():
                put(measure / "first-group-sample", {"at_ns": row["time_ns"], "group": group})
            note(measure / "samples", **row)
            time.sleep(0.33)
    finally:
        put(measure / "observer-ended", {"time_ns": time.monotonic_ns()})


def workload_argv(run, spec):
    workload = (PYTHON, "-B", str(TREE / "workload.py"), "owner", str(run), spec["mode"])
    common = (SYSTEM_RUN, f"--unit={spec['unit']}", "--property=KillMode=control-group")
    timeout = ("--property=TimeoutStopSec=5s",) if spec["match_timeout"] else ()
    if spec["candidate"] == "service":
        return (*common, *timeout, "--service-type=exec", f"--uid={spec['uid']}",
                f"--gid={spec['gid']}", "--property=Restart=no", f"--working-directory={TREE}",
                "--", "/usr/bin/env", "-i", *userargs(spec["uid"]), *workload)
    return (*common, *timeout, "--scope", "--", *user_prefix(spec["uid"], spec["gid"]), *workload)


def launch(run, measure):
    spec = get(measure / "spec")
    argv = workload_argv(run, spec)
    marker = measure / "launcher"
    record = {"instance": identity(os.getpid()), "started_ns": time.monotonic_ns(), "argv": argv,
              "all_fds": descriptors(os.getpid()),
              "terminal_fds": [os.readlink(f"/proc/self/fd/{fd}") for fd in (0, 1, 2)]}
    (measure / "launch-reserved").touch(exist_ok=False)
    put(marker, record)
    result = command(*argv, timeout=None, cwd=TREE)
    put(measure / "launcher-outcome", result)
    return result["exit"]


def request(run, measure, channel):
    if (measure / "launch-reserved").exists():
        raise RuntimeError("Already dispatched. Lookup required before another launch.")
    dispatched = supervisor(run.name + "-launch.service", "launch", run)
    put(measure / "dispatch", dispatched)
    must(dispatched)
    if channel == "normal":
        emit({"submitted": run.name, "dispatch": dispatched})
        return
    if not wait_for(lambda: get(measure / "first-group-sample"), 20):
        raise RuntimeError("Independent observer has no group sample before reply barrier")
    if channel == "after-ack":
        emit({"ack": run.name, "time_ns": time.monotonic_ns()})
    put(measure / "ack-barrier", {"channel": channel, "time_ns": time.monotonic_ns(),
                                 "request": identity(os.getpid()), "origin": ancestor_identities()})
    if not wait_for(lambda: (measure / "release-ack").exists(), 45):
        note(measure / "request-events", phase="barrier-timeout")
        raise RuntimeError("ACK barrier was never released")
    note(measure / "request-events", phase="release", channel=channel)
    if channel == "lost":
        emit({"ack": run.name, "time_ns": time.monotonic_ns()})


def ancestor_identities():
    result = []
    pid = os.getpid()
    while pid > 1 and (row := identity(pid)):
        result.append(row)
        pid = row["ppid"]
    return result


def same_process(original):
    current = identity(original["pid"])
    return bool(current and current["start"] == original["start"] and current["boot"] == original["boot"])


def safe_signal(run, measure, role, signum, expected=None):
    original = get(run / f"role-{role}.json")
    if expected is not None and original != expected:
        raise RuntimeError("Armed target identity changed")
    spec = get(measure / "spec")
    group = get(measure / "group")
    assert original and group and Path(group).name == spec["unit"]
    pid = original["pid"]
    pidfd = os.pidfd_open(pid)
    try:
        check = identity(pid)
        fields = ("boot", "pid", "start", "uid", "gid", "cgroup")
        if check is None or any(check[field] != original[field] for field in fields):
            raise RuntimeError("Run role identity changed before signal")
        if check["boot"] != spec["boot"] or check["cgroup"] != group or int(check["uid"][0]) != spec["uid"]:
            raise RuntimeError("Role does not belong to the reserved run")
        signal.pidfd_send_signal(pidfd, signum)
        note(measure / "stimuli", event="signal-delivered", role=role, identity=check, signal=signum)
    finally:
        os.close(pidfd)
    return check


def run_tmux(run, measure, *args):
    spec = get(measure / "spec")
    return command(*user_prefix(spec["uid"], spec["gid"]), TMUX, "-f", "/dev/null",
                   "-S", str(run / "tmux.sock"), *args, cwd=TREE)


def challenge(run, measure, role, nonce):
    if not re.fullmatch("[0-9a-f]{16}", nonce):
        raise ValueError("Invalid challenge")
    if role == "detached":
        temp = run / ".child-challenge-next"
        temp.write_text(json.dumps(nonce) + "\n")
        temp.chmod(0o644)
        temp.replace(run / "child-challenge")
        result = wait_for(lambda: (
            value if (value := get(run / "child-reply")) and value["nonce"] == nonce else None), 3)
        emit({"challenge": nonce, "reply": result, "roles": role_state(run)})
        return 0 if result else 1
    pane = get(run / "panes.json")[role]
    sent = must(run_tmux(run, measure, "send-keys", "-t", pane, "-l", f"challenge {nonce}"))
    enter = must(run_tmux(run, measure, "send-keys", "-t", pane, "Enter"))
    expected_pid = get(run / f"role-{'reader' if role == 'first' else 'second'}.json")["pid"]
    expected = f"{'REPLY' if role == 'first' else 'SECOND'} {run.name} {expected_pid} {nonce}"
    captures = []
    def check():
        result = run_tmux(run, measure, "capture-pane", "-p", "-S", "-20", "-t", pane)
        captures.append(result)
        return expected in result["stdout"].splitlines()
    passed = wait_for(check, 3)
    emit({"challenge": nonce, "expected": expected, "passed": bool(passed), "send": sent,
          "enter": enter, "captures": captures, "roles": role_state(run)})
    return 0 if passed else 1


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("op")
    parser.add_argument("run")
    parser.add_argument("extra", nargs="*")
    args = parser.parse_args()
    if os.geteuid() != 0 or not re.fullmatch(re.escape(PREFIX) + r"-[vs][0-9]{2}[ab]", args.run):
        raise RuntimeError("Refusing an unowned run or unprivileged guest management")
    if get(RUNTIME / "boot") != BOOT:
        raise RuntimeError("Guest boot identity differs from setup")
    run, measure = RUNTIME / "r" / args.run, RUNTIME / "e" / args.run
    op, extra = args.op, args.extra
    if op == "allocate":
        candidate, mode, match, grace = extra
        grace_delay = float(grace)
        if candidate not in ("scope", "service") or mode not in ("normal", "startup", "grace") or grace_delay < 12:
            raise ValueError("Invalid workload parameters")
        allocate(run, candidate, mode, candidate == "service" or match == "yes", grace_delay)
        return
    spec = get(measure / "spec")
    if spec is None or spec["run"] != args.run or spec["boot"] != BOOT:
        raise RuntimeError("Unknown run identity")
    if op == "arm-sampler":
        emit(must(supervisor(run.name + "-observe.service", "observe", run, extra[0])))
    elif op == "observe":
        observe(run, measure, int(extra[0]))
    elif op == "request":
        request(run, measure, extra[0])
    elif op == "launch":
        return launch(run, measure)
    elif op == "inspect":
        emit(snapshot(run, measure))
    elif op == "challenge":
        return challenge(run, measure, *extra)
    elif op == "panes":
        result = run_tmux(run, measure, "list-panes", "-t", "work", "-F",
                          "#{pane_id}|#{pane_pid}|#{pane_tty}")
        emit(must(result))
    elif op == "pane-quit":
        pane = get(run / "panes.json")[extra[0]]
        note(measure / "stimuli", event="pane-quit", pane=pane, role=extra[0])
        emit(must(run_tmux(run, measure, "send-keys", "-t", pane, "-l", "quit")))
        emit(must(run_tmux(run, measure, "send-keys", "-t", pane, "Enter")))
    elif op == "stop":
        note(measure / "stimuli", event="unit-stop", unit=spec["unit"])
        result = command(SYSTEM_CTL, "stop", spec["unit"], timeout=int(extra[0]))
        emit(result)
        return result["exit"]
    elif op == "stop-helper":
        emit(safe_signal(run, measure, "helper", signal.SIGTERM))
    elif op == "arm-trigger":
        role, delay = extra
        if role not in ("owner", "tmux") or not 3 <= int(delay) <= 12:
            raise ValueError("Invalid offline trigger")
        target = get(run / f"role-{role}.json")
        assert target and role_state(run)[role]["same_identity"]
        put(measure / "trigger-target", {"target": target, "origin": ancestor_identities()})
        trigger_dispatch = must(supervisor(run.name + "-trigger.service", "trigger", run, role, delay))
        assert wait_for(lambda: get(measure / "trigger-armed"), 3)
        emit(trigger_dispatch)
    elif op == "trigger":
        role, delay = extra
        with (measure / "trigger-armed").open("x") as handle:
            handle.write(json.dumps({"time_ns": time.monotonic_ns(), "role": role,
                                     "process": identity(os.getpid()),
                                     "all_fds": descriptors(os.getpid())}) + "\n")
        time.sleep(int(delay))
        armed = get(measure / "trigger-target")
        original = armed["origin"]
        channel = [row for row in original if row["cgroup"] == original[0]["cgroup"] and row["ppid"] > 1]
        remaining = [row for row in channel if same_process(row)]
        put(measure / "trigger-before-signal", {"time_ns": time.monotonic_ns(),
                                               "original_channel": channel, "remaining": remaining})
        if not channel or remaining:
            raise RuntimeError("Could not verify the original guest arming channel ended")
        emit(safe_signal(run, measure, role, signal.SIGKILL, expected=armed["target"]))
    elif op == "startup-release":
        note(measure / "stimuli", event="startup-release")
        put(run / "startup-release", True)
    elif op == "release-ack":
        put(measure / "release-ack", {"time_ns": time.monotonic_ns()})
    elif op == "case-state":
        data = {name: get(measure / name) for name in (
            "spec", "observer", "group", "dispatch", "launcher", "launcher-outcome",
            "trigger-armed", "trigger-before-signal", "first-group-sample", "observer-ended",
            "ack-barrier", "release-ack")}
        if data["ack-barrier"]:
            data["request_identity_present"] = same_process(data["ack-barrier"]["request"])
        emit(data)
    elif op == "journal":
        emit(command("/usr/bin/journalctl", "--no-pager", "-o", "json", "-n", "80",
                     "-u", spec["unit"], "-u", run.name + "-launch.service",
                     "-u", run.name + "-observe.service", "-u", run.name + "-trigger.service"))
    elif op == "export":
        for folder in (measure, run):
            for path in sorted(folder.iterdir()):
                if path.is_file() and not path.name.startswith("."):
                    emit({"path": f"{folder.parent.name}/{folder.name}/{path.name}",
                          "body": path.read_text()})
    elif op == "original-identities":
        keys = set()
        roles = role_state(run)
        for entry in roles.values():
            mark = entry["recorded"]
            keys.add((mark["boot"], mark["pid"], mark["start"]))
        path = measure / "samples"
        if path.is_file():
            for line in path.read_text().splitlines(keepends=True):
                if not line.endswith("\n"):
                    continue
                row = json.loads(line)
                for mark in (row["group_state"] or {}).get("members", []):
                    keys.add((mark["boot"], mark["pid"], mark["start"]))
        alive = []
        for boot, pid, start in sorted(keys):
            if same_process({"boot": boot, "pid": pid, "start": start}):
                alive.append({"boot": boot, "pid": pid, "start": start})
        emit({"tracked": len(keys), "live": alive})
    elif op == "reset":
        result = command(SYSTEM_CTL, "reset-failed", spec["unit"])
        emit(result)
    elif op == "end-auxiliary":
        failed = False
        for suffix in ("trigger", "observe", "launch"):
            unit = f"{run.name}-{suffix}.service"
            result = command(SYSTEM_CTL, "stop", unit)
            emit(result)
            if result["exit"] and "not loaded" not in result["stderr"]:
                failed = True
            emit(command(SYSTEM_CTL, "reset-failed", unit))
        return int(failed)
    else:
        raise ValueError(f"Unknown fixture operation {op!r}")


if __name__ == "__main__":
    raise SystemExit(main())
