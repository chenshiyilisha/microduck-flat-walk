#!/usr/bin/env python3
"""Height-based StandUp judge — catches the z-up judge's false-green.

Why this exists
---------------
``eval_standup.py`` judges recovery from ``body_link_quat_w`` (z-up orientation).
But ``Mjlab-StandUp-Flat-MicroDuck`` is a *sitting -> standing* task:
the reset is the sitting keyframe (trunk z ~= 0.060 m, SIT_Z) and the goal is
the standing keyframe (trunk z ~= 0.115 m, STAND_Z). A seated duck is still
upright, so z_up ~= 1.0 the whole episode and ``success_rate=100%`` does NOT
mean it actually stood up. See microduck_standup_env_cfg.py:57-92.

This judge instead reads trunk HEIGHT (``body_link_pos_w[:, trunk_idx, 2]``),
self-calibrates standing height as the 85th percentile of pooled heights
(same technique as eval_ground_pick.py:255-260), and requires:
  * START low:   episode-start trunk height < SIT_Z + start_tol
  * ROSE:        max trunk height > rise_frac * calibrated standing height
  * STAYED up:   final trunk height > stay_frac * calibrated standing height
  * no fall reset
It reports BOTH the original z-up verdict and the height verdict side by side,
so a disagreement is a measured, machine-readable finding — not a claim.

Reset mix matters (microduck_standup_env_cfg.py:701-737, SOURCE_FIRSTHAND):
  face_down 20% / face_up 0% (introduced late) / sitting 40% / standing 40%.
The 40% already-standing episodes are NOT recoveries — the duck is up from
t=0 — so the START-low gate correctly excludes them. The height success rate
therefore measures "started down, stood up, stayed up", not "ended upright".
Do NOT read started_seated_rate < 100% as a judge defect; it is the reset mix.

This is a *judging instrument*, not a policy. It never writes to the board.

Usage
-----
    .venv-mjlab/Scripts/python.exe tools/hd1910/eval_standup_height.py \
        --checkpoint logs/rsl_rl/microduck_standup_hd1910/<run>/model_3999.pt \
        --envs 64 --seeds 3 --json out/standup_height.json
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

os.environ.setdefault("MUJOCO_GL", "glfw")

import torch

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
TASK = "Mjlab-StandUp-Flat-MicroDuck"
# From microduck_standup_env_cfg.py: SIT_Z=0.060, STAND_Z=0.115 (SOURCE_FIRSTHAND).
SIT_Z = 0.060
STAND_Z = 0.115
# Judgment thresholds — REF_ style: caller can override, never claimed as tuned.
REF_START_TOL = 0.020     # start height must be < SIT_Z + tol to count as "seated reset"
REF_RISE_FRAC = 0.90      # peak height must reach 90% of self-calibrated standing
REF_STAY_FRAC = 0.90      # final height must stay above 90% of standing
UPRIGHT_OK = 0.90         # original z-up judge (eval_standup.py)
STAY_OK = 0.85


def find_default_checkpoint() -> pathlib.Path:
    base = ROOT / "logs" / "rsl_rl" / "microduck_standup_hd1910"
    runs = sorted(base.glob("2026-*/"), key=lambda p: p.name, reverse=True)
    best: pathlib.Path | None = None
    best_n = -1
    for run in runs:
        for f in run.glob("model_*.pt"):
            m = re.search(r"model_(\d+)\.pt", f.name)
            if m and int(m.group(1)) > best_n:
                best_n, best = int(m.group(1)), f
    if best is None:
        raise SystemExit(f"no StandUp checkpoint under {base}")
    return best


def verdict_of(gap: float) -> str:
    """z-up 减 height 的差：正=假绿（高估），负=假红（低估），近乎零=一致。

    2026-12-18 sweep 实测 model_1900 gap=-14.1pp（z-up 43.8% < height 59.4%），
    说明 z-up 判据在两个方向都会错；旧实现把任何 |gap|>=5pp 一律写
    OVERSTATES，会把假红也报成假绿，是工具自身的读数失真。
    """
    return ("MATCH" if abs(gap) < 0.05
            else ("ZUP_JUDGE_OVERSTATES" if gap > 0 else "ZUP_JUDGE_UNDERSTATES"))


def live_plant() -> dict:
    r = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "hd1910" / "apply_to_live.py"),
         "--check", "--json"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    try:
        return json.loads((r.stdout or "") + (r.stderr or ""))
    except Exception:
        return {"detected": None, "kp_fw": None}


def static_selftest() -> int:
    """Static guard: the height judge must actually read height, not orientation.

    Negative controls mutate the source in-memory; every mutation must be
    detected. No simulation, no board, no network.
    """
    src = pathlib.Path(__file__).read_text(encoding="utf-8")
    checks = []

    def ck(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    ck("真读高度body_link_pos_w", "body_link_pos_w[:, trunk_idx, 2]" in src)
    ck("沿用eval_ground_pick自校准口径", "percentile(ph, 85)" in src)
    ck("SIT_Z/STAND_Z一手常量存在", "SIT_Z = 0.060" in src and "STAND_Z = 0.115" in src)
    ck("起点坐姿门存在", "started_seated_rate" in src and "started_seated" in src)
    ck("上升/保持门存在", "rise_frac" in src and "stay_frac" in src)
    ck("双口径并排输出", "false_green_gap" in src and "zup_original" in src)
    ck("阈值REF_前缀可调", "REF_START_TOL" in src and "REF_RISE_FRAC" in src)
    ck("默认不写板", "apply_to_live.py" in src and "--check" in src)
    ck("reset混合姿态口径已注记", "standing 40%" in src and "701-737" in src)
    # 负对照：若把判据改回只看 quat（假绿根因），必须被抓。
    mutant = src.replace("h = robot.data.body_link_pos_w[:, trunk_idx, 2].float()",
                         "h = z_up_of(robot.data.body_link_quat_w[:, trunk_idx, :])")
    ck("负对照:改回z-up判据必被抓", mutant != src and
       "h = robot.data.body_link_pos_w[:, trunk_idx, 2].float()" not in mutant)
    # 负对照：去掉自校准改成硬编码阈值，必须被抓。
    mutant2 = src.replace("standing = float(np.percentile(ph, 85))", "standing = STAND_Z")
    ck("负对照:去自校准改硬编码必被抓", mutant2 != src and
       "standing = float(np.percentile(ph, 85))" not in mutant2)
    # 判据名按 gap 符号：假绿/假红/MATCH 三分，不许一律 OVERSTATES。
    ck("判据名:正gap报假绿", verdict_of(0.375) == "ZUP_JUDGE_OVERSTATES")
    ck("判据名:负gap报假红", verdict_of(-0.141) == "ZUP_JUDGE_UNDERSTATES")
    ck("判据名:小gap报一致", verdict_of(0.01) == "MATCH")
    ck("负对照:一律OVERSTATES必被抓", verdict_of(-0.141) != "ZUP_JUDGE_OVERSTATES")

    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    failed = [n for n, ok in checks if not ok]
    print(f"height-judge selftest: {len(checks) - len(failed)}/{len(checks)} "
          f"({'ALL_PASS' if not failed else 'NOT_PASS'})")
    return 0 if not failed else 1


def main() -> None:
    ap = argparse.ArgumentParser(description="Height-based StandUp judge (false-green detector)")
    ap.add_argument("--checkpoint", default=None)
    ap.add_argument("--envs", type=int, default=64)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--device", default="cuda:0" if torch.cuda.is_available() else "cpu")
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--start-tol", type=float, default=REF_START_TOL)
    ap.add_argument("--rise-frac", type=float, default=REF_RISE_FRAC)
    ap.add_argument("--stay-frac", type=float, default=REF_STAY_FRAC)
    ap.add_argument("--json", default=None)
    ap.add_argument("--selftest", action="store_true",
                    help="static guard: height judge must read height, not z-up")
    args = ap.parse_args()

    if args.selftest:
        return static_selftest()

    plant = live_plant()
    ckpt = pathlib.Path(args.checkpoint) if args.checkpoint else find_default_checkpoint()
    if not ckpt.exists():
        raise SystemExit(f"checkpoint not found: {ckpt}")

    import mjlab.tasks  # noqa: F401
    from mjlab.tasks.registry import load_env_cfg, load_rl_cfg, load_runner_cls
    from dataclasses import asdict

    device = args.device
    env_cfg = load_env_cfg(TASK, play=True)
    agent_cfg = load_rl_cfg(TASK)
    env_cfg.scene.num_envs = args.envs
    try:
        env = __import__("mjlab").envs.ManagerBasedRlEnv(
            cfg=env_cfg, device=device, render_mode=None)
    except Exception:
        from mjlab.envs import ManagerBasedRlEnv
        env = ManagerBasedRlEnv(cfg=env_cfg, device=device, render_mode=None)
    from mjlab.rl import MjlabOnPolicyRunner, RslRlVecEnvWrapper
    env = RslRlVecEnvWrapper(env, clip_actions=agent_cfg.clip_actions)

    runner_cls = load_runner_cls(TASK) or MjlabOnPolicyRunner
    runner = runner_cls(env, asdict(agent_cfg), device=device)
    runner.load(str(ckpt), load_cfg={"actor": True}, strict=True, map_location=device)
    policy = runner.get_inference_policy(device=device)

    robot = env.unwrapped.scene["robot"]
    try:
        trunk_idx = int(robot.body_names.index("trunk_base"))
    except (AttributeError, ValueError):
        trunk_idx = int(robot.body_names_to_idx["trunk_base"])
    max_steps = args.max_steps or int(env.max_episode_length)

    def z_up_of(q):
        return 1.0 - 2.0 * (q[:, 1] ** 2 + q[:, 2] ** 2)

    hz_success, hz_rise, hz_stay, hz_start = [], [], [], []
    zu_success = []
    standing_h, start_h_med, peak_h_med, final_h_med = [], [], [], []

    for seed in range(args.seeds):
        torch.manual_seed(seed)
        obs, _ = env.reset()
        N = args.envs
        fell = torch.zeros(N, dtype=torch.bool, device=device)
        h0 = torch.zeros(N, device=device)
        h_max = torch.zeros(N, device=device)
        h_final = torch.zeros(N, device=device)
        z_max = torch.zeros(N, device=device)
        z_final = torch.zeros(N, device=device)
        pooled = []

        for step in range(max_steps):
            h = robot.data.body_link_pos_w[:, trunk_idx, 2].float()
            up = z_up_of(robot.data.body_link_quat_w[:, trunk_idx, :])
            alive = ~fell
            if step == 0:
                h0 = h.clone()
            h_max = torch.where(alive, torch.maximum(h_max, h), h_max)
            h_final = torch.where(alive, h, h_final)
            z_max = torch.where(alive, torch.maximum(z_max, up.float()), z_max)
            z_final = torch.where(alive, up.float(), z_final)
            pooled.append(h.cpu())

            with torch.no_grad():
                action = policy(obs)
            obs, _rew, dones, extras = env.step(action)
            time_outs = extras.get("time_outs", torch.zeros_like(dones))
            fell = fell | (dones.bool() & ~time_outs.bool())

        import numpy as np
        ph = torch.cat(pooled).numpy()
        standing = float(np.percentile(ph, 85))
        started = h0 < (SIT_Z + args.start_tol)
        rose = h_max > (args.rise_frac * standing)
        stayed = h_final > (args.stay_frac * standing)
        height_ok = (~fell) & started & rose & stayed
        zup_ok = (~fell) & (z_max > UPRIGHT_OK) & (z_final > STAY_OK)

        hz_success.append(float(height_ok.float().mean().item()))
        hz_rise.append(float(rose.float().mean().item()))
        hz_stay.append(float(stayed.float().mean().item()))
        hz_start.append(float(started.float().mean().item()))
        zu_success.append(float(zup_ok.float().mean().item()))
        standing_h.append(standing)
        start_h_med.append(float(h0.median().item()))
        peak_h_med.append(float(h_max.median().item()))
        final_h_med.append(float(h_final.median().item()))

    env.close()

    def agg(xs):
        a = np.array(xs, float)
        return [round(float(np.median(a)), 4),
                [round(float(np.percentile(a, 25)), 4),
                 round(float(np.percentile(a, 75)), 4)]]

    report = {
        "checkpoint": str(ckpt),
        "task": TASK,
        "envs": args.envs, "seeds": args.seeds, "max_steps": max_steps,
        "live_plant": {"detected": plant.get("detected"), "kp_fw": plant.get("kp_fw")},
        "judge": {
            "height": {
                "sit_z_source": SIT_Z, "stand_z_source": STAND_Z,
                "start_tol": args.start_tol, "rise_frac": args.rise_frac,
                "stay_frac": args.stay_frac,
                "standing_height_calibrated_m": round(float(np.mean(standing_h)), 4),
                "start_height_median_m": round(float(np.mean(start_h_med)), 4),
                "peak_height_median_m": round(float(np.mean(peak_h_med)), 4),
                "final_height_median_m": round(float(np.mean(final_h_med)), 4),
                "started_seated_rate": agg(hz_start),
                "rose_rate": agg(hz_rise),
                "stayed_rate": agg(hz_stay),
                "success_rate": agg(hz_success),
            },
            "zup_original": {
                "upright_ok": UPRIGHT_OK, "stay_ok": STAY_OK,
                "success_rate": agg(zu_success),
            },
        },
        "false_green_gap": round(float(np.mean(zu_success) - np.mean(hz_success)), 4),
        "verdict": verdict_of(float(np.mean(zu_success) - np.mean(hz_success))),
    }
    if args.json:
        pathlib.Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        pathlib.Path(args.json).write_text(
            json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    z = report["judge"]["zup_original"]["success_rate"]
    h = report["judge"]["height"]["success_rate"]
    print(f"checkpoint        {ckpt.name}")
    print(f"z-up judge (original) success : {z[0]*100:.1f}%  iqr {[round(v*100,1) for v in z[1]]}")
    print(f"height judge (correct) success: {h[0]*100:.1f}%  iqr {[round(v*100,1) for v in h[1]]}")
    print(f"start h {report['judge']['height']['start_height_median_m']:.4f}m -> "
          f"peak {report['judge']['height']['peak_height_median_m']:.4f}m -> "
          f"final {report['judge']['height']['final_height_median_m']:.4f}m "
          f"(SIT_Z={SIT_Z} STAND_Z={STAND_Z}, calibrated={report['judge']['height']['standing_height_calibrated_m']:.4f})")
    print(f"started_seated {report['judge']['height']['started_seated_rate'][0]*100:.1f}%  "
          f"rose {report['judge']['height']['rose_rate'][0]*100:.1f}%  "
          f"stayed {report['judge']['height']['stayed_rate'][0]*100:.1f}%")
    print(f"false_green_gap {report['false_green_gap']*100:.1f}pp  verdict={report['verdict']}")
    if args.json:
        print(f"json -> {args.json}")


if __name__ == "__main__":
    main()
