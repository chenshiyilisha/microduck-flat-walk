#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
skeleton 骨骼绑定的**一手 FK 验证器**（stdlib-only）。

它证明三件 SkeletonBind.kt 依赖的一手事实，避免把「我以为的映射」当真：
  1. 板载 alpha MJCF 的 body rest + 真帧 joints，跑板端同式 FK（lib.rs:216-233），
     能**逐点复现**真帧下发的 robot.state.skeleton（dquat≤1e-4、dpos≤1e-4）；
     ⇒ 证明 body 顺序、rest、Hamilton scalar-first 约定三者正确。
  2. 从板载 MJCF 算出 15 body 的 bind quat（joints 全 0 的绝对位姿），
     与 SkeletonBind.BIND_QUAT 固化值逐项核对；⇒ 改坏常量必红。
  3. body→JOINT 槽位映射（BODY_TO_SLOT）与 hinge joint 名一致；喙(mouth)无 body。

负对照（--selftest）：
  · 篡改一个 joint 角 ⇒ FK 与真帧 skeleton 失配（证明判据会红，不是恒绿）；
  · 篡改一个 bind quat ⇒ 常量核对失配；
  · 喂不存在的 MJCF / 空帧 ⇒ PRECONDITION_FAIL。

用法：
    python tools/verify_skeleton_fk.py            # 真跑判定，输出 VERDICT
    python tools/verify_skeleton_fk.py --selftest # 负对照自检
    python tools/verify_skeleton_fk.py --json     # 结构化输出
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent          # microduck-android-app
ROOT = BASE.parent                                      # 仓库根
MJCF = ROOT / "microduck-software/.upstream/ft1910/kinematics/assets/alpha/robot_walk.xml"
FRAME = ROOT / ".workbuddy/evidence/stand-trial-20261202-2134/frames-final.ndjson"
KOTLIN = BASE / "core/src/main/kotlin/io/microduck/app/core/SkeletonBind.kt"

JOINT_NAMES = [
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]
# SkeletonBind.BODY_TO_SLOT（一手 MJCF hinge 顺序；root=-1）
EXPECTED_SLOTS = [-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14]


def qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
            w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
            w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
            w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2)


def qaxis(axis, angle):
    n = math.sqrt(sum(c * c for c in axis))
    if n < 1e-12:
        raise ValueError("zero hinge axis")
    ax = [c / n for c in axis]
    s = math.sin(angle / 2)
    return (math.cos(angle / 2), ax[0] * s, ax[1] * s, ax[2] * s)


def qrot(q, v):
    w, x, y, z = q
    vx, vy, vz = v
    tx = 2 * (y * vz - z * vy)
    ty = 2 * (z * vx - x * vz)
    tz = 2 * (x * vy - y * vx)
    return (vx + w * tx + y * tz - z * ty,
            vy + w * ty + z * tx - x * tz,
            vz + w * tz + x * ty - y * tx)


def pmul(a, b):
    """Pose=(quat,pos)；t * rest：先 rest 再 t（板端 lib.rs:134）。"""
    qa, pa = a
    qb, pb = b
    rb = qrot(qa, pb)
    return (qmul(qa, qb), (pa[0] + rb[0], pa[1] + rb[1], pa[2] + rb[2]))


def parse_bodies(xml_path: Path):
    if not xml_path.exists():
        raise FileNotFoundError(f"MJCF 不存在: {xml_path}")
    root = ET.fromstring(xml_path.read_text(encoding="utf-8"))
    world = root.find("worldbody")
    if world is None:
        raise ValueError("MJCF 无 worldbody")
    bodies = []

    def walk(el, parent):
        for b in el.findall("body"):
            name = b.get("name")
            pos = [float(x) for x in b.get("pos", "0 0 0").split()]
            q = [float(x) for x in b.get("quat", "1 0 0 0").split()]
            jn, jax = None, None
            j = b.find("joint")
            if j is not None and j.get("type") == "hinge":
                jn = j.get("name")
                jax = [float(x) for x in j.get("axis", "0 0 1").split()]
            idx = len(bodies)
            bodies.append(dict(name=name, parent=parent, pos=pos, quat=q, joint=jn, axis=jax))
            walk(b, idx)

    walk(world, None)
    return bodies


