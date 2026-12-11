#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黑匣子落板安装（用户 2026-12-06 明确授权）。

装的是纯日志服务：duck-rec（只读订阅 robot.subscribe）、duck-journal（只读抄 journalctl），
零 intent / 零扭矩 / 不碰 0x0B/HOME/寄存器 / 不改 robotd 服务本体与配置。

幂等 + 可回滚：
  - 已安装且服务 active ⇒ 不重复写文件、不重启，返回 ALREADY_ACTIVE
  - 安装前记录 before 状态；生成 /home/radxa/rollback-blackbox.sh（disable --now + 删 unit + daemon-reload）
  - 源文件内容从 _blackbox_payload.py 逐字 base64 解出，仅 unit 做 User=duck→radxa /
    /home/duck→/home/radxa 适配；py 脚本内容一字不改

unit 适配只改这三个串；若适配后仍有用户/路径维度的 duck 残留（User=duck / /home/duck
等）则拒绝安装（防半适配）；Description 的 Microduck 产品名与 duck_*.py 脚本名合法保留。
"""
from __future__ import annotations

import base64
import json
import pathlib
import subprocess
import time

import _blackbox_payload as PAY

TOOLS = pathlib.Path("/home/radxa/tools")
REC = pathlib.Path("/home/radxa/r17/rec")
SYSTEMD = pathlib.Path("/etc/systemd/system")
UNITS = ("duck-rec.service", "duck-journal.service")
PYS = ("duck_rec.py", "duck_journal.py", "duck_health_log.py")
ROLLBACK = pathlib.Path("/home/radxa/rollback-blackbox.sh")


def run(argv, timeout=30):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2000], "err": p.stderr.strip()[:800]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}


def active(name):
    return run(["systemctl", "is-active", name], 10).get("out")


def main():
    result = {"provenance": "BLACKBOX_INSTALL_BOARD", "captured_at_epoch": time.time(),
              "note": "user-authorized; read-only subscribe+journal services only; zero intent/torque"}
    result["before"] = {u: active(u) for u in UNITS}

    # 幂等：两服务都 active 则跳过写入
    if all(result["before"][u] == "active" for u in UNITS):
        result["result"] = "ALREADY_ACTIVE"
        result["after"] = result["before"]
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
        return 0

    # 1) 目录
    for d in (TOOLS, REC):
        run(["install", "-d", "-o", "radxa", "-g", "radxa", "-m", "0755", str(d)])

    # 2) py 脚本（内容一字不改）
    for name in PYS:
        p = TOOLS / name
        p.write_bytes(base64.b64decode(PAY.PAYLOAD[name]))
        run(["chown", "radxa:radxa", str(p)])
        run(["chmod", "0644", str(p)])

    # 3) unit 适配（只改三个串；核对残留）
    adapted = {}
    for name in UNITS:
        text = base64.b64decode(PAY.PAYLOAD[name]).decode("utf-8")
        text = text.replace("User=duck", "User=radxa")
        text = text.replace("/home/duck", "/home/radxa")
        # 只查「用户/路径维度」残留：Description 的 Microduck 产品名、脚本文件名
        # duck_*.py 都合法保留（必须与已安装的 py 同名）。
        bad = [tok for tok in ("User=duck", "/home/duck", "duck@", "--user=duck")
               if tok in text]
        if bad or "/home/radxa" not in text:
            result["result"] = "REFUSE_UNEXPECTED_DUCK_REF"
            result["unit"] = name
            result["bad_tokens"] = bad
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            return 2
        p = SYSTEMD / name
        p.write_text(text, encoding="utf-8")
        run(["chown", "root:root", str(p)])
        run(["chmod", "0644", str(p)])
        adapted[name] = text

    # 4) 回滚脚本（先写，失败也能回）
    rb = "\n".join([
        "#!/bin/bash",
        "# 黑匣子回滚：停用并删除两个日志服务与 unit；保留录制数据（不删 /home/radxa/r17/rec）",
        "set -e",
        *["systemctl disable --now %s 2>/dev/null || true" % u for u in UNITS],
        *["rm -f %s" % (SYSTEMD / u) for u in UNITS],
        "systemctl daemon-reload",
        "echo BLACKBOX_ROLLED_BACK",
    ])
    ROLLBACK.write_text(rb + "\n", encoding="utf-8")
    run(["chown", "radxa:radxa", str(ROLLBACK)])
    run(["chmod", "0755", str(ROLLBACK)])
    result["rollback_script"] = str(ROLLBACK)

    # 5) daemon-reload + enable --now
    result["daemon_reload"] = run(["systemctl", "daemon-reload"], 30)
    enable_rc = {}
    for u in UNITS:
        enable_rc[u] = run(["systemctl", "enable", "--now", u], 45)
    result["enable_rc"] = enable_rc

    # 6) 立即验证（最多等 ~8s）
    after = {}
    for u in UNITS:
        for _ in range(16):
            after[u] = active(u)
            if after[u] == "active":
                break
            time.sleep(0.5)
    result["after"] = after
    result["unit_adapted"] = sorted(adapted)
    ok = all(v == 0 for v in (enable_rc[u]["rc"] for u in UNITS)) and all(
        after.get(u) == "active" for u in UNITS)
    result["result"] = "BLACKBOX_ENABLED" if ok else "BLACKBOX_NEEDS_REVIEW"
    if not ok:
        result["next"] = ["inspect enable_rc/after; rollback: bash %s" % ROLLBACK]
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    main()
