#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：systemd 失败单元 + journal 错误行 + socket/关键服务状态。

用于找是否还有被同一 contract 根因卡住、可低风险闭环的服务。
所有命令只读；输出单行 JSON。
"""
import json
import os
import subprocess
import sys

UNITS = ["robotd", "padd", "gamesir-xboxd", "btd", "configd", "mediad", "updaterd", "md-wifi-qr"]
ERR_WORDS = ("fail", "error", "denied", "panic", "config", "contract", "refus")


def classify_failed(text):
    units = []
    for ln in text.splitlines():
        parts = ln.strip().split()
        if parts and parts[0].endswith(".service") and "failed" in parts:
            units.append(parts[0])
    return sorted(set(units))


def extract_err_lines(text, limit=40):
    out = []
    for ln in text.splitlines():
        low = ln.lower()
        if any(w in low for w in ERR_WORDS):
            s = ln.strip()
            if s and s not in out:
                out.append(s[:240])
    return out[-limit:]


def selftest():
    a = classify_failed("padd.service loaded failed failed X\nrobotd.service loaded active running Y\n")
    b = classify_failed("btd.service loaded active running Z\n")
    e = extract_err_lines("ok line\nERR failed contract missing\nwarn\n", limit=10)
    ok = (a == ["padd.service"] and b == [] and len(e) == 1 and "contract" in e[0])
    print(json.dumps({"selftest": ok, "checks": 3, "negative_controls": 2}))
    return 0 if ok else 2


def run(cmd, timeout=25):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout[-12000:], "err": r.stderr[:500]}
    except Exception as exc:
        return {"error": repr(exc)}


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = {"units": {}, "sockets": [], "journal_errors": {}}

    failed = run(["systemctl", "list-units", "--type=service", "--state=failed", "--no-pager", "--plain"])
    out["failed_services"] = classify_failed(failed.get("out", ""))
    out["failed_raw"] = failed

    for name in UNITS:
        r = run(["systemctl", "show", name + ".service", "-p", "ActiveState", "-p", "SubState",
                 "-p", "Result", "-p", "ExecMainStatus", "-p", "UnitFileState", "--no-pager"])
        out["units"][name] = r

    jr = run(["journalctl", "-b", "--no-pager", "-n", "400"], timeout=40)
    out["journal_errors"]["all"] = extract_err_lines(jr.get("out", ""))

    try:
        out["sockets"] = sorted(
            f for f in os.listdir("/run") if f.endswith(".sock")
        )
    except Exception as exc:
        out["sockets"] = ["ERROR:" + repr(exc)]

    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
