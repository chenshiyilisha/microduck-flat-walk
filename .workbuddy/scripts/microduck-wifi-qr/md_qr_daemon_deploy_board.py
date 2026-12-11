#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧部署：扫码常驻守护（可回滚）。

- 从 /tmp/microduck-wifi-qr/ 复制 daemon.py + trigger.py 到 /opt/robot/wifi-qr/
- 备份同名旧文件（.bak-YYYYmmdd-HHMMSS）
- 安装 systemd unit（备份旧 unit）
- daemon-reload + enable --now，采 active/PID/socket 事实
- 回滚：systemctl disable --now md-wifi-qr && rm unit && daemon-reload；脚本从 .bak 恢复

由 runner --push-dir 上传到 /tmp/microduck-wifi-qr/ 后以 sudo 执行；输出一行 JSON。
"""
from __future__ import annotations

import datetime
import grp
import json
import os
import pwd
import shutil
import subprocess
import time

SRC = "/tmp/microduck-wifi-qr"
DST = "/opt/robot/wifi-qr"
UNIT = "/etc/systemd/system/md-wifi-qr.service"

UNIT_TEXT = """[Unit]
Description=MicroDuck WiFi QR provisioning daemon (explicit trigger only)
After=network.target configd.service mediad.service

[Service]
Type=simple
User=btd
Group=btd
SupplementaryGroups=robot
RuntimeDirectory=wifi-qr
RuntimeDirectoryMode=0700
Environment=PYTHONPATH=/opt/robot/wifi-qr/libs
WorkingDirectory=/opt/robot/wifi-qr
ExecStart=/usr/bin/python3 /opt/robot/wifi-qr/md_wifi_qr_daemon.py
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
"""


def run(argv, timeout=30):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1200], "err": p.stderr.strip()[:400]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:150])}


def main():
    facts = {"provenance": "QR_DAEMON_DEPLOY"}
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    facts["backup_suffix"] = ".bak-" + stamp

    copied = {}
    for name in ("md_wifi_qr_daemon.py", "md_wifi_qr_trigger.py"):
        src, dst = os.path.join(SRC, name), os.path.join(DST, name)
        try:
            if not os.path.isfile(src):
                copied[name] = {"status": "MISSING_SOURCE", "src": src}
                continue
            if os.path.exists(dst):
                shutil.copy2(dst, dst + facts["backup_suffix"])
            shutil.copy2(src, dst)
            os.chown(dst, pwd.getpwnam("btd").pw_uid, grp.getgrnam("robot").gr_gid)  # btd:robot
            os.chmod(dst, 0o750)
            copied[name] = {"status": "OK", "dst": dst, "bytes": os.path.getsize(dst),
                            "mode": oct(os.stat(dst).st_mode & 0o777),
                            "uid": os.stat(dst).st_uid, "gid": os.stat(dst).st_gid}
        except Exception as e:
            copied[name] = {"status": "ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}
    facts["copied"] = copied

    if os.path.exists(UNIT):
        shutil.copy2(UNIT, UNIT + facts["backup_suffix"])
    with open(UNIT, "w", encoding="utf-8") as f:
        f.write(UNIT_TEXT)
    os.chmod(UNIT, 0o644)
    facts["unit_installed"] = os.path.isfile(UNIT)

    facts["daemon_reload"] = run(["systemctl", "daemon-reload"])
    facts["enable"] = run(["systemctl", "enable", "md-wifi-qr.service"])
    facts["restart"] = run(["systemctl", "restart", "md-wifi-qr.service"])
    time.sleep(2)
    facts["is_active"] = run(["systemctl", "is-active", "md-wifi-qr.service"])
    facts["main_pid"] = run(["systemctl", "show", "md-wifi-qr.service", "-p", "MainPID", "--value"])
    pid = facts["main_pid"].get("out", "").strip()
    if pid.isdigit() and int(pid) > 0:
        try:
            status = open("/proc/%s/status" % pid, encoding="utf-8").read()
            facts["proc_groups"] = next((ln for ln in status.splitlines() if ln.startswith("Groups:")), "")
        except Exception as e:
            facts["proc_groups_error"] = str(e)[:120]
    facts["socket"] = run(["stat", "-c", "%n %a %U:%G", "/run/wifi-qr/scan.sock"])
    facts["rollback"] = ("systemctl disable --now md-wifi-qr.service; rm " + UNIT +
                         "; systemctl daemon-reload; restore .bak files if needed")
    ok = (all(v.get("status") == "OK" for v in copied.values())
          and facts["is_active"].get("out") == "active"
          and " 600 " in facts["socket"].get("out", ""))  # stat %a 输出 600 而非 0600
    facts["verdict"] = "QR_DAEMON_DEPLOY_OK" if ok else "QR_DAEMON_DEPLOY_FAIL"
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
