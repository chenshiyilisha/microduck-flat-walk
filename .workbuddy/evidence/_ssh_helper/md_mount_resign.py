#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-bind the MOUNT evidence to the current robotd process after a restart.

Fail-closed: refuses unless the live robotd disk sha equals BOTH `exe_sha` and
`disk_sha` in the existing evidence (i.e. same firmware, only the PID changed).
Never changes the calibrated quaternion. Usage: --check | --apply
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402

EVIDENCE = "/usr/local/lib/md-perception-ring/mount_calibration.json"
GATE = "/usr/local/lib/md-perception-ring/md_mount_calibration_gate.py"

REMOTE_CHECK = (
    "python3 -c \"import json,hashlib,subprocess,os;"
    "p='%s';ev=json.load(open(p));"
    "pid=subprocess.check_output(['systemctl','show','robotd','-p','MainPID','--value'],text=True).strip();"
    "st=open('/proc/'+pid+'/stat').read().rsplit(') ',1)[1].split();"
    "disk=hashlib.sha256(open('/opt/robot/fanhao/robotd','rb').read()).hexdigest();"
    "print(json.dumps({'pid':pid,'pid_start':st[19],'disk_sha':disk,'ev':ev}))\"" % EVIDENCE
)


def check() -> dict:
    rc, o, e = c.ssh(REMOTE_CHECK + f"; python3 {GATE} --check")
    return {"ok": rc == 0, "out": (o + e).strip()}


def apply(reason: str) -> dict:
    rc, o, e = c.ssh(REMOTE_CHECK)
    if rc != 0:
        raise RuntimeError("IDENTITY_READ_FAIL: " + (o + e)[-400:])
    info = json.loads([ln for ln in o.splitlines() if ln.startswith("{")][-1])
    ev = info["ev"]
    if ev.get("disk_sha") != info["disk_sha"] or ev.get("exe_sha") != info["disk_sha"]:
        return {"ok": False, "reasons": ["FIRMWARE_SHA_CHANGED_REFUSE_RESIGN"],
                "board": {k: v for k, v in info.items() if k != "ev"}}
    if ev.get("pid_start") == info["pid_start"]:
        return {"ok": True, "already": True, "pid_start": info["pid_start"]}
    before = ev.get("pid_start")
    ev = dict(ev)
    ev["pid_start"] = info["pid_start"]
    ev["resign_reason"] = reason
    ev["resigned_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload = json.dumps(ev, ensure_ascii=False, indent=2) + "\n"
    import base64
    b64 = base64.b64encode(payload.encode()).decode()
    script = (
        "python3 -c \"import base64,json,os;"
        "p='%s';ev=json.loads(base64.b64decode('%s').decode());"
        "t=p+'.new';open(t,'w').write(json.dumps(ev,ensure_ascii=False,indent=2)+'\\n');"
        "os.replace(t,p);print('RESIGNED')\""
    ) % (EVIDENCE, b64)
    rc2, o2, e2 = c.sudo_sh(script)
    if rc2 != 0 or "RESIGNED" not in o2:
        raise RuntimeError("RESIGN_WRITE_FAIL: " + (o2 + e2)[-400:])
    rc3, o3, e3 = c.ssh(f"python3 {GATE} --check")
    return {"ok": rc3 == 0 and "MOUNT_CALIBRATED=True" in o3,
            "pid": info["pid"], "pid_start_before": before,
            "pid_start_after": info["pid_start"], "disk_sha": info["disk_sha"],
            "gate": (o3 + e3).strip(), "reason": reason, "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


def main() -> int:
    a = sys.argv[1] if len(sys.argv) > 1 else "--check"
    if a == "--check":
        r = check()
    elif a == "--apply":
        r = apply(" ".join(sys.argv[2:]) or "robotd restart; identical exe/disk sha")
    else:
        raise SystemExit("usage: --check | --apply [reason]")
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
