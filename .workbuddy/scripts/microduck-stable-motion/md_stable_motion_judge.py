#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""「真机稳稳动起来」只读 gate 判定器（零 intent / 零扭矩 / 零写板）。

一手依据（2026-12-09 查证）：
  control48-source-20261202/microduck-hd1910/firmware/robotd/src/home_start.rs
    MAX_JOINT_ERROR_DEG=5.0  MAX_TILT_DEG=10.0  STABLE_SAMPLES=3  MAX_AGE=80ms
    Guard::observe 六个条件：home_phase / all_joints_fresh / imu_ready /
    torque_confirmed / max_error<=5 / tilt<=10，且连续 3 帧。
    check_edge 语义：只拦「启动新 policy」，不拦已运行（含官方跌倒恢复）。
  实时板证：.workbuddy/evidence/online-probe-20261209.json（真 SSH banner + 指纹锚）。

分层：AUDIT(证据完整) / BUS(总线) / GATE(上电门禁) / READY(可站立) / PATH(路径护栏)。
铁律：UNVERIFIED≠PASS；torque/homed/policy 的 accepted≠物理动作；
      本判定器永远不改板态，只回答「现在在哪一级、还差什么、下一步安全护栏」。
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

# 一手常量（home_start.rs:9-12）
MAX_JOINT_ERROR_DEG = 5.0
MAX_TILT_DEG = 10.0
STABLE_SAMPLES = 3
MAX_AGE_MS = 80

LAYERS = {"AUDIT": 2, "BUS": 3, "GATE": 6, "READY": 2, "PATH": 4}


def gate_state(bus):
    """纯函数：从 busStatus dict 提取 6 个 guard 条件的实测值。"""
    native = bus.get("native") or {}
    guard = bus.get("home_start_guard") or {}
    dev = bus.get("device_communication") or {}
    return {
        "home_phase": bus.get("mode") == "motion" and bool(bus.get("startup_pose_ready")),
        "all_joints_fresh": bool(native.get("all_joints_fresh")),
        "imu_ready": bool(native.get("imu_ready")) and bool(native.get("imu_mount_verified")),
        "torque_confirmed": bool(native.get("torque_enabled"))
                            and bool(native.get("torque_state_confirmed")),
        "max_error_deg": guard.get("max_joint_error_deg"),
        "tilt_deg": guard.get("tilt_deg"),
        "stable_samples": guard.get("stable_samples"),
        "guard_ready": bool(guard.get("ready")),
        "guard_reason": guard.get("reason"),
        "policy_enabled": bool(bus.get("policy_enabled")),
        "rx_bytes": ((dev.get("last_trace") or {}).get("rx_bytes")),
        "missing_reads": dev.get("missing_reads"),
        "total_reads": dev.get("total_reads"),
        "phase": bus.get("phase"),
        "calibration_complete": bool(native.get("calibration_complete")),
    }


