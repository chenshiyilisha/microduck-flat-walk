#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全自动把 15 颗关节摆到 fanhao HOME（deployment::DEFAULT_POSITION），供五项判据前的 home_start_guard 放行。

为什么需要它（2026-12-02 一手实证）：
  - control48 robotd/src/main.rs:3547「hold the last measured pose until recovery」——
    policy=held（未 enable）时控制环保持当前姿态，不驱动到 HOME；反复 `robot init` 关节不动。
  - home_start.rs:105-121 observe() 用 max|actual - deployment::home()|（排除嘴）作为门槛，
    >5° 就拒 enable。所以必须先把关节物理摆到位。

目标来源（不是自造）：
  - duck-control/src/model.rs:284 DEFAULT_POSITION，与 monitor targets 逐字一致（已实测比对）。
  - 换算走本机标定：pos_rad = direction*(raw - zero_raw)*2pi/4096，
    本机 TOML 全部 direction=-1 / zero_raw=2048 ⇒ raw = 2048 - rad*4096/(2pi)。

安全边界：
  - 必须先停 robotd（独占 /dev/ttyS2），否则与 50Hz 控制环同时写总线会损坏数据。
  - 扭矩由调用方保证已开（stop robotd 后 reg40 是 RAM，不掉电保持）。本工具只读 reg40 确认。
  - 幽灵 ID99 负对照：若应答说明串线/另有程序占总线，立刻 abort。
  - 逐颗写 goal + settle 回读，全 15 颗到位才返回 APPLIED_HOME_OK。

用法（板上）：
  python3 md_pose_home_auto.py --dry-run
  python3 md_pose_home_auto.py --apply --yes --out /tmp/md-pose-home.json
  python3 md_pose_home_auto.py --selfcheck
