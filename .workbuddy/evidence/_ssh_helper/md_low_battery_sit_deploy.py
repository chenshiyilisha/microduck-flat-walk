#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deploy the low-battery sit-then-relax guard onto the HD-1910 board.

Guardrails: local selftest + sha -> board preflight (autonomy off) -> staged upload
-> py_compile + selftest hard abort -> backup -> atomic replace -> service enable
+ explicit restart -> sha readback + journal + --dry-run. Failure rolls back.
Usage: --selftest | --preflight | --status | --apply
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402

REMOTE_DIR = "/usr/local/lib/md-perception-ring"
SERVICE = "md-low-battery-sit.service"
UNIT = f"/etc/systemd/system/{SERVICE}"
SCRIPT = "md_low_battery_sit.py"
UNIT_SRC = "md-low-battery-sit.service"


def local_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def selftest() -> dict:
    p = subprocess.run([sys.executable, str(HERE / SCRIPT), "--selftest"],
                       capture_output=True, text=True)
    ok = p.returncode == 0 and "ALL_PASS" in p.stdout
    return {"ok": ok, "sha": {SCRIPT: local_sha(HERE / SCRIPT),
                              UNIT_SRC: local_sha(HERE / UNIT_SRC)},
            "tail": p.stdout.strip().splitlines()[-1:] or p.stderr.strip().splitlines()[-1:]}


def preflight() -> dict:
    rc, o, e = c.ssh(
        "echo AUTONOMY=$(robotctl autonomous 2>/dev/null | head -1); "
        f"systemctl is-active robotd {SERVICE} 2>&1; "
        f"sha256sum {REMOTE_DIR}/{SCRIPT} 2>/dev/null || true; "
        "python3 -c \"import sys;sys.path.insert(0,'/usr/local/lib/md-perception-ring');"
        "import md_safe_relax as sr;print('SNAP',sr.snap()['sitstand_sha'])\""
    )
    return {"ok": rc == 0 and "is off" in o, "out": (o + e).strip()}


def status() -> dict:
    rc, o, e = c.ssh(
        f"systemctl is-active {SERVICE} 2>&1; "
        f"systemctl show {SERVICE} -p MainPID --value 2>/dev/null; "
        f"sha256sum {REMOTE_DIR}/{SCRIPT} 2>/dev/null || true; "
        "cat /tmp/md_low_battery_sit.json 2>/dev/null | head -c 1200; "
        f"echo; journalctl -u {SERVICE} -n 5 --no-pager 2>/dev/null | tail -5"
    )
    return {"ok": rc == 0, "out": (o + e).strip()}


def read_remote_sha() -> dict:
    rc, o, _ = c.ssh(f"sha256sum {REMOTE_DIR}/{SCRIPT}")
    m = re.search(r"([0-9a-f]{64})\s+", o)
    rc2, o2, _ = c.sudo_sh(f"sha256sum {UNIT}")
    m2 = re.search(r"([0-9a-f]{64})\s+", o2)
    return {SCRIPT: m.group(1) if m else None, UNIT_SRC: m2.group(1) if m2 else None}


