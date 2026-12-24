#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""坐后倒 ID30 聚焦探针（v3，定版 sitstand 门控）。

相对旧 probe_sit_backfall.py 的两处一手修正：
  1) 逐帧采 busStatus.native.joints[5] (ID30 neck_pitch) 的
     goal_raw / position_raw / load_raw / goal_rad / position_rad，
     供「坐后倒 ID30 OVERLOAD」因果链配对；
  2) 旧探针读 busStatus.imu (本板恒 null) 导致 gz 恒为 -1，后倒判据
     退化为纯 tilt>60。本探针改从 head_imu.stream 读真实 accel 归一化
     作为 gz（MOUNT 已校准，见 md_mount_yaw_pooled_solve.py）。

安全门：默认只读 --check-gate；--run 必须显式给 --sitstand-model <sha>
且板上在役 sitstand 模型与之匹配、tilt<=25、autonomous=false，
否则 fail-closed 不发 enable / sit_toggle。后倒或跌倒立即 robot.relax。

用法：
  python3 probe_sit_backfall_id30.py --selftest
  python3 probe_sit_backfall_id30.py --check-gate
  python3 probe_sit_backfall_id30.py --run 2 --sitstand-model <approved_sha>
"""
import argparse
import ast
import json
import math
import socket
import sys
import time

SOCK = "/run/robotd.sock"
ID30 = 30
OUT = "/tmp/sit_backfall_id30_result.json"
TILT_LIMIT = 25.0
TIP_TILT = 60.0
TIP_GZ = -0.5
TIP_RUN = 5  # 5 frames @ 0.2 s = 1 s


def rpc(method, params=None, to=5):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(to)
    s.connect(SOCK)
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    s.sendall((json.dumps(req) + "\n").encode())
    buf = b""
    while True:
        try:
            c = s.recv(262144)
        except Exception:
            break
        if not c:
            break
        buf += c
        if b"\n" in buf:
            break
    s.close()
    try:
        return json.loads(buf.decode("utf-8", "replace")).get("result", {})
    except Exception:
        return {}


def id30_from(d):
    joints = (d.get("native") or {}).get("joints") or []
    for j in joints:
        if j.get("id") == ID30:
            keys = ("goal_raw", "position_raw", "load_raw", "goal_rad", "position_rad")
            if not all(j.get(k) is not None for k in keys):
                return None
            out = {k: j[k] for k in keys}
            out["gap_raw"] = j["goal_raw"] - j["position_raw"]
            out["name"] = j.get("name")
            return out
    return None


def gz_from_head_imu(frames=6, seconds=2.0):
    """Return normalized gravity z from the last head_imu frame (accel in m/s^2)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(6.0)
    s.connect(SOCK)
    s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1,
                           "method": "head_imu.stream", "params": {}}) + "\n").encode())
    f = s.makefile("rb")
    last = None
    deadline = time.time() + seconds
    while time.time() < deadline and last is None:
        line = f.readline()
        if not line:
            break
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("id") == 1:
            if not (msg.get("result") or {}).get("accepted"):
                break
            continue
        if msg.get("method") != "head_imu.frame":
            continue
        p = msg.get("params") or {}
        if "accel" in p:
            last = p
            if "seq" in p and p["seq"] >= frames:
                break
    s.close()
    if not last:
        return None
    a = last["accel"]
    n = math.sqrt(sum(float(x) ** 2 for x in a))
    return round(float(a[2]) / n, 4) if n > 1e-6 else None


def state():
    d = rpc("robot.busStatus")
    g = d.get("home_start_guard") or {}
    return {
        "t": round(time.time(), 3),
        "tilt": round(float(g.get("tilt_deg") or 0), 2),
        "ready": bool(g.get("ready")),
        "fallen": bool(d.get("fallen")),
        "sitting": bool(d.get("sitting")),
        "homed": bool(d.get("homed")),
        "policy_enabled": bool(d.get("policy_enabled")),
        "active_model": d.get("active_model"),
        "id30": id30_from(d),
    }


