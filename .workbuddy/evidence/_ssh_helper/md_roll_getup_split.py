#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E 项离线分离判据：翻身（face-up → side / face-down）与头顶地起身分两门。

一手依据：
  * `mr65d-src-hd1910/src/mjlab_microduck/tasks/mdp.py:4354-4399` 定义本板
    face_down = yaw ⊗ pitch(+90°)、face_up = yaw ⊗ pitch(-90°)、
    on_side = yaw ⊗ roll(±90°)；pushed fall 统计 79% 侧倒 / 20% 仰躺 / 0% 俯卧。
  * `robotd/src/posture.rs:27-34` 倾角为机体系 +Z 与世界 +Z 夹角，LYING_TILT_DEG=45°，
    单靠 tilt 无法区分俯卧/仰躺（两者 tilt≈90°），必须用机体系 +X 的世界 Z 分量。
  * `s3v9_handoff_gate.json` 六个家族同仪器恢复率：face-up 0%/56.25% vs
    face-down 96.88%/93.75%、side 53.12%/78.12%（2s handoff, 12s, k=32）。
  * `recovery_course_65d_hd1910.json` 14 bank×32 姿态库；本板 MJCF 头部无地面
    碰撞几何，`head_floor` 真接触判据不可用，仅几何代理。

结论用途：E 项训练/评估必须先过 Stage-1 翻身门，再进入 Stage-2 起身门；
不依赖头部接触传感器，不宣称已训练或已上板。零板端写、零 GPU、`NOT_SHIPPABLE`。
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = HERE.parents[2]
EVID = HERE.parent
COURSE = EVID / "recovery_course_65d_hd1910.json"
HANDOFF = EVID / "s3v9_handoff_gate.json"
OUT = EVID / "roll_getup_split_plan.json"

LYING_TILT_DEG = 45.0               # robotd/src/posture.rs:27-34
SIDE_AXIS_MIN = math.sin(math.radians(45.0))  # |Y_z| >= sin45° 视为侧倒
FACE_DOWN_XZ_MAX = 0.0              # body +X 朝下/水平 = 已翻离仰躺
STAGE1_TIMEOUT_S = 4.0              # 预注册建议值，未经真机标定
STAGE2_UPRIGHT_TILT_DEG = 30.0      # md_handoff_gate.py::upright
STAGE2_UPRIGHT_Z_M = 0.08           # md_handoff_gate.py::upright


def qmul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def rot_mat(q):
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z)
    w, x, y, z = w / n, x / n, y / n, z / n
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
            [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
            [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)]]


def body_axes_z(q):
    """返回机体系 +X/+Y/+Z 在世界 +Z 上的分量与 tilt_deg。"""
    r = rot_mat(q)
    xz, yz, zz = r[2][0], r[2][1], r[2][2]
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, zz))))
    return {"x_z": xz, "y_z": yz, "z_z": zz, "tilt_deg": tilt}


def family_quat(family: str, yaw_deg: float = 0.0):
    """精确复刻 mdp.py:4388-4391（yaw=0 与任意 yaw 均验）。"""
    cy, sy = math.cos(math.radians(yaw_deg) * 0.5), math.sin(math.radians(yaw_deg) * 0.5)
    s = 2.0 ** -0.5
    yaw_q = (cy, 0.0, 0.0, sy)
    if family == "face-down":
        return qmul(yaw_q, (s, 0.0, s, 0.0))
    if family == "face-up":
        return qmul(yaw_q, (s, 0.0, -s, 0.0))
    if family == "side-left":
        return qmul(yaw_q, (s, s, 0.0, 0.0))
    if family == "side-right":
        return qmul(yaw_q, (s, -s, 0.0, 0.0))
    if family == "upright":
        return (1.0, 0.0, 0.0, 0.0)
    raise ValueError(family)


def stage1_rolled_out(q) -> dict:
    """Stage-1 脱仰躺门：tilt>45° 且 (body +X 朝下/水平 或 |Y_z|>=sin45°)。"""
    a = body_axes_z(q)
    side = abs(a["y_z"]) >= SIDE_AXIS_MIN
    prone = a["x_z"] <= FACE_DOWN_XZ_MAX
    lying = a["tilt_deg"] > LYING_TILT_DEG
    return {"lying": lying, "side": side, "prone": prone,
            "passed": bool(lying and (side or prone)), **a}


