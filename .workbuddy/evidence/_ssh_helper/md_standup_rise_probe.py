#!/usr/bin/env python3
"""Headless rise-family probe in the S2 StandUp-Rough env (THIS BOARD HD-1910 kp8 / 65D-15D).

velstand_bench.py:run_rise evaluates an ONNX in the VelStand env. A pure StandUp
teacher (S2) must be measured in its OWN task env before blaming it for S3's
0% rise; the command/obs layout differs between StandUp and VelStand.

Usage:
  python md_standup_rise_probe.py --selftest
  python md_standup_rise_probe.py --onnx <policy.onnx> [--envs 192] [--seconds 12]
  python md_standup_rise_probe.py --onnx <s2_teacher.onnx> --mask-joints
    (官方 docs/velstand_policy.md:238-248 的 v8 一手诊断：>75° 时把教师全部关节 obs 置 HOME)
"""
from __future__ import annotations

import argparse
import json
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
    vb = (SCRIPTS / "velstand_bench.py").read_text(encoding="utf-8", errors="replace")
    su = (SRC / "mjlab_microduck" / "tasks" / "microduck_standup_env_cfg.py").read_text(encoding="utf-8", errors="replace")
    ck("run_rise_reusable", "def run_rise(" in vb and "def _upright(" in vb)
    ck("bench_class", "class Bench:" in vb and "class OnnxMLP(" in vb)
    ck("standup_factory", "def make_microduck_standup_env_cfg(" in su)
    ck("standup_rough", "rough: bool = False" in su)
    ck("hd1910_kp8", "kp_fw=8.0" in (SRC / "mjlab_microduck" / "robot" / "microduck_constants.py").read_text(encoding="utf-8"))
    dt = (SRC / "mjlab_microduck" / "tasks" / "distill.py").read_text(encoding="utf-8", errors="replace")
    ck("mask_reuses_distill", "def fallen_mask_from_obs" in dt and "def expert_input" in dt)
    ck("mask_joints_flag", "--mask-joints" in (Path(__file__).read_text(encoding="utf-8")))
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
    ap.add_argument("--envs", type=int, default=192)
    ap.add_argument("--seconds", type=float, default=12.0)
    ap.add_argument("--device", default="cuda:0")
    ap.add_argument("--mask-joints", action="store_true", help="v8 teacher diagnostic: zero joint obs above 75 deg tilt")
    a = ap.parse_args()
    if a.selftest or not a.onnx:
        return selftest()

    import torch
    import mjlab_microduck.tasks  # noqa: F401
    from mjlab.envs import ManagerBasedRlEnv
    from mjlab_microduck.robot.microduck_constants import MICRODUCK_ALLCOLLISIONS_BACKLASH_ROBOT_CFG
    from mjlab_microduck.tasks.backlash import make_backlash_variant
    from mjlab_microduck.tasks.microduck_standup_env_cfg import make_microduck_standup_env_cfg
    from velstand_bench import Bench, OnnxMLP, run_rise

    cfg = make_microduck_standup_env_cfg(rough=True)
    cfg = make_backlash_variant(cfg, MICRODUCK_ALLCOLLISIONS_BACKLASH_ROBOT_CFG)
    cfg.scene.num_envs = a.envs
    cfg.seed = 0
    cfg.episode_length_s = 1e5
    for k in ("fallen_too_long", "time_out", "fell_over"):
        cfg.terminations.pop(k, None)
    for k in ("push_robot", "topple_push"):
        cfg.events.pop(k, None)
    for k in ("prone_init_prob", "fell_over_disable", "terrain_levels"):
        cfg.curriculum.pop(k, None)
    for k in [k for k, c in cfg.curriculum.items() if (c.params or {}).get("event_name") in ("push_robot", "topple_push")]:
        cfg.curriculum.pop(k)
    if "random_prone_init" in cfg.events:
        cfg.events["random_prone_init"].params.update(prone_prob=0.0, crouch_prob=0.0)
    for name, c in cfg.commands.items():
        c.resampling_time_range = (1e6, 1e6)
    env = ManagerBasedRlEnv(cfg=cfg, device=a.device, render_mode=None)
    env.common_step_counter = 10**9
    class StandupBench(Bench):
        def set_commands(self, twist, body):
            tw = self.twist
            tw.vel_command_b[:] = twist
            if hasattr(tw, "is_standing_env"):
                tw.is_standing_env[:] = True
            if hasattr(tw, "is_heading_env"):
                tw.is_heading_env[:] = False
            self.head._command[:] = 0.0
            if hasattr(self.body, "_raw"):
                self.body._raw[:] = body
                self.body._gate()
            elif hasattr(self.body, "_command"):
                self.body._command[:] = 0.0
            if self.mouth is not None:
                self.mouth._command[:] = 0.0

    bench = StandupBench(env)
    pol = OnnxMLP(a.onnx, torch.device(a.device))
    if a.mask_joints:
        from mjlab_microduck import layout
        from mjlab_microduck.tasks.distill import expert_input, fallen_mask_from_obs
        mask_cols = tuple(range(*layout.JOINT_BLOCKS))
        twist_slice = layout.OBS["twist"]
        grav_slice = layout.OBS["gravity"]

        base_pol = pol  # 避免同名闭包递归

        class MaskedJointPolicy:
            @torch.no_grad()
            def __call__(self, x):
                tilted = fallen_mask_from_obs(x, grav_slice, 75.0)
                return base_pol(expert_input(x, twist_slice, mask_cols, tilted))

        pol = MaskedJointPolicy()
    res = run_rise(bench, pol, k=a.envs // 6, seconds=a.seconds)
    print(f"## standup-env rise (12 s, rec % upright at end, never_rose %, t_rec s, mask_joints={a.mask_joints})")
    print("| case | " + Path(a.onnx).name + " |")
    print("|---|---|")
    for name, r in res.items():
        print(f"| {name} | rec={r['rec']:.2f} never_rose={r['never_rose']:.2f} "
              f"t_rec_p50={r['t_rec_p50']:.2f} peak_w_p50={r['peak_w_p50']:.2f} |")
    print(json.dumps({"onnx": a.onnx, "env": "Mjlab-StandUp-Rough-MicroDuck (HD-1910 kp8 backlash)",
                      "results": res}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
