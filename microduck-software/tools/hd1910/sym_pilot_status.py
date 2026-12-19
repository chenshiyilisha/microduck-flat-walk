"""Read-only status of the symmetry pilot (6 runs). No training, no writes."""
from __future__ import annotations

import json
import sys
from pathlib import Path

EVID = Path("E:/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence/sym-pilot-20261219")
ARMS = [("aug", s) for s in (42, 11, 22)] + [("ctl", s) for s in (42, 11, 22)]

for arm, seed in ARMS:
    d = EVID / f"{arm}_s{seed}"
    train = d / "train.log"
    ev = d / "eval.json"
    meta = d / "meta.json"
    tag = f"{arm}_s{seed}"
    if not train.exists():
        print(f"{tag:10s} PENDING")
        continue
    lines = train.read_text(encoding="utf-8", errors="replace").splitlines()
    iters = [ln for ln in lines if "Learning iteration" in ln]
    last = iters[-1].strip() if iters else "?"
    eta = next((ln.strip() for ln in reversed(lines) if "ETA:" in ln), "?")
    sym = sum("symmetry loss" in ln for ln in lines)
    status = "DONE" if ev.exists() else "RUNNING"
    audit = "meta✓" if meta.exists() else "meta-"
    print(f"{tag:10s} {status:7s} {audit} {last:24s} sym_lines={sym:4d} {eta}")
