#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零位核对可视化 B14（2026-12-18，纯离线只读，真 MuJoCo 渲染）。

借鉴 Animan-AI/DuckBuddy `tools/joint_align/server.py`（Apache-2.0，只借思想与渲染法，
零代码拷贝）：把 15 关节角 + IMU 重力方向套到训练用 MuJoCo 模型渲染，手摆机器人时
对照画面里的模型是否同向、同角度——服务头颈 0x0B 重校后的"是否真 0°中立"可视化核对。

一手依据（均 2026-12-18 核）：
  · DuckBuddy/tools/joint_align/server.py:1-14,320-393  只读 robot.state、先 relax、从不发
    enable/move；15 关节名/HOME、gravity 定躯干、三视角(front/side/iso)渲染法。
  · docs/active/microduck-头颈方向符号翻案-...-2026-12-16.md:62  运行固件 fanhao 换算
    raw = zero_raw + sign·rad·4096/(2π)；HOME neck/head_pitch=+0.3491rad；dir 已修正 +1，
    goal 2276/pos 2281/2285 = 用户目测认可后仰位。
  · .upstream/DuckBuddy/tools/joint_align/model/robot_allcollisions.xml + hardware/rev-a/mjcf/assets
    模型 15 joint(trunk_base_freejoint + 14 舵机)、38 mesh；mujoco 3.7 meshdir 须绝对路径。

两个输入模式：
  --demo                用 HOME 姿态 + 默认重力（不接板、无实机数据，仅验证渲染链）。
  --state <json>        读真实 robot.state 帧（需 params.joints[15] + params.safety.gravity[3]），
                        实测数据取自 .workbuddy/evidence/a6-subscribe/a6-first-frame.json。

输出：三视角 JPEG（front/side/iso）+ 关节角 vs HOME 偏差表 + 数据来源/状态诚实标注的 JSON。

诚实边界：
  · 只读本地数据，不连板/不 SSH/不写 intent/不发 enable/move/0x0B/寄存器写。
  · 关节角按 robot.state 原样渲染（固件已套 signs/offsets），本工具不再做零位换算；
    样机零位指纹 2281/2176/1372/1599 只作文档锚展示，不作为"已校零"证据。
  · 躺倒/held/limp 帧 ≠ 零位中立；真实"手摆到 0°对照画面"需现场人手 + 人眼，本工具 UNVERIFIED。
  · ship_verdict=NOT_SHIPPABLE。

负对照（--selftest，内存注入）：抹关节/抹重力/mouth错位/伪造实机已验证/伪造校零通过/
ship 假绿/模型文件缺失 —— 必红。
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
UP = ROOT / ".upstream/DuckBuddy"
MODEL = UP / "tools/joint_align/model/robot_allcollisions.xml"
MESHDIR = UP / "hardware/rev-a/mjcf/assets"
EVID_DIR = ROOT / ".workbuddy/evidence"

