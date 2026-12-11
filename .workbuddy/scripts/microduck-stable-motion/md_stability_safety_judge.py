#!/usr/bin/env python3
"""MicroDuck 站立/行走稳定性安全网判定器（一手源码防回归）。

回答「如何让真机稳稳地动起来」的机制层：不是「动没动」，而是
「防摔安全网是否真的焊在 control48 源码里」。每条判据逐字锚一手源码，
带负对照（改坏必红）。纯离线，只读源码，不连板、不 intent、不 torque。

一手锚（control48-source-20261202 / duck-control/src）：
- deployment.rs:415-420  目标滤波 50Hz/阶段/reset/update/prev-action/图外
- deployment.rs:122-131  uses_global_action_scale（走路用训练 scale、恢复用官方 scale）
- deployment.rs:843      recovery base scale 1.0 + direct，不重复乘
- feetech.rs:1634-1635   JOINT_COAST_TICKS=3 / JOINT_COAST_MAX_AGE=80ms
- feetech.rs:2173-2176   丢帧保持最后测量姿态（拒绝 hold 会释放扭矩→摔倒）
- feetech.rs:2178/2180   target 必须有完成样本 + 必须有限
- feetech.rs:2200        command_clamps_total 累计限幅次数
- feetech.rs:1081        IMU freshness 50ms 窗口
- trunk_imu.rs:180-185   HOST_IMU_MAX_AGE=50ms / SETTLE=1s / REPEATS=3
- trunk_imu.rs:237-244   epoch 稳定期检查（gravity 是 fall detection 信任来源）
- trunk_imu.rs:199-200   IMU 拒绝统一前缀，与板侧故障同处理
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # .../microduck-stable-motion -> repo root
SRC = ROOT / ".upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src"
DEPLOY = SRC / "deployment.rs"
FEETECH = SRC / "feetech.rs"
TRUNK = SRC / "trunk_imu.rs"
MODEL = SRC / "model.rs"

# 一手逐字锚：每条 (判据名, 文件, 正则, 期望语义说明)
ANCHORS = [
    ("filter_control_hz_50", DEPLOY, r'filter\["control_hz"\]\s*!=\s*50\.0',
     "目标滤波必须 50Hz"),
    ("filter_stage_after_home_scale", DEPLOY,
     r'filter\["stage"\]\s*!=\s*"joint_position_target_after_home_and_scale"',
     "滤波阶段在 home+scale 之后"),
    ("filter_reset_first_passthrough", DEPLOY,
     r'filter\["reset"\]\s*!=\s*"first_target_passthrough_per_environment"',
     "每环境首帧直通，避免滤波残差"),
    ("filter_update_once_per_step", DEPLOY,
     r'filter\["update"\]\s*!=\s*"once_per_policy_step"',
     "每 policy step 更新一次"),
    ("filter_prev_raw_policy_output", DEPLOY,
     r'filter\["previous_action_observation"\]\s*!=\s*"raw_policy_output"',
     "前一动作观测=原始 policy 输出，不喂滤波后目标"),
    ("filter_onnx_external", DEPLOY,
     r'filter\["onnx"\]\s*!=\s*"external_filter_not_baked_into_graph"',
     "滤波在图外，不烘进 ONNX"),
    ("global_action_scale_gate", DEPLOY, r'pub fn uses_global_action_scale\(&self\)',
     "走路用训练 scale、恢复用官方 scale 的分流函数"),
    ("recovery_base_scale_direct", DEPLOY, r'base scale 1\.0 and direct',
     "恢复教师用 base scale 1.0 + direct，不重复乘"),
    ("joint_coast_ticks_3", FEETECH, r'const JOINT_COAST_TICKS:\s*u32\s*=\s*3',
     "丢帧 3 tick 后进入 holding"),
    ("joint_coast_age_80ms", FEETECH,
     r'JOINT_COAST_MAX_AGE:\s*Duration\s*=\s*Duration::from_millis\(80\)',
     "丢帧 80ms 后进入 holding"),
    ("hold_last_measured_pose", FEETECH, r'command the last measured pose until reads recover',
     "丢帧保持最后测量姿态，拒绝 hold 会释放扭矩→摔倒"),
    ("target_requires_sample", FEETECH, r'target write requires a completed sample',
     "写目标必须有完成样本"),
    ("target_must_be_finite", FEETECH, r'target must be finite',
     "目标必须有限，防 NaN 写入"),
    ("clamps_counted", FEETECH, r'command_clamps_total\s*=\s*self\.command_clamps_total\.saturating_add\(clamps\)',
     "限幅次数累计，可观测"),
    ("imu_fresh_50ms", FEETECH, r'<= 50_000',
     "板侧 IMU 新鲜度 50ms 窗口"),
    ("host_imu_max_age_50ms", TRUNK,
     r'HOST_IMU_MAX_AGE:\s*Duration\s*=\s*Duration::from_millis\(50\)',
     "主机 IMU 最老可用样本 50ms"),
    ("host_imu_settle_1s", TRUNK,
     r'HOST_IMU_SETTLE:\s*Duration\s*=\s*Duration::from_secs\(1\)',
     "IMU epoch 重启后 1s 稳定期，防假 gravity"),
    ("host_imu_repeats_3", TRUNK, r'HOST_IMU_REPEATS:\s*u64\s*=\s*3',
     "连续 3 次重复=流冻结"),
    ("host_imu_epoch_settle_check", TRUNK,
     r'now\.saturating_duration_since\(sample\.epoch_started_at\)',
     "epoch 稳定期检查真实存在"),
    ("imu_refusal_unified_prefix", TRUNK, r'Feetech IMU not ready or stale',
     "主机/板侧 IMU 拒绝统一前缀，故障同处理"),
    ("battery_full_8v2", MODEL, r'BATTERY_FULL_V:\s*f64\s*=\s*8\.2',
     "满电 8.2V（负载下，2S Li-ion）"),
    ("battery_empty_6v6", MODEL, r'BATTERY_EMPTY_V:\s*f64\s*=\s*6\.6',
     "可用下限 6.6V（sag floor，非电芯保护点）"),
    ("battery_bus_sag_aware", MODEL, r'sags under load and recovers when the robot stands still',
     "电压测量来自舵机总线，负载下 sag——低电压是稳的隐藏变量"),
    ("battery_no_fuel_gauge", MODEL, r'There is no fuel gauge and no ADC',
     "无电量计/ADC，唯一测量是舵机上报的供电电压"),
]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def audit_source(src_root: Path = SRC) -> dict:
    """逐条验证安全网锚在一手源码存在。纯只读。"""
    files = {
        "deployment.rs": src_root / "deployment.rs",
        "feetech.rs": src_root / "feetech.rs",
        "trunk_imu.rs": src_root / "trunk_imu.rs",
        "model.rs": src_root / "model.rs",
    }
    texts = {}
    for name, p in files.items():
        try:
            texts[name] = read(p)
        except Exception:
            texts[name] = ""

    checks = []
    for name, srcfile, pattern, why in ANCHORS:
        text = texts.get(srcfile.name, "")
        found = bool(re.search(pattern, text)) if text else False
        checks.append({
            "name": name,
            "status": "PASS" if found else "FAIL",
            "detail": "%s :: %s" % (srcfile.name, why),
            "pattern": pattern,
        })
    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    n_fail = len(checks) - n_pass
    return {
        "verdict": "STABILITY_SAFETY_NET_OK" if n_fail == 0 else "STABILITY_SAFETY_NET_BROKEN",
        "n_pass": n_pass, "n_fail": n_fail,
        "total": len(checks), "checks": checks,
        "source_root": str(src_root),
        "source_note": "control48-source-20261202（板上 build 锚；pollen v0.15.1 误判，勿混用）",
    }


def selftest() -> int:
    """负对照：抹掉/改坏任一源码锚必须变红；真源码必须全绿。"""
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    real = audit_source()
    add("real_source_all_pass", real["n_fail"] == 0 and real["verdict"] == "STABILITY_SAFETY_NET_OK")
    add("anchor_24_items", real["total"] == 24)

    # 负对照 1：抹掉全部源码 → 全 FAIL
    import tempfile
    ALL_FILES = ("deployment.rs", "feetech.rs", "trunk_imu.rs", "model.rs")
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        for f in ALL_FILES:
            (tdp / f).write_text("", encoding="utf-8")
        empty = audit_source(tdp)
        add("neg_empty_source_all_red", empty["n_fail"] == empty["total"] and
            empty["verdict"] == "STABILITY_SAFETY_NET_BROKEN")

    # 负对照 2：只改坏一个关键常量 → 该条变红，其余仍绿
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        for f in ALL_FILES:
            (tdp / f).write_text(read(SRC / f), encoding="utf-8")
        bad = (tdp / "trunk_imu.rs").read_text(encoding="utf-8")
        bad = bad.replace("Duration::from_millis(50)", "Duration::from_millis(500)")
        (tdp / "trunk_imu.rs").write_text(bad, encoding="utf-8")
        r = audit_source(tdp)
        add("neg_single_constant_broken_red", r["n_fail"] >= 1 and
            any(c["name"] == "host_imu_max_age_50ms" and c["status"] == "FAIL" for c in r["checks"]))

    # 负对照 3：滤波阶段语义改坏 → 变红
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        for f in ALL_FILES:
            (tdp / f).write_text(read(SRC / f), encoding="utf-8")
        bad = (tdp / "deployment.rs").read_text(encoding="utf-8")
        bad = bad.replace("joint_position_target_after_home_and_scale", "before_home")
        (tdp / "deployment.rs").write_text(bad, encoding="utf-8")
        r = audit_source(tdp)
        add("neg_filter_stage_broken_red", r["n_fail"] >= 1 and
            any(c["name"] == "filter_stage_after_home_scale" and c["status"] == "FAIL" for c in r["checks"]))

    # 负对照 4：电压常量改坏 → 变红
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        for f in ALL_FILES:
            (tdp / f).write_text(read(SRC / f), encoding="utf-8")
        bad = (tdp / "model.rs").read_text(encoding="utf-8")
        bad = bad.replace("BATTERY_EMPTY_V: f64 = 6.6", "BATTERY_EMPTY_V: f64 = 5.0")
        (tdp / "model.rs").write_text(bad, encoding="utf-8")
        r = audit_source(tdp)
        add("neg_battery_constant_broken_red", r["n_fail"] >= 1 and
            any(c["name"] == "battery_empty_6v6" and c["status"] == "FAIL" for c in r["checks"]))

    # 结构自洽
    add("every_check_has_pattern", all(c.get("pattern") for c in real["checks"]))
    add("no_false_pass_when_source_missing", audit_source(ROOT / "__nonexistent__")["n_fail"] == 24)

    n_pass = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n_pass, len(checks)))
    return 0 if n_pass == len(checks) else 3


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="稳定性安全网判定（一手源码防回归）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", help="写证据 JSON")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    r = audit_source()
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print("VERDICT %s PASS %d FAIL %d TOTAL %d" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["total"]))
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
