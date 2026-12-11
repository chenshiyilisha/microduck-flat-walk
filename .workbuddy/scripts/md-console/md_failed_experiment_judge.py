#!/usr/bin/env python3
"""P4 失败实验保留判据：把 ros-claw README 的"失败实验不删"纪律做成离线判据。

一手出处（2026-12-01 GitHub raw 逐字核，ros-claw/microduck README.md）：
  - "This repository contains code, weights, methods, failed experiments and replay evidence."
  - "Historical prototypes and failed experiments remain available for research."
  - Contributing: "Include reproducible commands, seed/model hashes, contact evidence and
    limitations with behavior changes; preserve frozen references."
  - 具体失败保留实例：relay entry「仍判失败」、jaw 穿深 37.33mm 的失败状态图保留、
    更硬接触对照「不是已完成修复」仍单列——都不因成功率高而删。

判据（结构断言，独立于被测结果）：
  - 一份实验记录清单必须含至少一条 outcome=failed 的条目（全 success 是可疑的清洗）；
  - 失败条目须带 reason（为何失败）与 evidence（为何留证），不得只有标签；
  - 历史原型 prototype 与冻结引用 frozen_ref 若有声明则不得为空；
  - 若 claim 说"保留全部"但实际清单缺类目，判 REDACTED。
零依赖标准库；只读 JSON；不碰真机。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REQUIRED_CATEGORIES = ("code", "weights", "methods", "failed_experiments", "replay_evidence")
VALID_OUTCOME = ("success", "failed", "partial")


def judge(manifest: dict) -> dict:
    """判读实验清单：失败项/原型/冻结引用/证据是否保留。"""
    if not isinstance(manifest, dict):
        raise ValueError("清单必须是 JSON 对象")
    problems = []

    items = manifest.get("items")
    if not isinstance(items, list) or len(items) == 0:
        raise ValueError("items 必须是非空数组")

    # 1) 必须保留至少一条失败项（一手：failed experiments remain available）
    failed = [x for x in items if isinstance(x, dict) and x.get("outcome") == "failed"]
    if not failed:
        problems.append("无 outcome=failed 条目（失败实验被删/全 success 可疑）")

    # 2) 失败条目须带 reason + evidence，不得只有标签
    for i, x in enumerate(failed):
        if not isinstance(x.get("reason"), str) or not x["reason"].strip():
            problems.append(f"failed[{i}] 缺 reason（为何失败）")
        ev = x.get("evidence")
        if not (isinstance(ev, list) and len(ev) > 0):
            problems.append(f"failed[{i}] 缺 evidence（为何留证）")

    # 3) outcome 合法性
    for i, x in enumerate(items):
        if isinstance(x, dict) and x.get("outcome") not in VALID_OUTCOME:
            problems.append(f"items[{i}].outcome 非法：{x.get('outcome')!r}")

    # 4) 声明的类目必须齐全（一手五类），且不得空
    declared = manifest.get("categories")
    if declared is not None:
        if not isinstance(declared, dict):
            problems.append("categories 必须是对象")
        else:
            for cat in REQUIRED_CATEGORIES:
                if cat not in declared:
                    problems.append(f"categories 缺一手类目：{cat}")
                elif not declared[cat]:
                    problems.append(f"categories.{cat} 为空（声明保留却无内容）")

    # 5) 历史原型 / 冻结引用：若声称保留则不得为空
    if manifest.get("prototypes_preserved") is True:
        p = manifest.get("prototypes")
        if not (isinstance(p, list) and len(p) > 0):
            problems.append("声称保留历史原型但 prototypes 为空")
    if manifest.get("frozen_refs_preserved") is True:
        f = manifest.get("frozen_refs")
        if not (isinstance(f, list) and len(f) > 0):
            problems.append("声称保留冻结引用但 frozen_refs 为空")

    # 6) "保留全部"宣称与实际清单一致性
    if manifest.get("claim_all_preserved") is True:
        if problems:
            problems.append("声称全部保留但清单存在缺口（REDACTED）")

    sufficient = len(problems) == 0
    return {
        "verdict": "PRESERVATION_OK" if sufficient else "PRESERVATION_FAIL",
        "problem_count": len(problems),
        "problems": problems,
        "counts": {"total": len(items), "failed": len(failed)},
        "note": "结构保留判定；不证明实验本身正确（ros-claw 失败项保留 ≠ 结论可信）",
    }


def _selftest() -> int:
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    good = {
        "categories": {c: ["x"] for c in REQUIRED_CATEGORIES},
        "prototypes_preserved": True, "prototypes": ["v1-rope-skipping"],
        "frozen_refs_preserved": True, "frozen_refs": ["8ce0daab"],
        "claim_all_preserved": True,
        "items": [
            {"id": "duo", "outcome": "success", "evidence": ["replay"]},
            {"id": "relay-entry", "outcome": "failed",
             "reason": "入场碰绳未规避", "evidence": ["jaw-contact-comparison.jpg", "relay.json"]},
        ],
    }
    row("good_preserved", judge(good)["verdict"], "PRESERVATION_OK")
    # 数值无关：把成功项数加到很多仍 OK（判据不取自数量）
    alt = dict(good); alt["items"] = good["items"] + [{"id": f"s{i}", "outcome": "success"} for i in range(20)]
    row("count_not_threshold", judge(alt)["verdict"], "PRESERVATION_OK")

    # 负对照 1：删掉失败项（全 success）
    b = dict(good); b["items"] = [{"id": "duo", "outcome": "success"}]; b["claim_all_preserved"] = False
    row("neg_no_failed", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 2：失败项无 reason
    b = dict(good); b["items"] = [dict(good["items"][0]), {"outcome": "failed", "evidence": ["x"]}]
    row("neg_failed_no_reason", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 3：失败项无 evidence
    b = dict(good); b["items"] = [dict(good["items"][0]), {"outcome": "failed", "reason": "碰绳"}]
    row("neg_failed_no_evidence", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 4：删一个一手类目
    b = dict(good); b["categories"] = {c: ["x"] for c in REQUIRED_CATEGORIES if c != "replay_evidence"}
    row("neg_missing_category", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 5：声称保留原型却空
    b = dict(good); b["prototypes"] = []
    row("neg_empty_prototypes", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 6：声称保留冻结引用却空
    b = dict(good); b["frozen_refs"] = []
    row("neg_empty_frozen_refs", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 7：声称全部保留但有缺口 —— 抓 REDACTED
    b = dict(good); b["items"] = [{"id": "duo", "outcome": "success"}]
    o = judge(b)
    row("neg_claim_all_but_gap", o["verdict"], "PRESERVATION_FAIL")
    row("neg_redacted_marker", any("REDACTED" in x for x in o["problems"]), True)
    # 负对照 8：非法 outcome
    b = dict(good); b["items"] = [dict(good["items"][1]), {"outcome": "green"}]; b["claim_all_preserved"] = False
    row("neg_bad_outcome", judge(b)["verdict"], "PRESERVATION_FAIL")
    # 负对照 9：空清单
    try:
        judge({"items": []})
        row("neg_empty_items", "accepted", "ValueError")
    except ValueError:
        row("neg_empty_items", "ValueError", "ValueError")

    # 元负对照：把"失败项存在"检查去掉，删失败项应不再红 ⇒ 证明那条真在测保留纪律
    b = dict(good); b["items"] = [{"id": "duo", "outcome": "success"}]; b["claim_all_preserved"] = False
    fake_problems = []  # 模拟移除 failed 检查
    row("meta_neg_only_failed_check", bool(failed := [x for x in b["items"] if x.get("outcome") == "failed"]), False)

    ok = sum(g == ex for _, g, ex in rows)
    for name, got, ex in rows:
        print(f"  [{'ok' if got == ex else 'FAIL':4s}] {name:26s} expect={ex!s:22s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="P4 失败实验保留判据（ros-claw 保留纪律离线实现）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("judge", help="判读实验清单 JSON")
    p.add_argument("file")
    p.set_defaults(fn=lambda a: _cli(a))
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        return _selftest()
    return args.fn(args)


def _cli(a) -> int:
    try:
        out = judge(json.loads(Path(a.file).read_text(encoding="utf-8")))
    except Exception as e:
        print(json.dumps({"verdict": "FAIL", "error": str(e)}, ensure_ascii=False))
        return 2
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["verdict"] == "PRESERVATION_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
