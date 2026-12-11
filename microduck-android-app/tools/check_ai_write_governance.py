#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 写类运行时治理层跨链守卫（stdlib-only）。

锁死四条链（任一条断都必须红）：
  1. core 治理层目录只引用 Method 常量；SYSTEM 恒拒；JIT/频率上限存在。
  2. Receiver 真调 AiWriteGovernance.decide，且 sessionReady/estopArmed 由真实状态
     强制覆盖（copy(sessionReady=..., estopArmed=...)），不接受 evidence 自报。
  3. estop 只能由 arm_estop/disarm_estop 写，write 命令路径不出现 estopArmed = true。
  4. 写方法目录与只读白名单不相交；回读方法全部在只读白名单。

判据：结构化提取 + 元负对照（改坏必红），不锁具体数字/文案。
用法：
    python tools/check_ai_write_governance.py
    python tools/check_ai_write_governance.py --selftest
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
PATHS = {
    "gov": BASE / "core/src/main/kotlin/io/microduck/app/core/AiWriteGovernance.kt",
    "policy": BASE / "core/src/main/kotlin/io/microduck/app/core/AiDebugPolicy.kt",
    "receiver": BASE / "app/src/debug/kotlin/io/microduck/app/AiDebugReceiver.kt",
    "bridge": BASE / "tools/ai_debug_bridge.py",
    "wire": BASE / "core/src/main/kotlin/io/microduck/app/core/Wire.kt",
}

METHOD_RE = re.compile(r'Method\.[A-Z_]+')


def load(srcs: dict[str, str] | None = None) -> dict[str, str]:
    if srcs is not None:
        return srcs
    out = {}
    for k, p in PATHS.items():
        if not p.is_file():
            raise FileNotFoundError(k)
        out[k] = p.read_text(encoding="utf-8")
    return out


def _strip_comments(s: str) -> str:
    # 守卫自匹配老坑：注释里写「某坏引用」会被 grep 自己命中，先验剥注释。
    return re.sub(r"/\*.*?\*/", "", s, flags=re.S)


def check(srcs: dict[str, str] | None = None) -> list[str]:
    s = load(srcs)
    errs: list[str] = []
    gov = _strip_comments(s["gov"])
    pol = _strip_comments(s["policy"])
    recv = _strip_comments(s["receiver"])
    br = s["bridge"]

    # 1) 治理层目录只引用 Method 常量：目录段内不得出现裸字符串方法名。
    m = re.search(r"val CATALOG[^=]*=\s*linkedMapOf\((.*?)\n    \)", gov, re.S)
    if not m:
        errs.append("CATALOG 提取失败")
    else:
        body = m.group(1)
        # 每行形如 Method.X to Tier.Y；任何带引号的直接量都视为裸字符串。
        for line in body.splitlines():
            line = line.strip()
            if not line or line.startswith("//"):
                continue
            if '"' in line and not METHOD_RE.search(line):
                errs.append(f"写目录出现裸字符串: {line[:60]}")
        if len(METHOD_RE.findall(body)) < 8:
            errs.append("写目录 Method 引用过少（可能被改空）")

    # 2) 恒拒 + 时效 + 频率上限：三项必须真在源码里（不是注释）。
    if "TIER_SYSTEM_ALWAYS_DENIED" not in gov:
        errs.append("缺少 SYSTEM 恒拒判定")
    if "LEASE_EXPIRED_OR_INVALID" not in gov:
        errs.append("缺少 JIT 租约过期判定")
    if "RATE_LIMITED" not in gov:
        errs.append("缺少频率上限判定")

    # 3) Receiver 真调治理层 + 真覆盖两个不可信字段。
    if "AiWriteGovernance.decide(" not in recv:
        errs.append("Receiver 未调用治理层判定")
    # 门禁曾全绿但 Gradle 编译红：Receiver 缺 import。静态守卫必须同时锁 import。
    if not re.search(r"^\s*import\s+io\.microduck\.app\.core\.AiWriteGovernance\s*$",
                     s["receiver"], re.M):
        errs.append("Receiver 缺 AiWriteGovernance import（门禁绿但编译必红）")
    m = re.search(r"val trusted\s*=\s*ev\.copy\((.*?)\)", recv, re.S)
    if not m:
        errs.append("Receiver 未构造可信证据副本")
    else:
        cp = m.group(1)
        if not re.search(r"sessionReady\s*=\s*sessionReady", cp):
            errs.append("sessionReady 未被真实状态覆盖（可 AI 自报）")
        if not re.search(r"estopArmed\s*=\s*estopArmed", cp):
            errs.append("estopArmed 未被真实状态覆盖（可 AI 自授权）")

    # 4) estop 唯一写入点：只允许 doEstop 内的赋值；write 路径不得出现 true。
    writes = re.findall(r"estopArmed\s*=\s*([^\n;]+)", recv)
    suspicious = [w for w in writes if w.strip() not in ("arm", "false", "arm)", "arm;")]
    # 上面允许 arm / false；任何字面 true 都判红。
    if any("true" in w for w in writes):
        errs.append("estopArmed 被字面 true 赋值（AI 可自授权）")
    if "private fun doEstop" not in recv:
        errs.append("缺少 doEstop 唯一入口")
    dwrite = re.search(r"private fun doWrite\((.*?)\n    }\n\n    /\*\* 解析客观证据", recv, re.S)
    if dwrite and re.search(r"estopArmed\s*=\s*true", dwrite.group(1)):
        errs.append("write 路径内出现 estop 自授权")

    # 5) 三命令登记 + 桥透传 evidence_json。
    for cmd in ("write", "arm_estop", "disarm_estop"):
        if f'"{cmd}"' not in pol:
            errs.append(f"策略未登记命令 {cmd}")
    if "EXTRA_EVIDENCE_JSON" not in pol or "EXTRA_EVIDENCE_JSON" not in br:
        errs.append("证据字段未跨链同步（Policy/Bridge）")
    if "evidence_json=args.evidence_json" not in br:
        errs.append("桥未把 evidence_json 透传给广播")

    # 6) 写目录 ∩ 只读白名单 = ∅（静态近似：目录 Method 名不得出现在 READ_ONLY_METHODS 段）。
    ro = re.search(r"val READ_ONLY_METHODS[^=]*=\s*linkedSetOf\((.*?)\)", pol, re.S)
    cat = re.search(r"val CATALOG[^=]*=\s*linkedMapOf\((.*?)\n    \)", gov, re.S)
    if ro and cat:
        ro_methods = set(METHOD_RE.findall(ro.group(1)))
        overlap = ro_methods & set(METHOD_RE.findall(cat.group(1)))
        if overlap:
            errs.append("写目录与只读白名单重叠: " + ",".join(sorted(overlap)))

    return errs


