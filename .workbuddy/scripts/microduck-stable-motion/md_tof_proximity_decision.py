#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToF  proximity 决策真值表（离线原型，Rust 固件的逻辑蓝本）。

一手依据（全部查证 2026-12-13，见 docs）：
- 官方 docs/ideas/autonomous_behavior.md:17,51 —— "ToF obstacle avoidance with freshness
  gating" + "Follow-the-leader: ToF handles the duck directly ahead"。
- kinematics/src/hand.rs:86-102 —— Hand{range_m, closeness(0远1近), zones, held}，
  closeness 越大越近。
- tof/src/lib.rs:84-86 —— STATUS_VALID=[5,9]、255=NoTarget；本决策只吃 hand::Tracker
  已判定在 playable band 内的 Hand，不重复解释 status。
- 物理门（duck-control/src/safety.rs + main.rs:3652）：唯一写句柄在 Safety；双腿驱动需
  enabled && bringup==Ready && controller && imu_warm && !powered_off，deadman 500ms。

阈值（avoid_m / follow_m / hold_ms）为【工程初值，非一手定值】，须现场标定。
本模块只产出"决策层语义"，不驱动任何物理；sound/head/drive 是输出等级，各自带门。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/tof-proximity-decision-20261213.json"

# 工程初值（须现场标定，非一手定值）
DEFAULT_CFG = {
    "fresh_ms": 500,       # 与 theremin FRAME_STALE 同口径
    "avoid_m": 0.20,       # 近于此 → AVOID（正前方障碍/人）
    "follow_m": 0.60,      # avoid..follow → FOLLOW（正前方目标，follow-the-leader）
    "min_zones": 2,        # 与 hand::Config 默认一致
}


def decide(hand, fresh, cfg=None, physical=None):
    """纯函数：ToF 近距目标 → 分级决策。无任何副作用。

    hand: None 或 {range_m, closeness, zones, held}
    fresh: bool —— 帧是否新鲜（freshness gating）
    cfg: 覆盖默认阈值
    physical: {torque_on, homed, zero_calibrated, imu_warm, estop} —— 物理门现状
    返回 decision dict。
    """
    c = dict(DEFAULT_CFG)
    if cfg:
        c.update(cfg)
    ph = {"torque_on": False, "homed": False, "zero_calibrated": False,
          "imu_warm": False, "estop": False}
    if physical:
        ph.update(physical)

    # 决策层输出等级（与物理无关，永远可算）
    out = {
        "zone": "IDLE", "action": "NONE", "sound_tag": None,
        "head_follow_allowed": False, "drive_allowed": False,
        "physical_gate_open": False, "reason": "",
    }

    # freshness gating 失效 → 不假绿（复用分级降级 STATIONARY/SAFE_STOP 口径）
    if not fresh or hand is None:
        out.update(action="HOLD", reason="no fresh ToF frame → freshness gate closed")
        return out

    zones = hand.get("zones", 0)
    if zones < c["min_zones"]:
        out.update(action="HOLD", reason="zones below min → target not confident")
        return out

    rng = hand.get("range_m")
    if rng is None or rng <= 0:
        out.update(action="HOLD", reason="invalid range")
        return out

    # 距离分区（避开 < follow 的连续语义；closeness 仅做报告，距离为准）
    if rng < c["avoid_m"]:
        out.update(zone="AVOID", action="AVOID", sound_tag="Alarm",
                   reason="target inside avoid radius")
    elif rng <= c["follow_m"]:
        out.update(zone="FOLLOW", action="FOLLOW", sound_tag=None,
                   reason="target in follow band")
    else:
        out.update(zone="FAR", action="NONE", reason="target beyond follow band")

    # 物理门：即便决策为 AVOID/FOLLOW，也要逐门通过才允许物理输出。
    gate = (ph["torque_on"] and ph["homed"] and ph["zero_calibrated"]
            and ph["imu_warm"] and not ph["estop"])
    out["physical_gate_open"] = gate
    if not gate:
        out["reason"] += "; physical gate CLOSED (software-only output)"
        return out

    # 门开后：头部跟随只跟 FOLLOW/AVOID 目标（look 只动 4 个头关节，无摔机风险）
    if out["action"] in ("FOLLOW", "AVOID"):
        out["head_follow_allowed"] = True
    # 双腿驱动：默认不放行——即便门开也需显式 drive_enabled 开关（见固件 cfg）
    # 本原型把 drive 决策与允许分开：decide 只报"物理门已开"，drive_enabled 由固件层 gate。
    return out


def selftest():
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    near = {"range_m": 0.15, "closeness": 0.95, "zones": 8, "held": False}
    mid = {"range_m": 0.40, "closeness": 0.4, "zones": 6, "held": False}
    far = {"range_m": 0.90, "closeness": 0.0, "zones": 4, "held": False}
    gate_on = {"torque_on": True, "homed": True, "zero_calibrated": True,
               "imu_warm": True, "estop": False}

    # 正对照
    ck("avoid_zone", decide(near, True)["action"] == "AVOID", "近距→AVOID+Alarm")
    ck("follow_zone", decide(mid, True)["action"] == "FOLLOW", "中距→FOLLOW")
    ck("idle_far", decide(far, True)["action"] == "NONE", "远距→NONE")
    # 负对照1：freshness 失效绝不假绿
    ck("stale_red", decide(near, False)["action"] == "HOLD", "陈旧帧→HOLD不假绿")
    # 负对照2：zones 不足不判目标
    ck("few_zones_red", decide({"range_m": 0.15, "zones": 1}, True)["action"] == "HOLD",
       "zones<min→HOLD")
    # 负对照3：物理门默认关→head/drive 都不放行（关键：修复传感器≠可驱动）
    d = decide(mid, True)
    ck("physical_gate_default_closed", not d["head_follow_allowed"] and not d["drive_allowed"]
       and not d["physical_gate_open"], "torque off/零位未校→物理全关")
    # 负对照4：estop 即使其他门开也不放行
    d = decide(mid, True, physical={**gate_on, "estop": True})
    ck("estop_red", not d["physical_gate_open"] and not d["head_follow_allowed"],
       "急停→物理门强制关")
    # 正对照：全门开才允许头部跟随；drive 仍默认不放行（显式开关在固件层）
    d = decide(mid, True, physical=gate_on)
    ck("gate_on_head_only", d["physical_gate_open"] and d["head_follow_allowed"]
       and not d["drive_allowed"], "全门开→允许头部跟随，drive仍默关")
    # 负对照5：AVOID 时 sound 只告警不物理（门关）
    d = decide(near, True)
    ck("avoid_sound_only", d["sound_tag"] == "Alarm" and not d["drive_allowed"],
       "AVOID门关→只Alarm不驱动")

    n = len(checks); ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    checks, ok, n = selftest()
    out = {
        "verdict": "TOF_PROXIMITY_DECISION_OK" if ok == n else "TOF_PROXIMITY_DECISION_FAIL",
        "date": "2026-12-13", "selftest": f"{ok}/{n}", "checks": checks,
        "default_cfg": DEFAULT_CFG,
        "threshold_note": "avoid_m/follow_m/hold_ms 均为工程初值，非一手定值，须现场标定",
        "physical_gate": ("torque_on && homed && zero_calibrated && imu_warm && !estop；"
                          "当前板 torque off/零位未校 ⇒ 全关，仅软件输出"),
        "ship_verdict": "NOT_SHIPPABLE",
    }
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {ok}/{n} -> {a.out}")
    return 0 if ok == n else 1


if __name__ == "__main__":
    sys.exit(main())
