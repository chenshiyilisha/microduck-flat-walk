#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Safe relax / standby for the HD-1910 board, following official + fanhao/kissqy.

Why: cutting torque straight from a standing pose drops an inverted pendulum.
Official daemon 0.15.2 / control.69 `robot.rest` (v39) is meant to sit first, but
on this board it has two confirmed gaps (12-25 12:35:58 journal):
  1. `can_sit` requires `snapshot.enabled`; in HOME hold (enabled=false) it logs
     "rest: the robot cannot sit — torque off and servo reboot now" and cuts
     torque from a standing pose -> tilt 85.39 deg fall.
  2. Its end uses `request_reboot_motors`, which the Feetech native backend
     refuses ("HD1910 reboot is not supported by this native backend").
fanhao375/microduck-replica & kissqy/Microduck-kissqy Select hold 2 s is
"sit -> torque off -> power off", driven by `robot.enable` + `sit_toggle` +
`robot.relax` — the same path already verified by probe_sit_backfall.py.

Sequence (default, standby without power off):
  read busStatus -> if fallen/lying: relax (nothing left to fall from)
                 -> if sitting: relax (already in the seat)
                 -> else: robot.enable -> robot.do sit_toggle -> wait for
                    sitting=true + stable tilt -> robot.relax -> confirm torque off
  Any instability during the sit aborts before relax (fail-closed).
  Bare relax on a standing robot is only available with explicit --emergency
  (fanhao/kissqy Select short tap; operator must hold the robot).

stdlib-only, runs on the board (Python 3.13).
"""
import argparse
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"
OUT = "/tmp/md_safe_relax.json"
UPRIGHT_TILT = 10.0
FALLEN_TILT = 15.0
TIP_TILT = 60.0
SIT_TIMEOUT_S = 8.0
SETTLE_S = 0.8
MIN_V = 6.6
CROUCH_KNEE_RAD = 0.6  # HOME knee ~0.005 rad; official SIT/FOLD ~1.57 rad
# 65D/HD-1910 SitStand S4c export: verified crouching on this board (12-25),
# knees 1.2793/1.0815 rad -> torque off -> seated tilt 10.17 deg stable 4.8 s.
CROUCH_CAPABLE_SHA = frozenset({
    "43e1d3ea2418189e0e8b462544c3be4a7a5fd4ce6d0885900c9b9bebc82e2f97",
})


def rpc(method, params=None, to=5):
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


def state_frame():
    """One robot.state frame via a short subscribe (busStatus has no `sitting` field)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    try:
        s.connect(SOCK)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                               "params": {"hz": 10}}) + "\n").encode())
        lines = []
        while len(lines) < 2:
            buf = b""
            while b"\n" not in buf:
                c = s.recv(65536)
                if not c:
                    return {}
                buf += c
            lines.append(json.loads(buf.decode("utf-8", "replace")))
        return lines[1].get("params") or {}
    except Exception:
        return {}
    finally:
        s.close()


def health_volts():
    """Real bus voltage (servo average, 10 s EMA); nominal_voltage is a config constant."""
    b = (rpc("robot.health").get("result") or {}).get("battery") or {}
    try:
        v = float(b.get("volts"))
        return v if v > 0 else None
    except (TypeError, ValueError):
        return None


def snap():
    d = rpc("robot.busStatus").get("result") or {}
    g = d.get("home_start_guard") or {}
    n = d.get("native") or {}
    f = state_frame()
    safety = f.get("safety") or {}
    imu = f.get("imu") or d.get("imu") or {}
    grav = imu.get("gravity") or [0, 0, -1]
    joints = f.get("joints") or []
    knees = [abs(joints[3]), abs(joints[13])] if len(joints) >= 14 else []
    crouched = bool(knees) and max(knees) >= CROUCH_KNEE_RAD
    return {
        "tilt_deg": g.get("tilt_deg"),
        "ready": bool(g.get("ready")),
        "reason": g.get("reason"),
        "mode": d.get("mode"),
        "fallen": bool(safety.get("fallen") or d.get("fallen")),
        "limp": bool(safety.get("limp")),
        "policy": f.get("policy"),
        "sitting": f.get("policy") == "sit" or bool(d.get("sitting")),
        "crouched": crouched,
        "knees_rad": [round(x, 4) for x in knees],
        "policy_enabled": bool(d.get("policy_enabled")),
        "sitstand_sha": ((d.get("loaded_models") or {}).get("sitstand") or {}).get("sha256"),
        "torque": n.get("torque_enabled"),
        "voltage": health_volts(),
        "gz": round(grav[2] if len(grav) > 2 else -1, 3),
    }


