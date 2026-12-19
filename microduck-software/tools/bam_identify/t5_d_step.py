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

KD_SWEEP = (16, 40, 100)   # 原文 pending_tests 指定
MODEL_D_COEFF = 1.63       # 当前 BAM m5 模型 D 系数
REGRESSION_D_COEFF = 0.03  # 静态回归 D 系数（原文）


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
    return {
        "ok": True, "kd": kd, "samples": len(rows), "dt_s": round(ts[-1] - ts[0], 6),
        "target_rad": target, "peak_rad": round(peak, 5), "final_rad": round(final, 5),
        "overshoot_ratio": round(overshoot, 4),
        "duty_saturation_frac": round(sum(1 for d in duty if d >= 0.97) / len(duty), 4),
        "note": "单 kd 统计；D 强度能否区分需三组 kd 对比超调/阻尼，本脚本不替人下结论",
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
    ok = sum(1 for _, v in r if v)
    for n, v in r: print(f"{'PASS' if v else 'FAIL'} {n}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("plan", "analyze", "selftest"))
    ap.add_argument("--csv", type=Path)
    ap.add_argument("--kd", type=int, default=16)
    args = ap.parse_args()
    if args.mode == "plan":
        print(json.dumps(plan(), ensure_ascii=False, indent=2)); return 0
    if args.mode == "analyze":
        if not args.csv or not args.csv.exists():
            print(f"[t5] CSV not found: {args.csv}", file=sys.stderr); return 2
        print(json.dumps(analyze(args.csv, args.kd), ensure_ascii=False, indent=2)); return 0
    return selftest()


if __name__ == "__main__":
    raise SystemExit(main())
