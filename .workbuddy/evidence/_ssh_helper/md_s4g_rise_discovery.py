#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S4g: single-variable rise discovery + same-instrument G5 verdict for sitstand.

Baseline: S4e (official_s4e_composite_upright_65d_hd1910_1999.onnx), 1024x2000 /
seed 42 / rise_bootstrap=4.0 / upright_while_tall=1.5 / composite_upright_std=0.25,
no S4f switch. S4e G5: sit seated 93%/fell 9%, rise standing 0%/fell 0%,
head_sit still seated 99%, head_stand fell 1%, tip recovered 87%.

First-hand mechanism (microduck_sitstand_env_cfg.py:951-970): `rise_speed` is an
"attempt-tax"; the official curriculum introduces weight 5.0 at iter 1500 and
10.0 at iter 2500, while `rise_bootstrap` shares MAX_RISE_SPEED=0.08 m/s. At the
2000-iteration HD-1910 budget the rise's brief dynamic burst (vz > 0.08) is
therefore untaxed during early discovery but taxed before consolidation.

S4g changes ONLY MICRODUCK_SITSTAND_RISE_SPEED_START_ITER=2000 (default 1500
bit-identical), so the 2000-iteration run never enters the rise-speed tax
window. No change to MAX_RISE_SPEED, descent_speed, rise_bootstrap,
posture_stillness, or any other reward/curriculum term.

