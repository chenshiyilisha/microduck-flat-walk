#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deploy the unified safety guard + its two consumer gates onto the HD-1910 board.

Replaces `md-low-battery-sit.service` with `md-safety-guard.service` so a single
process owns `robot.relax`, then upgrades the 15 Hz intent ring (CPU thermal
load shedding) and the bring-up script (soft-warning power-on gate).

Guardrails: local selftest + sha -> board preflight (autonomy off) -> staged
upload -> board py_compile + selftest hard abort -> backup -> atomic replace ->
stop old service + enable/new + explicit restart -> sha readback + journal +
--dry-run. Failure rolls back every file and the old service.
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
OLD_SERVICE = "md-low-battery-sit.service"
OLD_UNIT = f"/etc/systemd/system/{OLD_SERVICE}"
SERVICE = "md-safety-guard.service"
UNIT = f"/etc/systemd/system/{SERVICE}"
INTENT_SERVICE = "md-perception-intent.service"
SCRIPTS = ("md_safety_guard.py", "md_realtime_intent_consumer.py", "md_auto_bringup.py")
UNIT_SRC = "md-safety-guard.service"
ALL_FILES = (*SCRIPTS, UNIT_SRC)


def local_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def selftest() -> dict:
    out = {}
    for s in SCRIPTS:
        p = subprocess.run([sys.executable, str(HERE / s), "--selftest"],
                           capture_output=True, text=True)
        out[s] = {"ok": p.returncode == 0 and ("ALL_PASS" in p.stdout),
                  "tail": (p.stdout.strip().splitlines() or p.stderr.strip().splitlines() or [""])[-1]}
    return {"ok": all(v["ok"] for v in out.values()), "tests": out,
            "sha": {f: local_sha(HERE / f) for f in ALL_FILES}}


def preflight() -> dict:
    rc, o, e = c.ssh(
        "echo AUTONOMY=$(robotctl autonomous 2>/dev/null | head -1); "
        f"systemctl is-active robotd {OLD_SERVICE} {INTENT_SERVICE} 2>&1; "
        "cat /tmp/md_safety_guard.json 2>/dev/null | head -c 300; echo"
    )
    return {"ok": rc == 0 and "is off" in o, "out": (o + e).strip()}


def status() -> dict:
    rc, o, e = c.ssh(
        f"echo NEW=$(systemctl is-active {SERVICE} 2>&1); "
        f"echo NEW_PID=$(systemctl show {SERVICE} -p MainPID --value 2>/dev/null); "
        f"echo OLD=$(systemctl is-active {OLD_SERVICE} 2>&1); "
        f"echo INTENT=$(systemctl is-active {INTENT_SERVICE} 2>&1); "
        "sha256sum " + " ".join(f"{REMOTE_DIR}/{s}" for s in SCRIPTS) + " 2>/dev/null; "
        "cat /tmp/md_safety_guard.json 2>/dev/null | head -c 1200; echo; "
        f"journalctl -u {SERVICE} -n 6 --no-pager 2>/dev/null | tail -6"
    )
    return {"ok": rc == 0, "out": (o + e).strip()}


def read_remote_sha() -> dict:
    got = {}
    rc, o, _ = c.ssh("sha256sum " + " ".join(f"{REMOTE_DIR}/{s}" for s in SCRIPTS))
    for line in o.splitlines():
        m = re.search(r"([0-9a-f]{64})\s+(\S+)", line)
        if m:
            got[Path(m.group(2)).name] = m.group(1)
    rc2, o2, _ = c.sudo_sh(f"sha256sum {UNIT}")
    m2 = re.search(r"([0-9a-f]{64})\s+", o2)
    got[UNIT_SRC] = m2.group(1) if m2 else None
    return got


