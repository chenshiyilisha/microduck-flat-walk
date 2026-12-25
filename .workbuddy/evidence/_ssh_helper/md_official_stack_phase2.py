#!/usr/bin/env python3
"""Phase-2 chain on THIS BOARD (HD-1910 kp8 / 65D-15D):
  A) S3v8 VelStand masked-teacher retrain from S1b warm start (single variable vs S3v7)
     -> G4 export -> G5 rise battery
  B) S4b SitStand same-recipe continuation from model_1999.pt (+4000 iters)
     -> G4 export -> G5 sitstand bench

Evidence that motivated this:
  * G5 velstand_bench on S3v7 model_1999: rise rec=0% in all 6 families, push fell=100%/rec=0%,
    wandering reward -14.53 (upright 0.017, recovery_success 0.0027, self_collisions -0.7754).
  * md_standup_rise_probe.py on S2 teacher in its OWN StandUp-Rough env: rise rec=0% in all 6
    families (peak |w| 8-9 rad/s) = official stand-teacher attractor (velstand_policy.md:234-248).
  * G5 sitstand_bench on S4 model_1999: sit 96% seated / 0% refusal, but rise 0% standing
    (official base recipe is 4096x10000 iters; ours was 1024x2000).

Guardrails: fail-closed on missing parent checkpoints; no board writes; every stage RC checked;
G4/G5 recorded in state and never silently treated as PASS.
"""
from __future__ import annotations

import argparse
import datetime as dt
import inspect
import json
import os
import re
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
STATE = EVID / "official_stack_phase2_state.json"

S3V8_EXP = "official_s3v8_velstand_65d_hd1910"
S3V8_TASK = "Mjlab-VelStand-Rough-MicroDuck"
S3V7_EXP = "official_s3_velstand_65d_hd1910"
S4_EXP = "official_s4_sitstand_65d_hd1910"
S4_TASK = "Mjlab-SitStand-Flat-MicroDuck"
S1B_EXP = "official_s1b_rough_finetune_65d_hd1910"
S2_EXP = "official_s2_stand_teacher_65d_hd1910"


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(LOGS / "official_stack_phase2.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_state(**kw) -> None:
    d = json.loads(STATE.read_text(encoding="utf-8")) if STATE.is_file() else {}
    d.update(kw)
    d["updated_at"] = now()
    STATE.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def base_env() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(SRC_ADAPT), str(BAM)])
    for k in ("MICRODUCK_STAND_TEACHER_PATH", "MICRODUCK_WALK_ANCHOR_PATH", "MICRODUCK_WARM_START"):
        env.pop(k, None)
    return env


def s3_env(teacher: Path, anchor: Path, warm: bool = True) -> dict:
    env = base_env()
    env["MICRODUCK_STAND_TEACHER_PATH"] = str(teacher)
    env["MICRODUCK_WALK_ANCHOR_PATH"] = str(anchor)
    if warm:
        env["MICRODUCK_WARM_START"] = "1"
    return env


def find_ckpt(exp: str, name: str) -> Path | None:
    base = RUNS / exp
    if not base.is_dir():
        return None
    for d in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        p = d / name
        if p.is_file():
            return p
    return None


def newest_run_dir(exp: str) -> Path | None:
    base = RUNS / exp
    if not base.is_dir():
        return None
    ds = [d for d in base.iterdir() if d.is_dir() and list(d.glob("model_*.pt"))]
    return max(ds, key=lambda p: p.stat().st_mtime) if ds else None


def ckpt_it(p: Path) -> int:
    m = re.search(r"model_(\d+)", p.name)
    return int(m.group(1)) if m else -1


def final_ckpt(run_dir: Path | None) -> Path | None:
    """rsl_rl/on_policy_runner.py:133 末轮另存 model_{current_learning_iteration}.pt（0-based）。
    续训 start_it+added_iters 的最后一次迭代号为 start_it+added_iters-1，不能硬编码 start+added。"""
    if not run_dir or not run_dir.is_dir():
        return None
    cks = [p for p in run_dir.glob("model_*.pt") if ckpt_it(p) >= 0]
    return max(cks, key=ckpt_it) if cks else None


