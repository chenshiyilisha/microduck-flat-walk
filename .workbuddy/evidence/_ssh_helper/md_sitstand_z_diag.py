#!/usr/bin/env python3
"""Measure trunk-z / tilt / posture-flag trajectory for a sitstand ONNX (this board 65D/HD-1910).

Answers one question: does `rise standing 0%` mean "never rose" or "rose then sank below
STANDING_Z=0.10"? Reads sitstand_bench.build_env (same env, same DR, same final curricula).

Usage:
  python md_sitstand_z_diag.py --selftest
  python md_sitstand_z_diag.py --onnx <policy.onnx> [--case rise|head_stand]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

SRC = Path(r"E:\WorkBuddy\2026-10-23-08-26-15\.workbuddy\evidence\b-65d-hd1910-rough-20261223\mr65d-src-hd1910\src")
SCRIPTS = SRC.parent / "scripts"
for p in (str(SCRIPTS), str(SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    sb = (SCRIPTS / "sitstand_bench.py").read_text(encoding="utf-8", errors="replace")
    ck("build_env_reusable", "def build_env(" in sb)
    ck("seated_start", 'seated_start = case in ("rise", "head_sit", "tip")' in sb)
    ck("flag_still_zero", "return 1.0 if case in (\"head_sit\", \"tip\") else 0.0" in sb)
    ck("stand_z_threshold", "SEATED_Z, STANDING_Z = 0.075, 0.10" in sb)
    ck("z_diag_arg", "--onnx" in Path(__file__).read_text(encoding="utf-8"))
    ck("composite_flag", '"--composite"' in Path(__file__).read_text(encoding="utf-8"))
    ck("composite_factor_fields", "upright_score_040" in Path(__file__).read_text(encoding="utf-8"))
    ok = all(x[1] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x[1] for x in checks)}/{len(checks)}")
    for n, o in checks:
        if not o:
            print("  FAIL:", n)
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--onnx", type=str)
    ap.add_argument("--case", default="rise", choices=("rise", "head_stand"))
    ap.add_argument("--envs", type=int, default=256)
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--device", default="cuda:0")
    ap.add_argument("--composite", action="store_true",
                    help="also report posture_composite factor breakdown (height/upright/pose/head)")
    a = ap.parse_args()
    if a.selftest or not a.onnx:
        return selftest()

    import torch
    from sitstand_bench import build_env
    from velstand_bench import OnnxMLP
    from mjlab_microduck.tasks import mdp as mdp_fns

    env = build_env(num_envs=a.envs, device=a.device, seed=0)
    robot = env.scene["robot"]
    cm = env.command_manager
    twist, head, mouth = cm.get_term("twist"), cm.get_term("head_pose"), cm.get_term("mouth")
    gs = env.event_manager.get_term_cfg("set_ground_state").params
    gs["sitting_prob"], gs["standing_prob"] = (1.0, 0.0) if a.case == "rise" else (0.0, 1.0)
    env.reset()
    dt = env.step_dt
    pol = OnnxMLP(a.onnx, torch.device(a.device))
    rcfg = env.reward_manager.get_term_cfg("posture_composite").params if a.composite else None
    probes = [0.0, 0.5, 0.6, 1.0, 2.0, 4.0, 8.0]
    snaps = {}

    def composite_factors():
        _, target = mdp_fns._posture_targets(env, robot, rcfg["command_name"], rcfg["sit_overrides"])
        tz, z = mdp_fns._posture_height(env, rcfg["command_name"], rcfg["sit_z"], rcfg["stand_z"])
        h = torch.exp(-((z - tz) / rcfg["height_std"]) ** 2)
        q = robot.data.root_link_quat_w
        tilt_sq = 2.0 * (q[:, 1] ** 2 + q[:, 2] ** 2)
        u40 = torch.exp(-tilt_sq / (0.40 ** 2))
        u25 = torch.exp(-tilt_sq / (0.25 ** 2))
        jp = mdp_fns._servo_joint_pos(env, robot)[:, rcfg["joint_indices"]]
        pe = ((jp - target[:, rcfg["joint_indices"]]) ** 2).mean(dim=-1)
        p = torch.exp(-pe / (rcfg["pose_std"] ** 2))
        return {
            "height_score_p50": round(torch.quantile(h, 0.5).item(), 5),
            "upright_score_040": round(torch.quantile(u40, 0.5).item(), 5),
            "upright_score_025": round(torch.quantile(u25, 0.5).item(), 5),
            "pose_score_p50": round(torch.quantile(p, 0.5).item(), 5),
            "pose_err_rms_p50": round(torch.quantile(pe.sqrt(), 0.5).item(), 4),
        }
    obs = None
    for step in range(int(a.seconds / dt) + 1):
        t = step * dt
        twist.vel_command_b[:] = 0.0
        if a.case == "rise" and t >= 0.5:
            twist.vel_command_b[:, 0] = 0.0  # STAND
        elif a.case == "rise":
            twist.vel_command_b[:, 0] = 1.0  # SIT (pre-flip)
        else:
            twist.vel_command_b[:, 0] = 0.0  # STAND
        head._command[:] = 0.0
        mouth._command[:] = 0.0
        if obs is None:
            env.scene.write_data_to_sim()
            env.sim.forward()
            obs = env.observation_manager.compute(update_history=True)
        for pt in probes:
            if abs(t - pt) < dt / 2 and pt not in snaps:
                g = robot.data.projected_gravity_b
                tilt = torch.rad2deg(torch.acos((-g[:, 2]).clamp(-1, 1)))
                z = robot.data.root_link_pos_w[:, 2] - env.scene.env_origins[:, 2]
                snaps[pt] = {
                    "z_p10_p50_p90": [round(torch.quantile(z, q).item(), 4) for q in (0.1, 0.5, 0.9)],
                    "tilt_p50_p90": [round(torch.quantile(tilt, q).item(), 2) for q in (0.5, 0.9)],
                    "z_gt_0_10_pct": round(100.0 * (z > 0.10).float().mean().item(), 1),
                    "z_gt_0_095_pct": round(100.0 * (z > 0.095).float().mean().item(), 1),
                    "tilt_lt_15_pct": round(100.0 * (tilt < 15).float().mean().item(), 1),
                    "pitch_back_pct": round(100.0 * (robot.data.projected_gravity_b[:, 0] < 0).float().mean().item(), 1),
                    "force_abs_max_p50_p90": [round(torch.quantile(robot.data.actuator_force.abs().amax(-1), q).item(), 3)
                                              for q in (0.5, 0.9)],
                    "force_limit_pct": round(100.0 * (robot.data.actuator_force.abs().amax(-1) >= 1.55).float().mean().item(), 1),
                }
                if rcfg is not None:
                    snaps[pt].update(composite_factors())
        obs, *_ = env.step(pol(obs["actor"]))
    out = {"onnx": a.onnx, "case": a.case, "probes": snaps}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
