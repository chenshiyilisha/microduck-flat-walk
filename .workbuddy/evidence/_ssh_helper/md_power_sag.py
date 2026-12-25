#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本板供电抗塌两档硬件对照 + 压降模型 + EMA 可分辨性（只读，零在役阈值改动）。

借鉴一手：charlse-cfxdy/Microduck-Stack
  * `Microduck_hardware/PCB_Project/IMU&PWR_v1_1_SCH.pdf` 第 1 页
    （文本 `.workbuddy/evidence/charlse_imupwr_sch.txt`）：HD-1910-C001 2S 7.4/8.4V、
    满电急停测舵机端回馈尖峰、5A 保险丝 + C9 470uF/25V + AOD4185 + B5819W +
    SBR15U30SP5-13 + SMF12A TVS + A2007 4A 支路 + Zero 本地稳 5V。
  * `Microduck_mjlab/src/mjlab/actuator/servo_bam/Feetech/README.md:9-17`：
    `v_eff = max(7.0, vin - gain * sum(abs(torque_prev)))`，gain 0-0.2 V/(N·m) 采样。
    本工具只借形式，**gain 在本板未辨识，禁止套 0-0.2**。

本板权威：血缘 fanhao §2（10A 电源 + 16-18AWG 短粗线 + XT30/60 +
  1000-2200uF 输入电容 + 主板 USB-C 独立供电）；robotd 电压链 1Hz 采样 +
  `BATTERY_EMA_ALPHA=0.1`（~10s EMA，见 `md_power_blackbox.py` 头部）。

输出：`power_sag_plan.json`；在役 7.20/7.50V 阈值标定前不动。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parents[2]
SCH_TXT_REL = ".workbuddy/evidence/charlse_imupwr_sch.txt"
BLACKBOX_SUMMARY = "/var/log/md-power-blackbox/last_boot.json"
BLACKBOX_FRAMES = "/var/log/md-power-blackbox/frames.jsonl"
V_MIN = 7.0
V_SOFT = 7.50
V_HARD = 7.20
EMA_ALPHA = 0.1
EMA_HZ = 1.0

HARDWARE_TIERS = {
    "charlse_IMU_PWR_v1_1": {
        "source": "Microduck_hardware/PCB_Project/IMU&PWR_v1_1_SCH.pdf p1",
        "source_txt": SCH_TXT_REL,
        "servo_spec": "HD-1910-C001, 2S 7.4V nominal / 8.4V full, 8.4V max",
        "upstream_fuse_A": 5.0,
        "bulk_cap": "C9 470 uF / 25 V",
        "parts": ["Q1 AOD4185 (reverse polarity)", "D3 B5819W", "D4 SBR15U30SP5-13",
                  "D1 SMF12A (12V TVS)", "F2 MF-NSMF020X-2", "U4 HT7533-1 (3.3V LDO)",
                  "A2007 rated 4A per branch", "Zero local 5V regulation", "1 Mbps half-duplex TTL"],
        "measurement_note": "满电、急停时测舵机端回馈尖峰",
        "status": "DOCUMENTED_NOT_BOARD_TESTED",
    },
    "fanhao_bloodline_section2": {
        "source": "replica/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md §2",
        "supply_A": 10.0,
        "wiring": "16-18 AWG short thick leads, XT30/XT60",
        "bulk_cap": "1000-2200 uF at input",
        "extra": "主板 USB-C 独立供电作 A/B 对照",
        "observed_failure": "行走/起身电流尖峰致整板塌压；末次舵机读数 ~3.9V vs robotd 7.33V（1Hz EMA）",
        "status": "BLOODLINE_RECOMMENDED_NOT_YET_APPLIED_ON_BOARD",
    },
}


def sag_model(vin: float, torque_sum_abs: float, gain: float | None, vmin: float = V_MIN):
    """压降模型；gain=None 时返回 UNIDENTIFIED，禁止默认套用外部 0-0.2。"""
    if gain is None:
        return {"status": "UNIDENTIFIED", "reason": "board gain not identified; external 0-0.2 forbidden"}
    if gain < 0 or torque_sum_abs < 0 or vin <= 0:
        raise ValueError("inputs must be non-negative")
    raw = vin - gain * torque_sum_abs
    return {"status": "OK", "v_eff": max(vmin, raw), "clamped": raw < vmin, "raw": raw}