def launch(argv: list[str], log_path: Path, env: dict) -> subprocess.Popen:
    log(f"launched cmd={' '.join(argv[:8])}... log={log_path.name}")
    with open(log_path, "wb") as f:
        return subprocess.Popen(argv, cwd=str(SW), env=env, stdout=f, stderr=subprocess.STDOUT)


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


def s3v8_argv() -> list[str]:
    return [str(PY), "-u", str(TRAIN_CLI), S3V8_TASK,
            "--env.scene.num-envs", "1024", "--agent.max-iterations", "2000",
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", S3V8_EXP,
            "--agent.load-run", "s1b_init", "--agent.load-checkpoint", "model_3498.pt",
            "--agent.resume", "True"]


def s4b_argv(run_name: str, added_iters: int) -> list[str]:
    return [str(PY), "-u", str(TRAIN_CLI), S4_TASK,
            "--env.scene.num-envs", "1024", "--agent.max-iterations", str(added_iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", S4_EXP,
            "--agent.load-run", run_name, "--agent.load-checkpoint", "model_1999.pt",
            "--agent.resume", "True"]


def g4_export(exp: str, run_dir: Path, it: int, out_onnx: Path, env: dict, label: str) -> bool:
    log(f"G4 {label}: export {run_dir.name}/model_{it}.pt -> {out_onnx.name}")
    ok = run_cmd([str(PY), str(PIPELINE), "--export", str(run_dir), str(it), str(out_onnx)],
                 LOGS / f"g4_export_{exp}_{it}.log", env, f"G4 {label}")
    ok = ok and out_onnx.is_file()
    log(f"G4 {label}: {'PASS' if ok else 'FAIL'}")
    write_state(**{f"g4_{label}_ok": ok})
    return ok


def g5(label: str, argv: list[str], log_name: str, env: dict) -> bool:
    ok = run_cmd(argv, LOGS / log_name, env, f"G5 {label}")
    write_state(**{f"g5_{label}_ok": ok})
    return ok


def selftest() -> int:
    checks = []
    def ck(name, cond, detail=""):
        checks.append((name, bool(cond), str(detail)))
    cfg = SRC_ADAPT / "mjlab_microduck" / "tasks" / "microduck_velstand_env_cfg.py"
    c = cfg.read_text(encoding="utf-8", errors="replace") if cfg.is_file() else ""
    ck("py_exists", PY.is_file())
    ck("train_cli_exists", TRAIN_CLI.is_file())
    ck("v8_mask_enabled", "ENABLE_JOINT_MASKED_TEACHER = True" in c)
    ck("v8_mask_cols_adapted", "TEACHER_MASK_COLS = tuple(range(*_layout.JOINT_BLOCKS))" in c)
    ck("v8_wide_spawns_off", "ENABLE_WIDE_SPAWNS = False" in c)
    a3 = s3v8_argv()
    ck("s3v8_budget", a3[a3.index("--agent.max-iterations") + 1] == "2000" and "s1b_init" in a3)
    ck("s3v8_no_warm_in_argv", "MICRODUCK_WARM_START" not in " ".join(a3))
    ck("s4b_resume_budget", "4000" in s4b_argv("run_x", 4000))
    ck("s4b_resume_run", "run_x" in s4b_argv("run_x", 4000))
    e = s3_env(Path("a"), Path("b"), warm=True)
    ck("s3_env_teacher", e["MICRODUCK_STAND_TEACHER_PATH"] == "a")
    ck("s3_env_anchor", e["MICRODUCK_WALK_ANCHOR_PATH"] == "b")
    ck("s3_env_warm", e["MICRODUCK_WARM_START"] == "1")
    b = base_env()
    ck("base_env_clean", all(k not in b for k in ("MICRODUCK_WARM_START", "MICRODUCK_STAND_TEACHER_PATH", "MICRODUCK_WALK_ANCHOR_PATH")))
    src_finish = inspect.getsource(finish_chain)
    src_chain = inspect.getsource(run_chain)
    ck("s3v8_g4_uses_s3_env", 'g4_export(S3V8_EXP, s3_run, s3_it, s3_onnx, e3_no_warm, "S3V8")' in src_finish)
    ck("s4b_g4_uses_base_env", 'g4_export(S4_EXP, s4_run, s4_it, s4_onnx, base_env(), "S4B")' in src_finish)
    ck("s4b_final_ckpt_dynamic", "final_ckpt(" in src_finish and "5999" not in src_chain + src_finish)
    ck("finish_chain_defined", "return finish_chain()" in src_chain)
    ck("s2_teacher_present", find_ckpt(S2_EXP, "model_9749.pt") is not None)
    ck("s1b_anchor_present", find_ckpt(S1B_EXP, "model_3498.pt") is not None)
    ck("s4_parent_present", find_ckpt(S4_EXP, "model_1999.pt") is not None)
    ok = all(x[1] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x[1] for x in checks)}/{len(checks)}")
    for n, o, d in checks:
        if not o:
            print("  FAIL:", n, d)
    return 0 if ok else 1


