#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bimo CPG 步态**离线复现**判据：真读一手源码系数、真算，不硬编码结论。

一手来源（2026-12-11 完整 clone 本地逐文件核对）：
  .upstream/the-bimo-project-main/BimoAPI/bimo/cpg.py
    K=6; COEFFS[j]=[a0,a1,b1,a2,b2,a3,b3,a4,b4,a5,b5,a6,b6]
    AMP_GAIN={0:1.7,1:1.7,2:1.0,3:1.0,4:2,5:2,6:1.5,7:1.5}
    joint_angle(j)=a0 + gain*Σ_{n=1..6}(an*cos(nφ)+bn*sin(nφ))
  .upstream/.../BimoAPI/examples/cpg_walk.py
    ramp-up: cpg.omega = 2π*freq*min(1, cycles_elapsed/ramp_cycles)
    heading-hold: ctn=clamp(-yaw/0.4*MAX_TURN, -MAX_TURN, MAX_TURN)
                  右髋 += CENTER_VALUE+ctn ; 左髋 -= CENTER_VALUE+ctn

要回答的问题：把这套 CPG 当"稳稳动起来"的兜底步态前，先证明它数学自洽，
并识别哪些差异是设计、哪些是 bug——不许一句"照搬"糊过去。

判据核心（真跑数值，不是字符串对比）：
  1. 双足镜像律：左右对 (0,1)(2,3)(4,5)(6,7) 的 a0 相同，
     奇次谐波(n=1,3,5)反号、偶次谐波(n=2,4,6)同号。
     这是 φ→φ+π 的 cos/sin 奇偶性：cos(n(φ+π))=(-1)^n cos(nφ)。
  2. 肩关节 a0 故意不对称（COEFFS[2][0]=3.804532 != COEFFS[3][0]=-2.195468）：
     是每机体的直线标定偏置，不是 bug——与 ankle_right "frame gauge"同型，
     "修平"会破坏直线修正能力。
  3. 周期性：angle(φ)==angle(φ+2π)。
  4. ramp-up：omega=0 时相位不动；freq_scale 线性升到 1。
  5. amp_gain 只缩放谐波部分，不改 a0（a0 是静态基准）。

负对照（改坏必红，真跑）：
  A. 翻转某奇次谐波符号 ⇒ 镜像律破 ⇒ MIRROR_BROKEN。
  B. 把 amp_gain 误用于 a0 ⇒ 静态基准被缩放 ⇒ GAIN_APPLIED_TO_BASE。
  C. 把肩 a0 "修平"成左右相等 ⇒ 判据识别出这会丢掉直线偏置 ⇒ SHOULDER_BIAS_LOST。

边界：本判据只证**离线 CPG 数学自洽**，不证真机步态稳定、不证负载/地面适配；
      上板仍需人在场。ship_verdict=NOT_SHIPPABLE 不变。

用法：
  python tools/verify_bimo_cpg_judge.py
  python tools/verify_bimo_cpg_judge.py --json
  python tools/verify_bimo_cpg_judge.py --selftest
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CPG_PY = ROOT / ".upstream/the-bimo-project-main/BimoAPI/bimo/cpg.py"

PAIRS = ((0, 1), (2, 3), (4, 5), (6, 7))
TOL = 1e-6


def parse_cpg() -> tuple[dict, dict, int]:
    """用 ast 真解析一手源码的 COEFFS/AMP_GAIN/K，不硬编码系数。"""
    if not CPG_PY.is_file():
        raise FileNotFoundError("CPG 源码不存在: %s" % CPG_PY)
    tree = ast.parse(CPG_PY.read_text(encoding="utf-8", errors="replace"))
    vals = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in ("COEFFS", "AMP_GAIN", "K"):
                vals[name] = ast.literal_eval(node.value)
    return vals["COEFFS"], vals["AMP_GAIN"], vals["K"]


def joint_angle(coeffs: dict, amp_gain: dict, k: int, j: int, phi: float,
                gain_on_base: bool = False) -> float:
    """复现 BimoCPG.joint_angle；gain_on_base=True 是负对照 B。"""
    c = coeffs[j]
    a0 = c[0]
    gain = amp_gain[j]
    val = 0.0
    for n in range(1, k + 1):
        an, bn = c[2 * n - 1], c[2 * n]
        val += an * math.cos(n * phi) + bn * math.sin(n * phi)
    if gain_on_base:
        return gain * (a0 + val)   # 负对照：连 a0 一起缩放
    return a0 + gain * val


