#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-bind MOUNT evidence to the current robotd process / verified bloodline build.

Two fail-closed paths:
  A) PID-only restart: live disk sha == exe_sha == evidence exe_sha/disk_sha.
     Only pid_start and reason are updated; the calibrated quaternion is NEVER changed.
  B) Verified control.69 rebuild (--firmware-sha-verified): requires ALL of
     - live /proc/<pid>/exe sha == disk sha == local compiled ELF sha == flash EXPECTED_SHA
     - head_imu.rs MOUNT constant == evidence mount (component-wise <1e-6)
     - independent upright-HOME residual <= 5 deg (--residual-deg + --residual-evidence)
     Then exe_sha/disk_sha/pid_start are re-bound; the quaternion is STILL unchanged.

Never infers validity from a sha alone. Usage:
  python md_mount_resign.py --check
  python md_mount_resign.py --selftest
  python md_mount_resign.py --apply [--firmware-sha-verified --residual-deg 2.3321
      --residual-evidence /tmp/md_mount_reverify_20261225.json] [reason]
"""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402
import md_control69_flash as fl  # noqa: E402

EVIDENCE = "/usr/local/lib/md-perception-ring/mount_calibration.json"
GATE = "/usr/local/lib/md-perception-ring/md_mount_calibration_gate.py"
HEAD_IMU_RS = WS / ".workbuddy/evidence/b-control69-65d-20261223/robotd/src/head_imu.rs"
MAX_RESIDUAL_DEG = 5.0

REMOTE_CHECK = (
    "python3 -c \"import json,hashlib,subprocess,os;"
    "p='%s';ev=json.load(open(p));"
    "pid=subprocess.check_output(['systemctl','show','robotd','-p','MainPID','--value'],text=True).strip();"
    "st=open('/proc/'+pid+'/stat').read().rsplit(') ',1)[1].split();"
    "disk=hashlib.sha256(open('/opt/robot/fanhao/robotd','rb').read()).hexdigest();"
    "print(json.dumps({'pid':pid,'pid_start':st[19],'disk_sha':disk,'ev':ev}))\"" % EVIDENCE
)


def local_elf_sha() -> str | None:
    p = fl.LOCAL_ELF
    if not p.is_file():
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def source_mount() -> list[float] | None:
    if not HEAD_IMU_RS.is_file():
        return None
    txt = HEAD_IMU_RS.read_text(encoding="utf-8")
    i = txt.find("pub const MOUNT:")
    if i < 0:
        return None
    k = txt.find("=", i)
    j = txt.find("]", k)
    try:
        return [float(x.strip().lstrip("[")) for x in txt[k + 1:j].split(",") if x.strip()]
    except ValueError:
        return None


def live_exe_sha(pid: str) -> str | None:
    rc, o, _ = c.sudo_sh(f"sha256sum /proc/{pid}/exe 2>/dev/null")
    if rc != 0:
        return None
    parts = (o or "").split()
    return parts[0].lower() if parts and len(parts[0]) == 64 else None


def eligibility(ev: dict, info: dict, exe_sha: str | None,
                firmware_sha_verified: bool, residual_deg: float | None,
                local_sha: str | None, src_mount: list[float] | None) -> dict:
    """Pure decision function (offline-testable)."""
    disk = info["disk_sha"]
    reasons = []
    same_fw = (ev.get("disk_sha") == disk and ev.get("exe_sha") == disk)
    if same_fw:
        return {"ok": True, "path": "PID_ONLY", "reasons": []}
    if not firmware_sha_verified:
        reasons.append("FIRMWARE_SHA_CHANGED_REFUSE_RESIGN")
    if not (exe_sha and exe_sha == disk):
        reasons.append("LIVE_EXE_NE_DISK")
    if not (local_sha and local_sha == disk == fl.EXPECTED_SHA):
        reasons.append("LOCAL_ELF_BLOODLINE_MISMATCH")
    src = src_mount or []
    evm = ev.get("mount") or []
    if not (len(src) == 4 and len(evm) == 4 and all(abs(float(a) - float(b)) < 1e-6
                                                     for a, b in zip(src, evm))):
        reasons.append("HEAD_IMU_RS_MOUNT_CHANGED")
    if not (isinstance(residual_deg, (int, float)) and not isinstance(residual_deg, bool)
            and 0.0 <= residual_deg <= MAX_RESIDUAL_DEG):
        reasons.append("UPRIGHT_RESIDUAL_NOT_VERIFIED_LE_5DEG")
    return {"ok": not reasons, "path": "VERIFIED_REBUILD", "reasons": reasons}


def check() -> dict:
    rc, o, e = c.ssh(REMOTE_CHECK + f"; python3 {GATE} --check")
    return {"ok": rc == 0, "out": (o + e).strip()}


def apply(reason: str, firmware_sha_verified: bool = False,
          residual_deg: float | None = None, residual_evidence: str | None = None) -> dict:
    rc, o, e = c.ssh(REMOTE_CHECK)
    if rc != 0:
        raise RuntimeError("IDENTITY_READ_FAIL: " + (o + e)[-400:])
    info = json.loads([ln for ln in o.splitlines() if ln.startswith("{")][-1])
    ev = info["ev"]
    disk = info["disk_sha"]
    exe_sha = live_exe_sha(info["pid"])
    elig = eligibility(ev, info, exe_sha, firmware_sha_verified, residual_deg,
                       local_elf_sha(), source_mount())
    if not elig["ok"]:
        return {"ok": False, "reasons": elig["reasons"], "path": elig["path"],
                "board": {k: v for k, v in info.items() if k != "ev"},
                "exe_sha": exe_sha, "local_elf_sha": local_elf_sha(),
                "source_mount": source_mount()}
    if ev.get("pid_start") == info["pid_start"] and elig["path"] == "PID_ONLY":
        return {"ok": True, "already": True, "pid_start": info["pid_start"]}
    before = ev.get("pid_start")
    ev = dict(ev)
    ev["pid_start"] = info["pid_start"]
    ev["exe_sha"] = disk
    ev["disk_sha"] = disk
    ev["resign_reason"] = reason
    ev["resigned_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if elig["path"] == "VERIFIED_REBUILD":
        ev["verified_rebuild_residual_deg"] = residual_deg
        ev["verified_rebuild_evidence"] = residual_evidence
        ev["verified_rebuild_local_elf_sha"] = local_elf_sha()
    payload = json.dumps(ev, ensure_ascii=False, indent=2) + "\n"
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
            "path": elig["path"], "pid": info["pid"], "pid_start_before": before,
            "pid_start_after": info["pid_start"], "exe_sha": disk, "disk_sha": disk,
            "gate": (o3 + e3).strip(), "reason": reason,
            "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    sha = "4d318e58f69c1b9a9f039289fee3084bab5f97fc7142c446b0984889602518db"
    new = fl.EXPECTED_SHA
    ev = {"mount": [0.786266, -0.009888, -0.616887, 0.033745],
          "exe_sha": sha, "disk_sha": sha, "pid_start": "1578"}
    info = {"pid": "1037", "pid_start": "99999", "disk_sha": sha}
    ck("pid_only_allowed", eligibility(ev, info, sha, False, None, None, None)["ok"]
       and eligibility(ev, info, sha, False, None, None, None)["path"] == "PID_ONLY")
    info2 = dict(info, disk_sha=new)
    r = eligibility(ev, info2, new, False, None, None, None)
    ck("rebuild_refused_without_flag", not r["ok"] and "FIRMWARE_SHA_CHANGED_REFUSE_RESIGN" in r["reasons"])
    r2 = eligibility(ev, info2, "1" * 64, True, 2.33, new, ev["mount"])
    ck("rebuild_refused_exe_ne_disk", not r2["ok"] and "LIVE_EXE_NE_DISK" in r2["reasons"])
    r3 = eligibility(ev, info2, new, True, 2.33, "2" * 64, ev["mount"])
    ck("rebuild_refused_elf_mismatch", not r3["ok"] and "LOCAL_ELF_BLOODLINE_MISMATCH" in r3["reasons"])
    r4 = eligibility(ev, info2, new, True, 6.0, new, ev["mount"])
    ck("rebuild_refused_residual_gt5", not r4["ok"] and "UPRIGHT_RESIDUAL_NOT_VERIFIED_LE_5DEG" in r4["reasons"])
    r5 = eligibility(ev, info2, new, True, 2.3321, new, [0.0, 0.0, 0.0, 1.0])
    ck("rebuild_refused_mount_changed", not r5["ok"] and "HEAD_IMU_RS_MOUNT_CHANGED" in r5["reasons"])
    r6 = eligibility(ev, info2, new, True, 2.3321, new, ev["mount"])
    ck("rebuild_allowed_all_evidence", r6["ok"] and r6["path"] == "VERIFIED_REBUILD")
    ck("source_mount_matches_evidence", source_mount() == ev["mount"])
    ck("local_elf_sha_bound_to_expected", local_elf_sha() == fl.EXPECTED_SHA)
    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    a = sys.argv[1:]
    if "--selftest" in a:
        return selftest()
    if not a or a[0] == "--check":
        r = check()
    elif a[0] == "--apply":
        args = a[1:]
        flag = "--firmware-sha-verified" in args
        args = [x for x in args if x != "--firmware-sha-verified"]
        res = None
        ev_path = None
        if "--residual-deg" in args:
            i = args.index("--residual-deg")
            res = float(args[i + 1])
            del args[i:i + 2]
        if "--residual-evidence" in args:
            i = args.index("--residual-evidence")
            ev_path = args[i + 1]
            del args[i:i + 2]
        r = apply(" ".join(args) or "robotd restart; identical exe/disk sha",
                  flag, res, ev_path)
    else:
        raise SystemExit("usage: --check | --selftest | --apply [--firmware-sha-verified --residual-deg X --residual-evidence PATH] [reason]")
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