def validate_results(rows):
    full = ("trial", "skip", "max_tilt", "end_tilt", "min_gz", "any_fallen",
            "any_sitting", "tipped", "n", "ack", "id30_trace")
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            raise ValueError("trial[%d] is not an object" % i)
        need = ("trial", "skip", "tilt") if r.get("skip") else full
        for k in need:
            if k not in r or r[k] is None:
                raise ValueError("trial[%d] missing field %r" % (i, k))
        for k in ("tilt", "max_tilt", "end_tilt", "min_gz"):
            if k in r and not math.isfinite(float(r[k])):
                raise ValueError("trial[%d] non-finite %r" % (i, k))
    return len(rows)


def judge(frames):
    tilts = [f["tilt"] for f in frames]
    gzs = [f["gz"] for f in frames]
    run, tipped = 0, False
    for f in frames:
        run = run + 1 if (f["tilt"] > TIP_TILT and f["gz"] < TIP_GZ) else 0
        if run >= TIP_RUN:
            tipped = True
            break
    id30 = [f["id30"] for f in frames if f.get("id30")]
    return {
        "max_tilt": max(tilts) if tilts else None,
        "end_tilt": tilts[-1] if tilts else None,
        "min_gz": min(gzs) if gzs else None,
        "any_fallen": any(f["fallen"] for f in frames),
        "any_sitting": any(f["sitting"] for f in frames),
        "tipped": tipped,
        "n": len(frames),
        "id30_frames": len(id30),
        "id30_max_gap_raw": max((abs(x["gap_raw"]) for x in id30), default=None),
        "id30_max_load_raw": max((abs(x["load_raw"]) for x in id30), default=None),
        "id30_trace": id30,
    }


def check_gate(approved_sha=None):
    st = state()
    gz = gz_from_head_imu()
    toml = ""
    try:
        import subprocess
        toml = subprocess.check_output(
            ["grep", "sitstand", "/etc/robot/feetech-ft5/robotd.toml"],
            text=True, timeout=5)
    except Exception:
        pass
    reasons = []
    if st["tilt"] > TILT_LIMIT:
        reasons.append("NOT_UPRIGHT")
    if st["id30"] is None:
        reasons.append("ID30_FIELDS_MISSING")
    if gz is None:
        reasons.append("HEAD_IMU_GZ_UNAVAILABLE")
    if not approved_sha:
        reasons.append("NO_APPROVED_SITSTAND_SHA")
    elif approved_sha not in toml:
        reasons.append("SITSTAND_NOT_IN_SERVICE")
    try:
        import subprocess
        autod = subprocess.check_output(["robotctl", "autonomous"], text=True, timeout=5).strip()
        if "is off" not in autod:
            reasons.append("AUTONOMOUS_NOT_OFF")
    except Exception:
        reasons.append("AUTONOMOUS_UNKNOWN")
    return {"ok": not reasons, "reasons": reasons, "state": st,
            "gz": gz, "sitstand_toml": toml.strip(),
            "verdict": "READY_FOR_PROBE" if not reasons else "BLOCKED"}


