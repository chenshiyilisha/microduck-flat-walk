#!/usr/bin/env python3
"""PATH_3 body-coupling INTERVAL judge: replace a binary gate with a range.

The single-trace judge (md_propulsion_locus_judge.diagnose) applies a hard
BODY_DEPTH_MIN=0.20 cut on the normalised 1 Hz body modulation depth. On the
real three-seed traces (2026-12-12) body_depth = 0.134/0.235/0.270 straddles
that cut while body_amp_ratio = 0.40/0.58/0.37 all clear the absolute 0.10
gate. So a single seed's binary verdict is seed noise, not physics.

This judge reuses diagnose() on >=3 same-instrument traces and classifies the
body-coupling gate by INTERVAL, not by one point:
  * observed range [min, max]          -> primary decision (honest at n=3)
  * mean +/- t(0.975, n-1) * SEM        -> conservative 95% CI, context only

Verdicts:
  BODY_AMP_DEFICIT_CONFIRMED           absolute 1 Hz amplitude gate unmet (all seeds)
  BODY_COUPLING_DEFICIT_CONFIRMED      observed range entirely BELOW threshold
  BODY_COUPLING_SUFFICIENT_CONFIRMED   observed range entirely ABOVE threshold
  BODY_COUPLING_BORDERLINE             range straddles threshold -> UNVERIFIED
  UNVERIFIED_*                         too few seeds / mixed instruments / bad data

`verified` is True only for a *_CONFIRMED verdict; BORDERLINE is explicitly
False so it can never be silently read as PASS. The injected _diag callable is
for deterministic unit tests with exact metric values; production always uses
the real diagnose().

Pure Python, offline, read-only. No board, no intent, no torque, no training.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from md_propulsion_locus_judge import (  # noqa: E402
    BODY_AMP_RATIO_MIN, BODY_DEPTH_MIN, diagnose,
)
from md_propulsion_multiseed_judge import (  # noqa: E402
    PROV_KEYS, _as_float, _get,
)

MIN_SEEDS = 3

# Student's t, two-tailed 0.975 critical values (standard statistical tables),
# keyed by degrees of freedom. df = n - 1; n=3 -> df=2 -> 4.303. For df>60 the
# normal approximation 1.960 is used and the source is reported explicitly
# rather than silently extrapolating the table.
T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571,
        6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262, 10: 2.228,
        15: 2.131, 20: 2.086, 30: 2.042, 60: 2.000}


def _tcrit(df: int) -> tuple[float, str]:
    if df in T975:
        return T975[df], "student_t_table"
    if df < 1:
        return 0.0, "undefined"
    return 1.960, "normal_approx_df_gt_60"


def _interval(vals: list[float], threshold: float) -> dict:
    n = len(vals)
    mean = statistics.mean(vals)
    sd = statistics.stdev(vals) if n >= 2 else 0.0
    sem = sd / math.sqrt(n) if n >= 2 else 0.0
    df = n - 1
    t, t_src = _tcrit(df)
    half = t * sem
    lo95, hi95 = mean - half, mean + half
    return {
        "n": n,
        "values": [round(v, 4) for v in vals],
        "min": round(min(vals), 4),
        "max": round(max(vals), 4),
        "mean": round(mean, 4),
        "median": round(statistics.median(vals), 4),
        "stdev": round(sd, 4),
        "sem": round(sem, 4),
        "threshold": threshold,
        "ci95_t": [round(lo95, 4), round(hi95, 4)],
        "ci95_source": t_src,
        "t_crit": round(t, 3),
        "df": df,
        "range_straddles_threshold": bool(min(vals) <= threshold <= max(vals)),
        "ci95_straddles_threshold": bool(lo95 <= threshold <= hi95),
    }


def judge(trace_list: list[dict], _diag=diagnose) -> dict:
    """Input: list of raw trace dicts (provenance + diagnose fields)."""
    n = len(trace_list)
    if n < MIN_SEEDS:
        return {"verdict": "UNVERIFIED_TOO_FEW_SEEDS", "n_seeds": n,
                "required": MIN_SEEDS, "verified": False}

    diags = [_diag(tr) for tr in trace_list]
    provs = [{k: tr.get(k) for k in PROV_KEYS} for tr in trace_list]
    mismatched = [k for k in PROV_KEYS
                  if len({str(p.get(k)) for p in provs}) > 1]
    if mismatched:
        return {"verdict": "UNVERIFIED_MIXED_INSTRUMENTS", "n_seeds": n,
                "provenance_mismatch": mismatched, "provenance": provs,
                "verified": False}

    depth = [_as_float(_get(d, "body_depth")) for d in diags]
    ratio = [_as_float(_get(d, "body_amp_ratio")) for d in diags]
    if any(v is None for v in depth + ratio):
        return {"verdict": "UNVERIFIED_INVALID_METRICS", "n_seeds": n,
                "body_depth_values": depth, "body_amp_ratio_values": ratio,
                "verified": False}

    depth_iv = _interval(depth, BODY_DEPTH_MIN)
    ratio_iv = _interval(ratio, BODY_AMP_RATIO_MIN)

    # Absolute amplitude gate first: if the 1 Hz body signal itself is tiny on
    # every seed, "coupling sufficient" would be a scale artefact of the
    # normalised depth (the exact trap the locus judge's ratio gate guards).
    if ratio_iv["max"] < BODY_AMP_RATIO_MIN:
        verdict = "BODY_AMP_DEFICIT_CONFIRMED"
    elif depth_iv["range_straddles_threshold"]:
        # Honest outcome on the real data: observed seeds fall on both sides
        # of the cut, so a binary PASS/FAIL is not supportable.
        verdict = "BODY_COUPLING_BORDERLINE"
    elif depth_iv["max"] < BODY_DEPTH_MIN:
        verdict = "BODY_COUPLING_DEFICIT_CONFIRMED"
    else:
        verdict = "BODY_COUPLING_SUFFICIENT_CONFIRMED"

    verified = verdict.endswith("_CONFIRMED")
    recommendation = ""
    if verdict == "BODY_COUPLING_BORDERLINE":
        recommendation = (
            "binary body_depth verdict is a threshold-boundary artefact; do NOT "
            "assert coupling loss or sufficiency from these seeds. Resolve by "
            "adding seeds to narrow the interval and/or collecting foot-reaction "
            "force or loaded frequency-response data (current data gap)."
        )
    elif verdict == "BODY_AMP_DEFICIT_CONFIRMED":
        recommendation = ("absolute 1 Hz body amplitude too small on all seeds; "
                          "a body-coupling claim is not testable from this signal.")

    return {
        "verdict": verdict,
        "verified": verified,
        "n_seeds": n,
        "base_verdicts": [d.get("verdict") for d in diags],
        "provenance": provs,
        "intervals": {"body_depth": depth_iv, "body_amp_ratio": ratio_iv},
        "decision_basis": "observed_range",
        "explanation": (
            "Primary decision uses the observed [min,max] range because at n=3 "
            "the t-based 95% CI is intentionally conservative and wide; it is "
            "reported for context, not to fabricate precision."
        ),
        "recommendation": recommendation,
        "thresholds": {
            "min_seeds": MIN_SEEDS,
            "body_depth_min": BODY_DEPTH_MIN,
            "body_amp_ratio_min": BODY_AMP_RATIO_MIN,
            "prov_keys": list(PROV_KEYS),
        },
    }


def _selftest() -> int:
    """Synthetic metrics via injection: every break must go red; plus one real
    diagnose() integration case so field extraction is not left untested."""
    def stub(depth: float, ratio: float) -> dict:
        return {"verdict": "NO_LOSS_DETECTED",
                "body_depth": depth, "body_amp_ratio": ratio}

    def trs(n: int, **over) -> list[dict]:
        out = []
        for i in range(n):
            d = {"_idx": i, "checkpoint": "ck", "plant": "hd1910_kp8",
                 "period_s": 1.0, "step_dt": 0.02}
            for k, v in over.items():
                if str(i) in v:
                    d.update(v[str(i)])
            out.append(d)
        return out

    def diag_map(diags: list[dict]):
        return lambda tr: diags[tr["_idx"]]

    cases = []

    def add(name, traces, diag, want, want_verified):
        cases.append((name, traces, diag, want, want_verified))

    add("all seeds below threshold -> deficit confirmed",
        trs(3),
        diag_map([stub(0.10, 0.4), stub(0.12, 0.5), stub(0.15, 0.45)]),
        "BODY_COUPLING_DEFICIT_CONFIRMED", True)
    add("all seeds above threshold -> sufficient confirmed",
        trs(3),
        diag_map([stub(0.30, 0.4), stub(0.35, 0.5), stub(0.40, 0.45)]),
        "BODY_COUPLING_SUFFICIENT_CONFIRMED", True)
    add("range straddles threshold -> borderline, NOT verified",
        trs(3),
        diag_map([stub(0.134, 0.403), stub(0.235, 0.579), stub(0.270, 0.374)]),
        "BODY_COUPLING_BORDERLINE", False)
    add("absolute amplitude unmet on all seeds -> amp deficit",
        trs(3),
        diag_map([stub(0.30, 0.05), stub(0.35, 0.06), stub(0.40, 0.04)]),
        "BODY_AMP_DEFICIT_CONFIRMED", True)
    add("mixed plant provenance -> unverified",
        trs(3, plant={"1": {"plant": "xl330"}}),
        diag_map([stub(0.134, 0.4), stub(0.235, 0.5), stub(0.270, 0.4)]),
        "UNVERIFIED_MIXED_INSTRUMENTS", False)
    add("only two seeds -> unverified",
        trs(2),
        diag_map([stub(0.1, 0.4), stub(0.3, 0.4)]),
        "UNVERIFIED_TOO_FEW_SEEDS", False)
    add("NaN metric -> unverified invalid",
        trs(3),
        diag_map([stub(0.1, 0.4), stub(float("nan"), 0.4), stub(0.3, 0.4)]),
        "UNVERIFIED_INVALID_METRICS", False)

    # Real diagnose() integration: a clean 1 Hz body/armature clone should
    # extract finite intervals and land on a confirmed-sufficient verdict.
    dt, m, period = 0.02, 200, 1.0
    tt = [k * dt for k in range(m)]
    real = {
        "cmd_vx": [0.3 + 0.1 * math.sin(2 * math.pi * x) for x in tt],
        "meas_vx": [0.3 + 0.1 * math.sin(2 * math.pi * x) for x in tt],
        "action": [[0.5 + 0.25 * math.sin(2 * math.pi * x)] * 14 for x in tt],
        "joint_pos": [[0.5 + 0.20 * math.sin(2 * math.pi * x)] * 14 for x in tt],
        "joint_pos_target": [[0.5 + 0.24 * math.sin(2 * math.pi * x)] * 14 for x in tt],
        "contact_found": [[bool(math.sin(2 * math.pi * x) > 0),
                           bool(math.sin(2 * math.pi * x) <= 0)] for x in tt],
        "step_dt": dt, "n_warm": 0, "period_s": period,
        "checkpoint": "ck", "plant": "hd1910_kp8",
    }
    cases.append(("real diagnose() integration -> sufficient confirmed",
                  [dict(real) for _ in range(3)], diagnose,
                  "BODY_COUPLING_SUFFICIENT_CONFIRMED", True))

    ok = 0
    for name, traces, diag, want, want_verified in cases:
        got = judge(traces, _diag=diag)
        good = (got["verdict"] == want and got.get("verified") is want_verified)
        ok += good
        print("%s %s: got=%s verified=%s want=%s/%s" % (
            "PASS" if good else "FAIL", name, got["verdict"],
            got.get("verified"), want, want_verified))
    print("SELFTEST %d/%d %s" % (ok, len(cases),
                                 "ALL_PASS" if ok == len(cases) else "FAIL"))
    return 0 if ok == len(cases) else 2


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
    result = judge(traces)
    result["source_traces"] = a.trace
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("wrote " + a.out)
    di = result.get("intervals", {})
    print("verdict=%s verified=%s n_seeds=%s depth_range=%s ratio_range=%s" % (
        result["verdict"], result.get("verified"), result.get("n_seeds"),
        (di.get("body_depth") or {}).get("values"),
        (di.get("body_amp_ratio") or {}).get("values")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
