#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S4f single-variable switch verification: posture_stillness tilt gate 25/60 -> 15/35.

Offline-only numeric + source audit. Reproduces the exact tilt_gate formula from
`mdp.py::posture_stillness` (cosine smoothstep between cos(tilt_full_deg) and
cos(tilt_zero_deg)), so the 31.29 deg static forward-lean peak can be quantified
before spending GPU time. Zero board reads/writes, zero env launches.

Source: `docs/active/microduck-继续研究-起身前倾梯度分解与已卸力坐姿守卫-2026-12-25.md` §2.
Candidates:
  - default 25/60 (S4e recipe, bit-identical when env var absent)
  - S4f     15/35 (removes ~96% stillness reward at 31.29 deg, keeps 5 deg sit at 1.0)
"""
from __future__ import annotations

import argparse
import inspect
import json
import math
import re
from pathlib import Path

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
CFG = (WS / ".workbuddy/evidence/b-65d-hd1910-rough-20261223/mr65d-src-hd1910"
       / "src/mjlab_microduck/tasks/microduck_sitstand_env_cfg.py")
MDP = (WS / ".workbuddy/evidence/b-65d-hd1910-rough-20261223/mr65d-src-hd1910"
       / "src/mjlab_microduck/tasks/mdp.py")
SWITCH = "MICRODUCK_S4F_STILLNESS_TILT"
DEFAULT = (25.0, 60.0)
CANDIDATE = (15.0, 35.0)
PROBES = (5.0, 25.0, 31.29, 35.0, 60.0)


def tilt_gate(tilt_deg: float, full_deg: float, zero_deg: float) -> float:
    """Exact cos-tilt smoothstep from mdp.py:2764-2768 (scalar form)."""
    cos_tilt = math.cos(math.radians(tilt_deg))
    cos_full = math.cos(math.radians(full_deg))
    cos_zero = math.cos(math.radians(zero_deg))
    u = max(0.0, min(1.0, (cos_tilt - cos_zero) / max(cos_full - cos_zero, 1e-6)))
    return u * u * (3.0 - 2.0 * u)


def table() -> dict:
    return {
        f"{full:g}/{zero:g}": {
            f"{t:g}deg": round(tilt_gate(t, full, zero), 4)
            for t in PROBES
        }
        for full, zero in (DEFAULT, CANDIDATE)
    }


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))

    src = CFG.read_text(encoding="utf-8")
    mdp = MDP.read_text(encoding="utf-8")
    ck("switch_default", f'os.environ.get("{SWITCH}", "25.0:60.0")' in src)
    ck("constants_parsed", 'STILLNESS_TILT_FULL_DEG = float(_S4F_TILT[0])' in src
       and 'STILLNESS_TILT_ZERO_DEG = float(_S4F_TILT[1])' in src)
    ck("only_posture_stillness_consumes",
       src.count('"tilt_full_deg": STILLNESS_TILT_FULL_DEG') == 1
       and src.count('"tilt_zero_deg": STILLNESS_TILT_ZERO_DEG') == 1)
    ck("neck_strain_leaned_untouched",
       '"tilt_start_deg": 12.0,\n                "tilt_full_deg":  25.0,' in src)
    ck("mdp_formula_unchanged",
       "cos_full = math.cos(math.radians(tilt_full_deg))" in mdp
       and "cos_zero = math.cos(math.radians(tilt_zero_deg))" in mdp
       and "tilt_gate = u * u * (3.0 - 2.0 * u)" in mdp)
    ck("default_matches_report",
       abs(tilt_gate(25.0, *DEFAULT) - 1.0000) < 1e-9
       and abs(tilt_gate(31.29, *DEFAULT) - 0.9555) < 0.0005
       and abs(tilt_gate(35.0, *DEFAULT) - 0.8817) < 0.0005)
    ck("candidate_matches_report",
       abs(tilt_gate(25.0, *CANDIDATE) - 0.6391) < 0.0005
       and abs(tilt_gate(31.29, *CANDIDATE) - 0.1464) < 0.0005
       and abs(tilt_gate(35.0, *CANDIDATE) - 0.0) < 1e-9
       and abs(tilt_gate(5.0, *CANDIDATE) - 1.0) < 1e-9)
    ck("sit_5deg_unharmed", abs(tilt_gate(5.0, *CANDIDATE) - tilt_gate(5.0, *DEFAULT)) < 1e-9)
    ck("lean_peak_removed", tilt_gate(31.29, *CANDIDATE) < 0.16 * tilt_gate(31.29, *DEFAULT))
    ck("gradient_retained_not_zeroed", 0.1 < tilt_gate(31.29, *CANDIDATE) < 0.2)
    ck("monotone_decrease_default",
       all(tilt_gate(a, *DEFAULT) >= tilt_gate(b, *DEFAULT) - 1e-9
           for a, b in zip(PROBES, PROBES[1:])))
    ck("monotone_decrease_candidate",
       all(tilt_gate(a, *CANDIDATE) >= tilt_gate(b, *CANDIDATE) - 1e-9
           for a, b in zip(PROBES, PROBES[1:])))
    # Error 148 pattern: scan only executable functions, never the assertion literals.
    exec_src = inspect.getsource(tilt_gate) + inspect.getsource(table)
    ck("read_only_no_board_write",
       not re.search(r"\b(paramiko|socket|robot\.|relax|rpc\()", exec_src))
    passed = sum(1 for _, ok in checks if ok)
    for n, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    out = {
        "switch": SWITCH,
        "default": list(DEFAULT), "candidate": list(CANDIDATE),
        "probe_deg": list(PROBES),
        "tilt_gate": table(),
        "note": "offline numeric audit only; candidate untrained, NOT_SHIPPABLE",
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