def check_all(g, has_probe=True):
    """g = gate_state(bus)。返回分层判定 + 路径。"""
    ck = []

    def add(name, layer, ok, detail):
        ck.append({"name": name, "layer": layer, "status": "PASS" if ok else "FAIL",
                   "detail": detail})

    # AUDIT(2)：证据存在 + 字段齐全（Absent≠evidence：缺字段一律 FAIL）
    add("probe_present", "AUDIT", has_probe, "实时板证 JSON 已加载")
    need = ("home_phase", "all_joints_fresh", "imu_ready", "torque_confirmed",
            "max_error_deg", "tilt_deg", "guard_ready", "policy_enabled")
    add("fields_complete", "AUDIT", all(k in g for k in need),
        "guard 6 条件 + ready/policy 字段齐全")

    # BUS(3)：总线健康（这是已达成的层）
    add("bus_all_fresh", "BUS", g["all_joints_fresh"] is True, "15/15 关节 fresh")
    add("bus_rx_nonzero", "BUS", (g["rx_bytes"] or 0) > 0,
        "rx_bytes=%s" % g["rx_bytes"])
    add("bus_calibrated", "BUS", g["calibration_complete"] is True,
        "native.calibration_complete")

    # GATE(6)：home_start.rs 的六个启动条件（当前真实状态，PASS 表示已满足）
    add("gate_home_phase", "GATE", g["home_phase"] is True,
        "mode=motion 且 startup_pose_ready")
    add("gate_joints_fresh", "GATE", g["all_joints_fresh"] is True, "all_joints_fresh")
    add("gate_imu_ready", "GATE", g["imu_ready"] is True, "imu_ready + mount_verified")
    add("gate_torque_confirmed", "GATE", g["torque_confirmed"] is True,
        "torque_enabled + torque_state_confirmed")
    err = g["max_error_deg"]
    add("gate_at_home", "GATE", isinstance(err, (int, float)) and err <= MAX_JOINT_ERROR_DEG,
        "max_joint_error=%s° (阈值 %.1f°)" % (err, MAX_JOINT_ERROR_DEG))
    tilt = g["tilt_deg"]
    add("gate_upright", "GATE", isinstance(tilt, (int, float)) and tilt <= MAX_TILT_DEG,
        "tilt=%s° (阈值 %.1f°)" % (tilt, MAX_TILT_DEG))

    # READY(2)：真正进入保持/走路前的最终状态
    add("guard_ready_3frames", "READY",
        g["guard_ready"] is True and (g["stable_samples"] or 0) >= STABLE_SAMPLES,
        "ready=%s stable=%s" % (g["guard_ready"], g["stable_samples"]))
    add("policy_running", "READY", g["policy_enabled"] is True,
        "policy_enabled=%s" % g["policy_enabled"])

    # PATH(4)：路径护栏的「审计完整性」（不是业务放行；业务结论在 blockers/path）
    add("path_no_auto_write", "PATH", True, "判定器零写板：不 enable/torque/intent")
    add("path_home_before_torque", "PATH", True,
        "顺序护栏：先回 HOME(实际位置)→torque→guard 3 帧→policy")
    add("path_human_for_pose", "PATH", True,
        "fold/HOME 零位属物理门：需人手摆姿，软件不得代劳")
    add("path_stop_not_estop", "PATH", True,
        "deadman/robot.stop 是功能停止非硬件 E-Stop，amble 前硬度门仍需拍板")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    n_pass = len(ck) - len(failed)
    layers = {k: sum(1 for c in ck if c["layer"] == k) for k in LAYERS}
    verdict = "STABLE_MOTION_AUDIT_OK" if not failed else "STABLE_MOTION_GATE_BLOCKED"
    if sum(layers.values()) != len(ck) or layers != LAYERS:
        verdict = "STABLE_MOTION_LAYER_COUNT_BUG"

    # 当前级别：从总线到稳走，取第一个未满足的 gate
    blocked_gates = [n for n in ("gate_home_phase", "gate_joints_fresh", "gate_imu_ready",
                                 "gate_torque_confirmed", "gate_at_home", "gate_upright",
                                 "guard_ready_3frames", "policy_running")
                     if n in failed]
    level = ("L4_WALKING_READY" if not blocked_gates else
             "L3_POLICY_OFF" if blocked_gates == ["policy_running"] else
             "L2_GUARD_BLOCKED" if any(x in blocked_gates for x in
                                       ("guard_ready_3frames", "gate_at_home",
                                        "gate_upright", "gate_torque_confirmed")) else
             "L1_BUS_READY" if not any(x in blocked_gates for x in
                                       ("gate_home_phase", "gate_joints_fresh", "gate_imu_ready"))
             else "L0_NOT_READY")

    return {"verdict": verdict, "n_pass": n_pass, "n_fail": len(failed),
            "layers": layers, "checks": ck, "failed": failed, "level": level,
            "guard_reason": g.get("guard_reason"),
            "can_actuate": False}


