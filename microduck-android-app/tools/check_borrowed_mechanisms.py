#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
外部借鉴机制参考模型跨链守卫（stdlib-only）。

背景：7 仓调研后从 wonderduck/lerobot 借鉴了 4 处机制**骨架**（零代码拷贝），
落 `core/.../BorrowedMechanisms.kt`。本 Gate 锁死"借鉴不越界"的五条链：

  1. 来源标注：SOURCE 必须点名 wonderduck + 现场标定，防误当本项目定值。
  2. 阈值参数化：机型数值只以 REF_ 常量或调用方传入存在，不得写死成项目定值。
  3. 四机制具名存在 + 关键结构（arm 门控/ġz 恒等式/断连续性/NaN 拒绝）。
  4. ResearchCriteria 把借鉴点标为 SOURCE_ONLY，不冒充 ON_DEVICE。
  5. CoreSelfTest 真跑 selftest 且带负对照（恒真占位断言被挡）。

判据：结构化 token + 元负对照（改坏必红），不锁具体展示文案。
用法：
    python tools/check_borrowed_mechanisms.py
    python tools/check_borrowed_mechanisms.py --selftest
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PATHS = {
    "borrowed": BASE / "core/src/main/kotlin/io/microduck/app/core/BorrowedMechanisms.kt",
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
    b = s["borrowed"]
    crit = s["criteria"]
    st = s["selftest"]

    # 1) 来源标注：外部机型 + 现场标定，防把 REF_ 当本项目定值。
    if "Hiwonder/wonderduck" not in b or "现场标定" not in b:
        errs.append("来源标注缺失：未点名 wonderduck/现场标定（阈值恐被误当本机定值）")
    if "REF_STAND_GZ" not in b or "REF_STAND_RATE" not in b:
        errs.append("站位阈值未以 REF_ 前缀参数化")

    # 2) 四机制具名 + 关键结构（逐条对应一手 fall.rs/safety.rs/low_voltage.rs）。
    structures = {
        "fall": ("object FallPredictor", "-(wx * gy - wy * gx)",
                 "uprightForMs + dtMs", "fallingForMs + dtMs"),
        "timing": ("object ExecutionTiming", "ru_utime",
                   "involuntaryCtx + s.minFaults + s.majFaults", "Cause.UNKNOWN"),
        "lowvolt": ("object LowVoltage", "volts.isFinite() && volts > 0.0",
                    "nowMs - streak.lastMs > cfg.gapMs", "warningActive"),
        "safety": ("object SafetyClamp", "v.isFinite()", "coerceIn", "maxDelta"),
    }
    for name, toks in structures.items():
        for tok in toks:
            if tok not in b:
                errs.append(f"机制 {name} 缺结构锚点：{tok}")

    # 3) 机型的工程阈值只能出现在 REF_ 或 FallConfig 默认值注释区，不得写进判定表达式当定值。
    #    负向检查：判定函数里若出现裸 -0.90/-0.5 字面量即视为写死（这些值应由 cfg 传入）。
    for fn in ("fun observeArmed", "fun observeUnarmed"):
        i = b.find(fn)
        if i >= 0:
            body = b[i:i + 900]
            if re.search(r"[<>]\s*=?\s*-?0\.(90|5)\b", body):
                errs.append(f"{fn} 判定式出现写死的机型阈值（应由 cfg 传入）")

    # 4) ResearchCriteria 借鉴点必须 SOURCE_ONLY，且不得整段升格为 ON_DEVICE。
    #    判据是多行 Criterion(...) 块，必须按块取到闭合括号再验状态（逐行会假红）。
    blocks = re.findall(
        r"Criterion\(\s*\"([^\"]*)\"(.*?Verifiability\.\w+\))", crit, flags=re.S)
    borrowed = [(name, body) for name, body in blocks if "借鉴" in name]
    if len(borrowed) < 4:
        errs.append(f"借鉴判据少于 4 条（实际 {len(borrowed)}）")
    for name, body in borrowed:
        if "Verifiability.SOURCE_ONLY" not in body:
            errs.append(f"借鉴判据未标 SOURCE_ONLY：{name}")

    # 5) CoreSelfTest 真接入 + 负对照 + 无恒真占位。
    if "testBorrowedMechanisms()" not in st:
        errs.append("CoreSelfTest 未注册 testBorrowedMechanisms")
    if "BorrowedMechanisms.selftest()" not in st:
        errs.append("CoreSelfTest 未真跑 BorrowedMechanisms.selftest")
    if "借鉴自检无恒真占位" not in st or 'contains("占位")' not in st:
        errs.append("缺恒真占位负对照守卫")

    # 6) 模块级负对照：selftest 里每条正向断言都应配至少一条"负对照"命名（防只绿不红）。
    if b.count("负对照:") < 10:
        errs.append(f"借鉴机制负对照不足 10 条（实际 {b.count('负对照:')}）")

    return errs


def selftest() -> int:
    trials: list[tuple[str, bool]] = []
    def ck(name: str, ok: bool) -> None:
        trials.append((name, ok))

    base = load()
    ck("正对照:原始源码全绿", not check(base))

    # 篡改负对照：改坏任一链必红。
    def variant(key: str, old: str, new: str) -> dict[str, str]:
        d = dict(base)
        d[key] = d[key].replace(old, new)
        return d

    ck("负对照:去掉现场标定标注必红",
       bool(check(variant("borrowed", "现场标定", "已验收"))))
    ck("负对照:删 arm 门控必红",
       bool(check(variant("borrowed", "uprightForMs + dtMs", "uprightForMs"))))
    ck("负对照:删 NaN 拒绝必红",
       bool(check(variant("borrowed", "v.isFinite()", "true"))))
    ck("负对照:断连续性条件被删必红",
       bool(check(variant("borrowed", "nowMs - streak.lastMs > cfg.gapMs", "false"))))
    ck("负对照:借鉴判据升格 ON_DEVICE 必红",
       bool(check(variant("criteria", "Verifiability.SOURCE_ONLY", "Verifiability.ON_DEVICE"))))
    ck("负对照:判定式写死机型阈值必红",
       bool(check(variant("borrowed", "gz > cfg.tiltZ", "gz > -0.90"))))
    ck("负对照:未注册 core 自检必红",
       bool(check(variant("selftest", "testBorrowedMechanisms()", "testNothing()"))))
    ck("负对照:删恒真占位守卫必红",
       bool(check(variant("selftest", 'contains("占位")', 'contains("ZZZ")'))))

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
    print("BORROWED_MECHANISMS_LINK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