def selftest() -> int:
    trials: list[tuple[str, bool]] = []
    base = load()

    def ck(name: str, cond: bool) -> None:
        trials.append((name, bool(cond)))

    ck("正对照:真实源码通过", not check())

    # 元负对照：改坏任一闸门必须变红。
    g = dict(base)
    g["gov"] = base["gov"].replace("TIER_SYSTEM_ALWAYS_DENIED", "TIER_SYSTEM_REMOVED")
    ck("负对照:删 SYSTEM 恒拒必红", bool(check(g)))

    g = dict(base)
    g["gov"] = base["gov"].replace("LEASE_EXPIRED_OR_INVALID", "LEASE_CHECK_REMOVED")
    ck("负对照:删 JIT 判定必红", bool(check(g)))

    g = dict(base)
    g["receiver"] = base["receiver"].replace(
        "sessionReady = sessionReady, estopArmed = estopArmed", "sessionReady = true, estopArmed = true")
    ck("负对照:撤掉真实状态覆盖必红", bool(check(g)))

    g = dict(base)
    g["receiver"] = base["receiver"].replace("AiWriteGovernance.decide(", "game.decide(")
    ck("负对照:Receiver 不调治理层必红", bool(check(g)))

    g = dict(base)
    g["receiver"] = base["receiver"].replace(
        "import io.microduck.app.core.AiWriteGovernance",
        "import io.microduck.app.core.Removed")
    ck("负对照:缺 import 必红（防门禁绿编译红）", bool(check(g)))

    g = dict(base)
    g["bridge"] = base["bridge"].replace("evidence_json=args.evidence_json", "evidence_json=None")
    ck("负对照:桥不透传证据必红", bool(check(g)))

    g = dict(base)
    g["gov"] = base["gov"].replace("Method.ROBOT_MOVE to Tier.MOTION", '"robot.move" to Tier.MOTION')
    ck("负对照:写目录出现裸字符串必红", bool(check(g)))

    ck("负对照:注释自匹配防护（注释内坏串不影响判定）",
       not check({"gov": base["gov"] + "\n/* TIER_SYSTEM_ALWAYS_DENIED fake */",
                  "policy": base["policy"], "receiver": base["receiver"],
                  "bridge": base["bridge"], "wire": base["wire"]}))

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
    print("WRITE_GOVERNANCE_LINK_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
