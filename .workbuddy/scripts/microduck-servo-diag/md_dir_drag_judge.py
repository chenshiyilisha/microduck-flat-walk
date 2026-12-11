#!/usr/bin/env python3
"""舵机31方向性阻力判据（单一权威）。

只比较同一工况下的相对量（H/S/R 与干预比值），不做电流->N·m 换算——
绝对换算在 2026-12-01 已被翻案（位置环电流含齿轮摩擦/空载损耗）。

输入 JSON 结构（可由 md_dir_sweep.py 产出，多个文件会自动合并 groups）：
{
  "groups": {
    "baseline":        [ {"label":..,"pos0":902,"up":[...],"down":[...]}, ... ],
    "cable_supported": [ ... ],
    "restore":         [ ... ]
  },
  "pose_scan": [ {"pose":902,"H":120.0}, ... ]   # 可选，E1 姿态指纹
}

每个 segment 至少需要 "moved" 和 "peak_cur"（peak_cur 取幅值，符号忽略）。
任何证据缺失一律 UNVERIFIED / INVALID，绝不因为"看起来好了"就 PASS。
"""
import json
import math
import statistics
import sys

MIN_CYCLES = 3
BASELINE_MIN_MA = 50.0
RESTORE_LO, RESTORE_HI = 0.7, 1.3
MAIN_CAUSE_MAX = 0.30
PARTIAL_MAX = 0.70
POSE_FLAT_MAX = 0.30
POS_DRIFT_MAX = 5


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _median(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _segs(trial, key):
    segs = trial.get(key) if isinstance(trial, dict) else None
    return segs if isinstance(segs, list) and segs else []


def seg_amp(seg):
    """peak_cur 幅值；缺字段返回 None，绝不用 0 顶替（0 会造出假对称）。"""
    return _num(seg.get("peak_cur")) if isinstance(seg, dict) else None


def metrics(trial):
    """一个完整往返循环的指标。返回 (ok, dict)。"""
    up = [v for v in (seg_amp(s) for s in _segs(trial, "up")) if v is not None]
    down = [v for v in (seg_amp(s) for s in _segs(trial, "down")) if v is not None]
    if not up or not down:
        return False, {"status": "UNVERIFIED", "reason": "MISSING_DIRECTION"}

    u_med, d_med = _median(up), _median(down)
    u_tot = sum(abs(_num(s.get("moved")) or 0) for s in _segs(trial, "up"))
    d_tot = sum(abs(_num(s.get("moved")) or 0) for s in _segs(trial, "down"))
    return True, {
        "status": "OK",
        "n_up": len(up), "n_down": len(down),
        "H": u_med - d_med,          # 迟滞宽度（mA，幅值差）
        "S": u_med + d_med,          # 双向合力量
        "R": (u_tot / d_tot) if d_tot > 0 else None,
        "up_total": u_tot, "down_total": d_tot,
    }


def judge_group(cycles):
    """一组 >=MIN_CYCLES 个循环 -> 中位数 H/S/R 与起点一致性。"""
    if not isinstance(cycles, list) or len(cycles) < MIN_CYCLES:
        return {"status": "UNVERIFIED", "reason": "TOO_FEW_CYCLES",
                "have": len(cycles) if isinstance(cycles, list) else 0,
                "need": MIN_CYCLES}
    poses = [_num(t.get("pos0")) for t in cycles if isinstance(t, dict)]
    if len(poses) != len(cycles) or any(p is None for p in poses):
        return {"status": "UNVERIFIED", "reason": "MISSING_POS0"}
    if max(poses) - min(poses) > POS_DRIFT_MAX:
        return {"status": "UNVERIFIED", "reason": "POS0_DRIFT",
                "span": round(max(poses) - min(poses), 2)}

    ms = []
    for t in cycles:
        ok, m = metrics(t)
        if not ok:
            return m
        ms.append(m)
    H = _median([m["H"] for m in ms])
    return {
        "status": "OK",
        "n_cycles": len(cycles),
        "H": H,
        "S": _median([m["S"] for m in ms]),
        "R": _median([m["R"] for m in ms]),
        "pos0_median": _median(poses),
    }


def judge_bundle(bundle):
    """主判定：基线 + 各干预 + 恢复负对照。"""
    groups = bundle.get("groups") if isinstance(bundle, dict) else None
    if not isinstance(groups, dict) or "baseline" not in groups:
        return {"status": "UNVERIFIED", "reason": "NO_BASELINE"}

    base = judge_group(groups["baseline"])
    if base["status"] != "OK":
        return {"status": "UNVERIFIED", "reason": "BASELINE_INVALID", "baseline": base}
    H_b = base["H"]
    if abs(H_b) < BASELINE_MIN_MA:
        return {"status": "INCONCLUSIVE_NO_DISCRIMINATION",
                "reason": "BASELINE_H_TOO_SMALL", "H_baseline": H_b,
                "note": "基线无方向不对称，本实验没有区分力，不得归因"}

    restore = groups.get("restore")
    neg = judge_group(restore) if restore is not None else None
    neg_ratio = (neg["H"] / H_b) if (neg and neg.get("status") == "OK") else None
    neg_ok = (neg_ratio is not None and RESTORE_LO <= neg_ratio <= RESTORE_HI)

    out = {"status": "OK", "baseline": base,
           "negative_control": neg or {"status": "MISSING"},
           "negative_control_ratio": neg_ratio,
           "negative_control_ok": neg_ok,
           "interventions": {}}

    for name, cycles in groups.items():
        if name in ("baseline", "restore"):
            continue
        m = judge_group(cycles)
        if m["status"] != "OK":
            out["interventions"][name] = {"status": m["status"], "reason": m["reason"]}
            continue
        ratio = abs(m["H"]) / abs(H_b)
        if not neg_ok:
            verdict = "INVALID_NEGATIVE_CONTROL"
        elif ratio < MAIN_CAUSE_MAX:
            verdict = "MAIN_CAUSE"
        elif ratio < PARTIAL_MAX:
            verdict = "PARTIAL_CONTRIBUTION"
        else:
            verdict = "NOT_CAUSE"
        out["interventions"][name] = {
            "status": verdict, "H": m["H"], "ratio": round(ratio, 4),
            "R": m["R"], "n_cycles": m["n_cycles"],
        }
    return out


def judge_pose(scan):
    """E1：H 对姿态的指纹。极差/中位数 < POSE_FLAT_MAX => 方向阻力主导。"""
    if not isinstance(scan, list) or len(scan) < 3:
        return {"status": "UNVERIFIED", "reason": "TOO_FEW_POSES"}
    hs = []
    for p in scan:
        h = _num(p.get("H")) if isinstance(p, dict) else None
        if h is None:
            return {"status": "UNVERIFIED", "reason": "MISSING_H"}
        hs.append(abs(h))
    med = _median(hs)
    if med == 0:
        return {"status": "UNVERIFIED", "reason": "ZERO_BASELINE"}
    spread = (max(hs) - min(hs)) / med
    return {
        "status": "OK",
        "spread_over_median": round(spread, 4),
        "verdict": ("DIRECTION_DRAG_DOMINANT" if spread < POSE_FLAT_MAX
                    else "POSE_DEPENDENT_GRAVITY_VISIBLE"),
        "n_poses": len(scan),
    }


def load_bundles(paths):
    merged = {"groups": {}, "pose_scan": []}
    for path in paths:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for name, cycles in (data.get("groups") or {}).items():
            merged["groups"].setdefault(name, []).extend(cycles)
        scan = data.get("pose_scan") or []
        if scan:
            merged["pose_scan"].extend(scan)
    return merged


def main(argv):
    if len(argv) < 2:
        print("usage: md_dir_drag_judge.py <result.json> [more.json ...]", file=sys.stderr)
        return 2
    bundle = load_bundles(argv[1:])
    result = judge_bundle(bundle)
    if bundle["pose_scan"]:
        result["pose_fingerprint"] = judge_pose(bundle["pose_scan"])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
