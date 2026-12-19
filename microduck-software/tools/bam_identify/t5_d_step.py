#!/usr/bin/env python3
"""T5 D 项硬件阶跃：m5 自有辨识里唯一明确 pending 的硬件测试。

一手依据：.upstream/j_hd1910_calibration_params_hd1910_characterization.json
- d_scale = 4.0，source=assumption；72 条台架数据 D 强度扫频 MAE 极差仅 0.0014 rad，
  "台架数据无法分辨 D 强度"，原文 pending_tests[0]：
  "T5 D 项硬件扫频(kd=16/40/100 阶跃响应) —— 软件路已证明台架轨迹分辨不出 D，必须实测才能定 d_scale"
- 静态回归 D 系数≈0.03 远弱于当前模型 1.63；当前 D=1.63 时关节速度 >0.61 rad/s 光 D 项就饱和占空比。
  ⇒ 这是 RL 影响不小的缺口，但不是"辨识没做"，是"D 项硬件定论没做"。

本脚本只产出人可执行的采集命令清单 + 分析器，自身不做硬件 I/O、不写板、不启训。
分析器 legality：只吃现成的阶跃 CSV/JSON（人现场采集后提供），离线算 D 系数占位对比。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

SW = Path(__file__).resolve().parents[2]
ROOT = SW.parent
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
CHARACTERIZATION = SW / ".upstream" / "j_hd1910_calibration_params_hd1910_characterization.json"
HERE = Path(__file__).resolve().parent

KD_SWEEP = (16, 40, 100)   # 原文 pending_tests[0] 指定
MODEL_D_COEFF = 1.63       # 当前 BAM m5 模型 D 系数（characterization note）
REGRESSION_D_COEFF = 0.03  # 静态回归 D 系数（原文）
# D 强度扫频映射（characterization parameters.d_scale.note 一手）：
# kd=0.74/5/160 ↔ D 系数 0.03/0.20/1.63/6.52 —— 4 档，说明 D 系数随 kd 强单调变化，
# 但 72 条台架轨迹 MAE 极差仅 0.0014rad 分辨不出 ⇒ 必须用 kd 阶跃的时域特征区分。
D_COEFF_SWEEP = ((0.74, 0.03), (5.0, 0.20), (160.0, 1.63), (None, 6.52))
MAE_SPREAD_RAD = 0.0014    # 72 条上 D 强度扫频的 MAE 极差（无法分辨的证据）
# 可区分判据阈值（工程取值，非一手常量；理由是给人的判据须可判定，不是"看情况"）：
# 超调率极差 > 0.05 (5个百分点) 且 上升时间极差 > 10% → 时域响应随 kd 显著变化。
OVERSHOOT_SPREAD_MIN = 0.05
RISETIME_SPREAD_REL_MIN = 0.10
SAMPLE_RATE_MIN_HZ = 1000   # 原文要求采样 >=1kHz


def plan() -> dict:
    collect = []
    for kd in KD_SWEEP:
        collect += [
            f"=== kd={kd} ===",
            f"# 人：设 reg51/22 (D) = {kd}（或现场等效写板流程），保持 P 档与部署一致",
            "# 人：发小幅度阶跃目标（如 0→0.3 rad），采样 t/goal/pos/duty ≥1kHz",
            f"# 人：导出 t5_kd{kd}.csv 后运行 analyze 子命令",
        ]
    return {
        "tool": "t5_d_step",
        "mode": "plan",
        "readonly": True,
        "hardware_io": False,
        "train_launch": False,
        "executor_is_human": True,
        "why": ("72 条台架轨迹分辨不出 D 强度（MAE 极差 0.0014 rad），"
                "d_scale=4.0 仍为 assumption；必须 kd=16/40/100 阶跃实测"),
        "kd_sweep": list(KD_SWEEP),
        "model_d_coeff": MODEL_D_COEFF,
        "regression_d_coeff": REGRESSION_D_COEFF,
        "collect_steps": collect,
        "analyze_cmd": f'"{PY}" "{HERE / "t5_d_step.py"}" analyze --csv t5_kd16.csv --kd 16',
        "acceptance": ("三组 kd 的阶跃响应若仍无法区分（超调/阻尼随 kd 变化不显著），"
                       "则维持 d_scale=assumption 并如实标注；若能区分，才把 d_scale 升级为 measured"),
    }


def analyze(csv_path: Path, kd: int) -> dict:
    """离线分析一份阶跃 CSV：t_s,goal_rad,pos_rad[,duty]。只算占位统计，不做硬件 I/O。"""
    rows = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                rows.append((float(row["t_s"]), float(row["goal_rad"]),
                             float(row["pos_rad"]), float(row.get("duty", 0.0))))
            except (KeyError, ValueError):
                continue
    if len(rows) < 2:
        return {"ok": False, "error": "need >=2 valid rows", "kd": kd}
    goals = {round(g, 4) for _, g, _, _ in rows}
    ts = [r[0] for r in rows]
    pos = [r[2] for r in rows]
    duty = [abs(r[3]) for r in rows]
    peak = max(pos)
    final = pos[-1]
    target = sorted(goals)[-1] if goals else 0.0
    overshoot = (peak - target) / target if abs(target) > 1e-9 else 0.0
    # ── 阻尼特征（方向④扩展）：上升时间 / 越过目标次数 / 终值振荡带 ──
    # 上升时间：首次达到 90% 目标的时间（相对第一个样本）。
    t0 = ts[0]
    rise_t = None
    if abs(target) > 1e-9:
        for (tt, _g, pp, _d) in rows:
            if pp >= 0.9 * target:
                rise_t = tt - t0
                break
    # 穿越次数：相邻样本相对目标符号变化次数（阻尼振荡代理）。
    side = [1 if pp > target else (-1 if pp < target else 0) for pp in pos]
    crossings = sum(1 for a, b in zip(side, side[1:]) if a and b and a != b)
    # 终值振荡带：最后 20% 样本的极差 / 目标（残余振荡代理）。
    tail_n = max(2, len(pos) // 5)
    tail_spread = (max(pos[-tail_n:]) - min(pos[-tail_n:]))
    tail_spread_rel = tail_spread / target if abs(target) > 1e-9 else 0.0
    rate_hz = (len(rows) - 1) / (ts[-1] - t0) if ts[-1] > t0 else 0.0
    return {
        "ok": True, "kd": kd, "samples": len(rows), "dt_s": round(ts[-1] - t0, 6),
        "sample_rate_hz": round(rate_hz, 1),
        "sample_rate_ok": rate_hz >= SAMPLE_RATE_MIN_HZ,
        "target_rad": target, "peak_rad": round(peak, 5), "final_rad": round(final, 5),
        "overshoot_ratio": round(overshoot, 4),
        "rise_time_s": round(rise_t, 6) if rise_t is not None else None,
        "target_crossings": crossings,
        "tail_spread_rel": round(tail_spread_rel, 5),
        "duty_saturation_frac": round(sum(1 for d in duty if d >= 0.97) / len(duty), 4),
        "note": "单 kd 统计；D 强度能否区分需三组 kd 对比超调/阻尼，本脚本不替人下结论",
    }


def compare(analyses: list[dict]) -> dict:
    """三组 kd 的 analyze 结果 → 可判定的 D 强度可区分性结论（离线，不写板）。

    判据（工程阈值，非一手常量，公开写法见文件头）：
      - 超调率极差 >= OVERSHOOT_SPREAD_MIN（5 个百分点）；且
      - 上升时间相对极差 >= RISETIME_SPREAD_REL_MIN（10%）；
      两条同时成立 ⇒ DISTINGUISHABLE（三组时域响应随 kd 显著变化，可据此定 d_scale）；
      否则 ⇒ INDISTINGUISHABLE（维持 d_scale=assumption）。
    数据表 D 系数扫频 MAE 极差 0.0014rad 是"台架轨迹分不出"的历史证据，
    本判据是"阶跃时域特征能否分出"的新判据，二者不冲突、互为补充。
    """
    valid = [a for a in analyses if a.get("ok")]
    if len(valid) < 3:
        return {"ok": False, "verdict": "INSUFFICIENT",
                "error": "需 >=3 组 analyze 结果", "kd_seen": [a.get("kd") for a in valid]}
    rates_ok = all(a.get("sample_rate_ok") for a in valid)
    os_vals = [a["overshoot_ratio"] for a in valid]
    rt_vals = [a["rise_time_s"] for a in valid if a.get("rise_time_s") is not None]
    if len(rt_vals) != len(valid):
        return {"ok": False, "verdict": "INDETERMINATE",
                "error": "有 kd 组未达到 90% 目标，无法取上升时间", "rise_times": rt_vals}
    os_spread = max(os_vals) - min(os_vals)
    rt_spread_rel = (max(rt_vals) - min(rt_vals)) / (sum(rt_vals) / len(rt_vals))
    distinguishable = (os_spread >= OVERSHOOT_SPREAD_MIN
                       and rt_spread_rel >= RISETIME_SPREAD_REL_MIN and rates_ok)
    return {
        "ok": True, "verdict": "DISTINGUISHABLE" if distinguishable else "INDISTINGUISHABLE",
        "kd_groups": [a.get("kd") for a in valid],
        "overshoot_ratios": [round(x, 4) for x in os_vals],
        "overshoot_spread": round(os_spread, 4),
        "rise_times_s": [round(x, 6) for x in rt_vals],
        "rise_time_spread_rel": round(rt_spread_rel, 4),
        "sample_rates_ok": rates_ok,
        "thresholds": {"overshoot_spread_min": OVERSHOOT_SPREAD_MIN,
                       "risetime_spread_rel_min": RISETIME_SPREAD_REL_MIN,
                       "sample_rate_min_hz": SAMPLE_RATE_MIN_HZ},
        "decision": ("三组阶跃时域特征随 kd 显著变化 → 可据此定 d_scale（仍由人拍板）"
                     if distinguishable else
                     "三组阶跃时域特征差异不足 → 维持 d_scale=assumption 并如实标注"),
        "note": "判据阈值为工程取值非一手常量；数据表历次 MAE 极差 0.0014rad 分不出 D，本判据用阶跃时域特征互补",
    }


def selftest() -> int:
    r = []
    def add(n, c): r.append((n, bool(c)))
    c = _load = json.loads(CHARACTERIZATION.read_text(encoding="utf-8"))
    p = c.get("parameters", {})
    d = p.get("d_scale", {})
    add("d_scale_assumption", d.get("source") == "assumption" and d.get("value") == 4.0)
    add("pending_t5_present", any("T5" in x and "kd=16/40/100" in x for x in c.get("pending_tests", [])))
    add("model_d_1_63", "1.63" in d.get("note", ""))
    add("regression_d_0_03", "0.03" in d.get("note", ""))
    pl = plan()
    add("kd_sweep_16_40_100", pl["kd_sweep"] == [16, 40, 100])
    add("readonly", pl["readonly"] and pl["hardware_io"] is False and pl["train_launch"] is False)
    add("human_executor", pl["executor_is_human"] is True)
    add("acceptance_no_auto_conclusion", "才把 d_scale 升级" in pl["acceptance"])
    # 方向④扩展：D 强度扫频映射与可区分判据
    add("d_coeff_sweep", len(D_COEFF_SWEEP) == 4 and D_COEFF_SWEEP[2] == (160.0, 1.63))
    add("mae_spread_00014", abs(MAE_SPREAD_RAD - 0.0014) < 1e-9)
    # 合成三组 analyze：超调/上升时间随 kd 显著变化 → 可区分
    synth_distinct = [
        {"ok": True, "kd": 16, "overshoot_ratio": 0.30, "rise_time_s": 0.020, "sample_rate_ok": True},
        {"ok": True, "kd": 40, "overshoot_ratio": 0.15, "rise_time_s": 0.012, "sample_rate_ok": True},
        {"ok": True, "kd": 100, "overshoot_ratio": 0.02, "rise_time_s": 0.006, "sample_rate_ok": True},
    ]
    cd = compare(synth_distinct)
    add("compare_distinguishable", cd["verdict"] == "DISTINGUISHABLE")
    # 合成三组几乎相同 → 不可区分（对应 72 条台架轨迹 MAE 极差 0.0014 的情形）
    synth_same = [
        {"ok": True, "kd": 16, "overshoot_ratio": 0.10, "rise_time_s": 0.010, "sample_rate_ok": True},
        {"ok": True, "kd": 40, "overshoot_ratio": 0.101, "rise_time_s": 0.0101, "sample_rate_ok": True},
        {"ok": True, "kd": 100, "overshoot_ratio": 0.102, "rise_time_s": 0.0102, "sample_rate_ok": True},
    ]
    cs = compare(synth_same)
    add("compare_indistinguishable", cs["verdict"] == "INDISTINGUISHABLE")
    add("compare_insufficient", compare(synth_same[:2])["verdict"] == "INSUFFICIENT")
    # 采样率不合格时必须 fail（不得因时域特征差异就判可区分）
    synth_lowrate = [dict(a, sample_rate_ok=False) for a in synth_distinct]
    add("compare_rate_fail_closed", compare(synth_lowrate)["verdict"] == "INDISTINGUISHABLE")
    ok = sum(1 for _, v in r if v)
    for n, v in r: print(f"{'PASS' if v else 'FAIL'} {n}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("plan", "analyze", "compare", "selftest"))
    ap.add_argument("--csv", type=Path, action="append", help="compare 模式可多次给，顺序对应 kd")
    ap.add_argument("--kd", type=int, action="append", help="compare 模式可多次给，顺序对应 csv")
    args = ap.parse_args()
    if args.mode == "plan":
        print(json.dumps(plan(), ensure_ascii=False, indent=2)); return 0
    if args.mode == "analyze":
        if not args.csv or not args.csv.exists():
            print(f"[t5] CSV not found: {args.csv}", file=sys.stderr); return 2
        print(json.dumps(analyze(args.csv, args.kd[0] if args.kd else 16),
                         ensure_ascii=False, indent=2)); return 0
    if args.mode == "compare":
        csvs = args.csv or []
        kds = args.kd or list(KD_SWEEP)
        if len(csvs) < 3:
            print("[t5] compare 需要至少 3 个 --csv", file=sys.stderr); return 2
        results = [analyze(p, kds[i] if i < len(kds) else KD_SWEEP[i])
                   for i, p in enumerate(csvs)]
        print(json.dumps(compare(results), ensure_ascii=False, indent=2)); return 0
    return selftest()


if __name__ == "__main__":
    raise SystemExit(main())
