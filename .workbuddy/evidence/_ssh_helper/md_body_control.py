#!/usr/bin/env python3
"""Layered full-control IPC client for MicroDuck control.69 (API 73), BOARD SIDE.

Contracts verified from local first-hand sources (control.69 tree):
  duck-ipc-proto/src/lib.rs:
    992  ROBOT_MOVE            continuous notification, MoveParams{vx,vy,vyaw} deny_unknown_fields
    994  ROBOT_HEAD            continuous notification, observation intent (NOT servo drive)
    998  ROBOT_CALIBRATION_HEAD discrete, direct joints 5..9, ttl_ms 1..2000, only with
                               policy/autonomy off + upright HOME + zero twist
    1001 ROBOT_LOOK            discrete, gaze IK -> HeadParams fed to robot.head
    1003 ROBOT_STOP            discrete, zeroes velocity (NOT limp)
    1005 ROBOT_ENABLE          discrete, policy on/off
    1023 ROBOT_INIT            discrete, power joints + ramp to HOME, needs no policy
    1029 ROBOT_RELAX           discrete, cut joint power -> robot collapses if unsupported
    1041 ROBOT_REST            discrete, sit + relax + reboot servos
    1052 ROBOT_DO              discrete, queues skill; ACK = admission, NOT completion
    1057 ROBOT_POSE            continuous, z -0.025..+0.010, roll/pitch +-0.26 (client-side bound)
    1061 ROBOT_MOUTH           continuous, opening 0..1
    1072 ROBOT_SOUND           continuous/notification or request, tag
    1151 ROBOT_AUTONOMOUS      discrete, {active: bool}
  duck-control/src/safety.rs:74 deadman_ms=500; 381 gate(intent_age)
  docs/design/autonomous.md §1: robot.autonomous is the brain switch; off by default.

Authorisation ladder (fail-closed, default READ only):
  READ      read-only RPCs                          always allowed
  EMERGENCY robot.stop / robot.relax                 ALWAYS allowed (halt & drop power never gated)
  EXPRESS   head/mouth/sound/look/calibrationHead   --allow-express
  POSTURE   init/relax/enable/do/rest/rebootMotors  --allow-posture
  MOTION    move/pose                               --allow-motion (strict physical gates)
  AUTONOMY  robot.autonomous                        --allow-autonomy (hard-refused unless
                                                    verified ship verdict; currently NOT_SHIPPABLE)

Every physical gate reads live state before writing. No ACK is reported as physical completion.
"""
import argparse
import json
import math
import os
import re
import socket
import sys
import time

SOCK = "/run/robotd.sock"
GUARD_STATE = "/tmp/md_safety_guard.json"

LEVEL = {
    "robot.health": "READ", "robot.policies": "READ", "robot.mode": "READ",
    "robot.modelApi": "READ", "robot.safeToRestart": "READ", "robot.skills": "READ",
    "robot.stop": "EMERGENCY", "robot.relax": "EMERGENCY",
    "robot.head": "EXPRESS", "robot.mouth": "EXPRESS", "robot.sound": "EXPRESS",
    "robot.look": "EXPRESS", "robot.calibrationHead": "EXPRESS",
    "robot.init": "POSTURE", "robot.enable": "POSTURE",
    "robot.do": "POSTURE", "robot.rest": "POSTURE", "robot.rebootMotors": "POSTURE",
    "robot.move": "MOTION", "robot.pose": "MOTION",
    "robot.autonomous": "AUTONOMY",
}

FIELDS = {
    "robot.move": {"vx", "vy", "vyaw"},
    "robot.head": {"neck_pitch", "head_pitch", "head_yaw", "head_roll", "alpha"},
    "robot.calibrationHead": {"neck_pitch", "head_pitch", "head_yaw", "head_roll", "ttl_ms"},
    "robot.look": {"x", "y", "z", "neck_pitch"},
    "robot.pose": {"z", "roll", "pitch", "active"},
    "robot.mouth": {"opening"},
    "robot.do": {"skill"},
    "robot.enable": {"on"},
    "robot.autonomous": {"active"},
    "robot.sound": {"tag", "hold"},
    "robot.rebootMotors": {"ids"},
    "robot.stop": set(),
    "robot.relax": set(),
    "robot.init": set(),
    "robot.rest": set(),
}