def run_chain() -> int:
    teacher = find_ckpt(S2_EXP, "model_9749.pt")
    anchor = find_ckpt(S1B_EXP, "model_3498.pt")
    if not (teacher and anchor):
        log("FAIL_CLOSED: missing S2 stand teacher or S1b walk anchor")
        write_state(status="FAIL_CLOSED_PARENT")
        return 2
    e3 = s3_env(teacher, anchor, warm=True)
    e3_no_warm = s3_env(teacher, anchor, warm=False)

    # ---------- A) S3v8 masked teacher from S1b warm start ----------
    init = RUNS / S3V8_EXP / "s1b_init"
    init.mkdir(parents=True, exist_ok=True)
    init_ckpt = init / "model_3498.pt"
    if not init_ckpt.is_file():
        import shutil
        shutil.copy2(anchor, init_ckpt)
    s3_log = LOGS / f"{S3V8_EXP}.log"
    p3 = launch(s3v8_argv(), s3_log, e3)
    write_state(status="S3V8_RUNNING", s3v8_pid=p3.pid, s2_teacher=str(teacher), s1b_anchor=str(anchor))
    rc3 = wait_proc(p3, "S3V8", s3_log)
    s3_run = newest_run_dir(S3V8_EXP)
    s3_ckpt = (s3_run / "model_1999.pt") if s3_run else None
    if rc3 != 0 or not (s3_ckpt and s3_ckpt.is_file()):
        log(f"S3V8 FAILED rc={rc3} final={s3_ckpt}; NOT launching S4b")
        write_state(status="S3V8_FAILED", s3v8_rc=rc3)
        return 2
    log(f"S3V8 COMPLETE {s3_ckpt}")
    write_state(status="S3V8_COMPLETE", s3v8_run=str(s3_run), s3v8_ckpt=str(s3_ckpt), s3v8_rc=rc3)
    s3_onnx = EVID / f"{S3V8_EXP}_1999.onnx"
    if g4_export(S3V8_EXP, s3_run, 1999, s3_onnx, e3_no_warm, "S3V8"):
        g5("S3V8_rise", [str(PY), str(SCRIPTS_ADAPT / "velstand_bench.py"), str(s3_onnx),
                         "--only", "rise"], LOGS / "g5_bench_s3v8_rise.log", e3_no_warm)

    # ---------- B) S4b same-recipe continuation (+4000 iters) ----------
    s4_parent = find_ckpt(S4_EXP, "model_1999.pt")
    if not s4_parent:
        log("FAIL_CLOSED: missing S4 model_1999.pt")
        write_state(status="FAIL_CLOSED_S4_PARENT")
        return 2
    s4_log = LOGS / "official_s4b_sitstand_65d_hd1910.log"
    p4 = launch(s4b_argv(s4_parent.parent.name, 4000), s4_log, base_env())
    write_state(status="S4B_RUNNING", s4b_pid=p4.pid, s4b_parent=str(s4_parent))
    rc4 = wait_proc(p4, "S4B", s4_log)
    s4_run = newest_run_dir(S4_EXP)
    s4_ckpt = final_ckpt(s4_run)
    if rc4 != 0 or not (s4_ckpt and s4_ckpt.is_file()):
        log(f"S4B FAILED rc={rc4} final={s4_ckpt}")
        write_state(status="S4B_FAILED", s4b_rc=rc4, s4b_last_ckpt=str(s4_ckpt) if s4_ckpt else "none")
        return 2
    s4_it = ckpt_it(s4_ckpt)
    log(f"S4B COMPLETE {s4_ckpt} (final iteration={s4_it})")
    write_state(status="S4B_COMPLETE", s4b_run=str(s4_run), s4b_ckpt=str(s4_ckpt), s4b_rc=rc4)
    return finish_chain()


