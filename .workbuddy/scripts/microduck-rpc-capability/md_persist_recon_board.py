#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读侦察：为扫码依赖固定化选持久路径。

查：当前用户/组、候选目录 owner/mode、现有 /tmp 依赖完整性、磁盘、python 版本。
不写任何东西。输出一行 JSON。
"""
from __future__ import annotations

import json
import os
import pwd
import grp
import shutil
import stat
import sys


def dir_info(path):
    try:
        st = os.stat(path)
        return {"exists": True, "mode": oct(stat.S_IMODE(st.st_mode)),
                "uid": st.st_uid, "gid": st.st_gid,
                "owner": pwd.getpwuid(st.st_uid).pw_name,
                "group": grp.getgrgid(st.st_gid).gr_name,
                "is_dir": stat.S_ISDIR(st.st_mode)}
    except Exception as e:
        return {"exists": False, "error": "%s: %s" % (type(e).__name__, str(e)[:80])}


def tree_size(path):
    total = 0
    count = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += os.path.getsize(os.path.join(root, fn))
                count += 1
            except OSError:
                pass
    return {"files": count, "bytes": total}


def main():
    facts = {"provenance": "PERSIST_PATH_RECON_READONLY"}
    me = pwd.getpwuid(os.getuid())
    facts["user"] = {"name": me.pw_name, "uid": me.pw_uid, "gid": me.pw_gid,
                     "groups": [grp.getgrgid(g).gr_name for g in os.getgroups()]}
    facts["python"] = {"version": sys.version.split()[0], "exe": sys.executable}

    # 候选持久路径（非 /tmp）
    for p in ("/opt/robot", "/opt/robot/wifi-qr", "/home/radxa",
              "/home/radxa/.local", "/etc/robot", "/var/lib"):
        facts.setdefault("candidates", {})[p] = dir_info(p)

    # 现有依赖（/tmp，重启会丢）
    for p in ("/tmp/md-qr/libs", "/tmp/md-deps/libs"):
        facts.setdefault("tmp_deps", {})[p] = dir_info(p)
    if dir_info("/tmp/md-qr/libs")["exists"]:
        facts["tmp_deps_size"] = tree_size("/tmp/md-qr/libs")
        # 验证三个关键包真在
        sys.path.insert(0, "/tmp/md-qr/libs")
        imp = {}
        for m in ("numpy", "PIL", "zxingcpp"):
            try:
                mod = __import__(m)
                imp[m] = {"ok": True, "version": getattr(mod, "__version__", "?")}
            except Exception as e:
                imp[m] = {"ok": False, "error": type(e).__name__}
        facts["tmp_deps_import"] = imp

    # 磁盘空闲
    try:
        usage = shutil.disk_usage("/")
        facts["disk"] = {"free_gb": round(usage.free / 1e9, 1), "total_gb": round(usage.total / 1e9, 1)}
    except Exception as e:
        facts["disk"] = {"error": str(e)[:80]}

    # robot 组 gid
    try:
        facts["robot_gid"] = grp.getgrnam("robot").gr_gid
    except KeyError:
        facts["robot_gid"] = None

    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
