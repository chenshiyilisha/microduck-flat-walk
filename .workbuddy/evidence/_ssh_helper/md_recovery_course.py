#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本板 65D/HD-1910 四方向倒地恢复课程骨架（离线 CPU，零物理写）。

借鉴一手：charlse-cfxdy/Microduck-Stack → Microduck_mjlab
  `src/mjlab/tasks/amp/mdp/recovery/events.py:20-115` GroundStarts 预计算无自碰撞
  着地姿态库算法（half-nominal / half-varied、地面接触 + 非地面零穿透筛选）；
  `curriculum.py:10-53` front/back/right/left 四方向独立胜率与独立晋升；
  `microduck_cfg.py:136-161` `head_floor` 接触判据思路；
  `rewards.py:48-100` 恢复期专用 shaping + walking_only 门控。

硬边界（不套对方数值）：
  * 使用本板在役 65D 训练链 MJCF（mr65d-src-hd1910/scene_walk.xml）与本板 HOME14/SEAT15
    15 关节限位；不复制对方 FRONT_POSES / BACK_BRACE / LEAN 绝对角表。
  * 本板 MJCF 只有左右脚有地面碰撞几何（contype=1），trunk/两腿为
    self_collision_only（contype=2），**头部无地面碰撞几何**。因此对方
    `head_floor` netforce 接触传感器在本板会静默恒假；本工具只提供几何代理
    （bottom_head_shell 高度），并在输出中标 `contact_sensor_available=false`，
    真接触判据须先补头部碰撞几何并标定。
  * 本板姿态判据以 robotd `posture.rs` 为准（LYING_TILT_DEG=45°、
    SEATED_BELOW=0.5、STANDING_ABOVE=0.8）；对方 40°/25° 仅作对照，禁套。

输出：recovery_course_65d_hd1910.json，供后续 E 项训练排期使用；本脚本不训练、
不连板、不下发任何命令。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parents[2]
SCENE_REL = ".workbuddy/evidence/b-65d-hd1910-rough-20261223/mr65d-src-hd1910/src/mjlab_microduck/robot/microduck/scene_walk.xml"
BORROWED_REL = ".upstream/Microduck-Stack-charlse-cfxdy/Microduck_mjlab/src/mjlab/tasks/amp/mdp/recovery/events.py"

# 本板权威常量：robotd/src/posture.rs:27-34（见 md_unclosed_audit.py:28-33）
LYING_TILT_DEG = 45.0
SEATED_BELOW = 0.5
STANDING_ABOVE = 0.8
TRUNK_HEIGHT_M = 0.12
SELF_PENETRATION_TOL_M = 2e-4  # 0.2 mm 数值容差

# fanhao HOME14 + mouth（本板 15 关节线序，见 md_unclosed_audit.py:35-45）
HOME14 = {
    "left_hip_yaw": 0.0, "left_hip_roll": -0.0873, "left_hip_pitch": -0.4579,
    "left_knee": -0.0049, "left_ankle": 0.453,
    "neck_pitch": 0.3491, "head_pitch": 0.3491, "head_yaw": 0.0, "head_roll": 0.0,
    "right_hip_yaw": 0.0, "right_hip_roll": 0.0873, "right_hip_pitch": 0.4579,
    "right_knee": 0.0049, "right_ankle": -0.453,
}
HOME15_NAMES = (
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
)
HOME15 = [HOME14.get(n, 0.0) for n in HOME15_NAMES]
SEAT15 = [0.0, 0.0, -0.4079, 1.35, 0.0,
          0.3491, 0.3491, 0.0, 0.0, 0.0,
          0.0, 0.0, 0.4079, -1.35, 0.0]


def sha16(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def load_model(scene: Path):
    import mujoco
    import numpy as np
    m = mujoco.MjModel.from_xml_path(str(scene))
    d = mujoco.MjData(m)
    jids = [j for j in range(m.njnt) if m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE]
    qadr = np.array([m.jnt_qposadr[j] for j in jids], dtype=int)
    names = [mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j) for j in jids]
    if names != list(HOME15_NAMES):
        raise ValueError("joint order mismatch: %r" % (names,))
    lower = np.array([m.jnt_range[j][0] for j in jids], dtype=float)
    upper = np.array([m.jnt_range[j][1] for j in jids], dtype=float)
    floor_id = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "floor")
    head_body_id = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, "bottom_head_shell")
    if floor_id < 0 or head_body_id < 0:
        raise ValueError("missing floor or bottom_head_shell")
    return mujoco, np, m, d, qadr, lower, upper, floor_id, head_body_id


def euler_quat(mujoco, np, roll_deg: float, pitch_deg: float, yaw_deg: float = 0.0):
    q = np.empty(4)
    mujoco.mju_euler2Quat(q, np.deg2rad(np.array([roll_deg, pitch_deg, yaw_deg], dtype=float)), "XYZ")
    return q


