#!/usr/bin/env python
# SPDX-License-Identifier: Apache-2.0
"""Run chenp9527's hop checkpoint evaluator against the HD1910 35 mm task.

The upstream evaluator is kept verbatim; this wrapper only rebinds its task id
and acceptance band so a 2 cm twitch is not scored as a successful happy-hop.
It does not load any XL330 checkpoint by default.
"""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = (
    ROOT.parent
    / ".upstream"
    / "chenp9527-microduck-jump-ace589e"
    / "scripts"
    / "eval_hop_checkpoints.py"
)
if not SRC.exists():
    raise SystemExit(f"missing evaluator: {SRC}")

spec = importlib.util.spec_from_file_location("upstream_hop_eval", SRC)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

mod.TASK_ID = "Mjlab-HD1910HappyHop-Flat-MicroDuck"
mod.HOP_TARGET_MIN = 0.010
mod.HOP_TARGET_MAX = 0.035
mod.HOP_GOAL_MIN = 0.025
mod.HOP_GOAL_MAX = 0.035
# Upstream derives this at import time from HOP_TARGET_MIN; keep it identical.
mod.ACCEPT_AIR_TIME = 2.0 * math.sqrt(2.0 * mod.HOP_TARGET_MIN / 9.81) * 0.5

sys.argv[0] = str(SRC)
mod.main()
