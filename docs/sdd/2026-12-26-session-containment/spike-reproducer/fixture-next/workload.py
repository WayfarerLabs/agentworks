#!/usr/bin/python3
"""Cooperative workload for the system service and scope comparison."""

import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
PYTHON = "/usr/bin/python3"
TMUX = "/usr/bin/tmux"
BOOT = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
SESSION = "work"


def identity(pid):
    proc = Path(f"/proc/{pid}")
    try:
        stat = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
        cgroup = (proc / "cgroup").read_text().splitlines()
        uid = next(line.split()[1:] for line in (proc / "status").read_text().splitlines()
                   if line.startswith("Uid:"))
        gid = next(line.split()[1:] for line in (proc / "status").read_text().splitlines()
                   if line.startswith("Gid:"))
        return {"boot": BOOT, "pid": pid, "start": int(stat[19]), "ppid": int(stat[1]),
                "pgid": int(stat[2]), "sid": int(stat[3]), "tty": int(stat[4]),
                "state": stat[0], "uid": uid, "gid": gid,
                "cgroup": next(line[3:] for line in cgroup if line.startswith("0::"))}
    except (FileNotFoundError, ProcessLookupError, StopIteration):
        return None


def put(path, value):
    temp = path.with_name(f".{path.name}.{os.getpid()}")
    temp.write_text(json.dumps(value, sort_keys=True) + "\n")
    temp.replace(path)


def get(path):
    return json.loads(path.read_text()) if path.exists() else None


def event(run, role, **fields):
    data = {"time_ns": time.monotonic_ns(), "role": role, "run": run.name, **fields}
    with (run / f"{role}.jsonl").open("a") as handle:
        handle.write(json.dumps(data, sort_keys=True) + "\n")


def tmux(run, *args):
    return subprocess.run([TMUX, "-f", "/dev/null", "-S", str(run / "tmux.sock"), *args],
                          capture_output=True, text=True, timeout=3, check=False)


def checked_tmux(run, *args):
    result = tmux(run, *args)
    event(run, "owner", argv=result.args, status=result.returncode,
          stdout=result.stdout, stderr=result.stderr)
    result.check_returncode()
    return result.stdout.strip()


def args_for(role, run, mode):
    return [PYTHON, str(HERE / "workload.py"), role, str(run), mode]


def wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    return None


def write_role(run, name, pid=None):
    observed = identity(pid or os.getpid())
    if observed is None:
        raise RuntimeError(f"Missing process identity for {name}")
    put(run / f"role-{name}.json", observed)
    return observed


def owner(run, mode):
    write_role(run, "owner")
    event(run, "owner", cwd=os.getcwd(), env={key: os.environ.get(key) for key in
          ("HOME", "USER", "LOGNAME", "PATH", "LANG", "TERM", "SHELL")})
    checked_tmux(run, "new-session", "-d", "-s", SESSION, "-x", "100", "-y", "28",
                 "-c", str(HERE), *args_for("first", run, mode))
    checked_tmux(run, "set-option", "-t", SESSION, "status", "off")
    server = int(checked_tmux(run, "display-message", "-p", "-t", SESSION, "#{pid}"))
    write_role(run, "tmux", server)
    first = checked_tmux(run, "display-message", "-p", "-t", SESSION, "#{pane_id}")
    second = checked_tmux(run, "split-window", "-d", "-v", "-P", "-F", "#{pane_id}", "-t", first,
                          "-c", str(HERE), *args_for("second", run, mode))
    put(run / "panes.json", {"first": first, "second": second})
    subprocess.Popen(args_for("helper", run, mode), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, close_fds=True)
    put(run / "panes-created", True)
    # The pre-ready barrier gives the external sampler time to measure all roles.
    started = wait_for(lambda: get(run / "reader-exit") or get(run / "reader-ready"), 20)
    if not started:
        return 71
    if (status := get(run / "reader-exit")) and not (run / "reader-ready").exists():
        event(run, "owner", phase="before-readiness", reader_status=status["status"])
        return status["status"]
    put(run / "ready", {"run": run.name, "owner": identity(os.getpid())})
    while True:
        result = tmux(run, "has-session", "-t", SESSION)
        if result.returncode:
            event(run, "owner", argv=result.args, status=result.returncode,
                  stdout=result.stdout, stderr=result.stderr)
            first_status = wait_for(lambda: get(run / "reader-exit"), 1)
            second_status = wait_for(lambda: get(run / "second-exit"), 1)
            if first_status and second_status:
                return first_status["status"] or second_status["status"]
            event(run, "owner", phase="terminal-lost", first=first_status, second=second_status)
            return 70
        time.sleep(0.20)


