#!/usr/bin/env python3
"""板侧只读验证：降到 btd / nobody 用户后真连 media.sock/configd.sock。

由 runner 以 sudo 启动。主进程（root）subprocess 调自己两次（--as-user btd / nobody），
子进程内部 os.setgroups/setgid/setuid 降权后连 socket，输出一行 JSON。
主进程汇总成一行 JSON 给 runner 解析（runner 只认第一个 { 起的整行）。

正对照：btd（在 robot 组）应 CONNECT_OK。
负对照：nobody（不在 robot 组）应 PermissionError。
两者同时满足才算验证通过。
"""
import grp
import json
import os
import pwd
import socket
import subprocess
import sys

PATHS = {"media": "/run/mediad/media.sock", "config": "/run/configd.sock"}


def try_connect(path):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(path)
        s.close()
        return "CONNECT_OK"
    except Exception as e:
        return "%s:%s" % (type(e).__name__, str(e)[:80])


def drop_to(user):
    u = pwd.getpwnam(user)
    groups = [u.pw_gid]
    if user == "btd":
        groups.append(grp.getgrnam("robot").gr_gid)
    os.setgroups(groups)
    os.setgid(u.pw_gid)
    os.setuid(u.pw_uid)


def child_run(user):
    drop_to(user)
    return {k: try_connect(v) for k, v in PATHS.items()}


def main():
    args = sys.argv[1:]
    if "--as-user" in args:  # 子进程模式：降权 + 连 socket + 一行 JSON
        user = args[args.index("--as-user") + 1]
        print(json.dumps(child_run(user), sort_keys=True))
        return

    # 主进程：sudo 启动，调自己两次拿结果
    me = os.path.abspath(__file__)
    out = {"provenance": "BTD_SOCKET_VERIFY_READONLY"}
    for label, user in (("btd_connect", "btd"), ("negative_control", "nobody")):
        p = subprocess.run([sys.executable, me, "--as-user", user],
                           capture_output=True, text=True, timeout=20)
        try:
            out[label] = json.loads(p.stdout.strip().splitlines()[-1])
        except Exception:
            out[label] = {"parse_error": p.stdout[-200:], "stderr": p.stderr[-200:]}
    out["btd_in_robot_group"] = "robot" in subprocess.run(
        ["id", "-nG", "btd"], capture_output=True, text=True).stdout.split()
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
