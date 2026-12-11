#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：连续采样 robot.busStatus，看 missing IDs 是否偶发/持续。

journal 出现 `missing IDs [20,23] consecutive=1` 后，用多次采样区分：
  - 偶发单帧抖动（consecutive_missing 归零、missing_total 很小）
  - 持续退化（同一 ID 反复 missing、missing_total 增长）
只读 RPC；不写寄存器、不停服务、不改配置。输出单行 JSON。
"""
import json
import socket
import subprocess
import sys
import time

SOCK = "/run/robotd.sock"


def rpc(method, params=None, timeout=3.0):
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
        f.flush()
        line = f.readline().decode("utf-8", errors="replace")
        s.close()
        if not line.strip():
            return {"status": "EMPTY_REPLY"}
        obj = json.loads(line)
        if "error" in obj:
            return {"status": "RPC_ERROR", "error": obj["error"]}
        return {"status": "OK", "result": obj.get("result")}
    except Exception as exc:
        return {"status": "EXCEPTION", "err": "%s: %s" % (type(exc).__name__, str(exc)[:200])}


def condense(rep):
    """只保留判 stability 需要的字段，缺字段不猜。"""
    if rep.get("status") != "OK" or not isinstance(rep.get("result"), dict):
        return {"status": rep.get("status")}
    r = rep["result"]
    n = r.get("native") if isinstance(r.get("native"), dict) else {}
    joints = n.get("joints") if isinstance(n.get("joints"), list) else []
    return {
        "status": "OK",
        "cycle": r.get("cycle"),
        "all_joints_fresh": r.get("all_joints_fresh"),
        "last_cycle_error": r.get("last_cycle_error"),
        "partial_sample": r.get("partial_sample"),
        "native_all_joints_fresh": n.get("all_joints_fresh"),
        "stale_joint_ids": n.get("stale_joint_ids"),
        "partial_samples_total": n.get("partial_samples_total"),
        "joints": [
            {k: j.get(k) for k in ("id", "name", "feedback_fresh", "consecutive_missing",
                                    "missing_total", "sample_age_ms", "volts")}
            for j in joints if isinstance(j, dict)
        ],
    }


def selftest():
    fake = {"status": "OK", "result": {
        "cycle": 7, "all_joints_fresh": False,
        "native": {"all_joints_fresh": False, "stale_joint_ids": [20],
                   "partial_samples_total": 3,
                   "joints": [{"id": 20, "consecutive_missing": 1,
                               "missing_total": 3, "feedback_fresh": False}]},
    }}
    c = condense(fake)
    neg = condense({"status": "RPC_ERROR", "error": {"code": -1}})
    ok = (c["stale_joint_ids"] == [20] and c["joints"][0]["missing_total"] == 3
          and c["all_joints_fresh"] is False and neg.get("status") == "RPC_ERROR"
          and "joints" not in neg)
    print(json.dumps({"selftest": ok, "checks": 4, "negative_controls": 1}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = {"provenance": "BUS_STABILITY_READONLY_PROBE", "sock": SOCK, "samples": []}
    for _ in range(8):
        out["samples"].append(condense(rpc("robot.busStatus")))
        time.sleep(0.5)
    try:
        r = subprocess.run(["journalctl", "-u", "robotd", "-b", "--no-pager", "-n", "80"],
                           capture_output=True, text=True, timeout=25)
        out["robotd_journal"] = {"rc": r.returncode, "out": r.stdout[-8000:]}
    except Exception as exc:
        out["robotd_journal"] = {"error": repr(exc)}
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
