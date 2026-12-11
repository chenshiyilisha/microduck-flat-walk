#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：btd 运行时组态 + 目标用户 btd 下的扫码链条。

背景（为什么要这一轮）：
  B2 结论停在「btd 已在 robot 组，进程级需重启但未验证」；
  B3 的扫码链条真机验证全是 root/radxa 身份，从未在目标用户 btd 下跑过。
  本脚本一次只读闭环两件事：
  1. 采 btd.service 主进程 /proc/<pid>/status 的 Groups，看运行进程是否真拿到 robot gid；
  2. 用系统真实的补充组（initgroups，不手工塞 robot）降权到 btd，
     从固定路径 /opt/robot/wifi-qr 跑 import + net.status + media.frame + 假 socket 负对照；
  3. 负对照：降权到 nobody 必须跑不通，否则本轮证据无效。

由 md_board_runner.py 以 sudo 启动；主进程（root）subprocess 调自己两次。
子进程各自降权并只输出一行 JSON，主进程汇总成一行 JSON 给 runner 解析。

全程只读：不写组、不重启服务、不写寄存器、不调 net.connect。
"""
from __future__ import annotations

import grp
import json
import os
import pwd
import subprocess
import sys

BASE = "/opt/robot/wifi-qr"
LIBS = BASE + "/libs"


def _run(argv, timeout=10):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:400], "err": p.stderr.strip()[:200]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:150])}


def service_facts():
    """只读采 btd.service 主进程 PID/用户/Groups + /etc/group 成员关系。"""
    out = {}
    try:
        out["robot_gid"] = grp.getgrnam("robot").gr_gid
        out["robot_members"] = grp.getgrnam("robot").gr_mem
    except KeyError:
        out["robot_gid"] = None
        out["robot_members"] = []
    out["id_btd"] = _run(["id", "btd"])
    out["id_nG_btd"] = _run(["id", "-nG", "btd"])

    show = _run(["systemctl", "show", "btd.service", "-p", "MainPID", "--value"])
    out["main_pid_query"] = show
    pid_s = show.get("out", "").splitlines()[-1].strip() if show.get("out") else ""
    pid = int(pid_s) if pid_s.isdigit() and int(pid_s) > 0 else None
    out["main_pid"] = pid
    if pid:
        try:
            status = open("/proc/%d/status" % pid, encoding="utf-8").read()
            groups_line = next((ln for ln in status.splitlines() if ln.startswith("Groups:")), "")
            out["proc_groups"] = [int(x) for x in groups_line.split(":", 1)[1].split()]
            out["proc_name"] = next((ln.split(":", 1)[1].strip() for ln in status.splitlines()
                                     if ln.startswith("Name:")), "")
        except Exception as e:
            out["proc_groups_error"] = "%s: %s" % (type(e).__name__, str(e)[:150])
    cat = _run(["systemctl", "cat", "btd.service"], timeout=10)
    out["service_user_lines"] = [ln.strip() for ln in cat.get("out", "").splitlines()
                                 if ln.strip().startswith(("User=", "Group="))]
    gid = out["robot_gid"]
    groups = out.get("proc_groups")
    out["process_has_robot_group"] = bool(gid and groups and gid in groups)
    return out


def child_run(user):
    """降权到真实系统用户（含其系统补充组），从固定路径跑扫码链条。"""
    u = pwd.getpwnam(user)
    out = {"user": user, "uid_target": u.pw_uid}
    os.initgroups(user, u.pw_gid)  # 关键点：用 /etc/group 的真实补充组，不手工塞 robot
    os.setgid(u.pw_gid)
    os.setuid(u.pw_uid)
    out["uid_actual"] = os.getuid()
    out["groups_actual"] = os.getgroups()
    try:
        out["robot_gid_actual"] = grp.getgrnam("robot").gr_gid
    except KeyError:
        out["robot_gid_actual"] = None
    out["robot_group_present"] = bool(out["robot_gid_actual"] and
                                      out["robot_gid_actual"] in out["groups_actual"])

    os.environ["PYTHONPATH"] = LIBS
    # 只剔除 /tmp 与旧部署路径，保留 Python 标准库路径（整表替换会让 numpy 连标准库都找不到）
    sys.path[:] = [p for p in sys.path if "wifi-qr" not in p and not p.startswith("/tmp")]
    sys.path.insert(0, LIBS)
    sys.path.insert(0, BASE)
    out["sys_path"] = list(sys.path)

    mods = {}
    try:
        import numpy, PIL, zxingcpp
        import md_wifi_qr_parse as par
        import md_wifi_qr_decode as dec
        import md_wifi_qr_ipc as ipc
        import md_wifi_qr_state as state
        import md_wifi_qr_run as run
        for name, mod in (("numpy", numpy), ("PIL", PIL), ("zxingcpp", zxingcpp),
                          ("parse", par), ("decode", dec), ("ipc", ipc),
                          ("state", state), ("run", run)):
            f = getattr(mod, "__file__", "?")
            mods[name] = {"ok": True, "from_base": str(f).startswith(BASE), "file": str(f)[:120]}
    except Exception as e:
        mods["_error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    out["imports"] = mods
    out["all_from_base"] = ("_error" not in mods) and all(
        v.get("ok") and v.get("from_base") for v in mods.values())
    if "_error" in mods:
        return out

    try:
        st = ipc.net_status(timeout=5)
        out["net_status"] = {"status": "OK", "state": st.get("state"), "ip4": st.get("ip4")}
    except Exception as e:
        out["net_status"] = {"status": "ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}

    try:
        ipc.net_status(path="/tmp/btd-runtime-no-such-xyz.sock", timeout=2)
        out["negative_control"] = {"status": "INVALID_PASS"}
    except Exception as e:
        out["negative_control"] = {"status": "REJECTED", "error": type(e).__name__}

    try:
        fr = ipc.fetch_frame(timeout=5)
        out["media_frame"] = {"status": "OK", "width": fr.width, "height": fr.height,
                              "bytes": len(fr.data), "rotate": fr.rotate,
                              "header_ok": len(fr.data) == fr.width * fr.height * 2}
    except Exception as e:
        out["media_frame"] = {"status": "ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}
    return out


def main():
    args = sys.argv[1:]
    if "--as-user" in args:  # 子进程：降权 + 链条 + 一行 JSON
        user = args[args.index("--as-user") + 1]
        print(json.dumps(child_run(user), ensure_ascii=False, sort_keys=True))
        return

    facts = {"provenance": "BTD_RUNTIME_READONLY"}
    facts.update(service_facts())
    me = os.path.abspath(__file__)
    for label, user in (("btd_chain", "btd"), ("nobody_chain", "nobody")):
        p = None
        try:
            p = subprocess.run([sys.executable, me, "--as-user", user],
                               capture_output=True, text=True, timeout=90)
            last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
            facts[label] = json.loads(last)
            facts[label]["subprocess_rc"] = p.returncode
        except Exception as e:
            facts[label] = {"parse_error": "%s: %s" % (type(e).__name__, str(e)[:150]),
                            "stdout": p.stdout[-200:] if p is not None else "",
                            "stderr": p.stderr[-200:] if p is not None else ""}
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
