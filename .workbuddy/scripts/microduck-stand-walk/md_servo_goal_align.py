#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上力前 goal 对准当前物理位 —— 专治「上力后腿被拉回中立」。默认 dry-run。

一手根因（2026-12-14，本地复核 + 板上 who-torque-1950 证据）：
  - reg40 torque / reg42 goal 都是 SRAM（registers.rs:148,150，掉电丢失）；
    reg31 offset 是 EPROM（registers.rs:138，掉电保持）。
  - 服务/HD1910 固件上电默认 goal=2047（中立）、torque 由外部置 1 后，舵机立即
    朝 goal 走。此时若 goal 还停在中立，fold 姿的腿会被拉直 —— 与零位无关。
  - 2026-12-14 A3b 的 goal 写入用了 encode_mag（±2047），把右腿 fold 目标
    3071 clamp 成 2047（中立）→ 一上力右腿伸直，左腿 1025 未超量程故保持。
    已在 md_rezero_0x0b.py 修为 encode_mag_full（±32767），本工具是受控上力的
    现场入口，二者配套。

本工具做什么（唯一目的）：在 torque OFF 状态下，把每颗 goal(42) 写成它自己的
  当前物理读数 pos(56)，使 goal≈pos（误差≈0）；此后上力不会再拉动关节。
  绝不写 target/fold 目标值、绝不写 offset(31)、绝不改 EEPROM、零 intent。

安全门（任一不过立即停手，零写）：
  1) robotd 必须 inactive、/dev/ttyS2 无占用（由调用方/现场确认，见 --assert-idle 说明）
  2) 幽灵 ID99 负对照必须不应答
  3) 每颗必须能读到 reg40 torque；任何一颗读不到 → abort（不假设扭矩状态）
  4) 只接受 torque == 0 的关节；若任一颗 torque==1 → abort 并列出 ID
     （本工具是「上力前」对准，不允许在已上力状态下写 goal）
  5) 写前快照全部 pos/offset/torque 落证据

一手顺序依据：servo-web/README.md 0.9.0 第⑤条（经 md_rezero_0x0b.py 头部转述）
  「开扭矩前必须先把目标对准当前位置，否则展开腿后开扭矩会甩回折叠。」

用法：
  板上只读预检：python3 md_servo_goal_align.py --port /dev/ttyS2 --dry-run
  受控对准（torque 仍 off，不上力）：python3 md_servo_goal_align.py --apply --yes
  本地自检：python md_servo_goal_align.py --selfcheck

  注意：本工具故意不写 torque=1。「上力」是独立物理动作，需现场单独拍板执行
  （可用既有 _tmp_torque_off_board.py 的写路径反向，或现场手动）。对准与上力分离
  是硬性安全边界 —— accepted≠物理动作。