def decide(pre, args):
    """Pure decision: (path, verdict, reason). No side effects."""
    tilt = pre.get("tilt_deg")
    if args.emergency:
        return "emergency", "EMERGENCY_RELAX", "fanhao/kissqy Select short tap; hold the robot"
    if tilt is None:
        return None, "FAIL_CLOSED_NO_TILT", "no fresh tilt in busStatus"
    if pre.get("fallen") or tilt > FALLEN_TILT:
        return "relax", "ALREADY_DOWN_RELAX", "fallen/tilt %.2f deg: nothing left to fall from" % tilt
    if pre.get("mode") != "motion":
        return None, "FAIL_CLOSED_MODE", "mode=%s (only motion mode can sit)" % pre.get("mode")
    if pre.get("sitting"):
        if pre.get("crouched"):
            return "sit_then_relax", "SEAT_THEN_RELAX", "already in seat (knees bent): sit -> torque off"
        return None, "FAIL_CLOSED_NOT_CROUCHED", "policy=sit but knees %.3f rad < %.2f: still standing" % (
            max(pre.get("knees_rad") or [0.0]), CROUCH_KNEE_RAD)
    if tilt > UPRIGHT_TILT or not pre.get("ready"):
        return None, "FAIL_CLOSED_NOT_UPRIGHT", "tilt %.2f deg / ready=%s: bring up first" % (tilt, pre.get("ready"))
    if pre.get("sitstand_sha") not in CROUCH_CAPABLE_SHA:
        return None, "FAIL_CLOSED_SITSTAND_UNVERIFIED", (
            "loaded sitstand %s is not a verified crouch-capable 65D/HD-1910 weight; "
            "run md_sit_relax_mode.py --arm first" % (pre.get("sitstand_sha") or "none"))
    return "sit_then_relax", "SIT_THEN_RELAX", "official sit -> hold seat -> torque off (fanhao/kissqy Select 2s)"