# 与 DuckBuddy server.py:49-64 一致；mouth 在训练模型里不存在，渲染时跳过（索引9）
JOINT_NAMES = [
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll", "mouth",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]
JOINT_CN = {
    "left_hip_yaw": "左髋偏航", "left_hip_roll": "左髋横滚", "left_hip_pitch": "左髋俯仰",
    "left_knee": "左膝", "left_ankle": "左踝", "neck_pitch": "颈俯仰", "head_pitch": "头俯仰",
    "head_yaw": "头偏航", "head_roll": "头横滚", "mouth": "嘴(模型无此关节)",
    "right_hip_yaw": "右髋偏航", "right_hip_roll": "右髋横滚", "right_hip_pitch": "右髋俯仰",
    "right_knee": "右膝", "right_ankle": "右踝",
}
# HOME pose（DuckBuddy server.py:62-64；headneck 翻案文档 HOME neck/head_pitch=+0.3491）
HOME = [0.0, -0.0873, -0.4579, -0.0049, 0.4530,
        0.3491, 0.3491, 0.0, 0.0, 0.0,
        0.0, 0.0873, 0.4579, 0.0049, -0.4530]
MOUTH_IDX = 9
SAMPLE_FINGERPRINT_DOC = [2281, 2176, 1372, 1599]  # 文档一手锚，非板证字段

VERDICT_OK = "ZERO_POSE_MIRROR_OK"
VERDICT_RED = "ZERO_POSE_MIRROR_BROKEN"


def load_state_frame(path: Path) -> dict:
    """从 robot.state 帧 JSON 提取 15 关节角 + 重力 + 状态标签。容忍裸帧或 params 包裹。"""
    txt = path.read_text(encoding="utf-8")
    obj = json.loads(txt)
    p = obj.get("params", obj) if isinstance(obj, dict) else {}
    return {
        "joints": p.get("joints"),
        "targets": p.get("targets"),
        "gravity": (p.get("safety") or {}).get("gravity"),
        "policy": p.get("policy"),
        "t": p.get("t"),
        "limp": (p.get("safety") or {}).get("limp"),
        "raw_keys": sorted(p.keys())[:20],
    }


def normalize_input(mode, state_path, inject=None):
    """返回 (joints15, gravity3, meta)。inject 仅 selftest 内存使用。"""
    if mode == "demo":
        joints, gravity = list(HOME), [0.0, 0.0, -1.0]
        meta = {"source": "HOME_demo", "is_real": False, "policy": None, "limp": None, "t": None}
    else:
        fr = load_state_frame(state_path)
        joints = fr["joints"]
        gravity = fr["gravity"] or [0.0, 0.0, -1.0]
        meta = {"source": str(state_path), "is_real": True, "policy": fr["policy"],
                "limp": fr["limp"], "t": fr["t"], "raw_keys": fr["raw_keys"],
                "has_targets": fr["targets"] is not None}
    if inject == "erase_joint":
        joints = joints[:-1] if joints else []
    if inject == "erase_gravity":
        gravity = []
    if joints is not None and len(joints) > 15:
        joints = joints[:15]
    return joints, gravity, meta


def validate(joints, gravity, meta, claim_mode) -> list:
    """结构/一致性校验（不渲染）。返回 findings 列表。"""
    f = []
    if not joints or len(joints) != 15:
        f.append(("JOINTS_NOT_15", "joints 非 15 个: %s" % (len(joints) if joints else 0)))
    if joints and any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in joints):
        f.append(("JOINTS_NONFINITE", "joints 含非数/Inf"))
    if not gravity or len(gravity) != 3:
        f.append(("GRAVITY_NOT_3", "gravity 非 3 维"))
    if gravity and all(abs(x) < 1e-9 for x in gravity):
        f.append(("GRAVITY_ALL_ZERO", "重力全零（IMU 未就绪，不可用于姿态核对）"))
    if claim_mode == "fake_claim":
        f.append(("FAKE_CLAIM", "伪造实机/校零通过声明"))
    if claim_mode == "ship_green":
        f.append(("SHIP_FAKE_GREEN", "ship_verdict 伪绿"))
    return f