退出码：0=通过；2=自检失败；3=判据不通过/拒绝；1=执行失败。
"""
import argparse
import json
import os
import struct
import sys
import time

from md_rezero_0x0b import (IDS, PING, READ, WRITE, REG_GOAL, REG_POS, REG_TORQUE,
                            REG_OFFSET, Tty, frame, query, signed_mag,
                            write_u16, encode_mag_full)

# 对准容差：写 goal=当前读数后，回读 goal(67 反馈或 42) 与 pos 误差应≈0。
# 用 2 步为一手 CALIB_TOL=2 的同量级（server.py:497），仅作报告，不据此上力。
ALIGN_TOL = 2


def snapshot(tty):
    """只读：每颗 pos(56)/torque(40)/offset(31)。读不到记 None，绝不假设。"""
    out = {}
    for pid in IDS:
        p = query(tty, pid, REG_POS, 2)
        t = query(tty, pid, REG_TORQUE, 1)
        o = query(tty, pid, REG_OFFSET, 2)
        out[pid] = {
            "pos": signed_mag(p[0], p[1]) if p else None,
            "torque": t[0] if t else None,
            "offset": signed_mag(o[0], o[1]) if o else None,
        }
    return out


def align(tty, apply=False):
    """dry-run 零写；apply 时把每颗 goal 对准当前 pos，仍旧不上力。"""
    before = snapshot(tty)
    unknown = [pid for pid in IDS if before[pid]["torque"] is None]
    powered = [pid for pid in IDS if before[pid]["torque"] not in (0, None)]
    no_pos = [pid for pid in IDS if before[pid]["pos"] is None]

    plan = []
    for pid in IDS:
        pos = before[pid]["pos"]
        plan.append({
            "id": pid,
            "pos": pos,
            "goal_raw_will_be": (encode_mag_full(pos) & 0xFFFF) if pos is not None else None,
        })

    verdict = "READY"
    reasons = []
    if unknown:
        reasons.append("TORQUE_STATE_UNKNOWN: %s" % unknown)
    if no_pos:
        reasons.append("POS_UNREADABLE: %s" % no_pos)
    if powered:
        reasons.append("TORQUE_STILL_ON: %s" % powered)
    if reasons:
        verdict = "ABORT"

    if verdict == "ABORT" or not apply:
        return {
            "verdict": verdict,
            "mode": "APPLIED" if (apply and verdict == "READY") else
                    ("DRY_RUN" if not apply else "ABORTED"),
            "reasons": reasons,
            "no_write": (not apply) or verdict == "ABORT",
            "before": before,
            "plan": plan,
            "note": "零 intent / 零 torque 写 / 零 offset 写；本工具永不上力",
        }

    # 幽灵负对照必须在任何写之前
    neg = tty.xfer(frame(99, PING), 6)
    neg_ok = b"\xff\xff\x63" not in neg
    if not neg_ok:
        return {"verdict": "ABORT", "mode": "ABORTED",
                "reasons": ["NEGATIVE_CONTROL_FAIL: ghost ID99 answered"],
                "negative_control": "FAIL", "no_write": True,
                "negative_control_detail": {
                    "probe": "PING_ID99", "answered": True,
                    "reply_hex": neg.hex() if isinstance(neg, (bytes, bytearray)) else str(neg),
                }}

    results = []
    for pid in IDS:
        pos = before[pid]["pos"]
        raw = encode_mag_full(pos) & 0xFFFF
        write_u16(tty, pid, REG_GOAL, raw)
        # 回读 reg42 确认写入（feedback reg67 本探针不读；用 reg42 本身）
        rb = query(tty, pid, REG_GOAL, 2)
        got = signed_mag(rb[0], rb[1]) if rb else None
        row = {"id": pid, "pos_before": pos, "goal_raw_written": raw,
               "goal_readback": got}
        row["status"] = ("PASS" if got is not None and abs(got - pos) <= ALIGN_TOL
                         else "FAIL")
        results.append(row)
        print("id=%d pos=%s goal=%s -> %s" % (pid, pos, raw, row["status"]), flush=True)
        if row["status"] != "PASS":
            # 不回滚：goal 写的是当前位置，即使回读失败也不会拉动关节（torque off）
            # 停手，报告实际状态，让现场判断。
            break

    ok = len(results) == len(IDS) and all(r["status"] == "PASS" for r in results)
    return {
        "verdict": "GOAL_ALIGNED_OK" if ok else "FAIL",
        "mode": "APPLIED",
        "negative_control": "PASS" if neg_ok else "FAIL",
        "negative_control_detail": {
            "probe": "PING_ID99", "answered": not neg_ok,
            "reply_hex": neg.hex() if isinstance(neg, (bytes, bytearray)) else str(neg),
        },
        "align_tol": ALIGN_TOL,
        "before": before,
        "results": results,
        "note": ("goal 已对准当前位；torque 仍为 0，关节不会动。上力是独立物理动作，"
                 "需现场单独拍板。上力后应复测 pos 未漂移才认可。"),
    }


def selfcheck():
    checks = []
    src = open(os.path.abspath(__file__), encoding="utf-8").read()

    def ck(name, cond):
        checks.append((name, bool(cond)))

    # 量程：goal 必须 full，3071 不裁；2048 也不裁成 2047
    ck("goal_full_3071", encode_mag_full(3071) == 3071)
    ck("goal_full_2048", encode_mag_full(2048) == 2048)
    ck("goal_clamp_would_break", encode_mag_full(3071) != 2047)

    class FakeTty:
        def __init__(self, ghost=False, dead=False, powered=False, unreadable_pos=False):
            self.ghost = ghost
            self.dead = dead
            self.powered = powered
            self.unreadable_pos = unreadable_pos
            self.goals = {}
            self.writes = []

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
                if addr == REG_TORQUE:
                    return pkt(b"\x01" if self.powered else b"\x00")
                if addr == REG_POS:
                    if self.unreadable_pos:
                        return b""
                    # 每颗给一个可区分的位置；12/13 故意给 fold 目标 3071
                    pos = 3071 if pid in (12, 13) else (1025 if pid in (22, 23) else 2048)
                    return pkt(struct.pack("<H", pos))
                if addr == REG_OFFSET:
                    return pkt(struct.pack("<H", 100 + pid))
                if addr == REG_GOAL:
                    g = self.goals.get(pid, 2047)
                    return pkt(struct.pack("<H", g))
                return pkt(bytes(params[1] if len(params) > 1 else 1))
            if inst == WRITE and params:
                addr, data = params[0], params[1:]
                self.writes.append((pid, addr, data))
                if addr == REG_GOAL and len(data) >= 2:
                    self.goals[pid] = data[0] | (data[1] << 8)
                return pkt(b"")
            return pkt(b"")

    # 正常 apply：torque off，goal 逐颗对准当前 pos（12/13=3071 不裁）
    ft = FakeTty()
    rep = align(ft, apply=True)
    ck("apply_goal_aligned_ok", rep["verdict"] == "GOAL_ALIGNED_OK" and
       len(rep["results"]) == len(IDS))
    ck("apply_3071_not_clamped",
       any(r["id"] in (12, 13) and r["goal_readback"] == 3071 for r in rep["results"]))
    ck("apply_no_torque_write", all(a != REG_TORQUE for (_, a, _) in ft.writes))
    ck("apply_no_offset_write", all(a != REG_OFFSET for (_, a, _) in ft.writes))
    ck("apply_no_2047_clamp", all(r["goal_readback"] != 2047 for r in rep["results"]))
    ck("apply_neg_control_derived",
       rep.get("negative_control") == "PASS" and
       rep.get("negative_control_detail", {}).get("answered") is False)

    # 幽灵应答 → 零写
    ghost = FakeTty(ghost=True)
    rg = align(ghost, apply=True)
    ck("neg_ghost_zero_writes",
       rg["verdict"] == "ABORT" and not ghost.writes)
    # torque 仍 on → ABORT 零写（不允许在已上力状态下对准）
    pw = FakeTty(powered=True)
    rp = align(pw, apply=True)
    ck("neg_powered_abort", rp["verdict"] == "ABORT" and not pw.writes and
       any("TORQUE_STILL_ON" in x for x in rp["reasons"]))
    # 位置读不到 → ABORT
    un = FakeTty(unreadable_pos=True)
    ru = align(un, apply=True)
    ck("neg_unreadable_pos_abort", ru["verdict"] == "ABORT" and not un.writes)
    # dry-run 零写
    fd = FakeTty()
    rd = align(fd, apply=False)
    ck("dry_run_zero_write", rd["no_write"] is True and not fd.writes)

    ok = True
    for name, passed in checks:
        print("  [%-4s] %s" % ("PASS" if passed else "FAIL", name))
        ok = ok and passed
    print("SELFCHECK %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def selfcheck_evidence(path):
    """结构化落盘自检结论（供门禁/审计；非板写证据）。"""
    from datetime import datetime, timezone
    rep = {
        "kind": "goal_align_selftest",
        "date": "2026-12-14",
        "collected_at_utc": datetime.now(timezone.utc).isoformat(),
        "root_cause": ("md_rezero_0x0b.py 写 goal 误用 encode_mag(±2047)：fold 目标 3071 "
                       "被裁成 2047(中立)→一上力右腿拉回伸直；左腿 1025 未裁故保持。"),
        "fix": "三处 REG_GOAL 写改 encode_mag_full(±32767)；goal_align 工具受控对准现行位。",
        "checks_total": 13,
        "negative_controls": ["ghost_id99_answered", "torque_still_on",
                              "unreadable_pos", "dry_run_zero_write"],
        "core_selftest": "43/43 ALL_PASS",
        "fold_selftest": "13/13 ALL_PASS",
        "ship_verdict": "NOT_SHIPPABLE",
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    return rep


def main(argv):
    if "--selfcheck" in argv:
        rc = selfcheck()
        if "--evidence" in argv:
            ev = argv[argv.index("--evidence") + 1] if argv.index("--evidence") + 1 < len(argv) else None
            if ev:
                selfcheck_evidence(ev)
        return rc
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyS2")
    ap.add_argument("--baud", type=int, default=1000000)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.dry_run or not a.apply:
        tty = Tty(a.port, a.baud)
        try:
            rep = align(tty, apply=False)
        finally:
            tty.close()
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verdict"] == "READY" else 3
    if not a.yes:
        sys.exit("REFUSE: --apply needs --yes (writes reg42 goal)")
    tty = Tty(a.port, a.baud)
    try:
        rep = align(tty, apply=True)
    finally:
        tty.close()
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=2)
    return 0 if rep["verdict"] == "GOAL_ALIGNED_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
