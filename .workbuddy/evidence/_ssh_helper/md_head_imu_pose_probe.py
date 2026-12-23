#!/usr/bin/env python3
"""Controlled head-pose probe for head_imu MOUNT calibration (board-side, 2026-12-23).

Reads head_imu.stream (60 Hz) at distinct head poses to collect two ~orthogonal
static gravity vectors for md_head_imu_mount_adapt.calibrate().

Strict guardrails:
  - autonomous must be OFF; home_recovery must be false; tilt <= 10 deg before start.
  - ONLY robot.head (absolute target within trained envelope +-1.0 rad) is written;
    never robot.move / robot.do / robot.init / robot.enable / robot.autonomous.
  - tilt > 10 deg or home_recovery=true aborts immediately and restores the original head.
  - finally ALWAYS restores the original head pose captured before the probe.
"""
import argparse
import json
import math
import socket
import sys
import time

ROBOT_SOCK = "/run/robotd.sock"
TILT_LIMIT_DEG = 10.0
HEAD_LIMIT = 1.0
POSE_WAIT_S = 1.2
FRAME_COUNT = 45


def call(method, params=None, timeout=2.0, notify=False):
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


def bus():
    o = call("robot.busStatus")
    return (o or {}).get("result") or {}


def tilt_deg():
    g = bus().get("home_start_guard") or {}
    return g.get("tilt_deg"), bool(bus().get("home_recovery"))


def head_joints():
    js = (bus().get("native") or {}).get("joints") or []
    return {j["name"]: j.get("position_rad") for j in js
            if isinstance(j, dict) and j.get("name") in ("neck_pitch", "head_pitch",
                                                         "head_yaw", "head_roll")}


def set_head(vals):
    vals = [float(v) for v in vals]
    if len(vals) != 4 or any(abs(v) > HEAD_LIMIT for v in vals) or not all(math.isfinite(v) for v in vals):
        raise ValueError("head target outside envelope: %r" % (vals,))
    call("robot.head", {"neck_pitch": vals[0], "head_pitch": vals[1],
                        "head_yaw": vals[2], "head_roll": vals[3]}, notify=True)


def stream_head_imu(n=FRAME_COUNT, timeout=5.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    frames = []
    try:
        s.connect(ROBOT_SOCK)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1,
                              "method": "head_imu.stream", "params": {}}) + "\n").encode())
        buf = b""
        deadline = time.time() + timeout
        while time.time() < deadline and len(frames) < n:
            try:
                c = s.recv(65536)
            except socket.timeout:
                break
            if not c:
                break
            buf += c
            while b"\n" in buf and len(frames) < n:
                line, buf = buf.split(b"\n", 1)
                if not line:
                    continue
                try:
                    o = json.loads(line.decode("utf-8", "replace"))
                except Exception:
                    continue
                if o.get("method") != "head_imu.frame":
                    continue
                p = o.get("params") or {}
                a = p.get("accel") or []
                g = p.get("gyro") or []
                if len(a) == 3 and len(g) == 3:
                    frames.append({"seq": p.get("seq"), "accel": a, "gyro": g,
                                   "t_ns": p.get("t_ns"), "at_us": p.get("at_us")})
    finally:
        s.close()
    return frames


def mean_accel(frames):
    cols = list(zip(*[f["accel"] for f in frames]))
    return [sum(c) / len(frames) for c in cols]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", help="write evidence JSON")
    a = ap.parse_args()
    t, rec = tilt_deg()
    if t is None or t > TILT_LIMIT_DEG or rec:
        print(json.dumps({"ok": False, "reason": "PREFLIGHT_NOT_UPRIGHT",
                          "tilt_deg": t, "home_recovery": rec}))
        return 2
    orig = head_joints()
    orig_target = [orig.get("neck_pitch", 0.0), orig.get("head_pitch", 0.0),
                   orig.get("head_yaw", 0.0), orig.get("head_roll", 0.0)]
    poses = [("home", orig_target), ("level", [0.0, 0.0, 0.0, 0.0]),
             ("nod", [0.0, HEAD_LIMIT, 0.0, 0.0])]
    out = {"ok": False, "orig_target": orig_target, "poses": {}, "errors": []}
    try:
        for name, target in poses:
            set_head(target)
            time.sleep(POSE_WAIT_S)
            t, rec = tilt_deg()
            if t is None or t > TILT_LIMIT_DEG or rec:
                out["errors"].append("tilt_abort:%s:tilt=%s rec=%s" % (name, t, rec))
                break
            fr = stream_head_imu()
            ma = mean_accel(fr) if fr else None
            out["poses"][name] = {"target": target, "joints": head_joints(),
                                  "tilt_deg": t, "n_frames": len(fr),
                                  "accel_mean": ma,
                                  "|a|": round(math.sqrt(sum(x * x for x in ma)), 4) if ma else None}
            if len(fr) < FRAME_COUNT:
                out["errors"].append("short_stream:%s:%d" % (name, len(fr)))
                break
        out["ok"] = not out["errors"] and len(out["poses"]) == len(poses)
    finally:
        set_head(orig_target)
        time.sleep(0.5)
        out["restored_tilt_deg"], out["restored_home_recovery"] = tilt_deg()
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
          json.dumps({k: v for k, v in out.items() if k != "poses"}, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