Pre-registered fail-closed verdict matches md_sitstand_approval.GATES so that
`IMPROVED_NO_REGRESSION` feeds directly into the B-item SHA sign-off chain.
Simulation-side only; zero board writes; autonomous=false / NOT_SHIPPABLE.
"""
from __future__ import annotations

import argparse
import inspect
import json
import re
from pathlib import Path

import md_s4f_stillness_train as s4f
import md_sitstand_approval as approval

HELPERS = Path(__file__).resolve().parent
EVID = s4f.EVID
CFG = (s4f.SRC / "mjlab_microduck" / "tasks" / "microduck_sitstand_env_cfg.py")
EXP = "official_s4g_rise_discovery_65d_hd1910"
BASE_EXP = s4f.BASE_EXP
SWITCH = "MICRODUCK_SITSTAND_RISE_SPEED_START_ITER"
CANDIDATE = "2000"
ITERS, ENVS = 2000, 1024
STATE = EVID / "official_s4g_rise_discovery_state.json"
VERDICT = EVID / "s4g_verdict.json"

# Pre-registered before any S4g result (S4e baseline in parentheses).
GATES = {
    "rise_standing_ge_70": 70.0,       # 0.0  -- binding gate, matches approval.py
    "rise_fell_le_5": 5.0,             # 0.0
    "sit_seated_ge_90": 90.0,          # 93.0
    "sit_fell_le_10": 10.0,            # 9.0
    "head_sit_still_seated_ge_95": 95.0,  # 99.0
    "head_stand_fell_le_5": 5.0,       # 1.0
    "tip_recovered_ge_80": 80.0,       # 87.0
}


def env(candidate: bool = True) -> dict:
    """S4e recipe plus, optionally, ONLY the S4g switch."""
    e = s4f.env(candidate=False)
    if candidate:
        e[SWITCH] = CANDIDATE
    return e


def argv_for(envs: int = ENVS, iters: int = ITERS, exp: str = EXP) -> list[str]:
    return s4f.argv_for(envs, iters, exp)


def selftest() -> int:
    checks = []
    ck = lambda name, ok: checks.append((name, bool(ok)))
    cfg = CFG.read_text(encoding="utf-8")
    ck("switch_default_bitidentical",
       '_rise_speed_start_iter = int(_os.environ.get(' in cfg
       and '"MICRODUCK_SITSTAND_RISE_SPEED_START_ITER", "1500"' in cfg)
    ck("stages_derived_from_start",
       '{"step": _rise_speed_start_iter * 24, "weight": 5.0}' in cfg
       and '{"step": (_rise_speed_start_iter + 1000) * 24, "weight": 10.0}' in cfg)
    ck("no_official_stage_literal_left",
       '{"step": 1500 * 24,  "weight": 5.0}' not in cfg
       and '{"step": 2500 * 24,  "weight": 10.0}' not in cfg)
    ck("max_rise_speed_unchanged", "MAX_RISE_SPEED    = 0.08" in cfg)
    e_on, e_off = env(True), env(False)
    diff = {k: (e_off.get(k), v) for k, v in e_on.items() if v != e_off.get(k)}
    ck("single_variable_env", set(e_off) <= set(e_on)
       and diff == {SWITCH: (None, CANDIDATE)}
       and "MICRODUCK_S4F_STILLNESS_TILT" not in e_on)
    a_g, a_e = argv_for(ENVS, ITERS, EXP), argv_for(ENVS, ITERS, BASE_EXP)
    ck("single_variable_argv", len(a_g) == len(a_e)
       and [(x, y) for x, y in zip(a_g, a_e) if x != y] == [(EXP, BASE_EXP)])
    ck("fresh_train_no_resume", "--agent.resume" not in " ".join(a_g))
    b = s4f.parse_bench(s4f.BASE_LOG)
    ck("baseline_rise_zero", b.get("rise_standing_at_end") == 0.0)
    ck("baseline_s4e_gates_match", b.get("sit_fell") == 9.0
       and b.get("head_sit_still_seated") == 99.0
       and b.get("tip_recovered") == 87.0
       and b.get("rise_max_tilt_p50") == 32.2)
    ck("approval_gate_aligned",
       approval.GATES["rise_standing_min"] == GATES["rise_standing_ge_70"]
       and approval.GATES["rise_fell_max"] == GATES["rise_fell_le_5"]
       and approval.GATES["sit_seated_min"] == GATES["sit_seated_ge_90"]
       and approval.GATES["sit_fell_max"] == GATES["sit_fell_le_10"]
       and approval.GATES["head_stand_fell_max"] == GATES["head_stand_fell_le_5"]
       and approval.GATES["tip_recovered_min"] == GATES["tip_recovered_ge_80"])
    src = inspect.getsource(env) + inspect.getsource(s4f.run_cmd)
    ck("offline_no_board_write", not re.search(r"\b(paramiko|socket|robot\.|relax|rpc\()", src))
    passed = sum(1 for _, ok in checks if ok)
    for n, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def evaluate(onnx: Path, e: dict) -> dict:
    g5 = s4f.LOGS / f"g5_bench_{EXP}.log"
    ok = s4f.run_cmd([str(s4f.PY), str(s4f.SCRIPTS / "sitstand_bench.py"), str(onnx)],
                     g5, e, "G5 S4G_sitstand")
    if not ok or not g5.is_file():
        return {"error": "G5_S4G_FAILED"}
    m = s4f.parse_bench(g5)
    pairs = [
        ("rise_standing_ge_70", "rise_standing_at_end", ">="),
        ("rise_fell_le_5", "rise_fell", "<="),
        ("sit_seated_ge_90", "sit_seated_at_end", ">="),
        ("sit_fell_le_10", "sit_fell", "<="),
        ("head_sit_still_seated_ge_95", "head_sit_still_seated", ">="),
        ("head_stand_fell_le_5", "head_stand_fell", "<="),
        ("tip_recovered_ge_80", "tip_recovered", ">="),
    ]
    gates = {}
    for name, key, op in pairs:
        v, bound = m.get(key), GATES[name]
        gates[name] = (v is not None and (v >= bound if op == ">=" else v <= bound))
    out = {
        "ts": s4f.now(), "student": str(onnx), "baseline": BASE_EXP,
        "single_variable": f"{SWITCH}={CANDIDATE} (default 1500)",
        "gates": gates, "s4e_metrics": s4f.BASELINE,
        "s4g_metrics": {k: v for k, v in m.items() if k != "sections"},
        "g5_sections": m["sections"],
        "verdict": "IMPROVED_NO_REGRESSION" if all(gates.values()) else "NO_IMPROVEMENT",
        "next": ("python .workbuddy/evidence/_ssh_helper/md_sitstand_approval.py "
                 "--candidate <onnx> --g5-log <g5_bench_%s.log> --board-check" % EXP)
                if all(gates.values()) else None,
        "boundary": "simulation-side only; no board write; NOT_SHIPPABLE",
    }
    VERDICT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--resume-g4", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if selftest() != 0:
        return 2
    e = env(candidate=True)
    if not a.resume_g4:
        idle, info = s4f.gpu_idle()
        if not idle:
            s4f.log(f"FAIL_CLOSED_GPU_BUSY {info}")
            return 3
        s4f.write_state(status="S4G_RUNNING", switch=f"{SWITCH}={CANDIDATE}")
        smoke = s4f.LOGS / f"smoke_{EXP}.log"
        if not s4f.run_cmd(argv_for(64, 5), smoke, e, "SMOKE 64x5"):
            s4f.write_state(status="SMOKE_FAILED")
            return 2
        ok = s4f.run_cmd(argv_for(ENVS, ITERS), s4f.LOGS / f"{EXP}.log", e, "TRAIN 1024x2000")
        if not ok:
            s4f.write_state(status="S4G_FAILED", rc=1)
            return 2
        s4f.write_state(status="S4G_COMPLETE", rc=0)
    cands = sorted((s4f.RUNS / EXP).glob(f"*/model_{ITERS - 1}.pt"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    ckpt = cands[0] if cands else None
    if not (ckpt and ckpt.is_file()):
        s4f.write_state(status="S4G_FAILED_NO_FINAL_CKPT")
        return 2
    onnx = EVID / f"{EXP}_{ITERS - 1}.onnx"
    ok = s4f.run_cmd([str(s4f.PY), str(s4f.PIPELINE), "--export", str(ckpt.parent),
                      str(ITERS - 1), str(onnx)],
                     s4f.LOGS / f"g4_export_{EXP}_{ITERS - 1}.log", env(False), "G4 EXPORT")
    if not ok:
        s4f.write_state(status="G4_FAILED", g4_ok=False)
        return 2
    verdict = evaluate(onnx, env(False))
    s4f.write_state(status="PHASE_DONE", g4_ok=True, onnx=str(onnx),
                    verdict=verdict.get("verdict"))
    print(json.dumps(verdict, ensure_ascii=False, indent=2), flush=True)
    return 0 if "error" not in verdict else 2


if __name__ == "__main__":
    raise SystemExit(main())
