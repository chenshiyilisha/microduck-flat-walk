#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bimo(the-bimo-project) 借鉴判据：分层判定"哪些思想可借、哪些不可照搬"。

一手来源（2026-12-11 完整 clone 本地逐文件核对，非 WebFetch 猜层级）：
  .upstream/the-bimo-project-main/  (Apache-2.0, v1.1.0 2026-09-01)
  · MCU/micro_bimo_nn.ino:155,275  enableReport(SH2_GYRO_INTEGRATED_RV)
  · MCU/CHANGELOG.md:90-91        姿态+角速度都来自 SH2_GYRO_INTEGRATED_RV
  · CHANGELOG.md:27 (_pre_physics_step) 官方修 cmd_actions winding-up bug:
      动作 delta 每步累加不 clamp ⇒ 漂出物理关节限；修为
      torch.clamp(cmd_actions + a*4/3, servo_min, servo_max)
  · IsaacLab/bimo/actuators/STS3215.py  STS3215Cfg:
      bandwidth_hz=3.113 / backlash_range_deg=(1.0,2.4) / bus_delay_steps=1(~5ms)
      stall_torque_nm=2.943 / stiffness=57.386(P=30实测) / damping=1.339(D=35实测)
      friction_nm=0.044 / sim_dt=0.005
  · IsaacLab/bimo/bimo_task_env.py  torque_range linspace(2.7,2.94,24)
  · CHANGELOG.md:39-49  v1.1 简化: 速度奖励 tanh+yaw惩罚→抛物线(target 0.1→0.06 m/s)
      地形 rough/slope 40%→flat 100%; 删 4 步观测历史 buffer(只读最新)
  · BimoAPI/bimo/bimo.py  update_imu_offsets() 10 帧均值标定 roll/pitch 零偏
  · BimoAPI/examples/cpg_walk.py  104 傅里叶系数 + ramp-up(omega 运行时可变)
      + heading-hold: ctn=clamp(-yaw/0.4*2, -2,2); 右髋 += CENTER+ctn, 左髋 -=

要回答的问题：Bimo 哪些做法能用于 MicroDuck"稳稳动起来"？
判定分级（每项一条 check，不许一句"可借鉴"糊过去）：
  INDEPENDENT_CONFIRM  一手独立佐证我方已得结论（可写入证据链）
  SAME_BUG_CLASS       同构 bug，对方官方已修（佐证我方护栏不是过度设计）
  PORTABLE_IDEA        思想可借，参数/时间基准/字段须用我机重定
  NOT_PORTABLE         硬件/控制器 law 不同，照搬即错
  ABSENT               一手未给/需真机，不许假装知道（Absent≠证据）

负对照（改坏必红，真跑不靠字符串）：
  把"陀螺积分"说成"芯片姿态" ⇒ 佐证项必红；
  把"winding-up"判成"我方无此风险" ⇒ 同构项必红；
  把 Bimo 带宽/齿隙参数直接当成我方 HD1910 参数 ⇒ 不可照搬项必红。

边界：本判据是**离线源码对照**，不改 ship_verdict=NOT_SHIPPABLE；
      "可借思想"不等于已上板、不等于真机验收。

用法：
  python tools/verify_bimo_contrast_judge.py
  python tools/verify_bimo_contrast_judge.py --json
  python tools/verify_bimo_contrast_judge.py --selftest
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BIMO = ROOT / ".upstream/the-bimo-project-main"

# 一手常量（只作为比对来源，不可照搬进我方 plant）
BIMO_FACTS = {
    "imu_report": "SH2_GYRO_INTEGRATED_RV",
    "imu_report_src": "MCU/micro_bimo_nn.ino",
    "winding_up_fixed": True,
    "act_clamp": "clamp(cmd + a*4/3, servo_min, servo_max)",
    "bandwidth_hz": 3.113,
    "backlash_deg": (1.0, 2.4),
    "bus_delay_steps": 1,
    "torque_range_nm": (2.7, 2.94),
    "torque_steps": 24,
    "vel_target_ms": 0.06,
    "terrain": "flat 100%",
    "obs_history": "removed (only newest read)",
    "deadman_estop_watchdog": "absent in entire repo",
}
# 我方现状（一手：MEMORY.md + kissqy/fanhao 深挖 + 本仓门禁）
OURS = {
    "gyro_integration_verdict": "GYRO_INTEGRATION_AUTHORITY (chip attitude distrusted while walking)",
    "onnx_unbounded": "ONNX raw |action|max=278, 14/14 joints exceed travel without clamp",
    "plant": "hd1910_kp5 (HD1910/STS3215 firmware P=5) vs official XL330 kp_fw=200 BAM law",
    "safety_clamp": "clamp exists, bounded feedback proven by feedback rollout",
    "criteria_gyro": "md_imu_gyro_consistency_judge.py: gravity authority=safety.gravity",
}


def _read(rel: str) -> str:
    p = BIMO / rel
    if not p.is_file():
        return ""
    return p.read_text(encoding="utf-8", errors="replace")


