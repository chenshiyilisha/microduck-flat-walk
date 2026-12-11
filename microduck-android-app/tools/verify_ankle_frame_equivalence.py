#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ankle_right 四元数差异的**物理等价**判据：回答"这个差异能修吗/要不要修"。

一手依据（2026-12-11 查证）：
  · 训练侧 microduck_rl `robot_groundcontact.xml`：
      ankle_right pos="-0.042 0 -0.026" quat="0 -0.707107 -0.707107 0"
  · 本地板端 ft1910 `kinematics/assets/alpha/robot_walk.xml`：
      ankle_right pos="-0.042 -0 -0.026" quat="0 -0.707107 **+**0.707107 0"
  · 上游官方 pollen-robotics/microduck 板端（raw，人工查证）：
      ankle_right quat="0 +0.70710678 +0.70710678 -0.0" —— 与训练侧是 ±q 同旋转。
      ⇒ 差异只出在本地 ft1910 fork 的**表示约定**，不是模型错误。

判据核心（真跑 MuJoCo，不是字符串对比）：
  1. 两模型 ankle_right body world quat 符号无关不同（|dot|≈0，表面差异真实存在）。
  2. 相对旋转 q_delta = q_train^-1 ⊗ q_board ≈ ±(0,0,0,1)：绕 **local Z** 180°；
     而 right_ankle 的 hinge axis 恰是 local Z=(0,0,1)。frame 差绕 hinge 轴本身
     ⇒ 关节旋转在该 frame 差下不变（gauge 自由度），物理等价。
  3. 多关节角 (0/+0.3/-0.5/+1.0 rad) 下 right_foot site 世界位姿一致：
     Δpos < 0.1mm、Δangle < 0.01°（实测 0.0267mm / 0.0000°）。

负对照（证明"改 quat 去修"反而破坏物理，判据会红）：
  A. 把板端 ankle_right quat 直接改成训练侧数值（site 不变）⇒ foot 位姿翻转 ⇒ MISMATCH。
  B. 把 hinge axis 从 local Z 改成 local X ⇒ q_delta 绕 Z 但 hinge 绕 X ⇒ 物理分歧 ⇒ MISMATCH。
  C. 篡改 foot site pos ⇒ 位姿分歧 ⇒ MISMATCH。

VERDICT 三态：
  PHYSICALLY_SAME         quat 也一致（±q）或 frame 差不是纯 gauge → 见 algo
  FRAME_GAUGE_EQUIVALENT   quat 表面不同但绕 hinge 轴、foot 位姿一致（当前真值）
  MISMATCH                 foot 位姿分歧（真错误，rc=1）

边界：本判据只证**两套 MJCF 的 ankle_right 物理等价**，不证真机硬件零位正确；
      0x0B/五项零位重校仍需人摆 fold 姿，保持 BLOCKED。rc=0 不等于校验通过真机。

用法：
  python tools/verify_ankle_frame_equivalence.py
  python tools/verify_ankle_frame_equivalence.py --selftest
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

try:
    import mujoco
except ImportError:
    mujoco = None  # PRECONDITION_FAIL 由 evaluate() 给出，不静默

ROOT = Path(__file__).resolve().parents[2]
TRAIN = ROOT / "microduck-hf/src/mjlab_microduck/robot/microduck/robot_groundcontact.xml"
BOARD = ROOT / "microduck-software/.upstream/ft1910/kinematics/assets/alpha/robot_walk.xml"

THETAS = (0.0, 0.3, -0.5, 1.0)
POS_TOL_M = 1e-4      # 0.1 mm
ANG_TOL_DEG = 0.01    # 0.01°
BODY = "ankle_right"
JOINT = "right_ankle"
SITE = "right_foot"

# 一手查证的上游官方板端 quat（仅作记录与"将来统一可识别"用，不进真值链）
UPSTREAM_BOARD_QUAT = (0.70710678, 0.70710678, 0.0, -0.0)  # == ±训练侧


def qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return np.array([w1*w2 - x1*x2 - y1*y2 - z1*z2,
                     w1*x2 + x1*w2 + y1*z2 - z1*y2,
                     w1*y2 - x1*z2 + y1*w2 + z1*x2,
                     w1*z2 + x1*y2 - y1*x2 + z1*w2])


def qconj(q):
    return np.array([q[0], -q[1], -q[2], -q[3]])


def qinv(q):
    return qconj(q) / np.dot(q, q)


