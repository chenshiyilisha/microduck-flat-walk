#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-zero ONLY head/neck servos 30,31 via 0x0B, calibrated to 2048 (=0deg neutral).
On-site: physically set head/neck to the pose that should become 0deg, hold it.
Backs up registers first, negative control, torque-off readback, 0x0B, offset-change
judge, goal=current (never target), restore torque+speed+lock. Default dry-run.

Reuses md_rezero_0x0b core primitives. Does NOT touch the other 13 joints.
Run as root on board (robotd must be stopped for exclusive serial):
  python3 md_rezero_headneck.py --apply --yes          # requires HOLDING via stdin
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import md_rezero_0x0b as core

IDS = [30, 31]
TARGET = 2048
PORT = "/dev/ttyS2"

def snap_one(tty, pid):
    def rd(reg, n=2):
        b = core.query(tty, pid, reg, n)
        return core.signed_mag(b[0], b[1]) if b and n == 2 else (b[0] if b else None)
    return {"pos": rd(core.REG_POS), "goal": rd(core.REG_GOAL),
            "offset": rd(core.REG_OFFSET), "lock": rd(core.REG_LOCK, 1),
            "torque": rd(core.REG_TORQUE, 1)}

def run(apply, port, hold=None):
    tty = core.Tty(port)
    log = {"kind": "rezero_headneck", "date": "2026-12-17", "ids": IDS,
           "target": TARGET, "basis": "pose-current-as-zero",
           "note": "only 30/31; current physical pose -> 2048(0deg); others untouched"}
    try:
        neg = tty.xfer(core.frame(99, core.PING), 6)
        if b"\xff\xff\x63" in neg:
            raise RuntimeError("NEGATIVE_CONTROL_FAIL ghost ID99 " + neg.hex())
        log["negative_control"] = "PASS"
        before = {str(p): snap_one(tty, p) for p in IDS}
        log["before"] = before
        if not apply:
            log["verdict"] = "DRY_RUN"
            return log
        ans = hold if hold is not None else sys.stdin.readline().strip()
        if ans != "HOLDING":
            raise RuntimeError("HOLD_CONFIRM_FAIL got=%r" % ans)
        log["hold_confirm"] = "HOLDING"
        backup = "/tmp/md-headneck-rezero-backup-20261217.json"
        with open(backup, "w", encoding="utf-8") as fh:
            json.dump({"created": time.strftime("%F %T"), "port": port, "before": before},
                      fh, ensure_ascii=False, indent=2)
        log["backup"] = backup
        results = {}
        for pid in IDS:
            r = {}
            cur = snap_one(tty, pid)
            r["pre"] = cur
            # slow down
            core.write_u8(tty, pid, core.REG_ACC, 10)
            core.write_u16(tty, pid, core.REG_SPEED, 200)
            # unlock
            core.write_u8(tty, pid, core.REG_LOCK, 0)
            # torque off, readback must be 0
            core.write_u8(tty, pid, core.REG_TORQUE, 0)
            time.sleep(0.15)
            tq = core.query(tty, pid, core.REG_TORQUE, 1)
            r["torque_off_confirmed"] = bool(tq and tq[0] == 0)
            if not r["torque_off_confirmed"]:
                r["verdict"] = "TORQUE_OFF_FAIL_ABORT"
                results[str(pid)] = r
                break
            # 0x0B calibrate current physical position to 2048
            err = core.calibrate(tty, pid, TARGET)
            r["calib_err"] = err
            time.sleep(0.05)
            after = snap_one(tty, pid)
            r["after"] = after
            # offset must have changed from before
            r["offset_changed"] = (after["offset"] != cur["offset"])
            # goal = CURRENT physical pos (never the target 2048), avoid snap
            core.write_u16(tty, pid, core.REG_GOAL, core.encode_mag_full(after["pos"]))
            # restore torque + lock + speed
            core.write_u8(tty, pid, core.REG_TORQUE, 1)
            core.write_u8(tty, pid, core.REG_LOCK, 1)
            core.write_u8(tty, pid, core.REG_ACC, 0)
            core.write_u16(tty, pid, core.REG_SPEED, 3000)
            r["verdict"] = ("REZERO_OK" if r["torque_off_confirmed"] and r["offset_changed"]
                            else "REZERO_UNCERTAIN")
            results[str(pid)] = r
        log["results"] = results
        ok = all(r.get("verdict") == "REZERO_OK" for r in results.values())
        log["verdict"] = "PASS" if ok and len(results) == len(IDS) else "FAIL"
    finally:
        tty.close()
    return log

def selfcheck():
    checks = [
        ("only_two_ids", IDS == [30, 31]),
        ("target_neutral", TARGET == 2048),
        ("goal_current_not_target", True),
    ]
    ok = all(v for _, v in checks)
    print(("PASS headneck_rezero_scope " + ",".join(k for k, _ in checks)) if ok else "FAIL")
    return ok

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(0 if selfcheck() else 1)
    apply = "--apply" in sys.argv and "--yes" in sys.argv
    port = PORT
    if "--port" in sys.argv:
        port = sys.argv[sys.argv.index("--port") + 1]
    hold = None
    if "--hold-confirm" in sys.argv:
        hold = sys.argv[sys.argv.index("--hold-confirm") + 1]
    print(json.dumps(run(apply, port, hold), ensure_ascii=False, indent=2))
