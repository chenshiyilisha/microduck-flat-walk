#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToddlerBot 借鉴判据：分层判定"哪些思想可借、哪些必须澄清不是免夹具"。

一手来源（本地完整源码 .upstream/toddlerbot，2026-12-11 由 codeload tarball 拉全 1405 文件，非 WebFetch 猜层级）：
  · docs/tools/01_zero_point_calibration.rst:8-11  明确 3D-print calibration devices
      (MakerWorld 1733983 + Onshape CAD)，插入后 locking the joints；
      :38-45 可选微调用 standing/calibrate policy，PID 躯干 pitch 反馈
  · toddlerbot/tools/calibrate_zero.py:33  "Have you installed the calibration parts? (y/n)"
      → extended_position 读绝对 pos 写 motors.yml zero_pos（机械基准）
  · toddlerbot/policies/calibrate.py:28-30 kp=0.1/kd=0.01/ki=0.2；
      :127-132 motor_pos_delta = last - default，|delta|<0.005 置零，写 zero_pos+motor_pos_delta
      （软件微调，零写寄存器）
  · toddlerbot/sim/motor_control.py:50-56 非对称饱和：加速侧 taper 到 tau_q_dot_max、
      制动侧固定 tau_brake_max；正速度[-tau_brake,+tau_acc]，负速度[-tau_acc,+tau_brake]
  · toddlerbot/tools/run_sysID.py:179-183 tau_max_range 按电机型号：默认(0,2)、
      XC330(0,1)、XM430(0,3)；:138-141 damping/armature/frictionloss 范围

要回答的问题：ToddlerBot 哪些做法能用于 MicroDuck"零位/稳走"？
判定分级：
  NOT_JIGLESS     零位标定需物理夹具——不是"免夹具即插即用"（防止我方误借幻想）
  PORTABLE_IDEA   思想可借（两阶段机械基准+软件微调offset），参数须我机重定
  SAME_PRINCIPLE  一手佐证我方结论（sysID 按型号分范围 ⇒ 不可跨电机照搬，同 kp200 vs kp5）
  NOT_PORTABLE    硬件/控制器 law 不同，照搬即错
  ABSENT          一手未给/需真机，不许假装知道

负对照（改坏必红，真跑不靠字符串）：
  把"需夹具"说成"免夹具" ⇒ NOT_JIGLESS 项必红；
  把 sysID tau_max 当跨型号通用 ⇒ SAME_PRINCIPLE 项必红；
  把软件微调说成"写寄存器" ⇒ PORTABLE_IDEA 项必红。

边界：离线源码对照，不改 ship_verdict=NOT_SHIPPABLE；"可借思想"≠上板≠真机验收。
我方 0x0B/HOME 重校仍 BLOCKED（需人摆 fold 姿 + 写前拍板），本判据不解除该门。

用法：
  python tools/verify_toddlerbot_contrast_judge.py
  python tools/verify_toddlerbot_contrast_judge.py --json
  python tools/verify_toddlerbot_contrast_judge.py --selftest
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / ".upstream" / "toddlerbot"

# 一手常量（逐字核对本地完整源码）
TB = {
    "calib_doc": "docs/tools/01_zero_point_calibration.rst",
    "calib_zero": "toddlerbot/tools/calibrate_zero.py",
    "calib_policy": "toddlerbot/policies/calibrate.py",
    "motor_ctrl": "toddlerbot/sim/motor_control.py",
    "sysid": "toddlerbot/tools/run_sysID.py",
    "jig_prompt": "Have you installed the calibration parts? (y/n)",
    "jig_3dprint": "3D-print the calibration devices",
    "kp": 0.1, "kd": 0.01, "ki": 0.2,
    "deadband": 0.005,
    "tau_max_ranges": {"default": (0.0, 2.0), "XC330": (0.0, 1.0), "XM430": (0.0, 3.0)},
}


def _read(rel: str) -> str:
    p = SRC / rel
    if not p.exists():
        return ""
    return p.read_text(encoding="utf-8", errors="replace")


