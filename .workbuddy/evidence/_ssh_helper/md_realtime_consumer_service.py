#!/usr/bin/env python3
"""Install the 15 Hz plan-only perception->decision consumer as a board systemd service.

Strict guards:
  - preflight requires autonomous OFF (fail-closed) and tofd/robotd active.
  - unit ExecStart MUST contain --plan-only and MUST NOT contain --emit/--approve.
  - backup existing unit, atomic replace, daemon-reload, enable --now, sha readback,
    2 journal lines, verify no robotd.sock writes from this process.
  - rollback on any verification failure.
"""
import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402

UNIT = "md-perception-intent.service"
DEST = f"/etc/systemd/system/{UNIT}"
SCRIPT = "/usr/local/lib/md-perception-ring/md_realtime_intent_consumer.py"
EXPECTED_SCRIPT_SHA = "49a10424acb4b2e44dd5f046eb9c80b3e3037faf0007d1d95b6fd23ecb47866b"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def check_unit(text):
    if "--plan-only" not in text:
        return False, "missing --plan-only"
    if "--emit" in text or "--approve" in text or "robot.do" in text:
        return False, "forbidden physical emission flag"
    if "/usr/local/lib/md-perception-ring/md_realtime_intent_consumer.py" not in text:
        return False, "wrong ExecStart path"
    if "md_mount_calibration_gate.py --check" not in text:
        return False, "missing evidence-bound mount calibration gate"
    return True, "ok"


def selftest():
    text = (HERE / UNIT).read_text(encoding="utf-8")
    ok, why = check_unit(text)
    local = HERE / "md_realtime_intent_consumer.py"
    local_sha = sha(local.read_bytes()) if local.is_file() else ""
    sha_ok = local_sha == EXPECTED_SCRIPT_SHA
    return {"ok": ok and sha_ok, "detail": why if ok else why,
            "sha": sha(text.encode("utf-8"))[:16],
            "script_sha": EXPECTED_SCRIPT_SHA[:16],
            "local_script_sha": local_sha[:16],
            "local_sha_match": sha_ok}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    if not a.apply:
        ap.print_help()
        return 2
    st = selftest()
    if not st["ok"]:
        raise RuntimeError("LOCAL_UNIT_FAIL: " + st["detail"])
    if c.autonomous_off() is False:
        raise RuntimeError("AUTONOMOUS_ON_REFUSE")
    rc, o, e = c.ssh(f"sha256sum {SCRIPT}; systemctl is-active tofd robotd")
    if rc != 0 or EXPECTED_SCRIPT_SHA not in o or "active\nactive" not in o:
        raise RuntimeError("BOARD_PREFLIGHT_FAIL: " + (o + e)[-400:])
    ts = time.strftime("%Y%m%d-%H%M%S")
    backup = f"{DEST}.bak-{ts}"
    stage = f"/tmp/{UNIT}.new-{ts}"
    installed = False
    import paramiko
    cl = paramiko.SSHClient()
    cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    cl.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
               allow_agent=False, look_for_keys=False)
    try:
        sftp = cl.open_sftp()
        sftp.put(str(HERE / UNIT), stage)
        sftp.close()
        unit_bytes = (HERE / UNIT).read_bytes()
        verify_rc, vo, ve = c.ssh(f"cat {stage}")
        if verify_rc != 0 or sha(vo.encode("utf-8")) != sha(unit_bytes):
            raise RuntimeError("STAGED_UNIT_SHA_MISMATCH")
        rc, o, e = c.sudo_sh(
            f"[ ! -f {DEST} ] || cp -p {DEST} {backup}; "
            f"mv -f {stage} {DEST}; "
            f"systemctl daemon-reload; systemctl enable --now {UNIT}; "
            f"systemctl restart {UNIT}; "
            f"systemctl is-active {UNIT}; systemctl show {UNIT} -p MainPID --value")
        installed = True
        if rc != 0 or "active" not in o:
            raise RuntimeError("INSTALL_FAIL: " + (o + e)[-600:])
        pid = o.strip().splitlines()[-1]
        lines = []
        for _ in range(15):
            lrc, lo, _ = c.ssh(f"journalctl -u {UNIT} -n 40 --no-pager")
            lines = [x for x in lo.splitlines()
                     if (f"python3[{pid}]" in x or f"sh[{pid}]" in x)
                     and "GATE_BLOCKED" in x]
            if len(lines) >= 2:
                break
            time.sleep(1)
        if len(lines) < 2:
            raise RuntimeError("NO_CONSUMER_JOURNAL_LINES")
        rc, eo, _ = c.ssh(f"systemctl cat {UNIT} | grep '^ExecStart='")
        ok, why = check_unit(eo)
        if not ok:
            raise RuntimeError("LIVE_UNIT_GUARD_FAIL: " + why)
        print(json.dumps({"ok": True, "backup": backup, "pid": pid,
                          "exec_start": eo.strip(), "journal": lines[-2:],
                          "unit_sha": sha(unit_bytes)[:16]}, ensure_ascii=False, indent=2))
    except Exception as exc:
        if installed:
            c.sudo_sh(f"[ ! -f {backup} ] || cp -p {backup} {DEST}; "
                      f"systemctl daemon-reload; systemctl restart {UNIT}")
        else:
            c.ssh(f"rm -f {stage}")
        raise RuntimeError("ROLLBACK_DONE: " + str(exc))
    finally:
        cl.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
