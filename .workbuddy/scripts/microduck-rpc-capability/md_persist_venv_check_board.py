#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：核对 /opt/robot/wifi-qr 预置 .venv 依赖 + 模块版本指纹 + verify_board.py 内容。

不写。输出一行 JSON。
"""
from __future__ import annotations
import hashlib
import json
import os
import subprocess
import sys


def sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]
    except Exception as e:
        return "ERR:" + type(e).__name__


def main():
    facts = {"provenance": "PERSIST_VENV_CHECK_READONLY"}
    base = "/opt/robot/wifi-qr"
    py = base + "/.venv/bin/python3"
    facts["venv_python_exists"] = os.path.exists(py)
    facts["venv_pyvenv_cfg"] = open(base + "/.venv/pyvenv.cfg").read()[:300] if os.path.exists(base + "/.venv/pyvenv.cfg") else None

    # 用 .venv python 直接 import 三个依赖（不经 PYTHONPATH）
    if facts["venv_python_exists"]:
        code = "import json,importlib; o={}; [o.__setitem__(m,getattr(importlib.import_module(m),'__version__','?')) for m in ('numpy','PIL','zxingcpp')]; print(json.dumps(o))"
        try:
            r = subprocess.run([py, "-c", code], capture_output=True, text=True, timeout=20)
            facts["venv_deps"] = {"rc": r.returncode, "out": r.stdout.strip()[:400], "err": r.stderr.strip()[:200]}
        except Exception as e:
            facts["venv_deps"] = {"error": type(e).__name__}

    # 模块 sha256（判断是否修复版）
    facts["module_sha"] = {}
    for m in ("md_wifi_qr_ipc.py", "md_wifi_qr_decode.py", "md_wifi_qr_parse.py",
              "md_wifi_qr_state.py", "md_wifi_qr_run.py", "verify_board.py"):
        facts["module_sha"][m] = sha(os.path.join(base, m))

    # ipc.py 里是否还是写死 37（bug 版标志）
    ipc = os.path.join(base, "md_wifi_qr_ipc.py")
    try:
        txt = open(ipc, encoding="utf-8").read()
        facts["ipc_has_supported_set"] = "SUPPORTED_API_VERSIONS" in txt
        facts["ipc_has_hardcode_check"] = "hello.get(\"api_version\") != API_VERSION" in txt
        facts["ipc_size"] = len(txt.encode())
    except Exception as e:
        facts["ipc_read_error"] = str(e)[:100]

    # verify_board.py 内容（看板上预置的验证脚本做了什么）
    try:
        facts["verify_board_src"] = open(os.path.join(base, "verify_board.py"), encoding="utf-8").read()[:2000]
    except Exception as e:
        facts["verify_board_src"] = "ERR " + str(e)[:80]

    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