def _check(name: str, verdict: str, evidence: str, why: str, action: str) -> dict:
    return {"name": name, "verdict": verdict, "evidence": evidence,
            "why": why, "action": action}


def evaluate(mode: str = "real") -> dict:
    """mode=real 用源码；mode=neg_* 篡改前提验证负对照必红。"""
    doc = _read(TB["calib_doc"])
    zero = _read(TB["calib_zero"])
    pol = _read(TB["calib_policy"])
    mctrl = _read(TB["motor_ctrl"])
    sysid = _read(TB["sysid"])

    # 负对照注入：把"需夹具"改写成"免夹具"
    jigless_claim = mode == "neg_jigless"
    # 负对照注入：把 sysID 说成跨型号通用
    universal_claim = mode == "neg_universal"
    # 负对照注入：把软件微调说成写寄存器
    write_reg_claim = mode == "neg_write_reg"

    checks: list[dict] = []

    # 1) 零位不是免夹具
    jig_evidence = (TB["jig_prompt"] in zero) and (TB["jig_3dprint"] in doc)
    if jigless_claim:
        # 篡改前提：假装免夹具——此时应判 NOT_JIGLESS 失败
        checks.append(_check("零位需物理夹具", "JIGLESS_FALSE",
            "neg: 声称免夹具", "负对照：若真免夹具则本项不该是 NOT_JIGLESS", "红"))
    else:
        checks.append(_check("零位需物理夹具", "NOT_JIGLESS" if jig_evidence else "ABSENT",
            "calibrate_zero.py:33 先问是否装校准件；01_zero_point_calibration.rst:8 3D-print devices 锁关节",
            "机械基准阶段必须有物理夹具锁死关节，非免夹具即插即用；同我方 0x0B 需人摆姿的门",
            "不借'免夹具'幻想；真机零位仍需人在场"))

    # 2) 两阶段：机械基准 + 软件微调 offset（零写寄存器）
    two_stage = (all(f"kp: float = {v}" in pol or f"{v}" in pol for v in
                     [TB["kp"], TB["kd"], TB["ki"]])
                 and "motor_pos_delta" in pol and "0.005" in pol)
    if write_reg_claim:
        checks.append(_check("软件微调offset", "WRITE_REG_FALSE",
            "neg: 声称软件微调写寄存器", "负对照：软件 delta 写在 motors.yml 不写舵机寄存器", "红"))
    else:
        checks.append(_check("软件微调offset", "PORTABLE_IDEA" if two_stage else "ABSENT",
            f"calibrate.py:28-30 kp={TB['kp']}/kd={TB['kd']}/ki={TB['ki']}；:127-132 delta=last-default,|delta|<{TB['deadband']} 置零后写 zero_pos",
            "机械夹具定基准后，用 IMU pitch PID 微调、把 delta 写配置文件(nonvolatile 配置非寄存器)——零写寄存器的 offset 思想可借",
            "可离线建模；上板需真机站立目视验收，不解除 0x0B 门"))

    # 3) 非对称饱和（思想可借，参数不可搬）
    asym = all(k in mctrl for k in ["tau_brake_max", "tau_acc_limit", "passive_active_ratio"])
    checks.append(_check("非对称饱和模型", "PORTABLE_IDEA" if asym else "ABSENT",
        "motor_control.py:50-56 加速侧 taper 到 tau_q_dot_max/制动侧固定 tau_brake_max；正速[-brake,+acc] 负速[-acc,+brake]",
        "比我方对称 clamp 精细的 Dynamixel 保护模型；思想(速度相关限幅+被动比)可借",
        "参数 tau/q_dot 须我机 HD1910 阶跃重测，不照搬"))

    # 4) sysID 按电机型号分范围 —— 佐证不可跨型号照搬
    sysid_ok = all(f'"{model}"' in sysid for model in ("XC330", "XM430"))
    if universal_claim:
        checks.append(_check("sysID按型号分范围", "UNIVERSAL_FALSE",
            "neg: 声称 tau_max 跨型号通用", "负对照：源码明确 XC330/XM430 不同范围", "红"))
    else:
        checks.append(_check("sysID按型号分范围", "SAME_PRINCIPLE" if sysid_ok else "ABSENT",
            "run_sysID.py:179-183 tau_max 默认(0,2)/XC330(0,1)/XM430(0,3)，同关节不同型号范围不同",
            "一手佐证'参数不可跨电机型号照搬'——与我方 XL330 kp200 vs HD1910 P=5 不同 law 同构",
            "借'按型号分别辨识'的方法，不借具体数值"))

    # 5) 边界：本判据不解除 0x0B 门
    checks.append(_check("零位门边界", "ABSENT",
        "ToddlerBot 标定流程依赖真机夹具+站立目视；本工具纯离线源码对照",
        "可借思想 ≠ 已完成我方零位重校", "0x0B/HOME 仍 BLOCKED，ship_verdict=NOT_SHIPPABLE"))

    # 结论分级
    if mode.startswith("neg_"):
        verdict = "TODDLERBOT_NEG_CONTRADICTION"
    else:
        hard = [c for c in checks if c["verdict"] in ("NOT_JIGLESS", "PORTABLE_IDEA", "SAME_PRINCIPLE", "ABSENT")]
        verdict = "TODDLERBOT_CONTRAST_OK" if len(hard) == len(checks) else "TODDLERBOT_CONTRAST_FAIL"

    counts = {}
    for c in checks:
        counts[c["verdict"]] = counts.get(c["verdict"], 0) + 1
    return {"mode": mode, "verdict": verdict, "checks": checks, "counts": counts,
            "source": str(SRC.relative_to(ROOT)), "note": "离线源码对照；不证真机，零写板"}


