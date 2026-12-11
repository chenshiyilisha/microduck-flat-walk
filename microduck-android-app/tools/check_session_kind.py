#!/usr/bin/env python3
"""守卫：SessionHolder.kind 必须是 RobotRepository 快照的只读委托（单一真源）。

背景（2026-12-03 真机）：kind=MOCK 但 UI=BLE、BLE RPC 读到真实板子。
根因是 SessionHolder.kind 独立 @Volatile var 且全项目零写入，永远 "MOCK"。
真值只在 RobotRepository.snapshot().kind（connectWith 时 transport.kind.name）。

铁律：UNKNOWN 不降级成具体值。无会话时 kind 必须是 "—"（快照初始值），
不是 "MOCK"——否则没连板也显示演示夹具，误导调试。

用法：
  python tools/check_session_kind.py             # 查真实源码
  python tools/check_session_kind.py --selftest  # 改坏负对照，必须全红
"""
import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOLDER = ROOT / "app/src/main/kotlin/io/microduck/app/SessionHolder.kt"
REPO = ROOT / "core/src/main/kotlin/io/microduck/app/core/RobotRepository.kt"


def load():
    return {"holder": HOLDER.read_text(encoding="utf-8"),
            "repo": REPO.read_text(encoding="utf-8")}


def check(srcs):
    h, r = srcs["holder"], srcs["repo"]
    errs = []

    def need(cond, msg):
        if not cond:
            errs.append(msg)

    # 1) kind 必须是 val + getter（只读委托），不能是可写 @Volatile var
    decl = re.search(r"\b(val|var)\s+kind\s*:", h)
    need(decl is not None, "SessionHolder 缺 kind 声明")
    if decl:
        need(decl.group(1) == "val", "kind 被改回可写 var（双真源回潮）")
    need("get() = robotRepository?.snapshot()?.kind" in h,
         "kind 未委托 RobotRepository 快照")
    need('?:"—"' in h or '?: "—"' in h,
         "无会话时 kind 未回落 '—'（会冒充 MOCK）")

    # 2) 不得有独立写入点（真源分叉）
    # 先剥注释：文档里写「`SessionHolder.kind=MOCK` 但 UI=BLE」会自匹配，
    # 这是 2026-12-02/03 反复踩过的静态守卫坑。
    def strip_comments(s):
        return re.sub(r"^\s*\*.*$", "", s, flags=re.M)
    writes = re.findall(r"SessionHolder\.kind\s*=", strip_comments(h + r))
    need(not writes, "发现 SessionHolder.kind 写入点（应只读委托）")

    # 3) 真源侧仍在 connectWith 里按 transport.kind.name 设置
    need("kind = transport.kind.name" in r,
         "RobotRepository 不再按 transport.kind.name 更新 kind（真值丢失）")
    need('kind = "—"' in r,
         "RobotRepository 初始 kind 不再是 '—'（UNKNOWN 被降级）")

    return errs


TRIALS = [
    ("var 回潮", lambda s: {**s, "holder": s["holder"].replace(
        "val kind: String get()", "var kind: String get()")}),
    ("去掉委托", lambda s: {**s, "holder": s["holder"].replace(
        "get() = robotRepository?.snapshot()?.kind ?: \"—\"", "\"MOCK\"")}),
    ("去掉 UNKNOWN 回落", lambda s: {**s, "holder": s["holder"].replace(
        '?: "—"', '?: "MOCK"')}),
    ("真源写入丢失", lambda s: {**s, "repo": s["repo"].replace(
        "kind = transport.kind.name", "kind = \"MOCK\"")}),
    ("初始 UNKNOWN 丢失", lambda s: {**s, "repo": s["repo"].replace(
        'kind = "—"', 'kind = "MOCK"')}),
]


def meta_negative_control():
    base = load()
    errs = []
    for name, patch in TRIALS:
        variant = patch(base)
        if not check(variant):
            errs.append(f"负对照未变红: {name}")
    return errs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        errs = meta_negative_control()
        print(f"SELFTEST: {len(TRIALS) - len(errs)}/{len(TRIALS)} passed")
        for e in errs:
            print("FAIL:", e)
        return 0 if not errs else 1
    errs = check(load())
    if errs:
        for e in errs:
            print("FAIL:", e)
        return 1
    print("SESSION_KIND_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
