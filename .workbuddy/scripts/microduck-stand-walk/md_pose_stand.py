#!/usr/bin/env python3
"""把 15 颗舵机摆到 fanhao 官方站姿（servo-web 的编码器 raw 目标）—— 默认 dry-run。

一手来源：fanhao375/microduck-replica tools/servo-web/poses/站-2026-09-20.json
（raw 目标，不依赖当前那份错误标定；2026-12-02 从 master 原文核过）。

⚠️ 顺序硬约束：摆姿脚本直接独占 /dev/ttyS2，必须先停 robotd，不能与 daemon 同时占串口。
⚠️ 安全：写 goal 会驱动舵机转动。必须先由人托住机器、脚掌能落地；脚本要求输入 HOLDING。
⚠️ 本站姿是「物理摆姿」这一步，不是标定：0x0B 校零在摆姿之后做。

用法：
  板上（robotd 已停、串口空闲）：
    python3 md_pose_stand.py --port /dev/ttyS2 --dry-run
    python3 md_pose_stand.py --port /dev/ttyS2 --apply --yes
  本地自检：
    python md_pose_stand.py --selfcheck
"""
import json
import os
import sys
import time

from md_rezero_0x0b import (IDS, PING, REG_GOAL, REG_POS, Tty, frame, query,
                            signed_mag, write_u16)

# 一手：poses/站-2026-09-20.json 的 rows[].pos（raw 目标）
STAND_POSE = {
    20: 2173, 21: 1958, 22: 2030, 23: 1852, 24: 1866,
    30: 1568, 31: 1793, 32: 2048, 33: 2046, 34: 2047,
    10: 1996, 11: 2137, 12: 1759, 13: 2061, 14: 2202,
}
# 一手 JSON 的 deg 字段逐字抄录（只作记录，不参与判据：deg 是按样机零点算的，不是本机角度）
POSE_DEG = {
    20: 11.0, 21: -7.9, 22: -1.6, 23: -17.2, 24: -16.0,
    30: -42.2, 31: -22.4, 32: 0.0, 33: -0.2, 34: -0.1,
    10: -4.6, 11: 7.8, 12: -25.4, 13: 1.1, 14: 13.5,
}
SETTLE_TOL = 8          # raw 到位容差
SETTLE_TIMEOUT = 4.0    # 单颗最长等待秒数


def validate_pose(pose=STAND_POSE):
    """一手表结构自检：15 颗、ID 集合一致、raw 在 0..4095。"""
    errs = []
    if sorted(pose) != sorted(IDS):
        errs.append("ID 集合不符")
    for pid, raw in pose.items():
        if not isinstance(raw, int) or not 0 <= raw <= 4095:
            errs.append("id=%d raw=%r 越界" % (pid, raw))
    return errs


def do_pose(tty, apply=False, require_hold=True, pose=None, settle=False):
    pose = pose if pose is not None else STAND_POSE
    errs = validate_pose(pose)
    if errs:
        raise RuntimeError("POSE_TABLE_INVALID: " + "; ".join(errs))
    targets = [{"id": pid, "raw": pose[pid], "deg_reference": POSE_DEG.get(pid)}
               for pid in IDS]
    if not apply:
        return {"mode": "DRY_RUN", "targets": targets, "no_write": True,
                "note": "零写；真正下发需 --apply --yes，且必须先停 robotd、有人托住"}

    if require_hold:
        ans = input("已停 robotd、有人托住机器、脚掌可落地？输入 HOLDING 继续: ").strip()
        if ans != "HOLDING":
            raise RuntimeError("HOLD_CONFIRM_FAIL abort")
    # 负对照：幽灵 ID99 不应答；应答说明串口串线/另有程序占总线
    neg = tty.xfer(frame(99, PING), 6)
    if b"\xff\xff\x63" in neg:
        raise RuntimeError("NEGATIVE_CONTROL_FAIL: ghost ID99 answered; abort")

    results = []
    for pid in IDS:
        target = pose[pid]
        p0 = query(tty, pid, REG_POS, 2)
        before = signed_mag(p0[0], p0[1]) if p0 else None
        write_u16(tty, pid, REG_GOAL, target)
        after, waited = before, 0.0
        if settle:
            end = time.time() + SETTLE_TIMEOUT
            while time.time() < end:
                p = query(tty, pid, REG_POS, 2)
                after = signed_mag(p[0], p[1]) if p else None
                if after is not None and abs(after - target) <= SETTLE_TOL:
                    break
                time.sleep(0.12)
                waited += 0.12
        row = {"id": pid, "target": target, "before": before,
               "after": after, "wait_s": round(waited, 2)}
        if after is None or abs(after - target) > SETTLE_TOL:
            row["status"] = "FAIL_NOT_SETTLED"
            results.append(row)
            print("FAIL id=%d before=%s target=%s after=%s" %
                  (pid, before, target, after), flush=True)
            break
        row["status"] = "PASS"
        results.append(row)
        print("OK id=%d %s -> %s" % (pid, before, after), flush=True)
    return {"mode": "APPLIED", "results": results,
            "negative_control": "PASS", "settle_tol": SETTLE_TOL}


def selfcheck():
    checks = []
    checks.append(("pose_has_15_ids", not validate_pose()))
    checks.append(("pose_20_raw", STAND_POSE[20] == 2173))
    checks.append(("pose_14_raw", STAND_POSE[14] == 2202))
    # deg 逐字来自一手 JSON；早先我猜过这 5 个值，这里钉死防回归
    checks.append(("pose_deg_34", POSE_DEG[34] == -0.1))
    checks.append(("pose_deg_12", POSE_DEG[12] == -25.4))
    checks.append(("pose_deg_14", POSE_DEG[14] == 13.5))
    # 负对照：把一颗改成越界必须被拒
    bad = dict(STAND_POSE); bad[20] = 4096
    checks.append(("neg_pose_out_of_range", bool(validate_pose(bad))))
    # 负对照：少一颗必须被拒
    bad2 = dict(STAND_POSE); bad2.pop(14)
    checks.append(("neg_pose_missing_id", bool(validate_pose(bad2))))
    rep = do_pose(None, apply=False)
    checks.append(("dry_run_zero_write", rep["mode"] == "DRY_RUN" and
                   rep["no_write"] and len(rep["targets"]) == 15))
    # checksum = ~sum([14,5,3,42,0,8]) & 0xFF = 0xB7（首版手算 0xC4 已纠）
    checks.append(("frame_goal_id14", frame(14, 0x03, bytes([42, 0x00, 0x08])) ==
                   b"\xff\xff\x0e\x05\x03\x2a\x00\x08\xb7"))
    ok = True
    for name, passed in checks:
        print("  %-34s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="/dev/ttyS2")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--no-settle", action="store_true",
                    help="只下发不等待到位（默认等待回读确认）")
    a = ap.parse_args(argv)
    if not a.apply:
        print(json.dumps(do_pose(None, apply=False), ensure_ascii=False, indent=2))
        return 0
    if not a.yes:
        sys.exit("REFUSE: --apply needs --yes (goals will move servos)")
    tty = Tty(a.port)
    try:
        rep = do_pose(tty, apply=True, settle=not a.no_settle)
    finally:
        tty.close()
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if all(r["status"] == "PASS" for r in rep["results"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
