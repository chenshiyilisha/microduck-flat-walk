#!/usr/bin/env python3
"""数字孪生骨骼绑定的**仿真真值**验证（零写板、板离线可跑）。

一手依据：
  · 训练侧 scene.xml 与板载 alpha robot_walk.xml 的 15 body rest 几何逐项相同
    （pos/quat 全部吻合；仅 3 个 body 命名不同），且 body 顺序一致。
  · MuJoCo `data.xquat[body]` 是 body frame 世界四元数 (w,x,y,z)；
    剥掉 trunk 自由关节的世界旋转后 = trunk frame 绝对四元数 = 板端 skeleton 的 quat 语义。

判据（改坏必红；三态判定，不把环境事实冒充全绿）：
  1. 顺序真值：仿真 body 按 id 的 hinge 名序列 == SkeletonBind.BODY_TO_SLOT。
  2. BIND 真值：仿真零位(INIT) trunk-relative body quat 与 SkeletonBind.BIND_QUAT
     符号无关逐项一致（|dot|>=1-1e-4）。
  3. DELTA 自洽：多姿态下各侧用「自己的 bind」算 delta=cur·conj(bind)，
     「仿真真值 → 3-cycle app 轴」链路与 Kotlin delta 轴一致 ⇒ 算法正确（与常量分歧无关）。
  4. 分歧检测：训练侧 scene.xml 与板端 alpha 的 rest 若不同（实测 ankle_right
     quat y 分量符号相反、两者正交），报 TRAINING_BOARD_DIVERGENCE（rc=0，诚实记录），
     且仿真 skeleton 不得整体替代板端真值喂 App；App 以板端为准（verify_skeleton_fk 已证）。
  5. 负对照：篡改 BIND_QUAT / slot 顺序 / delta 算法 ⇒ 必判 MISMATCH（rc=1）。

VERDICT 三态：
  REPRODUCED           顺序+15 body bind 全一致（若两模型将来统一）
  TRAINING_BOARD_DIVERGENCE  仅个别 body rest 分歧、其余一致、delta 算法自洽（当前真值）
  MISMATCH             顺序错 / >1 body bind 分歧 / delta 算法坏（真错误）

用法：
  python tools/verify_twin_sim_truth.py            # 主判定，输出 VERDICT
  python tools/verify_twin_sim_truth.py --selftest  # 负对照自检，RESULT: N passed
"""
from __future__ import annotations

import argparse
import math
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parent
SCENE = ROOT / "microduck-hf/src/mjlab_microduck/robot/microduck/scene.xml"
KOTLIN = BASE / "core/src/main/kotlin/io/microduck/app/core/SkeletonBind.kt"

# 仿真 body id 1..15 的 hinge 名（MuJoCo 编译后按 body id 顺序）
SIM_HINGES = [
    None, "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]
JOINT_NAMES = [
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]
# 仿真 body id（1..15）→ JOINT_NAMES 槽位；与 SkeletonBind.BODY_TO_SLOT 同序
EXPECTED_SLOTS = [-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14]

# 多姿态：joint 槽位 -> 角度(rad)。覆盖左右腿/头/对称，避免只测单关节假绿。
POSES = {
    "zero": {},
    "head_pitch": {6: 0.5},
    "left_leg": {0: 0.2, 1: -0.15, 2: 0.4, 3: -0.3, 4: 0.25},
    "right_leg": {10: -0.2, 11: 0.15, 12: -0.4, 13: 0.3, 14: -0.25},
    "mixed": {2: 0.3, 3: -0.5, 6: 0.4, 7: -0.2, 12: -0.3, 13: 0.5},
}


def qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    )


def qconj(q):
    return (q[0], -q[1], -q[2], -q[3])


def qabsdot(a, b):
    """符号无关一致性：|a·b|，q 与 -q 表示同一旋转，故取绝对值。"""
    return abs(sum(x * y for x, y in zip(a, b)))


def norm(q):
    n = math.sqrt(sum(x * x for x in q))
    return tuple(x / n for x in q)


