#!/usr/bin/env python3
"""R17 gate 离线取证器 —— 复刻 control.43 一手源码的判据，不连板、不猜数值。

一手出处（项目内既有，2026-12-02 核实）：
  microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/
  - robotd/src/home_start.rs:5-7,100-158  5°/10°/3帧/80ms/排除嘴/倾角算法
  - robotd/src/main.rs:3481-3491,5700-5712 条件构造 + accepted:true 自动转 init
  - duck-control/src/feetech.rs:882-898   limits exclude official home angle
  - robotd/src/feetech_commissioning.rs:335-365  zero 反算 0..4095
  - duck-control/src/hd1910.rs:183-197    写增益后回读 reg50 的 P

版本边界：源码是 kissqy control.43（api 40），板上是 fanhao control.48。
判据语义来自一手源码；control.48 的 5°/10°/3帧 由 md_confirm_gate_thresholds.py
上板 grep -a 可证（文本内嵌数字），80ms/排除嘴/算法仍 UNVERIFIED 需实测触发。

用法：
  python md_gate_forensics.py --selfcheck              # 自检含负对照
  python md_gate_forensics.py --check-report FILE.json # 吃板载 home_start report 判定
  python md_gate_forensics.py --emit-contract          # 打印判据常量表

退出码：0=正常；2=自检失败；3=report 判定不 ready（供门禁串联）。
"""
import argparse
import json
import math
import sys

# ---- control.43 一手常量（home_start.rs:5-7, MOUTH_INDEX 由 model.rs 定义）----
MAX_JOINT_ERROR_DEG = 5.0
MAX_TILT_DEG = 10.0
STABLE_SAMPLES = 3
MAX_AGE_MS = 80
MOUTH_INDEX = 9            # 官方 JOINT_NAMES 顺序 [20..24,30..34,10..14] 里嘴是第 10 个
NUM_JOINTS = 15


def tilt_deg(gravity):
    """home_start.rs:115-119：acos(-z/norm)，norm∈(0.5,1.5) 才有效。"""
    x, y, z = gravity
    norm = math.sqrt(x * x + y * y + z * z)
    if not (math.isfinite(norm) and 0.5 < norm < 1.5):
        return None
    return math.degrees(math.acos(max(-1.0, min(1.0, -z / norm))))


def max_joint_error(positions, targets, exclude_mouth=True):
    """home_start.rs:100-109：14 槽（默认排除嘴）最大绝对误差，单位度。"""
    if len(positions) != NUM_JOINTS or len(targets) != NUM_JOINTS:
        return None
    largest = 0.0
    for i, (actual, target) in enumerate(zip(positions, targets)):
        if exclude_mouth and i == MOUTH_INDEX:
            continue
        if not (math.isfinite(actual) and math.isfinite(target)):
            return None
        largest = max(largest, math.degrees(abs(actual - target)))
    return largest


def core_reason(report, now_ms, age_ms=None):
    """home_start.rs:122-141 的短路判据（不含 stable 累加）。返回 (条件全过, reason)。

    抽出来给真实 busStatus 逐帧数 stable 用，避免两处复制判据导致漂移。
    """
    sensors_present = report.get("sensors_present", True)
    at_ms = report.get("at_ms", now_ms)
    effective_age = age_ms if age_ms is not None else (now_ms - at_ms)

    # refusal：先查新鲜度（home_start.rs:43-50）
    if effective_age > MAX_AGE_MS:
        return False, "反馈已过期（>80ms）"
    if not report.get("home_phase", False):
        return False, "尚未完成回 HOME，或正在卸力 / 关机"
    if not sensors_present or not report.get("all_joints_fresh", False):
        return False, "舵机反馈不完整或不新鲜"
    if not report.get("imu_ready", False):
        return False, "IMU 安装方向未确认或姿态尚未就绪"
    if not report.get("torque_confirmed", False):
        return False, "尚未确认所有关节已上力"

    err = max_joint_error(report.get("positions", []), report.get("targets", []))
    if err is None or err > MAX_JOINT_ERROR_DEG:
        return False, "关节实际位置尚未到 HOME（允许误差 5°）"

    tilt = tilt_deg(report.get("gravity", [0.0, 0.0, -1.0]))
    if tilt is None or tilt > MAX_TILT_DEG:
        return False, "机身未直立（倾斜超过 10° 或 IMU 无效）"
    return True, "实际 HOME 且机身直立"


