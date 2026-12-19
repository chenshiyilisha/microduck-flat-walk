"""Ten-beat duck dance task for THIS fork's live HD1910/kp8 plant.

Ported from Ley-WL/microduck-rl@4a4a34a5 (task ids and reward recipe), but the
base env is this fork's ALREADY-INSTALLED ``Mjlab-VelStand-Flat-MicroDuck``
instead of Ley's standalone HD1910 stand env. That matters: Ley's stand cfg
imports modules this live package does not ship (hardware_profile.py,
xgoduck_runtime_actions.py, FeetechBamActuatorCfg). Reusing the live base keeps
the plant gate ``detected=hd1910_kp8 / kp_fw=8.0`` authoritative and does NOT
silently swap actuators.

The five dance mdp symbols are appended to the live mdp.py by
``install_p6a_dance.py``; this file only wires the task configs.
Nothing in here writes to the robot or starts training.
"""
from __future__ import annotations

import math
import re
from copy import deepcopy
from dataclasses import replace

import mujoco
import numpy as np
from mjlab.managers import RewardTermCfg

from mjlab_microduck.robot.microduck_constants import HOME_FRAME, get_walk_spec
from mjlab_microduck.tasks import mdp
from mjlab_microduck.tasks.microduck_velstand_env_cfg import (
    MicroduckVelStandRlCfg,
    make_microduck_velstand_env_cfg,
)


def nominal_stand_height() -> float:
    """Measure HOME trunk height with both soles on z=0 (Ley's method)."""
    model = get_walk_spec().compile()
    data = mujoco.MjData(model)
    for j in range(model.njnt):
        name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j) or ""
        for pattern, angle in HOME_FRAME.joint_pos.items():
            if re.fullmatch(pattern, name):
                data.qpos[model.jnt_qposadr[j]] = angle
                break
    mujoco.mj_forward(model, data)
    bottoms = []
    for name in ("left_foot_collision", "right_foot_collision"):
        g = model.geom(name).id
        z_axis = data.geom_xmat[g].reshape(3, 3)[2]
        if model.geom_type[g] == mujoco.mjtGeom.mjGEOM_MESH:
            mesh = model.geom_dataid[g]
            start = model.mesh_vertadr[mesh]
            verts = model.mesh_vert[start : start + model.mesh_vertnum[mesh]]
            bottoms.append(data.geom_xpos[g, 2] + (verts @ z_axis).min())
        else:
            bottoms.append(data.geom_xpos[g, 2] - np.abs(z_axis) @ model.geom_size[g])
    trunk = model.body("trunk_base").id
    height = float(data.xpos[trunk, 2] - min(bottoms))
    if not 0.07 < height < 0.16:
        raise RuntimeError(f"implausible HOME stand height {height:.4f} m")
    return height


STAND_HEIGHT = nominal_stand_height()


def make_hd1910_dance_env_cfg(play: bool = False):
    """v1 groove: full ten-beat command, reward copied from upstream."""
    cfg = make_microduck_velstand_env_cfg(play=play)
    for name, part, dim in (("head_pose", "head", 4), ("body_pose", "body", 6)):
        cfg.commands[name] = mdp.DuckDanceCommandCfg(
            part=part,
            ranges=((0.0, 0.0),) * dim,
            resampling_time_range=(1000.0, 1000.0),
        )
    cfg.commands["twist"].rel_standing_envs = 1.0
    cfg.events["reset_base"].params["pose_range"] = {
        "z": (STAND_HEIGHT + 0.002, STAND_HEIGHT + 0.004),
        "roll": (-0.025, 0.025),
        "pitch": (-0.025, 0.025),
        "yaw": (-0.025, 0.025),
    }
    # Pose-hold / velocity tracking rewards directly oppose deliberate sway.
    for name in (
        "standing_composite",
        "leg_alignment_cost",
        "head_pose_tracking",
        "body_pose_tracking",
        "head_pose_bias",
        "track_linear_velocity",
        "track_angular_velocity",
    ):
        cfg.rewards.pop(name, None)
    cfg.rewards["dance_tracking"] = RewardTermCfg(
        func=mdp.duck_dance_tracking,
        weight=12.0,
        params={"nominal_height": STAND_HEIGHT},
    )
    cfg.rewards["upright"].weight = 1.0
    cfg.rewards["action_rate_l2"].weight = -0.025
    cfg.rewards["body_ang_vel"].weight = -0.01
    cfg.rewards["angular_momentum"].weight = -0.005
    cfg.episode_length_s = 16.0  # two phrases, entry/exit holds included
    return cfg


HD1910DanceRlCfg = replace(
    deepcopy(MicroduckVelStandRlCfg),
    experiment_name="microduck_hd1910_dance10",
    run_name="duck_groove_v1",
    max_iterations=1000,
)


