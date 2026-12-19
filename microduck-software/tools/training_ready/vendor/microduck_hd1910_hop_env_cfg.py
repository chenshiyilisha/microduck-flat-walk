"""HD1910/kp8 happy-hop style task, adapted from chenp9527/microduck-jump.

Upstream task (ace589e) trains an XL330 robot and admits its 3-6 cm curriculum
exceeds the measured ~2.6-3.3 cm ballistic ceiling. Its ``.pt`` is NOT a
warm-start for HD1910. This wrapper deliberately caps the curriculum at the
35 mm target used by joanfox/microduck-happy-hop and strengthens the landing
impact tax that upstream itself flagged as its one unmet acceptance criterion.

The landing/height gates from upstream are kept: net force across BOTH feet
plus a per-env measured trunk-rise baseline, so a sitting robot cannot farm
"flight". No ONNX from any XL330 policy is loaded here.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from mjlab_microduck.tasks.microduck_hop_env_cfg import (
    MicroduckHopRlCfg,
    flight_time_for,
    make_microduck_hop_env_cfg,
)

#: Happy-hop published training target (35 mm), not the unreachable 60 mm.
HD1910_HOP_TARGET_M = 0.035
#: Acceptance band for the eval wrapper (a 2 cm twitch is not the task).
HD1910_HOP_GOAL_MIN_M = 0.025
HD1910_HOP_GOAL_MAX_M = 0.035


def make_microduck_hd1910_hop_env_cfg(play: bool = False):
    cfg = make_microduck_hop_env_cfg(play=play)

    # Cap the curriculum and keep height/air-time saturation at the SAME height.
    # Both stage lists share the same step axis, so recompute air time from the
    # capped heights instead of independently clamping a seconds-valued list.
    height_term = cfg.curriculum["hop_target_height"]
    stages = [dict(s) for s in height_term.params["value_stages"]]
    for stage in stages:
        stage["value"] = min(float(stage["value"]), HD1910_HOP_TARGET_M)
    height_term.params["value_stages"] = stages
    cfg.curriculum["hop_target_air_time"].params["value_stages"] = [
        {"step": s["step"], "value": flight_time_for(s["value"])} for s in stages
    ]

    # Pin the static reward targets too: a checkpoint evaluated at play time
    # must be judged against the 35 mm goal, not a leftover 60 mm constant.
    cfg.rewards["jump_height"].params["target_height"] = HD1910_HOP_TARGET_M
    cfg.rewards["air_time"].params["target_air_time"] = flight_time_for(
        HD1910_HOP_TARGET_M
    )
    # Upstream measured 112-136 N peaks with weight -0.15 (a 9% tax, ignored).
    # -1.0 is their own recommended next step; keep it as the HD1910 recipe.
    cfg.rewards["impact_penalty"].weight = -1.0
    return cfg


HD1910HappyHopRlCfg = replace(
    deepcopy(MicroduckHopRlCfg),
    experiment_name="microduck_hd1910_happy_hop",
    run_name="kp8_happyhop_35mm",
    max_iterations=2000,
)