def ema_resolvability(delta_v: float, alpha: float = EMA_ALPHA, hz: float = EMA_HZ,
                      sag_ms: float = 50.0):
    """1Hz EMA 对几十 ms 塌压的可分辨性（定量证明黑匣子不能作塌压判据）。"""
    if not (0 < alpha <= 1 and hz > 0 and sag_ms >= 0 and delta_v >= 0):
        raise ValueError("invalid EMA parameters")
    period_ms = 1000.0 / hz
    p_hit = min(1.0, sag_ms / period_ms)
    max_observed_drop = alpha * delta_v            # 命中采样瞬间的最大 EMA 下探
    expected_drop = p_hit * max_observed_drop      # 随机相位的期望下探
    tau_s = 1.0 / (alpha * hz)                     # 指数恢复时间常数
    recover_90_s = math.log(10.0) / (alpha * hz)   # 恢复到 10% 残余所需时间
    return {
        "alpha": alpha, "sample_hz": hz, "sag_ms": sag_ms, "true_sag_v": delta_v,
        "sample_period_ms": period_ms, "hit_probability": p_hit,
        "max_observed_ema_drop_v": max_observed_drop,
        "expected_observed_ema_drop_v": expected_drop,
        "recovery_tau_s": tau_s, "recover_to_10pct_s": recover_90_s,
    }


def required_true_sag_for_ema(observed_drop_v: float, alpha: float = EMA_ALPHA):
    """命中采样前提下，EMA 下探 d 反推的真实塌压幅度（仅供定性下界）。"""
    return observed_drop_v / alpha


def identify_gain(frames: list[dict]):
    """从黑匣子帧辨识 gain；缺真实力矩/电流字段时明确 UNIDENTIFIED。"""
    cols = set()
    for fr in frames[:50]:
        cols.update(fr.keys())
    torque_keys = [k for k in ("torque_nm", "torques", "motor_torque", "current_a", "motor_current")
                   if k in cols]
    if not torque_keys:
        return {"status": "UNIDENTIFIED", "observed_columns": sorted(cols),
                "required_columns": ["ema_volts", "torque_nm or current_a"],
                "reason": "blackbox has ema_volts + joints only; no torque/current, no raw bus voltage"}
    return {"status": "HAS_SOURCE_COLUMNS", "torque_keys": torque_keys,
            "note": "still requires raw (non-EMA) voltage and per-servo torque to fit"}


def abcd_plan():
    return {
        "A_baseline": "现状：电池 + 现有线束，仅记录（不做新物理动作）",
        "B_capacitor": "输入端并 1000-2200uF / 16-25V（对照 charlse C9 470uF/25V 低一档）",
        "C_supply": "10A 电源 + 16-18AWG 短粗线 + XT30/60（对照 charlse 5A 保险丝档）",
        "D_combined": "B+C + 主板 USB-C 独立供电；示波器同时看 BATT_IN / 5V_PRE_IDEAL / 主板5V 下降沿",
        "threshold_policy": "A/B/C/D 完成且下降沿幅度/时长实测前，在役 7.20/7.50V 与 CPU 阈值不动",
        "safety_boundary": "autonomous=false；不做新的物理姿态试探；黑匣子仅只读",
    }


def plan_dict():
    txt = WS / SCH_TXT_REL
    return {
        "schema": "md-power-sag-plan-v1",
        "hardware_tiers": HARDWARE_TIERS,
        "sch_txt_sha16": hashlib.sha256(txt.read_bytes()).hexdigest()[:16] if txt.is_file() else None,
        "sag_model": {"formula": "max(7.0, vin - gain * sum(abs(torque_prev)))",
                      "borrowed_from": "Microduck_mjlab/src/mjlab/actuator/servo_bam/Feetech/README.md:9-17",
                      "gain": None, "gain_status": "UNIDENTIFIED_FOR_BOARD"},
        "ema_resolvability_2v_50ms": ema_resolvability(2.0, sag_ms=50.0),
        "ema_invert_0p1v": required_true_sag_for_ema(0.1),
        "abcd": abcd_plan(),
        "in_service_thresholds": {"V_SOFT": V_SOFT, "V_HARD": V_HARD, "action": "UNCHANGED"},
    }


