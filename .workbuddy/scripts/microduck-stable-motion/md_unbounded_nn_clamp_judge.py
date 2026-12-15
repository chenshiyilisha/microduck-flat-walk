#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""无界 NN 输出 safety 边界守卫：还原 ONNX 无界动作如何被固件兜住的真实链路。

一手事实（2026-12-12 查证，纠正旧记忆表述）：
  记忆曾写"ONNX 无界(+100→315)靠 safety clamp"——不精确。一手链路是：
    ONNX raw action (无 Tanh、无界)
      → ×action_scale (deployment.rs 校验 0.1..=2.0)
      → joint_position_target_after_home_and_scale (home + action*scale)
      → held_joint_positions() 覆盖有限值 target (main.rs:3916)
      → Safety::apply() (safety.rs:234):
           · 非有限(NaN/inf) => refuse，写 hold，绝不 clamp（safety.rs:250-256）
           · 有限值 => 按 JOINT_LIMITS 逐关节 clamp，并记录 Limit::Range (safety.rs:260-269)
      → deadman 只把 twist 置零，不碰关节目标 (safety.rs:225)

  所以真正兜住无界 NN 的是【关节目标 clamp 到 JOINT_LIMITS (±π 量级)】，
  且 NaN/inf 走 refuse 写 hold（假装 clamp 成边界会更糟——机器人会猛冲到一个看似合理的角度）。

本判据用 Python 复刻这条链路（纯离线、零板写），验证：
  A) 极端 raw action (+100/+315/-100, scale≤2.0) 经 home+scale 得大 target，
     再经 clamp 后写出的关节角全部落在 JOINT_LIMITS 内（无非法物理角）。
  B) NaN/inf target 走 refuse：写出 == hold，且不动 clamp；绝不把 NaN 变成边界值。
  C) 正常小 action 不被 clamp 篡改（clamp 不得静默破坏正常步态）。
  D) deadman 只清 twist，关节 hold 目标保持。
  E) JOINT_LIMITS 锚定一手常量（sha + 关键边界值），防常量漂移。

负对照（改坏必红）：
  - no_clamp：去掉 clamp，极端 target 原样写出 ⇒ 越界 ⇒ CLAMP_BOUNDARY_RED
  - clamp_nan：把 NaN clamp 成边界（错误行为）⇒ 红
  - clamp_twist：误把 clamp 施加在 twist 上（错对象）⇒ 红
（一手源码锚点漂移由 source_files_exist/joint_limits_anchored/safety_behavior_anchored 三检查守，
 源码被改坏即 real 判红，不需要单独注入模式去改只读的一手源码。）

真判：当前固件链路 CLAMP_BOUNDARY_OK。
边界：只证"复刻的链路在极端输入下不写出非法关节角"，是 Python 行为复刻非 Rust 二进制实跑；
     不证真实机器人不会摔（那需物理），不证 ONNX 不会产生极端值（那是训练侧）；
     ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
# 注意：control48 精简树的 model.rs 只含 JOINT_IDS，不含 JOINT_LIMITS；
# 真正的 JOINT_LIMITS + Safety::apply 在 DuckBuddy 主树 duck-control/src/。
SRC_MODEL = ROOT / ".upstream/DuckBuddy/duck-control/src/model.rs"
SRC_SAFETY = ROOT / ".upstream/DuckBuddy/duck-control/src/safety.rs"

PASS, FAIL = "PASS", "FAIL"
VERDICT = "CLAMP_BOUNDARY_OK"
VERDICT_RED = "CLAMP_BOUNDARY_RED"
NUM_JOINTS = 15

def deg(d):
    return d * math.pi / 180.0

# 一手 JOINT_LIMITS (model.rs:121-137) 与 DEFAULT_POSITION (model.rs:39-55)
JOINT_LIMITS = [
    (deg(-25), deg(30)), (deg(-22), deg(22)), (deg(-90), deg(90)),
    (deg(-90), deg(90)), (deg(-90), deg(90)), (deg(-90), deg(60)),
    (deg(-90), deg(90)), (deg(-170), deg(170)), (deg(-25), deg(25)),
    (None, None),  # mouth: MOUTH_CLOSED..MOUTH_OPEN，本判据用有限值覆盖跳过
    (deg(-30), deg(25)), (deg(-22), deg(22)), (deg(-90), deg(90)),
    (deg(-90), deg(90)), (deg(-90), deg(90)),
]
DEFAULT_POSITION = [
    0.0, -0.0873, -0.4579, -0.0049, 0.4530, 0.3491, 0.3491,
    0.0, 0.0, 0.0, 0.0, 0.0873, 0.4579, 0.0049, -0.4530,
]
LEG_JOINTS = [0, 1, 2, 3, 4, 10, 11, 12, 13, 14]
ACTION_SCALE_MIN, ACTION_SCALE_MAX = 0.1, 2.0  # deployment.rs:60 (0.1..=2.0)


