#!/usr/bin/env python3
"""Evidence-bound gate for head_imu MOUNT calibration.

Only declares `mount_calibrated = True` when ALL hold:
  - current robotd disk sha and PID start time match the exact calibration evidence
  - calibrated MOUNT is not the uncalibrated official placeholder [0.5,0.5,-0.5,-0.5]
  - settled-pose residual vs trunk IMU gravity <= 5 deg (fanhao standing criterion)
  - either yaw_observable is honestly declared False (single-pose gravity cannot observe yaw),
    OR yaw_observable=True carries quantitative rank-3 proof (pooled multi-batch Kabsch,
    condition number < 1000, positive singular values, batch agreement < 5 deg)

Usage:
  python md_mount_calibration_gate.py --selftest
  python md_mount_calibration_gate.py --check [--json]          # run on board
  python md_mount_calibration_gate.py --write-evidence <json>   # host -> board
"""
import argparse
import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

BOARD_DEST = "/usr/local/lib/md-perception-ring/mount_calibration.json"
ROBOT_BIN = "/opt/robot/fanhao/robotd"
OFFICIAL = [0.5, 0.5, -0.5, -0.5]
MAX_RESIDUAL_DEG = 5.0
MOUNT_RE = re.compile(r"pub const MOUNT:\s*\[f32;\s*4\]\s*=\s*\[([^\]]+)\]")
HEAD_IMU_RS = Path(__file__).resolve().parent.parent / "b-control69-65d-20261223/robotd/src/head_imu.rs"


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def live_board_identity():
    """World-readable identity of the running robotd; no sudo needed."""
    out = subprocess.run(["systemctl", "show", "robotd", "-p", "MainPID", "--value"],
                         capture_output=True, text=True)
    pid = out.stdout.strip()
    if out.returncode != 0 or not pid.isdigit():
        return {"pid": None, "disk_sha": sha_file(ROBOT_BIN) if Path(ROBOT_BIN).is_file() else None,
                "pid_start": None}
    st = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    # field 22 is starttime; comm may contain spaces/parens, so split after last ')'
    fields = st.rsplit(") ", 1)[1].split()
    return {"pid": pid, "disk_sha": sha_file(ROBOT_BIN) if Path(ROBOT_BIN).is_file() else None,
            "pid_start": fields[19]}


def evaluate(ev, ident):
    reasons = []
    if not isinstance(ev, dict):
        return {"ok": False, "reasons": ["NO_EVIDENCE"]}
    mount = ev.get("mount")
    if not (isinstance(mount, list) and len(mount) == 4 and
            all(isinstance(x, (int, float)) for x in mount)):
        reasons.append("MOUNT_INVALID")
    elif abs(math.sqrt(sum(x*x for x in mount)) - 1.0) > 1e-3:
        reasons.append("MOUNT_NOT_UNIT")
    elif max(abs(a - b) for a, b in zip(mount, OFFICIAL)) < 1e-4:
        reasons.append("MOUNT_OFFICIAL_UNCALIBRATED")
    r_imu = ev.get("residual_vs_imu_deg")
    r_geom = ev.get("residual_vs_geom_deg")
    if not isinstance(r_imu, (int, float)) or r_imu > MAX_RESIDUAL_DEG:
        reasons.append("RESIDUAL_IMU_ABOVE_5_DEG")
    if not isinstance(r_geom, (int, float)):
        reasons.append("RESIDUAL_GEOM_MISSING")
    if ev.get("yaw_observable") is not False:
        # 2026-12-24 flip of error 101 scope: single-pose yaw is unobservable, but
        # >=2 independent five-pose batches have rank-3 cross-covariance (cond ~306,
        # batch agreement <=2.17 deg, noise MC p95 0.318 deg).  Accept True ONLY with
        # those quantitative proofs; otherwise keep the original fail-closed reason.
        cond = ev.get("condition_number")
        sv = ev.get("singular_values")
        ang = ev.get("max_pairwise_angle_deg")
        nb = ev.get("batch_count")
        method = str(ev.get("method") or "")
        proof_ok = (
            isinstance(cond, (int, float)) and not isinstance(cond, bool) and cond < 1000
            and isinstance(sv, list) and len(sv) == 3
            and all(isinstance(x, (int, float)) and x > 0 for x in sv)
            and isinstance(ang, (int, float)) and not isinstance(ang, bool) and ang < 5.0
            and isinstance(nb, int) and not isinstance(nb, bool) and nb >= 2
            and "kabsch" in method.lower()
        )
        if not proof_ok:
            reasons.append("YAW_UNCERTAINTY_NOT_DECLARED")
    if ident.get("disk_sha") and ev.get("disk_sha") != ident["disk_sha"]:
        reasons.append("DISK_SHA_MISMATCH")
    if ident.get("pid_start") and ev.get("pid_start") != ident["pid_start"]:
        reasons.append("ROBOTD_RESTARTED")
    if not ev.get("exe_sha"):
        reasons.append("EXE_SHA_MISSING")
    return {"ok": not reasons, "reasons": reasons,
            "residual_vs_imu_deg": r_imu, "residual_vs_geom_deg": r_geom,
            "mount": mount, "exe_sha": ev.get("exe_sha")}


