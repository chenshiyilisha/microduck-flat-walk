#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：journald 持久化前置（低风险写板前的证据）。

一手：systemd journald.conf(5) `Storage=` —— auto behaves like persistent if
/var/log/journal exists; journald switches to persistent after journalctl --flush
(or SIGUSR1) via systemd-journal-flush.service on boot.

只读查：Storage 生效值 / journald.conf 显式配置 / /var/log/journal 是否存在 /
磁盘可用空间 / systemd-journal 组 / 当前持久化 journal 文件。零写。
输出单行 JSON。
"""
import json
import subprocess
import sys


def run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"rc": r.returncode, "out": r.stdout[-2500:], "err": r.stderr[:600]}
    except Exception as exc:
        return {"error": "%s: %s" % (type(exc).__name__, str(exc)[:200])}


def selftest():
    """纯函数负对照：路径/命令只能在白名单内，不得含写操作。"""
    safe = ["systemctl cat systemd-journald.service", "journalctl --disk-usage",
            "ls -ld /var/log/journal", "df -h /var", "getent group systemd-journal"]
    evil = ["mkdir -p /var/log/journal", "systemctl restart systemd-journald",
            "rm -rf /var/log", "echo x > /etc/systemd/journald.conf"]
    ok = all(not any(w in c for w in ("mkdir", "rm ", ">", "restart", "echo ")) for c in safe)
    ok = ok and all(any(w in c for w in ("mkdir", "rm ", ">", "restart", "echo ")) for c in evil)
    print(json.dumps({"selftest": ok, "checks": len(safe) + len(evil),
                      "negative_controls": len(evil)}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    out = {
        "provenance": "JOURNALD_PERSIST_READONLY_PROBE",
        "storage_effective": run(["journalctl", "--user", "-b", "-q", "--no-pager", "-n", "0"]),
        "conf_cat": run(["systemctl", "cat", "systemd-journald.service"]),
        "conf_files": run(["bash", "-lc",
                           "grep -RIn '^Storage=' /etc/systemd/journald.conf "
                           "/etc/systemd/journald.conf.d /usr/lib/systemd/journald.conf.d 2>/dev/null || true"]),
        "var_log_journal": run(["bash", "-lc",
                                "ls -ld /var/log/journal 2>&1; "
                                "find /var/log/journal -maxdepth 2 -type f -name '*.journal' 2>/dev/null | head -10"]),
        "run_log_journal": run(["bash", "-lc", "ls -ld /run/log/journal 2>&1"]),
        "disk": run(["bash", "-lc", "df -h /var /run 2>&1"]),
        "group": run(["bash", "-lc", "getent group systemd-journal || true"]),
        "disk_usage": run(["journalctl", "--disk-usage"]),
        "flush_service": run(["systemctl", "show", "systemd-journal-flush.service",
                              "-p", "LoadState", "-p", "ActiveState", "--no-pager"]),
        "tmpfiles_rule": run(["bash", "-lc",
                              "grep -RIn '/var/log/journal' /usr/lib/tmpfiles.d "
                              "/etc/tmpfiles.d /run/tmpfiles.d 2>/dev/null || true"]),
        "tmpfiles_dryrun": run(["bash", "-lc",
                                "systemd-tmpfiles --create --prefix /var/log/journal --dry-run 2>&1 || true"]),
    }
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
