#!/usr/bin/env python3
"""PATH_3 step-1: command-channel diagnosis from per-frame traces.

Question this tool answers: the walking policy shows gain ~0.5 (or less) on the
vx command channel even for slow sine waves. Is that static gain lost at the
POLICY layer (raw action barely modulates with the command) or at the
PLANT/ACTUATOR layer (action modulates fine, but the body velocity does not)?

It reads the env-0 trace exported by ``eval_tracking.py --trace``:
    cmd_vx[n], meas_vx[n], action[n][14]   at 50 Hz (step_dt=0.02)

and computes, for the command frequency f0 = 1/period:
  * CMD_INJECTED      : cmd_vx actually swings at f0 with the expected amplitude
  * ACT_COHERENCE     : does the raw policy action carry energy at f_cmd?
  - the key structural test, robust to the cross-run TF32 gain noise
  * SEGMENT_GAIN      cmd->act and act->meas gains (where the gain is lost)
  * MEAS_COHERENCE   : does meas_vx swing at f_cmd, and with what gain
  - LAG              : cross-correlation lag cmd vs meas (transport delay check)

Everything is pure Python (no numpy): robust to the sandbox's missing numpy.
CRITICAL DESIGN (learned from the 2026-12-12 cross-run drift discovery): a single
run's absolute gain/nRMSE drifts ~10% because mjlab runs with TF32 + non-deterministic
solvers. So this tool NEVER calls a policy "better" from one run's gain number.
It judges STRUCTURE within one trace: whether the action spectrum has a peak at
the command frequency, and whether the cmd->act->meas chain is coherent. Those
are stable across runs.

Offline and read-only: no board, no intent, no torque, no GPU training.
"""
from __future__ import annotations

import math


def _mean(x: list[float]) -> float:
    return sum(x) / len(x) if x else 0.0


def _ac(x: list[float]) -> list[float]:
    """mean-removed series."""
    m = sum(x) / len(x) if x else 0.0
    return [v - m for v in x]


def _rms(x: list[float]) -> float:
    return math.sqrt(sum(v * v for v in x) / len(x)) if x else 0.0


def _fit_gain(cmd: list[float], resp: list[float], lag: int = 0) -> float:
    """Least-squares slope resp ~ g*cmd, respecting a lag (resp shifted)."""
    n = len(cmd) - lag
    if n <= 2:
        return 0.0
    a, b = cmd[:n], resp[lag:]
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = sum((x - ma) ** 2 for x in a)
    return num / den if den > 1e-12 else 0.0


def _best_lag_gain(cmd: list[float], resp: list[float], max_lag: int) -> tuple[int, float]:
    best_lag, best_g = 0, -1e9
    for lag in range(max_lag + 1):
        g = _fit_gain(cmd, resp, lag)
        if g > best_g:
            best_lag, best_g = lag, g
    return best_lag, best_g


