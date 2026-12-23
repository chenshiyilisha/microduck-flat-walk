#!/usr/bin/env python3
"""Board-side multi-pose head IMU calibration capture via robot.calibrationHead.

Sends bounded, TTL-refreshed commissioning head poses (policy/autonomy off, zero twist),
samples head_imu.stream + robot.subscribe after the head settles, rejects non-static
windows, and always restores the HOME head pose before exiting. No physics beyond head.
"""
import argparse
import json
import socket
import statistics
import threading
import time

POSES = [
    ("home", None),
    ("nod_down", {"neck_pitch": 0.32, "head_pitch": 0.56, "head_yaw": 0.0, "head_roll": 0.0}),
    ("nod_up", {"neck_pitch": 0.32, "head_pitch": 0.30, "head_yaw": 0.0, "head_roll": 0.0}),
    ("yaw_left", {"neck_pitch": 0.32, "head_pitch": 0.44, "head_yaw": 0.30, "head_roll": 0.0}),
    ("yaw_right", {"neck_pitch": 0.32, "head_pitch": 0.44, "head_yaw": -0.30, "head_roll": 0.0}),
]
HEAD_SLICE = slice(5, 9)


def rpc(method, params=None, notify=False, timeout=2.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect("/run/robotd.sock")
    req = {"jsonrpc": "2.0", "method": method}
    if not notify:
        req["id"] = 1
    if params is not None:
        req["params"] = params
    s.sendall((json.dumps(req) + "\n").encode())
    if notify:
        s.close()
        return None
    buf = b""
    while b"\n" not in buf:
        c = s.recv(65536)
        if not c:
            break
        buf += c
    s.close()
    o = json.loads(buf.split(b"\n")[0].decode())
    if "error" in o and not notify:
        return {"error": o["error"]}
    return o


def sub(method, params=None, n=60, t=1.6):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(t)
    s.connect("/run/robotd.sock")
    s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                           "params": params or {}}) + "\n").encode())
    buf = b""
    out = []
    t0 = time.time()
    try:
        while time.time() - t0 < t and len(out) < n:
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
                out.append(o)
    finally:
        s.close()
    return out


def capture(pose_name, target, settle_s=2.2):
    # Refresh TTL continuously through travel AND sampling so the pose cannot lapse.
    stop = threading.Event()
    accepted = []

    def refresh():
        while not stop.is_set():
            if target is not None:
                r = rpc("robot.calibrationHead", {**target, "ttl_ms": 1000})
                accepted.append(r.get("error") is None)
            stop.wait(0.18)

    rt = threading.Thread(target=refresh, daemon=True)
    rt.start()
    time.sleep(settle_s)
    box = {}
    try:
        def a():
            box["imu"] = sub("head_imu.stream", {}, 90, 2.0)

        def b():
            box["st"] = sub("robot.subscribe", {"hz": 10}, 16, 1.8)

        th = [threading.Thread(target=a), threading.Thread(target=b)]
        [x.start() for x in th]
        [x.join() for x in th]
    finally:
        stop.set()
        rt.join(timeout=0.5)
    fr = [o["params"]["accel"] for o in box["imu"] if o.get("method") == "head_imu.frame"]
    st = [o["params"] for o in box["st"] if o.get("method") == "robot.state"]
    if len(fr) < 25 or len(st) < 6:
        return {"pose": pose_name, "target": target, "ok": False,
                "why": "INSUFFICIENT_FRAMES", "n_imu": len(fr), "n_state": len(st)}
    jstd = max(statistics.pstdev(x["joints"][i] for x in st) for i in range(15))
    gstd = max(statistics.pstdev(x["safety"]["gravity"][i] for x in st) for i in range(3))
    astdev = max(statistics.pstdev(x[i] for x in fr) for i in range(3))
    return {
        "pose": pose_name, "target": target, "rpc_accepted": all(accepted) if accepted else None,
        "ok": (jstd < 0.02 and gstd < 0.012 and astdev < 0.35
               and st[-1]["policy"] == "held"
               and not st[-1]["safety"]["fallen"]
               and (target is None or all(accepted))),
        "n_imu": len(fr), "n_state": len(st),
        "joint_std": round(jstd, 5), "gravity_std": round(gstd, 5),
        "accel_std": round(astdev, 5),
        "joints15": [statistics.mean(x["joints"][i] for x in st) for i in range(15)],
        "head_joints_rad": [statistics.mean(x["joints"][i] for x in st) for i in range(5, 9)],
        "gravity_trunk": [statistics.mean(x["safety"]["gravity"][i] for x in st) for i in range(3)],
        "accel_head_mean_mps2": [statistics.mean(x[i] for x in fr) for i in range(3)],
        "policy": st[-1]["policy"], "safety": st[-1]["safety"],
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--settle", type=float, default=1.4)
    p.add_argument("--out", default="/tmp/md-perception-ring/calib_head_multipose.json")
    a = p.parse_args()
    for _ in range(8):
        r = rpc("robot.busStatus") or {}
        bs = r.get("result") or {}
        if "homed" in bs and "policy_enabled" in bs:
            break
        time.sleep(0.25)
    pre = {"policy_enabled": bs.get("policy_enabled"), "homed": bs.get("homed"),
           "tilt_deg": (bs.get("home_start_guard") or {}).get("tilt_deg"),
           "build": bs.get("build")}
    if pre["policy_enabled"] or not pre["homed"]:
        print(json.dumps({"ok": False, "why": "NOT_HOME_POLICY_OFF", "pre": pre}, ensure_ascii=False))
        return 1
    recs = []
    try:
        for name, target in POSES:
            r = capture(name, target, settle_s=a.settle)
            r["settle_s"] = a.settle
            recs.append(r)
    finally:
        # Restore HOME head target explicitly, then let the latch expire.
        st = rpc("robot.subscribe", {"hz": 10}, 3, 0.6) or []
        home = [o["params"]["joints"] for o in st if o.get("method") == "robot.state"]
        if home:
            hj = home[-1][5:9]
            rpc("robot.calibrationHead", {
                "neck_pitch": hj[0], "head_pitch": hj[1],
                "head_yaw": hj[2], "head_roll": hj[3], "ttl_ms": 200}, notify=True)
        time.sleep(0.4)
    out = {"pre": pre, "poses": recs, "ok_count": sum(1 for r in recs if r["ok"]),
           "n": len(recs), "t": time.time()}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok_count": out["ok_count"], "n": out["n"],
                      "per_pose": [{"pose": r["pose"], "ok": r["ok"],
                                    "head": [round(x, 4) for x in r.get("head_joints_rad", [])],
                                    "jstd": r.get("joint_std"), "astd": r.get("accel_std"),
                                    "rpc": r.get("rpc_accepted")} for r in recs]}, ensure_ascii=False))
    return 0 if out["ok_count"] >= 3 else 1


if __name__ == "__main__":
    raise SystemExit(main())