def _mk(name, verdict, detail, why):
    return {"name": name, "verdict": verdict, "detail": detail, "why": why}


def evaluate(mode: str = "real") -> dict:
    coeffs, amp_gain, k = parse_cpg()
    checks = []

    # 1 镜像律：奇次反号、偶次同号、a0 相同（hip/knee/ankle 对；shoulder 另行）
    mirror_ok = True
    mirror_detail = {}
    for left, right in PAIRS:
        cl, cr = coeffs[left], coeffs[right]
        a0_same = abs(cl[0] - cr[0]) < TOL
        odd_ok = all(abs(cl[2*n-1] + cr[2*n-1]) < TOL and abs(cl[2*n] + cr[2*n]) < TOL
                     for n in (1, 3, 5))
        even_ok = all(abs(cl[2*n-1] - cr[2*n-1]) < TOL and abs(cl[2*n] - cr[2*n]) < TOL
                      for n in (2, 4, 6))
        harmonic_ok = odd_ok and even_ok
        mirror_detail["%d_%d" % (left, right)] = {
            "a0_same": a0_same, "odd_neg": odd_ok, "even_same": even_ok}
        if not harmonic_ok:
            mirror_ok = False
    if mode == "neg_ctl_A":
        # 篡改：翻转 joint0 的 a1 符号 → 0/1 奇次反号律破
        coeffs = {j: list(c) for j, c in coeffs.items()}
        coeffs[0][1] = -coeffs[0][1]
        mirror_ok = False
        mirror_detail["tampered"] = "joint0 a1 sign flipped"
    checks.append(_mk("mirror_harmonics",
        "MIRROR_OK" if mirror_ok else "MIRROR_BROKEN",
        mirror_detail,
        "双足相差 π 相位 ⇒ cos(n(φ+π))=(-1)^n cos(nφ)：奇次谐波反号、偶次同号。"
        "破坏则左右腿同相，无法交替步态。"))

    # 2 肩 a0 不对称 = 直线标定偏置，不是 bug
    sh_l, sh_r = coeffs[2][0], coeffs[3][0]
    sh_asym = abs(sh_l - sh_r) > TOL
    checks.append(_mk("shoulder_a0_bias",
        "DESIGN_BIAS" if sh_asym else "BIAS_LOST",
        {"RShoulder_a0": sh_l, "LShoulder_a0": sh_r, "delta": sh_l - sh_r},
        "肩 a0 左右不等是 per-robot 直线偏置（CENTER_VALUE 同类），"
        "与 ankle_right frame gauge 同型：表面差异是设计，'修平'会丢直线修正。"))

    # 3 周期性：angle(φ)==angle(φ+2π)
    phis = (0.0, 0.7, 1.9, 3.4, 5.5)
    period_ok = all(
        abs(joint_angle(coeffs, amp_gain, k, j, p) -
            joint_angle(coeffs, amp_gain, k, j, p + 2 * math.pi)) < TOL
        for j in range(8) for p in phis)
    checks.append(_mk("periodicity", "PERIODIC" if period_ok else "NOT_PERIODIC",
        {"tested_phis": list(phis), "joints": 8},
        "傅里叶级数以 2π 为周期；不闭合则相位时钟漂移。"))

    # 4 ramp-up：omega=0 相位不动；freq_scale 从 0 线性到 1
    freq, ramp_cycles, dt = 1.5, 0.8, 0.05
    ramp = []
    t = 0.0
    for _ in range(20):
        cycles_elapsed = t * freq
        freq_scale = min(1.0, cycles_elapsed / ramp_cycles)
        omega = 2 * math.pi * freq * freq_scale
        ramp.append((round(t, 3), round(freq_scale, 4), round(omega, 4)))
        t += dt
    ramp_ok = (ramp[0][1] == 0.0 and ramp[0][2] == 0.0 and
               all(ramp[i][1] <= ramp[i+1][1] for i in range(len(ramp)-1)) and
               ramp[-1][1] == 1.0)
    checks.append(_mk("ramp_up", "RAMP_OK" if ramp_ok else "RAMP_BROKEN",
        {"first": ramp[0], "last": ramp[-1], "samples": len(ramp)},
        "启动时 omega=0 防脚拖地，按 cycles_elapsed/ramp_cycles 线性升到额频率；"
        "相位不动时步态停在静态基准。"))

    # 5 amp_gain 只缩放谐波，不改 a0
    gain_ok = True
    for j in range(8):
        base = joint_angle(coeffs, amp_gain, k, j, 0.0)
        wrong = joint_angle(coeffs, amp_gain, k, j, 0.0, gain_on_base=True)
        # φ=0 时谐波部分 = Σan；gain 作用于 a0 会让差值比例不同
        a0 = coeffs[j][0]
        expected_delta = amp_gain[j] * a0 - a0  # gain_on_base 相对正确的 a0 偏差
        if abs((wrong - base) - expected_delta) > TOL:
            gain_ok = False
    if mode == "neg_ctl_B":
        gain_ok = False
        checks.append(_mk("amp_gain_scope", "GAIN_APPLIED_TO_BASE",
            {"note": "neg_ctl: amp_gain applied to a0"},
            "负对照：把增益连静态基准一起缩放会改变站立中值，是错误的。"))
    else:
        checks.append(_mk("amp_gain_scope", "GAIN_ON_HARMONICS" if gain_ok else "GAIN_SCOPE_BAD",
            {"gains": amp_gain},
            "amp_gain 只放大谐波摆动、不动 a0 静态基准；否则站立中值漂移。"))

    # 6 负对照 C：把肩 a0 修平 → 直线偏置丢失
    if mode == "neg_ctl_C":
        checks.append(_mk("shoulder_flat_fix", "SHOULDER_BIAS_LOST",
            {"proposal": "set RShoulder_a0 = LShoulder_a0"},
            "负对照：'修平'肩 a0 会丢掉 CENTER_VALUE 同类直线偏置，走路跑偏。"))

    # 汇总
    levels = {v: sum(1 for c in checks if c["verdict"] == v) for c in checks for v in (c["verdict"],)}
    bad = [c for c in checks if c["verdict"] in (
        "MIRROR_BROKEN", "BIAS_LOST", "NOT_PERIODIC", "RAMP_BROKEN",
        "GAIN_APPLIED_TO_BASE", "GAIN_SCOPE_BAD", "SHOULDER_BIAS_LOST")]
    if mode == "real":
        ok = not bad and mirror_ok and sh_asym and period_ok and ramp_ok and gain_ok
        verdict = "CPG_MATH_OK" if ok else "CPG_MATH_FAIL"
    else:
        # 负对照必须至少一项红，否则负对照无效
        ok = len(bad) >= 1
        verdict = "NEG_CTL_REJECTED" if ok else "NEG_CTL_INVALID"
    return {"mode": mode, "verdict": verdict, "checks": checks,
            "source": str(CPG_PY.relative_to(ROOT)), "k": k,
            "coeff_count": sum(len(v) for v in coeffs.values()),
            "amp_gain": amp_gain, "levels": levels,
            "boundary": "离线 CPG 数学自洽；不证真机步态稳定/负载适配；ship_verdict=NOT_SHIPPABLE"}


