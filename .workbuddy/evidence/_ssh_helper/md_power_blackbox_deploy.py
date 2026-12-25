#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Deploy the read-only power black box onto the HD-1910 board.

Guardrails (same contract as md_safety_guard_deploy.py):
  local selftest -> board preflight (autonomy off) -> staged upload -> board
  py_compile + selftest HARD ABORT -> backup -> atomic replace -> unit install ->
  enable + explicit restart -> sha readback + journal + --once --dry-run.
  Any failure rolls back files and the service. No physical robot action.
Usage: --selftest | --preflight | --status | --apply
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402

REMOTE_DIR = "/usr/local/lib/md-perception-ring"
SCRIPT = "md_power_blackbox.py"
UNIT_SRC = "md-power-blackbox.service"
UNIT = f"/etc/systemd/system/{UNIT_SRC}"
SERVICE = UNIT_SRC
FILES = (SCRIPT, UNIT_SRC)


def local_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def selftest() -> dict:
    p = subprocess.run([sys.executable, str(HERE / SCRIPT), "--selftest"],
                       capture_output=True, text=True)
    ok = p.returncode == 0 and "ALL_PASS" in p.stdout
    unit = (HERE / UNIT_SRC).read_text(encoding="utf-8")
    return {"ok": ok and "ExecStart=/usr/bin/python3 -u" in unit and "User=root" in unit,
            "tail": (p.stdout.strip().splitlines() or p.stderr.strip().splitlines() or [""])[-1],
            "sha": {f: local_sha(HERE / f) for f in FILES}}


def preflight() -> dict:
    rc, o, e = c.ssh(
        "echo AUTONOMY=$(robotctl autonomous 2>/dev/null | head -1); "
        "systemctl is-active robotd 2>&1; "
        "systemctl is-active " + SERVICE + " 2>&1 || true; "
        "test -d /var/log && echo LOGDIR_PARENT_OK"
    )
    return {"ok": rc == 0 and "is off" in o and "active" in o and "LOGDIR_PARENT_OK" in o,
            "out": (o + e).strip()}


def status() -> dict:
    rc, o, e = c.ssh(
        f"echo ACTIVE=$(systemctl is-active {SERVICE} 2>&1); "
        f"echo PID=$(systemctl show {SERVICE} -p MainPID --value 2>/dev/null); "
        f"sha256sum {REMOTE_DIR}/{SCRIPT} 2>/dev/null; "
        f"sudo -n cat /var/log/md-power-blackbox/last_boot.json 2>/dev/null || true; "
        f"journalctl -u {SERVICE} -n 8 --no-pager 2>/dev/null | tail -8"
    )
    return {"ok": rc == 0, "out": (o + e).strip()}


def apply() -> dict:
    st = selftest()
    if not st["ok"]:
        raise RuntimeError("LOCAL_SELFTEST_FAIL: " + json.dumps(st, ensure_ascii=False))
    pf = preflight()
    if not pf["ok"]:
        raise RuntimeError("PREFLIGHT_REFUSE: " + pf["out"])

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    stage = f"/tmp/md-power-stage-{ts}"
    backup = f"/tmp/md-power-backup-{ts}"
    import paramiko
    cl = paramiko.SSHClient()
    cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cl.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
               allow_agent=False, look_for_keys=False)
    try:
        sftp = cl.open_sftp()
        sftp.mkdir(stage)
        for f in FILES:
            sftp.put(str(HERE / f), f"{stage}/{f}")
        sftp.close()
    finally:
        cl.close()

    rc, o, e = c.ssh(f"cd {stage} && PYTHONPATH={REMOTE_DIR} python3 -m py_compile {SCRIPT} "
                     f"&& PYTHONPATH={REMOTE_DIR} python3 {SCRIPT} --selftest >/dev/null && echo COMPILE_OK")
    if rc != 0 or "COMPILE_OK" not in o:
        c.ssh(f"rm -rf {stage}")
        raise RuntimeError(f"BOARD_COMPILE_OR_SELFTEST_FAIL rc={rc} {(o+e)[-800:]}")

    rc, o, e = c.ssh(f"mkdir -p {backup} && if [ -f {REMOTE_DIR}/{SCRIPT} ]; then "
                     f"cp -p {REMOTE_DIR}/{SCRIPT} {backup}/{SCRIPT}; fi && echo BACKUP_OK")
    if rc != 0 or "BACKUP_OK" not in o:
        raise RuntimeError(f"BACKUP_FAIL rc={rc} {(o+e)[-400:]}")
    rc, o, e = c.sudo_sh(f"mkdir -p {backup} && if [ -f {UNIT} ]; then cp -p {UNIT} {backup}/{UNIT_SRC}; fi "
                         f"&& echo UNIT_BACKUP_OK")
    if rc != 0 or "UNIT_BACKUP_OK" not in o:
        raise RuntimeError(f"UNIT_BACKUP_FAIL rc={rc} {(o+e)[-400:]}")

    try:
        rc, o, e = c.ssh(f"cp {stage}/{SCRIPT} {REMOTE_DIR}/{SCRIPT}.new && "
                         f"mv -f {REMOTE_DIR}/{SCRIPT}.new {REMOTE_DIR}/{SCRIPT} && echo INSTALL_OK")
        if rc != 0 or "INSTALL_OK" not in o:
            raise RuntimeError(f"INSTALL_FAIL {(o+e)[-400:]}")
        rc, o, e = c.sudo_sh(f"install -m 0644 {stage}/{UNIT_SRC} {UNIT} && "
                             f"systemctl daemon-reload && systemctl enable {SERVICE} && "
                             f"systemctl restart {SERVICE} && echo SERVICE_OK")
        if rc != 0 or "SERVICE_OK" not in o:
            raise RuntimeError(f"SERVICE_FAIL {(o+e)[-600:]}")
        rc, o, e = c.ssh(f"sha256sum {REMOTE_DIR}/{SCRIPT}; "
                         f"systemctl is-active {SERVICE}; "
                         f"systemctl show {SERVICE} -p MainPID --value; "
                         f"journalctl -u {SERVICE} -n 4 --no-pager | tail -4")
        got = re.search(r"([0-9a-f]{64})\s", o)
        if not got or got.group(1) != st["sha"][SCRIPT]:
            raise RuntimeError(f"SHA_MISMATCH got={got.group(1) if got else None} want={st['sha'][SCRIPT]}")
        rc2, o2, e2 = c.sudo_sh(f"cd {REMOTE_DIR} && python3 {SCRIPT} --once --dry-run")
        return {"ok": rc == 0 and "active" in o, "sha": st["sha"],
                "status": (o + e).strip(), "dry_run": (o2 + e2).strip()}
    except Exception as exc:
        c.ssh(f"if [ -f {backup}/{SCRIPT} ]; then cp -p {backup}/{SCRIPT} {REMOTE_DIR}/{SCRIPT}; fi")
        c.sudo_sh(f"if [ -f {backup}/{UNIT_SRC} ]; then cp -p {backup}/{UNIT_SRC} {UNIT}; "
                  f"systemctl daemon-reload; systemctl restart {SERVICE}; fi")
        raise RuntimeError(f"APPLY_ROLLED_BACK: {exc}") from exc


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--preflight", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    fn = {"selftest": selftest, "preflight": preflight, "status": status, "apply": apply}
    picked = [k for k, v in vars(a).items() if v and k in fn]
    if len(picked) != 1:
        ap.error("choose exactly one of --selftest / --preflight / --status / --apply")
    print(json.dumps(fn[picked[0]](), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