def build_plan() -> dict:
    course = json.loads(COURSE.read_text(encoding="utf-8"))
    hg = json.loads(HANDOFF.read_text(encoding="utf-8"))
    fams = hg["families"]
    face_up = [fams["home face-up"]["rec"], fams["rj face-up"]["rec"]]
    face_down = [fams["home face-down"]["rec"], fams["rj face-down"]["rec"]]
    side = [fams["home side"]["rec"], fams["rj side"]["rec"]]
    banks = {b["spec"]["kind"]: b for b in course["banks"]
             if b["spec"]["kind"] not in ("front", "crouch")}
    q_examples = {k: stage1_rolled_out(family_quat(family))
                  for k, family in (("face-up", "face-up"), ("face-down", "face-down"),
                                    ("side-left", "side-left"), ("side-right", "side-right"),
                                    ("upright", "upright"))}
    return {
        "schema": "md-roll-getup-split-v1",
        "source": {
            "orientation": "mr65d-src-hd1910/src/mjlab_microduck/tasks/mdp.py:4354-4399",
            "posture": "robotd/src/posture.rs:27-34",
            "handoff": "s3v9_handoff_gate.json (2.0s handoff, 12s, k=32, 256-env)",
            "course": "recovery_course_65d_hd1910.json",
        },
        "why_split": {
            "face_up_rec_pct": face_up, "face_down_rec_pct": face_down, "side_rec_pct": side,
            "gain_face_up_to_face_down_pp": [round(d - u, 2) for u, d in zip(face_up, face_down)],
            "gain_face_up_to_side_pp": [round(s - u, 2) for u, s in zip(face_up, side)],
            "conclusion": "同一 S3v9 学生策略，先把仰躺翻成俯卧/侧倒即可把恢复率从 0/56.25% 提到 96.88/93.75%（俯卧）或 53.12/78.12%（侧倒）；翻身与起身是两个独立问题，须分门训练与判决。",
        },
        "stage1_roll_gate": {
            "start": "face-up: tilt>45° 且 body +X 世界 Z >= +0.707 (mdp.py:4389)",
            "success": f"tilt>{LYING_TILT_DEG:g}° 且 (body +X 世界 Z <= {FACE_DOWN_XZ_MAX:g} 或 |body +Y 世界 Z| >= {SIDE_AXIS_MIN:.4f})",
            "timeout_s_suggested": STAGE1_TIMEOUT_S,
            "head_contact_sensor_available": course["config"]["head_floor"]["contact_sensor_available"],
            "no_head_floor_reliance": True,
            "orientation_examples": q_examples,
        },
        "stage2_getup_gate": {
            "start": "Stage-1 已通过后才启用（不再把 face-up 直接交起身策略）",
            "upright": f"tilt<{STAGE2_UPRIGHT_TILT_DEG:g}° 且 z>{STAGE2_UPRIGHT_Z_M:g}m (md_handoff_gate.py::upright)",
            "families": ["home face-down", "home side", "rj face-down", "rj side"],
        },
        "course_banks_used": {
            k: {"poses": len(v["poses"]),
                "head_ground_proxy_count": sum(1 for p in v["poses"] if p.get("head_ground_proxy"))}
            for k, v in banks.items()
        },
        "boundary": "离线判据与量化取证；未训练、未上板，四方向晋升阈值仍 UNVERIFIED_FOR_BOARD；ship_verdict=NOT_SHIPPABLE",
    }


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    for yaw in (0.0, 37.0, -123.0, 179.0):
        fu = stage1_rolled_out(family_quat("face-up", yaw))
        fd = stage1_rolled_out(family_quat("face-down", yaw))
        sl = stage1_rolled_out(family_quat("side-left", yaw))
        sr = stage1_rolled_out(family_quat("side-right", yaw))
        up = stage1_rolled_out(family_quat("upright", yaw))
        ck(f"yaw{yaw:g}_face_up_is_start_not_rolled",
           not fu["passed"] and fu["x_z"] > 0.99 and fu["tilt_deg"] > 89.0)
        ck(f"yaw{yaw:g}_face_down_passes_stage1", fd["passed"] and fd["prone"] and fd["x_z"] < -0.99)
        ck(f"yaw{yaw:g}_both_sides_pass_stage1", sl["passed"] and sr["passed"]
           and sl["side"] and sr["side"] and abs(sl["y_z"]) > 0.99 and abs(sr["y_z"]) > 0.99)
        ck(f"yaw{yaw:g}_upright_rejected", not up["passed"] and up["tilt_deg"] < 1.0)
    p = build_plan()
    ck("handoff_gap_positive", all(x > 0 for x in p["why_split"]["gain_face_up_to_face_down_pp"])
       and all(x > 0 for x in p["why_split"]["gain_face_up_to_side_pp"]))
    ck("no_head_floor_reliance", p["stage1_roll_gate"]["no_head_floor_reliance"]
       and p["stage1_roll_gate"]["head_contact_sensor_available"] is False)
    ck("course_bank_sizes", sum(v["poses"] for v in p["course_banks_used"].values()) == 96)
    ck("posture_threshold_consistent", LYING_TILT_DEG == 45.0)
    passed = sum(1 for _, ok in checks if ok)
    for n, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {n}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    p = build_plan()
    OUT.write_text(json.dumps(p, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(p, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