def home_start(report, now_ms, age_ms=None):
    """复刻 Guard::observe + refusal：按源码短路顺序返回 (ready, reason)。

    report 字段：home_phase/all_joints_fresh/imu_ready/torque_confirmed,
    positions(弧度数组)/targets(弧度数组)/gravity, stable_samples,
    sensors_present(默认 True), at_ms(默认 now_ms)。
    """
    ok, reason = core_reason(report, now_ms, age_ms)
    if not ok:
        return False, reason
    stable = int(report.get("stable_samples", 0))
    if stable < STABLE_SAMPLES:
        return False, "正在确认实际 HOME 和直立姿态（连续 3 帧）"
    return True, reason


def enable_verdict(gate_ready, accepted, toggle=False):
    """复刻 IPC 语义：toggle 被拒时自动 request_init 并回 accepted:true。

    返回 (是否进入保持, 说明)。这是「accepted:true 却没站立」的源码级解释。
    """
    if gate_ready:
        return True, "gate 通过，进入保持"
    if toggle and accepted:
        return False, "accepted:true 但实际是自动回 HOME，策略保持关闭；到位后需再次按 Start"
    return False, "gate 拒绝，accepted:false"


def limits_include_home(min_rad, max_rad, home_rad):
    """feetech.rs:888-898：min<max 有限且 home∈[min,max]，否则拒绝。"""
    vals = (min_rad, max_rad, home_rad)
    if not all(math.isfinite(v) for v in vals) or min_rad >= max_rad:
        return False
    return min_rad <= home_rad <= max_rad


def calc_zero_in_range(position_raw, direction, angle_deg):
    """commissioning.rs:353-359：zero = raw − dir×angle/360×4096，须 ∈[0,4095]。"""
    if direction not in (-1, 1):
        return False
    zero = float(position_raw) - direction * angle_deg / 360.0 * 4096.0
    return 0.0 <= zero <= 4095.0


def gains_match(readback, expected):
    """hd1910.rs:183-197：回读 reg50 的 P 与期望逐项相等，否则拒绝上力。"""
    if not readback or len(readback) != len(expected):
        return False
    return all(readback.get(k) == v for k, v in expected.items())


# duck-control/src/model.rs:284-288 —— 诊断口径 HOME；运动 HOME 由 export contract 加载。
# 板上 control.48 实际使用哪套 HOME 仍 UNVERIFIED，可用 --home-angles 覆盖。
DEFAULT_HOME_RAD = [0.0, -0.0873, -0.4579, -0.0049, 0.453, 0.3491, 0.3491,
                    0.0, 0.0, 0.0, 0.0, 0.0873, 0.4579, 0.0049, -0.453]


def map_busstatus(bus, monitor=None, home_angles=None):
    """把真实 robot.busStatus 映射成 gate report 字段 + 未验证字段列表。

    一手字段路径（kissqy control.43，板上 control.48 待只读确认）：
      robotd/src/raw_stream.rs:130-148   busStatus = metadata + dynamic，native 为快照
      duck-control/src/feetech_snapshot.rs:17-25,99-118  metadata.imu_mount_verified / dynamic 标志
      robotd/src/main.rs:3481-3491   四个 Conditions 的真实构造
    注意：home_start 比较的 targets 是 deployment::home() 的 HOME 绝对角，
    **不是** monitor 帧里的策略 targets；用错会造出假绿。
    """
    unverified = []
    r = {}
    if not isinstance(bus, dict):
        return r, ["busStatus"]
    n = bus.get("native") if isinstance(bus.get("native"), dict) else {}
    meta = n.get("metadata") if isinstance(n.get("metadata"), dict) else {}

    mode, phase = bus.get("mode"), bus.get("phase")
    if isinstance(mode, str) and isinstance(phase, str):
        r["home_phase"] = (mode == "motion" and phase == "control")
        r["_home_phase_source"] = "busStatus.mode/phase (近似；源码为 bringup Ready && !limp && !powered_off)"
    else:
        unverified.append("home_phase")

    if isinstance(n.get("all_joints_fresh"), bool):
        r["all_joints_fresh"] = n["all_joints_fresh"]
    else:
        unverified.append("all_joints_fresh")

    imu_ok = n.get("imu_ready")
    mount_ok = meta.get("imu_mount_verified", n.get("imu_mount_verified"))
    if isinstance(imu_ok, bool) and isinstance(mount_ok, bool):
        r["imu_ready"] = imu_ok and mount_ok
    else:
        unverified.append("imu_ready")

    torque = n.get("torque_state_confirmed")
    held = n.get("held_joint_ids")
    if torque in (True, False) and isinstance(held, list):
        r["torque_confirmed"] = (torque is True and len(held) == 0)
    else:
        unverified.append("torque_confirmed")

    joints = n.get("joints")
    r["sensors_present"] = isinstance(joints, list) and len(joints) >= NUM_JOINTS
    if not r["sensors_present"]:
        unverified.append("sensors_present")

    angles = home_angles if home_angles is not None else DEFAULT_HOME_RAD
    if (isinstance(angles, list) and len(angles) == NUM_JOINTS
            and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                    and math.isfinite(v) for v in angles)):
        r["targets"] = list(map(float, angles))
        r["_home_source"] = ("explicit --home-angles" if home_angles is not None
                             else "diagnostic default (model.rs:284)")
    else:
        unverified.append("targets")

    if isinstance(monitor, dict):
        pos = monitor.get("joints")
        safety = monitor.get("safety") if isinstance(monitor.get("safety"), dict) else {}
        gravity = safety.get("gravity")
        if (isinstance(pos, list) and len(pos) == NUM_JOINTS
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        and math.isfinite(v) for v in pos)):
            r["positions"] = list(map(float, pos))
        else:
            unverified.append("positions")
        if (isinstance(gravity, list) and len(gravity) == 3
                and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                        and math.isfinite(v) for v in gravity)):
            r["gravity"] = list(map(float, gravity))
        else:
            unverified.append("gravity")
    else:
        unverified.extend(("positions", "gravity"))
    return r, unverified


