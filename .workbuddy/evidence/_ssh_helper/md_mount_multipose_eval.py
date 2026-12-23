#!/usr/bin/env python3
"""Board-side multi-window synchronous capture for head_imu MOUNT evaluation.

Each window samples head_imu.stream and robot.subscribe concurrently; windows with
joint/gravity motion above threshold are rejected as non-static. No writes to robotd.
"""
import argparse
import json
import socket
import statistics
import threading
import time


def sub(method, params=None, n=60, t=2.0):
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


def capture_window(imu_frames=60, state_frames=12, t=1.6):
    box = {}

    def a():
        box["imu"] = sub("head_imu.stream", {}, imu_frames, t)

    def b():
        box["st"] = sub("robot.subscribe", {"hz": 10}, state_frames, t)

    th = [threading.Thread(target=a), threading.Thread(target=b)]
    [x.start() for x in th]
    [x.join() for x in th]
    fr = [o["params"]["accel"] for o in box["imu"] if o.get("method") == "head_imu.frame"]
    st = [o["params"] for o in box["st"] if o.get("method") == "robot.state"]
    if len(fr) < 20 or len(st) < 6:
        return {"ok": False, "why": "INSUFFICIENT_FRAMES", "n_imu": len(fr), "n_state": len(st)}
    jstd = max(statistics.pstdev(x["joints"][i] for x in st) for i in range(15))
    gstd = max(statistics.pstdev(x["safety"]["gravity"][i] for x in st) for i in range(3))
    astdev = max(statistics.pstdev(x[i] for x in fr) for i in range(3))
    return {
        "ok": jstd < 0.015 and gstd < 0.01 and astdev < 0.3,
        "n_imu": len(fr), "n_state": len(st),
        "joint_std": round(jstd, 5), "gravity_std": round(gstd, 5),
        "accel_std": round(astdev, 5),
        "accel_head_mean_mps2": [statistics.mean(x[i] for x in fr) for i in range(3)],
        "joints15": [statistics.mean(x["joints"][i] for x in st) for i in range(15)],
        "gravity_trunk": [statistics.mean(x["safety"]["gravity"][i] for x in st) for i in range(3)],
        "policy": st[-1]["policy"],
        "safety": st[-1]["safety"],
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--windows", type=int, default=6)
    p.add_argument("--gap", type=float, default=0.8)
    p.add_argument("--out", default="/tmp/md-perception-ring/mount_multipose_eval.json")
    a = p.parse_args()
    recs = []
    for i in range(a.windows):
        r = capture_window()
        r["window"] = i
        recs.append(r)
        if i + 1 < a.windows:
            time.sleep(a.gap)
    out = {"windows": recs, "ok_count": sum(1 for r in recs if r["ok"]),
           "n": len(recs), "t": time.time()}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps({"ok_count": out["ok_count"], "n": out["n"],
                      "per_window": [{"i": r["window"], "ok": r["ok"],
                                      "jstd": r.get("joint_std"), "gstd": r.get("gravity_std"),
                                      "astd": r.get("accel_std"), "policy": r.get("policy")}
                                     for r in recs]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