def tilt_from_quat(mujoco, np, q) -> float:
    """本板 tilt 定义：机体系 +Z（世界竖直时朝上）经 q 旋转后与世界 +Z 的夹角。"""
    up = np.zeros(3); up[2] = 1.0
    rot = np.empty(9)
    mujoco.mju_quat2Mat(rot, q)
    body_up = rot.reshape(3, 3) @ up  # mju_quat2Mat is row-major 3x3
    c = max(-1.0, min(1.0, float(np.dot(up, body_up))))
    return math.degrees(math.acos(c))


def screen_pose(mujoco, np, m, d, qadr, lower, upper, floor_id, head_body_id,
                target_joints, quat, tol=SELF_PENETRATION_TOL_M):
    """GroundStarts 一手筛选：地面接触必须存在，非地面接触零穿透，求落地抬升量。"""
    q = np.clip(np.asarray(target_joints, dtype=float), lower, upper)
    d.qpos[:3] = 0.0
    d.qpos[3:7] = quat
    d.qpos[qadr] = q
    mujoco.mj_fwdPosition(m, d)
    c = d.contact
    if len(c) == 0:
        return None, "no_contacts"
    ground = (c.geom == floor_id).any(axis=1)
    if not ground.any():
        return None, "no_ground_contact"
    non_ground = c.dist[~ground]
    if len(non_ground) and float(non_ground.min()) < -tol:
        return None, "self_collision:%.5f" % float(non_ground.min())
    # 留 0.1 mm 余量确保最深接触点仍为 <=0（否则 mj_fwdPosition 不生成接触）
    lift = float(-c.dist[ground].min()) - 1e-4
    # 按 GroundStarts bank[count,0] 做法把根抬到刚好落地，再复验一次
    d.qpos[2] = lift
    mujoco.mj_fwdPosition(m, d)
    c2 = d.contact
    g2 = (c2.geom == floor_id).any(axis=1)
    if not g2.any():
        return None, "lift_lost_ground"
    ng2 = c2.dist[~g2]
    if len(ng2) and float(ng2.min()) < -tol:
        return None, "lift_self_collision:%.5f" % float(ng2.min())
    head_z = float(d.xpos[head_body_id][2])
    return {
        "lift_m": lift,
        "quat_wxyz": [float(x) for x in quat],
        "joints": [round(float(x), 6) for x in q],
        "tilt_deg": round(tilt_from_quat(mujoco, np, quat), 3),
        "floor_contacts": int(g2.sum()),
        "self_collision_min_dist_m": round(float(ng2.min()), 6) if len(ng2) else None,
        "head_z_m": round(head_z, 5),
        # 几何代理，非接触传感器：本板 MJCF 头部无地面碰撞几何
        "head_ground_proxy": head_z <= 0.025,
    }, "ok"


def bank_specs(front_levels: int = 10):
    """只定义本板目标 tilt 档与方向，不抄任何外部绝对关节角表。"""
    specs = [{"bank": 0, "kind": "crouch", "target_tilt_deg": 0.0, "envelope_deg": 2.0}]
    for i in range(front_levels):
        specs.append({
            "bank": 1 + i, "kind": "front", "level": i,
            "target_tilt_deg": 30.0 + (90.0 - 30.0) * (i + 1) / front_levels,
            "envelope_deg": 5.0,
        })
    specs += [
        {"bank": 1 + front_levels, "kind": "back", "target_tilt_deg": 90.0, "envelope_deg": 16.0},
        {"bank": 2 + front_levels, "kind": "right", "target_tilt_deg": 90.0, "envelope_deg": 16.0},
        {"bank": 3 + front_levels, "kind": "left", "target_tilt_deg": 90.0, "envelope_deg": 16.0},
    ]
    return specs


def pose_attempt(rng, np, spec: dict, half: bool, depth: float | None = None):
    """生成本板候选姿态：HOME↔SEAT 蹲下插值 + 目标 tilt + 半程放大噪声。"""
    env = spec["envelope_deg"]
    if spec["kind"] == "crouch":
        d = depth if depth is not None else float(rng.uniform(0.35, 1.0))
        q = np.asarray(HOME15, dtype=float) + d * (np.asarray(SEAT15, dtype=float) - np.asarray(HOME15, dtype=float))
        roll, pitch = 0.0, float(rng.uniform(-env, env))
        noise = float(rng.uniform(-0.01, 0.01))
    else:
        q = np.array(HOME15, dtype=float)
        diff = (spec["level"] + 1) / 10.0 if spec["kind"] == "front" else 1.0
        scale = (0.5 if half else 1.0) * diff
        noise = float(rng.uniform(-0.04, 0.04)) * scale
        jitter = float(rng.uniform(-env, env)) * (0.5 if half else 1.0)
        tilt = max(0.0, spec["target_tilt_deg"] + jitter)
        if spec["kind"] == "front":
            roll, pitch = 0.0, tilt          # 绕 X 轴前倾
        elif spec["kind"] == "back":
            roll, pitch = 0.0, -tilt         # 绕 X 轴后仰
        elif spec["kind"] == "right":
            roll, pitch = tilt, 0.0          # 绕 X 轴同向侧倒
        else:
            roll, pitch = -tilt, 0.0
    return q + noise, (roll, pitch)