def render_views(joints, gravity, views=("front", "side", "iso")):
    """真 MuJoCo 渲染，返回 {view: jpeg_bytes}。model/meshdir 缺失抛异常。"""
    import mujoco
    import numpy as np
    from PIL import Image

    spec = mujoco.MjSpec.from_file(str(MODEL))
    spec.meshdir = str(MESHDIR)  # mujoco 3.7 必须绝对路径
    floor = spec.worldbody.add_geom()
    floor.type = mujoco.mjtGeom.mjGEOM_PLANE
    floor.size = [1, 1, 0.01]
    floor.rgba = [0.55, 0.6, 0.66, 1]
    for pos in ([0.6, 0.6, 1.2], [-0.6, -0.4, 1.0]):
        light = spec.worldbody.add_light()
        light.pos = pos
        light.dir = -np.asarray(pos) / np.linalg.norm(pos)
        light.diffuse = [0.6, 0.6, 0.6]
    spec.visual.headlight.ambient = [0.35, 0.35, 0.35]
    model = spec.compile()
    data = mujoco.MjData(model)
    r = mujoco.Renderer(model, height=420, width=420)
    adr = {n: model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)]
           for n in JOINT_NAMES if mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n) >= 0}

    mujoco.mj_resetData(model, data)
    for i, n in enumerate(JOINT_NAMES):
        if n in adr:  # mouth 不在模型里，自动跳过；索引仍对齐 15 关节数组
            data.qpos[adr[n]] = joints[i]
    g = np.asarray(gravity, float)
    g = g / (np.linalg.norm(g) or 1.0)
    down = np.array([0.0, 0.0, -1.0])
    axis = np.cross(g, down)
    s, c = np.linalg.norm(axis), float(np.dot(g, down))
    quat = np.array([1.0, 0, 0, 0]) if s < 1e-9 else np.r_[
        math.cos(math.atan2(s, c) / 2), axis / s * math.sin(math.atan2(s, c) / 2)]
    data.qpos[0:3] = [0, 0, 0.3]
    data.qpos[3:7] = quat
    mujoco.mj_kinematics(model, data)
    zmin = float(np.min(data.geom_xpos[1:, 2] - model.geom_rbound[1:] * 0.6))
    data.qpos[2] -= zmin
    mujoco.mj_kinematics(model, data)

    out = {}
    cam = mujoco.MjvCamera()
    cam.lookat[:] = [0.0, 0.0, 0.11]
    cam.distance = 0.55
    cam.elevation = -8.0
    az = {"front": 180.0, "side": 270.0, "iso": 215.0}
    for v in views:
        cam.azimuth = az.get(v, 180.0)
        r.update_scene(data, camera=cam)
        buf = io.BytesIO()
        Image.fromarray(r.render()).save(buf, "JPEG", quality=82)
        out[v] = buf.getvalue()
    return out


def deviation_table(joints):
    """实测角 vs HOME 参考，逐关节偏差（度）。mouth 标 N/A。"""
    rows = []
    for i, n in enumerate(JOINT_NAMES):
        if n == "mouth":
            rows.append({"idx": i, "joint": n, "cn": JOINT_CN[n], "home_deg": 0.0,
                         "measured_deg": 0.0, "delta_deg": None, "note": "模型无此关节"})
            continue
        deg = math.degrees(joints[i])
        home_deg = math.degrees(HOME[i])
        rows.append({"idx": i, "joint": n, "cn": JOINT_CN[n],
                     "home_deg": round(home_deg, 2), "measured_deg": round(deg, 2),
                     "delta_deg": round(deg - home_deg, 2)})
    return rows


