#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对称性试点「长跑进行中」进度与判决就绪度判据（纯离线只读，零板零训练）。

与既有工具的分工（不重叠、不复制算法）：
  - md_training_leverage_judge.py  : 给定 gain 数值判「是否真提升」（判决器）
  - md_pilot_verdict_chain_judge.py: 训练**全部结束后**审计 result/summary + 自动判决
  - 本工具（progress）             : 训练**进行中**按 experiment suffix 精确隔离 A/B×N
                                    seed 六腿的真实状态，判「判决是否就绪」，并抓两个
                                    已真实踩过的坑：
                                    ① pilot.log 混入 smoke/formal/正式多轮，grep「最后一条
                                       rc」会误抓（base-s11-settle 曾踩）；
                                    ② experiment 名前缀相同（sympilot_base_s11_formal vs
                                       sympilot_base_s11_ab3s1215）时按前缀扫目录会串腿。

判据（纯函数 decide，可脱板自检）：
  P1 suffix 精确隔离：只认 result_{suffix}_{arm}_s{seed}.json 与 sympilot_{arm}_s{seed}_{suffix}
     目录；其它 suffix（formal/smoke/…）出现不得计入。
  P2 六腿齐全：A/B × seeds 全覆盖（默认 11/22/33），缺腿 => NOT_READY（不假装完成）。
  P3 eval 落盘：每腿 result 字段齐全（arm/seed/gain/nrmse/formed/best_checkpoint），
     formed 语义自洽（gain>0 且有 ckpt 才 formed；-1 哨兵不得混入）。
  P4 判决就绪：仅当六腿 result 齐全 + summary.json 存在 => READY_FOR_VERDICT。
  P5 诚实边界：就绪≠提升；gainΔ/seed 方差结论一律交给 verdict_chainjudge + leverage
     judge，本工具不产出任何提升/可上线结论；ready 也标 ship NOT_SHIPPABLE。

