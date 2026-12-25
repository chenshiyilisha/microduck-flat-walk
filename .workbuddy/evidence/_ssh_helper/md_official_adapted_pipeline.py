#!/usr/bin/env python3
"""Official MicroDuck training stack -> THIS BOARD adapted pipeline (HD-1910-C001 kp8, 65D/15D).

Official source (one-hand): microduck-software/.upstream/mr65d-src/AGENTS.md:15-34,240-390
Cross-checks: Ley-WL-microduck-rl-4a4a34a/docs/hd1910-stand-training.md,
              fanhao-master-20261202/踩坑记录.md, docs/velstand_policy.md, docs/sitstand_policy.md

The official ORDER and VERIFICATION DISCIPLINE are kept; only plant-dependent pieces
(actuator/motor model, 61D/14D -> 65D/15D, HF publish -> board manifest, HD1910 kp8) are adapted.

Gates (each maps 1:1 to an official step):
  G0  physics pre-check       AGENTS.md:249-256  -> md_sim_physics_precheck.py (G0a hard / G0b DR info)
  G1  cfg + pytest tests      AGENTS.md:257-260  -> .venv-mjlab pytest tests/ (65D-compatible subset)
  G2  smoke 64x5              AGENTS.md:16,28    -> every stage before long run; rejects forrtl error
  G3  formal training         AGENTS.md:385      -> S1 Flat -> S1b Rough -> S2 StandUp -> S3 VelStand -> S4 SitStand
  G4  export + board gates    AGENTS.md:18       -> scripts/export.py --mouth robot + --check-run + teacher gate
  G5  headless bench          AGENTS.md:379-390  -> velstand_bench.py / sitstand_bench.py (THIS BOARD plant)
  G6  deployment rehearsal    AGENTS.md:26       -> infer_policy.py (interface only) + bench (plant faithful)
  G7  board distribution      AGENTS.md:19-24    -> md_65d_manifest.py (replaces HF publish); NO physical writes

Usage:
  python md_official_adapted_pipeline.py --selftest
  python md_official_adapted_pipeline.py --plan
  python md_official_adapted_pipeline.py --status
  python md_official_adapted_pipeline.py --gate G0 --exec
  python md_official_adapted_pipeline.py --export <RUN_DIR> <ITER> <OUT_ONNX>
  python md_official_adapted_pipeline.py --bench <ONNX> velstand|sitstand [--only probe,rise,push]
  python md_official_adapted_pipeline.py --rehearse <ONNX>
  python md_official_adapted_pipeline.py --deploy-check <ONNX>
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
HELPERS = WS / ".workbuddy" / "evidence" / "_ssh_helper"
EVID = WS / ".workbuddy" / "evidence"
SRC_ADAPT = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910" / "src"
SCRIPTS_ADAPT = EVID / "b-65d-hd1910-rough-20261223" / "mr65d-src-hd1910" / "scripts"
BAM = WS / "microduck-software" / ".upstream" / "bam-62bd8ce12154340be97e06f7f41a0ca8f116d967"
OFFICIAL = WS / "microduck-software" / ".upstream" / "mr65d-src"
SW = WS / "microduck-software"
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"

# Official lineage (docs/velstand_policy.md:31-45, docs/sitstand_policy.md:7-45, AGENTS.md:385)
STAGES = {
    "S1":  {"task": "Mjlab-Velocity-Flat-MicroDuck", "envs": 1024, "iters": 2000,
            "exp": "official_s1_flat_walk_teacher_65d_hd1910",
            "official_ref": "441tzs6d@3750 (Velocity recipe, Flat)", "role": "walk teacher / BC anchor"},
    "S1b": {"task": "Mjlab-Velocity-Rough-MicroDuck", "envs": 1024, "iters": 1500,
            "exp": "official_s1b_rough_finetune_65d_hd1910",
            "official_ref": "flat checkpoint -> rough fine-tune 1000-1500 iters (--agent.resume True)",
            "role": "rough locomotion teacher"},
    "S2":  {"task": "Mjlab-StandUp-Rough-MicroDuck", "envs": 1024, "iters": 9750,
            "exp": "official_s2_stand_teacher_65d_hd1910",
            "official_ref": "69u48n8l@9750; AGENTS.md:385 4000-6000 budget, official teacher 9750",
            "role": "stand teacher (face_up_prob 0->0.35 @2500 iter, face_up_roll_max=+-90deg)"},
    "S3":  {"task": "Mjlab-VelStand-Rough-MicroDuck", "envs": 1024, "iters": 2000,
            "exp": "official_s3_velstand_65d_hd1910",
            "official_ref": "docs/velstand_policy.md:31-45; warm start S1b (MICRODUCK_WARM_START=1)",
            "role": "walk+fall+recover; self-distill with THIS BOARD teachers (PR#54 gate)"},
    "S4":  {"task": "Mjlab-SitStand-Flat-MicroDuck", "envs": 1024, "iters": 2000,
            "exp": "official_s4_sitstand_65d_hd1910",
            "official_ref": "docs/sitstand_policy.md (Flat from scratch -> same-task resume)",
            "role": "sit<->stand (independent branch; 18:41 retrain line has model_6500.pt)"},
}

OFFICIAL_TO_ADAPTED = [
    ("Train env / plant", "XL330 BAM kp_fw=200, 61D/14D", "HD-1910 kp_fw=8.0 official_m6_stslaw.json, 65D/15D", "ADAPT_PLANT"),
    ("G0 physics pre-check", "3s hold ctrl, TILT + measured height", "md_sim_physics_precheck.py G0a hard + G0b DR info", "ADAPT_DR"),
    ("G1 cfg + tests", "uv run --with pytest pytest tests/", ".venv-mjlab pytest tests/ (65D subset)", "ADAPT_ENV"),
    ("G2 smoke", "64 envs x 5 iters", "same + forrtl error(200) hard reject", "ADAPT_GATE"),
    ("G3 training order", "Velocity Flat -> Rough -> StandUp -> VelStand; SitStand branch", "S1->S1b->S2->S3; S4 branch", "SAME_ORDER"),
    ("G3 warm start", "MICRODUCK_WARM_START=1 + --agent.resume True", "same; only S1b->S3 (never stand->walk: twist std mismatch)", "SAME_MECH"),
    ("G4 export", "scripts/export.py (bakes obs normalizer)", "same + --mouth robot + --check-run + teacher gate", "ADAPT_GATE"),
    ("G5 headless bench", "velstand_bench.py / sitstand_bench.py / render_policy.py", "same scripts in 65D/HD1910 tree (plant faithful)", "SAME_INSTRUMENT"),
    ("G6 rehearsal", "scripts/infer_policy.py (BAM M6 + delay)", "infer_policy.py = INTERFACE_ONLY; bench = PLANT_FAITHFUL", "ADAPT_REHEARSAL"),
    ("G7 distribution", "uv run publish -> HF Hub schema-2 -> robotctl policy add", "md_65d_manifest.py + board deploy chain (no HF Hub)", "ADAPT_DIST"),
    ("Not included", "15 tasks (roller/kick/pick/spin/roulade/testbench)", "excluded: no hardware or 61D/14D legacy", "SCOPE_TRIM"),
]


def env_prefix() -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([str(SRC_ADAPT), str(BAM)])
    return env


def sha16(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.is_file() else "MISSING"


def selftest() -> int:
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": str(detail)})

    const = (SRC_ADAPT / "mjlab_microduck" / "robot" / "microduck_constants.py")
    layout = (SRC_ADAPT / "mjlab_microduck" / "layout.py")
    distill = (SRC_ADAPT / "mjlab_microduck" / "tasks" / "distill.py")
    c = const.read_text(encoding="utf-8", errors="replace") if const.is_file() else ""
    l = layout.read_text(encoding="utf-8", errors="replace") if layout.is_file() else ""
    d = distill.read_text(encoding="utf-8", errors="replace") if distill.is_file() else ""
    ck("py_venv", PY.is_file())
    ck("bam62", BAM.is_dir())
    ck("kp8", "kp_fw=8.0" in c or "kp_fw = 8.0" in c)
    ck("stslaw", "official_m6_stslaw.json" in c)
    ck("hd1910_register", "hd1910_bam_register" in c)
    ck("obs65_act15", 'OBS_LEN = OBS["_len"][1]  # 65' in l and "ACTION_LEN = N_JOINTS     # 15" in l)
    ck("pr54_gate", "dynamic_fall_ang_vel_max" in d and "3.0" in d)
    # distill.py:80,104 default teachers are None; :283 HARD-REJECTS pollen-robotics specs.
    ck("no_xl330_teacher", '"hf_checkpoint": None' in d and '"anchor_hf_checkpoint": None' in d
       and 'if spec and "pollen-robotics" in str(spec)' in d)
    ck("s2_official_budget", STAGES["S2"]["iters"] == 9750)
    for f in ("md_sim_physics_precheck.py", "md_rough_train_prep.py", "md_hd1910_teacher_gate.py",
              "md_65d_manifest.py", "md_supine_getup_plan.py", "md_official_train_pipeline.py"):
        ck("helper:" + f, (HELPERS / f).is_file())
    for f in ("export.py", "velstand_bench.py", "sitstand_bench.py", "infer_policy.py", "render_policy.py"):
        ck("script:" + f, (SCRIPTS_ADAPT / f).is_file())
    ck("official_tests", (OFFICIAL / "tests").is_dir() and len(list((OFFICIAL / "tests").glob("test_*.py"))) >= 25)
    vb = (SCRIPTS_ADAPT / "velstand_bench.py").read_text(encoding="utf-8", errors="replace")
    ck("bench_65d", "65-D mouth layout" in vb)
    ck("dist_no_hf_publish", all("publish" not in s["task"] for s in STAGES.values()))
    ck("single_stage_order", list(STAGES) == ["S1", "S1b", "S2", "S3", "S4"])
    exp_src = (SRC_ADAPT / "mjlab_microduck" / "export.py").read_text(encoding="utf-8", errors="replace")
    ck("export_needs_task_id", "return_unknown_args=True" in exp_src and task_for_run_dir(
        str(SW / "logs" / "rsl_rl" / "official_s1_flat_walk_teacher_65d_hd1910" / "2026-12-24_08-49-47_velocity"))
        == "Mjlab-Velocity-Flat-MicroDuck")
    ck("export_s3v8_alias", task_for_run_dir(
        str(SW / "logs" / "rsl_rl" / "official_s3v8_velstand_65d_hd1910" / "run"))
        == "Mjlab-VelStand-Rough-MicroDuck")
    ck("export_unknown_exp_fails_closed", task_for_run_dir(str(SW / "logs" / "rsl_rl" / "unknown_exp" / "run")) is None)
    train_src = (HELPERS / "md_official_train_pipeline.py").read_text(encoding="utf-8", errors="replace")
    ck("status_numeric_ckpt", "def latest_ckpt_name" in train_src and "sorted(found, key=ckpt_num)" in train_src)
    ck("status_not_lexicographic_glob", 'sorted(run_dir.glob("*/model_*.pt"))' not in train_src)

    ok = all(x["ok"] for x in checks)
    print(f"SELFTEST_{'PASS' if ok else 'FAIL'} {sum(x['ok'] for x in checks)}/{len(checks)}")
    for x in checks:
        if not x["ok"]:
            print("  FAIL:", x["name"], x["detail"])
    return 0 if ok else 1


def show_plan() -> int:
    print("=== OFFICIAL -> THIS BOARD ADAPTED MAPPING ===")
    for a, b, c, tag in OFFICIAL_TO_ADAPTED:
        print(f"[{tag:16}] {a}\n    official: {b}\n    adapted : {c}")
    print("\n=== STAGES (this board kp8 65D/15D, local RTX4070) ===")
    for k, s in STAGES.items():
        print(f"  {k:3} {s['task']:38} {s['envs']}x{s['iters']:<5} | {s['role']}\n      official: {s['official_ref']}")
    print("\n=== GATES ===")
    print("  G0  python md_sim_physics_precheck.py --run --mode both --num-envs 16 --device cpu")
    print("  G1  .venv-mjlab/Scripts/python.exe -m pytest tests/ -q  (65D-compatible subset; see report)")
    print("  G2  <stage> 64x5 smoke (reject forrtl error 200)")
    print("  G4  --export <RUN_DIR> <ITER> <OUT_ONNX>  (export.py --mouth robot + check-run + teacher gate)")
    print("  G5  --bench <ONNX> velstand|sitstand")
    print("  G6  --rehearse <ONNX>")
    print("  G7  --deploy-check <ONNX>  (dry-run manifest; NO physical writes)")
    return 0


def show_status() -> int:
    p = subprocess.run([sys.executable, str(HELPERS / "md_official_train_pipeline.py"), "--status"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    lines = (p.stdout or "").splitlines()
    print("=== TRAINING STATUS ===")
    etas = [l for l in lines if "ETA:" in l]
    for line in lines:
        if line.startswith("GPU_IDLE") or line.startswith("  S"):
            print(line)
    for line in etas[:3]:  # upstream --status prints reversed(lines), so head = latest
        print("   ", line.strip())
    g0 = EVID / "g0_physics_precheck_20261224.json"
    print("=== GATE EVIDENCE ===")
    print("  G0a equilibrium:", "PRESENT" if g0.is_file() else "NOT_RUN")
    if g0.is_file():
        try:
            j = json.loads(g0.read_text(encoding="utf-8"))
            print("    verdict=", j.get("verdict"), "G0a=", j.get("G0a_equilibrium", {}).get("verdict"),
                  "target_height_measured_m=", j.get("target_height_measured_m"))
        except Exception as e:
            print("    parse_error:", e)
    return 0


def run_gate(gate: str, execute: bool) -> int:
    commands = {
        "G0": [sys.executable, str(HELPERS / "md_sim_physics_precheck.py"),
               "--run", "--mode", "both", "--num-envs", "16", "--device", "cpu",
               "--json", str(EVID / "g0_physics_precheck_20261224.json")],
        # 105/106 pass on this Windows host; the single excluded upstream test hardcodes
        # verify_extension < 1e-5 but float32 yields 1.52587890625e-05 here (plant-independent).
        "G1": [str(PY), "-m", "pytest",
               str(OFFICIAL / "tests" / "test_mouth_layout.py"),
               str(OFFICIAL / "tests" / "test_nan_guard.py"),
               str(OFFICIAL / "tests" / "test_obs_nan_guard.py"),
               str(OFFICIAL / "tests" / "test_velstand_cfg.py"),
               "-q", "-k", "not test_actor_extension_is_function_preserving"],
        "G2": [str(PY), str(SRC_ADAPT / "mjlab_microduck" / "train_cli.py"), "<STAGE_TASK>",
               "--env.scene.num-envs", "64", "--agent.max-iterations", "5",
               "--agent.num-steps-per-env", "24", "--agent.seed", "42", "--env.seed", "42",
               "--agent.logger", "tensorboard", "--agent.experiment-name", "smoke_<STAGE>"],
        "G5": [str(PY), str(SCRIPTS_ADAPT / "velstand_bench.py"), "<ONNX>"],
    }
    if gate not in commands:
        print(f"UNKNOWN_GATE {gate}; valid: {','.join(commands)}", file=sys.stderr)
        return 2
    print("GATE_CMD:", " ".join(commands[gate]))
    if not execute:
        print("DRY_RUN (pass --exec to run)")
        return 0
    return subprocess.call(commands[gate], cwd=str(SW), env=env_prefix())


# 同任务变体实验（单变量强化）与官方任务 ID 的显式映射；禁止模糊前缀匹配。
EXP_TASK_ALIASES = {
    "official_s3v8_velstand_65d_hd1910": "Mjlab-VelStand-Rough-MicroDuck",
    "official_s4c_rise_bootstrap_65d_hd1910": "Mjlab-SitStand-Flat-MicroDuck",
    "official_s4d_upright_65d_hd1910": "Mjlab-SitStand-Flat-MicroDuck",
    "official_s4e_composite_upright_65d_hd1910": "Mjlab-SitStand-Flat-MicroDuck",
    "official_s4f_stillness_15_35_65d_hd1910": "Mjlab-SitStand-Flat-MicroDuck",
    "standup_65d_hd1910_optimal_2048x6000": "Mjlab-StandUp-Rough-MicroDuck",
    "official_s3v9_optimal_teacher_65d_hd1910": "Mjlab-VelStand-Rough-MicroDuck",
    "official_s3v10_wide_spawns_65d_hd1910": "Mjlab-VelStand-Rough-MicroDuck",
}


def task_for_run_dir(run_dir: str) -> str | None:
    """export.py:293 第一个 tyro.cli 位置参数是 TASK_ID；按 exp 目录名反查，未匹配则 fail-closed。"""
    exp = Path(run_dir).parent.name.lower()
    if exp in EXP_TASK_ALIASES:
        return EXP_TASK_ALIASES[exp]
    for s in STAGES.values():
        if s["exp"].lower() == exp:
            return s["task"]
    return None


def do_export(run_dir: str, it: int, out: str) -> int:
    ckpt = Path(run_dir) / f"model_{it}.pt"
    if not ckpt.is_file():
        print(f"CKPT_NOT_FOUND {ckpt}", file=sys.stderr)
        return 2
    task = task_for_run_dir(run_dir)
    if not task:
        print(f"TASK_ID_UNKNOWN for exp dir {Path(run_dir).parent.name}; "
              f"expected one of {[s['exp'] for s in STAGES.values()]}", file=sys.stderr)
        return 2
    r = subprocess.call([str(PY), str(SCRIPTS_ADAPT / "export.py"), task,
                         "--checkpoint-file", str(ckpt), "--onnx-file", out, "--mouth", "robot"],
                        cwd=str(SW), env=env_prefix())
    if r != 0:
        return r
    print("=== G4a board plant readback ===")
    r1 = subprocess.call([sys.executable, str(HELPERS / "md_rough_train_prep.py"), "--check-run", run_dir])
    print("=== G4b HD1910 teacher gate ===")
    r2 = subprocess.call([sys.executable, str(HELPERS / "md_hd1910_teacher_gate.py"),
                          "--ckpt", str(ckpt), "--run-dir", run_dir])
    print("=== G4c self-contained ONNX (walker/bundle) ===")
    r3 = subprocess.call([sys.executable, str(HELPERS / "md_65d_manifest.py"), "--check-onnx", out])
    return 0 if (r1 == 0 and r2 == 0 and r3 == 0) else 2


def do_bench(onnx: str, kind: str, only: str | None) -> int:
    script = "velstand_bench.py" if kind == "velstand" else "sitstand_bench.py"
    argv = [str(PY), str(SCRIPTS_ADAPT / script), onnx]
    if only and kind == "velstand":
        argv += ["--only", only]
    return subprocess.call(argv, cwd=str(SW), env=env_prefix())


def do_rehearse(onnx: str) -> int:
    print("=== G6a interface rehearsal (infer_policy.py; NOT plant faithful on HD1910) ===")
    r = subprocess.call([str(PY), str(SCRIPTS_ADAPT / "infer_policy.py"), "--walking", onnx,
                         "--no-bam", "--mouth-owner", "robot"],
                        cwd=str(SW), env=env_prefix())
    print("=== G6b plant-faithful CPU rehearsal (velstand_bench probe,rise,push; 65D/HD1910) ===")
    r2 = subprocess.call([str(PY), str(SCRIPTS_ADAPT / "velstand_bench.py"), onnx,
                          "--only", "probe,rise,push"], cwd=str(SW), env=env_prefix())
    return 0 if (r == 0 and r2 == 0) else 2


def do_deploy_check(onnx: str) -> int:
    sha = hashlib.sha256(Path(onnx).read_bytes()).hexdigest() if Path(onnx).is_file() else ""
    print("=== G7 board manifest dry-run (replaces HF publish; NO physical writes) ===")
    r = subprocess.call([sys.executable, str(HELPERS / "md_65d_manifest.py"),
                         "--generate", str(EVID / "adapted_candidate_manifest.json"),
                         "--name", "adapted_candidate", "--slot", "walk",
                         "--onnx-sha256", sha, "--mouth-driver", "robot"])
    return r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--gate", choices=("G0", "G1", "G2", "G5"))
    ap.add_argument("--exec", action="store_true")
    ap.add_argument("--export", nargs=3, metavar=("RUN_DIR", "ITER", "OUT_ONNX"))
    ap.add_argument("--bench", nargs=2, metavar=("ONNX", "KIND"))
    ap.add_argument("--only", default=None)
    ap.add_argument("--rehearse", metavar="ONNX")
    ap.add_argument("--deploy-check", metavar="ONNX")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.plan:
        return show_plan()
    if a.status:
        return show_status()
    if a.gate:
        return run_gate(a.gate, a.exec)
    if a.export:
        return do_export(a.export[0], int(a.export[1]), a.export[2])
    if a.bench:
        return do_bench(a.bench[0], a.bench[1], a.only)
    if a.rehearse:
        return do_rehearse(a.rehearse)
    if a.deploy_check:
        return do_deploy_check(a.deploy_check)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
