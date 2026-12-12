#!/usr/bin/env python3
"""PATH_3 step-2: split LOSS_AFTER_POLICY_OUTPUT into actuator vs propulsion.

Step-1 (md_cmd_channel_diag.py) proved: action is phase-locked to the 1 Hz vx
command, but body velocity is not. That alone CANNOT tell whether
  (a) the actuator/plant did not turn commanded joint motion into real joint
      motion (bandwidth / current / stiction), or
  (b) the joints moved but the gait did not convert that into forward advance
      (foot contact timing / propulsion coupling).

This judge consumes the extended env-0 trace from eval_tracking.py:
  action[14], joint_pos[14], joint_pos_target[14], contact_found[2], meas_vx
and measures, at the command frequency f0=1/period:
  * which joints the policy actually modulates (action depth)
  * how much of that modulation survives as measured joint motion (pos depth)
  * whether feet alternate in contact at f0 (contact depth / duty)
A joint that moves but does not advance the body is a gait/propulsion problem;
a joint that does not move is an actuator/plant problem.

Everything is pure Python, offline, read-only. No board, no intent, no torque,
no training. Verdicts are structural and cross-run drift robust (normalised
modulation depth, not absolute gain).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from md_cmd_channel_diag import _deg, _mod_depth, _phasor  # noqa: E402

REQUIRED = ("cmd_vx", "meas_vx", "action", "joint_pos", "joint_pos_target",
            "contact_found", "step_dt", "n_warm", "period_s")

# Calibrated with synthetic controls in --selftest; recorded in the verdict so
# a future change cannot silently move the bar.
ACT_DEPTH_MIN = 0.20   # a joint with less 1-Hz energy is not "the modulated joint"
MOTION_RATIO_MIN = 0.60  # pos_depth / act_depth for the modulated joints
CONTACT_DEPTH_MIN = 0.15
CONTACT_BAND = (0.5, 5.0)  # gait cadence need NOT equal command frequency
DUTY_MIN, DUTY_MAX = 0.15, 0.85
BODY_DEPTH_MIN = 0.20
BODY_AMP_RATIO_MIN = 0.10  # absolute 1-Hz amplitude vs command; depth alone is scale-free


def _col(rows: list[list[float]], j: int) -> list[float]:
    return [row[j] for row in rows if len(row) > j]


def _median(xs: list[float]) -> float:
    return statistics.median(xs) if xs else 0.0


def _dominant_modulation(sig: list[float], dt: float) -> tuple[float, float]:
    """Strongest modulation depth in the gait band; returns (freq_hz, depth).

    The command is 1 Hz but the walk cadence is a separate oscillator: demanding
    foot contact at f_cmd would wrongly condemn a healthy 2 Hz gait (real 2026-
    12-12 trace: 1 Hz contact depth 0.054 but clear off-command cadence).
    """
    lo, hi = CONTACT_BAND
    best_f, best_d = 0.0, 0.0
    steps = int(round((hi - lo) / 0.1))
    for k in range(steps + 1):
        f = lo + 0.1 * k
        d = _mod_depth(sig, f, dt)
        if d > best_d:
            best_f, best_d = f, d
    return best_f, best_d


def diagnose(trace: dict) -> dict:
    missing = [k for k in REQUIRED if k not in trace]
    if missing:
        return {"verdict": "UNVERIFIED_MISSING_TRACE_FIELDS", "missing": missing}

    dt = float(trace["step_dt"])
    period = float(trace["period_s"])
    f0 = (1.0 / period) if period > 0 else 0.0
    if f0 <= 0:
        return {"verdict": "UNVERIFIED_STATIC_NOT_DIAGNOSTIC", "period_s": period}

    warm = int(trace.get("n_warm", 0))
    act = trace["action"][warm:]
    pos = trace["joint_pos"][warm:]
    tgt = trace["joint_pos_target"][warm:]
    contact = trace["contact_found"][warm:]
    body = trace["meas_vx"][warm:]
    cmd = trace["cmd_vx"][warm:]
    n_joints = min(len(act[0]), len(pos[0]), len(tgt[0])) if act and pos and tgt else 0
    if not act or not pos or not contact or n_joints <= 0:
        return {"verdict": "UNVERIFIED_NO_SAMPLES", "period_s": period}

    act_d, pos_d, tgt_d = [], [], []
    for j in range(n_joints):
        a, q, t = _col(act, j), _col(pos, j), _col(tgt, j)
        act_d.append(_mod_depth(a, f0, dt))
        pos_d.append(_mod_depth(q, f0, dt))
        tgt_d.append(_mod_depth(t, f0, dt))

    modulated = [j for j in range(n_joints) if act_d[j] >= ACT_DEPTH_MIN]
    if not modulated:
        return {
            "verdict": "UNVERIFIED_NO_MODULATED_JOINTS",
            "period_s": period, "f0_hz": f0,
            "action_depth": [round(x, 4) for x in act_d],
            "joint_depth": [round(x, 4) for x in pos_d],
        }

    act_med = _median([act_d[j] for j in modulated])
    pos_med = _median([pos_d[j] for j in modulated])
    tgt_med = _median([tgt_d[j] for j in modulated])
    motion_ratio = pos_med / act_med if act_med > 1e-9 else 0.0

    feet = []
    for k in range(len(contact[0])):
        s = [float(bool(v)) for v in _col(contact, k)]
        dom_f, dom_d = _dominant_modulation(s, dt)
        feet.append({
            "foot": k,
            "duty": round(sum(s) / len(s), 4) if s else 0.0,
            "depth_at_cmd": round(_mod_depth(s, f0, dt), 4),
            "dominant_freq_hz": round(dom_f, 2),
            "dominant_depth": round(dom_d, 4),
        })
    contact_depth = max((f["dominant_depth"] for f in feet), default=0.0)
    duty_sane = any(DUTY_MIN <= f["duty"] <= DUTY_MAX for f in feet)

    body_depth = _mod_depth(body, f0, dt)
    cmd_depth = _mod_depth(cmd, f0, dt)
    # Depth is normalised by each signal's own std, so a tiny 1-Hz component
    # riding on a quiet baseline would still score ~0.7. Gate on ABSOLUTE 1-Hz
    # amplitude relative to the command as well (learned from synthetic
    # negative control where a 0.001 body sine falsely looked perfect).
    body_amp = abs(_phasor(body, f0, dt))
    cmd_amp = abs(_phasor(cmd, f0, dt))
    body_amp_ratio = body_amp / cmd_amp if cmd_amp > 1e-9 else 0.0

    # Structural decision, ordered by causality:
    #   policy output -> joint motion -> foot contact -> body advance
    if motion_ratio < MOTION_RATIO_MIN:
        verdict = "ACTUATOR_MOTION_LOSS"
    elif contact_depth < CONTACT_DEPTH_MIN or not duty_sane:
        verdict = "PROPULSION_CONTACT_LOSS"
    elif body_depth < BODY_DEPTH_MIN or body_amp_ratio < BODY_AMP_RATIO_MIN:
        verdict = "PROPULSION_COUPLING_LOSS"
    else:
        verdict = "NO_LOSS_DETECTED"

    # Phasor: is the surviving joint motion still in phase with the command?
    j_peak = max(modulated, key=lambda j: act_d[j])
    pa = _phasor(_col(act, j_peak), f0, dt)
    pq = _phasor(_col(pos, j_peak), f0, dt)
    pc = _phasor(cmd, f0, dt)
    phasor = {
        "joint": j_peak,
        "action_phase_vs_cmd_deg": round((_deg(pa) - _deg(pc)) % 360, 1),
        "position_phase_vs_cmd_deg": round((_deg(pq) - _deg(pc)) % 360, 1),
        "action_to_position_phase_deg": round((_deg(pq) - _deg(pa)) % 360, 1),
    }

    return {
        "verdict": verdict,
        "period_s": period,
        "f0_hz": f0,
        "n_samples": len(act),
        "n_joints": n_joints,
        "modulated_joints": modulated,
        "action_depth": [round(x, 4) for x in act_d],
        "joint_position_depth": [round(x, 4) for x in pos_d],
        "joint_target_depth": [round(x, 4) for x in tgt_d],
        "modulated_medians": {
            "action": round(act_med, 4), "joint_position": round(pos_med, 4),
            "joint_target": round(tgt_med, 4), "motion_ratio": round(motion_ratio, 4),
        },
        "contact": feet,
        "contact_dominant_depth_max": round(contact_depth, 4),
        "body_depth": round(body_depth, 4),
        "cmd_depth": round(cmd_depth, 4),
        "body_amp": round(body_amp, 5),
        "cmd_amp": round(cmd_amp, 5),
        "body_amp_ratio": round(body_amp_ratio, 4),
        "phasor": phasor,
        "thresholds": {
            "act_depth_min": ACT_DEPTH_MIN, "motion_ratio_min": MOTION_RATIO_MIN,
            "contact_depth_min": CONTACT_DEPTH_MIN,
            "duty_range": [DUTY_MIN, DUTY_MAX], "body_depth_min": BODY_DEPTH_MIN,
            "body_amp_ratio_min": BODY_AMP_RATIO_MIN,
        },
    }


def _selftest() -> int:
    """Synthetic traces with a KNOWN loss location; every break must go red."""
    dt, n, period = 0.02, 300, 1.0
    t = [k * dt for k in range(n)]
    cmd = [0.3 + 0.1 * math.sin(2 * math.pi * x) for x in t]
    action = [[0.5 + 0.25 * math.sin(2 * math.pi * x)] * 14 for x in t]
    joint_ok = [[0.5 + 0.20 * math.sin(2 * math.pi * x)] * 14 for x in t]
    joint_lost = [[0.5 + 0.01 * math.sin(2 * math.pi * 7.3 * x)] * 14 for x in t]
    target_ok = [[0.5 + 0.24 * math.sin(2 * math.pi * x)] * 14 for x in t]
    contact_gait = [[bool(math.sin(2 * math.pi * x) > 0),
                     bool(math.sin(2 * math.pi * x) <= 0)] for x in t]
    contact_stuck = [[True, True] for _ in t]
    # Duty looks sane but the alternation is outside the gait band: must be
    # rejected, otherwise any high-frequency chatter would fake healthy contact.
    contact_fast = [[bool(math.sin(2 * math.pi * 7.3 * x) > 0),
                     bool(math.sin(2 * math.pi * 7.3 * x) <= 0)] for x in t]
    body_follow = [0.3 + 0.10 * math.sin(2 * math.pi * x) for x in t]
    body_flat = [0.3 + 0.001 * math.sin(2 * math.pi * x) for x in t]

    def mk(joint, contact, body):
        return {"cmd_vx": cmd, "meas_vx": body, "action": action,
                "joint_pos": joint, "joint_pos_target": target_ok,
                "contact_found": contact, "step_dt": dt, "n_warm": 0,
                "period_s": period}

    cases = [
        ("joint motion survives, contact and body follow",
         mk(joint_ok, contact_gait, body_follow), "NO_LOSS_DETECTED"),
        ("actuator motion lost",
         mk(joint_lost, contact_gait, body_flat), "ACTUATOR_MOTION_LOSS"),
        ("foot contact stuck (no duty alternation)",
         mk(joint_ok, contact_stuck, body_flat), "PROPULSION_CONTACT_LOSS"),
        ("contact chatters outside gait band",
         mk(joint_ok, contact_fast, body_flat), "PROPULSION_CONTACT_LOSS"),
        ("joints move, gait alternates, body still flat",
         mk(joint_ok, contact_gait, body_flat), "PROPULSION_COUPLING_LOSS"),
        ("static period is not diagnostic",
         {**mk(joint_ok, contact_gait, body_follow), "period_s": 0.0},
         "UNVERIFIED_STATIC_NOT_DIAGNOSTIC"),
    ]
    ok = 0
    for name, tr, want in cases:
        got = diagnose(tr)["verdict"]
        good = got == want
        ok += good
        print(f"{'PASS' if good else 'FAIL'} {name}: got={got} want={want}")
    # Missing-field negative control: an old step-1 trace must NOT be accepted.
    old = mk(joint_ok, contact_gait, body_follow)
    del old["joint_pos"]
    got = diagnose(old)["verdict"]
    good = got == "UNVERIFIED_MISSING_TRACE_FIELDS"
    ok += good
    print(f"{'PASS' if good else 'FAIL'} old trace missing joint_pos: {got}")
    print("SELFTEST %d/%d %s" % (ok, len(cases) + 1, "ALL_PASS" if ok == len(cases) + 1 else "FAIL"))
    return 0 if ok == len(cases) + 1 else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--trace", action="append", default=[])
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.trace:
        ap.error("pass --trace at least once (or --selftest)")
    out = []
    for p in a.trace:
        with open(p, encoding="utf-8") as f:
            d = diagnose(json.load(f))
        d["source_trace"] = p
        out.append(d)
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("wrote " + a.out)
    for d in out:
        mm = d.get("modulated_medians") or {}
        print("%s: %s motion_ratio=%s contact_depth=%s body_depth=%s" % (
            d["source_trace"], d["verdict"], mm.get("motion_ratio"),
            d.get("contact_dominant_depth_max"), d.get("body_depth")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
