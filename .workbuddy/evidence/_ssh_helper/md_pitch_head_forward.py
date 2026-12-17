#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Physically pitch servo 30 (neck) forward by N degrees (head down = raw DECREASE
under the CURRENT direction=+1 convention). Low speed, torque on, per-frame readback,
backs up registers first. Default dry-run; --apply --yes --deg N to drive.

Direction chain (one-hand, feetech_commissioning.rs:375):
  raw = zero_raw + direction * angle/360*4096 ; zero_raw=2048, direction=+1
  => angle_deg = (raw-2048)*360/4096
  Contract HOME neck/head = +20deg = 'head up'. raw 2310 -> +23deg (head up).
  => pitch FORWARD (head DOWN) = DECREASE angle = DECREASE raw.
     delta_raw = -round(deg * 4096/360).

Only drives id30. Id31 (head_pitch) left as-is unless --both. Requires exclusive
serial access: stop robotd first (it owns /dev/ttyS2); on-site holder required.
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import md_rezero_0x0b as core

PID = 30
SLOW_SPEED = 200
ACC = 10
STEP_PER_DEG = 4096.0 / 360.0

def angle_of(raw):
    # direction=+1 convention: angle = (raw-2048)*360/4096
    return round((raw - 2048) * 360.0 / 4096.0, 2)

def snap(tty, pid):
    p = core.query(tty, pid, core.REG_POS, 2)
    gl = core.query(tty, pid, core.REG_GOAL, 2)
    t = core.query(tty, pid, core.REG_TORQUE, 1)
    o = core.query(tty, pid, core.REG_OFFSET, 2)
    return {"pos": core.signed_mag(p[0], p[1]) if p else None,
            "goal": core.signed_mag(gl[0], gl[1]) if gl else None,
            "torque": t[0] if t else None,
            "offset": core.signed_mag(o[0], o[1]) if o else None}

def run(apply, port, deg):
    tty = core.Tty(port)
    log = {"kind": "pitch_head_forward", "date": "2026-12-17",
           "pid": PID, "direction": 1, "deg_forward": deg,
           "delta_raw": -round(deg * STEP_PER_DEG),
           "note": "direction=+1: head-down=raw decrease; low speed, goal aligned before torque on"}
    try:
        neg = tty.xfer(core.frame(99, core.PING), 6)
        # Ghost ID99 must NOT answer. Empty/no-99 reply = PASS (matches core:230).
        if b"\xff\xff\x63" in neg:
            raise RuntimeError("NEGATIVE_CONTROL_FAIL: ghost ID99 answered " + neg.hex())
        log["negative_control"] = "PASS"
        before = snap(tty, PID)
        if before["pos"] is None:
            raise RuntimeError("READBACK_FAIL")
        cur = before["pos"]
        tgt = cur + log["delta_raw"]
        log["before"] = before
        log["before_angle_deg"] = angle_of(cur)
        log["target_raw"] = tgt
        log["target_angle_deg"] = angle_of(tgt)
        if not apply:
            log["verdict"] = "DRY_RUN"
            return log
        # backup registers
        log["backup"] = before
        # low speed + small accel; align goal to current physical pos BEFORE torque on
        core.write_u8(tty, PID, core.REG_ACC, ACC)
        core.write_u16(tty, PID, core.REG_SPEED, SLOW_SPEED)
        core.write_u16(tty, PID, core.REG_GOAL, core.encode_mag_full(cur))
        core.write_u8(tty, PID, core.REG_TORQUE, 1)
        time.sleep(0.4)
        t = core.query(tty, PID, core.REG_TORQUE, 1)
        if t is None or t[0] == 0:
            core.write_u8(tty, PID, core.REG_TORQUE, 1)
            time.sleep(0.2)
        # drive to target
        core.write_u16(tty, PID, core.REG_GOAL, core.encode_mag_full(tgt))
        trace = []
        for i in range(24):
            time.sleep(0.5)
            p = core.query(tty, PID, core.REG_POS, 2)
            pv = core.signed_mag(p[0], p[1]) if p else None
            trace.append([pv, angle_of(pv)] if pv is not None else None)
            if pv is not None and abs(pv - tgt) <= 12:
                break
        after = snap(tty, PID)
        log["trace"] = trace
        log["after"] = after
        log["after_angle_deg"] = angle_of(after["pos"]) if after["pos"] is not None else None
        log["verdict"] = ("PITCHED_OK" if after["pos"] is not None and abs(after["pos"] - tgt) <= 25
                          else "NOT_REACHED")
    finally:
        tty.close()
    return log

def selftest():
    ok = (round(20 * STEP_PER_DEG) == 228 and abs(angle_of(2310) - 23.02) < 0.1
          and abs(angle_of(2082) - 2.98) < 0.1 and -round(20 * STEP_PER_DEG) == -228)
    msg = ("PASS pitch_forward_math 20deg=%d steps; 2310=%.2fdeg(head up), 2082=%.2fdeg(head down)" %
           (round(20 * STEP_PER_DEG), angle_of(2310), angle_of(2082))) if ok else "FAIL"
    print(msg)
    return ok

if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(0 if selftest() else 1)
    apply = "--apply" in sys.argv and "--yes" in sys.argv
    deg = 20.0
    if "--deg" in sys.argv:
        deg = float(sys.argv[sys.argv.index("--deg") + 1])
    port = "/dev/ttyS2"
    if "--port" in sys.argv:
        port = sys.argv[sys.argv.index("--port") + 1]
    print(json.dumps(run(apply, port, deg), ensure_ascii=False, indent=2))
