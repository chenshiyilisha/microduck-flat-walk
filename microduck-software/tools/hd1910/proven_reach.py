#!/usr/bin/env python3
"""HD-1910 proven-reach + stall criteria (Mini Pupper reach.py, adapted to this board).

Why this tool exists
--------------------
Project memory records an open gap: "堵塞/过驱动惩罚 0 命中，须板上线采 target/actual
配对".  Mini Pupper's get-up skill closes the analogous gap with
``getup/data/sku2_proven_reach.json`` + ``eval/reach.py``: mine REAL robot logs
for the range each joint has actually reached (99.5th percentile per bin), then
flag simulated/commanded poses that go beyond it, plus a four-condition stall
detector.  This tool brings that STRUCTURE to HD-1910.

What is / is not taken from Mini Pupper
---------------------------------------
* TAKEN (structure): per-joint binning, 99.5th percentile, min-sample gate,
  ``beyond`` report (commanded & measured vs proven), and the four-condition
  stall conjunction (current / speed / short-of-target / duration).
* NOT taken (numbers): MD-300's 1000 mA / 15 deg/s / 12 deg / 0.15 s are that
  servo's.  All thresholds here are CLI parameters with NO MD-300 defaults —
  you MUST supply board-measured values.  ``--selftest`` uses synthetic values
  only to prove the arithmetic, never as a verdict.
* Source: mangdangroboticsclub/mini_pupper_4_rl@4bdf7cd3, files
  ``mp4_rl/skills/getup/eval/reach.py`` and ``data/sku2_proven_reach.json``.

Board capability (one-hand, already verified)
----------------------------------------------
``tools/hd1910/servo_probe/hd1910_ident.py::telemetry()`` reads regs 56..70 in
ONE transaction: pos=reg56-57 (signed-magnitude), goal=reg67-68 (mirror,
confirmed on hardware), current=reg69-70.  Goal and pos are time-aligned in
the same frame — exactly the ``commanded``/``measured`` pair ReachMeter needs.
The daemon runtime layer is NOT assumed here; this tool consumes CSV/JSON
logs, it does not touch the bus.

Input format
------------
CSV with a header, one row per sample::

    servo,t,pos,goal,cur_ma
    FR_thigh,0.00,1200,1250,23.4
    ...

``pos`` and ``goal`` are in the same unit.  With ``--unit steps`` (default)
both are raw HD-1910 steps (0..4095) and ``--steps-per-rev`` (default 4096)
converts a delta to degrees; with ``--unit deg`` they are passed through.
``--ref-step`` is the stand/reference raw step; deltas are ``v - ref_step``.
If absent, the first sample per servo is used as the reference (logged in the
report so it can be audited).

Usage
-----
    # self-test (synthetic, no hardware): arithmetic + negative control
    python tools/hd1910/proven_reach.py --selftest --json out/reach_selftest.json

    # build a proven-reach profile from real logs
    python tools/hd1910/proven_reach.py --logs run1.csv run2.csv \
        --unit steps --ref-step 2048 --json out/proven_reach.json

    # judge commanded/measured poses against a profile
    python tools/hd1910/proven_reach.py --logs policy.csv --profile out/proven_reach.json \
        --json out/reach_verdict.json

    # stall detection on one log (thresholds are REQUIRED — no MD-300 defaults)
    python tools/hd1910/proven_reach.py --logs run1.csv --stall \
        --stall-current-ma 350 --stall-speed-deg-s 8 --stall-short-deg 10 \
        --stall-min-s 0.2 --json out/stalls.json
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

# Structure constants from Mini Pupper (the method, not the servo numbers).
PERCENTILE = 99.5
MIN_SAMPLES = 20
CRITERIA_VERSION = "hd1910-proven-reach-v1"


def _pct(values, p=PERCENTILE):
    """Linear-interpolated percentile (numpy-free, matches np.percentile for 1-D)."""
    if not values:
        return None
    x = sorted(float(v) for v in values)
    if len(x) == 1:
        return x[0]
    k = (len(x) - 1) * p / 100.0
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return x[int(k)]
    return x[f] + (x[c] - x[f]) * (k - f)


def _read_logs(paths, unit, steps_per_rev, ref_step, pos_col, goal_col, cur_col, t_col, servo_col):
    """Return {servo: list of dict(t, pos_deg, goal_deg, cur_ma)}."""
    by_servo = defaultdict(list)
    defaults = {servo_col: None, t_col: 0.0, pos_col: None, goal_col: None, cur_col: None}
    for p in paths:
        with open(p, newline="", encoding="utf-8-sig") as fh:
            rdr = csv.DictReader(fh)
            missing = [c for c in (servo_col, pos_col) if c not in (rdr.fieldnames or [])]
            if missing:
                raise ValueError(f"{p}: missing columns {missing}; got {rdr.fieldnames}")
            ref = {}
            for row in rdr:
                s = (row.get(servo_col) or defaults[servo_col] or "unknown").strip()
                raw_pos = row.get(pos_col)
                if raw_pos in (None, ""):
                    continue
                pos = float(raw_pos)
                goal_raw = row.get(goal_col)
                goal = float(goal_raw) if goal_raw not in (None, "") else None
                cur_raw = row.get(cur_col)
                cur = float(cur_raw) if cur_raw not in (None, "") else None
                t = float(row.get(t_col) or 0.0)
                if unit == "steps":
                    if s not in ref:
                        ref[s] = float(ref_step) if ref_step is not None else pos
                    scale = 360.0 / steps_per_rev
                    pos_deg = (pos - ref[s]) * scale
                    goal_deg = None if goal is None else (goal - ref[s]) * scale
                else:
                    pos_deg, goal_deg = pos, goal
                by_servo[s].append({"t": t, "pos_deg": pos_deg, "goal_deg": goal_deg,
                                    "cur_ma": cur, "ref": ref.get(s)})
    return dict(by_servo)


def profile_from_logs(by_servo, bins):
    """Proven reach per servo: 99.5th pct of |pos| in each |goal| bin."""
    edges = list(bins)
    out = {}
    for s, rows in sorted(by_servo.items()):
        per_bin = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            vals = [abs(r["pos_deg"]) for r in rows
                    if r["goal_deg"] is not None and lo <= abs(r["goal_deg"]) < hi]
            per_bin.append(round(_pct(vals), 3) if len(vals) >= MIN_SAMPLES else None)
        finite = [v for v in per_bin if v is not None]
        out[s] = {"proven_deg": per_bin, "proven_max_deg": max(finite) if finite else None,
                  "samples": len(rows),
                  "ref": rows[0].get("ref") if rows else None}
    return {"criteria_version": CRITERIA_VERSION, "percentile": PERCENTILE,
            "min_samples": MIN_SAMPLES, "bins_abs_goal_deg": edges, "servos": out}


def judge_against_profile(by_servo, prof):
    """Report commanded(goal) / measured(pos) reach vs proven; negative control is easy to add."""
    edges = prof["bins_abs_goal_deg"]
    beyond = []
    rows = []
    for s, samples in sorted(by_servo.items()):
        pv = prof["servos"].get(s)
        if pv is None:
            continue
        for kind, key in (("commanded", "goal_deg"), ("measured", "pos_deg")):
            per_bin = []
            for lo, hi in zip(edges[:-1], edges[1:]):
                vals = [abs(r[key]) for r in samples if r[key] is not None and lo <= abs(r[key]) < hi]
                per_bin.append(round(_pct(vals), 3) if len(vals) >= MIN_SAMPLES else None)
            peak = max((abs(r[key]) for r in samples if r[key] is not None), default=None)
            rows.append({"servo": s, "kind": kind,
                         "reach_deg": per_bin, "peak_deg": None if peak is None else round(peak, 3)})
            for (lo, hi), v, p in zip(zip(edges[:-1], edges[1:]), per_bin, pv["proven_deg"]):
                # A bin with no proven data (p is None) has NO proven reach => anything is beyond.
                if v is not None and (p is None or v > p):
                    beyond.append({"servo": s, "kind": kind, "bin_abs_goal_deg": [lo, hi],
                                   "deg": v, "proven_deg": p,
                                   "excess_deg": None if p is None else round(v - p, 3)})
    beyond.sort(key=lambda b: (b["excess_deg"] is not None, -(b["excess_deg"] or 0.0)))
    return {"criteria_version": CRITERIA_VERSION, "servos": rows, "beyond": beyond,
            "beyond_count": len(beyond)}


def detect_stalls(by_servo, cur_ma, speed_deg_s, short_deg, min_s):
    """Four-condition conjunction: |current|>cur_ma AND |speed|<speed_deg_s
    AND |goal-pos|>short_deg, held >= min_s.  Speed estimated from pos diff/dt."""
    out = []
    for s, rows in sorted(by_servo.items()):
        run_start = None
        best = None
        for i, r in enumerate(rows):
            if r["cur_ma"] is None or r["goal_deg"] is None or i == 0:
                run_start = None
                continue
            dt = r["t"] - rows[i - 1]["t"]
            if dt <= 0:
                run_start = None
                continue
            spd = abs((r["pos_deg"] - rows[i - 1]["pos_deg"]) / dt)
            short = abs(r["goal_deg"] - r["pos_deg"])
            hit = abs(r["cur_ma"]) > cur_ma and spd < speed_deg_s and short > short_deg
            if hit:
                if run_start is None:
                    run_start = r["t"]
                held = r["t"] - run_start
                if held >= min_s and (best is None or held > best["held_s"]):
                    best = {"servo": s, "t_start": run_start, "t_end": r["t"],
                            "held_s": round(held, 3), "pos_deg": round(r["pos_deg"], 3),
                            "goal_deg": round(r["goal_deg"], 3),
                            "cur_ma": round(r["cur_ma"], 2), "speed_deg_s": round(spd, 3),
                            "short_deg": round(short, 3)}
            else:
                run_start = None
        if best:
            out.append(best)
    return {"criteria_version": CRITERIA_VERSION,
            "thresholds": {"current_ma": cur_ma, "speed_deg_s": speed_deg_s,
                           "short_deg": short_deg, "min_s": min_s},
            "stalls": out, "stall_count": len(out)}


def _selftest():
    """Synthetic data: prove arithmetic + negative controls. No board numbers."""
    chk = []
    def ck(name, cond, detail=""):
        chk.append({"name": name, "pass": bool(cond), "detail": detail})

    bins = [0, 10, 20, 30, 40]
    # 60 samples at goal 15deg with pos <= 8deg, 60 at goal 25 with pos <= 18.
    rows = []
    for i in range(60):
        rows.append({"t": i * 0.02, "pos_deg": 6.0 + (i % 5) * 0.5, "goal_deg": 15.0, "cur_ma": 20.0})
    for i in range(60, 120):
        rows.append({"t": i * 0.02, "pos_deg": 15.0 + (i % 5) * 0.6, "goal_deg": 25.0, "cur_ma": 20.0})
    prof = profile_from_logs({"FR_thigh": rows}, bins)
    p0 = prof["servos"]["FR_thigh"]["proven_deg"][1]  # 10-20 deg bin
    ck("proven 99.5pct in bin", p0 is not None and 7.5 < p0 < 9.5, f"p0={p0}")
    ck("min-sample gate", prof["servos"]["FR_thigh"]["proven_deg"][3] is None)

    good = {"FR_thigh": [{"t": i * 0.02, "pos_deg": 7.5, "goal_deg": 15.0, "cur_ma": 20.0}
                          for i in range(10)]}
    # min_samples is 20: a single 10-sample row must be suppressed (no false beyond).
    vg = judge_against_profile(good, prof)
    ck("below-min-samples suppressed", vg["beyond_count"] == 0, f"beyond={vg['beyond_count']}")
    bad = {"FR_thigh": [{"t": i * 0.02, "pos_deg": 30.0, "goal_deg": 15.0, "cur_ma": 20.0}
                         for i in range(30)]}
    vb = judge_against_profile(bad, prof)
    ck("beyond-proven detected", vb["beyond_count"] > 0, f"beyond={vb['beyond_count']}")

    st = [{"t": i * 0.02, "pos_deg": 10.0, "goal_deg": 30.0, "cur_ma": 500.0} for i in range(30)]
    sr = detect_stalls({"FR_thigh": st}, cur_ma=350, speed_deg_s=8, short_deg=10, min_s=0.2)
    ck("stall positive", sr["stall_count"] == 1, f"n={sr['stall_count']}")
    sr2 = detect_stalls({"FR_thigh": [{"t": i * 0.02, "pos_deg": 10.0, "goal_deg": 30.0, "cur_ma": 20.0}
                                      for i in range(30)]},
                        cur_ma=350, speed_deg_s=8, short_deg=10, min_s=0.2)
    ck("stall negative control (low current)", sr2["stall_count"] == 0, f"n={sr2['stall_count']}")
    return {"criteria_version": CRITERIA_VERSION, "selftest": chk,
            "all_pass": all(c["pass"] for c in chk)}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true", help="synthetic arithmetic + negative controls; no hardware")
    ap.add_argument("--logs", nargs="+", default=[], help="CSV log(s): servo,t,pos,goal,cur_ma")
    ap.add_argument("--profile", help="proven-reach JSON from a previous --logs run")
    ap.add_argument("--bins", nargs="+", type=float, default=[0, 5, 10, 20, 30, 45, 60, 90, 120],
                    help="absolute-goal bin edges (deg)")
    ap.add_argument("--unit", choices=["steps", "deg"], default="steps")
    ap.add_argument("--steps-per-rev", type=float, default=4096.0)
    ap.add_argument("--ref-step", type=float, default=None, help="stand/reference raw step; default first sample per servo")
    ap.add_argument("--pos-col", default="pos")
    ap.add_argument("--goal-col", default="goal")
    ap.add_argument("--cur-col", default="cur_ma")
    ap.add_argument("--t-col", default="t")
    ap.add_argument("--servo-col", default="servo")
    ap.add_argument("--stall", action="store_true", help="run four-condition stall detection")
    ap.add_argument("--stall-current-ma", type=float)
    ap.add_argument("--stall-speed-deg-s", type=float)
    ap.add_argument("--stall-short-deg", type=float)
    ap.add_argument("--stall-min-s", type=float)
    ap.add_argument("--json", dest="json_out", help="write result JSON here (also printed compactly)")
    a = ap.parse_args(argv)

    if a.selftest:
        res = _selftest()
    else:
        if not a.logs:
            ap.error("need --logs (or --selftest)")
        data = _read_logs(a.logs, a.unit, a.steps_per_rev, a.ref_step,
                          a.pos_col, a.goal_col, a.cur_col, a.t_col, a.servo_col)
        if a.profile:
            prof = json.loads(Path(a.profile).read_text(encoding="utf-8"))
            res = judge_against_profile(data, prof)
        else:
            res = profile_from_logs(data, a.bins)
        if a.stall:
            miss = [n for n, v in (("--stall-current-ma", a.stall_current_ma),
                                   ("--stall-speed-deg-s", a.stall_speed_deg_s),
                                   ("--stall-short-deg", a.stall_short_deg),
                                   ("--stall-min-s", a.stall_min_s)) if v is None]
            if miss:
                ap.error("stall thresholds are REQUIRED (no MD-300 defaults): " + ", ".join(miss))
            res["stall"] = detect_stalls(data, a.stall_current_ma, a.stall_speed_deg_s,
                                         a.stall_short_deg, a.stall_min_s)

    text = json.dumps(res, ensure_ascii=False, indent=2)
    if a.json_out:
        Path(a.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json_out).write_text(text + "\n", encoding="utf-8")
    # Compact summary to stdout; full JSON goes to file (or stdout if no file).
    if a.json_out:
        if "selftest" in res:
            print(f"[reach] selftest {sum(c['pass'] for c in res['selftest'])}/{len(res['selftest'])} "
                  f"{'PASS' if res['all_pass'] else 'FAIL'}")
        elif "beyond" in res:
            print(f"[reach] beyond_count={res['beyond_count']}")
        else:
            print(f"[reach] profiled {len(res['servos'])} servos")
        if "stall" in res:
            print(f"[reach] stall_count={res['stall']['stall_count']}")
    else:
        print(text)
    return 0 if res.get("all_pass", True) else 1


if __name__ == "__main__":
    sys.exit(main())
