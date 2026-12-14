#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""训练断点续训：确定性计划 CLI + 源码契约判据（2026-12-14，纯离线零 GPU 调用）。

解决三件事：
1. AI 不必每次重查 rsl_rl / mjlab 源码推演 resume 参数——一条命令产出可直接
   复制执行的 argv，含最高 iter 的 ckpt 与**剩余**迭代。
2. 锁住一手契约（源码锚）：CLI 有 resume 分支；learn() 是 total=start+N
   （传原总数会冲到 5500）；ckpt 含 optimizer/iter；mjlab runner 恢复
   common_step_counter；adaptive-KL lr 本体不入 ckpt。
3. 负对照自检：改坏「剩余迭代」「最高 iter 选择」「已完成判定」必红。

用法（AI 直接复制）：
  PY -u $ROOT/.workbuddy/scripts/microduck-toolbox/md_training_resume_plan.py \
      --experiment sympilot_base_s11_formal [--out <evidence.json>]
  PY -u ... --selftest        # 脱机合成 fixture 自检
  PY -u ... --audit --out <evidence.json>   # 真源码锚 + 合成场景，门禁用

诚实边界：本工具只生成计划，不启动训练、不碰板、不写共享源码。
续训腿非位级等价（adaptive lr / rollout 缓冲 / tensorboard 新 run 曲线）。
"""
from __future__ import annotations

import argparse
import atexit
import json
import re
import shlex
import shutil
import tempfile
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
DEF_LOGS = WS / "microduck-software/logs/rsl_rl"
TRAIN_EXE = WS / "microduck-software/.venv-mjlab/Scripts/train.exe"
BAMMG = WS / "microduck-software/.upstream/bam-mg-rl"
SRC = WS / "microduck-software/.upstream/mr65d-src/src"

CAVEATS = [
    "adaptive-KL self.learning_rate not stored in ckpt; first KL step restarts from config 1e-3",
    "rollout buffer not persisted; resume is from checkpoint, not bit-exact crash site",
    "each resume creates a new timestamp run dir; tensorboard curves are discontinuous",
    "resumed A/B leg must be marked NON_BIT_EXACT in the judgement evidence",
]

# (name, file, required literal) - all read from the installed source, not guessed.
SOURCE_ANCHORS = (
    ("cli_resume_branch", ".venv-mjlab/Lib/site-packages/mjlab/scripts/train.py", "if cfg.agent.resume:"),
    ("cli_runner_load", ".venv-mjlab/Lib/site-packages/mjlab/scripts/train.py", "runner.load(str(resume_path))"),
    ("learn_total_is_start_plus_n", ".venv-mjlab/Lib/site-packages/rsl_rl/runners/on_policy_runner.py",
     "total_it = start_it + num_learning_iterations"),
    ("ppo_saves_optimizer", ".venv-mjlab/Lib/site-packages/rsl_rl/algorithms/ppo.py",
     '"optimizer_state_dict": self.optimizer.state_dict()'),
    ("mjlab_restores_env_counter", ".venv-mjlab/Lib/site-packages/mjlab/rl/runner.py", "common_step_counter"),
)


def find_best(logs_root: Path, experiment: str) -> dict | None:
    """Highest-iteration model_N.pt across ALL run dirs (a crashed resume can
    leave a fresh empty timestamp dir next to the real checkpoint)."""
    exp_dir = logs_root / experiment
    if not exp_dir.is_dir():
        return None
    best: dict | None = None
    for run in sorted(exp_dir.iterdir()):
        if not run.is_dir():
            continue
        for ck in run.glob("model_*.pt"):
            m = re.fullmatch(r"model_(\d+)\.pt", ck.name)
            if not m:
                continue
            it = int(m.group(1))
            if best is None or it > best["iter"]:
                best = {"run": run.name, "ckpt": ck.name, "iter": it}
    return best


def make_plan(logs_root: Path, experiment: str, max_iters: int, envs: int,
              seed: int, save_interval: int, logger: str) -> dict:
    best = find_best(logs_root, experiment)
    complete = best is not None and best["iter"] >= max_iters
    if complete:
        verdict, remain, argv = "ALREADY_COMPLETE_SKIP", 0, []
    elif best is None:
        verdict, remain = "START_FRESH_PLAN_READY", max_iters
        argv = [str(TRAIN_EXE), "Mjlab-Velocity-Flat-MicroDuck",
                "--env.scene.num-envs", str(envs), "--env.seed", str(seed),
                "--agent.max_iterations", str(remain), "--agent.save-interval", str(save_interval),
                "--agent.logger", logger, "--agent.experiment-name", experiment]
    else:
        verdict, remain = "RESUME_PLAN_READY", max_iters - best["iter"]
        argv = [str(TRAIN_EXE), "Mjlab-Velocity-Flat-MicroDuck",
                "--env.scene.num-envs", str(envs), "--env.seed", str(seed),
                "--agent.max_iterations", str(remain), "--agent.save-interval", str(save_interval),
                "--agent.logger", logger, "--agent.experiment-name", experiment,
                "--agent.resume", "True", "--agent.load-run", best["run"],
                "--agent.load-checkpoint", best["ckpt"]]
    shell = ""
    if argv:
        shell = ("export PYTHONPATH=" + shlex.quote(str(BAMMG) + ":" + str(SRC))
                 + "; " + " ".join(shlex.quote(a) for a in argv))
    return {
        "asof": "2026-12-14",
        "experiment": experiment,
        "logs_root": str(logs_root),
        "best_checkpoint": best,
        "max_iters": max_iters,
        "remaining_iters": remain,
        "verdict": verdict,
        "resume_argv": argv,
        "shell_cmd": shell,
        "caveats": CAVEATS,
        "zero_side_effects": True,
    }


def _opt(argv: list[str], flag: str) -> str | None:
    try:
        return argv[argv.index(flag) + 1]
    except (ValueError, IndexError):
        return None


def _scenarios() -> tuple[list[tuple[str, bool, str]], Path]:
    """Build synthetic fixtures; return (checks, tempdir to keep alive)."""
    td = Path(tempfile.mkdtemp(prefix="md_resume_plan_"))
    exp = "synthetic_exp"
    root = td / "logs"
    checks: list[tuple[str, bool, str]] = []

    def plan_for(max_iters: int) -> dict:
        return make_plan(root, exp, max_iters, 4096, 11, 500, "tensorboard")

    # S1 fresh
    p = plan_for(1000)
    checks.append(("S1_fresh_verdict", p["verdict"] == "START_FRESH_PLAN_READY", str(p["verdict"])))
    checks.append(("S1_fresh_no_resume", _opt(p["resume_argv"], "--agent.resume") is None, "no flag"))
    checks.append(("S1_fresh_total_iters", _opt(p["resume_argv"], "--agent.max_iterations") == "1000", "1000"))

    # S2 resume from 500
    d = root / exp / "old_run"
    d.mkdir(parents=True)
    (d / "model_500.pt").touch()
    p = plan_for(1000)
    checks.append(("S2_resume_verdict", p["verdict"] == "RESUME_PLAN_READY", str(p["verdict"])))
    checks.append(("S2_remaining_not_total", p["remaining_iters"] == 500, f"remain={p['remaining_iters']}"))
    checks.append(("S2_resume_flag", _opt(p["resume_argv"], "--agent.resume") == "True", "True"))
    checks.append(("S2_load_run", _opt(p["resume_argv"], "--agent.load-run") == "old_run", "old_run"))
    checks.append(("S2_load_ckpt", _opt(p["resume_argv"], "--agent.load-checkpoint") == "model_500.pt", "model_500.pt"))

    # S3 complete at 1000 -> skip, no argv
    (d / "model_1000.pt").touch()
    p = plan_for(1000)
    checks.append(("S3_complete_verdict", p["verdict"] == "ALREADY_COMPLETE_SKIP", str(p["verdict"])))
    checks.append(("S3_complete_no_argv", p["resume_argv"] == [], "empty"))

    # S4 crashed resume left a newer empty dir; real ckpt is in older dir
    root2 = td / "logs2"
    d2 = root2 / exp / "older"
    d2.mkdir(parents=True)
    (d2 / "model_500.pt").touch()
    empty = root2 / exp / "zzz_new_empty"
    empty.mkdir()
    (empty / "marker").touch()
    p = make_plan(root2, exp, 1000, 4096, 11, 500, "tensorboard")
    checks.append(("S4_ignores_empty_newest", p["best_checkpoint"]["run"] == "older", str(p["best_checkpoint"])))
    checks.append(("S4_still_remaining_500", p["remaining_iters"] == 500, f"remain={p['remaining_iters']}"))

    # Negative control: the old bug (passing total instead of remaining) must be
    # caught by the same assertion; if this check flips true the gate is fake-green.
    bad = p["resume_argv"][:]
    i = bad.index("--agent.max_iterations")
    bad[i + 1] = "1000"
    detector = _opt(bad, "--agent.max_iterations") == str(p["remaining_iters"])
    checks.append(("NEG_injected_total_iters_detected", detector is False, f"detector={detector}"))
    return checks, td


def source_checks() -> list[tuple[str, bool, str]]:
    sw = WS / "microduck-software"
    out = []
    for name, rel, literal in SOURCE_ANCHORS:
        f = sw / rel
        ok = f.is_file() and literal in f.read_text(encoding="utf-8", errors="replace")
        out.append((name, ok, literal))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="MicroDuck resume planner / contract judge (offline)")
    ap.add_argument("--experiment", help="plan a real experiment from logs/rsl_rl/<experiment>")
    ap.add_argument("--logs-root", default=str(DEF_LOGS))
    ap.add_argument("--max-iters", type=int, default=5000)
    ap.add_argument("--envs", type=int, default=4096)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--save-interval", type=int, default=500)
    ap.add_argument("--logger", default="tensorboard")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--out", help="write JSON evidence to this path")
    a = ap.parse_args()

    checks, td = _scenarios()
    atexit.register(shutil.rmtree, td, ignore_errors=True)
    if a.selftest:
        failed = [c for c in checks if not c[1]]
        print(f"SELFTEST PASS {len(checks) - len(failed)}/{len(checks)}" if not failed
              else f"SELFTEST FAIL {len(failed)}/{len(checks)}: {failed}")
        return 1 if failed else 0

    if a.audit:
        src = source_checks()
        all_checks = checks + src
        passed = sum(1 for _, ok, _ in all_checks if ok)
        verdict = "RESUME_CONTRACT_OK" if passed == len(all_checks) else "RESUME_CONTRACT_FAIL"
        evidence = {
            "asof": "2026-12-14",
            "verdict": verdict,
            "passed": passed,
            "total": len(all_checks),
            "checks": [{"name": n, "status": "PASS" if ok else "FAIL", "detail": d}
                       for n, ok, d in all_checks],
            "caveats": CAVEATS,
            "zero_side_effects": True,
        }
        text = json.dumps(evidence, ensure_ascii=False, indent=2)
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if verdict == "RESUME_CONTRACT_OK" else 1

    if not a.experiment:
        ap.error("one of --experiment / --selftest / --audit is required")
    plan = make_plan(Path(a.logs_root), a.experiment, a.max_iters, a.envs,
                     a.seed, a.save_interval, a.logger)
    text = json.dumps(plan, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
