#!/usr/bin/env python3
"""P6d Happy Hop 落地冲击离线量化器（零 GPU / 零真机 / 零写板）。

一手依据：
- 上游 chenp9527/microduck-jump-ace589e `docs/final-report.zh-CN.md` §4：
  落地峰值足底力 mean 48.4N / max 128.3N，验收阈值 40N；4 轮训练都未压下来。
  §4.2 惩罚只占奖励 9%（权重 -0.15）；§4.3 物理可达：6cm 跳以 20mm 行程吸收
  只需约 31N，128N 意味着行程只有约 5mm —— 是策略没学会屈腿吸收，不是做不到。
  §4.4 交付 ckpt 实际用的 -0.15（建议 -1.0 写注释里未生效）。
- 本机 P6d 已把落地冲击权重改 -1.0、课程/评测钉 35mm、保留双脚净力+躯干抬升门
  （见 SSOT P6d 段、install_p6d_hop.py）。

本工具**不跑仿真**：只吃现成的 eval_ranking.json（上游 evaluator 产物）或逐 episode
records JSON，离线量化：
  1) 落地峰值 vs 40N 门的达标 margin（mean/max/p95）；
  2) 吸收行程代理（由 峰值力 与 等效质量 推 —— 只作诊断，非测量）；
  3) 髋/膝峰值代理的缺席标注（上游 evaluator 不输出关节力矩，明确标 UNMEASURED）；
  4) 是否达到"可上真机物理门"的离线前置判定（fail-closed，缺数据不替人下结论）。

用法：
  PY tools/bam_identify/hop_impact_offline.py selftest
  PY tools/bam_identify/hop_impact_offline.py quant --json <eval_ranking.json|records.json> [--mass 4.0]
  PY tools/bam_identify/hop_impact_offline.py plan     # 人现场/仿真采集 SOP
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

SW = Path(__file__).resolve().parents[2]
ROOT = SW.parent
CHAR40 = 40.0                    # 验收阈值（上游 ACCEPT_IMPACT_PEAK_N）
UPSTREAM_MEAN_N = 48.4           # 上游 mean（final-report §4）
UPSTREAM_MAX_N = 128.3           # 上游 max（final-report §4）
ABSORB_PATH_MM = 20.0            # §4.3 物理可达所需行程
ABSORB_FORCE_N = 31.0            # §4.3 20mm 行程对应力
BAD_PATH_MM = 5.0                # §4.3 128N 对应的实际行程
HOP_TARGET_M = 0.035             # 本机 P6d 35mm
G = 9.81


def _percentile(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    i = int(p * (len(sorted_vals) - 1))
    return sorted_vals[i]


def _extract_impacts(doc: dict) -> tuple[list[float], str]:
    """从 eval_ranking.json 或 records.json 抽出逐 episode 峰值力列表。"""
    # 形态 1：eval_ranking.json 的 ranked/all（汇总级，只有 mean/max，无逐条）
    for key in ("ranked", "all"):
        if key in doc and isinstance(doc[key], list) and doc[key]:
            vals = [float(r["impact_peak_max"]) for r in doc[key]
                    if "impact_peak_max" in r]
            if vals:
                return vals, f"summary:{key}.impact_peak_max"
    # 形态 2：逐 episode records（含 impact_peak_N）
    if isinstance(doc, list):
        vals = [float(r["impact_peak_N"]) for r in doc if "impact_peak_N" in r]
        if vals:
            return vals, "records.impact_peak_N"
    if "records" in doc and isinstance(doc["records"], list):
        vals = [float(r["impact_peak_N"]) for r in doc["records"]
                if "impact_peak_N" in r]
        if vals:
            return vals, "records.impact_peak_N"
    return [], "none"


def quant(doc: dict, mass_kg: float = 4.0) -> dict:
    impacts, source = _extract_impacts(doc)
    if not impacts:
        return {
            "ok": False,
            "error": "未找到 impact_peak 数据（需 eval_ranking.json 或逐 episode records）",
            "source": source,
            "verdict": "INDETERMINATE",
        }
    impacts.sort()
    n = len(impacts)
    mean = sum(impacts) / n
    p95 = _percentile(impacts, 0.95)
    peak = impacts[-1]
    # 吸收行程代理：F = m * g * h / s  →  s = m*g*h/F （能量法，只作诊断）
    # 用 HOP_TARGET_M 作为等效跌落高度上界，mass 由人提供（默认 4.0kg 整机量级）。
    drop_energy = mass_kg * G * HOP_TARGET_M
    s_at_peak_mm = 1000.0 * drop_energy / peak if peak > 0 else float("inf")
    s_needed_mm = 1000.0 * drop_energy / CHAR40
    pass_mean = mean <= CHAR40
    pass_peak = peak <= CHAR40
    return {
        "ok": True,
        "source": source,
        "n_episodes": n,
        "mass_kg_used": mass_kg,
        "impact_mean_N": round(mean, 2),
        "impact_p95_N": round(p95, 2),
        "impact_max_N": round(peak, 2),
        "gate_N": CHAR40,
        "margin_mean_N": round(CHAR40 - mean, 2),
        "margin_peak_N": round(CHAR40 - peak, 2),
        "pass_mean": pass_mean,
        "pass_peak": pass_peak,
        "verdict": "PASS" if (pass_mean and pass_peak) else "FAIL_GATE",
        # 诊断代理：不是测量值，明确标注
        "absorb_path_at_peak_mm_proxy": round(s_at_peak_mm, 2),
        "absorb_path_needed_for_40N_mm_proxy": round(s_needed_mm, 2),
        "proxy_note": "能量法 s=m·g·h/F，h=35mm 目标、m 由人给定；仅诊断足底力是否反映屈腿吸收，非关节行程实测",
        "upstream_ref": {
            "mean_N": UPSTREAM_MEAN_N,
            "max_N": UPSTREAM_MAX_N,
            "report": ".upstream/chenp9527-microduck-jump-ace589e/docs/final-report.zh-CN.md §4",
        },
        # 上游 evaluator 不输出关节力矩 → 明确缺席标注，不伪造
        "hip_knee_peak": {
            "status": "UNMEASURED",
            "why": "eval_hop_checkpoints.py 只输出足底接触力(foot_force)，无关节力矩通道；"
                   "髋膝峰值须另配 contact/torque sensor 或 mjlab 关节反力读取，属离线采集缺口",
        },
        "shippable": False,
        "boundary": "离线量化只判'是否够格进真机物理门'；任何 PASS 都不等于真机可用，"
                    "真机另走落台架 + 现场冲击/关节实测；零写板零训练启停。",
    }


def plan() -> dict:
    return {
        "tool": "hop_impact_offline",
        "mode": "plan",
        "readonly": True,
        "hardware_io": False,
        "train_launch": False,
        "goal": "把 P6d 落地冲击量到可承受范围，决定 Happy Hop 值不值得上真机",
        "steps": [
            "1. 本机 P6d 训练完成后，用 eval_hop_ready.py 跑评测产出 eval_ranking.json"
            "（已重绑 35mm 目标、impact 40N 门）",
            "2. quant --json eval_ranking.json 离线量化 mean/p95/max vs 40N 门 + 行程代理",
            "3. 若 max>40N：读 absorbed path proxy，确认是'屈腿吸收没学会'(行程≈5mm)"
            "还是'力真的大'；本机已把权重 -1.0，需重训复评而非改门",
            "4. 髋膝峰值：上游 evaluator 无此通道 → 标 UNMEASURED；"
            "如要闭合并须另配关节反力读取（离线采集脚本另立），不得伪造数字",
            "5. 全部达标才进入真机物理门（落台架 + 现场冲击实测）；离线 PASS 不等于可发",
        ],
        "acceptance": "mean≤40N 且 max≤40N（同仪器 ≥3seed）→ 够格进真机物理门；"
                      "否则维持 NOT_SHIPPABLE 并重训/调 reward",
        "gap": {
            "hip_knee_peak": "上游无关节力矩通道，UNMEASURED（方向①的剩余离线缺口）",
            "mass_input": "能量法行程代理需人给整机质量，默认 4.0kg 仅量级，精确值待人填",
        },
    }


def _load_char() -> dict:
    p = ROOT / ".upstream" / "j_hd1910_calibration_params_hd1910_characterization.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def selftest() -> int:
    r: list[tuple[str, bool]] = []
    def add(n: str, c: bool) -> None:
        r.append((n, bool(c)))

    pl = plan()
    add("readonly", pl["readonly"] and pl["hardware_io"] is False and pl["train_launch"] is False)
    add("gate_40N", CHAR40 == 40.0)
    add("upstream_mean_max", (UPSTREAM_MEAN_N, UPSTREAM_MAX_N) == (48.4, 128.3))
    add("hop_target_35mm", abs(HOP_TARGET_M - 0.035) < 1e-9)

    # 合成数据：全部低于门 → PASS
    good = {"all": [{"impact_peak_max": 20.0}, {"impact_peak_max": 30.0},
                    {"impact_peak_max": 38.0}]}
    q = quant(good)
    add("synthetic_pass", q["verdict"] == "PASS" and q["pass_peak"])
    # 合成数据：上游量级 mean/max → FAIL_GATE
    bad = {"all": [{"impact_peak_max": 30.0}, {"impact_peak_max": 48.4},
                   {"impact_peak_max": 128.3}]}
    qb = quant(bad)
    add("synthetic_fail", qb["verdict"] == "FAIL_GATE" and not qb["pass_peak"])
    add("upstream_max_detected", abs(qb["impact_max_N"] - 128.3) < 0.01)
    add("margin_negative", qb["margin_peak_N"] < 0)
    add("hip_knee_unmeasured", qb["hip_knee_peak"]["status"] == "UNMEASURED")
    add("shippable_false", qb["shippable"] is False)
    # 逐 episode 形态
    recs = [{"impact_peak_N": 35.0}, {"impact_peak_N": 39.0}]
    qr = quant(recs)
    add("records_shape", qr["ok"] and qr["n_episodes"] == 2)
    # 空数据 fail-closed
    qe = quant({"unrelated": 1})
    add("empty_fail_closed", qe["verdict"] == "INDETERMINATE" and not qe["ok"])
    # 能量法行程代理单调性：力越大行程越小
    s_bad = qb["absorb_path_at_peak_mm_proxy"]
    s_good = q["absorb_path_at_peak_mm_proxy"]
    add("path_proxy_monotonic", s_bad < s_good)
    add("plan_hip_knee_gap", "UNMEASURED" in json.dumps(pl["gap"], ensure_ascii=False))

    ok = sum(1 for _, v in r if v)
    for n, v in r:
        print(f"{'PASS' if v else 'FAIL'} {n}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("quant", "plan", "selftest"))
    ap.add_argument("--json", type=Path, help="eval_ranking.json 或逐 episode records JSON")
    ap.add_argument("--mass", type=float, default=4.0, help="整机质量 kg（能量法行程代理用）")
    args = ap.parse_args()
    if args.mode == "plan":
        print(json.dumps(plan(), ensure_ascii=False, indent=2)); return 0
    if args.mode == "selftest":
        return selftest()
    if not args.json or not args.json.exists():
        print(f"[hop-impact] JSON not found: {args.json}", file=sys.stderr); return 2
    doc = json.loads(args.json.read_text(encoding="utf-8"))
    print(json.dumps(quant(doc, args.mass), ensure_ascii=False, indent=2)); return 0


if __name__ == "__main__":
    raise SystemExit(main())
