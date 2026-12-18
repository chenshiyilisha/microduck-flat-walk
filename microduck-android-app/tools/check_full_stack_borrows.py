#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全方位借鉴机制参考模型跨链守卫（stdlib-only，2026-12-18）。

锁死"借鉴不越界"六条链（与 check_borrowed_mechanisms.py 同纪律，覆盖面扩到全项目）：
  1. 来源标注：SOURCE 点名多源 + 现场标定，防外部工程值被当本项目定值。
  2. 五类机制具名存在 + 关键结构锚点（单一权限/latch/COMMIT/Keystore/Noise/IQM）。
  3. 阈值参数化：机型数值只以 REF_ 常量或调用方传入存在；判定式不写死外部数值。
  4. ResearchCriteria 五条新判据标 SOURCE_ONLY，不冒充 ON_DEVICE。
  5. CoreSelfTest 真接入 selftest + 负对照 + 无恒真占位。
  6. 模块级负对照密度：selftest 中"负对照:"命名断言 ≥ 12 条。

判据：结构化 token + 元负对照（改坏必红），不锁具体展示文案。
用法：
    python tools/check_full_stack_borrows.py
    python tools/check_full_stack_borrows.py --selftest
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PATHS = {
    "model": BASE / "core/src/main/kotlin/io/microduck/app/core/FullStackBorrows.kt",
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
    m = s["model"]
    crit = s["criteria"]
    st = s["selftest"]

    # 1) 来源标注：多源 + 现场标定。
    if "rsl_rl" not in m or "现场标定" not in m or "Noise" not in m:
        errs.append("来源标注缺失：未点名一手多源/现场标定（阈值恐被误当本机定值）")

    # 2) 五类机制具名 + 关键结构锚点。
    structures = {
        "A-teleop": ("object TeleopSafety", "current == requester",
                     "authority == Authority.ESTOP", "nowMs - lastCmdAtMs >= timeoutMs"),
        "B-ota": ("object OtaGovernance", "!committed && bootAttempts >= limit",
                  "targetCode > currentCode", "!validator.isNullOrBlank() && supportsRange",
                  "authorizationOnExpire"),
        "C-terminal": ("object TerminalSafety", "KEYSTORE_EXPORT_PROHIBITED",
                       "fun scrollbackAllowed(alternateScreen: Boolean): Boolean = !alternateScreen",
                       "clampCsiParam", "oscStringAllowed"),
        "D-handshake": ("object HandshakeDiscipline", "!decryptOk || !dhOk",
                        "n in 0 until REF_NONCE_MAX && n !in seen", "nonceAfterRekey(n: Long): Long = n",
                        "ephemeralReusable"),
        "E-training": ("object TrainingEvidence", "maxByOrNull { it.successRate }",
                       "core.sum() / core.size", "requiredDistance * 0.5", "deployVerdict"),
    }
    for name, toks in structures.items():
        for tok in toks:
            if tok not in m:
                errs.append(f"机制 {name} 缺结构锚点：{tok}")

    # 3) 关键判定式不得写死外部机型数值（应由 cfg/REF_ 传入）。
    for fn, bad in (
        ("fun inModeSwitchLock", r"nowMs - switchedAtMs >= 150\b"),
        ("fun versionGate", r"targetCode > 12\b"),
        ("fun authWindowExpired", r"nowMs - authAtMs >= 30000\b"),
    ):
        i = m.find(fn)
        if i >= 0 and re.search(bad, m[i:i + 260]):
            errs.append(f"{fn} 判定式写死外部数值（应参数化/REF_）")

    # 4) ResearchCriteria 五条新判据必须 SOURCE_ONLY。
    blocks = re.findall(
        r"Criterion\(\s*\"([^\"]*)\"(.*?Verifiability\.\w+\))", crit, flags=re.S)
    anchors = ("遥操作单一权限", "OTA 已安装", "终端凭证分级", "配网握手状态机", "训练选点证据纪律")
    new_blocks = [(name, body) for name, body in blocks if any(a in name for a in anchors)]
    if len(new_blocks) < 5:
        errs.append(f"全栈借鉴判据少于 5 条（实际 {len(new_blocks)}）")
    for name, body in new_blocks:
        if "Verifiability.SOURCE_ONLY" not in body:
            errs.append(f"全栈借鉴判据未标 SOURCE_ONLY：{name}")

    # 5) CoreSelfTest 真接入 + 负对照 + 无恒真占位。
    if "testFullStackBorrows()" not in st:
        errs.append("CoreSelfTest 未注册 testFullStackBorrows")
    if "FullStackBorrows.selftest()" not in st:
        errs.append("CoreSelfTest 未真跑 FullStackBorrows.selftest")
    if "全栈借鉴自检无恒真占位" not in st or 'contains("占位")' not in st:
        errs.append("缺全栈恒真占位负对照守卫")
    if "全栈机制类存在" not in st:
        errs.append("缺五类机制存在性负对照")

    # 6) 负对照密度（防只绿不红）。
    n_neg = m.count("负对照:")
    if n_neg < 12:
        errs.append(f"全栈借鉴负对照不足 12 条（实际 {n_neg}）")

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
    ck("负对照:单一权限判定被删必红",
       bool(check(variant("model", "current == requester", "true"))))
    ck("负对照:latch 急停被删必红",
       bool(check(variant("model", "authority == Authority.ESTOP", "false"))))
    ck("负对照:OTA COMMIT 回退被删必红",
       bool(check(variant("model", "!committed && bootAttempts >= limit", "false"))))
    ck("负对照:Noise 重放防护被删必红",
       bool(check(variant("model", "n in 0 until REF_NONCE_MAX && n !in seen", "true"))))
    ck("负对照:Keystore 分级被删必红",
       bool(check(variant("model", "KEYSTORE_EXPORT_PROHIBITED", "SOFTWARE_PASSPHRASE"))))
    ck("负对照:IQM 被删必红",
       bool(check(variant("model", "core.sum() / core.size", "scores.sum() / scores.size"))))
    ck("负对照:借鉴判据升格 ON_DEVICE 必红",
       bool(check(variant("criteria", "Verifiability.SOURCE_ONLY", "Verifiability.ON_DEVICE"))))
    ck("负对照:未注册 core 自检必红",
       bool(check(variant("selftest", "testFullStackBorrows()", "testNothing()"))))
    ck("负对照:删恒真占位守卫必红",
       bool(check(variant("selftest", "全栈借鉴自检无恒真占位", "全栈借鉴自检XYZ"))))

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
    print("FULL_STACK_BORROWS_LINK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
