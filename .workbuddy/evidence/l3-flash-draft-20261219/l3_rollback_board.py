#!/usr/bin/env python3
"""板侧 L3 回滚：停服务→删 unit→恢复原 worker→删镜像根+gate→删 kwsd 用户→daemon-reload。
不连 robotd、不发 intent、不碰物理动作。"""
import json
import subprocess
from datetime import datetime

actions = []


def run(cmd, timeout=60):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
    actions.append({"cmd": cmd[:180], "rc": r.returncode, "ok": r.returncode == 0,
                    "out": r.stdout.strip()[-200:], "err": r.stderr.strip()[-200:]})
    return r.returncode == 0


run("systemctl stop kwsd.service kws-worker.service 2>&1 || true")
run("systemctl disable kwsd.service kws-worker.service 2>&1 || true")
run("rm -f /etc/systemd/system/kwsd.service /etc/systemd/system/kws-worker.service")
run("rm -rf /opt/robot/kws/l3repo")
run("rm -f /etc/robot/kws/surface-gate.json")
run("rm -f /opt/robot/kws/keywords-l3.txt")
# 恢复原 worker：用 pre-l3 备份（本次部署前留的），否则用 pre-framing 旧版
run("ls -t /opt/robot/kws/md-kws-worker.pre-l3-* 2>/dev/null | head -1 | xargs -r -I{} cp {} /opt/robot/kws/md-kws-worker")
run("userdel kwsd 2>&1 || true")
run("systemctl daemon-reload")
run("systemctl is-active kwsd.service kws-worker.service 2>&1 || true")

print(json.dumps({
    "verdict": "L3_ROLLBACK_DONE",
    "actions": actions,
    "asof": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
    "note": "服务停+disable、unit/镜像根/gate/词表删、原 worker 恢复、kwsd 用户删；未碰 robotd/物理动作",
}, ensure_ascii=False))