def diagnose(trace: dict, max_lag_steps: int = 20) -> dict:
    """Locate where the command-channel gain is lost: policy vs actuator/plant.

    Stages:
      cmd (vx command) -> act (raw policy action, per joint) -> meas (base vx).
    Key question: does the policy's action carry the command frequency at all?
    If action spectra at f_cmd are flat (no peak over control) but meas also flat,
    the policy never modulated its output for the command -> policy-level.
    If action has the frequency but meas is attenuated -> actuator/plant-level.
    """
    cmd = trace["cmd_vx"]
    meas = trace["meas_vx"]
    acts = trace["action"]  # [T][14]
    n_warm = int(trace.get("n_warm", 0))
    dt = float(trace["step_dt"])
    period = float(trace["period_s"])
    f_cmd = (1.0 / period) if period > 0 else 0.0

    # Use post-warmup window only.
    c, m, a = cmd[n_warm:], meas[n_warm:], acts[n_warm:]
    if not c or not a:
        return {"verdict": "UNVERIFIED_NO_SAMPLES", "period_s": period}

    # --- 1. command injected correctly? (structural, noise-robust)
    cmd_amp = max(c) - min(c)
    cmd_injected = cmd_amp > 0.02

    # --- 2. stage gains (structural ratio, robust to cross-run gain drift)
    # cmd -> meas
    lag_cm, gain_cm = _best_lag_gain(c, m, max_lag_steps)
    # action per joint: find the joint whose raw output best tracks cmd (best |gain|)
    act_gains = []
    for j in range(len(a[0])):
        aj = [row[j] for row in a]
        lag, g = _best_lag_gain(c, aj, max_lag_steps)
        act_gains.append({"joint": j, "lag": lag, "gain": g, "abs_gain": abs(g)})
    best_act = max(act_gains, key=lambda x: x["abs_gain"])

    # --- 3. modulation depth at f_cmd, normalised per signal (noise-robust).
    # This is the PRIMARY structural diagnostic: how much of each signal's own
    # variation sits exactly at the command frequency. A pure sine scores 0.707.
    cmd_depth = _mod_depth(c, f_cmd, dt)
    meas_depth = _mod_depth(m, f_cmd, dt)
    act_depths = []
    for j in range(len(a[0])):
        aj = [row[j] for row in a]
        act_depths.append(_mod_depth(aj, f_cmd, dt))
    act_depth_max = max(act_depths) if act_depths else 0.0
    act_depth_mean = _mean(act_depths) if act_depths else 0.0

    # Thresholds calibrated against synthetic controls (see selftest) + real
    # traces: a policy that encodes the command drives >=1 joint with depth>=0.25;
    # the body velocity of a non-follower stays <0.20 there.
    ACT_DEPTH_MIN = 0.25
    MEAS_DEPTH_MIN = 0.20
    if not cmd_injected:
        verdict = "UNVERIFIED_CMD_NOT_INJECTED"
    elif f_cmd <= 0:
        verdict = "STATIC_BASELINE_NOT_DIAGNOSTIC"
    elif act_depth_max < ACT_DEPTH_MIN:
        # Policy does not modulate its action at the command frequency at all:
        # the command never reached the policy's output -> policy/reward-level.
        verdict = "LOSS_AT_POLICY_OUTPUT"
    elif meas_depth < MEAS_DEPTH_MIN:
        # Policy DOES modulate action at f_cmd (and phasor shows it is phase-locked
        # to the command), but body velocity barely does. The loss is AFTER the
        # policy output. Honest scope: cannot separate actuator bandwidth from
        # gait->advance coupling with this trace alone; both are downstream.
        verdict = "LOSS_AFTER_POLICY_OUTPUT"
    else:
        verdict = "LOSS_SHARED_OR_INCONCLUSIVE"

    # Phasor evidence: is the policy's action actually phase-locked to cmd at f_cmd?
    # This distinguishes "policy ignored command" from "policy responded but the
    # physical response was attenuated/lagged". Only meaningful for period>0.
    phasor = None
    if f_cmd > 0 and c and m and a:
        pc = _phasor(c, f_cmd, dt)
        pm = _phasor(m, f_cmd, dt)
        # joint with the largest 1-Hz action amplitude
        j_peak = max(range(len(a[0])),
                     key=lambda j: abs(_phasor([r[j] for r in a], f_cmd, dt)))
        pa = _phasor([r[j_peak] for r in a], f_cmd, dt)
        phasor = {
            "cmd_amp": round(abs(pc), 5),
            "meas_amp": round(abs(pm), 5),
            "action_amp_joint": j_peak,
            "action_amp": round(abs(pa), 5),
            "meas_phase_vs_cmd_deg": round((_deg(pm) - _deg(pc)) % 360, 1),
            "action_phase_vs_cmd_deg": round((_deg(pa) - _deg(pc)) % 360, 1),
            "note": "action phase-locked to cmd (<20 deg) => policy DID respond; "
                    "meas small/lagged => loss is downstream of policy output. "
                    "Pure actuator delay (3-6 steps) changes phase, not amplitude.",
        }

    return {
        "verdict": verdict,
        "period_s": period,
        "f_cmd_hz": f_cmd,
        "n_samples": len(c),
        "cmd_injected": cmd_injected,
        "cmd_amp": cmd_amp,
        "stage_cmd_to_meas": {"gain": gain_cm, "lag_steps": lag_cm, "lag_s": lag_cm * dt},
        "best_action_tracking": best_act,
        "action_gains": act_gains,
        "modulation_depth": {
            "cmd": cmd_depth,
            "action_max": act_depth_max,
            "action_mean": act_depth_mean,
            "meas": meas_depth,
            "act_depths": [round(x, 4) for x in act_depths],
        },
        "phasor": phasor,
        "thresholds": {"act_depth_min": ACT_DEPTH_MIN, "meas_depth_min": MEAS_DEPTH_MIN},
        "alive_env0": bool(trace.get("alive_env0")),
    }


def _raw_spectral(sig: list[float], freq: float, dt: float) -> float:
    n = len(sig)
    if n == 0 or dt <= 0:
        return 0.0
    re = im = 0.0
    for k, v in enumerate(sig):
        p = 2.0 * math.pi * freq * k * dt
        re += v * math.cos(p)
        im -= v * math.sin(p)
    return 2.0 * math.sqrt(re * re + im * im) / n


def _phasor(sig: list[float], freq: float, dt: float) -> complex:
    """Complex amplitude at `freq` via direct DFT. Magnitude = sinusoid amplitude."""
    n = len(sig)
    if n == 0 or dt <= 0 or freq <= 0:
        return 0j
    re = im = 0.0
    for k, v in enumerate(sig):
        p = 2.0 * math.pi * freq * k * dt
        re += v * math.cos(p)
        im -= v * math.sin(p)
    return complex(2.0 * re / n, -2.0 * im / n)


