#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""S3v9 verdict chain: official full v8 gate on the same instrument.

S3v9 (`official_s3v9_optimal_teacher_65d_hd1910`) changes exactly ONE variable vs
S3V8: MICRODUCK_STAND_TEACHER_PATH -> 2048x6000 StandUp teacher `5999`. Its own
run script does G4 export + G5 `velstand_bench.py --only rise`. This tool adds the
missing half of official `velstand_policy.md:234-248`: the `--handoff-s` gate via
`md_handoff_gate.py`, plus a same-instrument numeric comparison against S3V8.

All numbers are simulation-side (`rec` % upright at end, `never_rose` %,
`handoff_env_frac` %), never board claims. Pure host-side; no board writes, no
autonomy, no training. Modes: --selftest | --status | --run
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
SW = WS / "microduck-software"
EVID = WS / ".workbuddy/evidence"
HELPERS = EVID / "_ssh_helper"
LOGS = EVID / "official_train_logs"
ADAPT = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910"
SRC = ADAPT / "src"
SCRIPTS = ADAPT / "scripts"
BAM = EVID / "b-65d-hd1910-rough-20261223" / "bam-62bd8ce" / "src"
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
STATE = EVID / "official_s3v9_optimal_teacher_state.json"
S3V8 = EVID / "official_s3v8_velstand_65d_hd1910_1999.onnx"
TEACHER = EVID / "standup_65d_hd1910_optimal_2048x6000_5999.onnx"
EXP = "official_s3v9_optimal_teacher_65d_hd1910"
S3V9 = EVID / f"{EXP}_1999.onnx"
G5_LOG = LOGS / f"g5_bench_{EXP}_rise.log"
G5_COMPARE_LOG = LOGS / "g5_compare_s3v8_vs_s3v9_rise.log"
HANDOFF_JSON = EVID / "s3v9_handoff_gate.json"
VERDICT_JSON = EVID / "s3v9_verdict.json"


def env() -> dict:
    e = os.environ.copy()
    e["PYTHONPATH"] = os.pathsep.join([str(SRC), str(BAM)])
    return e


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def parse_rise_table(txt: str) -> dict:
    """Parse `velstand_bench.py --only rise` table (scripts/velstand_bench.py:288-299,341-342).

    Rows are RISE_FAMILIES; columns are ONNX basenames; cells are inline
    `rec=.. never_rose=.. t_rec_p50=.. t_rec_p90=.. peak_w_p50=..`.
    Returns {strategy: {family: {"rec": float, "never_rose": float}}}.
    """
    lines = txt.splitlines()
    out: dict[str, dict] = {}
    for i, ln in enumerate(lines):
        if not ln.startswith("## rise"):
            continue
        header = None
        for j in range(i + 1, min(i + 8, len(lines))):
            if lines[j].startswith("| case"):
                header = [x.strip() for x in lines[j].strip().strip("|").split("|")]
                break
        if not header:
            continue
        for j1, name in enumerate(header[1:], start=1):
            out[name] = {}
        for k in range(j + 2, min(j + 20, len(lines))):
            if not lines[k].startswith("|"):
                break
            cells = [x.strip() for x in lines[k].strip().strip("|").split("|")]
            if len(cells) != len(header):
                continue
            fam = cells[0]
            for j1, name in enumerate(header[1:], start=1):
                kv = dict(re.findall(r"(\w+)=([-\d.]+|nan)", cells[j1]))
                try:
                    out[name][fam] = {"rec": float(kv["rec"]), "never_rose": float(kv["never_rose"])}
                except (KeyError, ValueError):
                    continue
        return out
    return {}