def build_banks(scene: Path, bank_size: int = 16, seed: int = 65, front_levels: int = 10):
    mujoco, np, m, d, qadr, lower, upper, floor_id, head_body_id = load_model(scene)
    rng = __import__("numpy").random.default_rng(seed)
    specs = bank_specs(front_levels)
    banks = []
    for spec in specs:
        poses, reject = [], {}
        for attempt in range(60 * bank_size):
            half = len(poses) < bank_size // 2
            q, (roll, pitch) = pose_attempt(rng, np, spec, half)
            quat = euler_quat(mujoco, np, roll, pitch)
            res, why = screen_pose(mujoco, np, m, d, qadr, lower, upper,
                                   floor_id, head_body_id, q, quat)
            if res is None:
                reject[why.split(":")[0]] = reject.get(why.split(":")[0], 0) + 1
                continue
            poses.append(res)
            if len(poses) == bank_size:
                break
        if len(poses) < bank_size:
            raise RuntimeError("bank %d (%s) only got %d/%d poses; reject=%s"
                               % (spec["bank"], spec["kind"], len(poses), bank_size, reject))
        banks.append({"spec": spec, "reject_counts": reject, "poses": poses})
    return m, specs, banks


def course_config():
    """只搬课程结构与本板判据；所有训练超参标注为待本板实测，不抄对方数值。"""
    return {
        "borrowed_structure": {
            "source": BORROWED_REL,
            "source_sha16": sha16(WS / BORROWED_REL) if (WS / BORROWED_REL).is_file() else None,
            "mechanisms": [
                "GroundStarts: 启动时预计算无自碰撞着地姿态库(half-nominal/half-varied)",
                "curriculum: front/back/right/left 四方向独立胜率与独立晋升",
                "rewards: 恢复期专用 shaping + walking_only 门控，避免步态奖励干扰恢复",
                "state: 头顶地/卡住单独计数，不被平均成功率稀释",
            ],
            "NOT_COPIED": "对方 FRONT_POSES/BACK_BRACE/LEAN 绝对角表、40/25°判据、BAM/kp5/14关节权重",
        },
        "board_authority": {
            "plant": "HD-1910-C001 / kp_fw=8.0 / 无 BAM / 15 关节 65D·15D",
            "posture_source": "robotd/src/posture.rs:27-34",
            "LYING_TILT_DEG": LYING_TILT_DEG,
            "SEATED_BELOW": SEATED_BELOW,
            "STANDING_ABOVE": STANDING_ABOVE,
            "TRUNK_HEIGHT_M": TRUNK_HEIGHT_M,
            "contrast_only_do_not_use": {"fall_angle_deg": 40, "upright_angle_deg": 25,
                                         "min_fallen_s": 0.5, "confirm_s": 0.6, "timeout_s": 8.0},
        },
        "four_direction_curriculum": {
            "directions": ["front", "back", "right", "left"],
            "independent_success_counters": True,
            "probe_full_fall_separately": True,
            "params_status": "UNVERIFIED_FOR_BOARD: 样本数/迭代/晋升阈值须按本板 65D 实测重标定",
        },
        "head_floor": {
            "contact_sensor_available": False,
            "reason": "65D 训练 MJCF 中头部无地面碰撞几何(contype=1 仅左右脚)",
            "proxy": "bottom_head_shell 世界 Z <= 0.025 m（几何代理，非接触传感器）",
            "action_before_training": "补头部碰撞几何并标定 jaw_soft/top_head_shell vs floor 后才能启用真接触判据",
        },
        "reward_gate": {
            "walking_only_gate": True,
            "terms": ["height_progress", "upright_progress", "recovery_success",
                      "rolled_prone", "head_support", "prone_stall", "walk_fall"],
            "weights_status": "UNVERIFIED_FOR_BOARD: 权重须本板重标定",
        },
    }


