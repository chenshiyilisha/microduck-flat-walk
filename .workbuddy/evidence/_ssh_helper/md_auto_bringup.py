#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Programmatic hands-free bring-up via firmware auto_recover / limp_fall / stand_test.

Why this exists: the board starts side-lying with driving off (Bringup::Limp).
main.rs:5445 auto_recover requires bringup==Ready, so it never fires until torque
is brought up. `robot.init` has no tilt gate (unlike `robot.enable`), so one
`robot.init` transitions Limp->Ready, then firmware limp_fall / auto_recover
requests stand_test to recover upright hands-free (12-20 cold-start verified).

Guards: read state before write, autonomous must be OFF, auto_recover=true in
toml, stand_test skill present, single init (no replay), 10 Hz posture + journal
watch, timeout/low-voltage abort with `robot.relax` rollback, full evidence JSON.
Never calls robot.enable / robot.do / autonomous / move / head.
"""
import json
import os
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"
TOML = "/etc/robot/feetech-ft5/robotd.toml"
OUT = "/tmp/md_auto_bringup.json"
MAX_S = float(sys.argv[1]) if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else 45.0
MIN_V = 6.5
UPRIGHT_TILT = 10.0
HOLD_S = 2.0
# An untorqued, crouched seat is the intended standby after md_safe_relax.py.
# Sending robot.init there re-powers the folded legs and tips the robot over
# (12-25 12:50 error 130): refuse to "bring up" a robot that is already safe.
SEATED_TILT_MAX = 35.0
CROUCH_KNEE_RAD = 0.60
SAFETY_STATE = "/tmp/md_safety_guard.json"
SAFETY_STATE_MAX_AGE_S = 15.0


def soft_warning_blocked(path=SAFETY_STATE, now=None):
    """Unified safety guard soft warning (low V / motor warm / CPU hot) blocks power-on."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        ts = d.get("ts")
        now = time.time() if now is None else now
        if not isinstance(ts, (int, float)) or now - float(ts) > SAFETY_STATE_MAX_AGE_S:
            return False
        return d.get("soft_warning") is True
    except Exception:
        return False


def seated_safe(s):
    """Pure guard: already in the safe seated standby -> never call robot.init."""
    if not s:
        return False
    tilt = s.get("tilt_deg")
    knees = s.get("knees_rad") or []
    return (tilt is not None and tilt <= SEATED_TILT_MAX
            and not s.get("fallen")
            and bool(knees) and max(abs(k) for k in knees) >= CROUCH_KNEE_RAD
            and s.get("torque") is False)


def call(method, params=None, to=5):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(to)
    s.connect(SOCK)
    req = {"jsonrpc": "2.0", "method": method, "id": 1}
    if params is not None:
        req["params"] = params
    s.sendall((json.dumps(req) + "\n").encode())
    buf = b""
    while True:
        try:
            c = s.recv(65536)
        except Exception:
            break
        if not c:
            break
        buf += c
        if b"\n" in buf:
            break
    s.close()
    return json.loads(buf.decode("utf-8", "replace"))


def bus():
    d = call("robot.busStatus").get("result") or {}
    g = d.get("home_start_guard") or {}
    n = d.get("native") or {}
    return {
        "t": round(time.time() - t0, 2),
        "tilt_deg": g.get("tilt_deg"),
        "ready": g.get("ready"),
        "reason": g.get("reason"),
        "homed": d.get("homed"),
        "policy_enabled": d.get("policy_enabled"),
        "active_model": d.get("active_model"),
        "mode": d.get("mode"),
        "torque": n.get("torque_enabled"),
        "voltage": d.get("nominal_voltage"),
        "home_recovery": d.get("home_recovery"),
    }


def journal_lines(since):
    try:
        r = subprocess.run(["journalctl", "-u", "robotd", "--no-pager", "--since",
                            "@" + str(int(since))], capture_output=True, text=True, timeout=5)
        keys = ("auto-recover", "limp_fall", "stand_test", "homing", "Homing",
                "upright", "fallen", "robot.init")
        return [l[-280:] for l in r.stdout.splitlines() if any(k in l for k in keys)]
    except Exception:
        return []


