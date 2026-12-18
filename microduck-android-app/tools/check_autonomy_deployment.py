#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
真机部署三项能力（自动起身 / 自主决策 / 自动避障）部署侧判据跨链守卫（stdlib-only，2026-12-18）。

锁死六条链（防「参考模型自检全绿」被误读为本板已部署成功）：
  1. 来源标注：SOURCE 点名 UniReLo/Nav2 collision_monitor/PX4/现场标定/SOURCE_ONLY。
  2. 三大类机制具名 + 关键结构锚点。
  3. 阈值参数化：REF_ 外部工程值 + null 不可判定；判定式不写死外部数值为本项目定值。
  4. ResearchCriteria 三条部署判据标 SOURCE_ONLY，不冒充 ON_DEVICE。
  5. CoreSelfTest 真接入 selftest + 负对照 + 无恒真占位 + 四类具名断言。
  6. 负对照密度（改坏必红）。

判据：结构化 token + 元负对照，不锁展示文案。
用法：
    python tools/check_autonomy_deployment.py
    python tools/check_autonomy_deployment.py --selftest
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PATHS = {
    "model": BASE / "core/src/main/kotlin/io/microduck/app/core/AutonomyDeployment.kt",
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

    # 1) 来源标注：一手出处 + 现场标定 + SOURCE_ONLY。
    for tok in ("UniReLo", "collision_monitor", "PX4", "GuideWalk",
                "NavRL++", "现场标定", "SOURCE_ONLY", "yaw-diagnosis.json"):
        if tok not in m:
            errs.append(f"来源标注缺 {tok}（防外部工程值被当本机定值）")

    # 2) 三大类机制具名 + 关键结构锚点。
    structures = {
        "A-起身部署": ("object AutonomyDeployment", "fun ttsSuccessfulOnly",
                    "fun ttfSecondaryFallOnly", "fun uprightGate", "fun mayRetry",
                    "enum class Recoverability", "fun estopSafeWhenHumanNear"),
        "B-自主决策": ("enum class BrainLayer", "fun preemptionAllowed",
                    "fun batteryLevel", "fun lostLinkStage",
                    "fun mostSevere", "fun hysteresis", "fun bondAlive",
                    "fun blackboardResetOnPreempt"),
        "C-自动避障": ("enum class CollisionAction", "fun mostAggressive",
                    "fun brakeDistanceM", "fun velocityPolygonCovered",
                    "fun exclusionFailSafe", "fun sourceExpired",
                    "fun bipedObstacleState", "fun sim2realNecessaryPerturbations",
                    # 2026-12-18 yawΔ=-149° 硬门：转向前必须证明航向受控。
                    "fun headingControllable", "fun steerOrDegrade",
                    "fun bipedObstacleWithHeading"),
    }
    for name, toks in structures.items():
        for tok in toks:
            if tok not in m:
                errs.append(f"{name} 缺结构锚点：{tok}")

    # 3) 阈值参数化 + null 不可判定：判定式不写死外部数值为本项目定值。
    for tok in ("const val REF_", "return null", "isFinite()"):
        if tok not in m:
            errs.append(f"缺参数化/不可判定锚点：{tok}")
    for fn, bad in (
        ("fun brakeDistanceM", r"return 0\.16\b"),
        ("fun batteryLevel", r"<= 7\.2\b"),
        ("fun uprightGate", r">= 1\.0\b"),
    ):
        i = m.find(fn)
        if i >= 0 and re.search(bad, m[i:i + 360]):
            errs.append(f"{fn} 写死外部数值（应 REF_/参数化）")

    # 4) ResearchCriteria 三条部署判据必须 SOURCE_ONLY。
    blocks = re.findall(r"Criterion\(\s*\"([^\"]*)\"(.*?Verifiability\.\w+\))", crit, flags=re.S)
    anchors = ("起身部署统计口径", "自主决策部署分级", "自动避障部署安全层")
    new_blocks = [(n, b) for n, b in blocks if any(a in n for a in anchors)]
    if len(new_blocks) < 3:
        errs.append(f"部署借鉴判据少于 3 条（实际 {len(new_blocks)}）")
    for name, body in new_blocks:
        if "Verifiability.SOURCE_ONLY" not in body:
            errs.append(f"部署判据未标 SOURCE_ONLY：{name}")
    if any("Verifiability.ON_DEVICE" in b for _, b in new_blocks):
        errs.append("部署判据不得升格 ON_DEVICE（本板未做物理部署验证）")

    # 5) CoreSelfTest 真接入 + 负对照 + 无恒真占位 + 四类具名断言。
    if "testAutonomyDeployment()" not in st:
        errs.append("CoreSelfTest 未注册 testAutonomyDeployment")
    if "AutonomyDeployment.selftest()" not in st:
        errs.append("CoreSelfTest 未真跑 AutonomyDeployment.selftest")
    if "部署机制自检无恒真占位" not in st or 'contains("占位")' not in st:
        errs.append("缺部署恒真占位负对照守卫")
    for anchor in ("起身:", "决策:", "避障:", "通用:"):
        if f'"{anchor}"' not in st:
            errs.append(f"缺部署机制类具名断言：{anchor}")

    # 6) 负对照密度（防只绿不红）。
    n_neg = m.count("负对照:")
    if n_neg < 3:
        errs.append(f"部署机制负对照不足 3 条（实际 {n_neg}）")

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
    ck("负对照:TTS只统计成功样本闸门被删必红",
       bool(check(variant("model", "fun ttsSuccessfulOnly", "fun ttsAll"))))
    ck("负对照:避障制动区结构被删必红",
       bool(check(variant("model", "fun brakeDistanceM", "fun brakeFixed"))))
    ck("负对照:航向硬门被删必红",
       bool(check(variant("model", "fun headingControllable", "fun headingIgnored"))))
    ck("负对照:转向降级被删必红",
       bool(check(variant("model", "fun steerOrDegrade", "fun steerAlways"))))
    ck("负对照:自主决策失联分段被删必红",
       bool(check(variant("model", "fun lostLinkStage", "fun lostLinkNow"))))
    ck("负对照:部署判据升格 ON_DEVICE 必红",
       bool(check(variant("criteria", "Verifiability.SOURCE_ONLY", "Verifiability.ON_DEVICE"))))
    ck("负对照:未注册 core 自检必红",
       bool(check(variant("selftest", "testAutonomyDeployment()", "testNothing()"))))
    ck("负对照:删恒真占位守卫必红",
       bool(check(variant("selftest", "部署机制自检无恒真占位", "部署机制自检XYZ"))))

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
    print("AUTONOMY_DEPLOYMENT_LINK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
