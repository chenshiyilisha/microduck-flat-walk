#!/usr/bin/env python3
"""50Hz 仿真 tick 级帧 → 补真机录制 BLOCKED 留判据缺口（零写板）。

背景：真机 50Hz 录制 md_duck_rec_capture.py 因板离线 BLOCKED，导致
  md_imu_gyro_consistency / md_evidence_resolution / fall-onset 停在 UNVERIFIED_RESOLUTION。
仿真能提供真机拿不到的 tick 级干净真值帧：dt 严格 20ms、gravity/gyro 运动学自洽。

本工具做三件事（不冒充真机）：
  1. 运动学自洽构造 50Hz 帧：积分 body-frame 角速度得 quat，重力从 quat 反推
     (safety.gravity 权威路径)，gyro=ω ⇒ dg/dt=-ω×g 由构造成立（一手 judge_block.py 口径)。
  2. 喂给真判据 md_imu_gyro_consistency_judge.judge()：真值帧应
     IMU_POSE_CONSISTENT 且 capture_resolution PASS；证据落 .workbuddy/evidence/。
  3. 负对照：篡改重力 / 急转(ω=8rad/s)篡改 gyro / 降采样到 120ms ⇒ 必不判 CONSISTENT（判据会红）。
     灵敏度边界：正常走路 ω=0.5 下 dt·ω×g≈0.6°，陀螺反号仅 1.2° < 判据 5° 容差，
     翻不红是判据设计的正确行为（不是漏检）；急转场景才该红。

铁律：这是仿真真值，不是真机验收；sim 帧解决「分辨率不足」的方法学缺口，
      真机 "是否存在 IMU 异常" 仍 UNVERIFIED（板离线）。ship_verdict 不变。

用法：
  python tools/verify_sim_50hz_baseline.py            # 主判定 VERDICT
  python tools/verify_sim_50hz_baseline.py --selftest  # RESULT: N passed
"""
from __future__ import annotations

import argparse
import importlib.util
import math
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parent
JUDGE = ROOT / ".workbuddy/scripts/microduck-stable-motion/md_imu_gyro_consistency_judge.py"
EVIDENCE = ROOT / ".workbuddy/evidence/sim-50hz-baseline-20261211"
DT = 0.02

# 权威重力（世界系），与 judge 的 upright [0,0,-1] 一致
G_WORLD = (0.0, 0.0, -1.0)


def qmul(a, b):
    w1, x1, y1, z1 = a
    w2, x2, y2, z2 = b
    return (
        w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2,
        w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
        w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2,
        w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2,
    )


def qaxis(axis, angle):
    n = math.sqrt(sum(c * c for c in axis)) or 1.0
    ax = [c / n for c in axis]
    s = math.sin(angle / 2)
    return (math.cos(angle / 2), ax[0] * s, ax[1] * s, ax[2] * s)


def quat_to_mat(q):
    w, x, y, z = q
    return (
        (1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)),
        (2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)),
        (2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)),
    )


def gravity_trunk(q):
    """trunk frame 重力 = R(quat)^T · G_world；判据权威路径 safety.gravity。"""
    m = quat_to_mat(q)
    return [sum(m[r][c] * G_WORLD[r] for r in range(3)) for c in range(3)]