def selftest(scene: Path):
    checks = []
    ck = lambda name, ok, detail="": checks.append({"name": name, "ok": bool(ok), "detail": detail})
    mujoco, np, m, d, qadr, lower, upper, floor_id, head_body_id = load_model(scene)
    ck("mjcf_compiles", m.nq == 22 and m.nu == 15, "nq=%d nu=%d" % (m.nq, m.nu))
    ck("joint_order_board_15", len(qadr) == 15)
    ck("floor_and_head_body", floor_id >= 0 and head_body_id >= 0)

    # tilt 计算的合成负对照：单位四元数=0°，绕 X 90°=90°
    q0 = euler_quat(mujoco, np, 0, 0)
    q90 = euler_quat(mujoco, np, 0, 90)
    ck("tilt_identity_0", abs(tilt_from_quat(mujoco, np, q0)) < 1e-4)
    ck("tilt_90_exact", abs(tilt_from_quat(mujoco, np, q90) - 90.0) < 1e-3)

    # 正例：HOME 直立不穿地；四方向 90° 均有地面接触且无自碰撞
    for label, quat in [("upright", q0), ("front", q90), ("back", euler_quat(mujoco, np, 0, -90)),
                        ("right", euler_quat(mujoco, np, 90, 0)), ("left", euler_quat(mujoco, np, -90, 0))]:
        res, why = screen_pose(mujoco, np, m, d, qadr, lower, upper,
                               floor_id, head_body_id, HOME15, quat)
        ck("screen_%s_ok" % label, res is not None and res["floor_contacts"] >= 1, why)

    # 负对照 1：抬空 0.5 m 的 HOME 应被拒（no_ground_contact）
    d.qpos[:3] = 0.0; d.qpos[3:7] = q0; d.qpos[qadr] = HOME15; d.qpos[2] = 0.5
    mujoco.mj_fwdPosition(m, d)
    c = d.contact
    ck("negative_no_ground_rejected", not (c.geom == floor_id).any())

    # 负对照 2：极端交叉关节角必须被钳到本板限位，且深自碰撞姿态不得放行
    extreme = np.array([9.0] * 15)
    q = np.clip(extreme, lower, upper)
    ck("limits_clip", float(q.max()) <= float(upper.max()) + 1e-9 and (q != extreme).all())
    res, why = screen_pose(mujoco, np, m, d, qadr, lower, upper,
                           floor_id, head_body_id, extreme, q0)
    ck("negative_extreme_pose_screened", res is None or res["self_collision_min_dist_m"] is None
       or res["self_collision_min_dist_m"] >= -SELF_PENETRATION_TOL_M, why)

    # 小样本全库生成，覆盖 half-nominal / half-varied / 四方向独立
    _, specs, banks = build_banks(scene, bank_size=4, seed=65)
    ck("bank_count_14", len(specs) == 14 and len(banks) == 14)
    ck("four_directions_present", {s["kind"] for s in specs} >= {"front", "back", "right", "left"})
    ok_all = True
    for b in banks:
        for p in b["poses"]:
            if abs(p["tilt_deg"] - b["spec"]["target_tilt_deg"]) > b["spec"]["envelope_deg"] + 1.0:
                ok_all = False
    ck("all_poses_reach_target_tilt", ok_all)
    ck("head_floor_proxy_declared_false", course_config()["head_floor"]["contact_sensor_available"] is False)
    ck("posture_authority_board", course_config()["board_authority"]["LYING_TILT_DEG"] == 45.0)
    import re
    src = Path(__file__).read_text(encoding="utf-8")
    ck("no_borrowed_angle_table",
       re.search(r"(FRONT_POSES|BACK_BRACE|LEAN)\s*=\s*\(", src) is None)
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--generate", action="store_true")
    ap.add_argument("--bank-size", type=int, default=16)
    ap.add_argument("--seed", type=int, default=65)
    ap.add_argument("--out", default=str(HERE.parent / "recovery_course_65d_hd1910.json"))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    scene = WS / SCENE_REL
    if not scene.is_file():
        print("MISSING_SCENE", scene, file=sys.stderr)
        return 2
    if args.selftest:
        checks = selftest(scene)
        ok = sum(1 for c in checks if c["ok"])
        if args.json:
            print(json.dumps({"ok": ok == len(checks), "passed": ok, "total": len(checks),
                              "checks": checks}, ensure_ascii=False, indent=2))
        else:
            for c in checks:
                print("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"], c["detail"]))
            print("%d/%d" % (ok, len(checks)))
        return 0 if ok == len(checks) else 1
    if args.generate:
        m, specs, banks = build_banks(scene, bank_size=args.bank_size, seed=args.seed)
        out = {
            "schema": "md-recovery-course-65d-v1",
            "scene": SCENE_REL,
            "scene_sha16": sha16(scene),
            "bank_size": args.bank_size,
            "seed": args.seed,
            "config": course_config(),
            "banks": banks,
        }
        Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print("GENERATED", args.out, "banks=%d" % len(banks),
              "poses=%d" % sum(len(b["poses"]) for b in banks))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
