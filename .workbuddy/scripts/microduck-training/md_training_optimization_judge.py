#!/usr/bin/env python3
"""Judge whether a MicroDuck low-level training recipe is actually optimized.

The project has already been burned by three distinct "looks trained" traps:

1. a DECLARED CLI override that never reached the cfg object (the reward std
   and command-resampling window are only claims until read back from the very
   object the env is built from);
2. a checkpoint chosen on a frozen/constant command, which hides the fact that
   the policy filters out time-varying commands (E3: gain ~0.45, nRMSE > 0.8);
3. a single-seed "improvement" promoted to a recipe decision.

This tool keeps those three apart. It reads the trainer's EFFECTIVE metadata
and the *same* tracking instrument for baseline and candidate, and refuses to
call an improvement real when the instruments differ, the candidate is still
above the usable threshold, or fewer than three seeds were measured.

It is offline and read-only: no board, no intent, no torque, no GPU training.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

USABLE_NRMSE = 0.40
MARGINAL_NRMSE = 0.70
MIN_GAIN_GAIN = 0.15
MIN_SEEDS = 3
DEFAULT_TARGET_WINDOW = (0.1, 0.5)

WINDOW_FLAG = re.compile(r"--env\.commands\.twist\.resampling[-_]time[-_]range")
STD_FLAG = re.compile(r"--env\.rewards\.track[-_]linear[-_]velocity\.params\.std")


def _declared_value(tokens: list[str], flag_re: re.Pattern[str]) -> str | None:
    for i, tok in enumerate(tokens):
        if flag_re.search(tok) and i + 1 < len(tokens):
            return tokens[i + 1]
    return None


def _parse_window(text: str | None) -> list[float] | None:
    if not text:
        return None
    nums = re.findall(r"\d+(?:\.\d+)?", text)
    if len(nums) < 2:
        return None
    lo, hi = float(nums[0]), float(nums[1])
    return [lo, hi] if 0 <= lo <= hi else None


def _parse_std(text: str | None) -> float | None:
    if not text:
        return None
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) and value > 0 else None


def recipe_checks(meta: dict[str, Any], target_window: tuple[float, float]) -> dict[str, Any]:
    """Declared vs effective, and effective vs the follow-command target."""
    passthrough = meta.get("passthrough_args") or []
    if isinstance(passthrough, str):
        passthrough = passthrough.split()
    declared_w = _parse_window(_declared_value(passthrough, WINDOW_FLAG))
    declared_s = _parse_std(_declared_value(passthrough, STD_FLAG))
    effective_w = meta.get("resampling_time_range_effective")
    effective_s = meta.get("track_linear_velocity_std_effective")

    checks: list[dict[str, Any]] = []
    if declared_w is not None:
        ok = effective_w is not None and [float(x) for x in effective_w] == declared_w
        checks.append({"id": "EFFECTIVE_WINDOW", "pass": bool(ok),
                       "declared": declared_w, "effective": effective_w})
    else:
        checks.append({"id": "EFFECTIVE_WINDOW", "pass": False,
                       "declared": declared_w, "effective": effective_w,
                       "note": "no declared override in metadata; cannot prove the "
                               "window the run actually saw"})
    if declared_s is not None:
        ok = (isinstance(effective_s, (int, float))
              and abs(float(effective_s) - declared_s) <= 1e-9 * max(1.0, declared_s))
        checks.append({"id": "EFFECTIVE_REWARD_STD", "pass": bool(ok),
                       "declared": declared_s, "effective": effective_s})
    else:
        checks.append({"id": "EFFECTIVE_REWARD_STD", "pass": effective_s is not None,
                       "declared": declared_s, "effective": effective_s,
                       "note": "no declared std override; effective value is provenance"})

    if effective_w is None or len(effective_w) != 2:
        window_fit = False
    else:
        window_fit = ([float(effective_w[0]), float(effective_w[1])]
                      == [float(target_window[0]), float(target_window[1])])
    checks.append({"id": "FOLLOW_WINDOW_FIT", "pass": window_fit,
                   "target": list(target_window), "effective": effective_w})
    return {"checks": checks, "declared_window": declared_w,
            "effective_window": effective_w,
            "declared_std": declared_s, "effective_std": effective_s}


def _records(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict)]
    if isinstance(raw, dict):
        return [raw]
    return []


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    s = sorted(values)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def eval_summary(raw: Any) -> dict[str, Any]:
    """Summarize a tracking-eval JSON with ONLY time-varying periods (period>0)."""
    rows = [r for r in _records(raw) if float(r.get("period_s") or 0.0) > 0.0]
    nrmse, gain, lag_expl, falls, seeds = [], [], [], [], set()
    instruments: set[tuple[Any, ...]] = set()
    for r in rows:
        h = r.get("headline") or {}
        v = h.get("nrmse_vx_best")
        if isinstance(v, (int, float)) and math.isfinite(float(v)):
            nrmse.append(float(v))
        g = h.get("gain")
        if isinstance(g, (int, float)) and math.isfinite(float(g)):
            gain.append(float(g))
        le = (r.get("vx_tracking") or {}).get("lag_explains") or {}
        if isinstance(le.get("p50"), (int, float)):
            lag_expl.append(float(le["p50"]))
        falls.append(float(r.get("terminated_frac") or 0.0))
        if r.get("seed") is not None:
            seeds.add(str(r["seed"]))
        # Seed is deliberately NOT part of the instrument: a multi-seed sweep
        # must stay comparable. Only the measurement apparatus belongs here.
        instruments.add((r.get("plant"), r.get("num_envs"), r.get("seconds"),
                         r.get("step_dt"),
                         (r.get("solver") or {}).get("after", {}).get("iterations"),
                         (r.get("solver") or {}).get("after", {}).get("ls_iterations")))
    return {
        "n_dynamic": len(rows),
        "nrmse_median": _median(nrmse),
        "gain_median": _median(gain),
        "lag_explains_median": _median(lag_expl),
        "fall_max": max(falls) if falls else None,
        "seeds": sorted(seeds),
        "instruments": sorted(str(x) for x in instruments),
        "usable": bool(nrmse) and _median(nrmse) is not None and _median(nrmse) <= USABLE_NRMSE,
    }


def _instrument_mismatch(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return len(set(a["instruments"]) | set(b["instruments"])) > 1


def judge(meta: dict[str, Any] | None, baseline_raw: Any,
          candidate_raw: Any | None = None,
          target_window: tuple[float, float] = DEFAULT_TARGET_WINDOW) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    if meta is not None:
        r = recipe_checks(meta, target_window)
        checks.extend(r["checks"])
    else:
        checks.append({"id": "META_PRESENT", "pass": False,
                       "note": "no heading_meta supplied; recipe cannot be verified"})

    base = eval_summary(baseline_raw)
    checks.append({"id": "BASELINE_DYNAMIC", "pass": base["n_dynamic"] > 0,
                   "n_dynamic": base["n_dynamic"]})
    if not base["n_dynamic"]:
        return _finish("UNVERIFIED_NO_DYNAMIC_PERIOD", checks, base, None)

    if candidate_raw is None:
        failed = [c for c in checks if not c["pass"]]
        # A default 3-8 s window and a ~0.45 gain are the known E3 signature.
        under = (base["gain_median"] is not None
                 and base["gain_median"] < 1.0 - MIN_GAIN_GAIN)
        rootcause = ("COMMAND_CHANNEL_UNDERRESPONSIVE" if under
                     else "NO_CANDIDATE_CHECKPOINT")
        verdict = "TRAINING_OPTIMIZATION_NEEDED" if under else "NO_CANDIDATE_CHECKPOINT"
        if not failed and not under:
            verdict = "TRAINING_OBJECTIVE_ALREADY_MET"
        return _finish(verdict, checks, base, None, rootcause=rootcause)

    cand = eval_summary(candidate_raw)
    checks.append({"id": "CANDIDATE_DYNAMIC", "pass": cand["n_dynamic"] > 0,
                   "n_dynamic": cand["n_dynamic"]})
    if not cand["n_dynamic"]:
        return _finish("UNVERIFIED_NO_DYNAMIC_PERIOD", checks, base, cand)
    mismatch = _instrument_mismatch(base, cand)
    checks.append({"id": "SAME_INSTRUMENT", "pass": not mismatch,
                   "baseline": base["instruments"], "candidate": cand["instruments"]})
    if mismatch:
        return _finish("INSTRUMENT_MISMATCH", checks, base, cand)

    gain_delta = ((cand["gain_median"] - base["gain_median"])
                  if cand["gain_median"] is not None and base["gain_median"] is not None
                  else None)
    checks.append({"id": "GAIN_IMPROVED", "pass": gain_delta is not None
                   and gain_delta >= MIN_GAIN_GAIN, "delta": gain_delta,
                   "min_delta": MIN_GAIN_GAIN})
    checks.append({"id": "USABLE_NRMSE", "pass": cand["usable"],
                   "median": cand["nrmse_median"], "threshold": USABLE_NRMSE})
    checks.append({"id": "NO_NEW_FALL", "pass": cand["fall_max"] is not None
                   and base["fall_max"] is not None
                   and cand["fall_max"] <= base["fall_max"] + 1e-9,
                   "baseline": base["fall_max"], "candidate": cand["fall_max"]})
    n_seeds = len(set(base["seeds"]) | set(cand["seeds"]))
    checks.append({"id": "MULTI_SEED", "pass": n_seeds >= MIN_SEEDS,
                   "seeds": sorted(set(base["seeds"]) | set(cand["seeds"])),
                   "min_seeds": MIN_SEEDS})

    hard = [c for c in checks if not c["pass"]]
    verdict = ("TRAINING_OPTIMIZATION_PASS" if not hard else
               "PILOT_SIGNAL_ONLY" if n_seeds < MIN_SEEDS
               and cand["usable"] and gain_delta is not None
               and gain_delta >= MIN_GAIN_GAIN and
               not any(c["id"] in ("SAME_INSTRUMENT", "NO_NEW_FALL") and not c["pass"]
                       for c in checks)
               else "TRAINING_OPTIMIZATION_REJECTED")
    if verdict == "TRAINING_OPTIMIZATION_PASS":
        rootcause = "SAME_INSTRUMENT_MULTISEED_GAIN_CONFIRMED"
    elif verdict == "PILOT_SIGNAL_ONLY":
        rootcause = "PILOT_GAIN_SEEN_SINGLE_SEED"
    else:
        rootcause = "IMPROVEMENT_NOT_PROVEN"
    return _finish(verdict, checks, base, cand, rootcause=rootcause)


def _finish(verdict: str, checks: list[dict[str, Any]],
            baseline: dict[str, Any], candidate: dict[str, Any] | None,
            rootcause: str = "") -> dict[str, Any]:
    passed = sum(1 for c in checks if c["pass"])
    return {"verdict": verdict, "rootcause": rootcause,
            "checks": checks, "pass": passed, "fail": len(checks) - passed,
            "baseline": baseline, "candidate": candidate,
            "ship_verdict": "NOT_SHIPPABLE"}


def _selftest() -> int:
    meta_ok = {"passthrough_args": [
        "--env.commands.twist.resampling-time-range", "0.1,0.5",
        "--env.rewards.track_linear_velocity.params.std", "0.22360679775"],
        "resampling_time_range_effective": [0.1, 0.5],
        "track_linear_velocity_std_effective": 0.22360679775}
    bad_fail = {"headline": {"nrmse_vx_best": 1.05, "gain": 0.45},
                "vx_tracking": {"lag_explains": {"p50": 0.02}},
                "period_s": 1.0, "terminated_frac": 0.0,
                "plant": "hd1910_kp8", "num_envs": 24, "seconds": 12,
                "step_dt": 0.02, "seed": 11,
                "solver": {"after": {"iterations": 100, "ls_iterations": 50}}}
    good = {**bad_fail, "headline": {"nrmse_vx_best": 0.32, "gain": 0.78}}
    cases: list[tuple[str, bool]] = []

    r = judge(meta_ok, [bad_fail])
    cases.append(("E3 signature -> optimization needed",
                  r["verdict"] == "TRAINING_OPTIMIZATION_NEEDED"
                  and r["rootcause"] == "COMMAND_CHANNEL_UNDERRESPONSIVE"))

    r = judge(meta_ok, [bad_fail], [good, {**good, "seed": 12}, {**good, "seed": 13}])
    cases.append(("3 seeds, usable, gain +0.33 -> pass",
                  r["verdict"] == "TRAINING_OPTIMIZATION_PASS"
                  and r["rootcause"] == "SAME_INSTRUMENT_MULTISEED_GAIN_CONFIRMED"))

    r = judge(meta_ok, [bad_fail], [good])
    cases.append(("single seed -> pilot only", r["verdict"] == "PILOT_SIGNAL_ONLY"))

    r = judge({"passthrough_args": ["--env.commands.twist.resampling-time-range", "3.0,8.0"],
               "resampling_time_range_effective": [0.1, 0.5],
               "track_linear_velocity_std_effective": 0.22360679775}, [bad_fail])
    cases.append(("declared != effective -> recipe check red",
                  not all(c["pass"] for c in r["checks"] if c["id"] == "EFFECTIVE_WINDOW")))

    r = judge({"passthrough_args": [
        "--env.rewards.track_linear_velocity.params.std", "0.22360679775"],
        "resampling_time_range_effective": [0.1, 0.5]}, [bad_fail])
    cases.append(("declared std without effective field -> red",
                  not all(c["pass"] for c in r["checks"]
                          if c["id"] == "EFFECTIVE_REWARD_STD")))

    r = judge(meta_ok, [bad_fail], [{**good, "num_envs": 64}])
    cases.append(("different envs -> instrument mismatch",
                  r["verdict"] == "INSTRUMENT_MISMATCH"))

    still_bad = {**good, "headline": {"nrmse_vx_best": 0.85, "gain": 0.78}}
    r = judge(meta_ok, [bad_fail], [still_bad])
    cases.append(("above usable despite gain -> rejected",
                  r["verdict"] == "TRAINING_OPTIMIZATION_REJECTED"))

    r = judge(meta_ok, [{**bad_fail, "period_s": 0.0}])
    cases.append(("constant command only -> unverified",
                  r["verdict"] == "UNVERIFIED_NO_DYNAMIC_PERIOD"))

    print(f"SELFTEST {sum(1 for _, ok in cases if ok)}/{len(cases)} "
          f"{'ALL_PASS' if all(ok for _, ok in cases) else 'FAIL'}")
    for name, ok in cases:
        print(f"  {'PASS' if ok else 'FAIL'} {name}")
    return 0 if all(ok for _, ok in cases) else 1


def _load(path: str | None) -> Any:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--meta", help="heading_meta_<run>.json with effective readbacks")
    ap.add_argument("--baseline", help="eval_tracking JSON for the baseline checkpoint")
    ap.add_argument("--candidate", help="eval_tracking JSON for the tuned checkpoint")
    ap.add_argument("--target-window", default="0.1,0.5")
    ap.add_argument("--out", help="write the verdict JSON here")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.baseline:
        ap.error("--baseline is required outside --selftest")
    target = _parse_window(a.target_window) or list(DEFAULT_TARGET_WINDOW)
    result = judge(_load(a.meta), _load(a.baseline), _load(a.candidate),
                   (target[0], target[1]))
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if a.out:
        p = Path(a.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
    print(f"VERDICT {result['verdict']} PASS {result['pass']} FAIL {result['fail']} "
          f"rootcause={result['rootcause']}")
    print(f"baseline nrmse={result['baseline']['nrmse_median']} "
          f"gain={result['baseline']['gain_median']}")
    if result["candidate"]:
        print(f"candidate nrmse={result['candidate']['nrmse_median']} "
              f"gain={result['candidate']['gain_median']} "
              f"seeds={result['candidate']['seeds']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
