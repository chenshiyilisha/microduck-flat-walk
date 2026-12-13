#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读验证 proximity 决策层真的在跑：订阅 robot.state 抓帧看 proximity 字段。

零 intent、零 torque、零物理。只订阅状态流 + 读 journal。
"""
import json
import socket
import subprocess
import time

SOCK = "/run/robotd.sock"
N_FRAMES = 20


def journal_probe():
    p = subprocess.run(
        ["bash", "-lc", "journalctl -u robotd --no-pager -n 300 2>/dev/null | grep -i proximity | tail -10 || true"],
        capture_output=True, text=True, timeout=30)
    return p.stdout or ""


def main():
    frames = []
    sub_err = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(8)
        s.connect(SOCK)
        # SubscribeParams{hz:Option<u32>}: {} => every tick (absent hz).
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                               "params": {}}) + "\n").encode())
        f = s.makefile("rwb")
        deadline = time.time() + 12
        while time.time() < deadline and len(frames) < N_FRAMES:
            raw = f.readline()
            if not raw:
                break
            try:
                obj = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                continue
            # notification: {"jsonrpc":"2.0","method":"robot.state","params":{...}}
            params = obj.get("params") if isinstance(obj, dict) else None
            if isinstance(params, dict) and "proximity" in params:
                frames.append({"seq": len(frames), "proximity": params["proximity"]})
        s.close()
    except Exception as e:
        sub_err = "%s: %s" % (type(e).__name__, e)

    actions = {}
    prox_present = 0
    for fr in frames:
        p = fr["proximity"]
        if isinstance(p, dict):
            prox_present += 1
            a = p.get("action", "?")
            actions[a] = actions.get(a, 0) + 1
    print(json.dumps({
        "provenance": "PROXIMITY_STATE_VERIFY_BOARD",
        "subscribe_error": sub_err,
        "frames_with_proximity": prox_present,
        "action_histogram": actions,
        "last_proximity": frames[-1]["proximity"] if frames else None,
        "journal_proximity_lines": journal_probe(),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