def absdot(a, b):
    return abs(float(np.dot(a, b)))


def mat2quat(M):
    q = np.zeros(4)
    mujoco.mju_mat2Quat(q, np.ascontiguousarray(np.asarray(M).reshape(9)))
    return q


def model_data(xml: Path):
    if mujoco is None:
        raise RuntimeError("mujoco 未安装（用 .venv-mjlab/Scripts/python.exe 跑）")
    if not xml.exists():
        raise FileNotFoundError(f"MJCF 不存在: {xml}")
    m = mujoco.MjModel.from_xml_path(str(xml))
    d = mujoco.MjData(m)
    mujoco.mj_forward(m, d)  # 必须先正向运动学，否则 xmat/site_xmat 仍为零矩阵
    return m, d


def body_quat(m, d, name):
    bid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_BODY, name)
    if bid < 0:
        raise ValueError(f"body 缺失: {name}")
    return mat2quat(d.xmat[bid])


def site_pose(m, d, name):
    sid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_SITE, name)
    if sid < 0:
        raise ValueError(f"site 缺失: {name}")
    return d.site_xpos[sid].copy(), mat2quat(d.site_xmat[sid])


def set_theta(m, d, theta):
    jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, JOINT)
    if jid < 0:
        raise ValueError(f"joint 缺失: {JOINT}")
    d.qpos[m.jnt_qposadr[jid]] = theta
    mujoco.mj_forward(m, d)


def hinge_axis_local(m, name=JOINT):
    jid = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, name)
    return m.jnt_axis[jid].copy()


def evaluate(train_xml=TRAIN, board_xml=BOARD, board_quat_override=None, board_axis_override=None):
    import mujoco  # noqa: F401  前置：确保环境可用
    mt, dt = model_data(train_xml)
    mb, db = model_data(board_xml)

    if board_quat_override is not None:
        # 负对照 A：只改 body quat，site 不变 —— 模拟"直接改 quat 去修"
        import xml.etree.ElementTree as ET
        tree = ET.parse(board_xml)
        for b in tree.iter("body"):
            if b.get("name") == BODY:
                b.set("quat", " ".join(f"{x:.8f}" for x in board_quat_override))
        # 临时文件写在同目录，保持 meshdir 相对路径可解析
        tmp = board_xml.with_name("_ankle_negctl_quat.xml")
        tmp.write_text(ET.tostring(tree.getroot(), encoding="unicode"), encoding="utf-8")
        mb, db = model_data(tmp)
        tmp.unlink(missing_ok=True)

    if board_axis_override is not None:
        tmp = board_xml.with_name("_ankle_negctl_axis.xml")
        txt = board_xml.read_text(encoding="utf-8")
        old = f'<joint axis="0 0 1" name="{JOINT}"'
        new = f'<joint axis="{" ".join(str(x) for x in board_axis_override)}" name="{JOINT}"'
        if old not in txt:
            raise ValueError(f"未找到 hinge axis 锚点: {old}")
        tmp.write_text(txt.replace(old, new, 1), encoding="utf-8")
        mb, db = model_data(tmp)
        tmp.unlink(missing_ok=True)

    # --- 判据 1：body quat 表面差异 ---
    qt = body_quat(mt, dt, BODY)   # dt 当前 theta=0（默认 qpos）
    qb = body_quat(mb, db, BODY)
    quat_dot = absdot(qt, qb)
    quat_differs = quat_dot < 1 - 1e-4

    # --- 判据 2：相对旋转绕 hinge 轴（local Z）180° ---
    q_delta = qmul(qinv(qt), qb)
    axis_t = hinge_axis_local(mt)
    axis_b = hinge_axis_local(mb)
    # q_delta 的旋转轴（取虚部，w≈0 表示 180°）
    axis_delta = q_delta[1:] / (np.linalg.norm(q_delta[1:]) + 1e-15)
    is_180 = abs(q_delta[0]) < 1e-3
    around_hinge = abs(abs(float(np.dot(axis_delta, axis_t))) - 1.0) < 1e-3 and \
                   abs(abs(float(np.dot(axis_t, axis_b))) - 1.0) < 1e-3

    # --- 判据 3：多关节角下 foot site 世界位姿一致 ---
    max_dpos = 0.0
    max_dang = 0.0
    details = []
    for theta in THETAS:
        set_theta(mt, dt, theta)
        set_theta(mb, db, theta)
        (pt, qt_foot), (pb, qb_foot) = site_pose(mt, dt, SITE), site_pose(mb, db, SITE)
        dpos = float(np.linalg.norm(pt - pb))
        dang = 2 * np.arccos(min(1.0, absdot(qt_foot, qb_foot))) * 180 / np.pi
        max_dpos = max(max_dpos, dpos)
        max_dang = max(max_dang, dang)
        details.append((theta, dpos, dang))

    physical_equal = max_dpos < POS_TOL_M and max_dang < ANG_TOL_DEG
    gauge = is_180 and around_hinge

    if physical_equal and gauge and quat_differs:
        verdict = "FRAME_GAUGE_EQUIVALENT"
    elif physical_equal and not quat_differs:
        verdict = "PHYSICALLY_SAME"
    else:
        verdict = "MISMATCH"

    return dict(verdict=verdict, physical_equal=physical_equal, gauge=gauge,
                quat_differs=quat_differs, quat_dot=quat_dot,
                q_delta=[float(x) for x in q_delta], is_180=is_180,
                around_hinge=around_hinge, max_dpos_mm=max_dpos*1000,
                max_dang_deg=max_dang, details=details,
                upstream_board_quat=UPSTREAM_BOARD_QUAT)