def board_read():
    import md_body_explore_fetch as f
    cli = f.connect()
    try:
        cmd = ("cat %s; echo; echo '=== TAIL ==='; tail -3 %s; echo '=== LINES ==='; wc -l %s"
               % (BLACKBOX_SUMMARY, BLACKBOX_FRAMES, BLACKBOX_FRAMES))
        rc, out, err = f.run(cli, cmd, timeout=30)
        if rc != 0:
            return {"ok": False, "rc": rc, "err": err[:400]}
        head, tail = out.split("=== TAIL ===", 1)
        summary = json.loads(head.strip())
        frames = []
        for line in tail.strip().splitlines():
            if line.startswith("=== LINES ==="):
                break
            try:
                frames.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return {"ok": True, "summary": summary, "tail_frames": frames,
                "gain": identify_gain(frames), "abcd": abcd_plan()}
    finally:
        cli.close()


def selftest():
    checks = []
    ck = lambda name, ok, detail="": checks.append({"name": name, "ok": bool(ok), "detail": detail})
    p = plan_dict()
    ck("two_hardware_tiers", set(p["hardware_tiers"]) ==
       {"charlse_IMU_PWR_v1_1", "fanhao_bloodline_section2"})
    ck("charlse_parts_complete", all(x in " ".join(p["hardware_tiers"]["charlse_IMU_PWR_v1_1"]["parts"])
                                     for x in ("AOD4185", "B5819W", "SBR15U30SP5-13", "SMF12A")))
    ck("fanhao_cap_range", "1000-2200" in p["hardware_tiers"]["fanhao_bloodline_section2"]["bulk_cap"])
    ck("gain_unidentified", sag_model(8.0, 5.0, None)["status"] == "UNIDENTIFIED")
    r1 = sag_model(8.0, 10.0, 0.05)
    r2 = sag_model(8.0, 20.0, 0.05)
    ck("sag_monotonic", r1["v_eff"] > r2["v_eff"], "%.3f > %.3f" % (r1["v_eff"], r2["v_eff"]))
    ck("sag_floor_clamp", sag_model(8.0, 100.0, 0.05)["v_eff"] == V_MIN)
    ck("negative_zero_gain", sag_model(7.9, 99.0, 0.0)["v_eff"] == 7.9)
    e = ema_resolvability(2.0, sag_ms=50.0)
    ck("ema_50ms_hit_prob", abs(e["hit_probability"] - 0.05) < 1e-9)
    ck("ema_max_drop_0p2v", abs(e["max_observed_ema_drop_v"] - 0.2) < 1e-9)
    ck("ema_tau_10s", abs(e["recovery_tau_s"] - 10.0) < 1e-9)
    ck("ema_invert_0p1_to_1v", abs(required_true_sag_for_ema(0.1) - 1.0) < 1e-9)
    ck("identify_gain_no_torque", identify_gain([{"ema_volts": 7.5, "joints": [0.0] * 15}])["status"] == "UNIDENTIFIED")
    ck("threshold_unchanged", p["in_service_thresholds"]["action"] == "UNCHANGED")
    tiers = [k for k in p["abcd"] if k[:2] in ("A_", "B_", "C_", "D_")]
    ck("abcd_four_tiers", len(tiers) == 4 and "threshold_policy" in p["abcd"]
       and "safety_boundary" in p["abcd"])
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--board-read", action="store_true")
    ap.add_argument("--out", default=str(HERE.parent / "power_sag_plan.json"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        checks = selftest()
        ok = sum(1 for c in checks if c["ok"])
        if args.json:
            print(json.dumps({"ok": ok == len(checks), "passed": ok, "total": len(checks),
                              "checks": checks}, ensure_ascii=False, indent=2))
        else:
            for c in checks:
                print("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"]))
            print("%d/%d" % (ok, len(checks)))
        return 0 if ok == len(checks) else 1
    if args.plan:
        p = plan_dict()
        Path(args.out).write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
        print("PLAN_WRITTEN", args.out)
        return 0
    if args.board_read:
        print(json.dumps(board_read(), ensure_ascii=False, indent=2))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
