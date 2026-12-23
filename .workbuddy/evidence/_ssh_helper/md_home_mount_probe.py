#!/usr/bin/env python3
"""Board-side HOME-pose head_imu MOUNT calibration probe (fanhao control.69).

Collects head_imu.stream accel frames and calibrated trunk gravity from robot.state
in the HOME held pose, then calls md_home_mount_calib.solve_single_pose_min_rotation
with this board's head-chain FK (alpha robot_walk.xml geometry, verified vs MuJoCo).

Guardrails:
  - autonomous OFF, home_recovery false, tilt <= 10 deg, homed, torque on.
  - If policy_enabled is True, take it back with `robotctl robot enable --off` and
    restore it in `finally`; never sends robot.move / robot.init / robot.do / robot.relax.
  - Refuses to write evidence if samples are short, non-static, or |a| is off 1 g.
"""
import argparse
import json
import math
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/md-perception-ring")
import md_home_mount_calib as cal  # noqa: E402

ROBOT_SOCK = "/run/robotd.sock"
OLD_MOUNT = cal.OFFICIAL_MOUNT
G = 9.80665
TILT_LIMIT_DEG = 10.0
GYRO_LIMIT = 0.08  # rad/s: static window only
# duck-ipc-proto/src/lib.rs:870-886 JOINT_NAMES[15]: neck_pitch..head_roll are indices 5..9
HEAD_JOINT_SLICE = slice(5, 9)


def rpc(method, params=None, notify=False, timeout=3.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(ROBOT_SOCK)
        req = {"jsonrpc": "2.0", "method": method}
        if not notify:
            req["id"] = 1
        if params:
            req["params"] = params
        s.sendall((json.dumps(req) + "\n").encode())
        if notify:
            return None
        buf = b""
        while b"\n" not in buf:
            c = s.recv(65536)
            if not c:
                break
            buf += c
        return json.loads(buf.split(b"\n")[0].decode("utf-8", "replace"))
    finally:
        s.close()


def bus_status():
    return (rpc("robot.busStatus") or {}).get("result") or {}


def preflight():
    b = bus_status()
    n = b.get("native") or {}
    guard = b.get("home_start_guard") or {}
    tilt = guard.get("tilt_deg")
    try:
        auto = subprocess.run(["robotctl", "autonomous"], capture_output=True, text=True,
                              timeout=8).stdout.strip()
    except Exception as exc:
        return None, "autonomous_check_failed:%s" % exc
    if "is on" in auto.lower():
        return b, "autonomous_on"
    if b.get("home_recovery") or n.get("motion_enabled") is False:
        return b, "not_ready"
    if tilt is None or tilt > TILT_LIMIT_DEG:
        return b, "tilt_unhealthy:%s" % tilt
    if not b.get("homed") or not guard.get("ready"):
        return b, "not_homed"
    return b, None


def set_policy_enabled(enabled):
    cmd = ["robotctl", "robot", "enable"] + ([] if enabled else ["--off"])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[:300]


def collect_state(seconds=2.0, hz=10):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3.0)
    frames = []
    try:
        s.connect(ROBOT_SOCK)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                              "params": {"hz": hz}}) + "\n").encode())
        buf = b""
        deadline = time.time() + seconds
        while time.time() < deadline:
            c = s.recv(65536)
            if not c:
                break
            buf += c
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    o = json.loads(line.decode("utf-8", "replace"))
                except Exception:
                    continue
                if o.get("method") == "robot.state":
                    frames.append(o.get("params") or {})
    finally:
        s.close()
    return frames


