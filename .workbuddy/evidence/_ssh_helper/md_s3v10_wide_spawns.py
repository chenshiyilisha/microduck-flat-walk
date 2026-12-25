#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3v10: official v8 PAIR completion — single variable ENABLE_WIDE_SPAWNS=True.

Why (first-hand evidence, 2026-12-25):
  S3v9 turned ON `ENABLE_JOINT_MASKED_TEACHER` but left `ENABLE_WIDE_SPAWNS=False`,
  whereas official docs/velstand_policy.md:234-248 (Stage v8a) introduces them as a
  PAIR. Diagnosis chain:
    - S3v9 G5 rise rec_mean 68.23 / min 9.38 (S3v8 all 0.0).
    - handoff --handoff-s 2.0: rec_min 0.0, home face-up 100% never_rose / 100% handoff.
    - handoff --handoff-s 4.0 sensitivity: home face-up STILL 0% / 100% never_rose,
      so it is not premature takeover.
    - masked teacher alone (g5_rise6_optimal_2048x6000_masked.log:245):
      home face-up rec=15.62 (unmasked 93.75), rj face-up 50.00 (unmasked 90.62).
      The v8 masked teacher ceiling IS the handoff ceiling for face-up.
    - mdp.py:4720-4729: WIDE_SPAWNS adds so3_prob=0.25 (uniform random orientation)
      and sit_prob=0.05 (exclusive sitting slice) on top of the random-joint slice
      S3v9 already had (0.5 / 0.9). Those are exactly the starts the student must
      learn without leaning on a masked teacher that cannot solve face-up.

Single-variable contract: same teacher, same S1b anchor, same seed 42, same
1024x2000, same v8 joint masking; ONLY `MICRODUCK_ENABLE_WIDE_SPAWNS=1` differs,
which flips `ENABLE_WIDE_SPAWNS` in microduck_velstand_env_cfg.py:476 from its
default False. Zero board writes, zero intent, simulation-side only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
SW = WS / "microduck-software"
EVID = WS / ".workbuddy" / "evidence"
HELPERS = EVID / "_ssh_helper"
ADAPT = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910"
SRC = ADAPT / "src"
SCRIPTS = ADAPT / "scripts"
BAM = EVID / "b-65d-hd1910-rough-20261223" / "bam-62bd8ce" / "src"
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
RUNS = SW / "logs" / "rsl_rl"
LOGS = EVID / "official_train_logs"
STATE = EVID / "official_s3v10_wide_spawns_state.json"
VERDICT = EVID / "s3v10_verdict.json"

