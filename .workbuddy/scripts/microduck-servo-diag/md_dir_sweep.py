#!/usr/bin/env python3
"""ID31 方向性阻力采集：同一 pos0 做 N 个双向往返循环，输出可直接喂给 md_dir_drag_judge.py 的 JSON。

方向：raw 减小=抬头(up)；raw 增大=低头(down)。
每方向 NSEG 段×STEP 步；遇阻立即 goal=当前pos 卸力并跳过该方向剩余段（不再重写 goal 顶电流），
回起点后测另一方向；每循环结束回起点。白名单只有 31；扭矩上限/护栏；finally 恢复寄存器。

环境变量：
  MD_LABEL     组名（默认 baseline）
  MD_CYCLES    循环次数（默认 3）
  MD_TORQUE    扭矩上限（默认 500）
  MD_STALL_MA  电流护栏（默认 900）
  MD_STEP      每段步数（默认 25）
  MD_NSEG      每方向最大段数（默认 8）
  MD_OUT       输出 JSON 路径（默认 /tmp/md_dir_sweep_<label>.json）

依赖板上 /tmp/md_act 的 hd1910_ident（与本项目的 md_31_bidir.py 同源）。
口令不进 argv、不落盘；本脚本只通过板上串口操作，不处理 SSH。
"""
import json
import os
import sys
import time

sys.path.insert(0, "/tmp/md_act/tools/hd1910/servo_probe")
sys.path.insert(0, "/tmp/md_act")
from hd1910_ident import (Bus, _arm, _disarm, telemetry,
                          REG_POS, REG_MODE, REG_TORQUE, REG_SPEED,
                          REG_ACCEL, REG_TORQUE_LIMIT, REG_GOAL, STEPS_PER_REV)

SID = 31
assert SID == 31, "WHITELIST GUARD: only ID31"
HARD_EXCLUDE = (10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 99)
assert SID not in HARD_EXCLUDE
NAME = "头俯仰"

LABEL = os.environ.get("MD_LABEL", "baseline")
CYCLES = int(os.environ.get("MD_CYCLES", "3"))
TORQUE = int(os.environ.get("MD_TORQUE", "500"))
STALL_MA = float(os.environ.get("MD_STALL_MA", "900"))
STEP = int(os.environ.get("MD_STEP", "25"))
NSEG = int(os.environ.get("MD_NSEG", "8"))
SETTLE = 2.2
POS_TOL = 3
STILL_N = 6
OUT = os.environ.get("MD_OUT", "/tmp/md_dir_sweep_%s.json" % LABEL)

assert 1 <= CYCLES <= 10, "MD_CYCLES out of range"
assert 1 <= NSEG <= 30, "MD_NSEG out of range"
assert 1 <= STEP <= 100, "MD_STEP out of range"
assert 1 <= TORQUE <= 1000, "MD_TORQUE out of range"
assert 100 <= STALL_MA <= 1200, "MD_STALL_MA out of range"

DEG = lambda raw: round(raw * 360 / STEPS_PER_REV, 2) if raw is not None else None


class A:
    pass


a = A()
a.speed = 80
a.accel = 3
a.torque_limit = TORQUE