def finish_chain() -> int:
    """对已完成的 S3V8/S4B 终版 ckpt 补跑 G4 导出 + G5 bench，不重训。"""
    teacher = find_ckpt(S2_EXP, "model_9749.pt")
    anchor = find_ckpt(S1B_EXP, "model_3498.pt")
    if not (teacher and anchor):
        log("FAIL_CLOSED: missing S2 stand teacher or S1b walk anchor")
        return 2
    e3_no_warm = s3_env(teacher, anchor, warm=False)

    s3_run = newest_run_dir(S3V8_EXP)
    s3_ckpt = final_ckpt(s3_run)
    if not (s3_run and s3_ckpt and s3_ckpt.is_file()):
        log("FAIL_CLOSED: missing S3V8 final ckpt")
        return 2
    s3_it = ckpt_it(s3_ckpt)
    s3_onnx = EVID / f"{S3V8_EXP}_{s3_it}.onnx"
    if not g4_export(S3V8_EXP, s3_run, s3_it, s3_onnx, e3_no_warm, "S3V8"):
        log("S3V8 G4 FAILED; stop")
        return 2
    g5("S3V8_rise", [str(PY), str(SCRIPTS_ADAPT / "velstand_bench.py"), str(s3_onnx),
                     "--only", "rise"], LOGS / "g5_bench_s3v8_rise.log", e3_no_warm)

    s4_run = newest_run_dir(S4_EXP)
    s4_ckpt = final_ckpt(s4_run)
    if not (s4_run and s4_ckpt and s4_ckpt.is_file()):
        log("FAIL_CLOSED: missing S4B final ckpt")
        return 2
    s4_it = ckpt_it(s4_ckpt)
    s4_onnx = EVID / f"{S4_EXP}_{s4_it}.onnx"
    if g4_export(S4_EXP, s4_run, s4_it, s4_onnx, base_env(), "S4B"):
        g5("S4B_sitstand", [str(PY), str(SCRIPTS_ADAPT / "sitstand_bench.py"), str(s4_onnx)],
           LOGS / "g5_bench_s4b_sitstand.log", base_env())
    log("=== PHASE2 DONE ===")
    write_state(status="PHASE2_DONE", s4b_ckpt=str(s4_ckpt), s3v8_ckpt=str(s3_ckpt))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--finish", action="store_true", help="补跑已完成终版 ckpt 的 G4/G5，不重训")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.status:
        print(STATE.read_text(encoding="utf-8") if STATE.is_file() else "NO_STATE")
        return 0
    if a.finish:
        return finish_chain()
    return run_chain()


if __name__ == "__main__":
    raise SystemExit(main())
