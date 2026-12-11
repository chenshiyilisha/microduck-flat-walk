#!/usr/bin/env python3
"""板侧写操作（用户已授权）：把 btd 加入 robot 补充组，解锁扫码数据面。

一手依据（board-recon 实证 2026-12-04）：
- /run/mediad/media.sock 0660 group robot；/run/configd.sock 0660 group robot。
- configd 实跑 --allow-user btd（无 --allow-group），net.connect 写权限已由 uid=btd 提供。
- btd 主组 btd、补充组仅 btd ⇒ 读不到 robot 组的 socket。
- 正解 = usermod -aG robot btd（加补充组），不改 configd.service（upstream fork 文件）。

安全设计：
- 先抓改前基线（id btd / getent group robot / configd 参数）作回滚依据。
- 幂等：已在 robot 组则跳过 usermod。
- 改后用 setpriv --reuid=btd --regid=btd --init-groups 真连两个 socket 验证（不重启 btd 进程）。
- 输出一行 JSON，含 rollback 命令。口令由 runner stdin 注入，不进本脚本/argv/日志。
"""
import json
import subprocess

CMD = {"timeout": 20}


def run(cmd):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, **CMD)
        return {"rc": p.returncode, "out": (p.stdout or "").strip()[:800],
                "err": (p.stderr or "").strip()[:400]}
    except Exception as e:
        return {"rc": -999, "out": "", "err": "%s:%s" % (type(e).__name__, str(e)[:160])}


def main():
    facts = {"provenance": "BTD_GROUP_CHANGE_AUTHORIZED"}

    # ---- 改前基线（回滚依据）----
    facts["before"] = {
        "id_btd": run("id btd"),
        "group_robot": run("getent group robot"),
        "configd_cmdline": run("tr '\\0' ' ' < /proc/$(pidof configd)/cmdline"),
    }

    before_groups = facts["before"]["id_btd"]["out"]
    already = "robot" in before_groups and ("groups=" in before_groups)
    # 精确判断：id -nG btd 输出里是否有 robot
    names = run("id -nG btd")["out"].split()
    already = "robot" in names

    facts["already_member"] = already
    if already:
        facts["usermod"] = {"rc": 0, "out": "SKIPPED_ALREADY_MEMBER", "err": ""}
    else:
        facts["usermod"] = run("usermod -aG robot btd")

    # ---- 改后：id 显示 + setpriv 真连验证 ----
    facts["after"] = {
        "id_btd": run("id btd"),
        "id_nG_btd": run("id -nG btd"),
    }
    # setpriv 以 btd 主组 + 全部补充组（含新 robot）启动 python3 真连 socket
    probe = (
        "setpriv --reuid=btd --regid=btd --init-groups python3 -c '"
        "import socket;"
        "res={};"
        "for k,p in [(\"media\",\"/run/mediad/media.sock\"),(\"config\",\"/run/configd.sock\")]:"
        "  try: s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); s.settimeout(2); s.connect(p); s.close(); res[k]=\"CONNECT_OK\""
        "  except Exception as e: res[k]=type(e).__name__+\":\"+str(e)[:80];"
        "print(res)'"
    )
    facts["setpriv_connect"] = run(probe)

    # ---- 负对照：用一个不在 robot 组的用户真连 media.sock 必须 EACCES ----
    neg = (
        "setpriv --reuid=nobody --regid=nogroup --clear-groups python3 -c '"
        "import socket;"
        "s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); s.settimeout(2);"
        "s.connect(\"/run/mediad/media.sock\")' 2>&1 | tail -1"
    )
    facts["negative_control"] = run(neg)

    facts["rollback"] = (
        "usermod -G btd btd   # 恢复 btd 补充组仅 btd（主组不变）；"
        "改完如需进程级生效须重启 btd.service（本脚本未重启，避免影响 BLE）"
    )
    facts["note"] = (
        "用户 2026-12-04 20:31 授权改板；只加补充组，未改 configd.service/固件/寄存器；"
        "setpriv 验证的是组权限机制生效，btd 进程需重启才拿到新组（未重启）"
    )
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
