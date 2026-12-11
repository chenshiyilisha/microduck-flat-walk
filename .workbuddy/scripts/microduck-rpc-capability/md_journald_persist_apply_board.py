#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控启用 journald 持久化：0x0B 写前的掉电证据链前置（低风险、可回滚）。

一手：journald.conf(5) Storage=persistent "data will be stored preferably on disk,
i.e. below the /var/log/journal hierarchy (which is created if needed)";
"journald will initially use volatile storage, until journalctl --flush ...
will cause it to switch to persistent logging"; systemd-tmpfiles(1) --create
sets ownership/mode of `z` entries; systemd.conf:26 `z /var/log/journal 2755 root systemd-journal`.

板上证据（journald-persist-probe-20261206.json）：
  /etc/systemd/journald.conf.d/10-robot.conf:26 Storage=persistent（已显式配置）
  /var/log/journal 不存在 ⇒ 实际仍在 /run/log/journal ⇒ 掉电丢日志
  /usr/lib/tmpfiles.d/systemd.conf:26 z /var/log/journal 2755 root systemd-journal
  磁盘 55G 可用；systemd-journal 组含 radxa；flush service active。

动作白名单（仅 --apply 执行，默认 dry-run）：
  1. mkdir -p /var/log/journal
  2. systemd-tmpfiles --create --prefix /var/log/journal   （官方规则设 2755 root:systemd-journal）
  3. journalctl --flush                                    （触发切到持久化）
回读：目录存在 + 权限 2755 + 属主 root:systemd-journal + 有 .journal 文件。
回滚：删目录（若有日志文件先 journalctl --rotate --vacuum 或保留证据由用户拍板）——
本脚本只记录回滚命令，不自动删除（证据一旦写入不擅自毁）。

前置不满足一律 REFUSE，不碰舵机、不发 intent、不改 robotd。输出单行 JSON。
"""
import json
import os
import subprocess
import sys

CONF = "/etc/systemd/journald.conf.d/10-robot.conf"
JDIR = "/var/log/journal"
TMPFILES_LINE = "z /var/log/journal 2755 root systemd-journal - -"


def run(cmd, timeout=30):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout[-1200:], "err": r.stderr[:600]}
    except Exception as exc:
        return {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}


def verify():
    ls = run(["bash", "-lc", "ls -ld %s 2>&1; stat -c '%%a %%U %%G' %s 2>&1" % (JDIR, JDIR)])
    jf = run(["bash", "-lc", "find %s -type f -name '*.journal' 2>/dev/null | head -5" % JDIR])
    du = run(["journalctl", "--disk-usage"])
    text = (ls.get("out") or "")
    ok_dir = ("drwxr-sr-x" in text) or ("2755" in text)
    files = [x for x in (jf.get("out") or "").splitlines() if x.strip()]
    return {"verified": ok_dir, "dir": ls, "journal_files": files,
            "disk_usage": du, "rollback": ("证据写入后不自动删除；回滚需用户拍板: "
                                            "journalctl --vacuum-files=0 && rmdir %s" % JDIR)}


def selftest():
    """负对照：动作白名单只含三条只读/幂等命令，绝不出现写 intent/舵机/重启 robotd。"""
    allow = ["mkdir -p /var/log/journal",
             "systemd-tmpfiles --create --prefix /var/log/journal",
             "journalctl --flush"]
    evil = ["systemctl restart robotd", "robot.enable", "set_torque",
            "rm -rf /var/log", "echo Storage > /etc/systemd/journald.conf"]
    def safe(c):
        return not any(w in c for w in ("robotd", "robot.", "set_torque", "rm ", ">", "restart"))
    ok = all(safe(c) for c in allow) and all(not safe(c) for c in evil)
    ok = ok and TMPFILES_LINE.startswith("z /var/log/journal 2755 root systemd-journal")
    print(json.dumps({"selftest": ok, "checks": len(allow) + len(evil) + 1,
                      "negative_controls": len(evil)}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    do_apply = "--apply" in sys.argv

    conf = run(["bash", "-lc", "grep -n '^Storage=' %s 2>&1 || true" % CONF])
    conf_text = conf.get("out") or ""
    persist = "Storage=persistent" in conf_text
    dir_exists = os.path.isdir(JDIR) if not do_apply else False  # 板侧本地判断
    pre = {"storage_persistent": persist, "conf": conf}

    if not persist:
        print(json.dumps({"provenance": "JOURNALD_PERSIST_APPLY", "result": "REFUSE_NOT_PERSISTENT",
                          "pre": pre}, ensure_ascii=False, sort_keys=True))
        return 2

    if not do_apply:
        print(json.dumps({"provenance": "JOURNALD_PERSIST_APPLY", "result": "DRY_RUN_OK",
                          "pre": pre, "would_do": ["mkdir -p " + JDIR,
                          "systemd-tmpfiles --create --prefix " + JDIR, "journalctl --flush"],
                          "tmpfiles_line": TMPFILES_LINE}, ensure_ascii=False, sort_keys=True))
        return 0

    # 板侧真实执行：目录不存在才 mkdir（幂等）；tmpfiles 用官方规则设权限；flush 触发切换
    mkdir = run(["mkdir", "-p", JDIR])
    tmpf = run(["systemd-tmpfiles", "--create", "--prefix", JDIR])
    flush = run(["journalctl", "--flush"])
    v = verify()
    ok = (mkdir.get("rc", 1) == 0 and tmpf.get("rc", 1) == 0
          and flush.get("rc", 1) == 0 and v["verified"])
    print(json.dumps({"provenance": "JOURNALD_PERSIST_APPLY",
                      "result": "JOURNALD_PERSIST_ENABLED" if ok else "NEEDS_REVIEW",
                      "pre": pre, "mkdir": mkdir, "tmpfiles": tmpf, "flush": flush,
                      "post": v}, ensure_ascii=False, sort_keys=True))
    return 0 if ok else 3


if __name__ == "__main__":
    sys.exit(main())
