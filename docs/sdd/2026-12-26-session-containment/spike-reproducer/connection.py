import datetime
import errno
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import signal
import struct
import subprocess
import termios
import time

from record import ROOT


def utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def process_identity(pid):
    stat = Path(f"/proc/{pid}/stat")
    try:
        fields = stat.read_text().rsplit(") ", 1)[1].split()
        return {"pid": pid, "start": int(fields[19]), "state": fields[0],
                "comm": Path(f"/proc/{pid}/comm").read_text().strip()}
    except (FileNotFoundError, ProcessLookupError):
        return None


def connected_children(pid):
    found = []
    pending = [pid]
    while pending:
        parent = pending.pop()
        try:
            children = Path(f"/proc/{parent}/task/{parent}/children").read_text().split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        for child in children:
            if state := process_identity(int(child)):
                found.append(state)
                pending.append(state["pid"])
    return found


class Connection:
    """A single controller process and its original captured transport."""

    def __init__(self, label, argv, *, terminal=False):
        self.path = ROOT / "evidence" / label
        self.argv = argv
        self.terminal = terminal
        self.start = utc()
        self.start_ns = time.monotonic_ns()
        self.stdout_path = Path(str(self.path) + ".stdout.tmp")
        self.stderr_path = Path(str(self.path) + ".stderr.tmp")
        self.input = []
        self.stdout = self.stdout_path.open("xb")
        self.stderr = self.stderr_path.open("xb")
        self.master = None
        if terminal:
            master, slave = pty.openpty()
            self.master = master
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 38, 112, 0, 0))
            def create_terminal():
                os.setsid()
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)
            env = os.environ | {"TERM": "xterm-256color"}
            self.proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=self.stderr,
                                         preexec_fn=create_terminal, env=env)
            os.close(slave)
        else:
            self.proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=self.stdout,
                                         stderr=self.stderr, start_new_session=True)

    def wait_text(self, expected, timeout):
        end = time.monotonic() + timeout
        encoded = expected.encode()
        while time.monotonic() < end:
            self.pump(0.10)
            if encoded in self.stdout_path.read_bytes():
                return
            if self.proc.poll() is not None:
                break
        raise RuntimeError(f"Controller output did not reach expected marker {expected!r}")

    def pump(self, timeout):
        if self.master is None:
            time.sleep(timeout)
            return False
        if not select.select([self.master], [], [], timeout)[0]:
            return False
        try:
            new = os.read(self.master, 16384)
        except OSError as exc:
            if exc.errno != errno.EIO:
                raise
            return False
        if not new:
            return False
        self.stdout.write(new)
        self.stdout.flush()
        return True

    def send(self, payload):
        if self.master is None:
            raise RuntimeError("Connection has no terminal")
        self.input.append({"at_ns": time.monotonic_ns(), "hex": payload.hex()})
        os.write(self.master, payload)

    def finish(self, reason, *, disconnect=False):
        children = connected_children(self.proc.pid)
        if self.proc.poll() is None and disconnect:
            self.signal_group(signal.SIGTERM)
        end = time.monotonic() + 5
        while self.proc.poll() is None and time.monotonic() < end:
            self.pump(0.10)
        if self.proc.poll() is None:
            self.signal_group(signal.SIGKILL)
        self.proc.wait(timeout=5)
        while self.pump(0):
            pass
        if self.master is not None:
            os.close(self.master)
        self.stdout.close()
        self.stderr.close()
        details = {}
        for name, tmp in (("stdout", self.stdout_path), ("stderr", self.stderr_path)):
            raw = tmp.read_bytes()
            path = Path(str(self.path) + f".{name}.gz")
            path.write_bytes(gzip.compress(raw, mtime=0))
            details[name] = {"file": path.name, "bytes": len(raw),
                             "sha256_on_disk": hashlib.sha256(path.read_bytes()).hexdigest()}
            tmp.unlink()
        survivors = []
        for original in children:
            survivor = process_identity(original["pid"])
            if survivor and survivor["start"] == original["start"] and survivor["state"] != "Z":
                survivors.append(survivor)
        receipt = {"argv": self.argv, "pid": self.proc.pid, "start": self.start, "end": utc(),
                   "start_ns": self.start_ns, "end_ns": time.monotonic_ns(), "exit": self.proc.returncode,
                   "streams_closed": True, "waited": True, "terminal": self.terminal, "inputs": self.input,
                   "disconnect_requested": disconnect, "reason": reason, "streams": details,
                   "original_process_children": children, "live_process_children_after": survivors}
        Path(str(self.path) + ".json").write_text(json.dumps(receipt, indent=2) + "\n")
        return receipt

    def signal_group(self, signum):
        # This child alone created the process group and has not been reaped.
        if self.proc.returncode is None:
            try:
                os.killpg(self.proc.pid, signum)
            except ProcessLookupError:
                pass
