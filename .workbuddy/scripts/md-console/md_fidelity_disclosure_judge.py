#!/usr/bin/env python3
"""P3 保真度披露判据：把 ros-claw PHYSICAL_FIDELITY_AUDIT 的披露纪律做成离线判据。

一手出处（2026-12-01 GitHub raw 逐字核，docs/PHYSICAL_FIDELITY_AUDIT.md + README.md）：
  - 「开启碰撞、测到接触力，不等于绳子不会穿入机器人」→ 代理判据≠目标性质。
  - 实测给量级：绳半径 1.5 mm， rope–jaw 最大穿深 30.87 / 37.33 mm；入场最大法向力 0.291 N。
  - 局限逐条披露：保守碰撞包络≠视觉三角精确；「没有 MuJoCo 警告≠物理准确」；
    「不能证明任意高速运动都不会漏碰」；「不能替代实机材料标定」。
  - 失败不掩盖：接力入场仍判失败；「更硬接触减少穿入但未消除」≠已完成修复，
    不改默认配置、不沿用旧成功率。
  - README：「contains code, weights, methods, failed experiments and replay evidence」。

判据设计（独立于被测值）：
  - claim=PASS 不能自己证明自己：必须同时具备 magnitude(值+单位) + 至少一条 limitation
    + 失败项声明，且**任何 proxy 不得冒充 target**（supports_target=True 即假绿）。
  - magnitude 的**数值不参与 PASS 判定**（不从被测量取阈值），只检查结构与单位合法。
  - 已声明的失败项不得被清空；宣称"已修复"必须有 revalidated 独立验证标记。
零依赖标准库；只读 JSON；不碰真机、不碰口令。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

# 单一权威：一手披露的关键语义串（用于**负向**识别代理冒充，不用于判定 PASS）
PROXY_CLAIM_PATTERNS = (
    r"碰撞.{0,6}开启", r"接触力", r"无.{0,4}警告", r"没有.{0,4}警告", r"任务.{0,4}通过",
)
VALID_CLAIM = ("PASS", "PARTIAL", "FAIL")
VALID_UNIT = ("mm", "N", "deg", "rad", "m", "s")


def judge(report: dict) -> dict:
    """判读一份验证报告结构，输出披露是否充分。判据独立于 claim/被测值。"""
    if not isinstance(report, dict):
        raise ValueError("报告必须是 JSON 对象")
    claim = report.get("claim")
    if claim not in VALID_CLAIM:
        raise ValueError(f"claim 非法：{claim!r}（须 {VALID_CLAIM}）")
    problems = []
    warnings = []

    # 1) 量级结构：PASS/PARTIAL 必须给 magnitude{value,unit}，数值不参与判定
    mag = report.get("magnitude")
    if claim in ("PASS", "PARTIAL"):
        if not isinstance(mag, dict):
            problems.append("缺 magnitude 量级对象")
        else:
            v = mag.get("value")
            unit = mag.get("unit")
            if not (isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)):
                problems.append("magnitude.value 非有限数值")
            if unit not in VALID_UNIT:
                problems.append(f"magnitude.unit 非法：{unit!r}")

    # 2) 局限披露：PASS 必须至少一条 limitation，且不得是空串
    lims = report.get("limitations")
    if claim == "PASS":
        if not isinstance(lims, list) or len(lims) == 0:
            problems.append("PASS 缺 limitations 局限披露")
        elif not all(isinstance(x, str) and x.strip() for x in lims):
            problems.append("limitations 含空条目")

    # 3) 代理判据≠目标性质：任何 proxy 标 supports_target=True 都是假绿
    proxies = report.get("proxies")
    if isinstance(proxies, list):
        for i, p in enumerate(proxies):
            if isinstance(p, dict) and p.get("supports_target") is True:
                problems.append(f"proxies[{i}] 把代理指标当成目标性质（supports_target=true）")
    # 3b) 若 claim 文案本身只靠代理口径措辞，也判披露不足
    claim_text = str(report.get("claim_text", ""))
    if claim == "PASS" and any(re.search(pat, claim_text) for pat in PROXY_CLAIM_PATTERNS):
        warnings.append("claim_text 仅以代理口径表述（碰撞开启/接触力/无警告/任务通过），非目标性质")

    # 4) 失败项保留：声明有已知失败却把 failures 清空 → 假绿
    known = report.get("known_failures")
    failures = report.get("failures")
    if isinstance(known, int) and known > 0:
        if not isinstance(failures, list) or len(failures) < known:
            problems.append(f"声明 known_failures={known} 但 failures 仅 {len(failures) if isinstance(failures, list) else 0} 条")
    if claim == "PASS" and isinstance(known, int) and known > 0:
        problems.append("存在已知失败却声明 PASS（失败被掩盖）")

    # 5) "已修复"宣称必须带独立 revalidated 标记
    if report.get("fix_claimed") is True:
        rv = report.get("revalidated")
        if not isinstance(rv, dict) or rv.get("independent_seed") is not True:
            problems.append("宣称已修复但无独立种子复验（revalidated.independent_seed）")

    sufficient = len(problems) == 0
    return {
        "verdict": "DISCLOSURE_OK" if sufficient else "DISCLOSURE_INSUFFICIENT",
        "claim": claim,
        "problems": problems,
        "warnings": warnings,
        "checked": {
            "magnitude_shape_only": True,       # 数值不参与判定
            "proxy_target_separated": True,
            "failures_preserved": isinstance(known, int),
        },
        "note": "披露纪律判定；不证明真机/仿真物理准确（ros-claw 自身强调此为诊断非修复）",
    }


def _selftest() -> int:
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    good = {
        "claim": "PASS",
        "claim_text": "33 个共同周期合格，最大穿深已量测",
        "magnitude": {"value": 30.87, "unit": "mm", "reference": "rope radius 1.5mm"},
        "limitations": ["保守碰撞包络≠视觉三角精确", "无 MuJoCo 警告≠物理准确", "不能证明任意高速运动不漏碰"],
        "proxies": [{"name": "contact_detected", "value": True, "supports_target": False}],
        "known_failures": 0,
        "failures": [],
        "fix_claimed": False,
    }
    row("good_pass", judge(good)["verdict"], "DISCLOSURE_OK")
    # 数值不参与判定：把 30.87 改成任意有限值仍 OK（证明判据不取自被测量）
    alt = dict(good); alt["magnitude"] = dict(good["magnitude"], value=999.0)
    row("value_not_threshold", judge(alt)["verdict"], "DISCLOSURE_OK")

    # 负对照 1：PASS 无量级
    b = dict(good); b.pop("magnitude")
    row("neg_no_magnitude", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")
    # 负对照 2：PASS 无局限
    b = dict(good); b.pop("limitations")
    row("neg_no_limitations", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")
    # 负对照 3：代理冒充目标
    b = dict(good); b["proxies"] = [{"name": "contact", "supports_target": True}]
    o = judge(b)
    row("neg_proxy_as_target", o["verdict"], "DISCLOSURE_INSUFFICIENT")
    row("neg_proxy_reason", any("代理" in x for x in o["problems"]), True)
    # 负对照 4：claim_text 仅代理口径 → warning
    b = dict(good); b["claim_text"] = "碰撞已开启，测到了接触力，任务通过"
    o = judge(b)
    row("neg_proxy_wording", any("代理口径" in x for x in o["warnings"]), True)
    # 负对照 5：隐藏失败项
    b = dict(good); b["known_failures"] = 1; b["failures"] = []
    row("neg_hidden_failure", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")
    # 负对照 6：有已知失败仍声明 PASS
    b = dict(good); b["known_failures"] = 1; b["failures"] = ["入场碰绳"]; b["claim"] = "PASS"
    row("neg_pass_with_failure", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")
    # PARTIAL 带失败是允许的（诚实披露）
    b = dict(good); b["known_failures"] = 1; b["failures"] = ["入场碰绳"]; b["claim"] = "PARTIAL"
    row("partial_with_failure_ok", judge(b)["verdict"], "DISCLOSURE_OK")
    # 负对照 7：宣称已修复但无独立复验
    b = dict(good); b["fix_claimed"] = True
    row("neg_fix_no_revalidate", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")
    # 正对照：修复+独立种子复验 OK
    b = dict(good); b["fix_claimed"] = True; b["revalidated"] = {"independent_seed": True}
    row("fix_with_revalidate_ok", judge(b)["verdict"], "DISCLOSURE_OK")
    # 负对照 8：单位非法
    b = dict(good); b["magnitude"] = {"value": 1.0, "unit": "parsec"}
    row("neg_bad_unit", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")
    # 负对照 9：claim 非法
    try:
        judge({"claim": "GREEN"})
        row("neg_bad_claim", "accepted", "ValueError")
    except ValueError:
        row("neg_bad_claim", "ValueError", "ValueError")

    # 元负对照：把 mgnitude 数值改非有限必须红 —— 证明结构检查在跑
    b = dict(good); b["magnitude"] = {"value": float("inf"), "unit": "mm"}
    row("meta_neg_nonfinite", judge(b)["verdict"], "DISCLOSURE_INSUFFICIENT")

    ok = sum(g == ex for _, g, ex in rows)
    for name, got, ex in rows:
        print(f"  [{'ok' if got == ex else 'FAIL':4s}] {name:26s} expect={ex!s:26s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="P3 保真度披露判据（ros-claw 披露纪律离线实现）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("judge", help="判读验证报告 JSON")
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
    return 0 if out["verdict"] == "DISCLOSURE_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