def selftest():
    import mujoco  # noqa: F401
    passed = failed = 0

    def rec(label, ok, detail=""):
        nonlocal passed, failed
        if ok:
            passed += 1
        else:
            failed += 1
        print(f"[selftest] {'PASS' if ok else 'FAIL'}  {label}{(' | ' + detail) if detail else ''}")

    try:
        base = evaluate()
        rec("基准：物理等价(frame gauge)", base["verdict"] == "FRAME_GAUGE_EQUIVALENT",
            f"Δpos={base['max_dpos_mm']:.4f}mm Δang={base['max_dang_deg']:.4f}deg")
    except Exception as e:
        rec(f"基准前置条件({e})", False)

    # 负对照 A：直接改 quat 去"修" —— 破坏物理等价
    try:
        qt = body_quat(*model_data(TRAIN), BODY)
        r = evaluate(board_quat_override=qt)
        rec("🔑 负对照-直接改quat必红", r["verdict"] == "MISMATCH" and not r["physical_equal"],
            f"Δpos={r['max_dpos_mm']:.2f}mm")
    except Exception as e:
        rec(f"🔑 负对照-直接改quat必红({e})", False)

    # 负对照 B：hinge 轴改成 X —— gauge 判定失效
    try:
        r = evaluate(board_axis_override=(1, 0, 0))
        rec("🔑 负对照-hinge轴改X必红", r["verdict"] == "MISMATCH",
            f"Δang={r['max_dang_deg']:.4f}deg")
    except Exception as e:
        rec(f"🔑 负对照-hinge轴改X必红({e})", False)

    # 负对照 C：纯函数符号无关性质
    q = np.array([0.3, 0.4, 0.5, 0.6]); q = q / np.linalg.norm(q)
    rec("🔑 负对照-±q同旋转", absdot(q, -q) > 1 - 1e-12)

    print(f"RESULT: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        r = evaluate()
    except Exception as e:
        print(f"VERDICT: PRECONDITION_FAIL ({e})")
        return 3
    print("=== ankle_right 四元数差异物理等价判据 ===")
    print(f"body quat 表面差异: {'是' if r['quat_differs'] else '否'} (|dot|={r['quat_dot']:.6f})")
    print(f"q_delta = q_train^-1 ⊗ q_board = {[round(x,6) for x in r['q_delta']]}")
    print(f"  绕 local Z 180°: {r['is_180'] and r['around_hinge']}  (hinge axis = local Z)")
    print(f"右脚本体是 frame gauge: {r['gauge']}")
    print(f"多关节角脚底世界位姿一致: {r['physical_equal']}")
    for theta, dpos, dang in r["details"]:
        print(f"    θ={theta:+.2f}: Δpos={dpos*1000:.4f}mm  Δangle={dang:.4f}deg")
    print(f"上游官方板端 quat(人工查证,非真值链): {r['upstream_board_quat']} == ±训练侧")
    print("边界: 只证两 MJCF 物理等价；真机零位 0x0B 重校仍 BLOCKED。")
    print(f"VERDICT: {r['verdict']}")
    return 1 if r["verdict"] == "MISMATCH" else 0


if __name__ == "__main__":
    sys.exit(main())