# Continuous intents are notifications (no id, no reply) per lib.rs:976-983.
NOTIFICATIONS = {"robot.move", "robot.head", "robot.pose", "robot.mouth", "robot.sound"}
CONTINUOUS = {"robot.move", "robot.head", "robot.pose", "robot.mouth"}

V_TRIGGER = 7.20       # unified safety guard hard trigger (inferred, pending controlled test)
V_SOFT = 7.50          # unified safety guard soft warning (inferred)
MOTOR_HOT_C = 65.0     # soft warning threshold (inferred)
MAX_MOVE = {"vx": 0.30, "vy": 0.30, "vyaw": 1.50}
MAX_HEAD_RAD = 0.60    # conservative head envelope; robotd applies its own tighter head envelope
MAX_POSE = {"z": (-0.025, 0.010), "roll": (-0.26, 0.26), "pitch": (-0.26, 0.26)}
HOME_TILT_DEG = 15.0


def rpc(method, params=None, timeout=2.0, notify=False):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(SOCK)
        req = {"jsonrpc": "2.0", "method": method}
        if not notify:
            req["id"] = 1
        if params is not None:
            req["params"] = params
        s.sendall((json.dumps(req, separators=(",", ":")) + "\n").encode())
        if notify:
            return {"notification": True, "method": method, "params": params or {}}
        buf = b""
        while b"\n" not in buf:
            c = s.recv(65536)
            if not c:
                break
            buf += c
        return json.loads(buf.decode("utf-8", "replace")) if buf else {"error": {"message": "empty reply"}}
    finally:
        try:
            s.close()
        except Exception:
            pass