def selftest():
    checks = []
    ident = {"disk_sha": "a" * 64, "pid_start": "12345"}
    base = {"mount": [0.786266, -0.009888, -0.616887, 0.033745],
            "residual_vs_imu_deg": 3.481, "residual_vs_geom_deg": 4.2885,
            "yaw_observable": False, "exe_sha": "a" * 64,
            "disk_sha": "a" * 64, "pid_start": "12345"}
    proof = {"yaw_observable": True, "condition_number": 306.08,
             "singular_values": [39.66658, 0.17925, 0.12959],
             "max_pairwise_angle_deg": 2.1639, "batch_count": 4,
             "method": "pooled_multi_batch_full_3d_horn_kabsch_capture_time_mount_undo"}
    checks.append(("valid_pass", evaluate(base, ident)["ok"]))
    checks.append(("official_mount_red", not evaluate({**base, "mount": OFFICIAL}, ident)["ok"]))
    checks.append(("residual_above_5_red", not evaluate({**base, "residual_vs_imu_deg": 7.03}, ident)["ok"]))
    checks.append(("sha_mismatch_red", not evaluate({**base, "disk_sha": "b" * 64}, ident)["ok"]))
    checks.append(("restart_red", not evaluate({**base, "pid_start": "99999"}, ident)["ok"]))
    checks.append(("yaw_undeclared_red", not evaluate({**base, "yaw_observable": True}, ident)["ok"]))
    checks.append(("yaw_rank3_proof_pass", evaluate({**base, **proof}, ident)["ok"]))
    checks.append(("yaw_rank3_bad_cond_red",
                   not evaluate({**base, **proof, "condition_number": 2000}, ident)["ok"]))
    checks.append(("yaw_rank3_single_batch_red",
                   not evaluate({**base, **proof, "batch_count": 1}, ident)["ok"]))
    if HEAD_IMU_RS.is_file():
        m = MOUNT_RE.search(HEAD_IMU_RS.read_text(encoding="utf-8"))
        q = [float(x.strip()) for x in m.group(1).split(",")] if m else []
        checks.append(("source_mount_matches_evidence",
                       len(q) == 4 and max(abs(a - b) for a, b in zip(q, base["mount"])) < 1e-5))
    # On board the host source tree is absent; the check is skipped honestly, not passed.
    out = {"ok": all(ok for _, ok in checks), "passed": sum(ok for _, ok in checks),
           "total": len(checks), "checks": [{"name": n, "ok": ok} for n, ok in checks]}
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--check", action="store_true")
    p.add_argument("--write-evidence", help="host evidence JSON to install on board")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else
              "\n".join("[%s] %s" % ("PASS" if c["ok"] else "FAIL", c["name"]) for c in r["checks"]) +
              "\n%s %d/%d" % ("ALL_PASS" if r["ok"] else "FAIL", r["passed"], r["total"]))
        return 0 if r["ok"] else 1
    if a.write_evidence:
        ev = json.load(open(a.write_evidence, encoding="utf-8"))
        payload = json.dumps(ev, ensure_ascii=False, indent=2) + "\n"
        if not Path("/run/robotd.sock").exists():
            # Host invocation: stage via paramiko and install with the board sudo wrapper.
            import paramiko
            import md_control69_clients as c
            cl = paramiko.SSHClient()
            cl.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            cl.connect(c.BOARD, username=c.USER, password=c.password(), timeout=12,
                       allow_agent=False, look_for_keys=False)
            try:
                sftp = cl.open_sftp()
                with sftp.open("/tmp/mount_calibration.json", "w") as f:
                    f.write(payload)
                sftp.close()
                ident = json.loads(c.ssh(
                    "python3 -c \"import hashlib,subprocess,json;"
                    "pid=subprocess.check_output(['systemctl','show','robotd','-p','MainPID','--value'],text=True).strip();"
                    "st=open('/proc/'+pid+'/stat').read().rsplit(') ',1)[1].split();"
                    "print(json.dumps({'pid_start':st[19],'disk_sha':hashlib.sha256(open('/opt/robot/fanhao/robotd','rb').read()).hexdigest()}))\"")[1])
                if ev.get("disk_sha") != ident["disk_sha"]:
                    print(json.dumps({"ok": False, "reasons": ["DISK_SHA_MISMATCH"],
                                      "board": ident}, ensure_ascii=False))
                    return 1
                rc, out, err = c.sudo_sh(
                    "install -o root -g root -m 0644 /tmp/mount_calibration.json " + BOARD_DEST)
                if rc != 0:
                    print(json.dumps({"ok": False, "reasons": ["INSTALL_FAILED"],
                                      "stderr": err}, ensure_ascii=False))
                    return 1
            finally:
                cl.close()
            print(json.dumps({"ok": True, "dest": BOARD_DEST,
                              "disk_sha": ident["disk_sha"]}, ensure_ascii=False))
            return 0
        ident = live_board_identity()
        if ident["disk_sha"] and ev.get("disk_sha") != ident["disk_sha"]:
            print(json.dumps({"ok": False, "reasons": ["DISK_SHA_MISMATCH"], "board": ident},
                             ensure_ascii=False))
            return 1
        Path("/tmp/mount_calibration.json").write_text(payload, encoding="utf-8")
        r = subprocess.run(["sudo", "install", "-o", "root", "-g", "root", "-m", "0644",
                            "/tmp/mount_calibration.json", BOARD_DEST],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(json.dumps({"ok": False, "reasons": ["INSTALL_FAILED"], "stderr": r.stderr},
                             ensure_ascii=False))
            return 1
        print(json.dumps({"ok": True, "dest": BOARD_DEST, "disk_sha": ident["disk_sha"]},
                         ensure_ascii=False))
        return 0
    if a.check:
        ev = {}
        try:
            ev = json.load(open(BOARD_DEST, encoding="utf-8"))
        except Exception:
            pass
        r = evaluate(ev, live_board_identity())
        print(json.dumps(r, ensure_ascii=False, indent=2) if a.json else
              "MOUNT_CALIBRATED=%s reasons=%s" % (r["ok"], ",".join(r["reasons"])))
        return 0 if r["ok"] else 1
    p.error("choose --selftest, --check, or --write-evidence")


if __name__ == "__main__":
    sys.exit(main())
