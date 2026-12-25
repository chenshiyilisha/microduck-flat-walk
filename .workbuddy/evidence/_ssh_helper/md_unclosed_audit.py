#!/usr/bin/env python3
"""Read-only audit of MicroDuck unclosed items and their evidence-based closure paths.

One command answers: what is still unclosed, which layer blocks it (hardware/power,
posture classification, policy weights, training, human action), and the exact next
command. It also reproduces `robotd/src/posture.rs::classify` offline against the
exact alpha MJCF the daemon uses, so "why did the gait take over from the seat" is
measurable rather than guessed.

Read-only by construction: no RPC writes, no service control, no GPU use, no board
files modified. stdlib + numpy + mujoco on host; board side uses stdlib-only code.
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parents[2]
MJCF = HERE.parent / "b-control69-65d-20261223" / "kinematics" / "assets" / "alpha" / "robot_walk.xml"
EVIDENCE = HERE.parent
HELPERS = HERE

# Exact constants from robotd/src/posture.rs:27-34 and kinematics/src/lib.rs:135.
LYING_TILT_DEG = 45.0
SEATED_BELOW = 0.5
STANDING_ABOVE = 0.8
TRUNK_HEIGHT_M = 0.12

# fanhao HOME14 (flattened feet); wire order minus mouth (index 9).
HOME14 = {
    "left_hip_yaw": 0.0, "left_hip_roll": -0.0873, "left_hip_pitch": -0.4579,
    "left_knee": -0.0049, "left_ankle": 0.453,
    "neck_pitch": 0.3491, "head_pitch": 0.3491, "head_yaw": 0.0, "head_roll": 0.0,
    "right_hip_yaw": 0.0, "right_hip_roll": 0.0873, "right_hip_pitch": 0.4579,
    "right_knee": 0.0049, "right_ankle": -0.453,
}
# main.rs:7440 SEAT_POSITION + HOME neck/head.
SEAT15 = [0.0, 0.0, -0.4079, 1.35, 0.0,
          0.3491, 0.3491, 0.0, 0.0, 0.0,
          0.0, 0.0, 0.4079, -1.35, 0.0]


def load_mujoco():
    import mujoco  # noqa: F401
    import numpy as np
    return mujoco, np


def _qrot(q, v, np):
    """Rotate vector v by scalar-first quaternion q (posture.rs:84-88)."""
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n <= 0:
        raise ValueError("ZERO_QUAT")
    w, x, y, z = w / n, x / n, y / n, z / n
    # Standard Hamilton rotation matrix (matches kinematics::Quat::rotate).
    r = np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ], dtype=float)
    return r @ np.asarray(v, dtype=float)


def classify_posture(joints15, quat, mjcf=MJCF):
    """Exact offline reproduction of robotd/src/posture.rs:59-105.

    joints15: 15 wire-order angles (mouth at index 9).
    quat: scalar-first [w, x, y, z] trunk->world attitude from robot.state.imu.quat.
    """
    mujoco, np = load_mujoco()
    m = mujoco.MjModel.from_xml_path(str(mjcf))
    d = mujoco.MjData(m)
    names = [m.joint(i).name for i in range(m.njnt) if m.jnt_type[i] != 0]
    j14 = list(joints15[:9]) + list(joints15[10:])
    q = np.zeros(m.nq)
    q[3:7] = [1, 0, 0, 0]
    for n, v in zip(names, j14):
        q[m.jnt_qposadr[m.joint(n).id]] = float(v)
    d.qpos[:] = q
    mujoco.mj_kinematics(m, d)
    left = np.asarray(d.site("left_foot").xpos, dtype=float)
    right = np.asarray(d.site("right_foot").xpos, dtype=float)
    feet = (left + right) / 2.0
    height = -_qrot(quat, feet, np)[2]
    up = _qrot(quat, [0.0, 0.0, 1.0], np)
    tilt_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(up[2])))))
    height_ratio = float(height) / TRUNK_HEIGHT_M
    if tilt_deg > LYING_TILT_DEG:
        posture = "Lying"
    elif height_ratio < SEATED_BELOW:
        posture = "Seated"
    elif height_ratio > STANDING_ABOVE:
        posture = "Standing"
    else:
        posture = "Unsure"
    return {"posture": posture, "height_ratio": round(height_ratio, 4),
            "tilt_deg": round(tilt_deg, 3), "feet_trunk_m": [round(float(x), 5) for x in feet]}


# Evidence-based closure ledger. status is recomputed from live/local evidence below.
ITEMS = [
    {"id": "A", "name": "坐姿→直立 / 抬头探索",
     "source": "main.rs:1076-1084,4062-4078,5205,5376,5436; control.rs:678-740,860-895; posture.rs:59-105; home_start.rs:107-165",
     "blocker": "供电硬门已开(换电池后 8.06V)，但静坐卸力态 home_start_guard.ready=false（对比 deployment::home() 关节误差 169.33°、tilt 16.94°）; 在役 sitstand=43e1d3ea 仅 sit 100%/rise 0%; main.rs:7460 ramp_target 坐姿只回 SEAT_POSITION、control.rs:678 sit_toggle 起身靠 sitstand 网络; calibrationHead 要 upright HOME (CALIB_HEAD_REQUIRES_UPRIGHT_HOME)",
     "close": "①已满足：稳定供电 + init ramp 到 SEAT_POSITION 且 posture::classify=Seated（注意错误130：蹲下坐姿卸力态禁止盲发 robot.init）②HD-1910 65D sitstand 定版上板(rise+sit 双达标，D 项 S4f 倾角门是排队中的单变量修复) ③robot.do sit_toggle → 直立 HOME → calibrationHead 抬头",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_body_cli.py sense"},
    {"id": "B", "name": "起身 N≥10 / 坐后倒 v3 探针(ID30)",
     "source": "probe_sit_backfall_id30.py:173-200; S2 5999 rise 90.6-100%; 坐后倒ID30真因报告",
     "blocker": "板端 v3 探针已部署(sha fa31d141…)且 11/11 自检；--check-gate 6 条前置已收敛到仅剩 1 条 NO_APPROVED_SITSTAND_SHA（tilt 17.08°<=25、ID30 五字段齐全 gap/load=0、head_imu gz=0.8313、autonomous off、在役 65d-43e1d3ea2418189e 且 rise=0%）；预注册签发门 md_sitstand_approval.py 12/12 正确拒绝 S4e；真机 N≥10 未做",
     "close": "两步分治：①D 项 S4f 削 31.29° 前倾静止奖励(不宣称 rise 改善)；②S4g 唯一变量 MICRODUCK_SITSTAND_RISE_SPEED_START_ITER=2000 延后 rise_speed 发现期运动税(11/11)，直取 rise standing>=70% 且 7 项 G5 门全过；再用 md_sitstand_approval.py --board-check 签发 approved_sha 写入 robotd.toml → probe_sit_backfall_id30.py --check-gate → --run N; 起身 N≥10 用 S3v9/S3v10 判决后的 walk 槽候选",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_s4g_rise_discovery.py --selftest"},
    {"id": "C", "name": "S3v9 判决 → S3v10 官方 v8 成对配方迭代",
     "source": "md_s3v9_verdict.py; md_s3v10_wide_spawns.py; s3v9_verdict.json; s3v10_verdict.json; official docs/velstand_policy.md:234-248",
     "blocker": "S3v9 G5 68.23%/min 9.38% 但 handoff min 0.0%（home face-up 100% never_rose / 100% handoff）；--handoff-s 4.0 仍 0% 排除接管过早；根因=遮蔽教师 face-up 天花板 15.62%（不遮蔽 93.75%），官方 v8 是遮蔽教师+WIDE_SPAWNS 成对，本板只开了前一半",
     "close": "单变量 MICRODUCK_ENABLE_WIDE_SPAWNS=1（so3_prob=0.25 + sit_prob=0.05，其余同 S3v9）1024×2000 → G4 → G5 → handoff 2.0 判决；s3v10_rec_min≥50 且均值>S3v9 才进入真机评估门",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_s3v10_wide_spawns.py --selftest"},
    {"id": "D", "name": "S4f posture_stillness 倾角门",
     "source": "mdp.py:6837-6873,7123; docs/active/microduck-继续研究-起身前倾梯度分解与已卸力坐姿守卫-2026-12-25.md",
     "blocker": "tilt_full=25°/tilt_zero=60° 给 31.29° 静态前倾发 0.9555 静止奖励峰值; 候选 15/35 单变量训练链已就位但未训练验证；C 项 S3v10 占 GPU 优先",
     "close": "MICRODUCK_S4F_STILLNESS_TILT=15.0:35.0（默认25:60逐位不变，仅改 posture_stillness），1024×2000 从零重训 + 同仪器 sitstand_bench.py G5 对照 + 预注册 7 项 fail-closed 门（md_s4f_stillness_train.py）。仅削前倾静止，不含 rise 达标门；rise 0% 由 S4g 单独处理",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_s4f_stillness_train.py --selftest"},
    {"id": "E", "name": "侧倒自扶正 / 仰躺翻身与头顶地起身分离",
     "source": "官方 mdp.py upright_linear 平坦; HUMANUP RSS2025; struggle3《11000轮倒地老师》; docs/active/microduck-仰躺翻身头顶地起身查资料与优化方案-2026-12-23.md",
     "blocker": "face_up 训练分布 OOD; roll_hd1910_823g_10000 是前滚翻非侧滚; fanhao 库无手写侧滚; 本板 MJCF 头部无地面碰撞几何故 head_floor 恒假",
     "close": "两阶段分离：Stage-1 先翻身脱仰躺（tilt>45° 且 body+X 世界Z<=0 或 |body+Y 世界Z|>=sin45°，不依赖 head_floor；判据 md_roll_getup_split.py 20/20），Stage-2 再进入头顶地/起身；骨架用 md_recovery_course.py 14×32 本板无自碰撞姿态库 + 四方向独立晋升；S3v9 同仪器证据 仰躺 0/56.25%→俯卧 96.88/93.75%",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_roll_getup_split.py --selftest"},
    {"id": "F", "name": "供电抗塌 / 阈值标定 / CPU 热降级（零硬件改动口径）",
     "source": "robotd/src/main.rs:5504-5505; control.rs:763,994-995; robotd-params/src/lib.rs:3430-3431,6601-6602; duck-control/src/feetech.rs D0 torque_limit=1000; md_safety_guard.py; replica/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md §2",
     "blocker": "软件侧三层约束已核实并在役（固件 D0 torque_limit=1000 / action_scale=0.7 + voltage_adapt 电压补偿 / 四源 OR 守护 WARN_V=7.30 实测校准）；不可闭合的证据上限：路径阻抗与几十 ms 瞬态塌压仍需示波器，硬件不动则永远 UNMEASURED，不得宣称物理塌压已解决",
     "close": "按现有硬件闭合软件侧：md_power_soft_profile.py 固化并复算三层约束（13/13），md_safety_guard.py WARN_V 7.50→7.30 基于 256 帧静置 EMA 7.3871-7.4482V 校准并已上板 sha 回读；硬触发 7.20/恢复 7.40 不变。voltage_adapt 是电压补偿非降额，禁当保护。硬件 A/B/C/D 与示波器仅作未测上限保留",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_power_soft_profile.py --board-read"},
    {"id": "G", "name": "ToF 物理执行闭环",
     "source": "md_realtime_intent_consumer.py:295-301; md_perception_decision_bridge.py:127-159; 15Hz 实时决策闭环报告 §6",
     "blocker": "板端一手 9 条件 gate_ok 实测仅剩 autonomous=false（硬边界）与 homed=false（等同 A 项）；fallen=false、move_source=null+deadman（不再误报 fallen_unknown_or_true / pad_driving）、MOUNT 已校准、policy_enabled=true 均已满足；ring_* 未采样不判为板端故障",
     "close": "先闭合 A 项使 homed=true 且姿态可控；autonomous=false 为 NOT_SHIPPABLE 硬边界永不放开，--emit 需 --approve + gate_ok 才发官方 notify；按物理门 runbook 单变量评估",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_board_gate_preflight.py"},
    {"id": "H", "name": "boot-recovery-net 防变砖",
     "source": "official docs/design/boot-recovery-net.md; restart-order.md; updater-design.md",
     "blocker": "频繁刷板靠人工备份回滚; 无 boot 级自动回 golden",
     "close": "已落地 md_boot_recovery_net.py（md-boot-check/rescue + timer + golden=4d318e58 + rescued 循环保护 + 刷板链接入），auto_rollback=false 默认只告警",
     "cmd": "python .workbuddy/evidence/_ssh_helper/md_boot_recovery_net.py --check"},
    {"id": "I", "name": "PS5 配对 / App 活体 / 物理门",
     "source": "replica/docs/HD1910-20261013-夜 §1.2; docs/active/microduck-PS5-DualSense本板适配与上板只读测试卡-2026-12-24.md",
     "blocker": "需人按 Create+PS 与物理确认; 属外部依赖; charlse 网页控制台 ws://IP:8766/ws 在板端实测无监听(仅 8080/8443)",
     "close": "btmgmt bondable on → pair → trust → 立即 connect；App 活体与物理门留人工，不移植 8766 控制台",
     "cmd": "（需人参与）"},
]


def _run_board(py):
    import base64
    import md_body_explore_fetch as f
    b = base64.b64encode(py.encode("utf-8")).decode("ascii")
    cli = f.connect()
    try:
        rc, o, e = f.run(cli, "echo %s | base64 -d | python3 -" % b, timeout=50)
        if rc != 0:
            raise RuntimeError("BOARD_RC=%s %s" % (rc, e[:200]))
        return json.loads(o.strip().splitlines()[-1])
    finally:
        cli.close()


def board_snapshot():
    py = r'''
import sys, json
sys.path.insert(0, "/usr/local/lib/md-perception-ring")
import md_body_control as bc
bus = bc.rpc("robot.busStatus").get("result") or {}
h = bc.rpc("robot.health").get("result") or {}
pol = bc.rpc("robot.policies").get("result") or {}
fs = bc.state_frames(2, 0.5)
st = fs[-1] if fs else {}
try:
    guard = json.load(open("/tmp/md_safety_guard.json", encoding="utf-8"))
except Exception:
    guard = None
print(json.dumps({"joints": st.get("joints"), "imu": st.get("imu"),
                  "policy": st.get("policy"), "safety": st.get("safety"),
                  "bus": {"home_start_guard": bus.get("home_start_guard"),
                          "policy_enabled": bus.get("policy_enabled"),
                          "mode": bus.get("mode"),
                          "sitting": bus.get("sitting"),
                          "action_scale": bus.get("action_scale"),
                          "voltage_adapt": bus.get("voltage_adapt"),
                          "nominal_voltage": bus.get("nominal_voltage"),
                          "voltage_scale_mult": bus.get("voltage_scale_mult"),
                          "native_current_available": (bus.get("native") or {}).get("current_available"),
                          "native_gain_mode": (bus.get("native") or {}).get("gain_mode")},
                  "health": h, "policies": pol, "guard": guard}, ensure_ascii=False))
'''
    return _run_board(py)


def local_status():
    st_path = EVIDENCE / "official_s3v9_optimal_teacher_state.json"
    state = json.loads(st_path.read_text(encoding="utf-8")) if st_path.is_file() else {}
    s3v9_onnx = list(EVIDENCE.glob("official_s3v9*1999.onnx"))
    g5_log = EVIDENCE / "official_train_logs" / "g5_bench_s3v9_vs_s3v8.log"
    handoff = EVIDENCE / "handoff_gate_20261225.json"
    vp = EVIDENCE / "s3v9_verdict.json"
    st10 = EVIDENCE / "official_s3v10_wide_spawns_state.json"
    s10 = json.loads(st10.read_text(encoding="utf-8")) if st10.is_file() else {}
    vp10 = EVIDENCE / "s3v10_verdict.json"
    return {"s3v9_state": state.get("status"),
            "s3v9_onnx_ready": bool(s3v9_onnx),
            "g5_log_exists": g5_log.is_file(),
            "handoff_exists": handoff.is_file(),
            "verdict_json_exists": vp.is_file(),
            "verdict": json.loads(vp.read_text(encoding="utf-8")) if vp.is_file() else None,
            "s3v10_state": s10.get("status"),
            "s3v10_verdict": json.loads(vp10.read_text(encoding="utf-8")) if vp10.is_file() else None}


def derive_status(items, board, local):
    h = (board or {}).get("health") or {}
    volts = (h.get("battery") or {}).get("volts")
    guard = (board or {}).get("guard") or {}
    hsg = ((board or {}).get("bus") or {}).get("home_start_guard") or {}
    slots = {s["slot"]: s.get("path") for s in ((board or {}).get("policies") or {}).get("slots", [])}
    sit = slots.get("sitstand") or ""
    by_id = {}
    by_id["A"] = "BLOCKED" if not hsg.get("ready") else "READY_TO_RUN"
    by_id["B"] = "BLOCKED" if "43e1d3ea" in sit else "READY_TO_RUN"
    verdict = (local.get("verdict") or {}).get("judge") or {}
    vname = verdict.get("verdict")
    v10 = (local.get("s3v10_verdict") or {}).get("verdict")
    by_id["C"] = ("RUNNING" if local.get("s3v10_state") == "S3V10_RUNNING"
                  or local["s3v9_state"] == "S3V9_RUNNING" else
                  "READY_TO_RUN" if v10 == "READY_FOR_BOARD_EVAL" else
                  "CLOSED" if vname == "PASS" else
                  "NEEDS_ITERATION" if vname or v10 else
                  "READY_TO_RUN" if local["s3v9_state"] and not local["verdict_json_exists"] else
                  "BLOCKED")
    by_id["D"] = ("BLOCKED" if local["s3v9_state"] == "S3V9_RUNNING"
                  or local.get("s3v10_state") == "S3V10_RUNNING"
                  or by_id["C"] == "NEEDS_ITERATION" else "READY_TO_RUN")
    by_id["E"] = "BLOCKED"
    bus = (board or {}).get("bus") or {}
    warn_v = (guard.get("thresholds") or {}).get("warn_v")
    sw_stack_ok = (warn_v == 7.30 and guard.get("verdict") == "IDLE"
                   and bus.get("voltage_adapt") is True
                   and bus.get("action_scale") == 0.7
                   and bus.get("native_current_available") is False)
    power_gate_open = isinstance(volts, (int, float)) and volts > 7.20
    by_id["F"] = "CLOSED_SOFTWARE" if (sw_stack_ok and power_gate_open) else "BLOCKED"
    by_id["G"] = "BLOCKED"
    br = local.get("boot_recovery") or {}
    by_id["H"] = "CLOSED" if (br.get("md_boot_check_installed")
                              and br.get("fanhao_golden_published")) else "BLOCKED"
    by_id["I"] = "BLOCKED"
    for it in items:
        it["status"] = by_id[it["id"]]
    return {"volts": volts, "guard_verdict": guard.get("verdict"),
            "f_software_closed": bool(sw_stack_ok),
            "power_gate_open": bool(power_gate_open),
            "f_block_note": ("软件侧三层约束已在役且 WARN_V=7.30 标定完成；当前电压低于 7.20V 硬门，"
                             "审计按 fail-closed 退 BLOCKED（禁止物理上力试探）") if not power_gate_open else None,
            "hsg_ready": hsg.get("ready"), "hsg_reason": hsg.get("reason"),
            "hsg_tilt_deg": hsg.get("tilt_deg"),
            "hsg_max_joint_error_deg": hsg.get("max_joint_error_deg"),
            "sitstand_slot": sit}


def selftest():
    checks = []
    ck = lambda name, ok: checks.append({"name": name, "ok": bool(ok)})
    ck("mjcf_exists", MJCF.is_file())
    home15 = [HOME14.get(n, 0.0) for n in (
        "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
        "neck_pitch", "head_pitch", "head_yaw", "head_roll", 0.0,
        "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle")]
    r_home = classify_posture(home15, [1.0, 0.0, 0.0, 0.0])
    ck("home_reads_standing_97pct", r_home["posture"] == "Standing"
       and 0.90 <= r_home["height_ratio"] <= 1.05)
    r_seat = classify_posture(SEAT15, [1.0, 0.0, 0.0, 0.0])
    ck("seat_reads_seated", r_seat["posture"] == "Seated"
       and r_seat["height_ratio"] < SEATED_BELOW)
    # 90 deg pitch about x: upright vector rotates to horizontal -> Lying.
    c90 = math.cos(math.radians(45.0))
    r_lying = classify_posture(home15, [c90, c90, 0.0, 0.0])
    ck("side_lying_rejected", r_lying["posture"] == "Lying")
    # Negative control: half-way between seat and standing must be Unsure, never Seated.
    mid = [(a + b) / 2.0 for a, b in zip(home15, SEAT15)]
    r_mid = classify_posture(mid, [1.0, 0.0, 0.0, 0.0])
    ck("unsure_not_mistaken_for_seated", r_mid["posture"] in ("Unsure", "Standing")
       and r_mid["posture"] != "Seated")
    ck("thresholds_match_posture_rs", (LYING_TILT_DEG, SEATED_BELOW, STANDING_ABOVE)
       == (45.0, 0.5, 0.8))
    ck("all_items_have_evidence", all(i.get("source") and i.get("close") for i in ITEMS))
    import inspect
    exec_src = inspect.getsource(_run_board) + inspect.getsource(board_snapshot)
    write_calls = ('rpc("robot.init"', 'rpc("robot.relax"', 'rpc("robot.enable"',
                   'rpc("robot.autonomous"', 'rpc("loadPolicy"', 'rpc("robot.do"')
    ck("read_only_no_board_write", all(tok not in exec_src for tok in write_calls))
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def main():
    ap = argparse.ArgumentParser(description="Read-only unclosed-items audit")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--offline", action="store_true", help="do not touch the board")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1

    local = local_status()
    board = None
    posture = None
    err = None
    if not a.offline:
        try:
            board = board_snapshot()
            j = board.get("joints")
            q = (board.get("imu") or {}).get("quat")
            if j and q and len(j) == 15 and len(q) == 4:
                posture = classify_posture(j, q)
        except Exception as ex:
            err = "%s: %s" % (type(ex).__name__, str(ex)[:160])
        try:
            import md_boot_recovery_net as brn
            local["boot_recovery"] = brn.board_check()
        except Exception as ex:
            local["boot_recovery"] = {"ok": False, "error": "%s: %s" % (type(ex).__name__, str(ex)[:120])}
    ledger = [dict(i) for i in ITEMS]
    derived = derive_status(ledger, board or {}, local)
    out = {"ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
           "board_online": board is not None, "board_error": err,
           "derived": derived, "posture_classify": posture,
           "local": local, "items": ledger}
    if a.json or a.full:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print("BOARD=%s volts=%s guard=%s hsg_ready=%s posture=%s" % (
            "ONLINE" if board else "OFFLINE", derived["volts"], derived["guard_verdict"],
            derived["hsg_ready"], (posture or {}).get("posture")))
        print("F_SW_CLOSED=%s POWER_GATE_OPEN=%s" % (
            derived["f_software_closed"], derived["power_gate_open"]))
        for i in ledger:
            print("[%s] %-8s %s" % (i["id"], i["status"], i["name"]))
        print("NEXT=%s" % next((i["cmd"] for i in ledger if i["status"] == "READY_TO_RUN"),
                               "none (wait for power/training)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
