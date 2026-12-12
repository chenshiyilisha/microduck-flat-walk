#!/usr/bin/env python3
"""Cross-seed reproducibility gate for the PATH_3 propulsion-locus verdict.

The single-trace judge (md_propulsion_locus_judge.diagnose) classifies ONE
env-0 trace as ACTUATOR_MOTION_LOSS / PROPULSION_CONTACT_LOSS /
PROPULSION_COUPLING_LOSS / NO_LOSS_DETECTED. That is a structural localisation
from a single seed: by the project's own rule (training-leverage judge requires
>=3 seeds before any recipe conclusion) it is NOT a stable finding.

This judge consumes >=3 same-instrument traces (identical checkpoint / plant /
waveform / period / solver / seconds; only --seed differs), re-runs the SAME
diagnose() on each, and decides whether the verdict and its key continuous
metrics are REPRODUCIBLE across seeds or were a one-seed artefact.

It deliberately REUSES diagnose() instead of re-deriving metrics, so a change
in the single-trace algorithm propagates here automatically.

Three green-faking modes are blocked:
  1. one seed happens to produce a verdict  -> verdict agreement gate
  2. key metric sign flips across seeds     -> sign-consistency gate
  3. metrics so scattered they mean nothing -> dispersion gate
  4. traces from different instruments       -> provenance gate

Pure Python, offline, read-only. No board, no intent, no torque, no training.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from md_propulsion_locus_judge import diagnose  # noqa: E402

MIN_SEEDS = 3
# Provenance fields that MUST be identical across seeds for a fair comparison.
PROV_KEYS = ("checkpoint", "plant", "period_s", "step_dt")
# Key continuous metrics whose sign (relative to baseline direction) and spread
# are checked. Values are read from diagnose() output.
METRIC_KEYS = ("modulated_medians.motion_ratio",
               "contact_dominant_depth_max", "body_amp_ratio",
               "phasor.action_to_position_phase_deg")
MAX_REL_SPREAD = 0.60   # (max-min)/max mean per metric above this = not reproducible
PHASE_SPREAD_DEG = 90.0  # phase may drift more; gate separately in degrees


def _get(d: dict, dotted: str):
    cur = d
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _as_float(v) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(v)
        return f if (f == f) else None  # reject NaN
    except (TypeError, ValueError):
        return None


def aggregate(trace_list: list[dict]) -> dict:
    """Input: list of raw trace dicts (each with provenance + diagnose fields)."""
    n = len(trace_list)
    if n < MIN_SEEDS:
        return {"verdict": "UNVERIFIED_TOO_FEW_SEEDS", "n_seeds": n,
                "required": MIN_SEEDS}

    diags, provs = [], []
    for tr in trace_list:
        diags.append(diagnose(tr))
        provs.append({k: tr.get(k) for k in PROV_KEYS})

    verdicts = [d["verdict"] for d in diags]
    # Provenance gate: all instrument-identifying fields must match.
    mismatched = []
    for k in PROV_KEYS:
        vals = [str(p.get(k)) for p in provs]
        if len(set(vals)) > 1:
            mismatched.append(k)

    # Verdict agreement gate.
    uniq = sorted(set(verdicts))
    verdict_agree = len(uniq) == 1
    dominant = uniq[0] if verdict_agree else statistics.mode(verdicts)

    # Per-metric sign + dispersion. Sign is measured against the first seed's
    # sign so a cross-seed flip is caught without hardcoding a direction.
    metrics = {}
    sign_flips = []
    spread_fail = []
    for key in METRIC_KEYS:
        vals = [_as_float(_get(d, key)) for d in diags]
        usable = [v for v in vals if v is not None]
        if len(usable) != n:
            metrics[key] = {"status": "UNVERIFIED_FIELD_MISSING",
                            "values": vals}
            continue
        first_sign = 1 if usable[0] >= 0 else -1
        flips = sum(1 for v in usable if (1 if v >= 0 else -1) != first_sign)
        lo, hi = min(usable), max(usable)
        denom = max(abs(hi), 1e-9)
        rel = (hi - lo) / denom
        if flips:
            sign_flips.append(key)
        limit = PHASE_SPREAD_DEG if "phase" in key else (MAX_REL_SPREAD * 100)
        spread_deg_or_pct = (hi - lo) if "phase" in key else rel * 100
        if spread_deg_or_pct > limit:
            spread_fail.append(key)
        metrics[key] = {
            "status": "OK",
            "values": [round(v, 4) for v in usable],
            "sign_flips": flips,
            "spread_pct" if "phase" not in key else "spread_deg": round(spread_deg_or_pct, 2),
            "limit": limit,
        }

    # Structural segments that are stable across seeds regardless of the
    # binary verdict. These are the claims that survive a verdict flip.
    mm_motion = [_as_float(_get(d, "modulated_medians.motion_ratio")) for d in diags]
    stable_motion = (all(v is not None for v in mm_motion)
                     and min(mm_motion) >= 1.0
                     and (max(mm_motion) - min(mm_motion)) / max(mm_motion) <= MAX_REL_SPREAD)
    contact_dom = [_as_float(_get(d, "contact_dominant_depth_max")) for d in diags]
    stable_contact = (all(v is not None for v in contact_dom)
                      and min(contact_dom) >= 0.15
                      and (max(contact_dom) - min(contact_dom)) / max(contact_dom) <= MAX_REL_SPREAD)
    # A verdict flip may only be labelled "threshold boundary" when every seed's
    # base diagnosis is complete and finite. A NaN/invalid metric poisons that
    # claim - it must stay UNVERIFIED, never wear the "structure stable" tag.
    all_base_valid = (
        all(d.get("verdict") in ("NO_LOSS_DETECTED", "ACTUATOR_MOTION_LOSS",
                                 "PROPULSION_CONTACT_LOSS", "PROPULSION_COUPLING_LOSS")
            for d in diags)
        # A NaN in any tracked metric must invalidate the "structure stable"
        # claim even if diagnose() itself returned a nominal verdict string.
        and all(
            all(_as_float(_get(d, k)) is not None
                for k in METRIC_KEYS
                if _get(d, k) is not None)
            for d in diags
        )
    )
    struct_stable = stable_motion and stable_contact and not mismatched and all_base_valid

    reproducible = (
        not mismatched
        and verdict_agree
        and not sign_flips
        and not spread_fail
        and all(m.get("status") == "OK" for m in metrics.values())
    )
    if mismatched:
        verdict = "UNVERIFIED_MIXED_INSTRUMENTS"
    elif not verdict_agree:
        # Verdict flips but structural segments may still be stable: the flip
        # is then a threshold-boundary artefact, NOT a physics reversal.
        verdict = "STRUCTURE_STABLE_VERDICT_BOUNDARY" if struct_stable else "VERDICT_NOT_REPRODUCIBLE"
    elif sign_flips or spread_fail:
        verdict = "METRICS_NOT_REPRODUCIBLE"
    elif any(m.get("status") != "OK" for m in metrics.values()):
        verdict = "UNVERIFIED_BASE_DIAGNOSIS"
    elif dominant.startswith("UNVERIFIED"):
        verdict = "UNVERIFIED_BASE_DIAGNOSIS"
    else:
        verdict = "REPRODUCIBLE_" + dominant

    return {
        "verdict": verdict,
        "n_seeds": n,
        "verdicts": verdicts,
        "verdict_agree": verdict_agree,
        "dominant_verdict": dominant,
        "provenance": provs,
        "provenance_mismatch": mismatched,
        "metrics": metrics,
        "sign_flip_metrics": sign_flips,
        "spread_fail_metrics": spread_fail,
        "reproducible": reproducible,
        "structural_segments": {
            "motion_ratio_survives": stable_motion,
            "contact_healthy": stable_contact,
            "both_stable_across_seeds": struct_stable,
            "motion_ratio_values": [round(v, 4) if v is not None else None for v in mm_motion],
            "contact_dominant_depth_values": [round(v, 4) if v is not None else None for v in contact_dom],
            "meaning": ("actuator motion and foot contact are seed-stable; "
                        "a verdict flip with these stable is a threshold-boundary "
                        "artefact on the body-coupling gate, not a physics reversal"),
        },
        "thresholds": {"min_seeds": MIN_SEEDS, "prov_keys": list(PROV_KEYS),
                       "max_rel_spread_pct": MAX_REL_SPREAD * 100,
                       "phase_spread_deg": PHASE_SPREAD_DEG},
    }


def _selftest() -> int:
    base = {
        "cmd_vx": [0.3 + 0.1 * _s(i) for i in range(100)],
        "meas_vx": [0.3 + 0.001 * _s(i) for i in range(100)],
        "action": [[0.5 + 0.25 * _s(i)] * 14 for i in range(100)],
        "joint_pos": [[0.5 + 0.20 * _s(i)] * 14 for i in range(100)],
        "joint_pos_target": [[0.5 + 0.24 * _s(i)] * 14 for i in range(100)],
        "contact_found": [[i % 2 == 0, i % 2 == 1] for i in range(100)],
        "step_dt": 0.02, "n_warm": 0, "period_s": 1.0,
        "checkpoint": "ckptA", "plant": "hd1910_kp8",
    }
    def mk(seed=0, **over):
        d = dict(base)
        d.update(over)
        d["_seed"] = seed
        return d

    cases = [
        ("3 seeds identical coupling loss -> reproducible",
         [mk(s) for s in (11, 22, 33)], "REPRODUCIBLE_PROPULSION_COUPLING_LOSS"),
        ("verdict flips but motion/contact stable -> threshold boundary",
         [mk(11), mk(22), mk(33, meas_vx=[0.3 + 0.10 * _s(i) for i in range(100)])],
         "STRUCTURE_STABLE_VERDICT_BOUNDARY"),
        ("verdict flips AND actuator motion lost -> not reproducible",
         [mk(11), mk(22), mk(33, joint_pos=[[0.5 + 0.01 * _s(i * 7.3)] * 14 for i in range(100)],
                      meas_vx=[0.3 + 0.10 * _s(i) for i in range(100)])],
         "VERDICT_NOT_REPRODUCIBLE"),
        ("different plant provenance -> mixed instruments",
         [mk(11), mk(22, plant="xl330"), mk(33)], "UNVERIFIED_MIXED_INSTRUMENTS"),
        ("too few seeds -> unverified",
         [mk(11), mk(22)], "UNVERIFIED_TOO_FEW_SEEDS"),
        ("NaN body -> verdict drifts -> not reproducible",
         [mk(11), mk(22, meas_vx=[float("nan")] * 100), mk(33)],
         "VERDICT_NOT_REPRODUCIBLE"),
        ("all seeds missing a field -> base diagnosis unverified",
         [dict({k: v for k, v in mk(s).items() if k != "contact_found"}) for s in (11, 22, 33)],
         "UNVERIFIED_BASE_DIAGNOSIS"),
    ]
    ok = 0
    for name, trs, want in cases:
        got = aggregate(trs)["verdict"]
        good = got == want
        ok += good
        print(f"{'PASS' if good else 'FAIL'} {name}: got={got} want={want}")
    print("SELFTEST %d/%d %s" % (ok, len(cases), "ALL_PASS" if ok == len(cases) else "FAIL"))
    return 0 if ok == len(cases) else 2


def _s(i: int) -> float:
    import math
    return math.sin(2 * math.pi * i * 0.02)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--trace", action="append", default=[],
                    help="repeatable: one extended trace per seed")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.trace:
        ap.error("pass --trace at least %d times (or --selftest)" % MIN_SEEDS)
    traces = []
    for p in a.trace:
        with open(p, encoding="utf-8") as f:
            traces.append(json.load(f))
    result = aggregate(traces)
    result["source_traces"] = a.trace
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("wrote " + a.out)
    print("verdict=%s n_seeds=%s agree=%s mismatch=%s flips=%s spread_fail=%s" % (
        result["verdict"], result["n_seeds"], result.get("verdict_agree"),
        result.get("provenance_mismatch"), result.get("sign_flip_metrics"),
        result.get("spread_fail_metrics")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