def stable_from_rows(rows, monitor_rows, home_angles=None):
    """home_start.rs:143-155：全条件通过才 +1；间隔 >80ms 或任一失败清零。"""
    stable = 0
    last_good = None
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or row.get("status") != "OK":
            stable, last_good = 0, None
            continue
        monitor = monitor_rows[i] if i < len(monitor_rows) else None
        report, unverified = map_busstatus(row.get("result"), monitor, home_angles)
        if unverified:
            stable, last_good = 0, None
            continue
        raw_at = row.get("at_epoch")
        at_ms = float(raw_at) * 1000.0 if isinstance(raw_at, (int, float)) else 0.0
        ok, _ = core_reason(report, at_ms, age_ms=0.0)
        if ok:
            if last_good is None or (at_ms - last_good) > MAX_AGE_MS:
                stable = 0
            stable = min(stable + 1, STABLE_SAMPLES)
            last_good = at_ms
        else:
            stable, last_good = 0, None
    return stable


def _base_report():
    return {
        "home_phase": True,
        "all_joints_fresh": True,
        "imu_ready": True,
        "torque_confirmed": True,
        "positions": [0.0] * NUM_JOINTS,
        "targets": [0.0] * NUM_JOINTS,
        "gravity": [0.0, 0.0, -1.0],
        "stable_samples": STABLE_SAMPLES,
        "sensors_present": True,
        "at_ms": 0,
    }