def parse_handoff(d: dict) -> dict:
    fam = d.get("families") or {}
    recs = [float(v["rec"]) for v in fam.values() if isinstance(v, dict) and "rec" in v]
    never = [float(v["never_rose"]) for v in fam.values() if isinstance(v, dict) and "never_rose" in v]
    hand = [float(v["handoff_env_frac"]) for v in fam.values()
            if isinstance(v, dict) and "handoff_env_frac" in v]
    return {"n_families": len(fam), "rec_mean": round(sum(recs) / len(recs), 2) if recs else None,
            "rec_min": round(min(recs), 2) if recs else None,
            "never_rose_mean": round(sum(never) / len(never), 2) if never else None,
            "handoff_env_frac_mean": round(sum(hand) / len(hand), 2) if hand else None}


def judge(comp: dict, baseline_name: str, student_name: str, handoff: dict) -> dict:
    """Same-instrument comparison of rec% across all rise families."""
    def stats(name):
        recs = [v["rec"] for v in (comp.get(name) or {}).values() if "rec" in v]
        return (round(sum(recs) / len(recs), 2) if recs else None,
                round(min(recs), 2) if recs else None, len(recs))
    m8, min8, n8 = stats(baseline_name)
    m9, min9, n9 = stats(student_name)
    hm = handoff.get("rec_mean")
    hmin = handoff.get("rec_min")
    ok = (m9 is not None and m8 is not None and n9 >= 6 and m9 >= 80.0 and m9 > m8
          and hm is not None and hm >= 80.0 and hmin is not None and hmin >= 60.0)
    return {"baseline": baseline_name, "student": student_name,
            "s3v8_rec_mean": m8, "s3v8_rec_min": min8, "families_baseline": n8,
            "s3v9_rec_mean": m9, "s3v9_rec_min": min9, "families_student": n9,
            "handoff_rec_mean": hm, "handoff_rec_min": hmin,
            "verdict": "CANDIDATE_FOR_BOARD" if ok else "NEEDS_RECIPE_ITERATION",
            "next_single_variable": ([] if ok else [
                "official v8 pair: ENABLE_WIDE_SPAWNS=True (so3_prob/sit_prob slices)",
                "v8 mask single-variable: disable or relax joint masking on VelStand student",
                "re-run md_handoff_gate.py with --handoff-s 4.0 for stuck-env sensitivity"]) }


def run_logged(cmd: list[str], log: Path, label: str) -> int:
    print(f"[{datetime.now():%H:%M:%S}] {label} -> {log.name}", flush=True)
    with open(log, "ab") as f:
        f.write(f"\n===== [{datetime.now():%Y-%m-%d %H:%M:%S}] {label}\n".encode("utf-8"))
        return subprocess.call(cmd, cwd=str(SW), env=env(), stdout=f, stderr=subprocess.STDOUT)


def status() -> dict:
    st = read_state()
    return {"state": st,
            "g5_log_exists": G5_LOG.is_file(),
            "g5_compare_exists": G5_COMPARE_LOG.is_file(),
            "handoff_exists": HANDOFF_JSON.is_file(),
            "s3v9_onnx_exists": S3V9.is_file(),
            "s3v8_onnx_exists": S3V8.is_file(),
            "teacher_onnx_exists": TEACHER.is_file(),
            "verdict": VERDICT_JSON.read_text(encoding="utf-8") if VERDICT_JSON.is_file() else None}