EXP = "official_s3v10_wide_spawns_65d_hd1910"
TASK = "Mjlab-VelStand-Rough-MicroDuck"
BASE_EXP = "official_s3v9_optimal_teacher_65d_hd1910"
TEACHER = RUNS / "standup_65d_hd1910_optimal_2048x6000" / "2026-12-25_12-56-50_microduck_stand" / "model_5999.pt"
ANCHOR_EXP = "official_s1b_rough_finetune_65d_hd1910"
ANCHOR_NAME = "model_3498.pt"
ANCHOR: Path | None = None
ITERS = 2000
ENVS = 1024
SWITCH = "MICRODUCK_ENABLE_WIDE_SPAWNS"


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(LOGS / "official_s3v10.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_state(**kw) -> None:
    d = json.loads(STATE.read_text(encoding="utf-8")) if STATE.is_file() else {}
    d.update(kw)
    d["updated_at"] = now()
    STATE.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_ckpt(exp: str, name: str) -> Path | None:
    base = RUNS / exp
    if not base.is_dir():
        return None
    for d in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        p = d / name
        if p.is_file():
            return p
    return None


def env(warm: bool = True, wide: bool = True) -> dict:
    e = os.environ.copy()
    e["PYTHONPATH"] = os.pathsep.join([str(SRC), str(BAM)])
    e["MICRODUCK_STAND_TEACHER_PATH"] = str(TEACHER)
    e["MICRODUCK_WALK_ANCHOR_PATH"] = str(ANCHOR or find_ckpt(ANCHOR_EXP, ANCHOR_NAME))
    e[SWITCH] = "1" if wide else "0"
    if warm:
        e["MICRODUCK_WARM_START"] = "1"
    return e


def argv_for(envs: int, iters: int, exp: str = EXP) -> list[str]:
    return [str(PY), "-u", str(SRC / "mjlab_microduck" / "train_cli.py"), TASK,
            "--env.scene.num-envs", str(envs), "--agent.max-iterations", str(iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", exp,
            "--agent.load-run", "s1b_init", "--agent.load-checkpoint", ANCHOR_NAME,
            "--agent.resume", "True"]


def run_cmd(cmd: list[str], log_path: Path, e: dict, label: str) -> bool:
    log(f"{label} start")
    with open(log_path, "ab") as f:
        f.write(f"\n===== [{now()}] {label}\n".encode("utf-8"))
        rc = subprocess.call(cmd, cwd=str(SW), env=e, stdout=f, stderr=subprocess.STDOUT)
    log(f"{label} rc={rc}")
    return rc == 0


def gpu_idle() -> tuple[bool, str]:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits"],
            text=True, timeout=10).strip()
        util, mem = [int(x.strip()) for x in out.splitlines()[0].split(",")]
        apps = subprocess.check_output(
            ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader"],
            text=True, timeout=10).strip()
        py_busy = [ln for ln in apps.splitlines() if "python" in ln.lower()]
        return (mem < 512 and not py_busy), f"gpu_util={util}% mem={mem}MiB py_procs={len(py_busy)}"
    except Exception as exc:
        return False, f"GPU_CHECK_FAILED: {exc}"


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    vcfg = (SRC / "mjlab_microduck" / "tasks" / "microduck_velstand_env_cfg.py").read_text(encoding="utf-8")
    pipe = (HELPERS / "md_official_adapted_pipeline.py").read_text(encoding="utf-8")
    official = (SW / ".upstream/official-microduck_rl-20261216/docs/velstand_policy.md").read_text(encoding="utf-8")
    ck("teacher_exists", TEACHER.is_file())
    ck("anchor_exists", find_ckpt(ANCHOR_EXP, ANCHOR_NAME) is not None)
    ck("switch_default_off", SWITCH not in os.environ
       or f'os.environ.get("{SWITCH}", "0") == "1"' in vcfg)
    ck("wide_switch_defined", f'ENABLE_WIDE_SPAWNS = os.environ.get("{SWITCH}", "0") == "1"' in vcfg)
    ck("v8_mask_still_on", "ENABLE_JOINT_MASKED_TEACHER = True" in vcfg)
    ck("official_v8_pair", "ENABLE_WIDE_SPAWNS" in official and "ENABLE_JOINT_MASKED_TEACHER" in official)
    ck("export_alias", f'"{EXP}": "{TASK}"' in pipe)
    a10, a9 = argv_for(ENVS, ITERS, EXP), argv_for(ENVS, ITERS, BASE_EXP)
    diff = [(x, y) for x, y in zip(a10, a9) if x != y]
    ck("single_variable_argv", len(a10) == len(a9)
       and diff == [(EXP, BASE_EXP)])
    e_on, e_off = env(wide=True), env(wide=False)
    ck("wide_env_is_only_recipe_delta",
       set(e_on) == set(e_off)
       and {k: (e_off[k], v) for k, v in e_on.items() if v != e_off[k]}
       == {SWITCH: ("0", "1")})
    ck("teacher_and_anchor_env_identical",
       env(wide=True)["MICRODUCK_STAND_TEACHER_PATH"] == env(wide=False)["MICRODUCK_STAND_TEACHER_PATH"]
       and env(wide=True)["MICRODUCK_WALK_ANCHOR_PATH"] == env(wide=False)["MICRODUCK_WALK_ANCHOR_PATH"])
    ck("bool_rc_guard", "if not ok:" in Path(__file__).read_text(encoding="utf-8"))
    ok = all(x[1] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x[1] for x in checks)}/{len(checks)}")
    for n, c in checks:
        if not c:
            print("  FAIL:", n)
    return 0 if ok else 1