def first(run, mode):
    write_role(run, "first")
    child = subprocess.Popen(args_for("reader", run, mode), close_fds=True)
    status = child.wait()
    put(run / "reader-exit", {"status": status, "time_ns": time.monotonic_ns()})
    return status if status >= 0 else 128 - status


def reader(run, mode):
    write_role(run, "reader")
    subprocess.Popen(args_for("detached", run, mode), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    if not wait_for(lambda: (run / "panes-created").exists(), 15):
        return 72
    if mode == "startup":
        put(run / "pre-ready", {"time_ns": time.monotonic_ns()})
        return 42 if wait_for(lambda: (run / "startup-release").exists(), 15) else 73
    put(run / "reader-ready", {"time_ns": time.monotonic_ns()})
    print(f"READER {run.name} {os.getpid()}", flush=True)
    for line in sys.stdin:
        value = line.strip()
        if value == "quit":
            return 0
        if value.startswith("challenge "):
            nonce = value.removeprefix("challenge ")
            print(f"REPLY {run.name} {os.getpid()} {nonce}", flush=True)
    return 74


def second(run, mode):
    write_role(run, "second")
    for line in sys.stdin:
        value = line.strip()
        if value == "quit":
            put(run / "second-exit", {"status": 0, "time_ns": time.monotonic_ns()})
            return 0
        if value.startswith("challenge "):
            nonce = value.removeprefix("challenge ")
            print(f"SECOND {run.name} {os.getpid()} {nonce}", flush=True)
    return 75


def passive(run, role, mode):
    grace_delay = get(run / "grace-delay")
    delay = grace_delay if mode == "grace" and role == "detached" else 0.25
    termination = None

    def term(signum, frame):
        nonlocal termination
        if termination is None:
            termination = time.monotonic()
            event(run, role, phase="SIGTERM", delay_seconds=delay)

    signal.signal(signal.SIGTERM, term)
    write_role(run, role)
    last = None
    while termination is None or time.monotonic() - termination < delay:
        if role == "detached":
            challenge = get(run / "child-challenge")
            if challenge and challenge != last:
                put(run / "child-reply", {"run": run.name, "pid": os.getpid(), "nonce": challenge,
                                        "time_ns": time.monotonic_ns()})
                last = challenge
        time.sleep(0.08)
    event(run, role, phase="graceful-exit")
    return 0


def main():
    os.umask(0o077)
    role, path, mode = sys.argv[1:]
    run = Path(path)
    if os.getuid() == 0 or not run.is_dir() or run.stat().st_uid != os.getuid():
        raise RuntimeError("Workload must run unprivileged in its own private directory")
    calls = {"owner": owner, "first": first, "reader": reader, "second": second}
    if role in ("detached", "helper"):
        return passive(run, role, mode)
    try:
        status = calls[role](run, mode)
    except (subprocess.SubprocessError, ValueError, OSError) as exc:
        event(run, role, error=str(exc))
        raise
    if role == "owner":
        put(run / "owner-exit", {"status": status, "time_ns": time.monotonic_ns()})
    return status if status >= 0 else 128 - status


if __name__ == "__main__":
    raise SystemExit(main())