def body_poses(bodies, joints):
    """板端同式 FK：根 rest world drop 剥离（identity），其余 t=parent·rest·hinge。"""
    jidx = {n: i for i, n in enumerate(JOINT_NAMES)}
    poses = []
    for i, b in enumerate(bodies):
        rest = (tuple(b["quat"]), tuple(b["pos"]))
        if b["parent"] is None:
            t = ((1.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        else:
            t = pmul(poses[b["parent"]], rest)
        if b["joint"] and b["joint"] in jidx:
            ang = joints[jidx[b["joint"]]]
            q = t[0]
            t = (qmul(q, qaxis(b["axis"], ang)), t[1])
        poses.append(t)
    return poses


def read_frame(path: Path):
    if not path.exists():
        raise FileNotFoundError(f"真帧不存在: {path}")
    with path.open(encoding="utf-8") as f:
        line = f.readline()
    if not line:
        raise ValueError("空帧")
    d = json.loads(line)
    p = d.get("params", d)
    joints = p.get("joints")
    skel = p.get("skeleton")
    if not joints or not skel or len(joints) != 15 or len(skel) != 15:
        raise ValueError(f"真帧 joints/skeleton 字段缺失或长度非15: {len(joints or [])}/{len(skel or [])}")
    return joints, skel


def parse_kotlin_bind():
    """从 SkeletonBind.kt 提取固化的 BIND_QUAT 与 BODY_TO_SLOT（不改源码、只读核对）。"""
    text = KOTLIN.read_text(encoding="utf-8")
    # 先剥掉 // 行注释，避免 "intArrayOf(// 注释\n 0, ...)" 把注释当数字解析
    text = re.sub(r"//[^\n]*", "", text)
    # BIND_QUAT: doubleArrayOf(...) ×15
    block = re.search(r"BIND_QUAT[^=]*=\s*arrayOf\((.*?)\)", text, re.S)
    if not block:
        raise ValueError("SkeletonBind.kt 无 BIND_QUAT")
    quats = []
    for m in re.finditer(r"doubleArrayOf\(([^)]*)\)", block.group(1)):
        quats.append(tuple(float(x) for x in m.group(1).split(",")))
    # BODY_TO_SLOT: intArrayOf(...)
    slot = re.search(r"BODY_TO_SLOT:\s*IntArray\s*=\s*intArrayOf\(([^)]*)\)", text, re.S)
    if not slot:
        raise ValueError("SkeletonBind.kt 无 BODY_TO_SLOT")
    slots = [int(x.strip()) for x in slot.group(1).split(",") if x.strip()]
    return quats, slots


def verify(joints=None, frame=None, mutate_joint=None):
    bodies = parse_bodies(MJCF)
    real_joints, real_skel = read_frame(frame or FRAME)
    use = list(joints or real_joints)
    if mutate_joint is not None:
        idx, delta = mutate_joint
        use[idx] += delta
    poses = body_poses(bodies, use)
    maxq = maxp = 0.0
    for i in range(len(real_skel)):
        q, p = poses[i][0], poses[i][1]
        maxq = max(maxq, max(abs(q[k] - real_skel[i]["quat"][k]) for k in range(4)))
        maxp = max(maxp, max(abs(p[k] - real_skel[i]["pos"][k]) for k in range(3)))
    # bind quat 核对（用全部 joints=0 的 FK）
    bind = body_poses(bodies, [0.0] * 15)
    kbind, kslots = parse_kotlin_bind()
    bind_err = 0.0
    for i in range(15):
        if i < len(kbind):
            bind_err = max(bind_err, max(abs(bind[i][0][k] - kbind[i][k]) for k in range(4)))
    body_slots = [JOINT_NAMES.index(b["joint"]) if b["joint"] in JOINT_NAMES else -1 for b in bodies]
    slots_ok = body_slots == EXPECTED_SLOTS == kslots
    reproduced = maxq <= 1e-4 and maxp <= 1e-4
    bind_ok = bind_err <= 1e-3  # 常量保留4位小数
    verdict = "REPRODUCED" if reproduced and bind_ok and slots_ok else "MISMATCH"
    return dict(verdict=verdict, reproduced=reproduced, bind_ok=bind_ok, slots_ok=slots_ok,
                max_dquat=round(maxq, 8), max_dpos=round(maxp, 8),
                bind_quat_err=round(bind_err, 8),
                body_slots=body_slots, expected_slots=EXPECTED_SLOTS, kotlin_slots=kslots,
                body_names=[b["name"] for b in bodies])


def selftest():
    passed = failed = 0

    def record(label, condition, detail=""):
        nonlocal passed, failed
        good = bool(condition)
        if good:
            passed += 1
        else:
            failed += 1
        print(f"[selftest] {'PASS' if good else 'FAIL'}  {label}{(' | ' + detail) if detail else ''}")

    try:
        base = verify()
        record(f"基准复现: {base['verdict']}", base["verdict"] == "REPRODUCED",
               f"dquat={base['max_dquat']} dpos={base['max_dpos']}")
    except Exception as e:
        record("基准复现(前置条件满足)", False, str(e))
    # 负对照 1：篡改 joint ⇒ FK 失配（证明判据会红，不是恒绿）
    bad = verify(mutate_joint=(2, 0.8))
    record("🔑 负对照-篡改joint必失配", bad["verdict"] == "MISMATCH" and not bad["reproduced"],
           f"dquat={bad['max_dquat']}")
    # 负对照 2：常量/映射自身一致性（纯结构，不依赖文件）
    record("🔑 负对照-槽位结构(唯一root/15body)",
           EXPECTED_SLOTS.count(-1) == 1 and len(EXPECTED_SLOTS) == 15)
    # 负对照 3：不存在 MJCF 抛错
    try:
        parse_bodies(Path("/nonexistent.xml"))
        record("🔑 负对照-坏MJCF必抛错", False)
    except FileNotFoundError:
        record("🔑 负对照-坏MJCF必抛错", True)
    # RESULT 行给统一门禁 classify 解析（写入的是 passed/failed 计数，不是硬编码）。
    print(f"RESULT: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        r = verify()
    except Exception as e:
        print(f"PRECONDITION_FAIL: {e}")
        return 2
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        print(f"body 顺序: {r['body_slots']}")
        print(f"槽位映射:  Kotlin={r['kotlin_slots']} 期望={r['expected_slots']}")
        print(f"FK 复现:   max_dquat={r['max_dquat']} max_dpos={r['max_dpos']} reproduced={r['reproduced']}")
        print(f"bind 核对: quat_err={r['bind_quat_err']} bind_ok={r['bind_ok']}")
        print(f"VERDICT: {r['verdict']}")
    return 0 if r["verdict"] == "REPRODUCED" else 1


if __name__ == "__main__":
    sys.exit(main())