def selfcheck():
    checks = []

    def ck(name, got, want):
        ok = got == want
        checks.append((name, ok, got, want))

    # --- 正例 ---
    ck("pos_home_ready", home_start(_base_report(), 50)[0], True)
    ck("pos_tilt_9deg", tilt_deg([0.0, 0.1564, -0.9877]) <= MAX_TILT_DEG, True)
    ck("pos_limits_home", limits_include_home(-0.5, 0.5, 0.0), True)
    ck("pos_zero_ok", calc_zero_in_range(2048, -1, 0.0), True)
    ck("pos_gains_ok", gains_match({20: 5, 21: 5}, {20: 5, 21: 5}), True)

    # --- 负对照：改坏必须变红 ---
    r = _base_report(); r["positions"][0] = math.radians(5.1)
    ck("neg_joint_5.1deg", home_start(r, 50)[0], False)
    r = _base_report(); r["positions"][0] = math.radians(4.9)
    ck("pos_joint_4.9deg", home_start(r, 50)[0], True)
    # 10.5° 的精确重力分量：tilt=10.5° > 10° 阈值，必须拒绝
    _a = math.radians(10.5)
    r = _base_report(); r["gravity"] = [0.0, math.sin(_a), -math.cos(_a)]
    ck("neg_tilt_10.5deg", home_start(r, 50)[0], False)
    r = _base_report(); r["stable_samples"] = 2
    ck("neg_stable_2frames", home_start(r, 50)[0], False)
    ck("neg_age_81ms", home_start(_base_report(), 81)[0], False)
    r = _base_report(); r["torque_confirmed"] = False
    ck("neg_torque_off", home_start(r, 50)[0], False)
    r = _base_report(); r["imu_ready"] = False
    ck("neg_imu_not_ready", home_start(r, 50)[0], False)
    r = _base_report(); r["home_phase"] = False
    ck("neg_not_home_phase", home_start(r, 50)[0], False)
    r = _base_report(); r["sensors_present"] = False
    ck("neg_no_sensors", home_start(r, 50)[0], False)
    # 嘴不参与 HOME：把嘴偏 90° 仍应 ready
    r = _base_report(); r["positions"][MOUTH_INDEX] = math.radians(90)
    ck("pos_mouth_excluded", home_start(r, 50)[0], True)
    # 若把嘴算进去就变红 = 负对照
    err_with_mouth = max_joint_error(r["positions"], r["targets"], exclude_mouth=False)
    ck("neg_mouth_would_fail", err_with_mouth > MAX_JOINT_ERROR_DEG, True)
    # 非法重力必须不 ready
    r = _base_report(); r["gravity"] = [0.0, 0.0, 0.0]
    ck("neg_zero_gravity", home_start(r, 50)[0], False)
    # limits / zero / gains 负对照
    ck("neg_limits_exclude_home", limits_include_home(0.1, 0.5, 0.0), False)
    # raw=100, dir=-1, angle=-90° → zero=-924 < 0，必须拒绝
    ck("neg_zero_outside", calc_zero_in_range(100, -1, -90.0), False)
    ck("neg_direction_bad", calc_zero_in_range(2048, 2, 0.0), False)
    ck("neg_gains_mismatch", gains_match({20: 32, 21: 40}, {20: 5, 21: 20}), False)
    ck("neg_gains_missing", gains_match({20: 5}, {20: 5, 21: 5}), False)
    # accepted:true 语义
    ck("pos_toggle_accepted_not_engaged", enable_verdict(False, True, toggle=True)[0], False)
    ck("neg_gate_ready_engaged", enable_verdict(True, True, toggle=True)[0], True)
    ck("neg_plain_accepted_false", enable_verdict(False, False)[0], False)
    ck("pos_refusal_reason", "自动回 HOME" in enable_verdict(False, True, toggle=True)[1], True)

    # --- 真实 busStatus 映射（一手字段路径）---
    def mock_bus():
        return {"mode": "motion", "phase": "control", "native": {
            "metadata": {"imu_mount_verified": True},
            "all_joints_fresh": True, "imu_ready": True,
            "torque_state_confirmed": True, "held_joint_ids": [],
            "joints": [{"id": i} for i in range(NUM_JOINTS)]}}

    def mock_monitor():
        # targets 是策略输出（全 0），故意与 HOME 不同：取证器若用错字段就会红
        return {"joints": list(DEFAULT_HOME_RAD), "targets": [0.0] * NUM_JOINTS,
                "safety": {"gravity": [0.0, 0.0, -1.0]}}

    mb, mm = mock_bus(), mock_monitor()
    mapped, unv = map_busstatus(mb, mm)
    ck("pos_bus_map_no_unverified", unv, [])
    ck("pos_bus_map_ready", core_reason(mapped, 0)[0], True)
    ck("neg_monitor_targets_not_used", mapped["targets"] == DEFAULT_HOME_RAD, True)
    bad = mock_bus(); del bad["native"]["imu_ready"]
    ck("neg_bus_missing_imu", "imu_ready" in map_busstatus(bad, mm)[1], True)
    bad = mock_bus(); bad["native"]["metadata"]["imu_mount_verified"] = False
    ck("neg_mount_unverified", map_busstatus(bad, mm)[0]["imu_ready"], False)
    bad = mock_bus(); bad["native"]["held_joint_ids"] = [22]
    ck("neg_held_joint", map_busstatus(bad, mm)[0]["torque_confirmed"], False)
    bad = mock_bus(); bad["native"]["torque_state_confirmed"] = None
    ck("neg_torque_unknown", "torque_confirmed" in map_busstatus(bad, mm)[1], True)
    bad = mock_bus(); bad["mode"] = "commissioning"
    ck("neg_wrong_mode", map_busstatus(bad, mm)[0]["home_phase"], False)
    bad = mock_bus(); bad["native"] = None
    ck("neg_no_native", "all_joints_fresh" in map_busstatus(bad, mm)[1], True)

    rows = [{"seq": i, "status": "OK", "at_epoch": 1000.0 + i * 0.05,
             "result": mock_bus()} for i in range(4)]
    monitors = [mock_monitor() for _ in rows]
    ck("pos_stable_3frames", stable_from_rows(rows, monitors) >= STABLE_SAMPLES, True)
    broken = list(rows); broken[1] = {**broken[1], "status": "RPC_ERROR"}
    ck("neg_stable_reset_on_bad", stable_from_rows(broken, monitors) < STABLE_SAMPLES, True)
    gapped = [{"seq": i, "status": "OK", "at_epoch": 1000.0 + i * 0.2,
               "result": mock_bus()} for i in range(4)]
    ck("neg_stable_reset_on_gap", stable_from_rows(gapped, monitors) < STABLE_SAMPLES, True)

    print(f"--- SELFCHECK md_gate_forensics ---")
    for name, ok, got, want in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:28s} got={got} want={want}")
    bad = [n for n, ok, _g, _w in checks if not ok]
    print(f"SELFCHECK {len(checks) - len(bad)}/{len(checks)} " + ("ALL_PASS" if not bad else "FAILED"))
    return 0 if not bad else 2


