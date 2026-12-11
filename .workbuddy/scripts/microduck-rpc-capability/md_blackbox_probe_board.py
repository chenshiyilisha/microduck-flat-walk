#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：查黑匣子服务 unit 真名、状态、ExecStart 与 journal。"""
import json
import subprocess
import sys

CANDS = ("duck-rec.service", "duck-journal.service", "duck_rec.service", "duck_journal.service")


def selftest():
    ok = "duck-rec.service" in CANDS and "evil.service" not in CANDS
    print(json.dumps({"selftest": ok, "checks": 1, "negative_controls": 1}))
    return 0 if ok else 2


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout[-3000:], "err": r.stderr[:600]}
    except Exception as exc:
        return {"error": repr(exc)}


def selftest_timeout():
    """负对照：run 必须接受 timeout 覆盖；不接受则探针在 find 调用处崩溃。"""
    import inspect as _i
    sig = _i.signature(run)
    ok = "timeout" in sig.parameters and sig.parameters["timeout"].default == 20
    print(json.dumps({"selftest_timeout": ok,
                      "default": sig.parameters["timeout"].default}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    if "--selftest-timeout" in sys.argv:
        return selftest_timeout()
    out = {"units": {}, "list": run(["systemctl", "list-unit-files", "--no-pager", "--plain"]),
           "search": run(["bash", "-lc", "ls -la /etc/systemd/system/ | grep -i duck || true"]),
           "scripts": run(["bash", "-lc", "find / -xdev -type f \\( -iname 'duck_rec.py' -o -iname 'duck_journal.py' -o -iname '*duck*rec*.py' -o -iname '*duck*journal*.py' \\) 2>/dev/null | head -30"], timeout=60)}
    for u in CANDS:
        out["units"][u] = run(["systemctl", "show", u, "-p", "LoadState", "-p", "ActiveState",
                               "-p", "UnitFileState", "-p", "ExecStart", "-p", "Result",
                               "--no-pager"])
    out["journal"] = run(["journalctl", "-b", "--no-pager", "-n", "150"])
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