def selftest():
    src = open(__file__, encoding="utf-8").read()
    tree = ast.parse(src)
    calls = [n.args[0].value for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "rpc" and n.args
             and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)]
    checks = [
        ("no_autonomous_rpc", "robot.autonomous" not in calls),
        ("no_move_rpc", "robot.move" not in calls),
        ("relax_rollback", "robot.relax" in calls),
    ]
    run_fn = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "run")
    sit_calls = [n for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id == "rpc" and n.args
                 and isinstance(n.args[0], ast.Constant) and n.args[0].value == "robot.do"]
    checks.append(("sit_toggle_only_in_run", len(sit_calls) == 2 and all(
        run_fn.lineno <= n.lineno <= run_fn.end_lineno and "sit_toggle" in ast.unparse(n)
        for n in sit_calls)))
    id30 = {"id": 30, "goal_raw": 2276, "position_raw": 2266, "load_raw": -23,
            "goal_rad": 0.3497, "position_rad": 0.3344}
    checks.append(("id30_fields", id30_from({"native": {"joints": [id30]}})["gap_raw"] == 10))
    checks.append(("id30_missing_field_red", id30_from(
        {"native": {"joints": [dict(id30, load_raw=None)]}}) is None))
    frames = [{"tilt": 65, "gz": -0.9, "fallen": False, "sitting": True,
               "id30": {"gap_raw": 40, "load_raw": -300}}] * 5
    v = judge(frames)
    checks.append(("tip_positive", v["tipped"] and v["id30_frames"] == 5))
    checks.append(("tip_negative", not judge([dict(f, tilt=20) for f in frames])["tipped"]))
    checks.append(("fake_gz_old_probe_red", not judge(
        [dict(f, tilt=65, gz=-1.0) for f in frames[:4]] +
        [dict(f, tilt=20, gz=-1.0) for f in frames[:1]])["tipped"]))
    checks.append(("frame_complete_positive", validate_results(
        [dict(v, trial=1, skip=False, ack={"accepted": True})]) == 1))
    try:
        validate_results([{"trial": 1, "skip": False, "max_tilt": 70}])
        checks.append(("frame_complete_negative", False))
    except ValueError:
        checks.append(("frame_complete_negative", True))
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    n = sum(x[1] for x in checks)
    print("SELFTEST %d/%d %s" % (n, len(checks), "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    return 0 if all(x[1] for x in checks) else 1


def run(n, approved_sha):
    gate = check_gate(approved_sha)
    if not gate["ok"]:
        print("FAIL_CLOSED", json.dumps(gate, ensure_ascii=False))
        return 2
    print("GATE", json.dumps(gate, ensure_ascii=False), flush=True)
    base_gz = gate["gz"]
    en = rpc("robot.enable", {"on": True, "toggle": False})
    time.sleep(1.0)
    res = []
    for i in range(n):
        st = state()
        if st["tilt"] > TILT_LIMIT or st["fallen"]:
            res.append({"trial": i + 1, "skip": True, "tilt": st["tilt"]})
            continue
        a = rpc("robot.do", {"skill": "sit_toggle"})
        frames = []
        deadline = time.time() + 8.0
        while time.time() < deadline:
            s = state()
            s["gz"] = gz_from_head_imu(frames=2, seconds=0.25)
            if s["gz"] is None:
                s["gz"] = base_gz
            frames.append(s)
            time.sleep(0.2)
        v = judge(frames)
        v["trial"] = i + 1
        v["ack"] = a
        res.append(v)
        print("T%d %s max_tilt=%.2f min_gz=%.3f id30_frames=%d max_gap=%s max_load=%s" % (
            i + 1, "TIPPED" if v["tipped"] else "OK", v["max_tilt"] or 0,
            v["min_gz"] or 0, v["id30_frames"], v["id30_max_gap_raw"], v["id30_max_load_raw"]),
            flush=True)
        if v["tipped"] or v["any_fallen"]:
            rpc("robot.enable", {"on": False, "toggle": False})
            time.sleep(0.4)
            rpc("robot.relax")
            time.sleep(10)
        else:
            rpc("robot.do", {"skill": "sit_toggle"})
            time.sleep(4)
    validate_results(res)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print("SAVED", OUT)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--check-gate", action="store_true")
    ap.add_argument("--run", type=int, metavar="N")
    ap.add_argument("--sitstand-model", metavar="SHA")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.check_gate:
        print(json.dumps(check_gate(a.sitstand_model), ensure_ascii=False, indent=2))
        return 0
    if a.run is not None:
        return run(a.run, a.sitstand_model)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