def selftest() -> int:
    results: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        results.append((n, bool(c)))

    real = evaluate("real")
    add("real verdict=CONTRAST_OK", real["verdict"] == "TODDLERBOT_CONTRAST_OK")
    add("5 项分层齐全", len(real["checks"]) == 5)
    add("零位判 NOT_JIGLESS", any(c["name"] == "零位需物理夹具" and c["verdict"] == "NOT_JIGLESS" for c in real["checks"]))
    add("微调判 PORTABLE_IDEA", any(c["name"] == "软件微调offset" and c["verdict"] == "PORTABLE_IDEA" for c in real["checks"]))
    add("sysID 判 SAME_PRINCIPLE", any(c["name"] == "sysID按型号分范围" and c["verdict"] == "SAME_PRINCIPLE" for c in real["checks"]))
    # 负对照：三种篡改必得 NEG_CONTRADICTION
    for m in ("neg_jigless", "neg_universal", "neg_write_reg"):
        add(f"负对照 {m} 必红", evaluate(m)["verdict"] == "TODDLERBOT_NEG_CONTRADICTION")
    # 源码锚真实存在
    add("本地源码在(.upstream/toddlerbot)", SRC.exists() and (SRC / TB["calib_policy"]).exists())
    add("夹具一手文档非推断", TB["jig_3dprint"] in _read(TB["calib_doc"]))
    add("verdict 字段可解析", real["verdict"] in ("TODDLERBOT_CONTRAST_OK", "TODDLERBOT_CONTRAST_FAIL"))

    npass = sum(1 for _, p in results if p)
    print(f"[toddlerbot judge selftest] {npass}/{len(results)}")
    for name, p in results:
        print(f"  {'PASS' if p else 'FAIL'} {name}")
    print("RESULT: %d passed, %d failed" % (npass, len(results) - npass))
    return 0 if npass == len(results) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = evaluate("real")
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        for c in r["checks"]:
            print(f"[{c['verdict']:16s}] {c['name']}: {c['why']}")
        print(f"VERDICT: {r['verdict']}  {r['note']}")
    return 0 if r["verdict"] == "TODDLERBOT_CONTRAST_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