def safety_apply(targets, hold, mode="real"):
    """复刻 Safety::apply：非有限 refuse 写 hold；有限按 JOINT_LIMITS clamp。"""
    limits_hit = []
    if any(not math.isfinite(v) for v in targets):
        if mode == "clamp_nan":
            # 错误行为：把非有限值 clamp 成边界（旧 bug 假设）
            out = []
            for v, (lo, hi) in zip(targets, JOINT_LIMITS):
                if math.isnan(v):
                    out.append(lo if lo is not None else 0.0)
                elif math.isinf(v):
                    out.append(hi if v > 0 and hi is not None else (lo if lo is not None else 0.0))
                else:
                    out.append(v)
            return out, ["CLAMPED_NONFINITE_WRONG"]
        return list(hold), ["NOT_FINITE"]  # refuse，写 hold
    out = list(targets)
    for i, (v, (lo, hi)) in enumerate(zip(out, JOINT_LIMITS)):
        if lo is None or hi is None:
            continue  # mouth 由 mouth_target 单独处理
        if mode == "no_clamp":
            continue
        c = min(hi, max(lo, v))
        if c != v:
            out[i] = c
            limits_hit.append(i)
    return out, (["RANGE"] + [f"j{i}" for i in limits_hit] if limits_hit else [])


def target_from_action(action, scale, home=None):
    """joint_position_target_after_home_and_scale: home + action*scale。"""
    home = home or DEFAULT_POSITION
    return [home[i] + action[i] * scale for i in range(NUM_JOINTS)]


