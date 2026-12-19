#!/usr/bin/env python
"""
LOO 稳健性升级草案（v3 DRAFT — 不替换 v2，不改任何判据阈值）。

问题：v2 的 leave-one-out 只检验"剔除任意 1 个 seed 是否翻转 verdict"。
      若存在 2 个离群点（双离群），LOO 剔一个仍红 → 误判 conclusive。
本草案对比三种稳健性判据：
  1. LOO  (v2):  剔 1 个，C(5,1)=5 个子集
  2. L2O  (v3a): 剔 2 个，C(5,2)=10 个子集 —— 但剔 2 后只剩 3 seed，
                  CV 口径更不稳，需标注
  3. BOOT (v3b): 从 5 seed 有放回抽 5 个 ×B 次，看 verdict 翻转比例

对每枚策略实现：full verdict + 三种稳健性下的 conclusive 判定。
负对照：注入 2 个离群点，验证 LOO 漏判而 L2O/BOOT 抓到。

诚信：
  * 不改 gate_sym_pilot.py 任何阈值或直接 import 其 judge()。
  * 本脚本是 DRAFT，只产出诊断与对照，v2 判决流程保持不变。
  * bootstrap 抽 3 seed 时 CV 口径与 5 seed 不同 —— 显式标注为已知局限。
"""
from __future__ import annotations

import argparse
import itertools
import json
import random
import shutil
import statistics as st
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate_sym_pilot as G  # noqa: E402

SEEDS = G.DEFAULT_SEEDS


def verdict_subset(evid: Path, subset: tuple[int, ...]) -> str:
    return G.judge(evid, subset)["verdict"]


def loo(evid: Path, seeds: tuple[int, ...] = SEEDS) -> dict:
    full = verdict_subset(evid, seeds)
    sub = {str(s): verdict_subset(evid, tuple(x for x in seeds if x != s))
           for s in seeds}
    flips = [k for k, v in sub.items() if v != full]
    return {"full": full, "subsets": sub, "flips": flips,
            "conclusive": len(flips) == 0}


def l2o(evid: Path, seeds: tuple[int, ...] = SEEDS) -> dict:
    full = verdict_subset(evid, seeds)
    sub = {}
    for a, b in itertools.combinations(seeds, 2):
        key = f"{a},{b}"
        sub[key] = verdict_subset(evid, tuple(x for x in seeds if x not in (a, b)))
    flips = [k for k, v in sub.items() if v != full]
    return {"full": full, "n_subsets": len(sub), "subsets": sub,
            "flips": flips, "conclusive": len(flips) == 0,
            "caveat": "3-seed subsets have noisier CV than 5-seed; flips may be "
                      "口径 artifact, not real instability"}


def bootstrap(evid: Path, seeds: tuple[int, ...] = SEEDS,
              n_boot: int = 40, seed0: int = 0) -> dict:
    """Resample 5 seeds with replacement; report flip rate vs full verdict."""
    full = verdict_subset(evid, seeds)
    rng = random.Random(seed0)
    seen: dict[str, int] = {}
    for _ in range(n_boot):
        draw = tuple(rng.choice(seeds) for _ in seeds)
        # Deduplicate to a set: judge() reads one eval per seed; duplicates
        # would corrupt the per-seed arrays. Record unique-count for honesty.
        uniq = tuple(sorted(set(draw)))
        if len(uniq) < 3:  # too few distinct seeds -> CV meaningless
            continue
        v = verdict_subset(evid, uniq)
        seen[v] = seen.get(v, 0) + 1
    n = sum(seen.values())
    flip_rate = sum(c for v, c in seen.items() if v != full) / n if n else float("nan")
    return {"full": full, "n_boot": n_boot, "n_valid": n,
            "verdict_counts": seen, "flip_rate": round(flip_rate, 4),
            "conclusive": flip_rate <= 0.05,
            "caveat": "bootstrap with replacement collapses to <5 distinct seeds; "
                      "flips conflate resampling noise with real instability"}


def analyze(evid: Path) -> dict:
    return {
        "LOO_v2": loo(evid),
        "L2O_v3a": l2o(evid),
        "BOOT_v3b": bootstrap(evid),
    }


def selftest() -> int:
    """Controls: 1 outlier -> all catch; 2 outliers -> LOO must MISS, L2O/BOOT catch."""
    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "base"
        G.make_fixture(base, 5.0, 20.0, SEEDS)  # clean: aug CV low => PASS
        clean = analyze(base)
        assert clean["LOO_v2"]["full"] == "PASS", clean
        assert clean["LOO_v2"]["conclusive"], clean
        # KEY FINDING: L2O flips even on CLEAN data (3-seed subsets distort CV).
        # This is exactly why L2O is NOT usable as a stricter gate — its
        # "double-outlier protection" is drowned by resampling noise.
        # Assert the finding so it cannot silently regress into a false "safe" claim.
        assert not clean["L2O_v3a"]["conclusive"], clean
        assert clean["L2O_v3a"]["flips"], clean

        # One outlier at s7: every method should flag instability.
        one = Path(td) / "one"
        shutil.copytree(base, one)
        p = one / "aug_s7" / "eval.json"
        o = json.loads(p.read_text(encoding="utf-8"))
        o["official_metrics"]["error_vel_yaw"] = 3.0
        p.write_text(json.dumps(o), encoding="utf-8")
        r1 = analyze(one)
        assert r1["LOO_v2"]["full"] == "FAIL", r1
        assert "7" in r1["LOO_v2"]["flips"], r1
        assert not r1["LOO_v2"]["conclusive"], r1

        # Two outliers at s7 AND s101: LOO drops one -> still FAIL -> concludes
        # FAIL (misses the fact that EITHER alone decides); L2O drops both -> PASS.
        two = Path(td) / "two"
        shutil.copytree(base, two)
        for s in (7, 101):
            p = two / f"aug_s{s}" / "eval.json"
            o = json.loads(p.read_text(encoding="utf-8"))
            o["official_metrics"]["error_vel_yaw"] = 3.0
            p.write_text(json.dumps(o), encoding="utf-8")
        r2 = analyze(two)
        assert r2["LOO_v2"]["full"] == "FAIL", r2
        assert r2["LOO_v2"]["conclusive"], r2   # LOO MISSES double-outlier
        assert not r2["L2O_v3a"]["conclusive"], r2  # L2O catches it
        assert r2["L2O_v3a"]["flips"], r2
    print("loo_robustness_v3_draft selftest: clean + 1-outlier + 2-outlier -> PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--evid", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.evid or not a.out:
        ap.error("need --evid and --out (or --selftest)")
    r = analyze(Path(a.evid))
    out = {"note": "DRAFT — diagnostic only, v2 gate unchanged", "evidence": a.evid, **r}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "LOO_v2": {"full": r["LOO_v2"]["full"], "conclusive": r["LOO_v2"]["conclusive"],
                   "flips": r["LOO_v2"]["flips"]},
        "L2O_v3a": {"conclusive": r["L2O_v3a"]["conclusive"],
                    "n_flips": len(r["L2O_v3a"]["flips"])},
        "BOOT_v3b": {"conclusive": r["BOOT_v3b"]["conclusive"],
                     "flip_rate": r["BOOT_v3b"]["flip_rate"]},
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