def move(bus, sid, target, tag):
    """单次微动：返回带 peak_cur/peak_load 的 dict；遇阻立即卸力。"""
    bus.write_u16(sid, REG_GOAL, target)
    deadline = time.monotonic() + SETTLE
    still = 0
    last_pos = None
    seq = []
    halt = "TIMEOUT"
    end_pos = None
    while time.monotonic() < deadline:
        tel = telemetry(bus, sid)
        if tel is None:
            time.sleep(0.02)
            continue
        pos, cur, mv, load = (tel["pos"], tel["cur_ma"], tel["moving"], tel.get("load"))
        end_pos = pos
        seq.append({"pos": pos, "cur": cur, "mv": mv, "load": load})
        if cur is not None and abs(cur) >= STALL_MA:
            halt = "STALL"
            if pos is not None:
                bus.write_u16(sid, REG_GOAL, pos)
            break
        if pos is not None and abs(pos - target) <= POS_TOL and mv == 0:
            halt = "SETTLED"
            break
        if pos is not None and pos == last_pos:
            still += 1
        else:
            still = 0
        last_pos = pos
        if still >= STILL_N and mv == 0 and pos is not None and abs(pos - target) > POS_TOL:
            halt = "FALSE_EQUILIBRIUM"
            if pos is not None:
                bus.write_u16(sid, REG_GOAL, pos)
            break
        time.sleep(0.02)
    if halt == "TIMEOUT" and end_pos is not None:
        bus.write_u16(sid, REG_GOAL, end_pos)
    peak_cur = max((abs(s["cur"]) for s in seq if s["cur"] is not None), default=None)
    peak_load = max((abs(s["load"]) for s in seq if s["load"] is not None), default=None)
    start_pos = seq[0]["pos"] if seq else None
    print("  [%s] %s->%s(%s) pos=%s halt=%s cur=%s load=%s"
          % (tag, start_pos, target, DEG(target), end_pos, halt,
             ("%.0f" % peak_cur) if peak_cur is not None else "NA",
             ("%.0f" % peak_load) if peak_load is not None else "NA"), flush=True)
    return {"start": start_pos, "target": target, "end": end_pos,
            "moved": (end_pos - start_pos) if (end_pos is not None and start_pos is not None) else None,
            "halt": halt, "peak_cur": peak_cur, "peak_load": peak_load}


def sweep_dir(bus, pos0, sign, label):
    """sign=-1 抬头(raw减小) / +1 低头(raw增大)。遇阻即停该方向，不顶电流。"""
    segs = []
    cur_pos = pos0
    for i in range(NSEG):
        target = cur_pos + sign * STEP
        seg = move(bus, SID, target, "%s%02d" % (label, i + 1))
        segs.append(seg)
        if seg["halt"] != "SETTLED":
            break
        if seg["end"] is None:
            break
        cur_pos = seg["end"]
        time.sleep(0.1)
    total = (cur_pos - pos0) if segs and segs[-1]["end"] is not None else 0
    return segs, total


def one_cycle(bus, pos0, cycle_no):
    up_segs, up_total = sweep_dir(bus, pos0, -1, "up%02d_" % cycle_no)
    move(bus, SID, pos0, "back_from_up")
    time.sleep(0.2)
    dn_segs, dn_total = sweep_dir(bus, pos0, +1, "dn%02d_" % cycle_no)
    move(bus, SID, pos0, "back_from_dn")
    print("  循环%d: 抬头 %+d 步 / 低头 %+d 步" % (cycle_no, up_total, dn_total), flush=True)
    return {"label": "%s_%d" % (LABEL, cycle_no), "pos0": pos0,
            "up": up_segs, "down": dn_segs,
            "up_total": up_total, "down_total": dn_total}


bus = Bus("/dev/ttyS2", 1000000)
sp0 = ac0 = tl0 = None
try:
    sp0 = bus.read_u16(SID, REG_SPEED)
    ac0 = bus.read_u8(SID, REG_ACCEL)
    tl0 = bus.read_u16(SID, REG_TORQUE_LIMIT)
    pos0 = bus.read_u16(SID, REG_POS)
    print("=== %s 起点 pos0=%s(%s°) 扭矩=%d 护栏=%.0fmA %d循环×每向%d段×%d步 ==="
          % (NAME, pos0, DEG(pos0), TORQUE, STALL_MA, CYCLES, NSEG, STEP), flush=True)
    out = {"groups": {LABEL: []},
           "meta": {"sid": SID, "pos0": pos0, "torque": TORQUE,
                    "stall_ma": STALL_MA, "step": STEP, "nseg": NSEG,
                    "cycles": CYCLES}}
    _arm(bus, SID, a)
    try:
        for i in range(CYCLES):
            out["groups"][LABEL].append(one_cycle(bus, pos0, i + 1))
    finally:
        _disarm(bus, SID)
        if sp0 is not None:
            bus.write_u16(SID, REG_SPEED, sp0)
        if ac0 is not None:
            bus.write_u8(SID, REG_ACCEL, ac0)
        if tl0 is not None:
            bus.write_u16(SID, REG_TORQUE_LIMIT, tl0)
finally:
    bus.close()

with open(OUT, "w", encoding="utf-8") as fh:
    json.dump(out, fh, ensure_ascii=False, indent=1)
print("SWEEP_DONE -> %s" % OUT, flush=True)