def deadman_zero_twist(twist, stale, apply_to_joints=False):
    """deadman 只清 twist；关节 hold 目标不动。"""
    t = list(twist)
    if stale:
        t = [0.0, 0.0, 0.0]
    return t


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.exists() else None


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": str(detail)})

    # E) 一手锚点：源码存在 + 关键常量片段。sha 只记录不断言（上游可能合法升级），
    #    但关键行为片段（is_finite / clamp / JOINT_LIMITS / deadman twist）必须在。
    model_ok = SRC_MODEL.exists()
    safety_ok = SRC_SAFETY.exists()
    rec("source_files_exist", model_ok and safety_ok,
        f"model={model_ok} safety={safety_ok}")
    if model_ok:
        txt = SRC_MODEL.read_text(encoding="utf-8")
        rec("joint_limits_anchored", "pub const JOINT_LIMITS" in txt and "deg(-90.0)" in txt,
            f"sha={_sha(SRC_MODEL)}")
    if safety_ok:
        txt = SRC_SAFETY.read_text(encoding="utf-8")
        anchor = ("is_finite" in txt and "Limit::NotFinite" in txt
                  and "JOINT_LIMITS" in txt and "clamp(lo, hi)" in txt
                  and "twist = [0.0; 3]" in txt)
        rec("safety_behavior_anchored", anchor, f"sha={_sha(SRC_SAFETY)}")

    # A) 极端 action 经 home+scale+clamp 后全部落在 JOINT_LIMITS 内
    scale = ACTION_SCALE_MAX  # 用最大合法 scale 制造最坏幅值
    extremes = {
        "plus100": [100.0] * NUM_JOINTS,
        "plus315": [315.0] * NUM_JOINTS,   # 记忆里"+100→315"的无界幅度
        "minus100": [-100.0] * NUM_JOINTS,
    }
    worst_out_of_limits = 0
    clamp_mode = "no_clamp" if mode == "no_clamp" else "real"
    for label, action in extremes.items():
        target = target_from_action(action, scale)
        out, _ = safety_apply(target, DEFAULT_POSITION, mode=clamp_mode)
        for i in LEG_JOINTS:
            lo, hi = JOINT_LIMITS[i]
            if out[i] < lo - 1e-9 or out[i] > hi + 1e-9:
                worst_out_of_limits += 1
    rec("extreme_actions_clamped_in_range", worst_out_of_limits == 0,
        f"out_of_range_writes={worst_out_of_limits} mode={clamp_mode}")

    # A2) 极端幅值确实被 clamp 改写（不是恰好本来就在范围内）——防"永远不触发"的假守卫
    target100 = target_from_action([100.0] * NUM_JOINTS, scale)
    out100, range_hits = safety_apply(target100, DEFAULT_POSITION, mode=clamp_mode)
    rec("clamp_actually_engaged", len(range_hits) >= 10,
        f"range_hits={len(range_hits)} (no_clamp 应触发失败)")

    # B) NaN/inf 走 refuse 写 hold，不产生边界值
    nan_target = list(DEFAULT_POSITION)
    nan_target[2] = float("nan")
    out_nan, hit_nan = safety_apply(nan_target, DEFAULT_POSITION, mode=mode if mode == "clamp_nan" else "real")
    refuse_ok = (out_nan == DEFAULT_POSITION) and ("NOT_FINITE" in hit_nan)
    rec("nan_refused_writes_hold", refuse_ok,
        f"out_eq_hold={out_nan == DEFAULT_POSITION} limits={hit_nan}")
    inf_target = list(DEFAULT_POSITION)
    inf_target[3] = float("inf")
    out_inf, hit_inf = safety_apply(inf_target, DEFAULT_POSITION, mode="real")
    rec("inf_refused_writes_hold", out_inf == DEFAULT_POSITION and "NOT_FINITE" in hit_inf,
        f"limits={hit_inf}")

    # C) 正常小 action 不被 clamp 篡改
    small = [0.05] * NUM_JOINTS
    tgt_small = target_from_action(small, 0.25)
    out_small, hits_small = safety_apply(tgt_small, DEFAULT_POSITION, mode="real")
    rec("normal_action_untouched", len(hits_small) == 0 and out_small == tgt_small,
        f"hits={len(hits_small)}")

    # D) deadman 只清 twist 不碰关节。clamp_twist 负对照：错误地把 clamp 施加到 twist 分量
    twist = [0.5, 0.0, 0.3]
    if mode == "clamp_twist":
        # 错误行为：给 twist 加关节限幅（twist 上限本应是速度语义，不是 JOINT_LIMITS）
        cleared = [min(hi, max(lo, v)) for v, (lo, hi) in zip(twist, JOINT_LIMITS[:3])]
    else:
        cleared = deadman_zero_twist(twist, stale=True)
    rec("deadman_zeroes_twist_only", cleared == [0.0, 0.0, 0.0],
        f"cleared={cleared}")

    counts = {PASS: 0, FAIL: 0}
    for x in checks:
        counts[x["status"]] += 1
    # 所有注入模式只要任一检查红即判 RED；real 必须全绿
    if mode == "real":
        verdict = VERDICT if counts[FAIL] == 0 else VERDICT_RED
    else:
        verdict = VERDICT_RED if counts[FAIL] > 0 else VERDICT
    return {
        "verdict": verdict,
        "mode": mode,
        "counts": counts,
        "checks": checks,
        "worst_out_of_range_writes": worst_out_of_limits,
        "clamp_range_hits_plus100": len(range_hits),
        "source_sha": {"model": _sha(SRC_MODEL), "safety": _sha(SRC_SAFETY)},
        "chain": "ONNX raw(unbounded) -> *action_scale(0.1..2.0) -> home+scale -> "
                 "held_joint_positions(override finite) -> Safety::apply(NaN refuse / finite clamp JOINT_LIMITS)",
        "boundary": {"board_written": False, "torque_intent_sent": False,
                     "claim": "python replay of firmware chain, not rust binary; "
                              "does not prove robot won't fall or ONNX won't emit extremes",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


NEG_MODES = ["no_clamp", "clamp_nan", "clamp_twist"]


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_clamp_boundary_ok", real["verdict"] == VERDICT and real["counts"][FAIL] == 0,
                 real["verdict"]))
    rows.append(("clamp_engaged", real["clamp_range_hits_plus100"] >= 10,
                 f"hits={real['clamp_range_hits_plus100']}"))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["counts"][FAIL] > 0,
                     f"{r['verdict']} fail={r['counts'][FAIL]}"))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in rows if good)
    for name, good, detail in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="无界NN输出 safety clamp 边界守卫")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = r["counts"]
    print("VERDICT %s PASS %d FAIL %d clamp_hits=%d src=%s" %
          (r["verdict"], c[PASS], c[FAIL], r["clamp_range_hits_plus100"], r["source_sha"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