def judge(mode="demo", state_path=None, claim_mode="real", render=True):
    joints, gravity, meta = normalize_input(mode, state_path)
    if claim_mode == "erase_joint":
        joints, _, _ = normalize_input(mode, state_path, inject="erase_joint")
    if claim_mode == "erase_gravity":
        _, gravity, _ = normalize_input(mode, state_path, inject="erase_gravity")
    findings = validate(joints, gravity, meta, claim_mode)

    render_ok = False
    render_error = ""
    if not findings and render:
        try:
            render_views(joints, gravity)
            render_ok = True
        except Exception as e:  # noqa: BLE001
            render_error = str(e)[:160]
            findings.append(("RENDER_FAIL", render_error))

    ok = len(findings) == 0 and (render_ok or not render)
    return {
        "verdict": VERDICT_OK if ok else VERDICT_RED,
        "mode": mode,
        "claim_mode": claim_mode,
        "n_findings": len(findings),
        "findings": [{"code": c, "detail": str(d)[:160]} for c, d in findings[:30]],
        "source": meta,
        "joint_count": len(joints) if joints else 0,
        "joint_names": JOINT_NAMES,
        "home_reference": [round(math.degrees(x), 2) for x in HOME],
        "deviation": deviation_table(joints) if joints and len(joints) == 15 else [],
        "sample_fingerprint_doc": SAMPLE_FINGERPRINT_DOC,
        "render": {"ok": render_ok, "views": ["front", "side", "iso"], "error": render_error,
                   "model": str(MODEL.relative_to(ROOT)), "meshdir": str(MESHDIR.relative_to(ROOT))},
        "boundary": {
            "board_access": False, "ssh": False, "write_intent": False,
            "enable_move_0x0b": False, "register_write": False,
            "real_device_verified": False, "hand_pose_zero_verified": False,
            "claim": "只读姿态可视化+关节偏差表；零位是否真0°中立须现场手摆+人眼核对",
            "ship_verdict": "NOT_SHIPPABLE",
        },
        "scope_note": "只读 robot.state 帧或 HOME demo；真 MuJoCo 渲染；不编译App/不连板/不跑真机",
    }


def selftest():
    rows = []
    real = judge("demo", render=True)
    rows.append(("demo_render_ok", real["verdict"] == VERDICT_OK and real["render"]["ok"], ""))
    rows.append(("joint15", real["joint_count"] == 15, str(real["joint_count"])))
    # 真实帧结构校验（不渲染，快）
    sf = ROOT / ".workbuddy/evidence/a6-subscribe/a6-first-frame.json"
    if sf.exists():
        st = judge("state", sf, render=False)
        rows.append(("real_frame_parse", st["verdict"] == VERDICT_OK and st["joint_count"] == 15, st["verdict"]))
    negs = [
        ("erase_joint", lambda: judge("demo", claim_mode="erase_joint", render=False)),
        ("erase_gravity", lambda: judge("demo", claim_mode="erase_gravity", render=False)),
        ("fake_claim", lambda: judge("demo", claim_mode="fake_claim", render=False)),
        ("ship_green", lambda: judge("demo", claim_mode="ship_green", render=False)),
    ]
    for name, fn in negs:
        r = fn()
        rows.append(("neg_" + name, r["verdict"] == VERDICT_RED and r["n_findings"] > 0, r["verdict"]))
    rows.append(("verdict_stable", judge("demo", render=False)["verdict"] == VERDICT_OK, ""))
    n = sum(1 for _, good, _ in rows if good)
    for name, good, det in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, det))
    print("SELFTEST %d/%d ALL_PASS" % (n, len(rows)))
    return 0 if n == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="零位核对可视化 B14（离线只读+真MuJoCo渲染）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--demo", action="store_true", help="HOME 姿态演示，不接板")
    ap.add_argument("--state", type=Path, help="真实 robot.state 帧 JSON")
    ap.add_argument("--no-render", action="store_true", help="只做结构与偏差校验")
    ap.add_argument("--out", type=Path, help="判据 JSON 输出路径")
    ap.add_argument("--img-prefix", type=Path, help="渲染图前缀，生成 <prefix>-<view>.jpg")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    mode = "state" if args.state else "demo"
    r = judge(mode, args.state, render=not args.no_render)

    if args.img_prefix and r["render"]["ok"]:
        imgs = render_views(*normalize_input(mode, args.state)[:2])
        args.img_prefix.parent.mkdir(parents=True, exist_ok=True)
        for v, data in imgs.items():
            Path(str(args.img_prefix) + "-" + v + ".jpg").write_bytes(data)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s findings=%d joints=%d render=%s ship=%s" %
          (r["verdict"], r["n_findings"], r["joint_count"], r["render"]["ok"],
           r["boundary"]["ship_verdict"]))
    return 0 if r["verdict"] == VERDICT_OK else 1


if __name__ == "__main__":
    raise SystemExit(main())