if "--selftest" in sys.argv:
    import ast
    tree = ast.parse(open(__file__, encoding="utf-8").read())
    calls = [n.args[0].value for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "call" and n.args
             and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)]
    checks = [
        ("init_once", calls.count("robot.init") == 1),
        ("relax_rollback", "robot.relax" in calls),
        ("no_enable", "robot.enable" not in calls),
        ("no_do", "robot.do" not in calls),
        ("no_autonomous", "robot.autonomous" not in calls),
        ("no_move", "robot.move" not in calls),
        ("guards", UPRIGHT_TILT <= 10.0 and MIN_V >= 6.0 and HOLD_S >= 1.0),
        ("seated_standby_guard", seated_safe(
            {"tilt_deg": 10.17, "fallen": False, "knees_rad": [1.2655, 1.2548], "torque": False})),
        ("seated_guard_rejects_down", not seated_safe(
            {"tilt_deg": 87.29, "fallen": True, "knees_rad": [1.2, 1.1], "torque": False})),
        ("seated_guard_rejects_powered", not seated_safe(
            {"tilt_deg": 10.17, "fallen": False, "knees_rad": [1.2655, 1.2548], "torque": True})),
        ("main_guard", 'if __name__ == "__main__":' in open(__file__, encoding="utf-8").read()),
    ]
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "guard.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"ts": 1000.0, "soft_warning": True}, f)
        checks.append(("soft_warning_blocks_init", soft_warning_blocked(p, now=1001.0)))
        checks.append(("soft_warning_stale_ignored", not soft_warning_blocked(p, now=1020.0)))
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"ts": 1000.0, "soft_warning": False}, f)
        checks.append(("soft_warning_off", not soft_warning_blocked(p, now=1001.0)))
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(x[1] for x in checks), len(checks),
                                 "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    sys.exit(0 if all(x[1] for x in checks) else 1)