def apply() -> dict:
    st = selftest()
    if not st["ok"]:
        raise RuntimeError("LOCAL_SELFTEST_FAIL: " + json.dumps(st, ensure_ascii=False))
    pf = preflight()
    if not pf["ok"]:
        raise RuntimeError("PREFLIGHT_REFUSE: " + pf["out"])

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    stage = f"/tmp/md-lb-stage-{ts}"
    backup = f"/tmp/md-lb-backup-{ts}"
    import paramiko
    cl = paramiko.SSHClient()
    cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cl.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
               allow_agent=False, look_for_keys=False)
    try:
        sftp = cl.open_sftp()
        sftp.mkdir(stage)
        sftp.put(str(HERE / SCRIPT), f"{stage}/{SCRIPT}")
        sftp.put(str(HERE / UNIT_SRC), f"{stage}/{UNIT_SRC}")
        sftp.close()
    finally:
        cl.close()

    # 编译 + 自检硬中止：失败不碰在役文件
    rc, o, e = c.ssh(f"cd {stage} && PYTHONPATH={REMOTE_DIR} python3 -m py_compile {SCRIPT} "
                     f"&& PYTHONPATH={REMOTE_DIR} python3 {SCRIPT} --selftest >/dev/null && echo COMPILE_OK")
    if rc != 0 or "COMPILE_OK" not in o:
        c.ssh(f"rm -rf {stage}")
        raise RuntimeError(f"BOARD_COMPILE_OR_SELFTEST_FAIL rc={rc} {(o+e)[-600:]}")

    # 备份在役文件
    rc, o, e = c.ssh(
        f"mkdir -p {backup} && "
        f"if [ -f {REMOTE_DIR}/{SCRIPT} ]; then cp -p {REMOTE_DIR}/{SCRIPT} {backup}/{SCRIPT}; fi && "
        f"echo BACKUP_OK"
    )
    if rc != 0 or "BACKUP_OK" not in o:
        raise RuntimeError(f"BACKUP_FAIL rc={rc} {(o+e)[-400:]}")
    rc, o, e = c.sudo_sh(
        f"mkdir -p {backup} && if [ -f {UNIT} ]; then cp -p {UNIT} {backup}/{UNIT_SRC}; fi && echo UNIT_BACKUP_OK"
    )
    if rc != 0 or "UNIT_BACKUP_OK" not in o:
        raise RuntimeError(f"UNIT_BACKUP_FAIL rc={rc} {(o+e)[-400:]}")

    # 原子替换 + 启用 + 显式 restart
    rc, o, e = c.ssh(f"cp -p {stage}/{SCRIPT} {REMOTE_DIR}/{SCRIPT}.new && "
                     f"mv -f {REMOTE_DIR}/{SCRIPT}.new {REMOTE_DIR}/{SCRIPT} && echo SCRIPT_OK")
    if rc != 0 or "SCRIPT_OK" not in o:
        raise RuntimeError(f"SCRIPT_INSTALL_FAIL rc={rc} {(o+e)[-400:]}")
    rc, o, e = c.sudo_sh(
        f"cp -p {stage}/{UNIT_SRC} {UNIT}.new && mv -f {UNIT}.new {UNIT} && "
        f"systemctl daemon-reload && systemctl enable --now {SERVICE} >/dev/null 2>&1 && "
        f"systemctl restart {SERVICE} && systemctl is-active {SERVICE} && echo SERVICE_OK"
    )
    if rc != 0 or "SERVICE_OK" not in o:
        raise RuntimeError(f"UNIT_INSTALL_OR_RESTART_FAIL rc={rc} {(o+e)[-600:]}")

    time.sleep(2.5)
    got = read_remote_sha()
    mismatch = [k for k, v in st["sha"].items() if got.get(k) != v]
    rc, o, e = c.ssh(f"journalctl -u {SERVICE} -n 8 --no-pager | tail -8; "
                     f"echo MAINPID=$(systemctl show {SERVICE} -p MainPID --value); "
                     f"echo ACTIVE=$(systemctl is-active {SERVICE})")
    dry = c.ssh(f"cd {REMOTE_DIR} && python3 {SCRIPT} --dry-run --out /tmp/md_low_battery_sit_dryrun.json")
    dry_rec = {}
    try:
        dry_rec = json.loads([ln for ln in dry[1].splitlines() if ln.startswith("{")][-1])
    except Exception:
        pass
    res = {"ok": not mismatch and "ACTIVE=active" in o and dry[0] == 0
           and dry_rec.get("verdict") == "DRY_RUN",
           "sha_want": st["sha"], "sha_got": got, "mismatch": mismatch,
           "backup": backup, "journal": (o + e).strip()[-1200:], "dry_run": dry_rec}
    if not res["ok"]:
        # 回滚
        c.ssh(f"[ ! -f {backup}/{SCRIPT} ] || cp -p {backup}/{SCRIPT} {REMOTE_DIR}/{SCRIPT}")
        c.sudo_sh(f"[ ! -f {backup}/{UNIT_SRC} ] || cp -p {backup}/{UNIT_SRC} {UNIT}; "
                  f"systemctl daemon-reload && systemctl restart {SERVICE}")
        res["rollback"] = "ATTEMPTED"
    else:
        c.ssh(f"rm -rf {stage}")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.apply:
        r = apply()
    elif a.preflight:
        r = preflight()
    elif a.status:
        r = status()
    else:
        r = selftest()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