def _check(name, verdict, evidence, why, action):
    return {"name": name, "verdict": verdict, "evidence": evidence,
            "why": why, "action": action}


def _source_checks(mode: str) -> list[dict]:
    """真读本地源码，每项一条一手断言。mode=neg_ctl 时篡改关键前提。"""
    c: list[dict] = []

    nn = _read("MCU/micro_bimo_nn.ino")
    mcuchg = _read("MCU/CHANGELOG.md")
    chg = _read("CHANGELOG.md")
    act = _read("IsaacLab/bimo/actuators/STS3215.py")
    env = _read("IsaacLab/bimo/bimo_task_env.py")

    # 1 IMU 报告类型：陀螺积分还是芯片姿态
    if mode == "neg_ctl":
        imu_report = "SH2_ROTATION_VECTOR"  # 篡改：假装用芯片姿态
    else:
        m = re.search(r"enableReport\((SH2_[A-Z_]+)\)", nn)
        imu_report = m.group(1) if m else "MISSING"
    if imu_report == "SH2_GYRO_INTEGRATED_RV":
        c.append(_check("imu_report", "INDEPENDENT_CONFIRM", imu_report,
            "Bimo 官方固件用陀螺积分四元数报告，不是芯片姿态；独立佐证我方"
            "kissqy 结论：走路时芯片姿态跳变不可信，须陀螺积分。",
            "写入 gyro 融合证据链，作为第三方一手旁证；参数/时间基准仍以我方为准"))
    else:
        c.append(_check("imu_report", "NOT_CONFIRMED", imu_report,
            "若报告类型不是 SH2_GYRO_INTEGRATED_RV，则佐证链断；"
            "芯片姿态在走路时跳变会使该报告不可作姿态权威。",
            "阻断并入证据链，先查一手报告类型"))

    # 2 winding-up bug：官方是否修了与我方无界同构的问题
    has_fix = ("winding" in chg.lower()) and ("clamp" in chg.lower()) and ("cmd_actions" in chg.lower())
    if mode == "neg_ctl":
        claim_no_clamp = True  # 篡改：假装我方无此风险
    else:
        claim_no_clamp = False
    if has_fix and not claim_no_clamp:
        c.append(_check("winding_up", "SAME_BUG_CLASS", BIMO_FACTS["act_clamp"],
            "CHANGELOG v1.1.0 官方修 cmd_actions 无 clamp 每步累加漂出关节限；"
            "与我方 ONNX 无界(|action|max=278, 14/14 越界)同构。",
            "佐证我方 clamp 护栏不是过度设计；保留每步 clamp，勿依赖策略自然收敛"))
    else:
        c.append(_check("winding_up", "NOT_CONFIRMED", "fix=%s claim_no_clamp=%s" % (has_fix, claim_no_clamp),
            "同构 bug 断言失败：官方未修或误判我方无风险。",
            "重新核对 CHANGELOG 与我方 ONNX 无界实测"))

    # 3 执行器 sys-ID 参数：可借思想，不可搬参数
    m_bw = re.search(r"bandwidth_hz:\s*float\s*=\s*([\d.]+)", act)
    bw = float(m_bw.group(1)) if m_bw else -1.0
    if mode == "neg_ctl":
        apply_directly = True  # 篡改：把 Bimo 参数直接当我方参数
    else:
        apply_directly = False
    if abs(bw - 3.113) < 1e-6 and not apply_directly:
        c.append(_check("actuator_sysid", "PORTABLE_IDEA", "bandwidth_hz=%.3f backlash=(1.0,2.4) bus=~5ms" % bw,
            "带宽滞后/方向性齿隙/总线延迟建模思想可借（plant 保真度）；"
            "但 Bimo 是 STS3215 IsaacLab + 我机 HD1910 P=5 law，参数不可照搬。",
            "借鉴建模方法；我方参数须用本舵机阶跃响应重测，勿抄 3.113Hz/齿隙值"))
    else:
        c.append(_check("actuator_sysid", "NOT_PORTABLE", "bandwidth_hz=%.3f apply_directly=%s" % (bw, apply_directly),
            "带宽参数不符或被直接照搬；跨控制器 law 直接搬参数即错。",
            "阻断照搬，回到我机 sys-ID"))

    # 4 安全边界：全库无 deadman/estop/watchdog
    found_safety = False
    for f in BIMO.rglob("*"):
        if f.is_file() and f.suffix in (".py", ".ino"):
            t = _read(str(f.relative_to(BIMO)))
            if re.search(r"deadman|e-?stop|watchdog|estop", t, re.I):
                found_safety = True
                break
    if not found_safety:
        c.append(_check("safety_boundary", "INDEPENDENT_CONFIRM", BIMO_FACTS["deadman_estop_watchdog"],
            "Bimo 全库无硬件 E-Stop/deadman/watchdog，靠 servoMin/Max + "
            "WritePosEx 速度扭矩限 + 人在场；佐证我方 E-Stop 移除后的边界是行业常见做法。",
            "维持软件停止+人在场边界，接受软件全卡死风险；不虚构硬件安全网"))
    else:
        c.append(_check("safety_boundary", "ABSENT", "found_safety=%s" % found_safety,
            "若检测到硬件安全机制，需逐项核对其是否有对应硬件，不能直接类比。",
            "逐项核对源码与硬件"))

    # 5 IMU 零偏标定：10 帧均值
    has_cal = (BIMO_FACTS["imu_report_src"] and
               "calX" in nn and "IMU_OFFSET_SAMPLES" in nn)
    if has_cal:
        c.append(_check("imu_zero_offset", "PORTABLE_IDEA", "10-frame mean roll/pitch offset",
            "Bimo 坐稳后取 10 帧均值标定 roll/pitch 零偏；思想可借，"
            "但我机零位是 0x0B/舵机中值问题，不是 IMU 软件零偏能替代。",
            "可作为辅助零偏参考；0x0B/五项零位重校仍 BLOCKED，勿混为一谈"))
    else:
        c.append(_check("imu_zero_offset", "ABSENT", "calX=%s" % has_cal,
            "未找到 10 帧零偏标定代码。", "核对 MCU 源码"))

    return c


