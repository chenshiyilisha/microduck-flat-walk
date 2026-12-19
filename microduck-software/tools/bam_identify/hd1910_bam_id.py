#!/usr/bin/env python3
"""HD-1910 自有 BAM 辨识：部署域扫频 + 辨识 + T5 D 项阶跃的"拿来能跑"准备态。

一手事实（2026-12-19 订正，见 SOP.md）：
- HD-1910 自有 BAM 辨识**早在 2026-09-10 已做过**（OpenMicroDuck m5，5V 摆锤台架，
  72 组，48 训练/24 独立验证，MAE 0.0206 rad，参数在 tools/bam_params/hd1910/m5.json）。
  之前"自有 BAM 至今未辨识"的说法是错的——那是把社区 hd1910m 仓 fit:null 当成了全部。
- 本地工具链齐全：.upstream/bam-62bd8ce (fit.py/testbench.py/trajectory.py/feetech/record.py)
  + .upstream/ftservo-bam (HD1910Actuator, actuator=hd1910/HD1910 注册) + tools/bam_actuators.py。

本脚本严格不碰硬件、不写寄存器、不启训：
- 只做只读前置检查（check）、生成可执行命令清单（plan）、离线自检（selftest）。
- 真机采集/拟合/写 fit 字段一律由人在现场按 plan 输出执行；本脚本 --execute 也不做 I/O，
  只把"需要人做什么"打印成清单（fail-closed）。

电压域要点（避免白重做）：kt/R/error_gain 是电机与固件常量，不随供电电压变化；
随电压变的只有 V/kt 速度上限与 PWM 饱和点。故部署域(6.5–8.2V)工作 = 在部署电压下
重跑扫频验证 m5 的摩擦六项与饱和边界是否仍成立，而非重测 kt/R。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

# 脚本在 <repo>/microduck-software/tools/bam_identify/ 下；parents[2] = microduck-software
SW = Path(__file__).resolve().parents[2]
ROOT = SW.parent
PY = SW / ".venv-mjlab" / "Scripts" / "python.exe"

BAM = SW / ".upstream" / "bam-62bd8ce12154340be97e06f7f41a0ca8f116d967"
FTSERVO = SW / ".upstream" / "ftservo-bam"
CHARACTERIZATION = SW / ".upstream" / "j_hd1910_calibration_params_hd1910_characterization.json"
M5_JSON = SW / "tools" / "bam_params" / "hd1910" / "m5.json"
LOCAL_BAM_ACT = SW / "tools" / "bam_actuators.py"
COMMUNITY_ID = SW / ".upstream" / "hd1910m" / "microduck_rl" / "config" / "hd1910_identification.json"
HERE = Path(__file__).resolve().parent

# 部署域与历史域
BENCH_V = (5.0, 5.2)      # 历史 72 组辨识电压（characterization note_supply）
DEPLOY_V = (6.5, 8.2)     # plant_spec HD1910_* vin_range（2S 电池域）
TRAIN_KP_FW = 8.0         # 当前训练/部署 P 档（plant 门 = hd1910_kp8）

TRAJ = ("lift_and_drop", "sin_time_square", "up_and_down", "sin_sin")
MASS_G = (50, 100, 150)
ARM_CM = (10, 15)


def _has(p: Path) -> bool:
    return p.exists()


def _module_available(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def _load_json(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def check() -> dict:
    """只读前置检查，输出结构化 JSON；不触碰硬件。"""
    prior = _load_json(CHARACTERIZATION) if _has(CHARACTERIZATION) else {}
    bam_param = prior.get("bam_models", {})
    checks = {
        "venv_python": _has(PY),
        "bam_toolchain": (_has(BAM / "bam" / "fit.py")
                          and _has(BAM / "bam" / "testbench.py")
                          and _has(BAM / "bam" / "trajectory.py")
                          and _has(BAM / "bam" / "feetech" / "record.py")),
        "ftservo_bam_hd1910": _has(FTSERVO / "bam" / "actuators.py"),
        "local_actuator_registered": _has(LOCAL_BAM_ACT),
        "prior_identification_json": _has(CHARACTERIZATION),
        "prior_m5_json": _has(M5_JSON),
        "optuna": _module_available("optuna"),   # fit.py 依赖
        "pypot": _module_available("pypot"),     # feetech/record.py 依赖
        "rustypot": _module_available("rustypot"),
        "mujoco": _module_available("mujoco"),
        "numpy": _module_available("numpy"),
        "raw_72_logs_present": any(
            SW.glob("**/bench_combined72*")
        ) or any(ROOT.glob("**/hd1910_calibration*")),
    }
    # 依赖缺口只记录，不伪造通过
    missing_py = [k for k in ("optuna", "pypot") if not checks[k]]
    # 真机门：这些无法离线验证，必须人现场确认
    hardware_gates = {
        "pendulum_bench": "摆锤台架（2 杆长 10/15cm + 砝码 50/100/150g）是否搭好",
        "servo_on_bench": "HD-1910 舵机是否已上台架、供电可控 6.5–8.2V",
        "serial_port": "采集串口（bam/feetech/record.py --port，默认 /dev/ttyUSB0）是否可用",
        "voltage_meter": "部署电压是否用稳压电源并实测记录",
    }
    ready = (checks["venv_python"] and checks["bam_toolchain"]
             and checks["prior_m5_json"] and not missing_py
             and checks["raw_72_logs_present"])
    return {
        "tool": "hd1910_bam_id",
        "mode": "check",
        "readonly": True,
        "hardware_io": False,
        "train_launch": False,
        "plant_claim": f"hd1910_kp8 / kp_fw={TRAIN_KP_FW}",
        "voltage_domains": {
            "bench_legacy_v": list(BENCH_V),
            "deploy_v": list(DEPLOY_V),
            "note": ("kt/R/error_gain 不随电压变；部署域只验证摩擦六项与饱和边界，"
                     "不重测 kt/R（避免白重做）"),
        },
        "prior_identification": {
            "done": bool(bam_param),
            "generated": prior.get("generated"),
            "dataset": bam_param.get("dataset"),
            "deployed_model": bam_param.get("deployed_model"),
            "validation_mae_rad": bam_param.get("validation_mae_rad"),
            "evidence": str(CHARACTERIZATION.relative_to(ROOT)).replace("\\", "/"),
            "deployed_json": str(M5_JSON.relative_to(ROOT)).replace("\\", "/"),
        },
        "checks": checks,
        "missing_python_deps": missing_py,
        "hardware_gates_human_confirm": hardware_gates,
        "verdict": {
            "ready_for_bench": bool(ready),
            "blocking": ([f"缺 Python 依赖: {', '.join(missing_py)}"] if missing_py else [])
                        + ([] if checks["raw_72_logs_present"]
                           else ["原始 72 条台架 log 不在仓库；部署域需重新采集"]),
            "note": "即便全部离线检查通过，硬门仍须人在现场确认；本脚本永不写板。",
        },
    }


def plan() -> dict:
    """生成人可执行的命令清单（默认不执行任何命令）。"""
    fit_cmd = (f'"{PY}" -m bam.fit '
               f'--logdir <deploy_logdir> --output hd1910_deploy_m5.json '
               f'--actuator hd1910 --model m5 --trials 20000 '
               f'--validation_kp {int(TRAIN_KP_FW)} --workers 1')
    rec_cmds = [
        f'"{PY}" -m bam.feetech.record --port <PORT> '
        f'--trajectory {t} --mass <MASS_G> --length <ARM_M>'
        for t in TRAJ
    ]
    sweep_matrix = [f"杆长 {a}cm × 砝码 {m}g × 轨迹 {t} × 3 次"
                    for a in ARM_CM for m in MASS_G for t in TRAJ]
    return {
        "tool": "hd1910_bam_id",
        "mode": "plan",
        "readonly": True,
        "hardware_io": False,
        "train_launch": False,
        "executor_is_human": True,
        "steps": [
            {
                "step": 1, "name": "前置",
                "cmd": f'"{PY}" "{HERE / "hd1910_bam_id.py"}" check --json',
                "gate": "缺 optuna/pypot 先装：optuna 走官方源；pypot/rustypot 已装则跳过",
            },
            {
                "step": 2, "name": "部署域摆锤扫频采集（人现场执行）",
                "commands": rec_cmds,
                "matrix": sweep_matrix,
                "matrix_size": len(sweep_matrix),
                "env": {"supply_v": "6.5–8.2 稳压，逐条实测记录",
                        "kp_fw": TRAIN_KP_FW},
                "output": "<deploy_logdir>/*.json（bam.process 格式）",
                "gate": "先 check 串口、供电、杆长砝码；本脚本不做硬件 I/O",
            },
            {
                "step": 3, "name": "CMA-ES 拟合（人执行）",
                "cmd": fit_cmd,
                "cwd": str(BAM),
                "gate": "fit.py 依赖 optuna；hd1910 actuator 由 tools/bam_actuators.py 注册，"
                        "需 PYTHONPATH 指到 tools/ 或用 ftservo-bam 的 hd1910 注册",
            },
            {
                "step": 4, "name": "sim/real MAE 验证（人执行）",
                "cmd": (f'"{PY}" "{BAM / "scripts" / "validate_bam_testbench.py"}" '
                        f'--plot  # 需按部署 log 目录改 DATA_DIR / PARAMS_FILE'),
                "gate": "MAE 与 m5 的 0.0206 rad 同量级才算部署域仍成立；显著劣化才重拟合摩擦六项",
            },
            {
                "step": 5, "name": "回填 identification（人确认后）",
                "target": str(COMMUNITY_ID),
                "gate": "仅在 MAE 达标、四证据一致后才把 fit.null 改为实测值；本脚本不写",
            },
        ],
        "t5_d_step": {
            "name": "T5 D 项硬件阶跃（m5 唯一 pending 硬件测试）",
            "why": "72 条轨迹分辨不出 D 强度（MAE 极差仅 0.0014 rad）；"
                   "d_scale=4.0 是 assumption，必须 kd=16/40/100 阶跃实测",
            "cmd": f'"{PY}" "{HERE / "t5_d_step.py"}" plan',
        },
    }


def _assert(cond: bool, name: str, results: list) -> None:
    results.append((name, bool(cond)))


def selftest() -> int:
    """纯离线自检：只验证证据链/契约/脚本自身，不依赖 optuna/pypot/硬件。"""
    r: list[tuple[str, bool]] = []
    char = _load_json(CHARACTERIZATION) if _has(CHARACTERIZATION) else {}
    bm = char.get("bam_models", {})
    m5 = _load_json(M5_JSON) if _has(M5_JSON) else {}
    cid = _load_json(COMMUNITY_ID) if _has(COMMUNITY_ID) else {}
    chk = check()
    pln = plan()

    # 一手证据链
    _assert(char.get("generated", "").startswith("2026-09-10"), "prior_generated_20260910", r)
    _assert(bm.get("deployed_model") == "m5", "prior_deployed_m5", r)
    _assert("72" in str(bm.get("dataset", "")), "prior_dataset_72", r)
    vmae = bm.get("validation_mae_rad", {})
    _assert(any(abs(v - 0.0206) < 1e-3 for v in vmae.values()), "prior_mae_0_0206", r)
    _assert(m5.get("model") == "m5" and m5.get("actuator") == "hd1910", "m5_contract", r)
    _assert(abs(float(m5.get("kt", 0)) - 0.692) < 1e-6, "m5_kt_0_692", r)
    _assert(all(k in m5 for k in ("friction_base", "friction_stribeck", "armature",
                                   "dtheta_stribeck", "alpha", "friction_viscous")),
            "m5_friction_six", r)
    _assert(cid.get("status", "").lower().startswith("physical gains"), "community_pending", r)
    _fit = cid.get("fit", {})
    _assert(all(_fit.get(k) is None for k in (
        "stiffness_nm_per_rad", "damping_nm_s_per_rad", "armature_kg_m2",
        "frictionloss_nm", "viscous_damping_nm_s_per_rad", "delay_steps")),
        "community_fit_null", r)

    # 电压域常量
    _assert(chk["voltage_domains"]["bench_legacy_v"] == [5.0, 5.2], "bench_v_5v", r)
    _assert(chk["voltage_domains"]["deploy_v"] == [6.5, 8.2], "deploy_v_2s", r)
    _assert("不重测 kt/R" in chk["voltage_domains"]["note"], "voltage_note_no_retest_ktr", r)

    # 只读/零硬件/零训练契约
    _assert(chk["readonly"] and chk["hardware_io"] is False and chk["train_launch"] is False,
            "check_readonly", r)
    _assert(pln["hardware_io"] is False and pln["train_launch"] is False
            and pln["executor_is_human"] is True, "plan_human_executor", r)
    _assert(pln["steps"][1]["matrix_size"] == len(ARM_CM) * len(MASS_G) * len(TRAJ) == 24,
            "sweep_matrix_24", r)

    # fail-closed：缺依赖必须被明确记录（当前环境 optuna 缺）
    _assert("optuna" in chk["missing_python_deps"], "optuna_gap_detected", r)
    _assert(any("原始 72 条" in b for b in chk["verdict"]["blocking"]), "raw_logs_gap_detected", r)
    _assert(chk["verdict"]["ready_for_bench"] is False, "not_ready_without_hardware", r)
    _assert(len(chk["hardware_gates_human_confirm"]) == 4, "four_human_gates", r)

    # 工具链存在性
    _assert(chk["checks"]["bam_toolchain"], "bam_toolchain_present", r)
    _assert(chk["checks"]["ftservo_bam_hd1910"], "ftservo_present", r)

    ok = sum(1 for _, v in r if v)
    for name, v in r:
        print(f"{'PASS' if v else 'FAIL'} {name}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("check", "plan", "selftest"))
    ap.add_argument("--json", action="store_true", help="check 模式输出 JSON")
    args = ap.parse_args()
    if args.mode == "check":
        data = check()
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            v = data["verdict"]
            print(f"[check] plant={data['plant_claim']} ready_for_bench={v['ready_for_bench']}")
            print(f"[check] prior m5 MAE={data['prior_identification']['validation_mae_rad']}")
            for b in v["blocking"]:
                print(f"[check] BLOCK: {b}")
            for k, q in data["hardware_gates_human_confirm"].items():
                print(f"[gate ] {k}: {q}")
        return 0
    if args.mode == "plan":
        print(json.dumps(plan(), ensure_ascii=False, indent=2))
        return 0
    return selftest()


if __name__ == "__main__":
    raise SystemExit(main())