def evaluate(onnx: Path, e: dict) -> dict:
    teacher_onnx = EVID / "standup_65d_hd1910_optimal_2048x6000_5999.onnx"
    g5 = LOGS / f"g5_bench_{EXP}_rise.log"
    ok = run_cmd([str(PY), str(SCRIPTS / "velstand_bench.py"), str(onnx), "--only", "rise"],
                 g5, e, "G5 RISE")
    if not ok:
        return {"error": "G5_RISE_FAILED"}
    hg = EVID / "s3v10_handoff_gate.json"
    ok = run_cmd([str(PY), str(HELPERS / "md_handoff_gate.py"),
                  "--student", str(onnx), "--teacher", str(teacher_onnx),
                  "--handoff-s", "2.0", "--json", str(hg)],
                 LOGS / f"handoff_{EXP}.log", e, "HANDOFF 2.0")
    if not ok or not hg.is_file():
        return {"error": "HANDOFF_FAILED"}
    h = json.loads(hg.read_text(encoding="utf-8"))
    fams = h["families"]
    recs = [v["rec"] for v in fams.values()]
    s3v9 = json.loads((EVID / "s3v9_verdict.json").read_text(encoding="utf-8"))
    base_mean = s3v9["judge"]["s3v9_rec_mean"]
    mean, mn = sum(recs) / len(recs), min(recs)
    ready = mn >= 50.0 and mean > base_mean
    out = {
        "ts": now(), "student": str(onnx), "teacher": str(teacher_onnx),
        "single_variable": f"{SWITCH}=1 (ENABLE_WIDE_SPAWNS=True)",
        "s3v9_rec_mean": base_mean,
        "s3v10_rec_mean": round(mean, 2), "s3v10_rec_min": round(mn, 2),
        "handoff_rec_mean": round(mean, 2), "handoff_rec_min": round(mn, 2),
        "handoff_env_frac_mean": round(sum(v["handoff_env_frac"] for v in fams.values()) / len(fams), 2),
        "families": fams,
        "verdict": "READY_FOR_BOARD_EVAL" if ready else "NEEDS_RECIPE_ITERATION",
        "boundary": "simulation-side only; no board write; NOT_SHIPPABLE",
    }
    VERDICT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--resume-g4", action="store_true",
                    help="skip training and resume G4 export + G5/handoff from final ckpt")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if selftest() != 0:
        return 2
    global ANCHOR
    anchor = find_ckpt(ANCHOR_EXP, ANCHOR_NAME)
    ANCHOR = anchor
    if not (TEACHER.is_file() and anchor):
        log("FAIL_CLOSED_PARENT")
        return 2
    e = env(warm=True, wide=True)
    if not a.resume_g4:
        idle, info = gpu_idle()
        if not idle:
            log(f"FAIL_CLOSED_GPU_BUSY {info}")
            return 3
        init = RUNS / EXP / "s1b_init"
        init.mkdir(parents=True, exist_ok=True)
        if not (init / ANCHOR_NAME).is_file():
            shutil.copy2(anchor, init / ANCHOR_NAME)
        write_state(status="S3V10_RUNNING", teacher=str(TEACHER), anchor=str(anchor), switch=f"{SWITCH}=1")
        smoke = LOGS / f"smoke_{EXP}.log"
        if not run_cmd(argv_for(64, 5), smoke, e, "SMOKE 64x5"):
            write_state(status="SMOKE_FAILED")
            return 2
        ok = run_cmd(argv_for(ENVS, ITERS), LOGS / f"{EXP}.log", e, "TRAIN 1024x2000")
        if not ok:
            write_state(status="S3V10_FAILED", rc=1)
            return 2
        write_state(status="S3V10_COMPLETE", rc=0)
    cands = sorted((RUNS / EXP).glob(f"*/model_{ITERS - 1}.pt"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    ckpt = cands[0] if cands else None
    if not (ckpt and ckpt.is_file()):
        write_state(status="S3V10_FAILED_NO_FINAL_CKPT")
        return 2
    write_state(status="S3V10_COMPLETE", ckpt=str(ckpt), rc=0)
    onnx = EVID / f"{EXP}_{ITERS - 1}.onnx"
    ok = run_cmd([str(PY), str(HELPERS / "md_official_adapted_pipeline.py"), "--export",
                  str(ckpt.parent), str(ITERS - 1), str(onnx)],
                 LOGS / f"g4_export_{EXP}_{ITERS - 1}.log", env(warm=False, wide=False), "G4 EXPORT")
    if not ok:
        write_state(status="G4_FAILED", g4_ok=False)
        return 2
    verdict = evaluate(onnx, env(warm=False, wide=False))
    write_state(status="PHASE_DONE", g4_ok=True, onnx=str(onnx), verdict=verdict.get("verdict"))
    print(json.dumps(verdict, ensure_ascii=False, indent=2), flush=True)
    return 0 if "error" not in verdict else 2


if __name__ == "__main__":
    raise SystemExit(main())