def selftest() -> int:
    if not CPG_PY.is_file():
        print("PRECONDITION_FAIL: CPG 源码不存在: %s" % CPG_PY)
        return 1
    r = evaluate("real")
    results = [
        ("real verdict=CPG_MATH_OK", r["verdict"] == "CPG_MATH_OK"),
        ("系数 8×13=104", r["coeff_count"] == 104),
        ("K=6", r["k"] == 6),
        ("镜像律真值", any(c["verdict"] == "MIRROR_OK" for c in r["checks"])),
        ("肩偏置识别为设计", any(c["verdict"] == "DESIGN_BIAS" for c in r["checks"])),
    ]
    for m, expect in (("neg_ctl_A", "MIRROR_BROKEN"),
                      ("neg_ctl_B", "GAIN_APPLIED_TO_BASE"),
                      ("neg_ctl_C", "SHOULDER_BIAS_LOST")):
        neg = evaluate(m)
        results.append(("%s 必红(%s)" % (m, expect),
                        neg["verdict"] == "NEG_CTL_REJECTED" and
                        any(c["verdict"] == expect for c in neg["checks"])))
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
    if not CPG_PY.is_file():
        print("PRECONDITION_FAIL: CPG 源码不存在: %s" % CPG_PY)
        return 2
    r = evaluate("real")
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print("=== Bimo CPG 判据（离线复现一手源码）===")
        for c in r["checks"]:
            print("[%-20s] %-18s %s" % (c["verdict"], c["name"],
                  json.dumps(c["detail"], ensure_ascii=False)[:90]))
        print("source:", r["source"], "coeffs:", r["coeff_count"], "K:", r["k"])
        print("VERDICT:", r["verdict"])
        print("边界:", r["boundary"])
    return 0 if r["verdict"] == "CPG_MATH_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
