#!/usr/bin/env python3
"""Validate one service and scope pair before the gated matrix on the existing VM."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import time

import stage2 as run
from cases import run_pair

GO = run.ROOT / "ROOT-FIXTURE-SMOKE91-GO.json"
VALIDATED = run.ROOT / "evidence/limited-prerequisites-retry-4.json"
SMOKE_INDEX = 91


def authorize():
    data = json.loads(GO.read_text())
    if not data.get("END") or not data.get("scope", "").startswith("FIXTURE:"):
        raise RuntimeError("Fixture validation requires the lead's explicit release")
    name = data["manifest"]
    if not re.fullmatch(r"apparatus-\d{8}T\d{6}Z\.sha256", name):
        raise RuntimeError("Expected a unique immutable apparatus manifest")
    manifest = run.ROOT / "evidence" / name
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != data["frozen_manifest_sha256"]:
        raise RuntimeError("Reviewed fixture manifest changed")
    sealed = set()
    for row in manifest.read_text().splitlines():
        expected, filename = row.split(None, 1)
        path = Path(filename)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Frozen source changed: {path}")
        sealed.add(path)
    if Path(__file__).resolve() not in sealed or run.GO.exists():
        raise RuntimeError("Driver or authorization scope differs from the reviewed fixture release")
    return data


def bind_guest():
    observed = json.loads(VALIDATED.read_text())
    lease = json.loads((run.PRIVATE / "profile-lease.json").read_text())
    current_profile = run.HOME / ".config/agentworks"
    boot = run.BOOT_FILE.read_text().strip()
    if (not observed["guest_identity_verified"] or observed["native_name"] != run.VM
            or boot != observed["boot_id"] or current_profile.is_symlink()
            or current_profile.stat().st_ino != lease["staged_inode"] or lease["phase"] != "active"
            or observed["stage2_start_monotonic"] != int(run.START.read_text())):
        raise RuntimeError("Expected boot, current active profile lease or first-start clock differs")
    run.trusted_phase("before-fixture-smoke91")
    current = run.checked(run.native("fixture-smoke91-native-identity", run.LIMA, "shell", run.VM,
                                    "/bin/sh", "-c", "hostname; cat /proc/sys/kernel/random/boot_id"))
    ordinary = run.checked(run.guest("fixture-smoke91-cli-identity", "/bin/sh", "-c",
                                      "hostname; cat /proc/sys/kernel/random/boot_id"))
    if run.output(current).splitlines() != [run.VM, boot] or run.output(ordinary).splitlines() != [run.VM, boot]:
        raise RuntimeError("Bound guest identity changed before fixture setup")
    return boot


def scope_probe(boot):
    script = r'''set -eu
unit=$1
shift
/usr/bin/systemd-run --scope --unit="$unit" --property=KillMode=control-group "$@" -- /bin/sleep 4 &
child=$!
found=0
for try in 1 2 3 4 5 6 7 8 9 10; do
    snapshot=$(/usr/bin/systemctl show --property=Id --property=InvocationID --property=ControlGroup \
        --property=ActiveState --property=TimeoutStopUSec --property=KillMode "$unit")
    printf 'SNAPSHOT %s\n%s\n' "$try" "$snapshot"
    if printf '%s\n' "$snapshot" | /bin/grep -Fxq 'ActiveState=active'; then
        found=1
        break
    fi
    /bin/sleep .15
done
status=0
wait "$child" || status=$?
printf 'systemd_run_status=%s active_snapshot=%s\n' "$status" "$found"
after=$(/usr/bin/systemctl show --property=Id --property=ActiveState --property=ControlGroup "$unit")
printf 'AFTER\n%s\n' "$after"
[ "$status" -eq 0 ] && [ "$found" -eq 1 ] &&
    printf '%s\n' "$after" | /bin/grep -Fxq 'ActiveState=inactive' &&
    printf '%s\n' "$after" | /bin/grep -Fxq 'ControlGroup='
'''
    def probe(suffix, *extra):
        unit = f"{run.VM}-scope-{suffix}.scope"
        receipt = run.guarded_guest(f"scope-{suffix}-probe", boot, "/usr/bin/sudo", "-n",
                                    "/bin/sh", "-c", script, "sh", unit, *extra, timeout=20)
        text = run.output(receipt)
        snapshots = text.split("SNAPSHOT ")[1:]
        active = []
        for snapshot in snapshots:
            lines = snapshot.splitlines()[1:]
            props = {}
            for line in lines:
                if line.startswith(("systemd_run_status=", "AFTER")):
                    break
                if "=" in line:
                    key, value = line.split("=", 1)
                    props[key] = value
            if props.get("Id") == unit and props.get("ActiveState") == "active":
                active.append(props)
        if receipt["exit"] != 0 or len(active) != 1:
            return None
        props, = active
        if not props.get("InvocationID") or not props["ControlGroup"].endswith("/" + unit) or props["KillMode"] != "control-group":
            raise RuntimeError("Scope probe identity/membership properties were incomplete")
        return {"exit": receipt["exit"], "unit": unit, "props": props,
                "timeout_seconds": run.duration(props["TimeoutStopUSec"])}

    proposed = probe("matched91", "--property=TimeoutStopSec=5s")
    matched = proposed is not None and proposed["timeout_seconds"] == 5
    if matched:
        measured = proposed
    else:
        measured = probe("default91")
        if measured is None:
            raise RuntimeError("No qualified active fallback scope timeout snapshot")
    actual = measured["timeout_seconds"]
    delay = max(12, actual + 4)
    stored = run.PRIVATE / "scope-qualification.json"
    if stored.exists():
        old = run.PRIVATE / "scope-qualification-smoke90.json"
        if old.exists():
            raise RuntimeError("Original timeout qualification archive already exists")
        stored.rename(old)
    (run.PRIVATE / "grace-delay").write_text(f"{delay}\n")
    result = {"matched": matched, "scope_stop_seconds": actual,
              "grace_delay_seconds": delay, "active_requested": proposed, "active_effective": measured}
    stored.write_text(json.dumps(result, indent=2) + "\n")
    (run.ROOT / "evidence" / "scope-timeout-smoke91.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result), flush=True)


def stage_fixture(boot):
    inventory = run.checked(run.guarded_guest(
        "smoke91-before-update-owned-units", boot, "/usr/bin/sudo", "-n", "/usr/bin/systemctl",
        "list-units", "--all", "--no-legend", "--plain", f"{run.VM}-*.service", f"{run.VM}-*.scope",
    ))
    if run.output(inventory).strip():
        raise RuntimeError("Prior smoke still has loaded owned units; refusing fixture update")
    updated = run.ROOT / "fixture-smoke91/guest.py"
    remote = f"{run.SPOOL}/guest-smoke91.py"
    run.checked(run.agw("smoke91-upload-corrected-guest", "vm", "scp", str(updated), f"{run.VM}:{remote}"))
    staged = run.checked(run.guarded_guest("smoke91-staged-file-hash", boot, "/usr/bin/sha256sum", remote))
    expected = hashlib.sha256(updated.read_bytes()).hexdigest()
    if run.output(staged).split()[0] != expected:
        raise RuntimeError("Corrected fixture upload changed bytes")
    target = f"/opt/{run.VM}/guest.py"
    run.checked(run.guarded_guest("smoke91-install-exact-fixture", boot, "/usr/bin/sudo", "-n", "/usr/bin/install",
                                  "-T", "-m", "0755", "-o", "root", "-g", "root", remote, target))
    installed = run.checked(run.guarded_guest("smoke91-installed-file-hash", boot, "/usr/bin/sha256sum", target))
    if run.output(installed).split()[0] != expected:
        raise RuntimeError("Installed corrected guest fixture differs from its reviewed hash")
    scope_probe(boot)


def smoke(boot):
    qualification = json.loads((run.PRIVATE / "scope-qualification.json").read_text())
    summaries = {}
    for candidate, letter in (("service", "v"), ("scope", "s")):
        status = run_pair(candidate, SMOKE_INDEX, "explicit", qualification["matched"], boot)
        result_path = run.ROOT / "evidence" / f"{run.VM}-{letter}{SMOKE_INDEX}-result.json"
        row = json.loads(result_path.read_text())
        known = row.get("a_at_window_tracked") or {}
        summaries[candidate] = {"fixture_error": row.get("fixture_error"),
                                "cleanup_errors": row["cleanup_errors"],
                                "original_group_stopped": row.get("a_stopped"),
                                "sibling_identity_same": row.get("b_same"),
                                "event_window_tracked": known,
                                "receipt": result_path.name, "driver_exit": status}
        if status:
            break
    (run.ROOT / "evidence" / "fixture-validation-smoke91.json").write_text(
        json.dumps(summaries, indent=2) + "\n")
    print(json.dumps(summaries), flush=True)
    successful = set(summaries) == {"service", "scope"} and all(
        row["driver_exit"] == 0 and row["fixture_error"] is None and row["original_group_stopped"]
        and row["sibling_identity_same"] and row["event_window_tracked"].get("live") == []
        for row in summaries.values()
    )
    return successful, any(row["driver_exit"] for row in summaries.values())


def main():
    os.umask(0o077)
    signal.signal(signal.SIGTERM, run.observe_termination)
    permission = authorize()
    with run.PHASE_LOCK.open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            now = time.monotonic_ns()
            start = int(run.START.read_text())
            if now >= start + 75 * 60 * 10**9:
                raise RuntimeError("Insufficient time for bounded fixture validation before cleanup")
            boot = bind_guest()
            stage_fixture(boot)
            passed, residue = smoke(boot)
            if residue:
                raise RuntimeError("Fixture smoke did not verify pair cleanup")
            if not passed:
                print("Fixture smoke evidence incomplete. Holding owned guest for lead decision.", flush=True)
                return 2
            if not permission.get("run_full_after_valid_smoke", False):
                print("Fixture smoke passed. Holding owned guest for the lead's next gate.", flush=True)
                return 0
            print("Both smoke pairs passed. Running the full 18-case matrix.", flush=True)
            run.matrix()
        except BaseException as error:
            detail = {"type": type(error).__name__, "error": str(error)}
            (run.ROOT / "evidence" / "fixture-validation-smoke91-error.json").write_text(json.dumps(detail, indent=2) + "\n")
            print(json.dumps(detail), flush=True)
            run.cleanup()
            return 1
        return run.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
