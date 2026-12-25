#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S4f: single-variable training + same-instrument G5 verdict for posture_stillness tilt gate.

Baseline (S4e, official_s4e_composite_upright_65d_hd1910_1999.onnx):
  same 1024x2000 / seed 42 / rise_bootstrap=4.0 / upright_while_tall=1.5 /
  composite_upright_std=0.25, MICRODUCK_S4F_STILLNESS_TILT absent (default 25.0:60.0).
S4f changes ONLY MICRODUCK_S4F_STILLNESS_TILT=15.0:35.0, which removes ~85% of the
stillness reward at the 31.29 deg static forward-lean peak while leaving the 5 deg
seated posture at 1.0000 (see md_s4f_stillness_gate.py 13/13).

Pre-registered fail-closed verdict (256-env sitstand_bench.py, same instrument):
  - sit fell <= 9% and head_sit still seated >= 95% (guard against sacrificing sit)
  - tip recovered >= 80% (guard against sacrificing balance recovery)
  - rise max tilt p50 < 32.2 deg and head_stand max tilt p50 < 32.2 deg (lean reduced)
  - rise fell == 0% and head_stand fell <= 1%
All are simulation-side; zero board writes; autonomous=false / NOT_SHIPPABLE.
"""
from __future__ import annotations

import argparse
import datetime as dt
import inspect
import json
import os
import re
import subprocess
from pathlib import Path

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
SW = WS / "microduck-software"
EVID = WS / ".workbuddy" / "evidence"
HELPERS = EVID / "_ssh_helper"
ADAPT = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910"
SRC = ADAPT / "src"
SCRIPTS = ADAPT / "scripts"
BAM = EVID / "b-65d-hd1910-rough-20261223" / "bam-62bd8ce" / "src"
PIPELINE = HELPERS / "md_official_adapted_pipeline.py"
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
RUNS = SW / "logs" / "rsl_rl"
LOGS = EVID / "official_train_logs"
STATE = EVID / "official_s4f_stillness_train_state.json"
VERDICT = EVID / "s4f_verdict.json"
BASE_LOG = LOGS / "g5_bench_s4e_sitstand.log"

EXP = "official_s4f_stillness_15_35_65d_hd1910"
BASE_EXP = "official_s4e_composite_upright_65d_hd1910"
TASK = "Mjlab-SitStand-Flat-MicroDuck"
SWITCH = "MICRODUCK_S4F_STILLNESS_TILT"
CANDIDATE = "15.0:35.0"
ITERS = 2000
ENVS = 1024
BASELINE = {"sit_fell": 9.0, "head_sit_still_seated": 99.0, "tip_recovered": 87.0,
            "rise_max_tilt_p50": 32.2, "head_stand_max_tilt_p50": 32.2,
            "rise_fell": 0.0, "head_stand_fell": 1.0, "rise_standing_at_end": 0.0}


def now() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def log(msg: str) -> None:
    line = f"[{now()}] {msg}"
    print(line, flush=True)
    with open(LOGS / "official_s4f.log", "a", encoding="utf-8") as f:
        f.write(line + "\n")


def write_state(**kw) -> None:
    d = json.loads(STATE.read_text(encoding="utf-8")) if STATE.is_file() else {}
    d.update(kw)
    d["updated_at"] = now()
    STATE.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def env(candidate: bool = True) -> dict:
    e = os.environ.copy()
    e["PYTHONPATH"] = os.pathsep.join([str(SRC), str(BAM)])
    e["MICRODUCK_SITSTAND_RISE_BOOTSTRAP_WEIGHT"] = "4.0"
    e["MICRODUCK_SITSTAND_UPRIGHT_WHILE_TALL_WEIGHT"] = "1.5"
    e["MICRODUCK_SITSTAND_COMPOSITE_UPRIGHT_STD"] = "0.25"
    if candidate:
        e[SWITCH] = CANDIDATE
    return e


def argv_for(envs: int, iters: int, exp: str = EXP) -> list[str]:
    return [str(PY), "-u", str(SRC / "mjlab_microduck" / "train_cli.py"), TASK,
            "--env.scene.num-envs", str(envs), "--agent.max-iterations", str(iters),
            "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
            "--agent.logger", "tensorboard", "--agent.experiment-name", exp]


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


def parse_bench(path: Path) -> dict:
    """Parse sitstand_bench.py markdown tables by section."""
    txt = path.read_text(encoding="utf-8", errors="replace")
    sections: dict[str, dict[str, str]] = {}
    cur = None
    for line in txt.splitlines():
        m = re.match(r"^##\s+([a-z_]+)\s*\(", line.strip())
        if m:
            cur = m.group(1)
            sections[cur] = {}
            continue
        if cur and line.startswith("|") and not line.startswith("| metric") and not line.startswith("|---"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 2:
                sections[cur][cells[0]] = cells[1]
    def first(sec: str, key: str) -> float | None:
        v = sections.get(sec, {}).get(key)
        if v is None:
            return None
        m = re.search(r"-?\d+(?:\.\d+)?", v)
        return float(m.group(0)) if m else None
    def p50(sec: str, key: str = "max tilt deg p50 / p90") -> float | None:
        v = sections.get(sec, {}).get(key)
        if v is None:
            return None
        nums = re.findall(r"-?\d+(?:\.\d+)?", v)
        return float(nums[0]) if nums else None
    return {
        "sit_seated_at_end": first("sit", "seated at end %"),
        "sit_fell": first("sit", "fell %"),
        "head_sit_still_seated": first("head_sit", "still seated %"),
        "tip_recovered": first("tip", "recovered (tilt < 20 at end) %"),
        "rise_max_tilt_p50": p50("rise"),
        "head_stand_max_tilt_p50": p50("head_stand"),
        "rise_fell": first("rise", "fell %"),
        "head_stand_fell": first("head_stand", "fell %"),
        "rise_standing_at_end": first("rise", "standing at end %"),
        "sections": sorted(sections),
    }


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    cfg = (SRC / "mjlab_microduck" / "tasks" / "microduck_sitstand_env_cfg.py").read_text(encoding="utf-8")
    mdp = (SRC / "mjlab_microduck" / "tasks" / "mdp.py").read_text(encoding="utf-8")
    ck("py_exists", PY.is_file())
    ck("train_cli_exists", (SRC / "mjlab_microduck" / "train_cli.py").is_file())
    ck("pipeline_alias", f'"{EXP}": "{TASK}"' in PIPELINE.read_text(encoding="utf-8"))
    ck("switch_default_bitidentical", f'os.environ.get("{SWITCH}", "25.0:60.0")' in cfg)
    ck("only_stillness_consumes",
       cfg.count('"tilt_full_deg": STILLNESS_TILT_FULL_DEG') == 1
       and cfg.count('"tilt_zero_deg": STILLNESS_TILT_ZERO_DEG') == 1)
    ck("mdp_formula_unchanged", "tilt_gate = u * u * (3.0 - 2.0 * u)" in mdp)
    e_on, e_off = env(candidate=True), env(candidate=False)
    ck("single_variable_env",
       set(e_off) <= set(e_on)
       and {k: (e_off.get(k), v) for k, v in e_on.items() if v != e_off.get(k)}
       == {SWITCH: (None, CANDIDATE)})
    # Explicitly compare S4f against S4e recipe (same three S4e switches, plus only SWITCH).
    s4e_env = {k: v for k, v in e_off.items() if k != "PYTHONPATH"}
    s4f_env = {k: v for k, v in e_on.items() if k != "PYTHONPATH"}
    s4e_env["PYTHONPATH"] = "SAME"
    s4f_env["PYTHONPATH"] = "SAME"
    ck("s4e_recipe_preserved_plus_one_switch",
       {k: v for k, v in s4f_env.items() if k != SWITCH} == s4e_env
       and SWITCH not in s4e_env and s4f_env[SWITCH] == CANDIDATE)
    a_f, a_e = argv_for(ENVS, ITERS, EXP), argv_for(ENVS, ITERS, BASE_EXP)
    ck("single_variable_argv", len(a_f) == len(a_e)
       and [(x, y) for x, y in zip(a_f, a_e) if x != y] == [(EXP, BASE_EXP)])
    ck("fresh_train_no_resume", "--agent.resume" not in " ".join(a_f))
    ck("baseline_log_exists", BASE_LOG.is_file())
    if BASE_LOG.is_file():
        b = parse_bench(BASE_LOG)
        ck("baseline_values_match_report",
           all(b.get(k) == v for k, v in BASELINE.items() if k != "rise_standing_at_end")
           and b.get("rise_standing_at_end") == 0.0)
    exec_src = inspect.getsource(run_cmd) + inspect.getsource(parse_bench)
    ck("offline_no_board_write", not re.search(r"\b(paramiko|socket|robot\.|relax|rpc\()", exec_src))
    passed = sum(1 for _, ok in checks if ok)
    for n, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def evaluate(onnx: Path, e: dict) -> dict:
    g5 = LOGS / f"g5_bench_{EXP}.log"
    ok = run_cmd([str(PY), str(SCRIPTS / "sitstand_bench.py"), str(onnx)],
                 g5, e, "G5 S4F_sitstand")
    if not ok or not g5.is_file():
        return {"error": "G5_S4F_FAILED"}
    m = parse_bench(g5)
    gates = {
        "sit_fell_le_9": (m.get("sit_fell") is not None and m["sit_fell"] <= BASELINE["sit_fell"]),
        "head_sit_still_seated_ge_95": (m.get("head_sit_still_seated") is not None
                                        and m["head_sit_still_seated"] >= 95.0),
        "tip_recovered_ge_80": (m.get("tip_recovered") is not None and m["tip_recovered"] >= 80.0),
        "rise_tilt_reduced": (m.get("rise_max_tilt_p50") is not None
                              and m["rise_max_tilt_p50"] < BASELINE["rise_max_tilt_p50"]),
        "head_stand_tilt_reduced": (m.get("head_stand_max_tilt_p50") is not None
                                    and m["head_stand_max_tilt_p50"] < BASELINE["head_stand_max_tilt_p50"]),
        "rise_fell_le_0": (m.get("rise_fell") is not None and m["rise_fell"] <= BASELINE["rise_fell"]),
        "head_stand_fell_le_1": (m.get("head_stand_fell") is not None
                                 and m["head_stand_fell"] <= BASELINE["head_stand_fell"]),
    }
    out = {
        "ts": now(), "student": str(onnx), "baseline": BASE_EXP,
        "single_variable": f"{SWITCH}={CANDIDATE} (default 25.0:60.0)",
        "baseline_metrics": BASELINE, "s4f_metrics": {k: v for k, v in m.items() if k != "sections"},
        "g5_sections": m["sections"], "gates": gates,
        "verdict": "IMPROVED_NO_REGRESSION" if all(gates.values()) else "NO_IMPROVEMENT",
        "boundary": "simulation-side only; rise standing at end remains 0%; no board write; NOT_SHIPPABLE",
    }
    VERDICT.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--resume-g4", action="store_true",
                    help="skip training and resume G4 export + G5 from final ckpt")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if selftest() != 0:
        return 2
    e = env(candidate=True)
    if not a.resume_g4:
        idle, info = gpu_idle()
        if not idle:
            log(f"FAIL_CLOSED_GPU_BUSY {info}")
            return 3
        write_state(status="S4F_RUNNING", switch=f"{SWITCH}={CANDIDATE}")
        smoke = LOGS / f"smoke_{EXP}.log"
        if not run_cmd(argv_for(64, 5), smoke, e, "SMOKE 64x5"):
            write_state(status="SMOKE_FAILED")
            return 2
        ok = run_cmd(argv_for(ENVS, ITERS), LOGS / f"{EXP}.log", e, "TRAIN 1024x2000")
        if not ok:
            write_state(status="S4F_FAILED", rc=1)
            return 2
        write_state(status="S4F_COMPLETE", rc=0)
    cands = sorted((RUNS / EXP).glob(f"*/model_{ITERS - 1}.pt"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    ckpt = cands[0] if cands else None
    if not (ckpt and ckpt.is_file()):
        write_state(status="S4F_FAILED_NO_FINAL_CKPT")
        return 2
    onnx = EVID / f"{EXP}_{ITERS - 1}.onnx"
    ok = run_cmd([str(PY), str(PIPELINE), "--export", str(ckpt.parent), str(ITERS - 1), str(onnx)],
                 LOGS / f"g4_export_{EXP}_{ITERS - 1}.log", env(candidate=False), "G4 EXPORT")
    if not ok:
        write_state(status="G4_FAILED", g4_ok=False)
        return 2
    verdict = evaluate(onnx, env(candidate=False))
    write_state(status="PHASE_DONE", g4_ok=True, onnx=str(onnx), verdict=verdict.get("verdict"))
    print(json.dumps(verdict, ensure_ascii=False, indent=2), flush=True)
    return 0 if "error" not in verdict else 2


if __name__ == "__main__":
    raise SystemExit(main())