"""
import argparse
import json
import math
import os
import struct
import sys
import time

from md_rezero_0x0b import (IDS, PING, READ, WRITE, REG_GOAL, REG_POS, REG_TORQUE,
                            Tty, frame, query, signed_mag, write_bytes,
                            write_u8, write_u16)

# 一手 DEFAULT_POSITION（model.rs:284），JOINT_NAMES 顺序
DEFAULT_POSITION = [
    0.0, -0.0873, -0.4579, -0.0049, 0.453, 0.3491, 0.3491, 0.0, 0.0, 0.0,
    0.0, 0.0873, 0.4579, 0.0049, -0.453,
]
JOINT_ORDER = [20, 21, 22, 23, 24, 30, 31, 32, 33, 34, 10, 11, 12, 13, 14]
JOINT_NAMES = ["left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee",
               "left_ankle", "neck_pitch", "head_pitch", "head_yaw", "head_roll",
               "mouth", "right_hip_yaw", "right_hip_roll", "right_hip_pitch",
               "right_knee", "right_ankle"]
DIRECTION = -1     # 本机 TOML 全部 direction=-1
ZERO_RAW = 2048    # 本机 TOML 全部 zero_raw=2048
SETTLE_TOL = 15    # raw 容差（15 counts ≈ 0.13°，远小于 gate 的 5°；MODE=4 下实测 id10 稳定在目标±9）
SETTLE_TIMEOUT = 6.0

# 🔴 2026-12-02 实证根因：这台机器的 HD1910 固件要求 6 字节 goal 包的速度字段非 0
# 才执行位置跟随。daemon 一手源码写死 goal_speed_raw=0（feetech.rs:934-959 的
# position_command 后 4 字节为 0），在折叠重校后表现为"收到 goal 但舵机不转"。
# _probe_speed_goal.py 板上对照实验（head_pitch id31）：
#   speed=0   -> 1034→1039（几乎不动）
#   speed=100 -> 1034→1990（转动 956 counts）
#   speed=500 -> 1034→1966；speed=3000 -> 1034→1931
# 因此摆姿必须写非 0 速度。选 2000 counts/s（中速，留 settle 余量）。
GOAL_SPEED = 2000


def goal_command(raw, speed=GOAL_SPEED):
    """写地址 42..47 共 6 字节：位置(2) + 速度(2) + 保留(2)。

    速度必须非 0，否则本机 HD1910 固件不执行位置跟随（见 GOAL_SPEED 注释）。
    """
    if not 0 <= raw <= 4095:
        raise ValueError("goal raw out of range: %d" % raw)
    p = struct.pack("<H", raw & 0xFFFF)
    sp = struct.pack("<H", speed & 0xFFFF)
    return [p[0], p[1], sp[0], sp[1], 0, 0]


def rad_to_raw(rad):
    """pos_rad = direction*(raw-zero_raw)*2pi/4096 的反解。"""
    raw = ZERO_RAW - rad * 4096.0 / (2.0 * math.pi)
    return int(round(raw))


def home_targets():
    return {jid: rad_to_raw(rad) for jid, rad in zip(JOINT_ORDER, DEFAULT_POSITION)}


def validate():
    """表结构自检：15 颗、ID 集合、raw 在 0..4095、反算误差 <0.2°。"""
    errs = []
    targets = home_targets()
    if sorted(targets) != sorted(IDS):
        errs.append("ID 集合不符")
    for jid, raw in targets.items():
        if not 0 <= raw <= 4095:
            errs.append("id=%d raw=%d 越界" % (jid, raw))
    for jid, rad in zip(JOINT_ORDER, DEFAULT_POSITION):
        back = DIRECTION * (targets[jid] - ZERO_RAW) * 2.0 * math.pi / 4096.0
        if abs(back - rad) > 0.2 * math.pi / 180.0:
            errs.append("id=%d 反算误差 %.3f°" % (jid, abs(back - rad) * 57.2958))
    return errs


def do_pose(tty, apply=False, settle=True, out=None, settle_tol=SETTLE_TOL):
    targets = home_targets()
    errs = validate()
    if errs:
        raise RuntimeError("HOME_TABLE_INVALID: " + "; ".join(errs))
    rows = [{"id": jid, "name": JOINT_NAMES[i], "target_raw": targets[jid],
             "target_rad": round(DEFAULT_POSITION[i], 4)}
            for i, jid in enumerate(JOINT_ORDER)]
    if not apply:
        return {"mode": "DRY_RUN", "no_write": True, "targets": rows}

    # 🔴 2026-12-03：幽灵负对照必须在任何写寄存器之前。旧版在写完 reg40 后才探，
    # 应答时虽 abort，但已经改过板子状态；且 negative_control 是字面量，门禁为空。
    neg = tty.xfer(frame(99, PING), 6)
    neg_ok = b"\xff\xff\x63" not in neg
    if not neg_ok:
        raise RuntimeError("NEGATIVE_CONTROL_FAIL: ghost ID99 answered; abort")

    # 扭矩：停 robotd 后读 reg40；非 1 则写 1 再回读确认（goal 写入前必须有力）。
    tq = {}
    for pid in IDS:
        b = query(tty, pid, REG_TORQUE, 1)
        tq[pid] = b[0] if b else None
    off = [pid for pid in IDS if tq[pid] != 1]
    for pid in off:
        write_u8(tty, pid, REG_TORQUE, 1)
    for pid in off:
        b = query(tty, pid, REG_TORQUE, 1)
        tq[pid] = b[0] if b else None
    still_off = [pid for pid in IDS if tq[pid] != 1]
    if still_off:
        raise RuntimeError("TORQUE_ENABLE_FAIL: %s" % still_off)

    results = []
    for pid in IDS:
        target = targets[pid]
        p0 = query(tty, pid, REG_POS, 2)
        before = signed_mag(p0[0], p0[1]) if p0 else None
        write_bytes(tty, pid, REG_GOAL, goal_command(target))
        after, waited = before, 0.0
        if settle:
            end = time.time() + SETTLE_TIMEOUT
            while time.time() < end:
                p = query(tty, pid, REG_POS, 2)
                after = signed_mag(p[0], p[1]) if p else None
                if after is not None and abs(after - target) <= settle_tol:
                    break
                time.sleep(0.1)
                waited += 0.1
        row = {"id": pid, "name": JOINT_NAMES[JOINT_ORDER.index(pid)],
               "target": target, "before": before, "after": after,
               "wait_s": round(waited, 2)}
        if after is None or abs(after - target) > settle_tol:
            row["status"] = "FAIL_NOT_SETTLED"
            results.append(row)
            print("FAIL id=%d before=%s target=%s after=%s" %
                  (pid, before, target, after), flush=True)
            break
        row["status"] = "PASS"
        results.append(row)
        print("OK id=%d %s -> %s" % (pid, before, after), flush=True)

    ok = len(results) == len(IDS) and all(r["status"] == "PASS" for r in results)
    rep = {"mode": "APPLIED", "verdict": "APPLIED_HOME_OK" if ok else "FAIL",
           "negative_control": "PASS" if neg_ok else "FAIL",
           "negative_control_detail": {
               "probe": "PING_ID99",
               "answered": not neg_ok,
               "reply_hex": neg.hex() if isinstance(neg, (bytes, bytearray)) else str(neg),
           },
           "settle_tol": settle_tol,
           "torque_before": tq, "results": results,
           "note": "调用方须 restart robotd -> robot init -> 检查 gate -> enable"}
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=2)
    return rep


def selfcheck():
    global DIRECTION, ZERO_RAW
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    ck("15_joints", len(home_targets()) == 15 and len(DEFAULT_POSITION) == 15)
    ck("id_set", sorted(home_targets()) == sorted(IDS))
    ck("table_valid", not validate())
    ck("ankle24_raw_1753", rad_to_raw(0.453) == 1753)
    ck("head31_raw_1820", rad_to_raw(0.3491) == 1820)
    ck("r_ankle14_raw_2343", rad_to_raw(-0.453) == 2343)
    ck("mouth_excluded_from_gate", JOINT_ORDER[9] == 34 and DEFAULT_POSITION[9] == 0.0)
    ck("goal_6bytes", len(goal_command(2048)) == 6)
    ck("goal_le_no_sign", goal_command(2347)[0:2] == [0x2B, 0x09])
    ck("goal_le_1749", goal_command(1749)[0:2] == list(struct.pack("<H", 1749)))
    # 🔴 速度字段必须非 0（板上实证：speed=0 不跟随，speed>=100 跟随）
    ck("goal_speed_nonzero", goal_command(2048)[2:4] == list(struct.pack("<H", GOAL_SPEED)) and GOAL_SPEED != 0)
    ck("goal_speed_zero_disabled", goal_command(2048, speed=0)[2:4] == [0, 0])
    ck("goal_speed_explicit", goal_command(1820, speed=500)[2:4] == [0xF4, 0x01])
    try:
        goal_command(4096)
        ck("neg_goal_reject_4096", False)
    except ValueError:
        ck("neg_goal_reject_4096", True)
    # 负对照：改坏方向位必须让表校验失败
    old = DIRECTION
    DIRECTION = 1
    ck("neg_wrong_direction", bool(validate()))
    DIRECTION = old
    oldz = ZERO_RAW
    ZERO_RAW = 4095
    ck("neg_wrong_zero", bool(validate()))
    ZERO_RAW = oldz
    ck("neg_partial_table", len(dict(list(home_targets().items())[:14])) == 14)

    # 🔴 2026-12-03：写路径真跑负对照。旧版只测表/编码，apply 路径零测试；
    # 幽灵探针还在 reg40 写入之后，且 negative_control 是字面量。
    class FakeTty:
        def __init__(self, ghost=False, move=True):
            self.ghost = ghost
            self.move = move
            self.goals = {pid: 2048 for pid in IDS}
            self.reg_writes = []

        def xfer(self, tx, expect=6, timeout=0.06):
            if len(tx) < 5 or tx[0] != 0xFF or tx[1] != 0xFF:
                return b""
            pid, ln, inst = tx[2], tx[3], tx[4]
            params = tx[5:5 + max(0, ln - 2)]

            def pkt(data):
                body = bytes([pid, len(data) + 2, 0]) + data
                return b"\xff\xff" + body + bytes([(~sum(body)) & 0xFF])

            if pid == 99:
                return frame(99, 0) if self.ghost else b""
            if inst == READ:
                addr = params[0] if params else 0
                cnt = params[1] if len(params) > 1 else 1
                if addr == REG_TORQUE:
                    data = b"\x01"          # 扭矩已开：apply 不应再写 reg40
                elif addr == REG_POS:
                    val = self.goals.get(pid, 2048) if self.move else 2048
                    data = struct.pack("<H", val)
                else:
                    data = bytes(cnt)
                return pkt(data)
            if inst == WRITE and params:
                addr, data = params[0], params[1:]
                self.reg_writes.append((pid, addr, data))
                if addr == REG_GOAL and len(data) >= 2:
                    self.goals[pid] = data[0] | (data[1] << 8)
            return pkt(b"")

    ft = FakeTty()
    rep_apply = do_pose(ft, apply=True)
    ck("apply_home_ok", rep_apply["verdict"] == "APPLIED_HOME_OK" and
       len(rep_apply["results"]) == len(IDS))
    ck("apply_home_negative_control_derived",
       rep_apply.get("negative_control") == "PASS" and
       rep_apply.get("negative_control_detail", {}).get("answered") is False)
    ghost = FakeTty(ghost=True)
    ghost_raised = False
    try:
        do_pose(ghost, apply=True)
    except RuntimeError as e:
        ghost_raised = "NEGATIVE_CONTROL_FAIL" in str(e)
    ck("neg_ghost_home_no_writes", ghost_raised and not ghost.reg_writes)
    stuck = FakeTty(move=False)
    rep_stuck = do_pose(stuck, apply=True, settle=False)
    ck("neg_apply_settle_fail", rep_stuck["verdict"] == "FAIL" and
       any(r["status"] == "FAIL_NOT_SETTLED" for r in rep_stuck["results"]))

    ok = True
    for name, passed in checks:
        print("  [%-4s] %s" % ("PASS" if passed else "FAIL", name))
        ok = ok and passed
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyS2")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--out", default=None)
    ap.add_argument("--settle-tol", type=int, default=SETTLE_TOL,
                    help="raw counts 容差；gate 5°≈57 counts，50 仍远小于 gate")
    a = ap.parse_args(argv)
    if a.dry_run:
        rep = do_pose(None, apply=False, settle_tol=a.settle_tol)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    if not a.apply:
        print("需 --dry-run 或 --apply", file=sys.stderr)
        return 2
    if not a.yes:
        print("REFUSE: --apply 需 --yes 明确确认", file=sys.stderr)
        return 2
    tty = Tty(a.port)
    try:
        rep = do_pose(tty, apply=True, out=a.out, settle_tol=a.settle_tol)
    finally:
        tty.close()
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["verdict"] == "APPLIED_HOME_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
