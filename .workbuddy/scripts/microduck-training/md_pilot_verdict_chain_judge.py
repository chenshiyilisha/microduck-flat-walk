#!/usr/bin/env python
"""对称性试点「eval -> summary -> judge」判决链一致性 + 事后自动判决器。

为什么独立存在（不塞进 run_symmetry_pilot 脚本）
--------------------------------------------------
编排脚本在后台逐行执行，改写正在跑的脚本会影响在跑循环。本工具只读落盘证据、
不改在跑进程：训练全部结束后，一条命令把 result_*.json / summary.json 喂给
judge，产出完整 verdict（gain 判决 + 逐-seed 方差方向判决），并先做数据契约审计，
防「训练跑完才发现字段对不上」。

一致性审计（防假绿，纯函数）
----------------------------
1. result 字段齐全：arm/seed/best_checkpoint/gain/nrmse/best_period/formed/asof；
2. formed 语义：formed=true 要求 gain>0 且有 checkpoint，gain=-1 哨兵不得混入 gains；
3. nrmse/period 只在 formed=true 时为有限数，否则必须 None；
4. summary.gains 必须等于同一臂所有 formed result 的 gain（不能多/少/串臂）；
5. gains 有效数 >= 3 才够判（MIN_SEEDS），否则 variance 只能 UNVERIFIED；
6. judge 三态 verdict 只认 ACCEPTED/REJECTED/PILOT_SIGNAL_ONLY，全部拒绝也是
   有效信息（rc=0），不得把 rejected 吞成 pass。

用法
----
  python md_pilot_verdict_chain_judge.py --selftest
  python md_pilot_verdict_chain_judge.py --audit --evidence-dir <EVID> \
      --suffix formal [--freq-json <plantFreq>] [--out <evidence.json>]
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

# 与 judge 同目录，直接复用其纯函数（不复制算法）。
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))
import md_training_leverage_judge as J  # noqa: E402

REQUIRED_RESULT_KEYS = ("arm", "seed", "best_checkpoint", "gain",
                        "nrmse", "best_period", "formed", "asof")
VALID_VERDICTS = {"TRAINING_LEVER_ACCEPTED", "TRAINING_LEVER_REJECTED",
                  "PILOT_SIGNAL_ONLY"}


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def audit_result_contract(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """检查单臂 result 行字段与 formed 语义自洽。"""
    checks: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, **info: Any) -> None:
        checks.append({"id": cid, "pass": bool(ok), **info})

    add("rows_nonempty", len(rows) > 0, n=len(rows))
    missing = [k for r in rows for k in REQUIRED_RESULT_KEYS if k not in r]
    add("keys_complete", not missing, missing=sorted(set(missing)))

    formed_rows = [r for r in rows if r.get("formed") is True]
    bad_formed = [r.get("seed") for r in rows
                  if (r.get("formed") is True) !=
                  (_finite(r.get("gain")) and float(r.get("gain", -1)) > 0
                   and bool(r.get("best_checkpoint")))]
    add("formed_semantics", not bad_formed, bad_seeds=bad_formed)

    bad_nrmse = [r.get("seed") for r in formed_rows
                 if not _finite(r.get("nrmse"))]
    add("formed_nrmse_finite", not bad_nrmse, bad_seeds=bad_nrmse)

    bad_period = [r.get("seed") for r in formed_rows
                  if not _finite(r.get("best_period"))]
    add("formed_period_finite", not bad_period, bad_seeds=bad_period)

    sentinel_mix = [r.get("seed") for r in formed_rows
                    if float(r.get("gain", -1)) <= 0]
    add("no_sentinel_gain", not sentinel_mix, bad_seeds=sentinel_mix)

    failed = [c["id"] for c in checks if not c["pass"]]
    return {"verdict": "RESULT_CONTRACT_OK" if not failed else "RESULT_CONTRACT_BAD",
            "checks": checks, "failed": failed,
            "n_formed": len(formed_rows)}


def audit_summary_vs_results(summary: dict[str, Any],
                             results: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """summary.gains 必须等于各臂 formed result 的 gain，不多不少不串臂。"""
    checks: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, **info: Any) -> None:
        checks.append({"id": cid, "pass": bool(ok), **info})

    for arm in ("base", "sym"):
        s = summary.get(arm) or {}
        s_gains = s.get("gains") or []
        r_gains = [float(r["gain"]) for r in results.get(arm, [])
                   if r.get("formed") is True and _finite(r.get("gain"))]
        add(f"{arm}_gains_match",
            len(s_gains) == len(r_gains) and
            all(abs(a - b) < 1e-9 for a, b in zip(s_gains, r_gains)),
            summary_gains=s_gains, result_gains=r_gains)
        add(f"{arm}_seeds_ge3", len(r_gains) >= J.MIN_SEEDS,
            n=len(r_gains), min_seeds=J.MIN_SEEDS)
        add(f"{arm}_nrmse_present",
            all(_finite(n) for n in (s.get("nrmse") or [])),
            nrmse=s.get("nrmse"))
    failed = [c["id"] for c in checks if not c["pass"]]
    return {"verdict": "SUMMARY_CONTRACT_OK" if not failed else "SUMMARY_CONTRACT_BAD",
            "checks": checks, "failed": failed}


def build_verdict(summary: dict[str, Any],
                  freq_json: dict[str, Any] | None = None) -> dict[str, Any]:
    """复用 J.judge_arm + J.judge_seed_variance 出完整判决。

    gain 用各臂 gain_mean，nrmse 用 nrmse_mean，seeds 用 seeds_formed（同仪器聚合）。
    variance 用逐-seed gains[]（方向判据）。全部 rejected 也是有效 verdict。
    """
    b, s = summary.get("base") or {}, summary.get("sym") or {}
    ceiling = None
    if freq_json:
        cap = J.actuator_ceiling(freq_json)
        ceiling = cap.get("actuator_gain_at_gait") if cap.get("ok") else None
    gain_v = J.judge_arm(b.get("gain_mean"), s.get("gain_mean"),
                         s.get("seeds_formed", 0),
                         b.get("nrmse_mean"), s.get("nrmse_mean"),
                         ceiling_gain=ceiling)
    var_v = J.judge_seed_variance(b.get("gains"), s.get("gains"))
    combined = {
        "gain_verdict": gain_v["verdict"],
        "variance_verdict": var_v["verdict"],
        "gain_delta": gain_v.get("gain_delta"),
        "relative_variance_reduction": var_v.get("relative_reduction"),
        "seeds": s.get("seeds_formed", 0),
        "actuator_ceiling": ceiling,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("variance is direction-only (paper variation was on return, not gain); "
                 "base s11 leg may be NON_BIT_EXACT_ADAPTIVE_LR if resumed — disclose in A/B."),
    }
    if gain_v["verdict"] not in VALID_VERDICTS:
        raise ValueError(f"unexpected judge verdict: {gain_v['verdict']}")
    return {"combined": combined, "gain_detail": gain_v, "variance_detail": var_v}


def _selftest() -> int:
    p = t = 0

    def chk(name: str, ok: bool) -> None:
        nonlocal p, t
        t += 1
        if ok:
            p += 1
        else:
            print(f"FAIL selftest {name}")

    good = [
        {"arm": "base", "seed": 11, "best_checkpoint": "m.pt", "gain": 0.40,
         "nrmse": 0.20, "best_period": 1.0, "formed": True, "asof": "2026-12-14"},
        {"arm": "base", "seed": 22, "best_checkpoint": "m.pt", "gain": 0.45,
         "nrmse": 0.22, "best_period": 1.0, "formed": True, "asof": "2026-12-14"},
        {"arm": "base", "seed": 33, "best_checkpoint": "m.pt", "gain": 0.50,
         "nrmse": 0.21, "best_period": 1.0, "formed": True, "asof": "2026-12-14"},
    ]
    ar = audit_result_contract(good)
    chk("result contract ok", ar["verdict"] == "RESULT_CONTRACT_OK")

    bad = dict(good[0], formed=True, best_checkpoint="")
    chk("formed needs ckpt", audit_result_contract([bad])["verdict"] == "RESULT_CONTRACT_BAD")
    bad2 = dict(good[0], formed=True, nrmse=None)
    chk("formed needs nrmse", audit_result_contract([bad2])["verdict"] == "RESULT_CONTRACT_BAD")
    bad3 = dict(good[0], formed=True, gain=-1.0)
    chk("sentinel not formed", audit_result_contract([bad3])["verdict"] == "RESULT_CONTRACT_BAD")
    bad4 = [{k: v for k, v in good[0].items() if k != "asof"}]
    chk("key complete", audit_result_contract(bad4)["verdict"] == "RESULT_CONTRACT_BAD")

    summary = {"base": {"gains": [0.40, 0.45, 0.50], "nrmse": [0.20, 0.22, 0.21],
                        "gain_mean": 0.45, "nrmse_mean": 0.21, "seeds_formed": 3},
               "sym": {"gains": [0.60, 0.61, 0.62], "nrmse": [0.19, 0.18, 0.19],
                       "gain_mean": 0.61, "nrmse_mean": 0.187, "seeds_formed": 3}}
    sym_good = [dict(r, arm="sym", gain=g) for r, g in
                zip(good, [0.60, 0.61, 0.62])]
    sv = audit_summary_vs_results(summary, {"base": good, "sym": sym_good})
    chk("summary match", sv["verdict"] == "SUMMARY_CONTRACT_OK")
    mism = {"base": {"gains": [0.40, 0.45], "nrmse": [0.2, 0.2]}, "sym": {}}
    chk("summary mismatch", audit_summary_vs_results(mism, {"base": good, "sym": sym_good})["verdict"]
        == "SUMMARY_CONTRACT_BAD")

    bv = build_verdict(summary)
    chk("combined gain accepted", bv["combined"]["gain_verdict"] == "TRAINING_LEVER_ACCEPTED")
    chk("combined variance reduced", bv["combined"]["variance_verdict"] == "VARIANCE_REDUCED")
    rejected = {"base": dict(summary["base"]),
                "sym": dict(summary["sym"], gains=[0.44, 0.45, 0.46], gain_mean=0.45)}
    chk("rejected is valid verdict",
        build_verdict(rejected)["combined"]["gain_verdict"] == "TRAINING_LEVER_REJECTED")

    print(f"md_pilot_verdict_chain_judge selftest {p}/{t}")
    return 0 if p == t else 1


def _audit(evidence_dir: str, suffix: str, freq_json: str | None,
           out: str | None) -> int:
    ed = Path(evidence_dir)
    results: dict[str, list[dict[str, Any]]] = {"base": [], "sym": []}
    for arm in ("base", "sym"):
        for f in sorted(glob.glob(str(ed / f"result_{suffix}_{arm}_s*.json"))):
            results[arm].append(json.loads(Path(f).read_text(encoding="utf-8")))
    summary_path = ed / "summary.json"
    if not summary_path.exists():
        print("SUMMARY_MISSING — 训练未全部跑完，属预期")
        return 3

    rc = 0
    chain: dict[str, Any] = {}
    for arm in ("base", "sym"):
        a = audit_result_contract(results[arm])
        chain[f"{arm}_result"] = a
        if a["verdict"] != "RESULT_CONTRACT_OK":
            rc = 2
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    # 旧空 summary（mini 遗留 {} 或全无 gains）不是数据矛盾，是训练未成型：
    # 单独报 EMPTY，避免把"还没跑完"误报成"契约损坏"。
    any_gains = any((summary.get(a) or {}).get("gains") for a in ("base", "sym"))
    if not any_gains:
        print("SUMMARY_EMPTY_NOT_FORMED — 训练未全部跑完，属预期，拒绝判决")
        if out:
            Path(out).write_text(json.dumps({"summary": summary, "verdict": {
                "combined": None, "reason": "SUMMARY_EMPTY_NOT_FORMED"}},
                ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"wrote {out}")
        return 3
    sv = audit_summary_vs_results(summary, results)
    chain["summary"] = sv
    if sv["verdict"] != "SUMMARY_CONTRACT_OK":
        rc = 2
    fj = json.loads(Path(freq_json).read_text(encoding="utf-8")) if freq_json else None
    if rc == 0:
        chain["verdict"] = build_verdict(summary, fj)
        print(json.dumps(chain["verdict"]["combined"], ensure_ascii=False, indent=2))
    else:
        chain["verdict"] = {"combined": None, "reason": "CHAIN_CONTRACT_BAD_SKIP_VERDICT"}
        print("CHAIN_CONTRACT_BAD — 数据契约未过，拒绝判决（防假绿）")

    if out:
        Path(out).write_text(json.dumps(chain, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        print(f"wrote {out}")
    return rc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--evidence-dir", default=None)
    ap.add_argument("--suffix", default="formal")
    ap.add_argument("--freq-json", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.audit:
        if not args.evidence_dir:
            print("--audit needs --evidence-dir", file=sys.stderr)
            return 2
        return _audit(args.evidence_dir, args.suffix, args.freq_json, args.out)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
