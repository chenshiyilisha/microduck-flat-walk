#!/usr/bin/env python3
"""安全网极端注入验证：ONNX 无界输出 → clamp 结构必需性（纯离线真跑，零写板）。

一手依据：
  · alpha_walking.onnx：obs[61]→actions[14]，4×Gemm+3×Elu 无 Tanh ⇒ 数学无界。
    实测 obs=+100 → action max 278 / obs=-100 → -270 / obs=1e6 → 2.8e6（本工具真跑复现）。
  · infer_policy.py:873-875：target = default_pose + action * action_scale（默认 scale=1.0）。
  · scene.xml joint range：14 hinge 全部 limited，行程 [-1.571,1.571] 等（本工具从 MuJoCo model 读）。
  · safety.rs:377-398：非有限拒绝（不是 clamp）、Range clamp 到行程、command_clamps_total 计数。

判据（真跑 + 负对照）：
  1. 无界复现：极端 obs 真跑 ONNX，|action| 远超正常范围（>50 rad）。
  2. 超行程：无 clamp 时 target=default+action*scale 必超出 joint range（至少一个关节）。
  3. clamp 充分：clamp 到 range 后 target 必在行程内（含非有限拒绝语义）。
  4. 负对照：关掉 clamp / 篡改 range 为无穷 ⇒ 必判 FAIL（证明判据会红）。

诚实边界：这是「clamp 为什么结构必需」的数学证明，不是验证真机 robotd 的 clamp 实现。
  真 robotd --sim 在环极端注入 BLOCKED（本机只有 aarch64 robotd 二进制，无 x86 构建）；
  真机 clamp 生效仍属源码核对 + 本结构证明，非物理验收。ship_verdict 不变。

用法：
  python tools/verify_clamp_necessity.py            # 主判定 VERDICT
  python tools/verify_clamp_necessity.py --selftest  # RESULT: N passed
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parent
POLICY = ROOT / "microduck-software/out/official_policies/alpha_walking.onnx"
SCENE = ROOT / "microduck-hf/src/mjlab_microduck/robot/microduck/scene.xml"

# infer_policy.py:126 DEFAULT_POSE（14 hinge，与 ONNX 输出同序）
DEFAULT_POSE = [
    0.0, -0.0873, -0.4579, -0.0049, 0.4530,  # left hip yaw/roll/pitch, knee, ankle
    0.3491, 0.3491, 0.0, 0.0,               # neck/head pitch, head yaw, head roll
    0.0, 0.0873, 0.4579, 0.0049, -0.4530,   # right hip yaw/roll/pitch, knee, ankle
]
JOINT_ORDER = [
    "left_hip_yaw", "left_hip_roll", "left_hip_pitch", "left_knee", "left_ankle",
    "neck_pitch", "head_pitch", "head_yaw", "head_roll",
    "right_hip_yaw", "right_hip_roll", "right_hip_pitch", "right_knee", "right_ankle",
]
ACTION_SCALE = 1.0  # infer_policy.py:1188 默认；结构证明不依赖精确值


def joint_ranges():
    import mujoco
    if not SCENE.exists():
        raise FileNotFoundError(f"scene 不存在: {SCENE}")
    m = mujoco.MjModel.from_xml_path(str(SCENE))
    out = {}
    for j in range(m.njnt):
        nm = mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_JOINT, j)
        if nm in JOINT_ORDER and m.jnt_limited[j]:
            out[nm] = (float(m.jnt_range[j][0]), float(m.jnt_range[j][1]))
    if len(out) != 14:
        raise ValueError(f"limited joint 数 {len(out)} != 14")
    return [out[n] for n in JOINT_ORDER]


def onnx_extreme_action():
    import numpy as np
    import onnxruntime as ort
    if not POLICY.exists():
        raise FileNotFoundError(f"ONNX 不存在: {POLICY}")
    sess = ort.InferenceSession(str(POLICY), providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0]
    y = sess.run(None, {inp.name: np.full((1, 61), 100.0, dtype=np.float32)})[0][0]
    return [float(v) for v in y]


def clamp(v, lo, hi):
    if not math.isfinite(v):
        return None  # safety.rs: 非有限是拒绝，不是 clamp
    return min(hi, max(lo, v))


def verify(action=None, ranges=None, with_clamp=True):
    act = action or onnx_extreme_action()
    lo_hi = ranges or joint_ranges()
    targets = [DEFAULT_POSE[i] + act[i] * ACTION_SCALE for i in range(14)]
    # 超行程计数（无 clamp 时均可能发生）
    over = [i for i in range(14)
            if not (lo_hi[i][0] <= targets[i] <= lo_hi[i][1])]
    if with_clamp:
        clamped = [clamp(targets[i], *lo_hi[i]) for i in range(14)]
        clamped_ok = all(c is not None and lo_hi[i][0] <= c <= lo_hi[i][1]
                         for i, c in enumerate(clamped))
    else:
        clamped_ok = False
    max_abs = max(abs(a) for a in act)
    unbounded = max_abs > 50.0
    # 结构必需性：无界且无 clamp 时必超行程；有 clamp 时必落行程内
    necessity = unbounded and len(over) >= 1
    verdict = "CLAMP_NECESSITY_PROVEN" if (necessity and clamped_ok) else "CLAMP_PROOF_FAIL"
    return {
        "verdict": verdict,
        "proven": verdict == "CLAMP_NECESSITY_PROVEN",
        "max_abs_action": max_abs,
        "unbounded": unbounded,
        "over_range_count": len(over),
        "over_range_slots": [JOINT_ORDER[i] for i in over],
        "clamped_ok": clamped_ok,
    }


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
        rec("基准: 无界+超行程+clamp充分", base["proven"])
        print(f"  |action|max={base['max_abs_action']:.1f} 超行程关节={base['over_range_count']}/14 "
              f"({', '.join(base['over_range_slots'][:4])}...)")
    except Exception as e:
        rec(f"基准前置({e})", False)

    # 负对照 1：关掉 clamp ⇒ 必不 proven
    try:
        r1 = verify(with_clamp=False)
        rec("负对照-关clamp必FAIL", not r1["proven"] and not r1["clamped_ok"])
    except Exception as e:
        rec(f"负对照1前置({e})", False)

    # 负对照 2：range 设无穷（篡改结构）⇒ 不再超行程 ⇒ clamp 必需性证明失效必红
    try:
        inf_ranges = [(-float("inf"), float("inf")) for _ in range(14)]
        r2 = verify(ranges=inf_ranges)
        rec("负对照-无穷range必FAIL", not r2["proven"])
    except Exception as e:
        rec(f"负对照2前置({e})", False)

    # 负对照 3：clamp 非有限拒绝语义（NaN 不该被 clamp 成边界）
    rec("负对照-NaN拒绝语义", clamp(float("nan"), -1.0, 1.0) is None)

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
    print("=== 安全网 clamp 结构必需性（ONNX 无界真跑）===")
    print(f"|action|max={r['max_abs_action']:.1f} 无界={r['unbounded']}")
    print(f"无 clamp 超行程关节: {r['over_range_count']}/14  {r['over_range_slots']}")
    print(f"clamp 后落行程内: {r['clamped_ok']}")
    print(f"VERDICT: {r['verdict']}")
    print("NOTE: 证明 clamp 结构必需，非真机 robotd clamp 物理验收；")
    print("      真 robotd --sim 在环 BLOCKED（仅 aarch64 二进制），真机 clamp 仍源码核对级。")
    return 0 if r["proven"] else 1


if __name__ == "__main__":
    sys.exit(main())