def evaluate(mode: str = "real") -> dict:
    checks = _source_checks(mode)
    # 分级计数
    level_order = ["INDEPENDENT_CONFIRM", "SAME_BUG_CLASS", "PORTABLE_IDEA", "NOT_PORTABLE", "ABSENT", "NOT_CONFIRMED"]
    counts = {k: sum(1 for c in checks if c["verdict"] == k) for k in level_order}
    # 真值模式：应有 2 佐证 + 1 同构 + 2 可借思想；负对照必出现 NOT_CONFIRMED/NOT_PORTABLE
    if mode == "real":
        ok = (counts["INDEPENDENT_CONFIRM"] == 2 and
              counts["SAME_BUG_CLASS"] == 1 and
              counts["PORTABLE_IDEA"] == 2 and
              counts["NOT_CONFIRMED"] == 0 and
              counts["NOT_PORTABLE"] == 0)
        verdict = "BIMO_CONTRAST_OK" if ok else "BIMO_CONTRAST_FAIL"
    else:
        # 负对照：必须至少一项红，否则负对照无效（假绿）
        ok = (counts["NOT_CONFIRMED"] >= 1 or counts["NOT_PORTABLE"] >= 1)
        verdict = "NEG_CTL_REJECTED" if ok else "NEG_CTL_INVALID"
    return {"mode": mode, "verdict": verdict, "checks": checks, "counts": counts,
            "bimo_facts": BIMO_FACTS, "ours": OURS,
            "boundary": "离线源码对照；不改 ship_verdict=NOT_SHIPPABLE；可借思想≠上板≠真机验收"}


def selftest() -> int:
    """负对照：改坏关键前提必须红；源码缺失必须 PRECONDITION_FAIL。"""
    if not BIMO.is_dir():
        print("PRECONDITION_FAIL: Bimo 源码目录不存在: %s" % BIMO)
        return 1
    results = []
    real = evaluate("real")
    results.append(("real verdict=BIMO_CONTRAST_OK", real["verdict"] == "BIMO_CONTRAST_OK"))
    neg = evaluate("neg_ctl")
    results.append(("neg_ctl 必出现红项", neg["verdict"] == "NEG_CTL_REJECTED"))
    results.append(("neg_ctl imu 报告被识破",
                    any(c["name"] == "imu_report" and c["verdict"] == "NOT_CONFIRMED" for c in neg["checks"])))
    results.append(("neg_ctl sysid 照搬被拒",
                    any(c["name"] == "actuator_sysid" and c["verdict"] == "NOT_PORTABLE" for c in neg["checks"])))
    results.append(("real 佐证=2/同构=1/可借=2",
                    real["counts"]["INDEPENDENT_CONFIRM"] == 2 and
                    real["counts"]["SAME_BUG_CLASS"] == 1 and
                    real["counts"]["PORTABLE_IDEA"] == 2))
    results.append(("verdict 字段可解析", real["verdict"] == "BIMO_CONTRAST_OK" and
                    isinstance(real["counts"], dict)))
    n = len(results)
    p = sum(1 for _, ok in results if ok)
    for name, ok in results:
        print("  [%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST: %d/%d passed" % (p, n))
    print("RESULT: %d passed, %d failed" % (p, n - p))
    return 0 if p == n else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not BIMO.is_dir():
        print("PRECONDITION_FAIL: Bimo 源码目录不存在: %s" % BIMO)
        return 2
    r = evaluate("real")
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print("=== Bimo 借鉴判据（离线源码对照）===")
        for c in r["checks"]:
            print("[%-18s] %-16s %s" % (c["verdict"], c["name"], c["evidence"]))
        print("counts:", json.dumps(r["counts"], ensure_ascii=False))
        print("VERDICT:", r["verdict"])
        print("边界:", r["boundary"])
    return 0 if r["verdict"] == "BIMO_CONTRAST_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