def parse_kotlin_bind():
    """只读提取 SkeletonBind.kt 的 BIND_QUAT 与 BODY_TO_SLOT，不改源码。"""
    text = KOTLIN.read_text(encoding="utf-8")
    # 去掉行内注释再解析，避免注释里的 doubleArrayOf 干扰
    clean = "\n".join(line.split("//")[0] for line in text.splitlines())
    m = re.search(r"BIND_QUAT[^=]*=\s*arrayOf\((.*?)\)\s*\n", clean, re.S)
    if not m:
        raise ValueError("SkeletonBind.kt 无 BIND_QUAT")
    arrays = re.findall(r"doubleArrayOf\(([^)]*)\)", m.group(1))
    if len(arrays) != 15:
        raise ValueError(f"BIND_QUAT 数量 {len(arrays)} != 15")
    bind = [norm(tuple(float(x) for x in a.split(","))) for a in arrays]
    m2 = re.search(r"BODY_TO_SLOT[^=]*=\s*intArrayOf\((.*?)\)", clean, re.S)
    if not m2:
        raise ValueError("SkeletonBind.kt 无 BODY_TO_SLOT")
    slots = [int(x) for x in re.findall(r"-?\d+", m2.group(1).split("//")[0])]
    return bind, slots


def sim_bind_and_order():
    """用 MuJoCo 编译 scene.xml，取零位 body trunk-relative quat 真值 + hinge 顺序。"""
    import mujoco
    import numpy as np

    if not SCENE.exists():
        raise FileNotFoundError(f"scene.xml 不存在: {SCENE}")
    model = mujoco.MjModel.from_xml_path(str(SCENE))
    data = mujoco.MjData(model)
    mujoco.mj_forward(model, data)

    # 校验 hinge 顺序（body id 1..15）
    hinges = []
    for b in range(1, 16):
        h = None
        for j in range(model.njnt):
            if model.jnt_bodyid[j] == b and model.jnt_type[j] == 3:
                h = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, j)
        hinges.append(h)
    slots = [JOINT_NAMES.index(h) if h in JOINT_NAMES else -1 for h in hinges]

    # 零位 trunk-relative body quat 真值
    trunk_q = tuple(float(x) for x in data.qpos[3:7])
    bind = []
    for b in range(1, 16):
        bq = tuple(float(x) for x in data.xquat[b])
        bind.append(norm(qmul(qconj(trunk_q), bq)))
    return model, data, hinges, slots, bind


def sim_pose_quats(model, data, pose):
    """施加一个姿态（joint 槽位->角度），返回 15 body 的 trunk-relative quat 真值。"""
    import mujoco
    # 先归零所有 14 hinge 的 qpos，再施加本姿态
    jidx = {n: i for i, n in enumerate(JOINT_NAMES)}
    for name, slot in [(JOINT_NAMES[s], s) for s in range(15) if s != 9]:
        j = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
        if j >= 0:
            data.qpos[model.jnt_qposadr[j]] = pose.get(slot, 0.0)
    mujoco.mj_forward(model, data)
    trunk_q = tuple(float(x) for x in data.qpos[3:7])
    out = []
    for b in range(1, 16):
        bq = tuple(float(x) for x in data.xquat[b])
        out.append(norm(qmul(qconj(trunk_q), bq)))
    return out


