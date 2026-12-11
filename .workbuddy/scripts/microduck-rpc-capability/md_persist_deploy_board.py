#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧写：把扫码依赖+修复版模块固定化到 /opt/robot/wifi-qr（非 /tmp，重启不丢）。

低风险可回滚：
- 依赖从 /tmp/md-qr/libs 复制（不重装、不吃网络）；固定到 /opt/robot/wifi-qr/libs
- 修复版模块由 runner --push-dir 已上传到 /tmp/microduck-wifi-qr/，复制到固定路径覆盖 bug 旧版
- 复制前先备份旧模块到 /opt/robot/wifi-qr/.bak-<stamp>/
- 权限 robot 组可读（g+rX）
- 提供 rollback 说明

必须 sudo 执行（/opt/robot/wifi-qr owner=btd，radxa 无写权限）。
输出一行 JSON。
"""
from __future__ import annotations
import json
import os
import shutil
import subprocess
import sys
import time

BASE = "/opt/robot/wifi-qr"
LIBS = BASE + "/libs"
SRC_LIBS = "/tmp/md-qr/libs"
SRC_MODS = "/tmp/microduck-wifi-qr"
MODULES = ["md_wifi_qr_parse.py", "md_wifi_qr_decode.py", "md_wifi_qr_ipc.py",
           "md_wifi_qr_state.py", "md_wifi_qr_run.py"]


def run(cmd, timeout=180):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    return {"cmd": cmd, "rc": r.returncode, "out": r.stdout.strip()[-300:], "err": r.stderr.strip()[-300:]}


def main():
    facts = {"provenance": "PERSIST_DEPLOY_WRITE", "base": BASE, "libs": LIBS}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bak = BASE + "/.bak-" + stamp
    facts["backup_dir"] = bak

    # 前置检查
    if not os.path.isdir(SRC_LIBS):
        facts["verdict"] = "ABORT_SRC_LIBS_MISSING"
        print(json.dumps(facts, ensure_ascii=False, sort_keys=True)); return
    if not os.path.isfile(SRC_MODS + "/md_wifi_qr_ipc.py"):
        facts["verdict"] = "ABORT_SRC_MODS_MISSING"
        print(json.dumps(facts, ensure_ascii=False, sort_keys=True)); return

    ops = []
    # 1) 备份旧模块（若存在）
    backed = []
    os.makedirs(bak, exist_ok=True)
    for m in MODULES:
        old = os.path.join(BASE, m)
        if os.path.isfile(old):
            shutil.copy2(old, os.path.join(bak, m))
            backed.append(m)
    facts["backed_up_modules"] = backed

    # 2) 复制依赖到固定路径（复制而非移动，保留 /tmp 原件供回滚对照）
    if os.path.isdir(LIBS):
        shutil.rmtree(LIBS)
    shutil.copytree(SRC_LIBS, LIBS)
    facts["libs_copied"] = True

    # 3) 复制修复版模块覆盖 bug 版
    copied = []
    for m in MODULES:
        shutil.copy2(os.path.join(SRC_MODS, m), os.path.join(BASE, m))
        copied.append(m)
    facts["modules_copied"] = copied

    # 4) 设 robot 组可读（g+rX 递归）
    ops.append(run("chgrp -R robot %s %s" % (LIBS, BASE)))
    ops.append(run("chmod -R g+rX %s %s" % (LIBS, BASE)))
    facts["perm_ops"] = ops

    # 5) 固定路径验证：用系统 python + PYTHONPATH=固定 libs，import 三依赖 + 修复版 ipc
    code = ("import sys; sys.path.insert(0,'%s'); sys.path.insert(0,'%s'); "
            "import numpy,PIL,zxingcpp,md_wifi_qr_ipc as ipc; "
            "print('VER_OK', numpy.__version__, PIL.__version__, "
            "hasattr(ipc,'SUPPORTED_API_VERSIONS'))" % (LIBS, BASE))
    r = subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True, timeout=30)
    facts["verify"] = {"rc": r.returncode, "out": r.stdout.strip()[:200], "err": r.stderr.strip()[-300:]}

    verified = (r.returncode == 0 and "VER_OK" in r.stdout and "True" in r.stdout)
    facts["verdict"] = "PERSIST_DEPLOY_OK" if verified else "PERSIST_DEPLOY_UNVERIFIED"
    facts["rollback"] = ("rm -rf %s libs.md-qr-copy; "
                         "cp %s/*.py %s/  # 恢复备份模块" % (LIBS, bak, BASE))
    facts["note"] = ("依赖固定到 %s（非 /tmp，重启不丢）；模块修复版覆盖 bug 版；"
                     "运行需 PYTHONPATH=%s；空 .venv 未用。" % (LIBS, LIBS))
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