def main():
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--check-report")
    ap.add_argument("--from-busstatus", help="md_capture_busstatus.py 的 NDJSON 输出")
    ap.add_argument("--monitor", help="同批 robotctl monitor 帧（取 joints/gravity）")
    ap.add_argument("--home-angles", help="可选：板上 export contract 的 HOME 角 JSON 数组")
    ap.add_argument("--emit-contract", action="store_true")
    args = ap.parse_args()

    if args.selfcheck:
        return selfcheck()

    if args.emit_contract:
        print(json.dumps({
            "source": "kissqy control.43 @ c32a65c (api 40)",
            "board_version": "fanhao control.48 (UNVERIFIED same thresholds)",
            "max_joint_error_deg": MAX_JOINT_ERROR_DEG,
            "max_tilt_deg": MAX_TILT_DEG,
            "stable_samples": STABLE_SAMPLES,
            "max_age_ms": MAX_AGE_MS,
            "excluded_joint_index": MOUTH_INDEX,
            "tilt_formula": "acos(-z / |g|), |g| in (0.5, 1.5)",
        }, ensure_ascii=False, indent=2))
        return 0

    if args.check_report:
        with open(args.check_report, encoding="utf-8") as f:
            report = json.load(f)
        ready, reason = home_start(report, now_ms=report.get("now_ms", 50))
        engaged, detail = enable_verdict(
            ready, report.get("accepted", False), toggle=report.get("toggle", False)
        )
        print(json.dumps({
            "gate_ready": ready,
            "gate_reason": reason,
            "actually_engaged": engaged,
            "enable_detail": detail,
            "board_version": "control.48 UNVERIFIED — 以板上只读回读为准",
        }, ensure_ascii=False, indent=2))
        return 0 if engaged else 3

    if args.from_busstatus:
        rows = []
        with open(args.from_busstatus, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        monitors = []
        if args.monitor:
            with open(args.monitor, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(obj, dict) and "joints" in obj:
                            monitors.append(obj)
        home_angles = None
        if args.home_angles:
            with open(args.home_angles, encoding="utf-8") as f:
                home_angles = json.load(f)
        if not rows:
            print("NO_BUSSTATUS_ROWS", file=sys.stderr)
            return 2
        monitors = monitors[-len(rows):]
        stable = stable_from_rows(rows, monitors, home_angles)
        last = next((r for r in reversed(rows) if r.get("status") == "OK"), rows[-1])
        report, unverified = map_busstatus(last.get("result"),
                                           monitors[-1] if monitors else None,
                                           home_angles)
        report["stable_samples"] = stable
        result = {"source": "robot.busStatus (read-only)", "samples": len(rows),
                  "stable_samples": stable, "home_source": report.get("_home_source"),
                  "home_phase_source": report.get("_home_phase_source"),
                  "unverified": unverified,
                  "board_version": "control.48: 5°/10°/3帧 需 md_confirm_gate_thresholds 上板确认；80ms/排除嘴 UNVERIFIED"}
        if unverified:
            result["verdict"] = "UNVERIFIED"
            result["reason"] = "缺字段不做假判：" + ", ".join(unverified)
        else:
            ready, reason = home_start(report, now_ms=0, age_ms=0.0)
            engaged, detail = enable_verdict(ready, False, toggle=False)
            result.update({"verdict": "PASS" if ready else "FAIL", "gate_ready": ready,
                           "gate_reason": reason, "enable_detail": detail})
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["verdict"] == "PASS" else 3

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
