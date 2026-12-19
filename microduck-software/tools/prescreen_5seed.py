#!/usr/bin/env python
"""
5-seed 判决敏感性预演（PRESCREEN ONLY — 不是真实判决）。

用途：补训（s7/s101）尚未完成时，用真实 3-seed (11/22/42) 的 eval.json 为底，
注入假设的 s7/s101 三指标，跑冻结的 v2 judge_conclusive，扫描
「新增 seed 落在哪个区间 → full verdict / LOO 是否翻转 / final 是否可定论」。

诚信红线：
  * s7/s101 一律是 ASSUMED，不冒充真实补训结果；真实判决以补训完成后的
    verdict_5seed.json 为准。
  * 不改 gate_sym_pilot.py 任何阈值；直接 import 它的 judge_conclusive。
  * 底数据是真实 3-seed eval.json（逐字节读），只改注入的两枚三指标 + checkpoint。
  * 默认 ctl 新增 seed 取真实 ctl 三 seed 均值（偏低 CV 假设 —— 偏向 aug 转绿；
    若这样 aug 仍转不了绿，结论更强）。

用法：
  python tools/prescreen_5seed.py --base <EVID_3SEED_DIR> --out <OUT.json>
  python tools/prescreen_5seed.py --selftest
"""
from __future__ import annotations

import argparse
import json
import shutil
import statistics as st
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate_sym_pilot as G  # noqa: E402

BASE_SEEDS = (11, 22, 42)
NEW_SEEDS = (7, 101)
ALL_SEEDS = G.DEFAULT_SEEDS  # (7, 11, 22, 42, 101)


def _load_base(base: Path, arm: str, seed: int) -> dict:
    return json.loads((base / f"{arm}_s{seed}" / "eval.json").read_text(encoding="utf-8"))


def _arm_baseline(base: Path, arm: str) -> dict:
    """真实 3-seed 的三指标均值（用于给注入的 ctl seed 取值）。"""
    vx = [float(_load_base(base, arm, s)["speed"]["vx_mean"]) for s in BASE_SEEDS]
    xy = [float(_load_base(base, arm, s)["official_metrics"]["error_vel_xy"]) for s in BASE_SEEDS]
    yw = [float(_load_base(base, arm, s)["official_metrics"]["error_vel_yaw"]) for s in BASE_SEEDS]
    return {"vx": st.mean(vx), "err_xy": st.mean(xy), "err_yaw": st.mean(yw)}


def build_scenario(base: Path, root: Path, aug_new_yaw: tuple[float, float],
                   ctl_new_yaw: tuple[float, float] | None = None,
                   ctl_mode: str = "sample") -> None:
    """Copy real 3-seed eval.json into root; inject s7/s101 with assumed metrics.

    ctl_mode:
      * "sample" (default): draw ctl new-seed yaw from the REAL ctl 3-seed
        empirical values (with replacement), preserving natural variance.
        Pinning ctl to its mean artificially collapses ctl CV and biases the
        whole terrain toward FAIL — that was a discovered flaw, do not reintroduce.
      * "mean": pin to ctl mean (DIAGNOSTIC ONLY — underestimates ctl CV).
      * explicit ctl_new_yaw overrides both.
    """
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    aug_base = _arm_baseline(base, "aug")
    ctl_base = _arm_baseline(base, "ctl")
    if ctl_new_yaw is not None:
        ctl_y = ctl_new_yaw
    elif ctl_mode == "mean":
        ctl_y = (ctl_base["err_yaw"], ctl_base["err_yaw"])
    else:  # sample: preserve natural ctl spread from real 3-seed
        real_ctl_yaw = [float(_load_base(base, "ctl", s)["official_metrics"]["error_vel_yaw"])
                        for s in BASE_SEEDS]
        ctl_y = (real_ctl_yaw[0], real_ctl_yaw[1])  # s7<-ctl11, s101<-ctl22
    # Mirror the ctl sampling choice for vx/err_xy too (keep natural spread).
    ctl_real_vx = [float(_load_base(base, "ctl", s)["speed"]["vx_mean"]) for s in BASE_SEEDS]
    ctl_real_xy = [float(_load_base(base, "ctl", s)["official_metrics"]["error_vel_xy"])
                   for s in BASE_SEEDS]
    for s in BASE_SEEDS:
        for arm in ("aug", "ctl"):
            d = root / f"{arm}_s{s}"
            d.mkdir(parents=True)
            src = base / f"{arm}_s{s}" / "eval.json"
            shutil.copyfile(src, d / "eval.json")
    for arm, yaws, bl in (("aug", aug_new_yaw, aug_base), ("ctl", ctl_y, ctl_base)):
        for i, (s, y) in enumerate(zip(NEW_SEEDS, yaws)):
            d = root / f"{arm}_s{s}"
            d.mkdir(parents=True)
            tmpl = dict(_load_base(base, arm, BASE_SEEDS[0]))  # preserve plant etc.
            tmpl["checkpoint"] = f"PRESCREEN_ASSUMED_{arm}_s{s}_yaw{y:.4f}_i{i}"
            tmpl["speed"] = dict(tmpl.get("speed", {}))
            tmpl["official_metrics"] = dict(tmpl.get("official_metrics", {}))
            if arm == "ctl" and ctl_mode == "sample" and ctl_new_yaw is None:
                vx, xy = ctl_real_vx[i], ctl_real_xy[i]
            else:
                vx, xy = bl["vx"], bl["err_xy"]
            tmpl["speed"]["vx_mean"] = vx
            tmpl["official_metrics"]["error_vel_xy"] = xy
            tmpl["official_metrics"]["error_vel_yaw"] = y
            (d / "eval.json").write_text(json.dumps(tmpl), encoding="utf-8")


