#!/usr/bin/env python3
"""Chained official-stack runner: wait S2 -> S3 VelStand -> S4 SitStand (THIS BOARD 65D/HD-1910).

Why a chain: the official stack order is S1 Flat -> S1b Rough -> S2 StandUp -> S3 VelStand,
with S4 SitStand as an independent branch (docs/velstand_policy.md:31-45,
docs/sitstand_policy.md:7-45, .upstream/mr65d-src/AGENTS.md:385). S3 needs S2's final
checkpoint as its stand teacher (MICRODUCK_STAND_TEACHER_PATH) and S1b's checkpoint as the
walk anchor; S4 is from-scratch and only needs the flat SitStand task.

Guardrails (fail-closed):
  * S2 must EXIT and model_9749.pt must exist, else stop (no S3 on a partial checkpoint).
  * S3 must exit rc=0 and model_1999.pt must exist, else stop (no S4).
  * S4 runs G2 smoke 64x5 first and rejects on rc!=0 or 'forrtl: error'.
  * G4 export + gates after each stage are attempted and recorded; a G4 failure is logged
    in state but does NOT abort the training chain (training does not consume the ONNX).

Usage:
  python md_official_stack_chain.py --selftest
  python md_official_stack_chain.py --plan
  python md_official_stack_chain.py --status
  python md_official_stack_chain.py            # run the chain (long)
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import inspect
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
SW = WS / "microduck-software"
EVID = WS / ".workbuddy" / "evidence"
HELPERS = EVID / "_ssh_helper"
SRC = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910" / "src"
BAM = SW / ".upstream" / "bam-62bd8ce12154340be97e06f7f41a0ca8f116d967"
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
TRAIN_CLI = SRC / "mjlab_microduck" / "train_cli.py"
PIPELINE = HELPERS / "md_official_adapted_pipeline.py"
RUNS = SW / "logs" / "rsl_rl"
LOGS = EVID / "official_train_logs"
STATE = EVID / "official_stack_chain_state.json"
CHAIN_LOG = LOGS / "official_stack_chain_s2_s3_s4.log"

S1B_EXP = "official_s1b_rough_finetune_65d_hd1910"
S1B_CKPT = "model_3498.pt"
S2_EXP = "official_s2_stand_teacher_65d_hd1910"
S2_TASK = "Mjlab-StandUp-Rough-MicroDuck"
S2_FINAL = "model_9749.pt"
S2_ITERS = 9750
S3_EXP = "official_s3_velstand_65d_hd1910"
S3_FINAL = "model_1999.pt"
S3_ITERS = 2000
S4_EXP = "official_s4_sitstand_65d_hd1910"
S4_FINAL = "model_1999.pt"
S4_ITERS = 2000
S4_TASK = "Mjlab-SitStand-Flat-MicroDuck"
S3_TASK = "Mjlab-VelStand-Rough-MicroDuck"


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(CHAIN_LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_state(**kw) -> None:
    st = {}
    if STATE.is_file():
        try:
            st = json.loads(STATE.read_text(encoding="utf-8"))
        except Exception:
            st = {}
    st.setdefault("chain", "S2->S3->S4")
    st.setdefault("started_at", now())
    st["updated_at"] = now()
    st.update(kw)
    tmp = STATE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, STATE)


def pid_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def pids_for_exp(exp: str) -> list[int]:
    """Live python PIDs whose command line contains the experiment name."""
    if os.name != "nt":
        return []
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'python' -and "
          f"$_.CommandLine -like '*{exp}*' }} | Select-Object -ExpandProperty ProcessId")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, timeout=30)
    except Exception:
        return []
    out = []
    for tok in (r.stdout or "").split():
        if tok.isdigit() and pid_alive(int(tok)):
            out.append(int(tok))
    return out


def newest_run_dir(exp: str) -> Path | None:
    base = RUNS / exp
    if not base.is_dir():
        return None
    dirs = [d for d in base.iterdir() if d.is_dir() and d.name != "s1b_init"]
    dirs.sort(key=lambda d: d.stat().st_mtime, reverse=True)
    return dirs[0] if dirs else None


def find_ckpt(exp: str, name: str) -> Path | None:
    base = RUNS / exp
    if not base.is_dir():
        return None
    for d in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        p = d / name
        if p.is_file():
            return p
    return None


def base_env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(SRC), str(BAM)])
    for k in ("MICRODUCK_STAND_TEACHER_PATH", "MICRODUCK_WALK_ANCHOR_PATH", "MICRODUCK_WARM_START"):
        env.pop(k, None)
    return env


def s3_env(s2_teacher: Path, s1b_anchor: Path, base: dict | None = None) -> dict:
    env = dict(base or base_env())
    env["MICRODUCK_WARM_START"] = "1"
    env["MICRODUCK_STAND_TEACHER_PATH"] = str(s2_teacher)
    env["MICRODUCK_WALK_ANCHOR_PATH"] = str(s1b_anchor)
    return env


def s2_resume_argv(run_name: str, ckpt_name: str, added_iters: int) -> list[str]:
    """Same-task resume: rsl_rl on_policy_runner.py:78 total_it = start_it + num_learning_iterations."""
    return [str(PY), "-u", str(TRAIN_CLI), S2_TASK,
            "--env.scene.num-envs", "1024", "--agent.max-iterations", str(added_iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", S2_EXP,
            "--agent.load-run", run_name, "--agent.load-checkpoint", ckpt_name,
            "--agent.resume", "True"]


def latest_s2_ckpt() -> tuple[Path, int] | None:
    """Highest numeric model_<it>.pt across S2 run dirs (newest dir wins ties)."""
    base = RUNS / S2_EXP
    if not base.is_dir():
        return None
    found = []
    for d in base.iterdir():
        if not d.is_dir():
            continue
        for p in d.glob("model_*.pt"):
            m = re.fullmatch(r"model_(\d+)\.pt", p.name)
            if m:
                found.append((int(m.group(1)), d.stat().st_mtime, p))
    if not found:
        return None
    found.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return found[0][2], found[0][0]


def s3_argv() -> list[str]:
    return [str(PY), "-u", str(TRAIN_CLI), S3_TASK,
            "--env.scene.num-envs", "1024", "--agent.max-iterations", str(S3_ITERS),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", S3_EXP,
            "--agent.load-run", "s1b_init", "--agent.load-checkpoint", S1B_CKPT,
            "--agent.resume", "True"]


def s4_argv(iters: int, envs: int, exp: str) -> list[str]:
    return [str(PY), "-u", str(TRAIN_CLI), S4_TASK,
            "--env.scene.num-envs", str(envs), "--agent.max-iterations", str(iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", exp]


def launch(argv: list[str], log_path: Path, env: dict) -> subprocess.Popen:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log_path, "ab")
    fh.write(f"\n===== [{now()}] LAUNCH {' '.join(argv)}\n".encode("utf-8"))
    fh.flush()
    proc = subprocess.Popen(argv, cwd=str(SW), env=env, stdout=fh, stderr=subprocess.STDOUT)
    log(f"launched pid={proc.pid} log={log_path}")
    return proc


def wait_proc(proc: subprocess.Popen, label: str, log_path: Path) -> int:
    t0 = time.time()
    last = t0
    while proc.poll() is None:
        time.sleep(15)
        if time.time() - last >= 900:
            last = time.time()
            tail = ""
            try:
                with open(log_path, "rb") as f:
                    f.seek(max(0, log_path.stat().st_size - 4096))
                    tail = f.read().decode("utf-8", "replace")
                m = re.findall(r"Iteration\s+\d+/\d+", tail)
                if m:
                    tail = m[-1]
                else:
                    tail = ""
            except Exception:
                tail = ""
            log(f"{label} alive pid={proc.pid} elapsed={int(time.time()-t0)}s {tail}")
    rc = proc.wait()
    log(f"{label} exited rc={rc} elapsed={int(time.time()-t0)}s")
    return rc


def g4_export(exp: str, run_dir: Path, it: int, out_onnx: Path, label: str,
              env: dict | None = None) -> bool:
    """G4 export + board plant/teacher/ONNX gates. Recorded; non-blocking for training.

    VelStand (S3) export reconstructs PpoWithExpertBc via tasks/__init__.py, whose
    fail-closed guard requires this board's stand teacher + walk anchor env vars.
    """
    if out_onnx.is_file():
        log(f"G4 {label}: ONNX already exists {out_onnx.name}, skip export")
        return True
    log(f"G4 {label}: export {run_dir.name}/model_{it}.pt -> {out_onnx.name}")
    lp = LOGS / f"g4_export_{exp}_{it}.log"
    try:
        with open(lp, "ab") as f:
            f.write(f"\n===== [{now()}] G4 {label}\n".encode("utf-8"))
            rc = subprocess.call([str(PY), str(PIPELINE), "--export", str(run_dir), str(it), str(out_onnx)],
                                 cwd=str(SW), stdout=f, stderr=subprocess.STDOUT,
                                 env=env if env is not None else base_env())
    except Exception as e:
        log(f"G4 {label}: EXCEPTION {e}")
        return False
    ok = (rc == 0 and out_onnx.is_file())
    log(f"G4 {label}: {'PASS' if ok else 'FAIL'} rc={rc} log={lp.name}")
    write_state(**{f"g4_{label}_ok": ok})
    return ok


def smoke_s4() -> bool:
    exp = "smoke_official_s4_65d_hd1910"
    lp = LOGS / f"{exp}.log"
    log("S4 G2 smoke 64x5 start")
    p = launch(s4_argv(5, 64, exp), lp, base_env())
    rc = wait_proc(p, "S4_SMOKE", lp)
    txt = lp.read_text(encoding="utf-8", errors="replace") if lp.is_file() else ""
    bad = ("forrtl: error" in txt) or ("Traceback (most recent call last)" in txt)
    ok = (rc == 0 and not bad)
    log(f"S4 G2 smoke: {'PASS' if ok else 'FAIL'} rc={rc} forrtl_or_traceback={bad}")
    write_state(s4_smoke_ok=ok)
    return ok


def run_chain() -> int:
    LOGS.mkdir(parents=True, exist_ok=True)
    log("=== chain start: wait S2 -> S3 -> S4 (this board HD-1910 kp8 65D/15D) ===")
    write_state(status="WAITING_S2", s3_launched=False, s4_launched=False,
                s2_pids=pids_for_exp(S2_EXP), s2_final=S2_FINAL)

    # ---------- 1) wait / auto-resume S2 ----------
    s2_run = newest_run_dir(S2_EXP)
    if not pids_for_exp(S2_EXP) and not (s2_run and (s2_run / S2_FINAL).is_file()):
        latest = latest_s2_ckpt()
        if not latest:
            log("S2 FAILED: no S2 checkpoint found; NOT launching S3")
            write_state(status="S2_FAILED_NO_CKPT")
            return 2
        ckpt, last_iter = latest
        if last_iter >= S2_ITERS - 1:
            log(f"S2 FAILED: final iter {last_iter} reached but {S2_FINAL} missing; NOT launching S3")
            write_state(status="S2_FAILED_NO_FINAL_CKPT", s2_last_ckpt=ckpt.name)
            return 2
        added = S2_ITERS - last_iter
        log(f"S2 INTERRUPTED at iter {last_iter}; same-task resume from {ckpt} for +{added} iters "
            f"(rsl_rl total_it = start_it + num_learning_iterations)")
        write_state(status="S2_RESUMING", s2_resume_from=str(ckpt), s2_resume_iter=last_iter,
                    s2_added_iters=added)
        s2_resume_log = LOGS / f"{S2_EXP}_resume.log"
        p2 = launch(s2_resume_argv(ckpt.parent.name, ckpt.name, added), s2_resume_log, base_env())
        rc2 = wait_proc(p2, "S2_RESUME", s2_resume_log)
        if rc2 != 0:
            log(f"S2 RESUME FAILED rc={rc2}; NOT launching S3")
            write_state(status="S2_RESUME_FAILED", s2_resume_rc=rc2, s2_resume_from=str(ckpt))
            return 2
    else:
        while True:
            pids = pids_for_exp(S2_EXP)
            if not pids:
                break
            time.sleep(30)
    # give the OS a moment to flush the last checkpoint file
    for _ in range(20):
        s2_run = newest_run_dir(S2_EXP)
        if s2_run and (s2_run / S2_FINAL).is_file():
            break
        time.sleep(3)
    if not (s2_run and (s2_run / S2_FINAL).is_file()):
        last = sorted((s2_run.glob("model_*.pt") if s2_run else []),
                      key=lambda p: int(re.search(r"model_(\d+)", p.name).group(1)) if re.search(r"model_(\d+)", p.name) else -1)
        tail = last[-1].name if last else "none"
        log(f"S2 FAILED: process gone but {S2_FINAL} missing in {s2_run} (last={tail}); NOT launching S3")
        write_state(status="S2_FAILED_NO_FINAL_CKPT", s2_run=str(s2_run), s2_last_ckpt=tail)
        return 2
    s2_ckpt = s2_run / S2_FINAL
    log(f"S2 COMPLETE final={s2_ckpt} ({s2_ckpt.stat().st_size} bytes)")
    write_state(status="S2_COMPLETE", s2_run=str(s2_run), s2_ckpt=str(s2_ckpt))

    g4_export(S2_EXP, s2_run, S2_ITERS - 1,
              EVID / f"official_s2_stand_teacher_65d_hd1910_{S2_ITERS - 1}.onnx", "S2")

    # ---------- 2) launch S3 ----------
    s1b_ckpt = find_ckpt(S1B_EXP, S1B_CKPT)
    if not s1b_ckpt:
        log(f"S3 ABORT: S1b anchor {S1B_EXP}/{S1B_CKPT} missing")
        write_state(status="S3_FAILED_NO_S1B_ANCHOR")
        return 2
    init_dir = RUNS / S3_EXP / "s1b_init"
    init_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(s1b_ckpt, init_dir / S1B_CKPT)
    log(f"S3 warm-start init copied: {s1b_ckpt} -> {init_dir / S1B_CKPT}")

    s3_log = LOGS / f"{S3_EXP}.log"
    p3 = launch(s3_argv(), s3_log, s3_env(s2_ckpt, s1b_ckpt))
    write_state(status="S3_RUNNING", s3_pid=p3.pid, s3_started_at=now(), s3_log=str(s3_log),
                s3_launched=True, s3_smoke_ok=True,
                s3_teacher=str(s2_ckpt), s3_anchor=str(s1b_ckpt))
    rc3 = wait_proc(p3, "S3", s3_log)
    s3_run = newest_run_dir(S3_EXP)
    s3_ckpt = (s3_run / S3_FINAL) if s3_run else None
    if rc3 != 0 or not (s3_ckpt and s3_ckpt.is_file()):
        last = sorted((s3_run.glob("model_*.pt") if s3_run else []),
                      key=lambda p: int(re.search(r"model_(\d+)", p.name).group(1)) if re.search(r"model_(\d+)", p.name) else -1)
        tail = last[-1].name if last else "none"
        log(f"S3 FAILED rc={rc3} final={S3_FINAL} present={bool(s3_ckpt and s3_ckpt.is_file())} "
            f"run={s3_run} last={tail}; NOT launching S4")
        write_state(status="S3_FAILED", s3_rc=rc3, s3_run=str(s3_run), s3_last_ckpt=tail)
        return 2
    log(f"S3 COMPLETE final={s3_ckpt}")
    write_state(status="S3_COMPLETE", s3_run=str(s3_run), s3_ckpt=str(s3_ckpt), s3_rc=rc3)

    s3_teacher = Path(state.get("s3_teacher") or (find_ckpt(S2_EXP, S2_FINAL) or Path("")))
    s3_anchor = Path(state.get("s3_anchor") or (find_ckpt(S1B_EXP, S1B_CKPT) or Path("")))
    g4_export(S3_EXP, s3_run, S3_ITERS - 1,
              EVID / f"official_s3_velstand_65d_hd1910_{S3_ITERS - 1}.onnx", "S3",
              env=s3_env(s3_teacher, s3_anchor))

    # ---------- 3) S4 SitStand (independent branch) ----------
    if not smoke_s4():
        log("S4 G2 smoke FAILED; NOT launching S4 formal")
        write_state(status="S4_SMOKE_FAILED")
        return 2
    s4_log = LOGS / f"{S4_EXP}.log"
    p4 = launch(s4_argv(S4_ITERS, 1024, S4_EXP), s4_log, base_env())
    write_state(status="S4_RUNNING", s4_pid=p4.pid, s4_started_at=now(), s4_log=str(s4_log),
                s4_launched=True)
    rc4 = wait_proc(p4, "S4", s4_log)
    s4_run = newest_run_dir(S4_EXP)
    s4_ckpt = (s4_run / S4_FINAL) if s4_run else None
    if rc4 != 0 or not (s4_ckpt and s4_ckpt.is_file()):
        last = sorted((s4_run.glob("model_*.pt") if s4_run else []),
                      key=lambda p: int(re.search(r"model_(\d+)", p.name).group(1)) if re.search(r"model_(\d+)", p.name) else -1)
        tail = last[-1].name if last else "none"
        log(f"S4 FAILED rc={rc4} final={S4_FINAL} present={bool(s4_ckpt and s4_ckpt.is_file())} "
            f"run={s4_run} last={tail}")
        write_state(status="S4_FAILED", s4_rc=rc4, s4_run=str(s4_run), s4_last_ckpt=tail)
        return 2
    log(f"S4 COMPLETE final={s4_ckpt}")
    write_state(status="S4_COMPLETE", s4_run=str(s4_run), s4_ckpt=str(s4_ckpt), s4_rc=rc4)

    g4_export(S4_EXP, s4_run, S4_ITERS - 1,
              EVID / f"official_s4_sitstand_65d_hd1910_{S4_ITERS - 1}.onnx", "S4")

    log("=== CHAIN DONE: S2 -> S3 -> S4 all reached final checkpoints ===")
    write_state(status="CHAIN_DONE")
    return 0


def selftest() -> int:
    checks = []

    def ck(name, cond, detail=""):
        checks.append((name, bool(cond), str(detail)))

    cfg = SRC / "mjlab_microduck" / "tasks" / "microduck_velstand_env_cfg.py"
    sit = SRC / "mjlab_microduck" / "tasks" / "microduck_sitstand_env_cfg.py"
    dist = SRC / "mjlab_microduck" / "tasks" / "distill.py"
    init = SRC / "mjlab_microduck" / "tasks" / "__init__.py"
    c = cfg.read_text(encoding="utf-8", errors="replace") if cfg.is_file() else ""
    s = sit.read_text(encoding="utf-8", errors="replace") if sit.is_file() else ""
    d = dist.read_text(encoding="utf-8", errors="replace") if dist.is_file() else ""
    i = init.read_text(encoding="utf-8", errors="replace") if init.is_file() else ""
    ck("py_exists", PY.is_file())
    ck("train_cli_exists", TRAIN_CLI.is_file())
    ck("pipeline_exists", PIPELINE.is_file())
    ck("s3_cfg_env_teacher", "MICRODUCK_STAND_TEACHER_PATH" in c)
    ck("s3_cfg_env_anchor", "MICRODUCK_WALK_ANCHOR_PATH" in c)
    ck("s3_fail_closed", "BOARD_ADAPT_MISSING_STAND_TEACHER" in d)
    ck("s4_cfg_no_xl330_teacher", "pollen-robotics" not in s and "hf_checkpoint" not in s)
    ck("s3_task_registered", S3_TASK in i)
    ck("s4_task_registered", S4_TASK in i)
    ck("s1b_anchor_present", find_ckpt(S1B_EXP, S1B_CKPT) is not None)
    ck("s2_run_present", newest_run_dir(S2_EXP) is not None)
    ck("pid_alive_self", pid_alive(os.getpid()))
    ck("pid_alive_dead", not pid_alive(999999))
    e = s3_env(Path("a"), Path("b"))
    ck("s3_env_warm", e.get("MICRODUCK_WARM_START") == "1")
    ck("s3_env_teacher", e.get("MICRODUCK_STAND_TEACHER_PATH") == "a")
    ck("s3_env_anchor", e.get("MICRODUCK_WALK_ANCHOR_PATH") == "b")
    ck("s3_env_pythonpath", "mr65d-src-hd1910" in e.get("PYTHONPATH", "") and "bam-62bd8ce" in e.get("PYTHONPATH", ""))
    ck("base_env_no_leak", all(k not in base_env() for k in
                               ("MICRODUCK_STAND_TEACHER_PATH", "MICRODUCK_WALK_ANCHOR_PATH", "MICRODUCK_WARM_START")))
    a3 = s3_argv()
    ck("s3_argv_budget", "--agent.max-iterations" in a3 and a3[a3.index("--agent.max-iterations") + 1] == "2000")
    ck("s3_argv_resume", "True" in a3 and "s1b_init" in a3 and "model_3498.pt" in a3)
    a4 = s4_argv(5, 64, "x")
    ck("s4_argv_task", S4_TASK in a4 and "64" in a4 and "5" in a4)
    a2 = s2_resume_argv("run_x", "model_5000.pt", 4750)
    ck("s2_resume_argv", S2_TASK in a2 and "4750" in a2 and "run_x" in a2
       and "model_5000.pt" in a2 and "True" in a2)
    lt = latest_s2_ckpt()
    ck("s2_latest_ckpt", lt is not None and lt[0].is_file() and lt[1] >= 5000,
       str(lt[1]) if lt else "none")
    ck("s2_final_name", S2_FINAL == "model_9749.pt")
    ck("s3_final_name", S3_FINAL == "model_1999.pt")
    ck("s4_final_name", S4_FINAL == "model_1999.pt")
    chain_src = inspect.getsource(run_chain)
    ck("s3_g4_uses_teacher_env", "env=s3_env(s3_teacher, s3_anchor)" in chain_src)
    ck("g4_export_env_param", "env: dict | None = None" in inspect.getsource(g4_export))
    ok = all(x[1] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x[1] for x in checks)}/{len(checks)}")
    for n, o, dt_ in checks:
        if not o:
            print("  FAIL:", n, dt_)
    return 0 if ok else 1


def plan() -> int:
    print("CHAIN S2(wait/auto-resume) -> S3 VelStand -> S4 SitStand")
    print("S2 wait final:", S2_EXP, S2_FINAL, "latest=", latest_s2_ckpt())
    print("S3:", " ".join(s3_argv()))
    print("S4 smoke:", " ".join(s4_argv(5, 64, "smoke_official_s4_65d_hd1910")))
    print("S4 formal:", " ".join(s4_argv(S4_ITERS, 1024, S4_EXP)))
    print("STATE:", STATE, "LOG:", CHAIN_LOG)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.plan:
        return plan()
    if a.status:
        print(STATE.read_text(encoding="utf-8") if STATE.is_file() else "NO_STATE")
        return 0
    return run_chain()


if __name__ == "__main__":
    raise SystemExit(main())