def make_hd1910_dance_stable_env_cfg(play: bool = False):
    """v2: zero-twist foot-slip penalty + balance cost."""
    cfg = make_hd1910_dance_env_cfg(play=play)
    if "foot_slip" in cfg.rewards:
        cfg.rewards["foot_slip"].params["command_threshold"] = -1.0
        cfg.rewards["foot_slip"].weight = -1.0
    cfg.rewards["dance_balance_cost"] = RewardTermCfg(
        func=mdp.duck_dance_balance_cost, weight=-2.0
    )
    cfg.rewards["upright"].weight = 2.0
    if not play:
        cfg.events["reset_base"].params["pose_range"].update(
            roll=(-0.04, 0.04), pitch=(-0.06, 0.06)
        )
        cfg.events["push_robot"].params["velocity_range"] = {
            "x": (-0.12, 0.12),
            "y": (-0.12, 0.12),
        }
        cfg.events["push_robot"].interval_range_s = (3.0, 6.0)
    return cfg


HD1910DanceStableRlCfg = replace(
    deepcopy(HD1910DanceRlCfg),
    experiment_name="microduck_hd1910_dance10_stable",
    run_name="stable_v2",
    max_iterations=400,
)
HD1910DanceStableRlCfg.algorithm.learning_rate = 3e-5
HD1910DanceStableRlCfg.algorithm.schedule = "fixed"
HD1910DanceStableRlCfg.algorithm.entropy_coef = 0.001


def make_hd1910_dance_recovery_env_cfg(play: bool = False):
    """v3: wider initial-tilt / push recovery envelope."""
    cfg = make_hd1910_dance_stable_env_cfg(play=play)
    if not play:
        cfg.events["reset_base"].params["pose_range"].update(
            roll=(-0.08, 0.08), pitch=(-0.10, 0.10)
        )
        cfg.events["reset_robot_joints"].params["position_range"] = (-0.04, 0.04)
        cfg.events["push_robot"].params["velocity_range"] = {
            "x": (-0.16, 0.16),
            "y": (-0.16, 0.16),
        }
    return cfg


HD1910DanceRecoveryRlCfg = replace(
    deepcopy(HD1910DanceStableRlCfg),
    experiment_name="microduck_hd1910_dance10_recovery",
    run_name="recovery_v3",
    max_iterations=400,
)
HD1910DanceRecoveryRlCfg.algorithm.learning_rate = 1e-5
HD1910DanceRecoveryRlCfg.algorithm.entropy_coef = 0.0005


EXPRESSIVE_GAINS = (2.0, 2.0, 2.0, 2.5, 1.0, 2.0, 2.5, 2.0, 1.0, 1.0)


def make_hd1910_dance_expressive_env_cfg(play: bool = False):
    """v4: full-amplitude choreography with a 300-step ramp."""
    cfg = make_hd1910_dance_recovery_env_cfg(play=play)
    for name in ("head_pose", "body_pose"):
        cfg.commands[name].gains = EXPRESSIVE_GAINS
        cfg.commands[name].start_fraction = 0.15
        cfg.commands[name].ramp_steps = 0 if play else 300 * 24
    cfg.rewards["dance_tracking"].params.update(z_std=0.006, roll_std=0.045)
    cfg.rewards["pose"].weight = 0.3
    return cfg


HD1910DanceExpressiveRlCfg = replace(
    deepcopy(HD1910DanceRecoveryRlCfg),
    experiment_name="microduck_hd1910_dance10_expressive",
    run_name="expressive_v4",
    max_iterations=800,
)
HD1910DanceExpressiveRlCfg.algorithm.learning_rate = 3e-5


def make_hd1910_dance_resilient_env_cfg(play: bool = False):
    """v5: full expressive amplitude, no ramp, frequent pushes."""
    cfg = make_hd1910_dance_expressive_env_cfg(play=play)
    for name in ("head_pose", "body_pose"):
        cfg.commands[name].ramp_steps = 0
    if not play:
        cfg.events["push_robot"].params["velocity_range"] = {
            "x": (-0.18, 0.18),
            "y": (-0.18, 0.18),
        }
        cfg.events["push_robot"].interval_range_s = (1.5, 4.0)
        cfg.episode_length_s = 24.0
    return cfg


HD1910DanceResilientRlCfg = replace(
    deepcopy(HD1910DanceExpressiveRlCfg),
    experiment_name="microduck_hd1910_dance10_resilient",
    run_name="resilient_v5",
    max_iterations=1000,
)
HD1910DanceResilientRlCfg.algorithm.learning_rate = 1e-5
