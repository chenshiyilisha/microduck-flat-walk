#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：判断「装黑匣子 (duck-rec/duck-journal)」在板上是否可行、是否有必要。

一手依据：fanhao375/microduck-replica @ 3029c9e
  tools/radxa/onboard-analysis/duck_rec.py —— 只调 robot.subscribe 订阅 50Hz 状态，
  每秒 fsync，不发任何控制；robotd 断开记 rec_error 并重连。
  duck-rec.service / duck-journal.service —— User=duck，路径写死 /home/duck/...。

要回答的关键问题（都不是靠推断）：
  1) 板上 control48 固件有没有 robot.subscribe 方法？没有=>装了也只能记 rec_error。
  2) 板上有没有 duck 用户？service 写死 User=duck；没有=>装了起不来。
  3) /home/duck/tools、/home/duck/r17/rec 路径在不在？（写死路径）
  4) journald 是否已持久化到盘？若是，duck-journal 的「拔电不丢」价值下降。
  5) robotd.sock 权限与所属组，duck 用户能否读？

安全铁律：全程只读。robot.subscribe 用【故意非法参数】探测——方法存在回参数错、
不存在回 unknown method；只发一帧就断开，绝不进入订阅流，不产生任何物理动作。

出口码：全部采集成功 0；selftest 失败 2。输出单行 JSON。
"""
import json
import os
import socket
import subprocess
import sys

SOCK = "/run/robotd.sock"


def rpc_call(method, params, timeout=3.0):
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                      separators=(",", ":"))
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((line + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "detail": "%s: %s" % (type(e).__name__, str(e)[:160])}
    if not raw:
        return {"status": "EMPTY_REPLY"}
    try:
        msg = json.loads(raw)
    except ValueError:
        return {"status": "BAD_JSON", "raw": raw[:200]}
    if "error" in msg:
        e = msg["error"]
        return {"status": "RPC_ERROR", "code": e.get("code"),
                "message": str(e.get("message"))[:200]}
    return {"status": "OK", "result_keys": list(msg.get("result", {}).keys())
            if isinstance(msg.get("result"), dict) else type(msg.get("result")).__name__}


def classify_subscribe(r):
    """方法在不在 dispatch 表里。"""
    if r["status"] == "RPC_ERROR":
        msg = (r.get("message") or "").lower()
        code = r.get("code")
        if "unknown method" in msg or "not served by" in msg or code == -32601:
            return "ABSENT"
        if code == -32602 or "invalid params" in msg or "missing field" in msg \
                or "invalid type" in msg or "data did not match" in msg or "expected" in msg:
            return "PRESENT"
        return "UNKNOWN"
    if r["status"] == "OK":
        return "PRESENT"  # 假方法不会返回 OK
    return "UNKNOWN"


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout[-2500:], "err": r.stderr[:500]}
    except Exception as exc:
        return {"error": repr(exc)}


def selftest():
    cases = [
        ({"status": "RPC_ERROR", "code": -32601, "message": "unknown method"}, "ABSENT"),
        ({"status": "RPC_ERROR", "code": -32602, "message": "invalid params"}, "PRESENT"),
        ({"status": "RPC_ERROR", "code": -32602, "message": "data did not match"}, "PRESENT"),
        ({"status": "OK", "result_keys": ["joints"]}, "PRESENT"),
        ({"status": "RPC_ERROR", "code": -32000, "message": "other"}, "UNKNOWN"),
        ({"status": "EMPTY_REPLY"}, "UNKNOWN"),
        ({"status": "TRANSPORT_ERROR", "detail": "x"}, "UNKNOWN"),
    ]
    got = [classify_subscribe(r) for r, _ in cases]
    exp = [e for _, e in cases]
    ok = got == exp
    print(json.dumps({"selftest": ok, "checks": len(cases),
                      "got": got, "expected": exp,
                      "negative_controls": sum(1 for e in exp if e in ("ABSENT", "UNKNOWN"))}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()

    # 故意非法参数：subscribe 需要合法的订阅参数；给一个绝不会合法的结构
    sub = rpc_call("robot.subscribe", {"__probe_illegal__": "__NO_SUBSCRIBE__"})
    sub["classification"] = classify_subscribe(sub)
    # 负对照：假方法必须 ABSENT
    fake = rpc_call("robot.thisSubscribeDoesNotExist_9f3a", {})
    fake["classification"] = classify_subscribe(fake)

    checks = {
        "id_duck": run(["bash", "-lc", "id duck 2>&1 || echo NO_DUCK_USER"]),
        "home_duck": run(["bash", "-lc", "ls -ld /home/duck /home/duck/tools /home/duck/r17/rec 2>&1 || true"]),
        "home_radxa": run(["bash", "-lc", "ls -ld /home/radxa 2>&1 || true"]),
        "sock": run(["bash", "-lc", "ls -l /run/robotd.sock; stat -c '%a %U:%G' /run/robotd.sock 2>&1"]),
        "journald_persist": run(["bash", "-lc",
            "echo '--- Storage ---'; grep -i '^Storage' /etc/systemd/journald.conf 2>/dev/null || echo 'Storage not set (default=auto)'; "
            "echo '--- /var/log/journal ---'; ls -la /var/log/journal/ 2>&1 | head -20; "
            "echo '--- disk usage ---'; du -sh /var/log/journal/ 2>/dev/null || echo 'no persisted journal'"]),
        "boot_id": run(["bash", "-lc", "cut -c1-6 /proc/sys/kernel/random/boot_id"]),
        "duck_units": run(["bash", "-lc",
            "systemctl list-unit-files --no-pager --plain 2>/dev/null | grep -i duck || echo NO_DUCK_UNITS"]),
    }

    out = {
        "provenance": "BOARD_BLACKBOX_FEASIBILITY_PROBE",
        "method": "robot.subscribe illegal-param probe (one frame, no stream) + read-only fs/user checks",
        "subscribe": sub,
        "fake_method_control": fake,
        "checks": checks,
    }
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