def collect_head_imu(n=120, timeout=6.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    frames = []
    try:
        s.connect(ROBOT_SOCK)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "head_imu.stream",
                              "params": {}}) + "\n").encode())
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline and len(frames) < n:
            c = s.recv(65536)
            if not c:
                break
            buf += c
            while b"\n" in buf and len(frames) < n:
                line, buf = buf.split(b"\n", 1)
                try:
                    o = json.loads(line.decode("utf-8", "replace"))
                except Exception:
                    continue
                if o.get("method") == "head_imu.frame":
                    p = o.get("params") or {}
                    a, g = p.get("accel") or [], p.get("gyro") or []
                    if len(a) == 3 and len(g) == 3 and all(math.isfinite(x) for x in a + g):
                        frames.append({"accel": a, "gyro": g, "seq": p.get("seq")})
    finally:
        s.close()
    return frames


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true", help="collect + solve, never touch policy")
    a = ap.parse_args()
    b, reason = preflight()
    if reason:
        print(json.dumps({"ok": False, "reason": reason, "bus": b and {
            k: b.get(k) for k in ("policy_enabled", "homed", "home_recovery", "home_start_guard")}}))
        return 2
    orig_enabled = bool(b.get("policy_enabled"))
    out = {"ok": False, "orig_policy_enabled": orig_enabled, "old_mount": OLD_MOUNT,
           "errors": [], "mjcf_sha16": cal.mjcf_sha16(Path(__file__).resolve().parent)}
    try:
        if orig_enabled and not a.dry_run:
            ok, msg = set_policy_enabled(False)
            out["policy_off"] = {"ok": ok, "msg": msg}
            if not ok:
                out["errors"].append("policy_off_failed")
                return 3
            time.sleep(0.8)
            b2, reason2 = preflight()
            if reason2:
                out["errors"].append("post_policy_off:" + reason2)
                return 3
            b = b2
        frames = collect_state()
        imu = collect_head_imu()
        if len(frames) < 5 or len(imu) < 80:
            out["errors"].append("short_capture:state=%d imu=%d" % (len(frames), len(imu)))
            return 4
        policies = sorted(set(f.get("policy") for f in frames))
        if policies != ["held"]:
            out["errors"].append("not_held:%s" % policies)
            return 4
        grav = [[f["safety"]["gravity"][i] for i in range(3)] for f in frames
                if isinstance(f.get("safety"), dict) and len(f["safety"].get("gravity") or []) == 3]
        joints = [f["joints"][HEAD_JOINT_SLICE] for f in frames
                  if len(f.get("joints") or []) >= 9]
        if len(grav) < 5 or len(joints) < 5:
            out["errors"].append("missing_state_fields")
            return 4
        g_mean = [statistics.mean(x[i] for x in grav) for i in range(3)]
        j_mean = [statistics.mean(x[i] for x in joints) for i in range(4)]
        a_mean = [statistics.mean(f["accel"][i] for f in imu) for i in range(3)]
        gy_mean = [statistics.mean(f["gyro"][i] for f in imu) for i in range(3)]
        a_norm = math.sqrt(sum(x * x for x in a_mean))
        g_norm = math.sqrt(sum(x * x for x in g_mean))
        if not (9.2 <= a_norm <= 10.4) or not (0.9 <= g_norm <= 1.1):
            out["errors"].append("bad_norm:a=%.4f g=%.4f" % (a_norm, g_norm))
            return 4
        if max(abs(x) for x in gy_mean) > GYRO_LIMIT:
            out["errors"].append("not_static:gyro=%s" % [round(x, 4) for x in gy_mean])
            return 4
        solved = cal.solve_single_pose_min_rotation(j_mean, g_mean, a_mean, OLD_MOUNT)
        out.update({
            "ok": solved["up_closure_error_deg"] < 0.05,
            "state_frames": len(frames),
            "imu_frames": len(imu),
            "head_joints_rad": j_mean,
            "gravity_trunk_g": g_mean,
            "accel_head_old_mps2": a_mean,
            "accel_norm_mps2": round(a_norm, 4),
            "gyro_mean_rad_s": gy_mean,
            "tilt_deg": (b.get("home_start_guard") or {}).get("tilt_deg"),
            "solution": solved,
        })
        return 0 if out["ok"] else 5
    finally:
        if orig_enabled and not a.dry_run:
            ok, msg = set_policy_enabled(True)
            out["policy_restored"] = {"ok": ok, "msg": msg}
        out["post_tilt_deg"] = ((bus_status().get("home_start_guard") or {}).get("tilt_deg"))
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print(json.dumps({k: v for k, v in out.items() if k not in ("solution",)},
                         ensure_ascii=False))
        if out.get("solution"):
            print("MOUNT:", out["solution"]["rust_line"],
                  "up_err_deg=", out["solution"]["up_closure_error_deg"])


if __name__ == "__main__":
    sys.exit(main())
