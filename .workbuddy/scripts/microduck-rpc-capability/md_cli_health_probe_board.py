#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读 CLI 交叉探针：robotctl health / policy list 的 rc 与原文。"""
import json
import shutil
import subprocess
import sys

CANDS = ["/opt/robot/fanhao/robotctl", "robotctl"]


def parse_health(text):
    import re
    norm = re.sub(r"\s+", " ", text or "").strip()
    return {"healthy": bool(re.search(r"\brobot healthy\b", norm)),
            "degraded": bool(re.search(r"\brobot degraded\b", norm))}


def selftest():
    a = parse_health("robot healthy\nbus ok\n")
    b = parse_health("robot degraded\nbus ok\n")
    ok = a["healthy"] and not a["degraded"] and b["degraded"] and not b["healthy"]
    print(json.dumps({"selftest": ok, "checks": 2, "negative_controls": 1}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    found = []
    try:
        r = subprocess.run(["find", "/opt/robot", "-maxdepth", "6", "-type", "f", "-name", "robotctl"],
                           capture_output=True, text=True, timeout=20)
        found = [x for x in r.stdout.splitlines() if x.strip()][:20]
    except Exception as e:
        found = ["find_error:" + repr(e)]
    candidates = [p for p in CANDS if (p if p.startswith("/") else shutil.which(p))] + found
    cli = next((p for p in candidates if p.startswith("/") and __import__("os").path.isfile(p)), None)
    out = {"cli": cli, "cli_candidates": candidates, "commands": {}}
    if not cli:
        out["error"] = "robotctl_not_found"
        print(json.dumps(out, ensure_ascii=False))
        return 0
    for cmd in (["health"], ["policy", "list"]):
        key = " ".join(cmd)
        try:
            r = subprocess.run([cli] + cmd, capture_output=True, text=True, timeout=20)
            out["commands"][key] = {"rc": r.returncode, "out": r.stdout[:4000], "err": r.stderr[:400]}
        except Exception as e:
            out["commands"][key] = {"error": repr(e)}
    h = out["commands"].get("health", {}).get("out", "")
    out["health_parsed"] = parse_health(h)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