def apply() -> dict:
    st = selftest()
    if not st["ok"]:
        raise RuntimeError("LOCAL_SELFTEST_FAIL: " + json.dumps(st, ensure_ascii=False))
    pf = preflight()
    if not pf["ok"]:
        raise RuntimeError("PREFLIGHT_REFUSE: " + pf["out"])

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    stage = f"/tmp/md-safety-stage-{ts}"
    backup = f"/tmp/md-safety-backup-{ts}"
    import paramiko
    cl = paramiko.SSHClient()
    cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cl.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
               allow_agent=False, look_for_keys=False)
    try:
        sftp = cl.open_sftp()
        sftp.mkdir(stage)
        for f in ALL_FILES:
            sftp.put(str(HERE / f), f"{stage}/{f}")
        sftp.close()
    finally:
        cl.close()

    # 编译 + 全部自检硬中止：失败不碰在役文件
    cmds = [f"cd {stage} && PYTHONPATH={REMOTE_DIR} python3 -m py_compile {' '.join(SCRIPTS)}"]
    for s in SCRIPTS:
        cmds.append(f"cd {stage} && PYTHONPATH={REMOTE_DIR} python3 {s} --selftest >/dev/null")
    rc, o, e = c.ssh(" && ".join(cmds) + " && echo COMPILE_OK")
    if rc != 0 or "COMPILE_OK" not in o:
        c.ssh(f"rm -rf {stage}")
        raise RuntimeError(f"BOARD_COMPILE_OR_SELFTEST_FAIL rc={rc} {(o+e)[-800:]}")

    # 备份在役文件与旧 unit
    rc, o, e = c.ssh(
        f"mkdir -p {backup} && "
        + " && ".join(f"if [ -f {REMOTE_DIR}/{s} ]; then cp -p {REMOTE_DIR}/{s} {backup}/{s}; fi"
                      for s in SCRIPTS) + " && echo BACKUP_OK"
    )
    if rc != 0 or "BACKUP_OK" not in o:
        raise RuntimeError(f"BACKUP_FAIL rc={rc} {(o+e)[-400:]}")
    rc, o, e = c.sudo_sh(
        f"mkdir -p {backup} && "
        + " && ".join(f"if [ -f {u} ]; then cp -p {u} {backup}/{Path(u).name}; fi"
                      for u in (OLD_UNIT, UNIT)) + " && echo UNITS_BACKUP_OK"
    )
    if rc != 0 or "UNITS_BACKUP_OK" not in o:
        raise RuntimeError(f"UNIT_BACKUP_FAIL rc={rc} {(o+e)[-400:]}")

    def rollback(reason: str) -> dict:
        c.ssh(" && ".join(f"[ ! -f {backup}/{s} ] || cp -p {backup}/{s} {REMOTE_DIR}/{s}"
                          for s in SCRIPTS))
        c.sudo_sh(
            f"systemctl disable --now {SERVICE} >/dev/null 2>&1 || true; "
            f"[ ! -f {backup}/{OLD_SERVICE} ] || cp -p {backup}/{OLD_SERVICE} {OLD_UNIT}; "
            f"[ ! -f {backup}/{SERVICE} ] || cp -p {backup}/{SERVICE} {UNIT}; "
            f"systemctl daemon-reload && "
            f"if [ -f {OLD_UNIT} ]; then systemctl enable --now {OLD_SERVICE} >/dev/null 2>&1 || true; fi; "
            f"systemctl restart {INTENT_SERVICE} >/dev/null 2>&1 || true"
        )
        return {"ok": False, "reason": reason, "rollback": "ATTEMPTED", "backup": backup}

    # 原子替换脚本
    rc, o, e = c.ssh(" && ".join(
        f"cp -p {stage}/{s} {REMOTE_DIR}/{s}.new && mv -f {REMOTE_DIR}/{s}.new {REMOTE_DIR}/{s}"
        for s in SCRIPTS))
    if rc != 0:
        return rollback(f"SCRIPT_INSTALL_FAIL rc={rc} {(o+e)[-400:]}")
    rc, o, e = c.sudo_sh(
        f"cp -p {stage}/{UNIT_SRC} {UNIT}.new && mv -f {UNIT}.new {UNIT} && "
        f"systemctl daemon-reload && "
        f"systemctl disable --now {OLD_SERVICE} >/dev/null 2>&1 || true; "
        f"systemctl enable --now {SERVICE} >/dev/null 2>&1 && "
        f"systemctl restart {SERVICE} && systemctl restart {INTENT_SERVICE} && "
        f"systemctl is-active {SERVICE} {INTENT_SERVICE} && echo SERVICE_OK"
    )
    if rc != 0 or "SERVICE_OK" not in o:
        return rollback(f"UNIT_INSTALL_OR_RESTART_FAIL rc={rc} {(o+e)[-600:]}")

    time.sleep(2.5)
    got = read_remote_sha()
    mismatch = [k for k, v in st["sha"].items() if got.get(k) != v]
    rc, o, e = c.ssh(f"journalctl -u {SERVICE} -n 8 --no-pager | tail -8; "
                     f"echo MAINPID=$(systemctl show {SERVICE} -p MainPID --value); "
                     f"echo ACTIVE=$(systemctl is-active {SERVICE}); "
                     f"echo OLD_ACTIVE=$(systemctl is-active {OLD_SERVICE})")
    dry = c.ssh(f"cd {REMOTE_DIR} && python3 {SCRIPTS[0]} --dry-run --out /tmp/md_safety_guard_dryrun.json")
    dry_rec = {}
    try:
        dry_rec = json.loads([ln for ln in dry[1].splitlines() if ln.startswith("{")][-1])
    except Exception:
        pass
    res = {"ok": not mismatch and "ACTIVE=active" in o and "OLD_ACTIVE=inactive" in o
           and dry[0] == 0 and dry_rec.get("verdict") == "DRY_RUN",
           "sha_want": st["sha"], "sha_got": got, "mismatch": mismatch,
           "backup": backup, "journal": (o + e).strip()[-1600:], "dry_run": dry_rec}
    if not res["ok"]:
        return rollback("POST_VERIFY_FAIL " + json.dumps(res, ensure_ascii=False)[:600])
    c.ssh(f"rm -rf {stage}")
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    r = apply() if a.apply else (preflight() if a.preflight else (status() if a.status else selftest()))
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