def state_frames(n=3, seconds=1.0):
    """Read-only robot.subscribe -> newest robot.state params."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    out = []
    try:
        s.settimeout(1.0)
        s.connect(SOCK)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                               "params": {"hz": 10}}, separators=(",", ":")) + "\n").encode())
        buf = b""
        t0 = time.time()
        while time.time() - t0 < seconds and len(out) < n:
            try:
                c = s.recv(65536)
            except socket.timeout:
                break
            if not c:
                break
            buf += c
            while b"\n" in buf and len(out) < n:
                line, buf = buf.split(b"\n", 1)
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get("method") == "robot.state":
                    out.append(o.get("params") or {})
        return out
    except Exception:
        return out
    finally:
        try:
            s.close()
        except Exception:
            pass


def guard_snapshot():
    try:
        with open(GUARD_STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def validate_params(method, params):
    """Strict schema + envelope validator; returns reason string or None."""
    allowed = FIELDS.get(method)
    if allowed is None:
        return "UNKNOWN_METHOD:%s" % method
    p = params if params is not None else {}
    if not isinstance(p, dict):
        return "PARAMS_NOT_OBJECT"
    bad = set(p) - allowed
    if bad:
        return "UNKNOWN_FIELDS:%s" % ",".join(sorted(bad))
    for k, v in p.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            if method in ("robot.do", "robot.enable", "robot.autonomous", "robot.sound", "robot.rebootMotors"):
                continue
            if k == "active" and method == "robot.pose":
                continue
            return "NON_NUMERIC:%s" % k
        if not math.isfinite(float(v)):
            return "NON_FINITE:%s" % k
    if method == "robot.move":
        if not all(k in p for k in ("vx", "vy", "vyaw")):
            return "MOVE_MUST_CARRY_ALL_THREE_FIELDS"
        for k, lim in MAX_MOVE.items():
            if abs(float(p[k])) > lim:
                return "OUT_OF_ENVELOPE:%s" % k
    if method in ("robot.head", "robot.calibrationHead"):
        for k in ("neck_pitch", "head_pitch", "head_yaw", "head_roll"):
            if k in p and abs(float(p[k])) > MAX_HEAD_RAD:
                return "HEAD_OUT_OF_ENVELOPE:%s" % k
        if method == "robot.calibrationHead":
            ttl = p.get("ttl_ms", 1000)
            if not (isinstance(ttl, int) and not isinstance(ttl, bool) and 1 <= ttl <= 2000):
                return "TTL_OUT_OF_RANGE"
    if method == "robot.pose":
        for k, (lo, hi) in MAX_POSE.items():
            if k in p and not lo <= float(p[k]) <= hi:
                return "POSE_OUT_OF_TRAINED_RANGE:%s" % k
    if method == "robot.mouth" and "opening" in p and not 0.0 <= float(p["opening"]) <= 1.0:
        return "MOUTH_OUT_OF_RANGE"
    if method == "robot.head" and "alpha" in p and not 0.0 <= float(p["alpha"]) <= 1.0:
        return "ALPHA_OUT_OF_RANGE"
    if method == "robot.autonomous" and "active" not in p:
        return "AUTONOMOUS_MISSING_ACTIVE"
    if method == "robot.enable" and "on" not in p:
        return "ENABLE_MISSING_ON"
    if method == "robot.do" and "skill" not in p:
        return "DO_MISSING_SKILL"
    return None


def physical_gate(method, params, live, allow):
    """Return (ok, reason). Reads live health/policies/guard/state; fail-closed."""
    lvl = LEVEL.get(method)
    if lvl is None:
        return False, "UNKNOWN_METHOD"
    flag = {"READ": None, "EMERGENCY": None, "EXPRESS": "allow_express",
            "POSTURE": "allow_posture", "MOTION": "allow_motion",
            "AUTONOMY": "allow_autonomy"}[lvl]
    if flag and not allow.get(flag, False):
        return False, "AUTHORISATION_DENIED:%s" % lvl
    if lvl == "AUTONOMY":
        # Hard gate: ship verdict is NOT_SHIPPABLE; autonomy never enabled here.
        return False, "AUTONOMY_HARD_REFUSED:NOT_SHIPPABLE"
    if lvl in ("READ", "EMERGENCY"):
        return True, "OK"

    g = live.get("guard")
    if not isinstance(g, dict):
        return False, "GUARD_STATE_UNAVAILABLE"
    gv = str(g.get("verdict") or "").upper()
    if gv != "IDLE":
        return False, "GUARD_NOT_IDLE:%s" % gv

    h = live.get("health") or {}
    volts = (h.get("battery") or {}).get("volts")
    if not isinstance(volts, (int, float)) or volts <= V_TRIGGER:
        return False, "VOLTAGE_UNKNOWN_OR_CRITICAL"
    if lvl == "MOTION" and volts <= V_SOFT:
        return False, "VOLTAGE_BELOW_SOFT_WARNING_FOR_MOTION"
    mc = h.get("motors", {}).get("max_c")
    if lvl == "MOTION" and (not isinstance(mc, (int, float)) or mc >= MOTOR_HOT_C):
        return False, "MOTOR_TOO_HOT_OR_UNKNOWN"

    pol = live.get("policies") or {}
    bus = live.get("bus") or {}
    st = live.get("state") or {}
    safety = st.get("safety") or {}
    fallen = safety.get("fallen")
    tilt = live.get("tilt_deg") if live.get("tilt_deg") is not None else st.get("tilt_deg")
    pol_enabled = bus.get("policy_enabled")
    if pol_enabled is None:
        pol_enabled = pol.get("enabled")
    if lvl == "MOTION" and fallen is not False:
        return False, "FALLEN_UNKNOWN_OR_TRUE"
    if method == "robot.calibrationHead":
        if pol_enabled is not False:
            return False, "CALIB_HEAD_REQUIRES_POLICY_OFF"
        if pol.get("autonomous") is True or (live.get("mode") or {}).get("autonomous") is True:
            return False, "CALIB_HEAD_REQUIRES_AUTONOMY_OFF"
        if not isinstance(tilt, (int, float)) or tilt > HOME_TILT_DEG:
            return False, "CALIB_HEAD_REQUIRES_UPRIGHT_HOME"
        mv = st.get("move") or {}
        req = mv.get("requested") or [0, 0, 0]
        if any(abs(float(x)) > 1e-6 for x in req):
            return False, "CALIB_HEAD_REQUIRES_ZERO_TWIST"
    return True, "OK"


def live_snapshot():
    bus = rpc("robot.busStatus").get("result") or {}
    hsg = bus.get("home_start_guard") or {}
    return {"health": rpc("robot.health").get("result") or {},
            "policies": rpc("robot.policies").get("result") or {},
            "mode": rpc("robot.mode").get("result") or {},
            "bus": bus,
            "tilt_deg": hsg.get("tilt_deg"),
            "guard": guard_snapshot(),
            "state": (state_frames(2, 0.6) or [{}])[-1]}


def execute(step, live, allow):
    method = step.get("method")
    params = step.get("params") or {}
    bad = validate_params(method, params)
    if bad:
        return {"method": method, "ok": False, "reason": bad, "phase": "VALIDATION"}
    ok, why = physical_gate(method, params, live, allow)
    if not ok:
        return {"method": method, "ok": False, "reason": why, "phase": "GATE"}
    reply = rpc(method, params, notify=method in NOTIFICATIONS)
    if "error" in reply:
        return {"method": method, "ok": False, "reason": "RPC_ERROR:%s" % reply["error"], "phase": "RPC"}
    # ACK is admission / last-writer-wins, never physical completion.
    return {"method": method, "ok": True, "phase": "ACK_ONLY",
            "verdict": "ACK_ONLY", "result": reply.get("result"), "params": params}


def observe(n=6, seconds=1.2):
    fs = state_frames(n, seconds)
    if not fs:
        return {"ok": False, "frames": 0, "verdict": "UNVERIFIED"}
    last = fs[-1]
    return {"ok": True, "frames": len(fs), "verdict": "OBSERVED",
            "policy": last.get("policy"), "safety": last.get("safety"),
            "move": last.get("move"), "head": last.get("head"),
            "tilt_deg": last.get("tilt_deg"), "joints": last.get("joints")}


def zero_twist():
    return {"method": "robot.move", "params": {"vx": 0.0, "vy": 0.0, "vyaw": 0.0}}


def selftest():
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    ck("api73_move_fields", FIELDS["robot.move"] == {"vx", "vy", "vyaw"})
    ck("calib_head_ttl_fields", "ttl_ms" in FIELDS["robot.calibrationHead"])
    ck("stop_always_emergency", LEVEL["robot.stop"] == "EMERGENCY")
    ck("relax_always_emergency", LEVEL["robot.relax"] == "EMERGENCY"
       and "robot.relax" in FIELDS
       and validate_params("robot.relax", {}) is None
       and physical_gate("robot.relax", {}, {"guard": {"verdict": "TRIGGERED"}}, {})[0])
    ck("autonomy_hard_refused",
       not physical_gate("robot.autonomous", {"active": True},
                         {"guard": {"verdict": "IDLE"}, "health": {},
                          "policies": {}, "mode": {}, "state": {}},
                         {"allow_autonomy": True})[0])
    ck("deny_unknown_fields", validate_params("robot.move", {"vx": 0.1, "vy": 0, "vyaw": 0, "yaw": 0.2}))
    ck("move_all_three_required", validate_params("robot.move", {"vx": 0.1}))
    ck("move_envelope", validate_params("robot.move", {"vx": 0.9, "vy": 0, "vyaw": 0}))
    ck("pose_trained_range", validate_params("robot.pose", {"z": -0.1, "roll": 0, "pitch": 0, "active": True}))
    ck("calib_ttl_range", validate_params("robot.calibrationHead", {"head_yaw": 0.1, "ttl_ms": 5000}))
    ck("zero_twist_shape", zero_twist()["params"] == {"vx": 0.0, "vy": 0.0, "vyaw": 0.0})

    live_ok = {"guard": {"verdict": "IDLE"},
               "health": {"battery": {"volts": 7.80}, "motors": {"max_c": 25.0}},
               "policies": {"enabled": False, "autonomous": False},
               "mode": {"autonomous": False},
               "state": {"tilt_deg": 3.5, "safety": {"fallen": False},
                         "move": {"requested": [0, 0, 0]}}}
    ck("calib_head_gate_ok_upright_policy_off",
       physical_gate("robot.calibrationHead", {"head_yaw": 0.15, "ttl_ms": 800}, live_ok,
                     {"allow_express": True})[0])
    bad_pol = json.loads(json.dumps(live_ok))
    bad_pol["policies"]["enabled"] = True
    ck("calib_head_gate_refuses_policy_on",
       not physical_gate("robot.calibrationHead", {"head_yaw": 0.15}, bad_pol,
                         {"allow_express": True})[0])
    bad_tilt = json.loads(json.dumps(live_ok))
    bad_tilt["state"]["tilt_deg"] = 88.0
    ck("calib_head_gate_refuses_not_upright",
       not physical_gate("robot.calibrationHead", {"head_yaw": 0.15}, bad_tilt,
                         {"allow_express": True})[0])
    bad_guard = json.loads(json.dumps(live_ok))
    bad_guard["guard"]["verdict"] = "TRIGGERED"
    ck("guard_fail_closed",
       not physical_gate("robot.init", {}, bad_guard, {"allow_posture": True})[0])
    ck("emergency_stop_not_gated",
       physical_gate("robot.stop", {}, {"guard": {"verdict": "TRIGGERED"}}, {})[0])
    ck("read_default_allowed", physical_gate("robot.health", {}, {}, {})[0])
    ck("posture_default_denied", not physical_gate("robot.init", {}, live_ok, {})[0])
    ck("motion_low_voltage_refused",
       not physical_gate("robot.move", {"vx": 0.1, "vy": 0, "vyaw": 0},
                         {**live_ok, "health": {"battery": {"volts": 7.30}, "motors": {"max_c": 25.0}}},
                         {"allow_motion": True})[0])
    src = open(__file__, encoding="utf-8").read()
    ck("no_credentials_in_source", ("MD_SSH_" + "PASS") not in src
       and not re.search("pass" + r"word\s*=\s*['\"]", src))
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    ap = argparse.ArgumentParser(description="Layered full-control IPC client (API 73)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan", help="JSON list of {method, params}; dry-run gate only, zero writes")
    ap.add_argument("--commit", help="JSON list of {method, params}; execute with physical gates")
    ap.add_argument("--observe", type=int, default=0, help="sample N robot.state frames after commit")
    ap.add_argument("--allow-express", action="store_true")
    ap.add_argument("--allow-posture", action="store_true")
    ap.add_argument("--allow-motion", action="store_true")
    ap.add_argument("--allow-autonomy", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    raw = a.commit if a.commit else a.plan
    if not raw:
        ap.error("need --plan or --commit")
    steps = json.loads(raw)
    if not isinstance(steps, list):
        raise SystemExit("STEPS_MUST_BE_LIST")
    allow = {"allow_express": a.allow_express, "allow_posture": a.allow_posture,
             "allow_motion": a.allow_motion, "allow_autonomy": a.allow_autonomy}
    live = live_snapshot()
    results = []
    try:
        for st in steps:
            if a.commit:
                results.append(execute(st, live, allow))
            else:
                method = st.get("method")
                bad = validate_params(method, st.get("params") or {})
                ok, why = (False, bad) if bad else physical_gate(method, st.get("params") or {}, live, allow)
                results.append({"method": method, "ok": ok, "reason": why, "phase": "PLAN_ONLY"})
            if any(x.get("method") in ("robot.move", "robot.pose") and x.get("ok") for x in results) and not a.commit:
                pass
        if a.commit:
            if any(x.get("ok") and x.get("method") in CONTINUOUS for x in results):
                # Guaranteed clean exit for continuous intents: zero twist + stop.
                results.append({"method": "robot.stop", "phase": "CLEANUP",
                                "result": rpc("robot.stop").get("result")})
            if a.observe > 0:
                results.append({"method": "observe", "phase": "OBSERVATION", **observe(a.observe)})
    finally:
        pass
    out = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "mode": "COMMIT" if a.commit else "PLAN",
           "live": {"volts": (live["health"].get("battery") or {}).get("volts"),
                    "guard": (live["guard"] or {}).get("verdict"),
                    "policy_enabled": (live.get("bus") or {}).get("policy_enabled",
                                                                  live["policies"].get("enabled")),
                    "autonomous": live["state"].get("autonomous"),
                    "tilt_deg": live.get("tilt_deg") if live.get("tilt_deg") is not None
                                else live["state"].get("tilt_deg")},
           "results": results}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if all(r.get("ok", True) for r in results) else 2


if __name__ == "__main__":
    sys.exit(main())