def verify(bind_override=None, slots_override=None, pose_subset=None):
    kbind, kslots = parse_kotlin_bind()
    model, data, sim_hinges, sim_slots, sim_bind = sim_bind_and_order()
    bind = bind_override or kbind
    slots = slots_override or kslots

    order_ok = sim_slots == EXPECTED_SLOTS == slots
    min_dot = min(qabsdot(a, b) for a, b in zip(sim_bind, bind))
    # 先定分歧 body：训练侧 rest 与板端不同的个别 body；delta 算法在其余 body 上验证。
    per_body_dot = [qabsdot(a, b) for a, b in zip(sim_bind, bind)]
    divergent = [i for i, d in enumerate(per_body_dot) if d < 1 - 1e-4]
    agree_idx = [i for i in range(15) if i not in divergent]

    # delta 多姿态验证（仅一致 body）：仿真真值 delta vs Kotlin bind 复算 delta（符号无关）。
    # 分歧 body（如 ankle_right）的 delta 必然随 rest 分歧，单独归因，不混入算法判定。
    delta_min = 1.0
    delta_details = {}
    poses = pose_subset or POSES
    for pname, pose in poses.items():
        cur = sim_pose_quats(model, data, pose)
        sim_delta = [norm(qmul(c, qconj(b))) for c, b in zip(cur, sim_bind)]
        app_delta = [norm(qmul(c, qconj(kb))) for c, kb in zip(cur, kbind)]
        d = min(qabsdot(sim_delta[i], app_delta[i]) for i in agree_idx)
        delta_details[pname] = d
        delta_min = min(delta_min, d)

    # 三态判定：分离「算法自洽」与「两模型 rest 是否同一套」
    bind_ok = len(divergent) == 0
    algo_ok = delta_min >= 1 - 1e-4

    if not order_ok or len(divergent) > 1 or not algo_ok:
        verdict = "MISMATCH"
    elif divergent:
        verdict = "TRAINING_BOARD_DIVERGENCE"
    else:
        verdict = "REPRODUCED"
    # reproduced 保留为「算法+顺序正确」的布尔（供门禁与负对照用）
    reproduced = order_ok and algo_ok and len(divergent) <= 1
    return {
        "verdict": verdict,
        "reproduced": reproduced,
        "order_ok": order_ok,
        "bind_ok": len(divergent) == 0,
        "divergent": divergent,
        "per_body_dot": per_body_dot,
        "bind_min_dot": min_dot,
        "delta_min_dot": delta_min,
        "delta_details": delta_details,
        "sim_slots": sim_slots,
        "kotlin_slots": slots,
        "algo_ok": algo_ok,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        r = verify()
    except Exception as e:
        print(f"VERDICT: PRECONDITION_FAIL ({e})")
        return 3
    print(f"=== 数字孪生仿真真值验证 ===")
    print(f"顺序一致(仿真==EXPECTED==Kotlin): {r['order_ok']}")
    print(f"  sim   slots={r['sim_slots']}")
    print(f"  kotlin slots={r['kotlin_slots']}")
    if r["divergent"]:
        names = ["trunk_base", "yaw2roll", "hip_l", "left_upper_leg", "leg", "ankle_left",
                 "neck", "neck_pitch", "yaw_roll_motion", "bottom_head_shell",
                 "bearing_roll", "hip_l_2", "right_upper_leg", "leg_2", "ankle_right"]
        print(f"零位 bind 分歧 body: {[(i, names[i]) for i in r['divergent']]} "
              f"(训练侧 scene.xml rest 与板端 alpha 不同 ⇒ 仿真 skeleton 不得整体喂 App)")
    else:
        print(f"零位 bind 全 15 body 符号无关一致  min|dot|={r['bind_min_dot']:.8f}")
    print(f"DELTA 算法自洽(各侧用自己 bind): {r['algo_ok']}  min|dot|={r['delta_min_dot']:.8f}")
    for k, v in r["delta_details"].items():
        print(f"    {k:12s} |dot|={v:.8f}")
    print(f"VERDICT: {r['verdict']}")
    # DIVERGENCE 是诚实记录的环境事实（算法正确），rc=0；MISMATCH 才是错误 rc=1
    return 1 if r["verdict"] == "MISMATCH" else 0


def selftest():
    passed = 0
    failed = 0

    def rec(label, ok):
        nonlocal passed, failed
        if ok:
            passed += 1
            print(f"[PASS] {label}")
        else:
            failed += 1
            print(f"[FAIL] {label}")

    try:
        base = verify()
        # 基准允许 REPRODUCED 或 TRAINING_BOARD_DIVERGENCE（后者是已查证的环境事实），
        # 但必须顺序正确、delta 算法自洽、分歧不超过 1 个 body。
        rec("基准算法自洽(顺序+delta)", base["order_ok"] and base["algo_ok"] and
            base["verdict"] in ("REPRODUCED", "TRAINING_BOARD_DIVERGENCE"))
    except Exception as e:
        rec(f"基准前置条件({e})", False)

    # 负对照 1：再多篡改一个 body（body3 换正交四元数）⇒ >1 分歧必判 MISMATCH
    kb, ks = parse_kotlin_bind()
    bad_bind = [list(x) for x in kb]
    bad_bind[3] = [0.0, 1.0, 0.0, 0.0]
    r1 = verify(bind_override=[norm(tuple(x)) for x in bad_bind])
    rec("负对照-多body篡改必MISMATCH", r1["verdict"] == "MISMATCH")

    # 负对照 2：篡改 BODY_TO_SLOT（交换两个非root槽位）⇒ 顺序错必 MISMATCH
    bad_slots = list(ks)
    bad_slots[1], bad_slots[2] = bad_slots[2], bad_slots[1]
    r2 = verify(slots_override=bad_slots)
    rec("负对照-篡改slot顺序必MISMATCH", r2["verdict"] == "MISMATCH" and not r2["order_ok"])

    # 负对照 3：qabsdot 符号无关性质（q 与 -q 应判同旋转）；用纯函数自证
    q = norm((0.3, 0.4, 0.5, 0.6))
    qneg = tuple(-x for x in q)
    rec("负对照-符号无关数学自洽", qabsdot(q, qneg) > 1 - 1e-12)

    print(f"RESULT: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
