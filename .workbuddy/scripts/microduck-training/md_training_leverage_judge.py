#!/usr/bin/env python
"""训练杠杆判定器：给定 plant 执行器带宽 + 历史同仪器 A/B，判定哪类训练改动能真正提升速度跟随增益 gain。

背景（一手依据）
----------------
1. Hwangbo 2019 (Science Robotics, arXiv:1901.08652)：执行器模型是 sim2real 必要条件，
   理想执行器训练的策略"一步都迈不出去"。
2. PACE 2025 (arXiv:2509.06342) / UAN 2025 (arXiv:2502.10894)：先辨识执行器、再随机化；
   命令每 7 s 采样并线性插值 2-5 s；延迟靠 policy-lag 随机化 0-6 步覆盖。
3. mjlab track_linear_velocity 源码：reward = exp(-err^2/std^2)，大误差梯度趋零。
4. 本项目 plantFreq_kp5_v45.json（真实 plant 频率响应，free shaft）：
   1.0 Hz gain 0.690 / 1.89 Hz gain 0.439 / 2.5 Hz gain 0.333；无饱和(duty_sat=0)。
5. probe_kp5_bandwidth.py 源码注释：slew limit + duty clamp 是"reward change can't cross"的硬上限。
6. 历史同仪器 A/B：
   - XL330 线：std 0.3162->0.2 使 ratio 0.623->0.773（收紧 std 有效，+24%）；
   - HD1910 kp8 线：std 0.3162->0.2236 使 gain 0.49->0.25（符号相反，崩塌）；
   - 时变命令 OOD 假设被 period=5s 相位滞后 0° 部分证伪。

核心判据（防止假绿）
--------------------
- 若 plant 在步态频率的带宽增益 < 静态目标增益，则 reward 侧改动无法突破执行器硬上限，
  任何"调 std/换 reward 形状/改命令分布"带来的 nRMSE 下降必须用 gain 同验；
- gain 提升 < GAIN_MIN_DELTA 或方向为负，判 REJECTED；
- 单 seed 只能得 PILOT_SIGNAL_ONLY，不得升级为配方结论；
- 跨次 gain 漂移噪声底 NOISE_FLOOR（TF32+deterministic=False 实测 ~0.05）必须扣除。

用法
----
  python md_training_leverage_judge.py --selftest
  python md_training_leverage_judge.py \
      --freq-json <plantFreq_kp5_v45.json> \
      --arm <name>:<baseline_gain>:<candidate_gain>:<seeds>[:nrmse_baseline:nrmse_candidate] \
      --arm ... --out <evidence.json>
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

# Judgement thresholds, explicit so a reader can challenge them.
GAIN_MIN_DELTA = 0.15       # matching md_training_optimization_judge.py
NOISE_FLOOR = 0.05          # cross-run gain jitter measured on mjlab TF32 (2026-12-12)
NRMSE_MAX = 0.40            # usable bar from eval_tracking.py
MIN_SEEDS = 3               # below this cannot promote to recipe
GAIT_HZ = 1.89              # gait stepping frequency (plant_spec / probe_kp5_bandwidth)


def _num(x: Any) -> float | None:
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def actuator_ceiling(freq_json: dict[str, Any], gait_hz: float = GAIT_HZ) -> dict[str, Any]:
    """Extract the plant's measured actuator gain at the gait frequency.

    The freq json stores ``rows`` with ``freq_hz``/``gain`` measured on the
    *same plant object training uses* (free shaft = upper bound on the leg).
    """
    rows = freq_json.get("rows") or []
    if not rows:
        return {"ok": False, "reason": "NO_FREQ_ROWS"}
    pts = [(_num(r.get("freq_hz")), _num(r.get("gain"))) for r in rows]
    pts = [(f, g) for f, g in pts if f is not None and g is not None]
    if not pts:
        return {"ok": False, "reason": "NO_NUMERIC_FREQ_ROWS"}
    # Nearest measured frequency to the gait frequency (no extrapolation).
    f_g, g_g = min(pts, key=lambda p: abs(p[0] - gait_hz))
    return {
        "ok": True,
        "gait_hz": gait_hz,
        "nearest_measured_hz": f_g,
        "actuator_gain_at_gait": g_g,
        "all_points": [{"freq_hz": f, "gain": g} for f, g in pts],
        "boundary": freq_json.get("boundary"),
        "plant": freq_json.get("plant", "").replace("\\", "/").split("/")[-1],
        "vin": freq_json.get("vin"),
    }


def judge_arm(base_gain: Any, cand_gain: Any, seeds: Any,
              base_nrmse: Any = None, cand_nrmse: Any = None,
              ceiling_gain: float | None = None) -> dict[str, Any]:
    """Judge whether one training arm genuinely improves tracking gain."""
    b, c = _num(base_gain), _num(cand_gain)
    nseed = _num(seeds)
    checks: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, **info: Any) -> None:
        checks.append({"id": cid, "pass": bool(ok), **info})

    add("has_gain", b is not None and c is not None,
        baseline=b, candidate=c)
    delta = (c - b) if (b is not None and c is not None) else None
    add("gain_delta_positive", delta is not None and delta > 0, delta=delta)
    add("gain_delta_over_noise", delta is not None and delta > NOISE_FLOOR,
        delta=delta, noise_floor=NOISE_FLOOR)
    add("gain_delta_over_min", delta is not None and delta >= GAIN_MIN_DELTA,
        delta=delta, min_delta=GAIN_MIN_DELTA)

    bn, cn = _num(base_nrmse), _num(cand_nrmse)
    if bn is not None and cn is not None:
        add("nrmse_within_bar", cn <= NRMSE_MAX, baseline=bn, candidate=cn, bar=NRMSE_MAX)
    else:
        add("nrmse_within_bar", False, reason="NRMSE_MISSING")

    ns = int(nseed) if nseed is not None else 0
    add("enough_seeds", ns >= MIN_SEEDS, seeds=ns, min_seeds=MIN_SEEDS)

    if ceiling_gain is not None and c is not None:
        # A candidate cannot credibly claim a gain above the measured actuator
        # ceiling at the gait frequency; that would be a reward/measurement artefact.
        add("gain_within_actuator_ceiling", c <= ceiling_gain + NOISE_FLOOR,
            candidate=c, actuator_ceiling=ceiling_gain, tolerance=NOISE_FLOOR)

    failed = [k["id"] for k in checks if not k["pass"]]
    if failed:
        verdict = "TRAINING_LEVER_REJECTED"
    elif ns < MIN_SEEDS:
        verdict = "PILOT_SIGNAL_ONLY"
    else:
        verdict = "TRAINING_LEVER_ACCEPTED"

    return {
        "verdict": verdict,
        "checks": checks,
        "failed": failed,
        "gain_delta": delta,
        "hard_gate_ids": ["gain_delta_over_min", "nrmse_within_bar", "enough_seeds"],
    }


def judge_seed_variance(base_gains: Any, cand_gains: Any,
                        min_seeds: int = MIN_SEEDS) -> dict[str, Any]:
    """判定候选臂的逐-seed gain 离散度是否低于基线臂（对称增强的核心卖点）。

    一手依据：ICRA 2024 (Mittal/Rudin, arXiv:2403.04359) Table I —— 对称性数据
    增强使跨 seed variation 大幅下降（CartPole return std 0.353->0.003,
    ANYmal-Climb 1.022->0.124）。**但那是 return 的 seed 间 std，不是 gain**；
    本项目 gain 方差的可信降幅阈值无一手定值，故这里只判**方向性下降**并把
    实测 std / 相对降幅落证据供人工判断，不设硬降幅门 —— 把推演阈值当一手
    事实正是本项目反复禁止的做法。n=3 的 pstdev 估计本身极不稳，结论只作信号。

    防假绿：
    - 任臂有效 seed 数 < min_seeds -> UNVERIFIED（不做方向判定）；
    - 非有限数 / 空 -> UNVERIFIED；
    - 基线 std == 0（所有 seed 完全一样，可疑或退化）-> UNVERIFIED，
      不判成"候选下降"（0 分母会让相对降幅爆炸）；
    - 只有 cand_std < base_std 才 VARIANCE_REDUCED，等于/反之为 NOT_REDUCED。
    """
    def _series(x: Any) -> list[float] | None:
        if not isinstance(x, (list, tuple)):
            return None
        vals = [_num(v) for v in x]
        if len(vals) < min_seeds or any(v is None for v in vals):
            return None
        return [float(v) for v in vals]  # type: ignore[arg-type]

    b, c = _series(base_gains), _series(cand_gains)
    checks: list[dict[str, Any]] = []

    def add(cid: str, ok: bool, **info: Any) -> None:
        checks.append({"id": cid, "pass": bool(ok), **info})

    add("base_enough_finite_seeds", b is not None,
        seeds=len(b) if b is not None else 0, min_seeds=min_seeds)
    add("cand_enough_finite_seeds", c is not None,
        seeds=len(c) if c is not None else 0, min_seeds=min_seeds)

    if b is None or c is None:
        return {"verdict": "VARIANCE_UNVERIFIED", "checks": checks,
                "failed": [k["id"] for k in checks if not k["pass"]],
                "reason": "SEEDS_INSUFFICIENT_OR_NONFINITE"}

    mb = statistics.fmean(b)
    mc = statistics.fmean(c)
    sb = statistics.pstdev(b)  # 与 run_symmetry_pilot summary 的 gain_std 同口径
    sc = statistics.pstdev(c)
    add("base_std_nonzero", sb > 0, base_std=sb)
    if sb == 0:
        return {"verdict": "VARIANCE_UNVERIFIED", "checks": checks,
                "failed": [k["id"] for k in checks if not k["pass"]],
                "reason": "BASE_STD_ZERO"}

    rel = (sb - sc) / sb
    reduced = sc < sb
    add("cand_std_lower", reduced, base_std=sb, cand_std=sc,
        relative_reduction=rel)
    return {
        "verdict": "VARIANCE_REDUCED" if reduced else "VARIANCE_NOT_REDUCED",
        "checks": checks,
        "failed": [k["id"] for k in checks if not k["pass"]],
        "base_mean": mb, "cand_mean": mc,
        "base_std": sb, "cand_std": sc,
        "relative_reduction": rel,
        "seeds": len(b),
        "direction_only": True,
        "caveat": ("n=3 pstdev unstable; directional signal only, "
                   "not a hard threshold. Paper variation was on return, not gain."),
    }


def parse_arm(text: str) -> dict[str, Any]:
    """name:base_gain:cand_gain:seeds[:base_nrmse:cand_nrmse][:no_ceiling]

    ``no_ceiling`` (literal token) marks a historical arm measured on a
    DIFFERENT plant, so the current plant's actuator ceiling must not be
    applied to it. Cross-plant ceiling reuse is a false-green trap.
    """
    parts = text.split(":")
    if len(parts) not in (4, 6, 7):
        raise ValueError(f"arm needs 4/6/7 colon-fields, got {len(parts)}: {text}")
    d = {
        "name": parts[0],
        "base_gain": parts[1],
        "cand_gain": parts[2],
        "seeds": parts[3],
    }
    if len(parts) in (6, 7):
        d["base_nrmse"], d["cand_nrmse"] = parts[4], parts[5]
    if len(parts) == 7:
        if parts[6] != "no_ceiling":
            raise ValueError(f"7th field must be literal 'no_ceiling', got {parts[6]!r}")
        d["no_ceiling"] = True
    return d


def _selftest() -> int:
    passing = 0
    total = 0

    # Actuator ceiling extraction from a realistic freq json.
    fj = {"plant": "official_m6_stslaw.json", "vin": 4.5,
          "boundary": "free shaft", "rows": [
              {"freq_hz": 1.0, "gain": 0.690},
              {"freq_hz": 1.89, "gain": 0.439},
              {"freq_hz": 2.5, "gain": 0.333}]}
    a = actuator_ceiling(fj)
    total += 1
    if a["ok"] and abs(a["actuator_gain_at_gait"] - 0.439) < 1e-9:
        passing += 1
    else:
        print("FAIL selftest actuator_ceiling", a)

    # Negative control: no rows -> not ok.
    total += 1
    a2 = actuator_ceiling({"rows": []})
    if not a2["ok"] and a2["reason"] == "NO_FREQ_ROWS":
        passing += 1
    else:
        print("FAIL selftest actuator_ceiling empty", a2)

    # Positive: real gain improvement above noise + over bar + 3 seeds.
    total += 1
    good = judge_arm(0.40, 0.60, 3, 0.9, 0.3, ceiling_gain=0.9)
    if good["verdict"] == "TRAINING_LEVER_ACCEPTED":
        passing += 1
    else:
        print("FAIL selftest accepted", good)

    # Negative: gain collapses (the real HD1910 std-tightening case).
    total += 1
    collapse = judge_arm(0.49, 0.25, 1, 1.13, 0.67, ceiling_gain=0.9)
    if collapse["verdict"] == "TRAINING_LEVER_REJECTED" and \
       "gain_delta_positive" in collapse["failed"]:
        passing += 1
    else:
        print("FAIL selftest collapse", collapse)

    # Negative: nRMSE improves but gain flat -> REJECTED (classic false green).
    total += 1
    flat = judge_arm(0.50, 0.52, 3, 1.10, 0.60, ceiling_gain=0.9)
    if flat["verdict"] == "TRAINING_LEVER_REJECTED" and \
       "gain_delta_over_noise" in flat["failed"]:
        passing += 1
    else:
        print("FAIL selftest flat-gain false green", flat)

    # Negative: single seed improvement -> PILOT only (not recipe).
    total += 1
    one = judge_arm(0.40, 0.60, 1, 0.9, 0.3, ceiling_gain=0.9)
    bad_ids = set(one["failed"])
    if "enough_seeds" in bad_ids and one["verdict"] == "TRAINING_LEVER_REJECTED":
        passing += 1
    else:
        print("FAIL selftest single seed", one)

    # Negative: candidate gain beyond actuator ceiling -> REJECTED.
    total += 1
    beyond = judge_arm(0.40, 0.95, 3, 0.9, 0.2, ceiling_gain=0.439)
    if beyond["verdict"] == "TRAINING_LEVER_REJECTED" and \
       "gain_within_actuator_ceiling" in beyond["failed"]:
        passing += 1
    else:
        print("FAIL selftest beyond ceiling", beyond)

    # Cross-plant ceiling trap: no_ceiling arm must NOT inherit the current
    # plant's ceiling (XL330 history gain 0.773 > HD1910 ceiling 0.439).
    total += 1
    a_hist = parse_arm("XL330:0.623:0.773:1:::no_ceiling")
    cg = None if a_hist.get("no_ceiling") else 0.439
    hist = judge_arm(a_hist["base_gain"], a_hist["cand_gain"], a_hist["seeds"],
                     a_hist.get("base_nrmse"), a_hist.get("cand_nrmse"),
                     ceiling_gain=cg)
    if "gain_within_actuator_ceiling" not in {c["id"] for c in hist["checks"]}:
        passing += 1
    else:
        print("FAIL selftest cross-plant ceiling", hist)

    total += 1
    try:
        parse_arm("bad:1:2:3:::wrong_token")
        print("FAIL selftest bad no_ceiling token accepted")
    except ValueError:
        passing += 1

    # ---- seed variance judge (direction-only) ----
    # Positive: symmetry arm has lower per-seed gain spread.
    total += 1
    vr = judge_seed_variance([0.40, 0.45, 0.50], [0.47, 0.48, 0.49])
    if vr["verdict"] == "VARIANCE_REDUCED" and vr["cand_std"] < vr["base_std"]:
        passing += 1
    else:
        print("FAIL selftest variance reduced", vr)

    # Negative: candidate spread wider -> NOT_REDUCED (must not false-green).
    total += 1
    vw = judge_seed_variance([0.47, 0.48, 0.49], [0.40, 0.45, 0.50])
    if vw["verdict"] == "VARIANCE_NOT_REDUCED":
        passing += 1
    else:
        print("FAIL selftest variance wider", vw)

    # Negative: only 2 seeds -> UNVERIFIED (n<3 cannot support direction).
    total += 1
    v2 = judge_seed_variance([0.40, 0.50], [0.47, 0.48])
    if v2["verdict"] == "VARIANCE_UNVERIFIED" and \
       "base_enough_finite_seeds" in v2["failed"]:
        passing += 1
    else:
        print("FAIL selftest variance 2 seeds", v2)

    # Negative: non-finite gain (NaN) -> UNVERIFIED, not silently dropped.
    total += 1
    vn = judge_seed_variance([0.40, float("nan"), 0.50], [0.47, 0.48, 0.49])
    if vn["verdict"] == "VARIANCE_UNVERIFIED":
        passing += 1
    else:
        print("FAIL selftest variance nan", vn)

    # Negative: base std == 0 (all identical) -> UNVERIFIED, no division blowup.
    total += 1
    vz = judge_seed_variance([0.50, 0.50, 0.50], [0.47, 0.48, 0.49])
    if vz["verdict"] == "VARIANCE_UNVERIFIED" and \
       vz.get("reason") == "BASE_STD_ZERO":
        passing += 1
    else:
        print("FAIL selftest variance base zero", vz)

    print(f"md_training_leverage_judge selftest {passing}/{total}")
    return 0 if passing == total else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--freq-json", default=None,
                    help="plantFreq_*.json with measured actuator frequency response")
    ap.add_argument("--arm", action="append", default=[],
                    help="name:base_gain:cand_gain:seeds[:base_nrmse:cand_nrmse]")
    ap.add_argument("--seed-gains", action="append", default=[],
                    help="name:base_csv:cand_csv (per-seed gains, direction-only "
                         "variance verdict; needs >=3 finite seeds each arm)")
    ap.add_argument("--out", default=None, help="write full verdict JSON here")
    args = ap.parse_args(argv)

    if args.selftest:
        return _selftest()

    ceiling = None
    if args.freq_json:
        fj = json.loads(Path(args.freq_json).read_text(encoding="utf-8"))
        ceiling = actuator_ceiling(fj)
        print(f"actuator ceiling: gait {ceiling.get('gait_hz')} Hz -> "
              f"gain {ceiling.get('actuator_gain_at_gait')} "
              f"@ {ceiling.get('nearest_measured_hz')} Hz "
              f"({ceiling.get('plant')}, vin={ceiling.get('vin')})")

    results = []
    for text in args.arm:
        try:
            arm = parse_arm(text)
        except ValueError as e:
            print(f"FAIL bad arm: {e}", file=sys.stderr)
            return 2
        # Cross-plant ceiling reuse is a false-green trap: a historical arm on
        # a different plant must not be judged against this plant's ceiling.
        cg = None if arm.get("no_ceiling") else (
            ceiling.get("actuator_gain_at_gait") if ceiling and ceiling.get("ok") else None)
        v = judge_arm(arm["base_gain"], arm["cand_gain"], arm["seeds"],
                      arm.get("base_nrmse"), arm.get("cand_nrmse"),
                      ceiling_gain=cg)
        v["arm"] = arm["name"]
        results.append(v)
        print(f"{arm['name']}: {v['verdict']} "
              f"gain_delta={v['gain_delta']} failed={v['failed']}")

    variances = []
    for text in args.seed_gains:
        parts = text.split(":")
        if len(parts) != 3:
            print(f"FAIL bad seed-gains: {text}", file=sys.stderr)
            return 2
        name, bs, cs = parts
        try:
            bg = [float(x) for x in bs.split(",") if x.strip()]
            cg = [float(x) for x in cs.split(",") if x.strip()]
        except ValueError as e:
            print(f"FAIL bad seed-gains numbers: {e}", file=sys.stderr)
            return 2
        vv = judge_seed_variance(bg, cg)
        vv["arm"] = name
        variances.append(vv)
        print(f"{name}-variance: {vv['verdict']} "
              f"base_std={vv.get('base_std')} cand_std={vv.get('cand_std')}")

    out = {
        "actuator_ceiling": ceiling,
        "variances": variances,
        "thresholds": {
            "GAIN_MIN_DELTA": GAIN_MIN_DELTA,
            "NOISE_FLOOR": NOISE_FLOOR,
            "NRMSE_MAX": NRMSE_MAX,
            "MIN_SEEDS": MIN_SEEDS,
            "GAIT_HZ": GAIT_HZ,
        },
        "arms": results,
        "ship_verdict": "NOT_SHIPPABLE",
    }
    if args.out:
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
        print(f"wrote {args.out}")
    # All arms rejected is a valid, informative verdict (rc=0).
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