if __name__ == "__main__":
    t0 = time.time()
    before = bus()
    toml = open(TOML, encoding="utf-8").read()
    autorecover = "auto_recover = true" in toml
    limpfall = '"limp_fall" = true' in toml or "limp_fall = true" in toml
    pol = (call("robot.policies").get("result") or {})
    skills = pol.get("skills") or []
    autod = subprocess.run(["robotctl", "autonomous"], capture_output=True, text=True).stdout.strip()
    autonomous_off = "is off" in autod

    rec = {"t0": time.time(), "before": before, "preflight": {
        "auto_recover": autorecover, "limp_fall": limpfall,
        "stand_test_skill": "stand_test" in skills,
        "autonomous_off": autonomous_off, "autod": autod,
        "skills": skills, "init_rpc": None, "samples": [], "journal": [],
        "verdict": "NOT_RUN"}}

    if not (autorecover and limpfall and "stand_test" in skills and autonomous_off):
        rec["verdict"] = "PREFLIGHT_REFUSE"
        json.dump(rec, open(OUT, "w"), ensure_ascii=False, indent=2)
        print(json.dumps({"verdict": "PREFLIGHT_REFUSE", "preflight": rec["preflight"]},
                         ensure_ascii=False), flush=True)
        sys.exit(2)

    # Read the real posture (including knees from the state frame) before powering on.
    try:
        _safe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "md_safe_relax.py")
        if _safe not in sys.path:
            sys.path.insert(0, os.path.dirname(_safe))
        import md_safe_relax as _sr
        pre_snap = _sr.snap()
    except Exception as e:
        pre_snap = {"snap_error": type(e).__name__ + ":" + str(e)[:120]}
    rec["preflight"]["pre_snap"] = pre_snap
    if seated_safe(pre_snap):
        rec["verdict"] = "ALREADY_SEATED_SAFE_NO_INIT"
        rec["after"] = pre_snap
        rec["elapsed_s"] = round(time.time() - t0, 2)
        json.dump(rec, open(OUT, "w"), ensure_ascii=False, indent=2)
        print(json.dumps({"verdict": rec["verdict"], "pre_snap": pre_snap,
                          "note": "seated standby is safe; do not robot.init (would tip over)"},
                         ensure_ascii=False), flush=True)
        sys.exit(0)

    soft = soft_warning_blocked() and "--override-soft-warning" not in sys.argv
    rec["preflight"]["soft_warning_blocks_init"] = soft
    if soft:
        rec["verdict"] = "PREFLIGHT_REFUSE_SOFT_WARNING"
        rec["after"] = pre_snap
        rec["elapsed_s"] = round(time.time() - t0, 2)
        json.dump(rec, open(OUT, "w"), ensure_ascii=False, indent=2)
        print(json.dumps({"verdict": rec["verdict"], "safety_state": SAFETY_STATE,
                          "note": "unified safety guard soft warning; torque stays off"},
                         ensure_ascii=False), flush=True)
        sys.exit(3)

    rec["preflight"]["init_rpc"] = call("robot.init")
    print("INIT_RPC", json.dumps(rec["preflight"]["init_rpc"], ensure_ascii=False), flush=True)

    upright_since = None
    seen = set()
    verdict = "TIMEOUT_STILL_DOWN"
    try:
        while time.time() - t0 < MAX_S:
            s = bus()
            rec["preflight"]["samples"].append(s)
            for line in journal_lines(t0 - 2):
                if line not in seen:
                    seen.add(line)
                    rec["preflight"]["journal"].append(
                        {"t": round(time.time() - t0, 2), "line": line})
            v = s.get("voltage")
            if v is not None and float(v) < MIN_V:
                verdict = "ABORT_LOW_VOLTAGE"
                break
            t = s.get("tilt_deg")
            # Upright HOME hold is a valid hands-free recovery: policy_enabled=False
            # is expected once stand_test returns to HOME (torque on, guard ready).
            ok = (t is not None and t <= UPRIGHT_TILT and s.get("ready")
                  and s.get("homed") and s.get("torque") and not s.get("home_recovery"))
            if ok:
                if upright_since is None:
                    upright_since = time.time()
                elif time.time() - upright_since >= HOLD_S:
                    verdict = "AUTO_BRINGUP_OK"
                    break
            else:
                upright_since = None
            time.sleep(0.1)
    except Exception as e:
        verdict = "ABORT_EXC:" + type(e).__name__ + ":" + str(e)[:120]
    finally:
        rec["after"] = bus()
        rec["verdict"] = verdict
        rec["elapsed_s"] = round(time.time() - t0, 2)
        if verdict != "AUTO_BRINGUP_OK":
            # Safe relax rollback (official sit -> torque off / fanhao Select 2s):
            # if still upright, sit first so releasing torque cannot drop the robot.
            after = rec.get("after") or {}
            if after.get("ready") and (after.get("tilt_deg") or 999) <= UPRIGHT_TILT:
                safe = os.path.join(os.path.dirname(os.path.abspath(__file__)), "md_safe_relax.py")
                try:
                    p = subprocess.run([sys.executable, safe, "--json"], capture_output=True,
                                       text=True, timeout=20)
                    rec["rollback"] = json.loads(p.stdout.strip().splitlines()[-1])
                    rec["rollback_path"] = "md_safe_relax"
                except Exception as e:
                    rec["rollback"] = call("robot.relax")
                    rec["rollback_path"] = "bare_relax_fallback:" + type(e).__name__
            else:
                rec["rollback"] = call("robot.relax")
                rec["rollback_path"] = "bare_relax_already_down"
        json.dump(rec, open(OUT, "w"), ensure_ascii=False, indent=2)
        print(json.dumps({"verdict": verdict, "elapsed_s": rec["elapsed_s"],
                          "after": rec["after"], "n_samples": len(rec["preflight"]["samples"]),
                          "n_journal": len(rec["preflight"]["journal"])}, ensure_ascii=False),
              flush=True)
    sys.exit(0 if verdict == "AUTO_BRINGUP_OK" else 1)
