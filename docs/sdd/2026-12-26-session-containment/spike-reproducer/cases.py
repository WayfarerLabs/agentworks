#!/usr/bin/env python3
"""Drive prepared guest lifecycle cases through the pinned CLI after Stage 2 setup."""
import argparse
import gzip
import json
import os
import re
import shlex
import time
import uuid

from connection import Connection
from record import ROOT, capture

VM = (ROOT / "prefix").read_text().strip()
AGW = str(ROOT / "controller-sdk/bin/agw")
MATRIX = ("startup", "disconnect", "helper", "pane", "explicit", "grace", "owner", "terminal", "lost-reply")
ROLES = {"owner", "tmux", "first", "reader", "second", "detached", "helper"}


def agw_argv(*args):
    return [AGW, *args]


def run_argv(operation, run, *extra):
    return agw_argv("vm", "exec", VM, "--", "/usr/bin/sudo", "-n", "/usr/bin/python3",
                    "-B", f"/opt/{VM}/guest.py", operation, run, *map(str, extra))


def key(identity):
    return tuple(identity[item] for item in ("boot", "pid", "start"))


def checked(result):
    if result["exit"] != 0:
        raise RuntimeError(f"Command exit {result['exit']}; {result['streams']['stderr']['file']}")
    return result


def json_out(receipt):
    path = ROOT / "evidence" / receipt["streams"]["stdout"]["file"]
    rows = gzip.decompress(path.read_bytes()).decode().splitlines()
    return [json.loads(line) for line in rows if line.startswith("{")]


def match_role(data, role):
    return data["roles"].get(role, {}).get("same_identity", False)


def setup_verified(data):
    group = data["group_state"]
    return group and group["exists"] and ROLES == set(data["roles"]) and all(
        role["same_identity"] and role["current"]["cgroup"] == group["group"]
        and int(role["current"]["uid"][1]) > 0 and role["current"]["uid"][0] == role["current"]["uid"][1]
        for role in data["roles"].values()
    )


def stopped(data):
    group = data["group_state"]
    return bool(group and (not group["exists"] or
                ("populated 0" in (group["events"] or "").splitlines() and not group["pids"]))
                and set(data["roles"]) == ROLES
                and not any(role["same_identity"] for role in data["roles"].values()))


def duration(value):
    if value in ("infinity", ""):
        raise RuntimeError(f"Scope stop duration cannot fit observation: {value!r}")
    scales = {"h": 3600, "min": 60, "s": 1, "ms": .001, "us": .000001}
    tokens = re.findall(r"(\d+(?:\.\d+)?)(min|ms|us|h|s)", value)
    if not tokens:
        raise RuntimeError(f"Unknown effective scope timeout: {value}")
    return sum(float(number) * scales[unit] for number, unit in tokens)


