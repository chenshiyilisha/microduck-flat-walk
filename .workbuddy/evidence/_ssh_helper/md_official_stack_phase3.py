#!/usr/bin/env python3
"""Phase-3 single-variable S4c on THIS BOARD (HD-1910 kp8 / 65D-15D):

Raise sitstand `rise_bootstrap` weight 0.75 -> 4.0 (via env var only; default unchanged),
retrain FROM SCRATCH 1024 envs x 2000 iters (project rule: reward change -> fresh train),
then G4 export + G5 sitstand bench, compared against S4B (rise 0%).

Evidence chain:
  * S4 (1999) & S4B (5998) sit 96% seated / rise 0% standing; rise_bootstrap <= 0.008
    for the entire S4/S4B training curve (never discovered upward motion under STAND).
  * S2 stand teacher masked-joint probe (official v8 recipe) still 0% on all 6 rise
    families => S3/VelStand is blocked by the stand teacher, not S4c's scope.
  * microduck_sitstand_env_cfg.py:342-354 rise_bootstrap is the official anti-"stay seated"
    upward-vz gradient; 0.75 x 0.08 m/s = 0.06/step max on kp8 weak actuators.

Guardrails: fail-closed on missing parent env/ckpt; no board writes; every stage RC checked;
G4/G5 recorded in state and never silently treated as PASS.
"""
from __future__ import annotations

import argparse
import datetime as dt
import inspect
import json
import os
import subprocess
import sys
import time
from pathlib import Path

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
SW = WS / "microduck-software"
EVID = WS / ".workbuddy" / "evidence"
HELPERS = EVID / "_ssh_helper"
SRC_ADAPT = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910" / "src"
SCRIPTS_ADAPT = SRC_ADAPT.parent / "scripts"
BAM = EVID / "b-65d-hd1910-rough-20261223" / "bam-62bd8ce" / "src"
TRAIN_CLI = SRC_ADAPT / "mjlab_microduck" / "train_cli.py"
PIPELINE = HELPERS / "md_official_adapted_pipeline.py"
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
RUNS = SW / "logs" / "rsl_rl"
LOGS = EVID / "official_train_logs"
STATE = EVID / "official_stack_phase3_state.json"

S4C_EXP = "official_s4c_rise_bootstrap_65d_hd1910"
S4_TASK = "Mjlab-SitStand-Flat-MicroDuck"
BOOTSTRAP_WEIGHT = "4.0"
UPRIGHT_WEIGHT = "1.5"
COMPOSITE_UPRIGHT_STD = "0.40"
EXP = S4C_EXP
TAG = "S4C"
STATE = EVID / "official_stack_phase3_state.json"


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(LOGS / "official_stack_phase3.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_state(**kw) -> None:
    d = json.loads(STATE.read_text(encoding="utf-8")) if STATE.is_file() else {}
    d.update(kw)
    d["updated_at"] = now()
    STATE.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def base_env(weight: str | None = None) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(SRC_ADAPT), str(BAM)])
    env["MICRODUCK_SITSTAND_RISE_BOOTSTRAP_WEIGHT"] = weight or BOOTSTRAP_WEIGHT
    env["MICRODUCK_SITSTAND_UPRIGHT_WHILE_TALL_WEIGHT"] = UPRIGHT_WEIGHT
    env["MICRODUCK_SITSTAND_COMPOSITE_UPRIGHT_STD"] = COMPOSITE_UPRIGHT_STD
    return env