def norm(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def gen_frames(n=60, omega=(0.0, 0.5, 0.0), dt=DT, mode="truth"):
    """运动学自洽 50Hz 帧。mode: truth/corrupt_gravity/corrupt_gyro/lowres。"""
    eff_dt = 6 * dt if mode == "lowres" else dt
    q = (1.0, 0.0, 0.0, 0.0)
    frames = []
    speed = math.sqrt(sum(c * c for c in omega))
    dq = qaxis(omega, speed * eff_dt) if speed > 1e-12 else (1.0, 0.0, 0.0, 0.0)
    for k in range(n):
        g = gravity_trunk(q)
        gyro = list(omega)
        if mode == "corrupt_gravity" and k > 0 and k % 5 == 0:
            g = norm([0.9, 0.0, -0.4])  # 制造 >5° 姿态跳变，gyro 不变 ⇒ 物理不可能
        if mode == "corrupt_gyro" and k > 0 and k % 5 == 0:
            gyro = [omega[0], -omega[1], omega[2]]  # 陀螺反号，gravity 正常 ⇒ 假红
        frames.append({
            "t": round(k * eff_dt, 6),
            "policy": "walk",
            "safety": {"gravity": g, "limp": False, "fallen": False},
            "imu": {"gyro": gyro, "quat": list(q)},
        })
        q = qmul(q, dq)
    return frames


def load_judge():
    if not JUDGE.exists():
        raise FileNotFoundError(f"判据不存在: {JUDGE}")
    spec = importlib.util.spec_from_file_location("md_imu_judge", JUDGE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_frames(frames, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for fr in frames:
            f.write(__import__("json").dumps(fr, ensure_ascii=False) + "\n")


def verify():
    judge = load_judge()
    truth = gen_frames()
    r = judge.judge(truth)
    # 真值帧判据契约：物理一致 + 分辨率 PASS
    consistent = r["verdict"] == "IMU_POSE_CONSISTENT"
    res = next((c for c in r.get("checks", []) if c.get("name") == "capture_resolution"), None)
    res_ok = res is not None and res.get("status") == "PASS"
    # 落证据
    write_frames(truth, EVIDENCE / "frames-50hz-truth.ndjson")
    (EVIDENCE / "judge-truth.json").write_text(
        __import__("json").dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "verdict": "BASELINE_OK" if (consistent and res_ok) else "BASELINE_FAIL",
        "consistent": consistent,
        "res_ok": res_ok,
        "judge_verdict": r["verdict"],
        "stats": r.get("stats"),
        "checks": r.get("checks"),
        "evidence": str(EVIDENCE),
    }


def selftest():
    judge = load_judge()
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
        rec("基准: 真值帧 IMU 一致 + 分辨率 PASS", base["verdict"] == "BASELINE_OK")
    except Exception as e:
        rec(f"基准前置({e})", False)

    r_cg = judge.judge(gen_frames(mode="corrupt_gravity"))
    rec("负对照-篡改重力必不CONSISTENT", r_cg["verdict"] != "IMU_POSE_CONSISTENT")

    # gyro 篡改灵敏度需急转量级（ω=8 rad/s，kissqy chip 姿态跳变场景）：
    # 正常走路 ω=0.5 下 dt*ω×g≈0.6°，反号仅 1.2°，低于 5° 容差翻不红（判据灵敏度边界，非 bug）。
    r_cy = judge.judge(gen_frames(omega=(0.0, 8.0, 0.0), mode="corrupt_gyro"))
    rec("负对照-急转篡改gyro必不CONSISTENT", r_cy["verdict"] != "IMU_POSE_CONSISTENT")

    r_lr = judge.judge(gen_frames(mode="lowres"))
    res_lr = next((c for c in r_lr.get("checks", []) if c.get("name") == "capture_resolution"), None)
    rec("负对照-120ms降采样分辨率必不PASS",
        res_lr is None or res_lr.get("status") != "PASS")

    # 纯函数自证：gravity 单位且竖直时 [0,0,-1]
    g0 = gravity_trunk((1.0, 0.0, 0.0, 0.0))
    rec("基准-单位quat重力=[0,0,-1]",
        all(abs(a - b) < 1e-9 for a, b in zip(g0, G_WORLD)))

    print(f"RESULT: {passed} passed, {failed} failed")
    return 0 if failed == 0 else 1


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
    print("=== 50Hz 仿真 tick 级基线验证（仿真真值，非真机验收）===")
    print(f"判据 verdict: {r['judge_verdict']}")
    print(f"capture_resolution PASS: {r['res_ok']}")
    print(f"物理一致: {r['consistent']}  stats={r['stats']}")
    print(f"证据: {r['evidence']}/judge-truth.json")
    print(f"VERDICT: {r['verdict']}")
    print("NOTE: 仿真解决分辨率方法学缺口；真机 IMU 是否异常仍 UNVERIFIED（板离线）。")
    return 0 if r["verdict"] == "BASELINE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