class Pair:
    def __init__(self, candidate, number, case, matched_timeout, authorized_boot):
        self.candidate = candidate
        self.case = case
        self.number = number
        self.matched_timeout = candidate == "service" or matched_timeout
        self.prefix = f"{VM}-{'v' if candidate == 'service' else 's'}{number:02d}"
        self.a = self.prefix + "a"
        self.b = self.prefix + "b"
        self.boot = authorized_boot
        self.count = 0
        self.allocated = []
        self.record = {}
        self.groups = {}
        self.term_type = candidate
        self.grace_delay = float((ROOT / "private" / "grace-delay").read_text())

    def receipt(self, operation, run, *args, timeout=25):
        self.count += 1
        label = f"{self.prefix}-{self.count:03d}-{run[-1]}-{operation}"
        return capture(label, run_argv(operation, run, *args), timeout=timeout)

    def op(self, operation, run, *args, timeout=25):
        return json_out(checked(self.receipt(operation, run, *args, timeout=timeout)))

    def sample(self, run):
        row, = self.op("inspect", run)
        assert row["props"].get("Id") in (f"{run}.{self.term_type}", None, "")
        group = row["group_state"]
        if run in self.groups:
            assert group and group["group"] == self.groups[run]
        elif group:
            self.groups[run] = group["group"]
        return row

    def query(self, run):
        row, = self.op("case-state", run)
        return row

    def wait(self, description, callback, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if answer := callback():
                return answer
            time.sleep(.20)
        raise RuntimeError(f"Wait expired: {description}")

    def launch_request(self, run, channel):
        return Connection(f"{self.prefix}-{run[-1]}-{channel}-launch", run_argv("request", run, channel))

    def challenge(self, run, role="first", expected=None):
        nonce = uuid.uuid4().hex[:16]
        row, = self.op("challenge", run, role, nonce)
        name = "reader" if role == "first" else role
        original = row["roles"][name]["recorded"]
        if not row["roles"][name]["same_identity"] or (expected and key(original) != key(expected)):
            raise RuntimeError("Challenge reply identity changed")
        if role == "detached":
            reply = row["reply"]
            assert reply["run"] == run and reply["nonce"] == nonce and reply["pid"] == original["pid"]
        return row

    def ready(self, run, pre_ready=False):
        def check():
            data = self.sample(run)
            if setup_verified(data) and (data["pre_ready"] if pre_ready else data["ready"]):
                return data
            return None
        data = self.wait(f"verified membership/readiness of {run}", check)
        props = data["props"]
        role_ids = data["roles"]
        assert {role["recorded"]["boot"] for role in role_ids.values()} == {self.boot}
        assert len({role["recorded"]["uid"][1] for role in role_ids.values()}) == 1
        detached = role_ids["detached"]
        assert detached["recorded"]["sid"] == detached["recorded"]["pid"]
        assert detached["recorded"]["tty"] == 0 and detached["terminal_fds"] == ["/dev/null"] * 3
        assert data["launcher"]["instance"]["cgroup"] != data["group_state"]["group"]
        assert not any("/dev/pts" in item for item in data["launcher"]["terminal_fds"])
        state = self.query(run)
        observer = state["observer"]
        assert observer["self"]["ppid"] == 1
        assert data["launcher"]["instance"]["ppid"] == 1
        first_group = state["first-group-sample"]
        assert first_group["group"]["group"] == data["group_state"]["group"]
        assert observer["started_ns"] < data["launcher"]["started_ns"] <= first_group["at_ns"]
        for descriptor_map in (observer["all_fds"], data["launcher"]["all_fds"]):
            assert not any("/dev/pts/" in item for item in descriptor_map.values())
        pane_report, = self.op("panes", run)
        pane_table = [line.split("|") for line in pane_report["stdout"].splitlines()]
        assert sorted(int(row[1]) for row in pane_table) == sorted(
            role_ids[name]["recorded"]["pid"] for name in ("first", "second"))
        assert all(row[2].startswith("/dev/pts/") for row in pane_table)
        assert observer["self"]["cgroup"] != data["group_state"]["group"]
        assert not any("/dev/pts" in item for item in observer["terminal_fds"])
        assert props["ActiveState"] == "active" and props["KillMode"] == "control-group"
        effective = duration(props["TimeoutStopUSec"])
        if self.matched_timeout:
            assert effective == 5
        if self.candidate == "service":
            assert props["Type"] == "exec" and props["Restart"] == "no"
            assert props.get("InvocationID") and int(props["MainPID"]) == role_ids["owner"]["recorded"]["pid"]
        else:
            assert props.get("MainPID") in (None, "", "0")
        return data

    def attach(self, data):
        shell = Connection(f"{self.prefix}-pty-attach", agw_argv("vm", "shell", VM), terminal=True)
        try:
            time.sleep(.5)
            shell.send(b"printf '\\nSC_BOOT='; /bin/cat /proc/sys/kernel/random/boot_id\n")
            shell.wait_text("SC_BOOT=" + self.boot, 12)
            socket = f"/run/{VM}/r/{self.a}/tmux.sock"
            args = ("sudo", "-n", "-u", VM, "tmux", "-S", socket, "attach-session", "-t", "work")
            shell.send((shlex.join(args) + "\n").encode())
            reader = data["roles"]["reader"]["recorded"]["pid"]
            shell.wait_text(f"READER {self.a} {reader}", 12)
            nonce = uuid.uuid4().hex[:16]
            shell.send(f"challenge {nonce}\n".encode())
            shell.wait_text(f"REPLY {self.a} {reader} {nonce}", 8)
            shell.send(b"\x02")
            time.sleep(.1)
            shell.send(b"d")
            shell.wait_text("detached (from session work)", 8)
            shell.send(b"exit\n")
        except BaseException:
            shell.finish("PTY attachment or detachment failed", disconnect=True)
            raise
        return shell.finish("normal tmux detach and guest shell exit")

    def allocate(self, run, mode):
        self.op("allocate", run, self.candidate, mode,
                "yes" if self.matched_timeout else "no", self.grace_delay)
        self.allocated.append(run)
        self.op("arm-sampler", run, 210)
        self.wait("outside sampler identity", lambda: self.query(run)["observer"])

    def observe_event(self, before, b_reader, lost_reply=False):
        a = self.a
        case = self.case
        window = 15.0
        arm_delay = 0
        expectation = "stopped"
        start_ns = time.monotonic_ns()
        if case == "startup":
            self.op("startup-release", a)
        elif case == "disconnect":
            self.record["pty"] = self.attach(before)
            assert self.record["pty"]["exit"] == 0
            expectation = "running"
        elif case == "helper":
            self.op("stop-helper", a)
            expectation = "running"
        elif case == "pane":
            self.op("pane-quit", a, "first")
            self.wait("first pane reader exited", lambda: not match_role(self.sample(a), "reader"))
            self.challenge(a, "second", before["roles"]["second"]["recorded"])
            self.challenge(a, "detached", before["roles"]["detached"]["recorded"])
            start_ns = time.monotonic_ns()
            self.op("pane-quit", a, "second")
        elif case in ("explicit", "grace"):
            actual = duration(before["props"]["TimeoutStopUSec"])
            window = max(window, actual + 10) if case == "grace" else window
            result, = self.op("stop", a, int(actual + 10), timeout=int(actual + 15))
            self.record["stop"] = result
        elif case in ("owner", "terminal"):
            trigger, = self.op("arm-trigger", a, "owner" if case == "owner" else "tmux", 8)
            self.record["offline_trigger_dispatch"] = trigger
            self.record["offline_clients_ended_local_ns"] = time.monotonic_ns()
            arm_delay = 8
        elif lost_reply:
            expectation = "running"
        elapsed = (time.monotonic_ns() - start_ns) / 1_000_000_000
        local_wait = arm_delay + window + 1.25
        if elapsed < local_wait:
            time.sleep(local_wait - elapsed)
        after = self.sample(a)
        after_b = self.challenge(self.b, expected=b_reader)
        b_same = all(
            role["same_identity"] and key(role["recorded"]) ==
            key(self.record["b_before"]["roles"][name]["recorded"])
            for name, role in after_b["roles"].items()
        ) and set(after_b["roles"]) == ROLES
        tracked_at_window = None
        if expectation == "stopped":
            tracked_at_window, = self.op("original-identities", a)
        if expectation == "running":
            self.challenge(a, expected=before["roles"]["reader"]["recorded"])
            assert key(after["roles"]["owner"]["current"]) == key(before["roles"]["owner"]["recorded"])
        self.record.update(a_after=after, b_reply_after=after_b, expectation=expectation,
                           event_window_seconds=window, local_trigger_arm_seconds=arm_delay,
                           a_stopped=stopped(after),
                           a_at_window_tracked=tracked_at_window, b_same=b_same)

    def experiment(self):
        a, b = self.a, self.b
        self.allocate(b, "normal")
        self.op("request", b, "normal")
        b_before = self.ready(b)
        b_reader = b_before["roles"]["reader"]["recorded"]
        self.record["b_before"] = b_before
        self.record["b_reply_before"] = self.challenge(b, expected=b_reader)
        self.allocate(a, self.case if self.case in ("startup", "grace") else "normal")
        channel = {"disconnect": "after-ack", "lost-reply": "lost"}.get(self.case)
        if channel:
            request = self.launch_request(a, channel)
            try:
                barrier = self.wait("guest ACK barrier", lambda: self.query(a)["ack-barrier"])
                before = self.ready(a)
                if channel == "after-ack":
                    request.wait_text('"ack"', 5)
                    self.challenge(a, expected=before["roles"]["reader"]["recorded"])
                else:
                    assert b'"ack"' not in request.stdout_path.read_bytes()
                    assert request.proc.poll() is None
            finally:
                disconnect = request.finish("requested client disconnect at guest ACK barrier", disconnect=True)
                self.record["launch_disconnect"] = disconnect
            assert disconnect["exit"] != 0 and disconnect["waited"] and disconnect["streams_closed"]
            assert any(item["comm"] == "ssh" for item in disconnect["original_process_children"])
            assert not disconnect["live_process_children_after"]
            lookup = self.query(a)
            assert lookup["ack-barrier"] == barrier and lookup["release-ack"] is None
            assert lookup["group"] == before["group_state"]["group"]
            assert lookup["launcher"]["started_ns"] < barrier["time_ns"]
            self.record["fresh_lookup_before_release"] = lookup
            self.op("release-ack", a)
        else:
            self.op("request", a, "normal")
            before = self.ready(a, self.case == "startup")
        self.record["a_before"] = before
        assert before["group_state"]["group"] != b_before["group_state"]["group"]
        assert before["roles"]["owner"]["recorded"]["uid"] == b_before["roles"]["owner"]["recorded"]["uid"]
        if self.case not in ("startup", "lost-reply"):
            self.record["a_reply_before"] = self.challenge(a, expected=before["roles"]["reader"]["recorded"])
        self.observe_event(before, b_reader, self.case == "lost-reply")

    def cleanup(self):
        errors = []
        for run in self.allocated:
            try:
                self.op("journal", run)
                self.record[f"{run[-1]}_clean_before"] = self.sample(run)
                clean_before = self.record[f"{run[-1]}_clean_before"]
                active = clean_before["props"].get("ActiveState") in ("active", "activating", "deactivating")
                if active:
                    actual = duration(clean_before["props"]["TimeoutStopUSec"])
                    allowance = int(actual + 12)
                    self.op("stop", run, allowance, timeout=allowance + 6)
                clean_after = self.sample(run)
                self.record[f"{run[-1]}_clean_after"] = clean_after
                self.op("journal", run)
                self.op("end-auxiliary", run)
                self.op("reset", run)
                self.record[f"{run[-1]}_clean_state"] = self.query(run)
                (known,) = self.op("original-identities", run)
                self.record[f"{run[-1]}_cleanup_known_identities"] = known
                if (active or clean_after["group_state"]) and (not stopped(clean_after) or known["live"]):
                    errors.append(f"{run}: recorded cgroup or process identities survived explicit cleanup")
                checked(self.receipt("export", run, timeout=30))
            except Exception as exc:
                errors.append(f"{run}: {type(exc).__name__}: {exc}")
        self.record["cleanup_errors"] = errors
        return errors


def run_pair(candidate, number, case, matched, boot):
    pair = Pair(candidate, number, case, matched, boot)
    target = ROOT / "evidence" / f"{pair.prefix}-result.json"
    with target.open("x") as stream:
        stream.write(json.dumps({"case": case, "candidate": candidate, "state": "starting",
                                 "a": pair.a, "b": pair.b, "boot": boot}) + "\n")
    initial_ns = time.monotonic_ns()
    try:
        pair.experiment()
    except InterruptedError:
        raise
    except Exception as exc:
        pair.record["fixture_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        pair.cleanup()
        pair.record.update(case=case, candidate=candidate, a=pair.a, b=pair.b, boot=boot,
                           initial_ns=initial_ns, final_ns=time.monotonic_ns())
        target.write_text(json.dumps(pair.record, indent=2) + "\n")
    print(f"{pair.prefix} {case}: {pair.record.get('fixture_error', 'measurements captured')}", flush=True)
    return 1 if pair.record["cleanup_errors"] else 0


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("candidate", choices=("service", "scope"))
    p.add_argument("case", choices=MATRIX)
    p.add_argument("number", type=int)
    p.add_argument("--scope-match", action="store_true")
    a = p.parse_args()
    start = int((ROOT / "private" / "stage2-start-monotonic").read_text())
    if time.monotonic_ns() > start + 82 * 60 * 1_000_000_000:
        raise SystemExit("At cleanup cutoff; no new pair will start")
    boot = (ROOT / "private" / "guest-boot").read_text().strip()
    if not re.fullmatch(r"[0-9a-f-]{36}", boot):
        raise SystemExit("Guest boot not independently verified")
    return run_pair(a.candidate, a.number, a.case, a.scope_match, boot)


if __name__ == "__main__":
    raise SystemExit(main())