def s4c_argv(iters: int, envs: int) -> list[str]:
    return [str(PY), "-u", str(TRAIN_CLI), S4_TASK,
            "--env.scene.num-envs", str(envs), "--agent.max-iterations", str(iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", EXP]


def ckpt_it(p: Path) -> int:
    import re
    m = re.search(r"model_(\d+)", p.name)
    return int(m.group(1)) if m else -1


def final_ckpt(run_dir: Path | None) -> Path | None:
    if not run_dir or not run_dir.is_dir():
        return None
    cks = [p for p in run_dir.glob("model_*.pt") if ckpt_it(p) >= 0]
    return max(cks, key=ckpt_it) if cks else None


def newest_run_dir(exp: str) -> Path | None:
    base = RUNS / exp
    if not base.is_dir():
        return None
    ds = [d for d in base.iterdir() if d.is_dir() and list(d.glob("model_*.pt"))]
    return max(ds, key=lambda p: p.stat().st_mtime) if ds else None


def run_cmd(argv: list[str], log_path: Path, env: dict, label: str) -> bool:
    log(f"{label} start")
    with open(log_path, "ab") as f:
        f.write(f"\n===== [{now()}] {label}\n".encode("utf-8"))
        rc = subprocess.call(argv, cwd=str(SW), env=env, stdout=f, stderr=subprocess.STDOUT)
    log(f"{label} rc={rc} log={log_path.name}")
    return rc == 0


def wait_proc(proc: subprocess.Popen, label: str, log_path: Path) -> int:
    t0 = time.time()
    while proc.poll() is None:
        time.sleep(60)
        tail = ""
        if log_path.is_file():
            with open(log_path, "rb") as f:
                f.seek(max(0, f.tell() - 400))
                tail = f.read().decode("utf-8", errors="replace").replace("\n", " ")[-160:]
        log(f"{label} alive elapsed={int(time.time() - t0)}s {tail}")
    rc = proc.wait()
    log(f"{label} exited rc={rc} elapsed={int(time.time() - t0)}s")
    return rc


def selftest() -> int:
    checks = []
    def ck(name, cond, detail=""):
        checks.append((name, bool(cond), str(detail)))
    cfg = SRC_ADAPT / "mjlab_microduck" / "tasks" / "microduck_sitstand_env_cfg.py"
    c = cfg.read_text(encoding="utf-8", errors="replace") if cfg.is_file() else ""
    ck("py_exists", PY.is_file())
    ck("train_cli_exists", TRAIN_CLI.is_file())
    ck("env_var_default", 'float(_os.environ.get("MICRODUCK_SITSTAND_RISE_BOOTSTRAP_WEIGHT", "0.75"))' in c)
    ck("upright_env_default", 'float(_os.environ.get("MICRODUCK_SITSTAND_UPRIGHT_WHILE_TALL_WEIGHT", "1.5"))' in c)
    ck("composite_std_default", 'float(_os.environ.get("MICRODUCK_SITSTAND_COMPOSITE_UPRIGHT_STD", "0.40"))' in c)
    ck("composite_std_used", '"upright_std":   _composite_upright_std' in c)
    ck("weight_used", "weight=_rise_bootstrap_w" in c and "weight=_upright_tall_w" in c)
    ck("fresh_train_no_resume", "--agent.resume" not in " ".join(s4c_argv(2000, 1024)))
    ck("budget_2000", "2000" in s4c_argv(2000, 1024))
    ck("env_weight_4", base_env()["MICRODUCK_SITSTAND_RISE_BOOTSTRAP_WEIGHT"] == "4.0")
    ck("env_upright_default", base_env()["MICRODUCK_SITSTAND_UPRIGHT_WHILE_TALL_WEIGHT"] == "1.5")
    ck("env_composite_std_default", base_env()["MICRODUCK_SITSTAND_COMPOSITE_UPRIGHT_STD"] == "0.40")
    pipe = (HELPERS / "md_official_adapted_pipeline.py").read_text(encoding="utf-8", errors="replace")
    ck("pipeline_alias", S4C_EXP in pipe and S4_TASK in pipe)
    src = inspect.getsource(run_chain)
    ck("chain_g4_uses_base_env", "g4_export(s4_run, s4_it, s4_onnx)" in src and "env = base_env()" in src)
    ck("chain_uses_final_ckpt", "final_ckpt(" in src and "1999" not in src)
    ok = all(x[1] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x[1] for x in checks)}/{len(checks)}")
    for n, o, d in checks:
        if not o:
            print("  FAIL:", n, d)
    return 0 if ok else 1


def g4_export(run_dir: Path, it: int, out_onnx: Path) -> bool:
    log(f"G4 {TAG}: export {run_dir.name}/model_{it}.pt -> {out_onnx.name}")
    env = base_env()
    ok = run_cmd([str(PY), str(PIPELINE), "--export", str(run_dir), str(it), str(out_onnx)],
                 LOGS / f"g4_export_{EXP}_{it}.log", env, f"G4 {TAG}")
    ok = ok and out_onnx.is_file()
    write_state(**{f"g4_{TAG}_ok": ok})
    log(f"G4 {TAG}: {'PASS' if ok else 'FAIL'}")
    return ok


def run_chain() -> int:
    env = base_env()
    smoke_log = LOGS / f"smoke_{EXP}.log"
    if not run_cmd(s4c_argv(5, 64), smoke_log, env, f"SMOKE {TAG} 64x5"):
        log(f"FAIL_CLOSED: {TAG} smoke failed; not launching full run")
        write_state(status="SMOKE_FAILED")
        return 2
    s4c_log = LOGS / f"{EXP}.log"
    with open(s4c_log, "wb") as f:
        proc = subprocess.Popen(s4c_argv(2000, 1024), cwd=str(SW), env=env,
                                stdout=f, stderr=subprocess.STDOUT)
    write_state(status=f"{TAG}_RUNNING", pid=proc.pid, smoke_log=str(smoke_log),
                rise_bootstrap_weight=BOOTSTRAP_WEIGHT, upright_while_tall_weight=UPRIGHT_WEIGHT,
                composite_upright_std=COMPOSITE_UPRIGHT_STD)
    rc = wait_proc(proc, TAG, s4c_log)
    s4_run = newest_run_dir(EXP)
    s4_ckpt = final_ckpt(s4_run)
    if rc != 0 or not (s4_ckpt and s4_ckpt.is_file()):
        log(f"{TAG} FAILED rc={rc} final={s4_ckpt}")
        write_state(status=f"{TAG}_FAILED", rc=rc, final_ckpt=str(s4_ckpt) if s4_ckpt else "none")
        return 2
    s4_it = ckpt_it(s4_ckpt)
    log(f"{TAG} COMPLETE {s4_ckpt} (final iteration={s4_it})")
    write_state(status=f"{TAG}_COMPLETE", run_dir=str(s4_run), ckpt=str(s4_ckpt), rc=rc)
    s4_onnx = EVID / f"{EXP}_{s4_it}.onnx"
    if g4_export(s4_run, s4_it, s4_onnx):
        ok = run_cmd([str(PY), str(SCRIPTS_ADAPT / "sitstand_bench.py"), str(s4_onnx)],
                     LOGS / f"g5_bench_{TAG.lower()}_sitstand.log", env, f"G5 {TAG}_sitstand")
        write_state(**{f"g5_{TAG}_sitstand_ok": ok})
    log("=== PHASE3 DONE ===")
    write_state(status="PHASE3_DONE")
    return 0


def main() -> int:
    global EXP, TAG, BOOTSTRAP_WEIGHT, UPRIGHT_WEIGHT, COMPOSITE_UPRIGHT_STD, STATE
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--exp", default=S4C_EXP)
    ap.add_argument("--tag", default="S4C")
    ap.add_argument("--rise-bootstrap", default="4.0")
    ap.add_argument("--upright-weight", default="1.5")
    ap.add_argument("--composite-upright-std", default="0.40")
    ap.add_argument("--state", default="official_stack_phase3_state.json")
    a = ap.parse_args()
    EXP, TAG = a.exp, a.tag
    BOOTSTRAP_WEIGHT, UPRIGHT_WEIGHT = a.rise_bootstrap, a.upright_weight
    COMPOSITE_UPRIGHT_STD = a.composite_upright_std
    STATE = EVID / a.state
    if a.selftest:
        return selftest()
    if a.status:
        print(STATE.read_text(encoding="utf-8") if STATE.is_file() else "NO_STATE")
        return 0
    return run_chain()


if __name__ == "__main__":
    raise SystemExit(main())
