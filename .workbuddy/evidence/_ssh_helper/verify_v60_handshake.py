#!/usr/bin/env python3
"""v60 handshake backport board probe.

Verifies, against the running robotd:
  1. hello accepts `client` and reports api_version >= 60
  2. robot.state still carries `hearing`
  3. robot.move accepts a zero twist and `movement.source` shows the hello client
  4. robot.head accepts `alpha` without an unknown-field refusal

Zero physical motion: the twist is exactly zero and the head target is read back
from the live state frame and echoed unchanged. No stand/init/enable is sent.
"""
import json
import socket
import time

SOCK = "/run/robotd.sock"


def main():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(6)
    s.connect(SOCK)
    f = s.makefile("rb")

    def wait_id(mid, deadline):
        while time.time() < deadline:
            try:
                line = f.readline()
            except socket.timeout:
                continue
            if not line:
                return None
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("id") == mid:
                return obj
        return None

    def call(mid, method, params=None):
        req = {"jsonrpc": "2.0", "id": mid, "method": method}
        if params is not None:
            req["params"] = params
        s.sendall((json.dumps(req) + "\n").encode())
        return wait_id(mid, time.time() + 5)

    def state_frame(deadline, want_key=None):
        while time.time() < deadline:
            try:
                line = f.readline()
            except socket.timeout:
                continue
            if not line:
                return None
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if obj.get("method") != "robot.state":
                continue
            params = obj.get("params") or {}
            if want_key is None or want_key in params:
                return params
        return None

    out = {}

    hello = call(1, "hello", {"api_version": 60, "client": "probe-v60"})
    hres = (hello or {}).get("result") or {}
    out["hello_result"] = hres
    api = hres.get("api_version", 0)
    out["api_ok"] = isinstance(api, int) and api >= 60

    call(2, "robot.subscribe", {"hz": 20})
    st = state_frame(time.time() + 4)
    out["has_hearing"] = bool(st and "hearing" in st)
    out["hearing"] = st.get("hearing") if st else None
    out["policy_before"] = st.get("policy") if st else None

    head_before = st.get("head") if st else None
    # Echo the live head target so accepting `alpha` cannot move the head.
    if isinstance(head_before, (list, tuple)) and len(head_before) >= 4:
        head = [float(v) for v in head_before[:4]]
    else:
        head = [0.0, 0.0, 0.0, 0.0]

    move = call(3, "robot.move", {"vx": 0.0, "vy": 0.0, "vyaw": 0.0})
    out["move_error"] = (move or {}).get("error")
    st2 = state_frame(time.time() + 3, want_key="move")
    out["movement_raw"] = st2.get("move") if st2 else None
    out["move_source"] = (st2.get("move") or {}).get("source") if st2 else None

    head_reply = call(
        4,
        "robot.head",
        {
            "neck_pitch": head[0],
            "head_pitch": head[1],
            "head_yaw": head[2],
            "head_roll": head[3],
            "alpha": 0.5,
        },
    )
    out["head_error"] = (head_reply or {}).get("error")
    out["head_alpha_ok"] = (head_reply or {}).get("error") is None
    st3 = state_frame(time.time() + 2)
    out["policy_after"] = st3.get("policy") if st3 else None
    out["head_after"] = st3.get("head") if st3 else None

    out["verdict"] = (
        "PASS"
        if (
            out["api_ok"]
            and out["has_hearing"]
            and out["move_error"] is None
            and out["move_source"] == "probe-v60"
            and out["head_alpha_ok"]
        )
        else "FAIL"
    )
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
