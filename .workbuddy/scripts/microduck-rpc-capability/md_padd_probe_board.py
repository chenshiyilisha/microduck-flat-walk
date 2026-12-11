#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：padd.service 状态与 journal 尾部。"""
import json
import subprocess
import sys


def parse_state(text):
    return {"active": "ActiveState=active" in text,
            "failed": "ActiveState=failed" in text}


def selftest():
    a = parse_state("ActiveState=active\nSubState=running\n")
    b = parse_state("ActiveState=failed\nSubState=failed\n")
    ok = a["active"] and not a["failed"] and b["failed"] and not b["active"]
    print(json.dumps({"selftest": ok, "checks": 2, "negative_controls": 1}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = {}
    for key, cmd in (
        ("show", ["systemctl", "show", "padd.service", "-p", "ActiveState", "-p", "SubState",
                  "-p", "ExecStart", "-p", "Result", "--no-pager"]),
        ("journal", ["journalctl", "-u", "padd", "-b", "--no-pager", "-n", "60"]),
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            out[key] = {"rc": r.returncode, "out": r.stdout[-5000:], "err": r.stderr[:300]}
        except Exception as e:
            out[key] = {"error": repr(e)}
    out["state"] = parse_state(out.get("show", {}).get("out", ""))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