def verdict_for(root: Path) -> dict:
    r = G.judge_conclusive(root, ALL_SEEDS)
    return {
        "full": r["full"]["verdict"],
        "loo": {k: v["verdict"] for k, v in r["loo"].items()},
        "final": r["final"],
        "conclusive": r["conclusive"],
        "reason": r.get("reason"),
        "s1_err_yaw": r["full"]["S1_detail"]["err_yaw"],
    }


def sweep(base: Path, out: Path, grid: tuple[float, ...],
          ctl_mode: str = "sample") -> dict:
    """2D grid over aug s7/s101 err_yaw; ctl preserves natural spread by default."""
    rows = []
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "scn"
        for y7 in grid:
            for y101 in grid:
                build_scenario(base, root, (y7, y101), ctl_mode=ctl_mode)
                v = verdict_for(root)
                v["ctl_err_yaw_cv"] = v["s1_err_yaw"]["ctl_cv_pct"]
                rows.append({
                    "aug_s7_yaw": round(y7, 4), "aug_s101_yaw": round(y101, 4),
                    **v,
                })
    summary = {
        "base": str(base),
        "note": "PRESCREEN ONLY — s7/s101 ASSUMED, not real training output. "
                "Real verdict = verdict_5seed.json after training completes.",
        "ctl_new_yaw_assumption": (
            "ctl_mode=sample (DEFAULT): new ctl seeds drawn from real ctl 3-seed "
            "empirical values, preserving natural CV. Pinning ctl to mean (old "
            "behaviour) collapsed ctl CV to 3.1% and biased ALL cells to FAIL — a "
            "discovered flaw, corrected." if ctl_mode == "sample"
            else "ctl_mode=mean (DIAGNOSTIC): new ctl seeds pinned to mean, "
                 "underestimates ctl CV; kept only to show the bias."),
        "ctl_mode": ctl_mode,
        "thresholds": G.TH,
        "grid": list(grid),
        "n_cells": len(rows),
        "cells": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def selftest() -> int:
    """Negative controls: the prescreen must actually flip on an injected outlier."""
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "base"
        # Build a synthetic 3-seed base with honest thresholds via G.make_fixture.
        G.make_fixture(base, 5.0, 20.0, BASE_SEEDS)
        root = Path(td) / "scn"
        # selftest uses ctl_mode=mean on a synthetic fixture so ctl stays
        # deterministic; the natural-spread sampling is exercised on real data.
        # Low assumed yaw for both new aug seeds => aug CV drops => likely PASS.
        build_scenario(base, root, (0.23, 0.23), ctl_mode="mean")
        low = verdict_for(root)
        # One extreme outlier injected into a NEW seed => must flip or at least
        # make err_yaw fail S1 (the gate must not ignore an injected outlier).
        build_scenario(base, root, (3.0, 0.23), ctl_mode="mean")
        high = verdict_for(root)
        assert high["full"] == "FAIL", high
        assert high["s1_err_yaw"]["passed"] is False, high
        assert low["full"] == "PASS", low
        # LOO on the high scenario: dropping the outlier seed must improve err_yaw.
        assert high["loo"]["7"] == "PASS", high
        assert high["final"] == "UNDETERMINED", high
    print("prescreen_5seed selftest: 3 controls -> PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--grid", default="0.50,0.55,0.60,0.65,0.70")
    ap.add_argument("--ctl-mode", default="sample", choices=("sample", "mean"),
                    help="how to treat new ctl seeds: sample real spread (default) or pin to mean (bias demo)")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.base or not a.out:
        ap.error("need --base and --out (or --selftest)")
    grid = tuple(float(x) for x in a.grid.split(","))
    s = sweep(Path(a.base), Path(a.out), grid, ctl_mode=a.ctl_mode)
    # Console: terrain map (rows=s7 yaw, cols=s101 yaw).
    print(f"PRESCREEN terrain ({s['n_cells']} cells). Cell = full / final / loo-flip seeds")
    print(f"{'s7\\s101':>8} | " + " | ".join(f"{y:>5.2f}" for y in grid))
    for y7 in grid:
        cells = []
        for y101 in grid:
            c = next(x for x in s["cells"]
                     if abs(x["aug_s7_yaw"] - y7) < 1e-6
                     and abs(x["aug_s101_yaw"] - y101) < 1e-6)
            flips = [k for k, v in c["loo"].items() if v != c["full"]]
            tag = "C" if c["conclusive"] else "U"
            cells.append(f"{c['full'][0]}{tag}:{','.join(flips) or '-':>6}")
        print(f"{y7:8.2f} | " + " | ".join(f"{x:>5}" for x in cells))
    print("Legend: C=conclusive U=UNDETERMINED; after ':' = LOO seeds that flip.")
    print("PRESCREEN ONLY — not the real verdict.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