负对照（改坏必红）：串 suffix / 缺腿 / result 字段缺 / formed 语义坏 / summary 缺失时判 NOT_READY。
"""
from __future__ import annotations
import argparse, copy, glob, json, math, re, sys
from pathlib import Path
from typing import Any

NOT_SHIPPABLE = "NOT_SHIPPABLE"
REQUIRED = ("arm", "seed", "best_checkpoint", "gain", "nrmse", "best_period", "formed")
DEFAULT_SEEDS = (11, 22, 33)
ARMS = ("base", "sym")


def _finite(x: Any) -> bool:
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def scan(evid_dir: str, runroot: str, suffix: str,
         seeds: tuple[int, ...] = DEFAULT_SEEDS) -> dict[str, Any]:
    """一手只读扫描落盘证据，按 suffix 精确隔离；不读 pilot.log（防混抓）。"""
    E = Path(evid_dir)
    R = Path(runroot)
    legs: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        for s in seeds:
            key = f"{arm}_s{s}"
            rfile = E / f"result_{suffix}_{arm}_s{s}.json"
            exp = f"sympilot_{arm}_s{s}_{suffix}"
            rd = sorted(R.glob(f"{exp}/*/"))
            ckpts = []
            for d in rd:
                for ck in d.glob("model_[0-9]*.pt"):
                    m = re.search(r"model_(\d+)\.pt", ck.name)
                    if m:
                        ckpts.append((int(m.group(1)), ck.stat().st_size))
            best = max(ckpts, default=None)
            row: dict[str, Any] = {
                "exp": exp, "result_file": rfile.name,
                "result_exists": rfile.is_file(),
                "run_dirs": len(rd),
                "n_ckpt": len(ckpts),
                "best_iter": best[0] if best else None,
                "best_ckpt_bytes": best[1] if best else None,
            }
            if rfile.is_file():
                try:
                    d = json.loads(rfile.read_text(encoding="utf-8"))
                    row["result"] = {k: d.get(k) for k in REQUIRED}
                except Exception as e:
                    row["result_error"] = str(e)[:120]
            legs[key] = row
    summary = E / "summary.json"
    return {"kind": "pilot_progress", "suffix": suffix, "seeds": list(seeds),
            "arms": list(ARMS), "legs": legs,
            "summary_exists": summary.is_file(),
            "note": "只读 ckpt/result/summary; 不读 pilot.log（多轮混写会误抓）"}


def decide(facts: dict[str, Any]) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    legs = facts.get("legs", {})
    seeds = facts.get("seeds", [])
    arms = facts.get("arms", list(ARMS))
    expect = {f"{a}_s{s}" for a in arms for s in seeds}
    checks["six_legs_present"] = set(legs) == expect and len(legs) == len(expect)
    # 每腿 exp 名必须带本 suffix，防前缀串腿
    suffix = facts.get("suffix", "")
    checks["exp_suffix_match"] = bool(suffix) and all(
        str(r.get("exp", "")).endswith("_" + suffix) for r in legs.values())
    with_ckpt = sum(1 for r in legs.values() if r.get("n_ckpt", 0) > 0)
    checks["training_started"] = with_ckpt == len(legs) if legs else False
    results = [r for r in legs.values() if r.get("result_exists")]
    checks["all_results_landed"] = len(results) == len(legs) if legs else False
    keys_ok = all(
        all(k in (r.get("result") or {}) for k in REQUIRED) for r in results)
    checks["result_keys_complete"] = bool(results) and keys_ok
    def formed_ok(r: dict[str, Any]) -> bool:
        v = r.get("result") or {}
        f = v.get("formed") is True
        g = v.get("gain")
        return f == (_finite(g) and float(g) > 0 and bool(v.get("best_checkpoint")))
    checks["formed_semantics"] = bool(results) and all(formed_ok(r) for r in results)
    # summary.json 脚本写死同名、不带 suffix：训练早期它可能只是历史遗留。
    # 只有所有 result 已落盘，summary 才算本轮有效信号（否则单独 PASS 会误导"就绪"）。
    checks["summary_landed"] = (facts.get("summary_exists") is True
                                and checks["all_results_landed"])
    ready = all(checks.values())
    verdict = "PILOT_READY_FOR_VERDICT" if ready else "PILOT_IN_PROGRESS_NOT_READY"
    return {"verdict": verdict, "checks": checks,
            "passed": sum(1 for v in checks.values() if v), "total": len(checks),
            "n_legs": len(legs), "n_results": len(results), "n_ckpt_legs": with_ckpt,
            "boundary": "就绪≠提升; gainΔ/seed方差结论交 leverage+verdict_chain 判; 本工具不产出可上线结论",
            "ship_verdict": NOT_SHIPPABLE}


def selfcheck() -> int:
    ok, n = True, 0
    def ck(name: str, cond: bool):
        nonlocal ok, n
        n += 1
        print(("PASS " if cond else "FAIL ") + name)
        ok = ok and cond

    def leg(exp_suffix: str, with_result: bool = True, formed: bool = True):
        r = {"exp": exp_suffix, "result_exists": with_result, "n_ckpt": 3, "best_iter": 4999,
             "result": {"arm": "base", "seed": 11, "best_checkpoint": "m.pt",
                        "gain": 0.6 if formed else -1, "nrmse": 0.3 if formed else None,
                        "best_period": 1.0 if formed else None, "formed": formed}}
        return r
    good = {"suffix": "ab3s1215", "seeds": [11], "arms": ["base"],
            "legs": {"base_s11": leg("sympilot_base_s11_ab3s1215")},
            "summary_exists": True}
    ck("good_ready", decide(good)["verdict"] == "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); d["legs"]["base_s11"]["exp"] = "sympilot_base_s11_formal"
    ck("cross_suffix_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); d["legs"]["sym_s11"] = leg("sympilot_sym_s11_ab3s1215")
    ck("extra_leg_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); del d["legs"]["base_s11"]
    ck("missing_leg_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); d["legs"]["base_s11"]["result_exists"] = False
    ck("result_missing_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); del d["legs"]["base_s11"]["result"]["nrmse"]
    ck("result_key_missing_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); d["legs"]["base_s11"]["result"]["formed"] = True
    d["legs"]["base_s11"]["result"]["gain"] = -1
    ck("formed_semantics_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    d = copy.deepcopy(good); d["summary_exists"] = False
    ck("summary_missing_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    # 历史遗留 summary（无 result 却 summary 在）：summary 单独不得算就绪信号
    d = copy.deepcopy(good); d["legs"]["base_s11"]["result_exists"] = False
    ck("stale_summary_red", decide(d)["checks"]["summary_landed"] is False)
    d = copy.deepcopy(good); d["legs"]["base_s11"]["n_ckpt"] = 0
    ck("no_training_red", decide(d)["verdict"] != "PILOT_READY_FOR_VERDICT")
    ck("boundary_honest", "PASS" not in decide(good)["boundary"] and
       decide(good)["ship_verdict"] == NOT_SHIPPABLE)
    print(f"SELFCHECK {n}/{n} ALL_PASS" if ok else f"SELFCHECK FAILED ({n})")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence-dir", default="")
    ap.add_argument("--run-root", default="")
    ap.add_argument("--suffix", default="ab3s1215")
    ap.add_argument("--seeds", default="11 22 33")
    ap.add_argument("--out", default="")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if not a.evidence_dir or not a.run_root:
        print("need --evidence-dir and --run-root", file=sys.stderr)
        return 2
    seeds = tuple(int(x) for x in a.seeds.split())
    facts = scan(a.evidence_dir, a.run_root, a.suffix, seeds)
    verdict = decide(facts)
    result = {"kind": "pilot_progress", "date": "2026-12-15", "facts": facts,
              "verdict_obj": verdict, "board_actions": "ZERO", "ship_verdict": NOT_SHIPPABLE}
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("WROTE", a.out)
    print("VERDICT", verdict["verdict"], f"({verdict['passed']}/{verdict['total']})")
    for k, v in verdict["checks"].items():
        print(("  PASS " if v else "  FAIL ") + k)
    print(f"legs={verdict['n_legs']} results={verdict['n_results']} ckpt_legs={verdict['n_ckpt_legs']}")
    return 0  # 进度工具永远 rc=0（IN_PROGRESS 不是错误），判决交给 verdict_chain


if __name__ == "__main__":
    sys.exit(main())
