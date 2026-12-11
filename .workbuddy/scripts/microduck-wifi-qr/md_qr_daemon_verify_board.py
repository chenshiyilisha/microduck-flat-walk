#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读验证：扫码常驻守护的身份、门控、权限负对照。

- btd 用户显式触发 → 守护必须接受请求但由状态机拒绝（当前 WiFi 已连，arm 不该开窗口）
- nobody 用户触发 → socket 0600 owner btd，必须连接失败（负对照）
- 采 journal 尾部确认无 traceback、无凭据泄漏

主进程 root，subprocess 调自己降权；输出一行 JSON。
"""
from __future__ import annotations

import json
import os
import pwd
import subprocess
import sys

TRIGGER = "/opt/robot/wifi-qr/md_wifi_qr_trigger.py"


def run(argv, timeout=30):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:800], "err": p.stderr.strip()[:400]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:150])}


def child(user):
    u = pwd.getpwnam(user)
    os.initgroups(user, u.pw_gid)
    os.setgid(u.pw_gid)
    os.setuid(u.pw_uid)
    # 子进程只打印 trigger 的原始输出（一行 JSON），主进程负责解析；
    # 不打印 run() 包装 dict，否则 reply 会嵌套一层导致判定取不到字段。
    p = subprocess.run([sys.executable, TRIGGER], capture_output=True, text=True, timeout=15)
    line = p.stdout.strip().splitlines()
    if line:
        print(line[-1])
    else:
        print(json.dumps({"parse_error": p.stderr.strip()[-200:]}))


def spawn_user(user):
    """主进程视角：跑降权子进程并把其单行 JSON 解成 reply 字段。"""
    out = run([sys.executable, os.path.abspath(__file__), "--as-user", user], timeout=30)
    try:
        out["reply"] = json.loads(out["out"].strip().splitlines()[-1])
    except Exception:
        out["reply"] = {"parse_error": out["out"][-200:]}
    return out


def main():
    args = sys.argv[1:]
    if "--as-user" in args:
        child(args[args.index("--as-user") + 1])
        return

    facts = {"provenance": "QR_DAEMON_VERIFY_READONLY"}
    facts["is_active"] = run(["systemctl", "is-active", "md-wifi-qr.service"])
    pid = run(["systemctl", "show", "md-wifi-qr.service", "-p", "MainPID", "--value"])
    facts["main_pid"] = pid
    if pid.get("out", "").isdigit():
        try:
            status = open("/proc/%s/status" % pid["out"], encoding="utf-8").read()
            facts["proc_groups"] = next((ln for ln in status.splitlines() if ln.startswith("Groups:")), "")
        except Exception as e:
            facts["proc_groups_error"] = str(e)[:120]
    facts["socket"] = run(["stat", "-c", "%n %a %U:%G", "/run/wifi-qr/scan.sock"])
    facts["trigger_as_btd"] = spawn_user("btd")
    facts["negative_control"] = spawn_user("nobody")
    facts["journal"] = run(["journalctl", "-u", "md-wifi-qr.service", "-n", "15", "--no-pager"])

    btd_reply = facts["trigger_as_btd"].get("reply") or {}
    neg_reply = facts["negative_control"].get("reply") or {}
    ok = (facts["is_active"].get("out") == "active"
          and " 600 " in facts["socket"].get("out", "")
          and btd_reply.get("accepted") is True
          and btd_reply.get("action") == "rejected"  # 已连接 ⇒ 状态机拒，门控生效
          and neg_reply.get("parse_error") is not None
          and "Traceback" not in facts["journal"].get("out", ""))
    facts["verdict"] = "QR_DAEMON_VERIFY_PASS" if ok else "QR_DAEMON_VERIFY_FAIL"
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
