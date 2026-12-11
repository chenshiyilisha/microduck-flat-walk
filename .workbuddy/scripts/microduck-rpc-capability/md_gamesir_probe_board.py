#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：gamesir-xboxd.service 失败原因定性。"""
import json
import subprocess
import sys


def parse(text):
    kv = {}
    for ln in text.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
    return kv


def selftest():
    a = parse("ActiveState=failed\nResult=exit-code\nExecMainStatus=1\n")
    b = parse("ActiveState=active\nSubState=running\n")
    ok = a.get("ActiveState") == "failed" and a.get("ExecMainStatus") == "1" and b.get("ActiveState") == "active"
    print(json.dumps({"selftest": ok, "checks": 2, "negative_controls": 1}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = {}
    for key, cmd in (
        ("show", ["systemctl", "show", "gamesir-xboxd.service", "-p", "ActiveState",
                  "-p", "SubState", "-p", "Result", "-p", "ExecMainStatus",
                  "-p", "ExecStart", "-p", "Documentation", "--no-pager"]),
        ("journal", ["journalctl", "-u", "gamesir-xboxd", "-b", "--no-pager", "-n", "80"]),
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
            out[key] = {"rc": r.returncode, "out": r.stdout[-7000:], "err": r.stderr[:300]}
        except Exception as exc:
            out[key] = {"error": repr(exc)}
    out["kv"] = parse(out.get("show", {}).get("out", ""))
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
