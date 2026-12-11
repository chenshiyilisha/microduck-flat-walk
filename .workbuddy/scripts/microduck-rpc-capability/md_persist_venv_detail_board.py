#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：逐个 import .venv 依赖，记录每个包的错误/版本。输出一行 JSON。"""
from __future__ import annotations
import json
import subprocess
import os

PY = "/opt/robot/wifi-qr/.venv/bin/python3"


def main():
    facts = {"provenance": "PERSIST_VENV_DETAIL_READONLY", "python": PY,
             "exists": os.path.exists(PY)}
    if facts["exists"]:
        checks = {}
        for m in ("numpy", "PIL", "zxingcpp"):
            r = subprocess.run([PY, "-c", "import %s; print(getattr(%s,'__version__','?'))" % (m, m)],
                               capture_output=True, text=True, timeout=20)
            checks[m] = {"rc": r.returncode, "version": r.stdout.strip()[:80],
                         "err": r.stderr.strip()[-400:]}
        facts["imports"] = checks
        # site-packages 目录列表
        try:
            import glob
            sp = glob.glob("/opt/robot/wifi-qr/.venv/lib/python3.13/site-packages/*")
            facts["site_packages"] = [os.path.basename(x) for x in sp[:40]]
            facts["site_packages_count"] = len(sp)
        except Exception as e:
            facts["site_packages_err"] = str(e)[:100]
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
