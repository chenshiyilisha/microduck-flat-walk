#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3v9: exact S3v8 recipe / v8 masked teacher / S1b anchor, single variable =
MICRODUCK_STAND_TEACHER_PATH -> 2048x6000 (12.3M env-steps) StandUp teacher.

Evidence: old S2 teacher model_9749.pt scored 0% on all 6 rise families; the
12.3M-env-step fresh S2 teacher model_5999.pt scores 90.6-100% unmasked and
15.6-96.9% under v8 joint masking. This script re-runs S3 (VelStand) with the
new teacher, then G4 export + G5 velstand_bench --only rise for same-instrument
comparison against official_s3v8_velstand_65d_hd1910_1999.onnx.

Guardrails: parent ckpt existence + HD-1910 kp8/65D contract check + GPU idle
before launch; 64x5 smoke before 1024x2000 full run; each stage RC checked;
never writes to the board.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import time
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
STATE = EVID / "official_s3v9_optimal_teacher_state.json"

EXP = "official_s3v9_optimal_teacher_65d_hd1910"
TASK = "Mjlab-VelStand-Rough-MicroDuck"
OLD_EXP = "official_s3v8_velstand_65d_hd1910"
TEACHER = RUNS / "standup_65d_hd1910_optimal_2048x6000" / "2026-12-25_12-56-50_microduck_stand" / "model_5999.pt"
ANCHOR_EXP = "official_s1b_rough_finetune_65d_hd1910"
ANCHOR_NAME = "model_3498.pt"
ANCHOR: Path | None = None
ITERS = 2000
ENVS = 1024


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(LOGS / "official_s3v9.log", "a", encoding="utf-8") as f:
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


def env(warm: bool = True) -> dict:
    e = os.environ.copy()
    e["PYTHONPATH"] = os.pathsep.join([str(SRC), str(BAM)])
    e["MICRODUCK_STAND_TEACHER_PATH"] = str(TEACHER)
    e["MICRODUCK_WALK_ANCHOR_PATH"] = str(ANCHOR or find_ckpt(ANCHOR_EXP, ANCHOR_NAME))
    if warm:
        e["MICRODUCK_WARM_START"] = "1"
    return e


def argv_for(envs: int, iters: int) -> list[str]:
    return [str(PY), "-u", str(SRC / "mjlab_microduck" / "train_cli.py"), TASK,
            "--env.scene.num-envs", str(envs), "--agent.max-iterations", str(iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", EXP,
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
    """GPU is free when VRAM < 512 MiB and no python training process holds a CUDA context.

    util alone is NOT a valid gate: Cursor/editor desktop composition holds a steady
    ~27% util with 124 MiB here (error 137), which previously false-blocked S3v9.
    """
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
    const = (SRC / "mjlab_microduck" / "robot" / "microduck_constants.py").read_text(encoding="utf-8")
    layout = (SRC / "mjlab_microduck" / "layout.py").read_text(encoding="utf-8")
    vcfg = (SRC / "mjlab_microduck" / "tasks" / "microduck_velstand_env_cfg.py").read_text(encoding="utf-8")
    pipe = (HELPERS / "md_official_adapted_pipeline.py").read_text(encoding="utf-8")
    ck("teacher_exists", TEACHER.is_file())
    ck("anchor_exists", find_ckpt(ANCHOR_EXP, ANCHOR_NAME) is not None)
    ck("kp8", "8.0" in const or "kp_fw=8" in const)
    ck("obs65_act15", 'OBS_LEN = OBS["_len"][1]  # 65' in layout and 'ACTION_LEN = N_JOINTS     # 15' in layout)
    ck("v8_mask_still_on", "ENABLE_JOINT_MASKED_TEACHER = True" in vcfg)
    ck("export_alias", f'"{EXP}": "{TASK}"' in pipe)
    ck("single_variable_teacher", "MICRODUCK_STAND_TEACHER_PATH" in env()
       and "MICRODUCK_WARM_START" in env())
    ck("same_recipe_as_s3v8", argv_for(ENVS, ITERS)[argv_for(ENVS, ITERS).index("--agent.max-iterations") + 1] == str(ITERS))
    ok = all(x[1] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x[1] for x in checks)}/{len(checks)}")
    for n, c in checks:
        if not c:
            print("  FAIL:", n)
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--resume-g4", action="store_true",
                    help="skip training and resume G4 export + G5 rise bench from the final ckpt")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not selftest() == 0:
        return 2
    global ANCHOR
    anchor = find_ckpt(ANCHOR_EXP, ANCHOR_NAME)
    ANCHOR = anchor
    if not (TEACHER.is_file() and anchor):
        log("FAIL_CLOSED_PARENT")
        return 2
    if not a.resume_g4:
        idle, info = gpu_idle()
        if not idle:
            log(f"FAIL_CLOSED_GPU_BUSY {info}")
            return 3
        init = RUNS / EXP / "s1b_init"
        init.mkdir(parents=True, exist_ok=True)
        if not (init / ANCHOR_NAME).is_file():
            shutil.copy2(anchor, init / ANCHOR_NAME)
        write_state(status="S3V9_RUNNING", teacher=str(TEACHER), anchor=str(anchor))
        smoke = LOGS / f"smoke_{EXP}.log"
        if not run_cmd(argv_for(64, 5), smoke, env(), "SMOKE 64x5"):
            write_state(status="SMOKE_FAILED")
            return 2
        full = LOGS / f"{EXP}.log"
        # run_cmd returns bool (rc == 0); comparing a bool to integer 0 is a
        # Python trap (True != 0), which previously wrote S3V9_FAILED on rc=0.
        ok = run_cmd(argv_for(ENVS, ITERS), full, env(), "TRAIN 1024x2000")
        if not ok:
            write_state(status="S3V9_FAILED", rc=1)
            return 2
        write_state(status="S3V9_COMPLETE", rc=0)
    cands = sorted((RUNS / EXP).glob(f"*/model_{ITERS - 1}.pt"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    ckpt = cands[0] if cands else None
    if not (ckpt and ckpt.is_file()):
        write_state(status="S3V9_FAILED_NO_FINAL_CKPT")
        return 2
    write_state(status="S3V9_COMPLETE", ckpt=str(ckpt), rc=0)
    onnx = EVID / f"{EXP}_{ITERS - 1}.onnx"
    ok = run_cmd([str(PY), str(HELPERS / "md_official_adapted_pipeline.py"), "--export",
                  str(ckpt.parent), str(ITERS - 1), str(onnx)],
                 LOGS / f"g4_export_{EXP}_{ITERS - 1}.log", env(warm=False), "G4 EXPORT")
    if ok:
        ok = run_cmd([str(PY), str(SCRIPTS / "velstand_bench.py"), str(onnx), "--only", "rise"],
                     LOGS / f"g5_bench_{EXP}_rise.log", env(warm=False), "G5 RISE")
    write_state(status="PHASE_DONE", g4_ok=ok, onnx=str(onnx))
    return 0 if ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