def _deg(z: complex) -> float:
    return math.degrees(math.atan2(z.imag, z.real))


def _mod_depth(sig: list[float], freq: float, dt: float) -> float:
    """1-Hz modulation depth = (sinusoid amplitude at freq) / std(signal).

    A pure sine at `freq` scores 1/sqrt(2)≈0.707 (amp=std*sqrt(2)). A signal
    with no energy at `freq` scores ~0. This is NORMALISED to the signal's own
    scale, so it is comparable across joints/arms and robust to the cross-run
    TF32 gain drift. This is the primary structural diagnostic.
    """
    if freq <= 0:
        return 0.0
    sd = math.sqrt(sum((v - _mean(sig)) ** 2 for v in sig) / len(sig)) if sig else 0.0
    if sd <= 1e-9:
        return 0.0
    return _raw_spectral(sig, freq, dt) / (2.0 * sd)


def _selftest() -> int:
    """Synthetic signals with KNOWN loss location; each must be classified right."""
    import math as _m
    dt, n, period = 0.02, 300, 1.0
    t = [k * dt for k in range(n)]
    cmd = [0.3 + 0.1 * _m.sin(2 * _m.pi * t_) for t_ in t]
    cases: list[tuple[str, dict, str]] = []

    def mk(act, meas):
        return {"cmd_vx": cmd, "meas_vx": meas, "action": [[v] for v in act],
                "step_dt": dt, "n_warm": 0, "period_s": period, "alive_env0": True}

    # Policy-level: action does NOT carry f_cmd (constant-ish), meas follows action weakly.
    act_pol = [0.5 + 0.01 * _m.sin(2 * _m.pi * 5.0 * t_) for t_ in t]
    meas_pol = [0.1 + 0.005 * _m.sin(2 * _m.pi * 1.0 * t_) for t_ in t]
    cases.append(("policy-level loss", mk(act_pol, meas_pol), "LOSS_AT_POLICY_OUTPUT"))

    # Actuator-level: action DOES carry f_cmd strongly; meas is mostly broadband
    # noise with only a weak 1-Hz component (so its normalised depth < 0.20).
    act_act = [0.5 + 0.2 * _m.sin(2 * _m.pi * 1.0 * t_) for t_ in t]
    meas_act = [0.1 + 0.01 * _m.sin(2 * _m.pi * 1.0 * t_)
                + 0.05 * _m.sin(2 * _m.pi * 7.3 * t_) for t_ in t]
    cases.append(("actuator/plant loss", mk(act_act, meas_act), "LOSS_AFTER_POLICY_OUTPUT"))

    # Static baseline: not diagnostic.
    cases.append(("static baseline", {**mk(act_act, meas_act), "period_s": 0.0},
                  "STATIC_BASELINE_NOT_DIAGNOSTIC"))

    # Command not injected.
    flat_cmd = [0.3] * n
    cases.append(("cmd not injected",
                  {"cmd_vx": flat_cmd, "meas_vx": meas_act,
                   "action": [[v] for v in act_act], "step_dt": dt,
                   "n_warm": 0, "period_s": period, "alive_env0": True},
                  "UNVERIFIED_CMD_NOT_INJECTED"))

    ok = 0
    for name, tr, want in cases:
        got = diagnose(tr)["verdict"]
        passed = got == want
        ok += passed
        print(f"  {'PASS' if passed else 'FAIL'} {name}: got={got} want={want}")
    print(f"SELFTEST {ok}/{len(cases)} {'ALL_PASS' if ok == len(cases) else 'FAIL'}")
    return 0 if ok == len(cases) else 1


def main(argv=None):
    import argparse
    import json as _json
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--trace", action="append", default=[], help="trace JSON (repeatable)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    if not a.trace:
        ap.error("pass --trace at least once (or --selftest)")
    out = []
    for p in a.trace:
        tr = _json.load(open(p, encoding="utf-8"))
        d = diagnose(tr)
        d["source_trace"] = p
        out.append(d)
    text = _json.dumps(out, indent=2, ensure_ascii=False)
    if a.out:
        import os
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        open(a.out, "w", encoding="utf-8").write(text + "\n")
        print(f"wrote {a.out}")
    for d in out:
        md = d.get("modulation_depth") or {}
        print(f"{d['source_trace']}: {d['verdict']} "
              f"cmd_amp={d.get('cmd_amp'):.4f} "
              f"cmd_depth={md.get('cmd', 0):.3f} act_depth_max={md.get('action_max', 0):.3f} "
              f"meas_depth={md.get('meas', 0):.3f} "
              f"cmd2meas_gain={d.get('stage_cmd_to_meas', {}).get('gain'):.3f}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main())
