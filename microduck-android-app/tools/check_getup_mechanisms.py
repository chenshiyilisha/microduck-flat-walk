#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动起身机制参考模型跨链守卫（stdlib-only，2026-12-18）。

锁死五条链（防"参考模型自检全绿"被误读为本板真机已起身成功）：
  1. 来源标注：SOURCE 点名官方源码 + TurinTech 未合并/仿真 + 现场标定。
  2. 四类机制具名存在 + 关键结构锚点（跨plant/1s判据/看门狗latch/蒸馏门控+课程）。
  3. 阈值参数化：REF_ 外部工程值，判定式不写死 92%/1000ms/3rad/s 为本机定值。
  4. ResearchCriteria 四条起身判据标 SOURCE_ONLY，不冒充 ON_DEVICE。
  5. CoreSelfTest 真接入 selftest + 负对照 + 无恒真占位 + 四类具名断言。

判据：结构化 token + 元负对照（改坏必红），不锁展示文案。
用法：
    python tools/check_getup_mechanisms.py
    python tools/check_getup_mechanisms.py --selftest
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PATHS = {
    "model": BASE / "core/src/main/kotlin/io/microduck/app/core/GetUpMechanisms.kt",
    "criteria": BASE / "core/src/main/kotlin/io/microduck/app/core/ResearchCriteria.kt",
    "selftest": BASE / "core/src/test/kotlin/io/microduck/app/core/CoreSelfTest.kt",
}


def load(srcs: dict[str, str] | None = None) -> dict[str, str]:
    if srcs is not None:
        return srcs
    out: dict[str, str] = {}
    for k, p in PATHS.items():
        if not p.is_file():
            raise FileNotFoundError(k)
        out[k] = p.read_text(encoding="utf-8")
    return out


def check(srcs: dict[str, str] | None = None) -> list[str]:
    s = load(srcs)
    errs: list[str] = []
    m, crit, st = s["model"], s["criteria"], s["selftest"]

    # 1) 来源标注：一手源码 + 未合并/仿真 + 现场标定。
    for tok in ("safety.rs", "standup_env_cfg", "TurinTech", "未合并", "现场标定", "跨 plant"):
        if tok not in m:
            errs.append(f"来源标注缺 {tok}（防外部工程值被当本机定值）")

    # 2) 四类机制具名 + 关键结构锚点。
    structures = {
        "A-跨plant": ("object GetUpMechanisms", "enum class Plant", "claim.source != target",
                   "r < 0.0 || r > 1.0"),
        "B-1s判据": ("upForAWhile(", "sec * 1000.0 >= holdMs.toDouble()",
                  "if (ordered.first().fallen) return 0.0"),
        "C-看门狗": ("enum class Verdict", "Verdict.GAVE_UP -> verdict",
                  "attempts + 1 >= t.maxAttempts", "canAutoRetry"),
        "D-蒸馏课程": ("cloneExpertAllowed(", "abs(angRateRadS) < ceilingRadS",
                   "faceUpFromStage", "RESET_POSES"),
    }
    for name, toks in structures.items():
        for tok in toks:
            if tok not in m:
                errs.append(f"起身机制 {name} 缺结构锚点：{tok}")

    # 3) 判定式不得写死外部机型数值为本项目定值（应由 REF_/调用方传入）。
    for fn, bad in (
        ("fun claimRate", r"== 0\.92"),
        ("fun upForAWhile", r">= 1000\b"),
        ("fun cloneExpertAllowed", r"< 3\.0\b"),
    ):
        i = m.find(fn)
        if i >= 0 and re.search(bad, m[i:i + 320]):
            errs.append(f"{fn} 写死外部数值（应 REF_/参数化）")

    # 4) ResearchCriteria 四条起身判据必须 SOURCE_ONLY。
    blocks = re.findall(r"Criterion\(\s*\"([^\"]*)\"(.*?Verifiability\.\w+\))", crit, flags=re.S)
    anchors = ("起身跨plant", "起身up-for-a-while", "起身自愈看门狗", "起身蒸馏门控")
    new_blocks = [(n, b) for n, b in blocks if any(a in n for a in anchors)]
    if len(new_blocks) < 4:
        errs.append(f"起身借鉴判据少于 4 条（实际 {len(new_blocks)}）")
    for name, body in new_blocks:
        if "Verifiability.SOURCE_ONLY" not in body:
            errs.append(f"起身判据未标 SOURCE_ONLY：{name}")
    if any("Verifiability.ON_DEVICE" in b for _, b in new_blocks):
        errs.append("起身判据不得升格 ON_DEVICE（本板未做物理起身验证）")

    # 5) CoreSelfTest 真接入 + 负对照 + 无恒真占位 + 四类具名断言。
    if "testGetUpMechanisms()" not in st:
        errs.append("CoreSelfTest 未注册 testGetUpMechanisms")
    if "GetUpMechanisms.selftest()" not in st:
        errs.append("CoreSelfTest 未真跑 GetUpMechanisms.selftest")
    if "起身机制自检无恒真占位" not in st or 'contains("占位")' not in st:
        errs.append("缺起身恒真占位负对照守卫")
    for anchor in ("跨plant:", "起身:", "看门狗:", "蒸馏:", "课程:"):
        if f'"{anchor}"' not in st:
            errs.append(f"缺起身机制类具名断言：{anchor}")

    # 6) 负对照密度（防只绿不红）。
    n_neg = m.count("负对照:")
    if n_neg < 12:
        errs.append(f"起身机制负对照不足 12 条（实际 {n_neg}）")

    return errs


def selftest() -> int:
    trials: list[tuple[str, bool]] = []

    def ck(name: str, ok: bool) -> None:
        trials.append((name, ok))

    base = load()
    ck("正对照:原始源码全绿", not check(base))

    def variant(key: str, old: str, new: str) -> dict[str, str]:
        d = dict(base)
        d[key] = d[key].replace(old, new)
        return d

    ck("负对照:删现场标定标注必红",
       bool(check(variant("model", "现场标定", "已验收"))))
    ck("负对照:跨plant闸门被删必红",
       bool(check(variant("model", "claim.source != target", "false"))))
    ck("负对照:1s连续判据被删必红",
       bool(check(variant("model", "sec * 1000.0 >= holdMs.toDouble()", "true"))))
    ck("负对照:GAVE_UP latch 被删必红",
       bool(check(variant("model", "Verdict.GAVE_UP -> verdict", "Verdict.GAVE_UP -> Verdict.WAITING"))))
    ck("负对照:蒸馏低角速度门控被删必红",
       bool(check(variant("model", "abs(angRateRadS) < ceilingRadS", "true"))))
    ck("负对照:起身判据升格 ON_DEVICE 必红",
       bool(check(variant("criteria", "Verifiability.SOURCE_ONLY", "Verifiability.ON_DEVICE"))))
    ck("负对照:未注册 core 自检必红",
       bool(check(variant("selftest", "testGetUpMechanisms()", "testNothing()"))))
    ck("负对照:删恒真占位守卫必红",
       bool(check(variant("selftest", "起身机制自检无恒真占位", "起身机制自检XYZ"))))

    for name, ok in trials:
        print(("  PASS  " if ok else "  FAIL  ") + name)
    failed = sum(1 for _, ok in trials if not ok)
    print(f"SELFTEST {len(trials) - failed}/{len(trials)} passed")
    return 0 if failed == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    try:
        errs = check()
    except FileNotFoundError as e:
        print(f"SOURCE_MISSING {e}")
        return 2
    if errs:
        for e in errs:
            print("FAIL " + e)
        return 1
    print("GETUP_MECHANISMS_LINK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
