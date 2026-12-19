#!/usr/bin/env python3
"""HD-1910 摆锤原始 72 条 log 重采 + 部署域 24 组采集矩阵方案（准备态，零硬件 I/O）。

用户 2026-12-19 要求：「部署域那 24 组采集矩阵先出个方案；先重采 72 条原始 log 把缺失补上」。
本脚本把两件事统一成一批采集：**24 组配置 × 3 次 = 72 条**。

一手事实（.upstream/j_hd1910_calibration_params_hd1910_characterization.json）：
- 原始 72 条 = 2 杆长(10/15cm) × 3 砝码(50/100/150g) × 4 轨迹 × 3 次；
  训练 48 / 独立验证 24（每族最后一次 rep 留出）。5.0V 稳压、kp=32。
- 原始 log 与采集脚本(record_pendulum_bench.py 等)已不在仓库 ⇒ 必须真机重采。

两个口径（不可混为一谈，一次上台分两遍）：
- legacy：kp=32 / vin=5.0 —— 忠实复刻原始口径，**补缺失**并与 m5 MAE 0.0206 rad 直接比，
  用来验证「采集链本身可信」。
- deploy：kp=8 / vin=6.8（2S 标称，逐条实测替换）—— 部署域验证摩擦六项与饱和边界。
  物理点：kt/R/error_gain 不随电压变，deploy 遍只为验证，不重测 kt/R。

BAM 工具链真实链路（已核对，缺一不可）：
  record.py(raw, 需 pypot) → process.py(--dt 0.005 重采样) → fit.py(需 optuna)
三个隐藏坑（check 里 fail-closed）：
  1. record.py 硬编码 FeetechSTS3215IO("/dev/ttyACM0")、id=1；--port/--id/--motor 仅记录不改 IO
     ⇒ HD1910 能否直接采集必须现场确认（飞特协议兼容性），否则需改造采集适配器。
  2. 单位：testbench.py 读 mass[kg]/length[m] ⇒ --mass 填 0.05/0.10/0.15，--length 填 0.10/0.15，
     不得把 50/100/150(g) 与 10/15(cm) 直接填入（差 1000/100 倍）。
  3. record.py 以时间戳命名文件，组↔文件映射须现场登记；fit.py 的 --validation_kp 按 kp 分组留出，
     与原始「按 rep3 留出」不同 —— 划分口径须现场拍板并在结果里注明。

本脚本严格零硬件 I/O、零写板、零启训：只生成命令/矩阵/自检，真机采集由人执行。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

SW = Path(__file__).resolve().parents[2]
ROOT = SW.parent
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"
BAM = SW / ".upstream" / "bam-62bd8ce12154340be97e06f7f41a0ca8f116d967"
CHARACTERIZATION = SW / ".upstream" / "j_hd1910_calibration_params_hd1910_characterization.json"
HERE = Path(__file__).resolve().parent

# 24 组配置维度（一手：2 杆长 × 3 砝码 × 4 轨迹）
ARM = (("10cm", 0.10), ("15cm", 0.15))
MASS = (("50g", 0.050), ("100g", 0.100), ("150g", 0.150))
TRAJ = ("lift_and_drop", "sin_time_square", "up_and_down", "sin_sin")
REPS = 3
VAL_REP = 3  # 每族最后一次 rep 留作独立验证（原始口径）

PROFILES = {
    "legacy": {
        "purpose": "补缺失原始 72 条；复刻 5V/kp32，与 m5 MAE 0.0206 rad 直接比对",
        "kp": 32, "vin": 5.0, "vin_note": "5.0V 稳压（原始口径，逐条回读记录）",
        "validation_kp": 32, "output": "hd1910_legacy_m5.json",
    },
    "deploy": {
        "purpose": "部署域验证摩擦六项与饱和边界（不重测 kt/R）",
        "kp": 8, "vin": 6.8, "vin_note": "6.5–8.2V 2S；6.8 仅占位，逐条实测替换并记录",
        "validation_kp": 8, "output": "hd1910_deploy_m5.json",
    },
}


def _has(p: Path) -> bool:
    return p.exists()


def _mod(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def matrix(profile: str = "both") -> dict:
    """展开 24 组 × 3 次 = 72 条/口径；profile 决定用哪个电压/P 口径。"""
    profs = list(PROFILES) if profile == "both" else [profile]
    out = {}
    for pf in profs:
        rows = []
        idx = 0
        for arm_lbl, arm_m in ARM:
            for mass_lbl, mass_kg in MASS:
                for traj in TRAJ:
                    for rep in range(1, REPS + 1):
                        idx += 1
                        rows.append({
                            "n": idx,
                            "arm": arm_lbl, "length_m": arm_m,
                            "mass": mass_lbl, "mass_kg": mass_kg,
                            "trajectory": traj, "rep": rep,
                            "split": "val" if rep == VAL_REP else "train",
                            "kp": PROFILES[pf]["kp"],
                            "vin_v": PROFILES[pf]["vin"],
                        })
        out[pf] = {
            "group_count": len(ARM) * len(MASS) * len(TRAJ),
            "reps": REPS,
            "log_count": len(rows),
            "train_count": sum(1 for r in rows if r["split"] == "train"),
            "val_count": sum(1 for r in rows if r["split"] == "val"),
            "profile": PROFILES[pf],
            "rows": rows,
        }
    return out


def commands(profile: str = "legacy", rawdir: str = "<rawdir>",
             procdir: str = "<procdir>", port: str = "<PORT>") -> dict:
    """生成逐条 record/process 命令 + 一次 fit 命令（默认不执行）。"""
    prof = PROFILES[profile]
    rec, proc = [], []
    for r in matrix(profile)[profile]["rows"]:
        tag = f"{r['arm']}_{r['mass']}_{r['trajectory']}_r{r['rep']}"
        rec.append(
            f'"{PY}" -m bam.feetech.record --mass {r["mass_kg"]:.3f} '
            f'--length {r["length_m"]:.2f} --port {port} '
            f'--logdir {rawdir}/{profile} --trajectory {r["trajectory"]} '
            f'--motor hd1910 --kp {prof["kp"]} --vin {r["vin_v"]} --id 1 '
            f'# tag={tag} split={r["split"]}'
        )
    proc.append(
        f'"{PY}" -m bam.process --raw {rawdir}/{profile} '
        f'--logdir {procdir}/{profile} --dt 0.005'
    )
    fit = (
        f'"{PY}" -m bam.fit --logdir {procdir}/{profile} '
        f'--output {prof["output"]} --actuator hd1910 --model m5 '
        f'--trials 20000 --validation_kp {prof["validation_kp"]} --workers 1'
    )
    return {
        "tool": "recapture_72", "mode": "commands", "profile": profile,
        "readonly": True, "hardware_io": False, "train_launch": False,
        "executor_is_human": True,
        "cwd_for_bam_modules": str(BAM),
        "note": ("bam.* 模块需在 BAM 目录下运行或把 BAM 加入 PYTHONPATH；"
                 "actuator=hd1910 注册来自 ftservo-bam 或 tools/bam_actuators.py"),
        "record_commands": rec, "process_commands": proc, "fit_command": fit,
        "record_count": len(rec),
    }


def check() -> dict:
    """只读前置检查；依赖缺口与硬件门一律 fail-closed 记录，不伪造通过。"""
    legacy_present = any(SW.glob("**/bench_combined72*")) or any(ROOT.glob("**/hd1910_calibration*"))
    deps = {k: _mod(k) for k in ("optuna", "pypot", "rustypot", "mujoco", "numpy")}
    missing = [k for k in ("optuna", "pypot") if not deps[k]]
    toolchain = all(_has(BAM / "bam" / f) for f in ("record.py",)) and all(
        _has(BAM / "bam" / f) for f in ("fit.py", "process.py", "testbench.py", "trajectory.py")
    ) and _has(BAM / "bam" / "feetech" / "record.py")
    char = _has(CHARACTERIZATION)
    return {
        "tool": "recapture_72", "mode": "check", "readonly": True,
        "hardware_io": False, "train_launch": False,
        "matrix": {"groups": 24, "reps": REPS, "logs_per_profile": 72,
                   "profiles": list(PROFILES)},
        "deps": deps, "missing_python_deps": missing,
        "toolchain_present": toolchain, "characterization_present": char,
        "legacy_raw_logs_present": legacy_present,
        "hidden_gates": {
            "record_hw_adapter": ("record.py 硬编码 FeetechSTS3215IO(/dev/ttyACM0)/id=1；"
                                  "HD1910 协议兼容需现场确认，--port/--motor 不改 IO"),
            "si_units": ("--mass 用 kg(0.05/0.10/0.15)、--length 用 m(0.10/0.15)；"
                         "不得填 g/cm 原值"),
            "filename_mapping": "record.py 按时间戳命名，须现场登记组↔文件映射",
            "split_convention": ("fit.py --validation_kp 按 kp 分组留出，"
                                 "与原始按 rep3 留出不同；划分口径须现场拍板"),
            "vin_measure": "deploy 遍 vin 6.8 为占位，逐条以稳压电源实测值替换并记录",
        },
        "human_gates": ["摆锤台架 2 杆长×3 砝码就位", "HD1910 上台架+可控电源",
                        "采集串口可用(现场确认驱动 HD1910)", "部署电压逐条实测记录"],
        "verdict": {
            "ready_for_capture": bool(toolchain and char and not missing),
            "blocking": ([f"缺 Python 依赖: {', '.join(missing)}"] if missing else [])
                        + ([] if toolchain else ["BAM 工具链文件不全"]),
            "note": ("离线检查通过≠可开采；record 串口/单位/命名/划分/电压门由人现场确认。"
                     "本脚本永不写板。"),
        },
    }


def _assert(cond: bool, name: str, results: list) -> None:
    results.append((name, bool(cond)))


def selftest() -> int:
    r: list[tuple[str, bool]] = []
    m = matrix("both")
    for pf in ("legacy", "deploy"):
        d = m[pf]
        _assert(d["group_count"] == 24, f"{pf}_groups_24", r)
        _assert(d["log_count"] == 72, f"{pf}_logs_72", r)
        _assert(d["train_count"] == 48 and d["val_count"] == 24, f"{pf}_split_48_24", r)
    _assert(len({r["trajectory"] for r in m["legacy"]["rows"]}) == 4, "four_trajectories", r)
    _assert(all(r["mass_kg"] in (0.05, 0.1, 0.15) for r in m["legacy"]["rows"]), "mass_si_kg", r)
    _assert(all(r["length_m"] in (0.10, 0.15) for r in m["legacy"]["rows"]), "length_si_m", r)
    _assert(all(r["vin_v"] == 5.0 and r["kp"] == 32 for r in m["legacy"]["rows"]),
            "legacy_kp32_v5", r)
    _assert(all(r["vin_v"] == 6.8 and r["kp"] == 8 for r in m["deploy"]["rows"]),
            "deploy_kp8_v68", r)
    cmd = commands("legacy")
    _assert(cmd["record_count"] == 72 and len(cmd["process_commands"]) == 1,
            "commands_72_record_1_process", r)
    _assert("--mass 0.050" in cmd["record_commands"][0] and "--length 0.10" in cmd["record_commands"][0],
            "command_si_units", r)
    _assert("--validation_kp 32" in cmd["fit_command"], "fit_validation_kp", r)
    _assert(cmd["hardware_io"] is False and cmd["train_launch"] is False
            and cmd["executor_is_human"] is True, "commands_human_executor", r)
    chk = check()
    _assert(chk["hardware_io"] is False and chk["readonly"] is True, "check_readonly", r)
    _assert("optuna" in chk["missing_python_deps"], "optuna_gap_detected", r)
    _assert(len(chk["hidden_gates"]) == 5, "five_hidden_gates", r)
    _assert(chk["verdict"]["ready_for_capture"] is False, "not_ready_without_deps", r)
    ok = sum(1 for _, v in r if v)
    for name, v in r:
        print(f"{'PASS' if v else 'FAIL'} {name}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("matrix", "commands", "check", "selftest"))
    ap.add_argument("--profile", choices=("legacy", "deploy", "both"), default="legacy")
    ap.add_argument("--rawdir", default="<rawdir>")
    ap.add_argument("--procdir", default="<procdir>")
    ap.add_argument("--port", default="<PORT>")
    args = ap.parse_args()
    if args.mode == "matrix":
        print(json.dumps(matrix(args.profile), ensure_ascii=False, indent=2))
        return 0
    if args.mode == "commands":
        print(json.dumps(commands(args.profile, args.rawdir, args.procdir, args.port),
                         ensure_ascii=False, indent=2))
        return 0
    if args.mode == "check":
        print(json.dumps(check(), ensure_ascii=False, indent=2))
        return 0
    return selftest()


if __name__ == "__main__":
    raise SystemExit(main())