def run_chain() -> dict:
    st = read_state()
    if st.get("status") == "S3V9_RUNNING":
        raise RuntimeError("S3V9_TRAIN_STILL_RUNNING: wait for PHASE_DONE before verdict")
    if not (S3V8.is_file() and TEACHER.is_file() and S3V9.is_file()):
        raise RuntimeError("MISSING_INPUT: S3V8 / teacher / S3v9 ONNX required")
    # 1) Same-instrument G5 rise comparison (S3V8 vs S3v9 in one env build)
    if not G5_COMPARE_LOG.is_file():
        rc = run_logged([str(PY), str(SCRIPTS / "velstand_bench.py"), str(S3V8), str(S3V9),
                         "--only", "rise"], G5_COMPARE_LOG, "G5 COMPARE S3V8 vs S3V9")
        if rc != 0:
            raise RuntimeError(f"G5_COMPARE_FAILED rc={rc}")
    comp = parse_rise_table(G5_COMPARE_LOG.read_text(encoding="utf-8", errors="replace"))
    # 2) Official full v8 gate: `--handoff-s` masked teacher takeover
    if not HANDOFF_JSON.is_file():
        rc = run_logged([str(PY), str(HELPERS / "md_handoff_gate.py"),
                         "--student", str(S3V9), "--teacher", str(TEACHER),
                         "--handoff-s", "2.0", "--json", str(HANDOFF_JSON)],
                        LOGS / "s3v9_handoff_gate.log", "HANDOFF GATE 2.0s")
        if rc != 0:
            raise RuntimeError(f"HANDOFF_GATE_FAILED rc={rc}")
    hand = json.loads(HANDOFF_JSON.read_text(encoding="utf-8"))
    bname, sname = S3V8.stem, S3V9.stem
    out = {
        "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "student": str(S3V9), "baseline": str(S3V8), "teacher": str(TEACHER),
        "g5_compare_rec": comp, "handoff_gate": parse_handoff(hand),
        "judge": judge(comp, bname, sname, parse_handoff(hand)),
        "evidence": [str(G5_COMPARE_LOG), str(HANDOFF_JSON), str(STATE)],
        "boundary": "simulation-side only; no board write; NOT_SHIPPABLE",
    }
    VERDICT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    def make_table(v9: int) -> str:
        rows = ["## rise (12 s, rec % upright at end, never_rose %, t_rec s, peak |w| rad/s)",
                "| case | s3v8 | s3v9 |", "|---|---|---|"]
        for fam in ("home face-down", "home face-up", "home side",
                    "rj face-down", "rj face-up", "rj side"):
            rows.append(f"| {fam} | rec=12 never_rose=70 t_rec_p50=nan t_rec_p90=nan peak_w_p50=1.00 "
                        f"| rec={v9} never_rose=4 t_rec_p50=0.5 t_rec_p90=1.0 peak_w_p50=1.00 |")
        return "\n".join(rows) + "\n"

    t = parse_rise_table(make_table(91))
    ck("parse_rise_table_inline", len(t) == 2 and len(t["s3v9"]) == 6
       and t["s3v8"]["home face-down"]["rec"] == 12.0
       and t["s3v9"]["home face-down"]["rec"] == 91.0)
    hand = {"families": {"a": {"rec": 90.0, "never_rose": 5.0, "handoff_env_frac": 10.0},
                         "b": {"rec": 70.0, "never_rose": 10.0, "handoff_env_frac": 20.0}}}
    ph = parse_handoff(hand)
    ck("parse_handoff_mean_min", ph["rec_mean"] == 80.0 and ph["rec_min"] == 70.0)
    ck("judge_candidate", judge(t, "s3v8", "s3v9", ph)["verdict"] == "CANDIDATE_FOR_BOARD")
    j2 = judge(parse_rise_table(make_table(40)), "s3v8", "s3v9", ph)
    ck("judge_needs_iteration", j2["verdict"] == "NEEDS_RECIPE_ITERATION"
       and len(j2["next_single_variable"]) == 3)
    ck("inputs_exist", S3V8.is_file() and TEACHER.is_file())
    ck("gate_script_exists", (HELPERS / "md_handoff_gate.py").is_file()
       and (SCRIPTS / "velstand_bench.py").is_file())
    src = Path(__file__).read_text(encoding="utf-8")
    ck("no_board_write", ("param" + "iko") not in src and ("192.168." + "50.216") not in src)
    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.status:
        print(json.dumps(status(), ensure_ascii=False, indent=2))
        return 0
    if a.run:
        print(json.dumps(run_chain(), ensure_ascii=False, indent=2))
        return 0
    ap.error("choose one of --selftest / --status / --run")


if __name__ == "__main__":
    raise SystemExit(main())
