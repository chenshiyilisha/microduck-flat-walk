#!/usr/bin/env python
"""65D/HD-1910 supine get-up StandUp training launcher (offline, never flashes board).

One-shot entry for the board's 65D mouth-v1 / HD-1910 kp8 plant:
  python md_supine_getup_train.py --selftest
  python md_supine_getup_train.py --plan
  python md_supine_getup_train.py --launch-smoke
  python md_supine_getup_train.py --launch-explore

Guardrails: verifies HD-1910 kp8 plant + 65D/15D contract + PR#54 BC gate +
GPU idle before launch; never writes to the board or triggers physical motion.
Official StandUp curriculum ramps face_up_prob 0 -> 0.35 at step 2500*24
(= 2500 iters @ 24 steps/env), so explore is 1024 envs x 3000 iters.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SW = os.path.join(ROOT, "microduck-software")
ADAPT = os.path.join(ROOT, ".workbuddy", "evidence", "b-65d-hd1910-rough-20261223", "mr65d-src-hd1910")
SRC = os.path.join(ADAPT, "src")
TASKS = os.path.join(SRC, "mjlab_microduck", "tasks")
PY = os.path.join(SW, ".venv-mjlab", "Scripts", "python.exe")
BAM = os.path.join(SW, ".upstream", "bam-62bd8ce12154340be97e06f7f41a0ca8f116d967")
PYTHONPATH = os.pathsep.join([SRC, BAM])
TASK = "Mjlab-StandUp-Rough-MicroDuck"
CURRICULUM_FULL_ITER = 2500


def read(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        return f.read()


def guard() -> dict:
    const = read(os.path.join(SRC, "mjlab_microduck", "robot", "microduck_constants.py"))
    cfg = read(os.path.join(TASKS, "microduck_standup_env_cfg.py"))
    layout = read(os.path.join(SRC, "mjlab_microduck", "layout.py"))
    distill = read(os.path.join(TASKS, "distill.py"))
    return {
        "py_exists": os.path.isfile(PY),
        "bam_exists": os.path.isdir(BAM),
        "kp8": "8.0" in const or "kp_fw=8" in const,
        "obs65": 'OBS_LEN = OBS["_len"][1]  # 65' in layout and 'ACTION_LEN = N_JOINTS     # 15' in layout,
        "face_up_curr": '"face_up_prob": 0.35' in cfg and "2500 * 24" in cfg,
        "side_roll_curr": bool(re.search(r'"face_up_roll_max"\s*:\s*math\.radians\(90\)', cfg)),
        "pr54_gate": "dynamic_fall_ang_vel_max" in distill and "3.0" in distill,
        "no_xl330_teacher": "hf_checkpoint" in distill and "pollen-robotics" not in distill.split("def _resolve_checkpoint")[-1][:400],
    }


def gpu_idle() -> tuple[bool, str]:
    """VRAM < 512 MiB and no python CUDA context; util% alone false-blocks on desktop composition (error 137)."""
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
            text=True, timeout=10,
        ).strip()
        util, mem = [int(x.strip()) for x in out.splitlines()[0].split(",")]
        apps = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader"],
            text=True, timeout=10,
        ).strip()
        py_busy = [ln for ln in apps.splitlines() if "python" in ln.lower()]
        return (mem < 512 and not py_busy), f"gpu_util={util}% mem={mem}MiB py_procs={len(py_busy)}"
    except Exception as exc:
        return False, f"GPU_CHECK_FAILED: {exc}"


def cmd(envs: int, iters: int, experiment: str) -> str:
    return (
        f'cd "{SW}" && PYTHONPATH="{PYTHONPATH}" "{PY}" '
        f'"{os.path.join(SRC, "mjlab_microduck", "train_cli.py")}" {TASK} '
        f'--env.scene.num-envs {envs} --agent.max-iterations {iters} '
        f'--agent.num-steps-per-env 24 --agent.seed 42 --env.seed 42 '
        f'--agent.logger tensorboard --agent.experiment-name {experiment}'
    )


def selftest() -> bool:
    g = guard()
    for k, v in g.items():
        print(f"  [{'PASS' if v else 'FAIL'}] {k}")
    ok = all(g.values())
    print("SELFTEST_PASS" if ok else "SELFTEST_FAIL")
    return ok


def launch(envs: int, iters: int, experiment: str) -> int:
    if not selftest():
        print("LAUNCH_ABORTED: plant/contract guard failed", file=sys.stderr)
        return 2
    idle, info = gpu_idle()
    print(f"GPU_IDLE={idle} ({info})")
    if not idle:
        print("LAUNCH_ABORTED: GPU busy, do not change plant while another train runs", file=sys.stderr)
        return 3
    argv = [PY, os.path.join(SRC, "mjlab_microduck", "train_cli.py"), TASK,
            "--env.scene.num-envs", str(envs),
            "--agent.max-iterations", str(iters),
            "--agent.num-steps-per-env", "24",
            "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard",
            "--agent.experiment-name", experiment]
    print("LAUNCH_ARGV:", " ".join(argv))
    env = os.environ.copy()
    env["PYTHONPATH"] = PYTHONPATH
    return subprocess.call(argv, cwd=SW, env=env)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--launch-smoke", action="store_true")
    ap.add_argument("--launch-explore", action="store_true")
    ap.add_argument("--envs", type=int, default=1024)
    ap.add_argument("--iters", type=int, default=3000)
    ap.add_argument("--experiment", default="standup_65d_hd1910_supine_explore")
    a = ap.parse_args()
    if a.selftest:
        return 0 if selftest() else 1
    if a.plan:
        print("SMOKE:", cmd(64, 5, "smoke_standup_65d_hd1910_supine"))
        print("EXPLORE:", cmd(1024, 3000, "standup_65d_hd1910_supine_explore"))
        print(f"CURRICULUM_FULL_ITER={CURRICULUM_FULL_ITER} (face_up_prob=0.35)")
        return 0
    if a.launch_smoke:
        return launch(64, 5, "smoke_standup_65d_hd1910_supine")
    if a.launch_explore:
        return launch(a.envs, a.iters, a.experiment)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
