"""Read-only probe for robotd's `head_imu.stream` (no motion, no intent).

Run on the board: python3 - < verify_head_imu_stream.py
Extended after error 79: default collects 60 frames and reports measured Hz from seq/t_ns
instead of breaking at 5 frames. Official HeadImuFrame (proto lib.rs:7237):
  seq, at_us, t_ns, gyro [rad/s], accel [m/s^2], quat [w,x,y,z], temp_c
  gyro/accel are BOTH in the chip's own tilted axes -> dg/dt=-omega x g holds directly.
"""
import argparse
import json
import socket
import time

SOCK = "/run/robotd.sock"
FRAME_METHOD = "head_imu.frame"


def summarize(frames):
    out = {"frames": len(frames)}
    if len(frames) < 2:
        out["verdict"] = "UNVERIFIED"
        return out
    first, last = frames[0], frames[-1]
    out["first"] = first
    out["last"] = last
    out["seq_advanced"] = last["seq"] > first["seq"]
    out["t_ns_advanced"] = last["t_ns"] > first["t_ns"]
    dt = (last["t_ns"] - first["t_ns"]) / 1e9
    out["span_s"] = dt
    if dt > 0:
        out["hz_from_t_ns"] = (len(frames) - 1) / dt
        out["hz_from_seq"] = (last["seq"] - first["seq"]) / dt
    out["verdict"] = "PASS" if out["seq_advanced"] and out["t_ns_advanced"] else "FAIL"
    return out


def consistency_frames(frames):
    """Convert HeadImuFrame list -> md_head_imu_consistency.py --check input."""
    out = []
    for i, p in enumerate(frames):
        if "accel" not in p or "gyro" not in p:
            continue
        item = {"accel": list(p["accel"]), "gyro": list(p["gyro"])}
        if i > 0 and "t_ns" in p and "t_ns" in frames[i - 1]:
            item["dt"] = (p["t_ns"] - frames[i - 1]["t_ns"]) / 1e9
        out.append(item)
    return out


def probe(frames_target=60, seconds=8.0, dump_frames=None):
    out = {"verdict": "UNVERIFIED", "frames": 0}
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(6.0)
    s.connect(SOCK)
    req = {"jsonrpc": "2.0", "id": 1, "method": "head_imu.stream", "params": {}}
    s.sendall((json.dumps(req) + "\n").encode())
    f = s.makefile("rb")
    collected = []
    deadline = time.time() + seconds
    while time.time() < deadline and len(collected) < frames_target:
        line = f.readline()
        if not line:
            break
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("id") == 1:
            out["handshake"] = msg.get("result")
            if not (msg.get("result") or {}).get("accepted"):
                out["verdict"] = "FAIL"
                s.close()
                return out
            continue
        if msg.get("method") == FRAME_METHOD:
            collected.append(msg.get("params") or {})
    s.close()
    out.update(summarize(collected))
    if dump_frames:
        cf = consistency_frames(collected)
        with open(dump_frames, "w", encoding="utf-8") as fh:
            json.dump(cf, fh, indent=2)
        out["consistency_frames_path"] = dump_frames
        out["consistency_frames_count"] = len(cf)
    return out


def selftest():
    frames = [{"seq": i, "t_ns": i * int(1e9 / 60), "at_us": i * 16667,
               "gyro": [0.8, 0.0, 0.0], "accel": [0.0, 0.0, 9.80665]} for i in range(60)]
    s = summarize(frames)
    cf = consistency_frames(frames)
    ok = (s["frames"] == 60 and abs(s["hz_from_t_ns"] - 60.0) < 0.01
          and abs(s["hz_from_seq"] - 60.0) < 0.01 and s["verdict"] == "PASS"
          and len(cf) == 60 and abs(cf[1]["dt"] - 1.0 / 60.0) < 1e-6)
    return {"verdict": "ALL_PASS" if ok else "FAIL", "hz": s.get("hz_from_t_ns"),
            "consistency_frames": len(cf), "detail": s}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--seconds", type=float, default=8.0)
    p.add_argument("--dump-frames", help="write consistency-check frames JSON to this path")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args()
    out = selftest() if a.selftest else probe(a.frames, a.seconds, a.dump_frames)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["verdict"] in ("ALL_PASS", "PASS") else 1


if __name__ == "__main__":
    raise SystemExit(main())
