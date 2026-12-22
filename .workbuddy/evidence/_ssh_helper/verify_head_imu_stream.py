"""Read-only probe for robotd's `head_imu.stream` (no motion, no intent).

Run on the board: python3 - < verify_head_imu_stream.py
"""
import json
import socket
import time

SOCK = "/run/robotd.sock"
FRAME_METHOD = "head_imu.frame"


def probe(seconds=3.0):
    out = {"verdict": "UNVERIFIED", "frames": 0}
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(6.0)
    s.connect(SOCK)
    req = {"jsonrpc": "2.0", "id": 1, "method": "head_imu.stream", "params": {}}
    s.sendall((json.dumps(req) + "\n").encode())
    f = s.makefile("rb")
    deadline = time.time() + seconds
    while time.time() < deadline:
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
            p = msg.get("params") or {}
            out["frames"] = out["frames"] + 1
            if out["frames"] == 1:
                out["first"] = p
            out["last"] = p
            if out["frames"] >= 5:
                break
    s.close()
    first, last = out.get("first"), out.get("last")
    if out.get("frames", 0) >= 2 and first and last:
        out["seq_advanced"] = last["seq"] > first["seq"]
        out["t_ns_advanced"] = last["t_ns"] > first["t_ns"]
        out["verdict"] = "PASS" if out["seq_advanced"] and out["t_ns_advanced"] else "FAIL"
    return out


if __name__ == "__main__":
    print(json.dumps(probe(), ensure_ascii=False, indent=2))