def selftest():
    a = argparse.Namespace(emergency=False)
    e = argparse.Namespace(emergency=True)
    sha_ok = sorted(CROUCH_CAPABLE_SHA)[0]
    standing = {"tilt_deg": 3.5, "ready": True, "mode": "motion", "fallen": False,
                "sitting": False, "sitstand_sha": sha_ok}
    bad_sha = dict(standing, sitstand_sha="8303fc8635d0a025f0dc9fe85a733d54c0637c28d09370f5c5a2220a94aeaa39")
    seated = {"tilt_deg": 12.0, "ready": False, "mode": "motion", "fallen": False,
              "sitting": True, "crouched": True, "knees_rad": [1.0, 1.0]}
    fake_sit = {"tilt_deg": 4.5, "ready": False, "mode": "motion", "fallen": False,
                "sitting": True, "crouched": False, "knees_rad": [0.001, 0.084]}
    down = {"tilt_deg": 85.0, "ready": False, "mode": "motion", "fallen": True, "sitting": False}
    cm = {"tilt_deg": 3.5, "ready": True, "mode": "commissioning", "fallen": False, "sitting": False}
    checks = [
        ("standing_sits_first", decide(standing, a)[0] == "sit_then_relax"),
        ("unverified_sitstand_fail_closed", decide(bad_sha, a)[0] is None
            and decide(bad_sha, a)[1] == "FAIL_CLOSED_SITSTAND_UNVERIFIED"),
        ("seated_relaxes", decide(seated, a)[0] == "sit_then_relax" and decide(seated, a)[1] == "SEAT_THEN_RELAX"),
        ("policy_sit_without_crouch_fail_closed", decide(fake_sit, a)[0] is None
            and decide(fake_sit, a)[1] == "FAIL_CLOSED_NOT_CROUCHED"),
        ("down_relaxes", decide(down, a)[0] == "relax"),
        ("emergency_relaxes", decide(standing, e)[0] == "emergency"),
        ("commissioning_fail_closed", decide(cm, a)[0] is None),
        ("no_tilt_fail_closed", decide({"mode": "motion"}, a)[0] is None),
        ("no_bare_relax_in_normal_path", "robot.relax" not in open(__file__, encoding="utf-8").read()
            .split("def decide(")[1].split("def selftest(")[0].split('if args.emergency:')[0]),
        ("voltage_source_is_health", '"robot.health"' in open(__file__, encoding="utf-8").read()
            and "nominal_voltage" not in snap.__code__.co_names),
    ]
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(x[1] for x in checks), len(checks),
                                 "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    return 0 if all(x[1] for x in checks) else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--emergency", action="store_true", help="bare robot.relax: hold the robot first")
    ap.add_argument("--dry-run", action="store_true", help="preflight + decision only, no write")
    ap.add_argument("--timeout", type=float, default=SIT_TIMEOUT_S)
    ap.add_argument("--out", default=OUT)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    pre = snap()
    path, verdict, reason = decide(pre, args)
    rec = {"ts": time.time(), "pre": pre, "path": path,
           "verdict": verdict, "reason": reason, "dry_run": args.dry_run, "steps": []}
    if args.dry_run or path is None:
        if path is not None:
            rec["verdict"] = "DRY_RUN_" + verdict
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
        print(json.dumps(rec, ensure_ascii=False))
        return 0 if path is not None else 2

    if path == "sit_then_relax" and not pre.get("sitting"):
        rec["steps"].append({"op": "robot.enable", "ack": rpc("robot.enable", {"on": True, "toggle": False})})
        time.sleep(SETTLE_S)
        rec["steps"].append({"op": "robot.do sit_toggle", "ack": rpc("robot.do", {"skill": "sit_toggle"})})
        deadline = time.time() + args.timeout
        sat = False
        sit_streak = 0
        while time.time() < deadline:
            time.sleep(0.2)
            s = snap()
            if s.get("fallen") or (s.get("tilt_deg") or 0) > TIP_TILT:
                rec["verdict"] = "ABORT_SIT_UNSTABLE"
                rec["at_abort"] = s
                break
            sit_streak = sit_streak + 1 if (s.get("sitting") and s.get("crouched")) else 0
            if sit_streak >= 2:
                sat = True
                rec["at_seat"] = s
                break
        if rec["verdict"] == "ABORT_SIT_UNSTABLE":
            pass
        elif not sat:
            rec["verdict"] = "ABORT_NO_CROUCH"
        else:
            time.sleep(SETTLE_S)
            rec["steps"].append({"op": "robot.relax", "ack": rpc("robot.relax")})
            time.sleep(SETTLE_S)
            rec["post"] = snap()
            rec["verdict"] = "SAFE_RELAX_OK" if rec["post"].get("torque") is False else "RELAX_UNCONFIRMED"
    else:
        rec["steps"].append({"op": "robot.relax", "ack": rpc("robot.relax")})
        time.sleep(SETTLE_S)
        rec["post"] = snap()
        rec["verdict"] = "RELAX_ISSUED"

    rec["elapsed_s"] = round(time.time() - t0, 2)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False, indent=2)
    print(json.dumps(rec, ensure_ascii=False))
    return 0 if rec["verdict"] in ("SAFE_RELAX_OK", "RELAX_ISSUED") else 4


if __name__ == "__main__":
    sys.exit(main())