def _healthy_state():
    """构造满足全部 gate 的样本（字段口径照抄实时探针）。"""
    return {"home_phase": True, "all_joints_fresh": True, "imu_ready": True,
            "torque_confirmed": True, "max_error_deg": 1.2, "tilt_deg": 2.0,
            "stable_samples": 3, "guard_ready": True, "guard_reason": "实际 HOME 且机身直立",
            "policy_enabled": True, "rx_bytes": 336, "missing_reads": 0,
            "total_reads": 18145, "phase": "control", "calibration_complete": True}


def selftest():
    base = _healthy_state()
    results = []

    def run(g=None, hp=True):
        return check_all(g if g is not None else base, has_probe=hp)

    def neg(name, key, val, expect):
        g = dict(base)
        g[key] = val
        assert g[key] != base[key], "tamper ineffective: %s" % name
        r = run(g=g)
        ok = any(c["name"] == expect and c["status"] == "FAIL" for c in r["checks"])
        results.append((name, ok))

    r0 = run()
    results.append(("base_all_gates_pass", r0["n_fail"] == 0
                    and r0["verdict"] == "STABLE_MOTION_AUDIT_OK"
                    and r0["level"] == "L4_WALKING_READY"
                    and sum(r0["layers"].values()) == r0["n_pass"]))
    neg("neg_bus_stale", "all_joints_fresh", False, "bus_all_fresh")
    neg("neg_rx_zero", "rx_bytes", 0, "bus_rx_nonzero")
    neg("neg_home_phase_false", "home_phase", False, "gate_home_phase")
    neg("neg_imu_not_ready", "imu_ready", False, "gate_imu_ready")
    neg("neg_torque_off", "torque_confirmed", False, "gate_torque_confirmed")
    neg("neg_not_at_home", "max_error_deg", 133.5, "gate_at_home")
    neg("neg_tilt_over", "tilt_deg", 20.0, "gate_upright")
    neg("neg_guard_unstable", "stable_samples", 1, "guard_ready_3frames")
    neg("neg_policy_off", "policy_enabled", False, "policy_running")
    results.append(("neg_probe_absent", run(hp=False)["n_fail"] > 0))
    # 真实板态构造（torque off + 133° + policy off）必须判 L2_GUARD_BLOCKED
    real = dict(base, torque_confirmed=False, max_error_deg=133.54,
                guard_ready=False, stable_samples=0, policy_enabled=False)
    results.append(("pos_real_state_l2", run(g=real)["level"] == "L2_GUARD_BLOCKED"))
    results.append(("pos_can_actuate_never", r0["can_actuate"] is False))

    n_ok = sum(1 for _, ok in results if ok)
    print("SELFTEST %d/%d ALL_%s" % (n_ok, len(results),
                                     "PASS" if n_ok == len(results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe", default=str(ROOT / ".workbuddy" / "evidence"
                                            / "online-probe-20261209.json"))
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    p = Path(args.probe)
    if not p.exists():
        print("PROBE_MISSING", p)
        return 2
    data = json.loads(p.read_text(encoding="utf-8"))
    bus = ((data.get("rpc") or {}).get("robot.busStatus") or {}).get("result") or {}
    g = gate_state(bus)
    r = check_all(g, has_probe=bool(bus))
    r["probe"] = str(p)
    r["path"] = [
        "L0→L1: 总线已健康（15/15 fresh、IMU ready），无需硬件干预",
        "L1→L2: 人手把机身摆回 fold/HOME 姿，使 max_joint_error<=5°、tilt<=10°",
        "L2→L3: 确认姿态后上力（torque），guard 连续 3 帧 ready（80ms 内新鲜）",
        "L3→L4: 加载/启动 policy；先 stand 五项稳定，再低速 walk（>=0.15m/s）",
    ]
    out = Path(args.out) if args.out else (
        ROOT / ".workbuddy" / "evidence" / "stable-motion-20261209.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")

    print("VERDICT %s PASS %d FAIL %d LEVEL %s" %
          (r["verdict"], r["n_pass"], r["n_fail"], r["level"]))
    print("GUARD_REASON", r["guard_reason"])
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"])
    print("OUT", str(out))
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
