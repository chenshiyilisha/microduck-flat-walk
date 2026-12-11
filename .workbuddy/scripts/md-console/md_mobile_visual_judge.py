#!/usr/bin/env python3
"""P5 手机视觉 token 结构判据：对 fanhao /m/mobile.css 一手源做静态结构断言。

一手出处：.upstream/studio-baseline/software/studio/web/m/mobile.css（2026-12-01 逐行核）
  - L93  线性图标统一笔宽：.m-tab svg { ... stroke-width: 1.7; ... }
  - L94-97 选中态顶部指示条：[aria-current="page"]::after { width:20px; height:3px; border-radius:2px }
  - L344-347 键值行 1px 分组 + tabular-nums：.m-kv { border-top:1px solid var(--line) } + .v { tabular-nums }
  - L7-27 三级文字 token --text/--text-2/--text-3 + tabbar 安全区变量

边界（一手借鉴核证 2026-11-19 §2 已判）：
  - 只做**结构断言**，不照抄 iOS 浅色卡片风到工具台（用户明确「不要那么多卡片块」，
    且本项目定性硬件监控台）。本判据证明"一手源长这样/我们没改坏锚点"，不证明工具台 UI 好看。
  - 每条判据绑完整正则（非裸子串），改坏必红；元负对照用篡改样本证明断言真在跑。
  - 不拷源码进基线；只读源文件。
零依赖标准库。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SOURCE = Path(".upstream/studio-baseline/software/studio/web/m/mobile.css")

# 每条：id → (说明, 完整模式)。模式取一手逐字结构，不用裸子串。
PATTERNS = {
    "icon_stroke": ("线性图标统一笔宽 1.7",
                    r"\.m-tab\s+svg\s*\{[^}]*stroke-width:\s*1\.7\s*;"),
    "selected_indicator": ("选中态顶部指示条 20×3 圆角",
                           r'\.m-tab\[aria-current="page"\]::after\s*\{[^}]*width:\s*20px[^}]*height:\s*3px[^}]*border-radius:\s*2px'),
    "kv_row_divider": ("键值行 1px 细线分组",
                       r"\.m-kv\s*\{[^}]*border-top:\s*1px\s+solid\s+var\(--line\)"),
    "kv_tabular": ("键值行等宽数字 tabular-nums",
                   r"\.m-kv\s+\.v\s*\{[^}]*font-variant-numeric:\s*tabular-nums"),
    "text_tokens": ("三级文字灰 token",
                    r"--text:\s*#[0-9A-Fa-f]{6}\s*;[\s\S]*--text-2:\s*#[0-9A-Fa-f]{6}\s*;[\s\S]*--text-3:\s*#[0-9A-Fa-f]{6}\s*;"),
    "safe_area": ("tabbar 安全区变量",
                  r"--tabbar-h:\s*\d+px\s*;[\s\S]*--safe-b:\s*env\(safe-area-inset-bottom"),
}


def judge_css(text: str, *, expect_present: bool = True) -> dict:
    """判读 CSS 文本：每条模式须命中（或 expect_present=False 时须全不命中）。"""
    results = {}
    for pid, (desc, pattern) in PATTERNS.items():
        found = bool(re.search(pattern, text))
        results[pid] = {"desc": desc, "found": found,
                        "ok": found if expect_present else not found}
    ok = all(r["ok"] for r in results.values())
    return {"verdict": "STRUCTURE_OK" if ok else "STRUCTURE_FAIL",
            "expect_present": expect_present,
            "results": results,
            "note": "一手源结构断言；不等于工具台 UI 采纳（禁照抄 iOS 卡片风）"}


def _selftest() -> int:
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    # 一手内联样本（逐字取 L7-27/93-97/344-347，仅做自检，不改基线文件）
    sample = """
:root{ --text: #1D1D1F; --text-2: #6E6E73; --text-3: #A1A1A6;
  --tabbar-h: 58px; --safe-b: env(safe-area-inset-bottom, 0px); }
.m-tab svg { width: 23px; height: 23px; stroke: currentColor; fill: none; stroke-width: 1.7; stroke-linecap: round; }
.m-tab[aria-current="page"] { color: var(--text); font-weight: 600; }
.m-tab[aria-current="page"]::after {
  content: ""; position: absolute; top: 5px; width: 20px; height: 3px; border-radius: 2px; background: var(--brand);
}
.m-kv { display: flex; padding: 11px 16px; font-size: 14px; border-top: 1px solid var(--line); }
.m-kv .v { color: var(--text); font-variant-numeric: tabular-nums; }
"""
    good = judge_css(sample)
    row("sample_all_present", good["verdict"], "STRUCTURE_OK")
    row("pattern_count", len(good["results"]), len(PATTERNS))

    # 元负对照 1：把笔宽改坏 → icon_stroke 必不命中
    tampered = sample.replace("stroke-width: 1.7", "stroke-width: 2.4")
    t1 = judge_css(tampered)
    row("neg_stroke_changed", t1["results"]["icon_stroke"]["found"], False)
    row("neg_stroke_verdict", t1["verdict"], "STRUCTURE_FAIL")
    # 元负对照 2：删指示条 block → selected_indicator 必不命中
    t2 = re.sub(r'\.m-tab\[aria-current="page"\]::after\s*\{[^}]*\}', '', sample)
    row("neg_indicator_removed", judge_css(t2)["results"]["selected_indicator"]["found"], False)
    # 元负对照 3：删 tabular-nums → kv_tabular 必不命中
    t3 = sample.replace("font-variant-numeric: tabular-nums", "font-variant-numeric: proportional-nums")
    row("neg_tabular_removed", judge_css(t3)["results"]["kv_tabular"]["found"], False)
    # 元负对照 4：分组线改 2px → kv_row_divider 必不命中
    t4 = sample.replace("border-top: 1px solid", "border-top: 2px solid")
    row("neg_divider_width", judge_css(t4)["results"]["kv_row_divider"]["found"], False)
    # 元负对照 5：expect_present=False 时，完好样本应判失败（证明断言方向真在比）
    row("meta_neg_inverted", judge_css(sample, expect_present=False)["verdict"], "STRUCTURE_FAIL")

    # 若基线文件在，顺带核对真实一手源仍满足（不写盘、不修改）
    if SOURCE.is_file():
        real = judge_css(SOURCE.read_text(encoding="utf-8"))
        row("baseline_still_matches", real["verdict"], "STRUCTURE_OK")

    ok = sum(g == ex for _, g, ex in rows)
    for name, got, ex in rows:
        print(f"  [{'ok' if got == ex else 'FAIL':4s}] {name:26s} expect={ex!s:18s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="P5 手机视觉 token 结构判据（fanhao mobile.css 静态断言）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("judge", help="判读一个 CSS 文件（默认一手基线 mobile.css）")
    p.add_argument("file", nargs="?", default=str(SOURCE))
    p.set_defaults(fn=lambda a: _cli(a))
    sub.add_parser("selftest", help="离线自检含元负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        return _selftest()
    return args.fn(args)


def _cli(a) -> int:
    path = Path(a.file)
    if not path.is_file():
        print(json.dumps({"verdict": "FAIL", "error": f"文件不存在：{path}"}, ensure_ascii=False))
        return 2
    out = judge_css(path.read_text(encoding="utf-8"))
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["verdict"] == "STRUCTURE_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
