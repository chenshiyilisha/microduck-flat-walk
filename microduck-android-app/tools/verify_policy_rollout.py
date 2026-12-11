#!/usr/bin/env python3
"""策略 rollout 稳定性回归（MuJoCo + 官方 ONNX，纯离线，零写板）。

一手依据（2026-12-11 查证）：
  · 官方 microduck_constants.py / 社区一手文档：官方 ONNX 在 XL330 + BAM M6 上训练，
    `motor_name=xl330, model=m6, kp_fw=200`（"microduck keeps 200"），
    vin 6.5-8.2V、delay 3-6 steps —— 这是 rollout 的唯一正确口径。
  · kissqy 伺服审计：「原始 P 数值跨控制器不可直接比大小，电压与 P/D 转换必须配套」。
    HD1910/STS3215 的 reg P=5 是**另一套 law**，塞进 XL330 BAM 会必跌——本工具用负对照证明。
  · infer_policy.py：PolicyInference 需 new_cmd_obs=True 才凑齐 61D obs（51D+13D cmd-3D=61D）；
    target=default_pose+action*action_scale；bam_ctrl.update() 在每物理步前调用。

判据（真跑 + 负对照）：
  1. 站立稳定：velstand @ 官方口径 kp200，30s trunk_z 始终 > 站立阈值（不跌倒）。
  2. 行走推进：velstand + vel_cmd.x=0.4，15s 前向位移 > 阈值且 trunk_z 不掉。
  3. 负对照 A：同 ONNX 换 HD1910 的 kp5（错误 law）⇒ 快速跌倒（证明跨 law P 值必错）。
  4. 负对照 B：反号 action（坏策略）⇒ 跌倒（证明判据会红，非恒绿）。

诚实边界：这是部署侧 CPU  rollout（BAM 电压级模型 + 官方 ONNX），不是真机验收。
  · 只覆盖 kp200/XL330 官方口径；HD1910 实机 gait 仍 UNVERIFIED（板离线）。
  · 站立/行走结论只对官方 ONNX + 官方 plant 有效，不外推到本机联合训练权重。
  · 真 robotd --sim 在环 BLOCKED（本机仅 aarch64 二进制）。ship_verdict 不变。

用法：
  python tools/verify_policy_rollout.py            # 主判定 VERDICT
  python tools/verify_policy_rollout.py --selftest  # RESULT: N passed
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import types
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE.parent
INFER = ROOT / "microduck-software/.upstream/microduck_rl-develop/scripts/infer_policy.py"
POLICY_DIR = ROOT / "microduck-software/out/official_policies"
SCENE = ROOT / "microduck-hf/src/mjlab_microduck/robot/microduck/scene.xml"
EVIDENCE = ROOT / ".workbuddy/evidence/policy-rollout-20261211"

KP_OFFICIAL = 200.0   # 官方 ONNX 训练口径（XL330 BAM M6）
KP_HD1910_WRONG = 5.0 # 错误口径：HD1910 部署 reg P 塞进 XL330 law ⇒ 必跌
DT = 0.005            # 物理步
DECIM = 4             # 4*5ms = 20ms 控制 tick
STAND_Z_MIN = 0.07    # 低于此视为跌倒
HOME_Z = 0.125
WALK_SECONDS = 15.0
STAND_SECONDS = 30.0


def load_infer_module():
    """非交互导入：仅 stub Windows 缺失的 termios/tty（键盘交互不参与 rollout）；
       BAM/MuJoCo/ONNX/策略推理全部真跑。"""
    for name in ("termios", "tty"):
        if name not in sys.modules:
            sys.modules[name] = types.ModuleType(name)
    if not INFER.exists():
        raise FileNotFoundError(f"infer_policy.py 不存在: {INFER}")
    spec = importlib.util.spec_from_file_location("_ip", INFER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_ip"] = mod
    spec.loader.exec_module(mod)
    return mod


def rollout(ip, *, kp_fw, seconds, vel_x=0.0, corrupt_action=False):
    import mujoco
    import numpy as np
    scene = str(SCENE)
    bam = ip.load_bam_model(kp_fw, 7.4, None)
    model, data, bam_ctrl, names = ip.load_mujoco_with_bam(scene, bam, DT, 0.0, 6.0)
    pol = ip.PolicyInference(
        model, data, bam_ctrl=bam_ctrl,
        walking_onnx_path=str(POLICY_DIR / "velstand.onnx"),
        action_scale=1.0, use_projected_gravity=True, new_cmd_obs=True,
    )
    # HOME 放置：trunk z + 14 joint = default_pose（按 actuator 名解析，非硬编码 index）
    data.qpos[2] = HOME_Z
    for i, an in enumerate(names):
        j = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, an)
        if j >= 0:
            data.qpos[model.jnt_qposadr[j]] = pol.default_pose[i]
    mujoco.mj_forward(model, data)
    bam_ctrl.reset(data.qpos)
    if vel_x:
        pol.set_vel_cmd(lin_vel_x=vel_x)

    ticks = int(seconds * 50.0)
    x0 = float(data.qpos[0])
    zs = []
    fell_tick = None
    for tick in range(ticks):
        pol._update_command()
        a = pol.infer()
        if corrupt_action:
            a = -a  # 坏策略负对照
        pol.apply_action(a)
        for _ in range(DECIM):
            bam_ctrl.update()
            mujoco.mj_step(model, data)
        z = float(data.qpos[2])
        zs.append(z)
        if fell_tick is None and z < STAND_Z_MIN:
            fell_tick = tick
    dx = float(data.qpos[0]) - x0
    return {
        "kp_fw": kp_fw, "seconds": seconds, "vel_x": vel_x,
        "z_start": round(zs[0], 4) if zs else None,
        "z_end": round(zs[-1], 4) if zs else None,
        "z_min": round(min(zs), 4) if zs else None,
        "z_max": round(max(zs), 4) if zs else None,
        "dx_m": round(dx, 4), "fell_tick": fell_tick,
        "stayed_up": fell_tick is None and (zs[-1] if zs else 0) > STAND_Z_MIN,
    }


def verify(ip=None, seconds=None):
    ip = ip or load_infer_module()
    stand_s = (seconds or STAND_SECONDS)
    stand = rollout(ip, kp_fw=KP_OFFICIAL, seconds=stand_s)
    walk = rollout(ip, kp_fw=KP_OFFICIAL, seconds=WALK_SECONDS, vel_x=0.4)
    # 站立稳 + 行走推进且不掉
    stand_ok = stand["stayed_up"]
    walk_ok = walk["stayed_up"] and walk["dx_m"] > 0.3
    verdict = "ROLLOUT_STABLE" if (stand_ok and walk_ok) else "ROLLOUT_UNSTABLE"
    # 落证据
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / "rollout.json").write_text(
        json.dumps({"verdict": verdict, "stand": stand, "walk": walk,
                    "kp_official": KP_OFFICIAL}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    return {"verdict": verdict, "proven": verdict == "ROLLOUT_STABLE",
            "stand": stand, "walk": walk}


def selftest():
    ip = load_infer_module()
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
        # 自检用短时（8s 站立 + 6s 行走）控制门禁耗时；主判定用完整 30s/15s
        stand = rollout(ip, kp_fw=KP_OFFICIAL, seconds=8.0)
        walk = rollout(ip, kp_fw=KP_OFFICIAL, seconds=6.0, vel_x=0.4)
        short_proven = stand["stayed_up"] and walk["stayed_up"] and walk["dx_m"] > 0.15
        rec("基准: 官方kp200站立+行走稳定(短时)", short_proven)
        print(f"  stand z={stand['z_start']}→{stand['z_end']} "
              f"fell={stand['fell_tick']}; walk Δx={walk['dx_m']}m")
    except Exception as e:
        rec(f"基准前置({e})", False)

    # 负对照 A：HD1910 kp5 塞进 XL330 law ⇒ 必跌（证明跨 law P 值不可代）
    try:
        wrong = rollout(ip, kp_fw=KP_HD1910_WRONG, seconds=6.0)
        rec("负对照-kp5错误law必跌", not wrong["stayed_up"] and wrong["fell_tick"] is not None)
        print(f"  kp5 fell_tick={wrong['fell_tick']}")
    except Exception as e:
        rec(f"负对照A前置({e})", False)

    # 负对照 B：反号 action（坏策略）⇒ 必跌
    try:
        bad = rollout(ip, kp_fw=KP_OFFICIAL, seconds=6.0, corrupt_action=True)
        rec("负对照-反号action必跌", not bad["stayed_up"])
    except Exception as e:
        rec(f"负对照B前置({e})", False)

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
    print("=== 策略 rollout 稳定性（官方 ONNX + XL330 BAM M6，非真机）===")
    print(f"站立 30s @kp200: z {r['stand']['z_start']}→{r['stand']['z_end']} "
          f"min {r['stand']['z_min']} fell={r['stand']['fell_tick']} stayed={r['stand']['stayed_up']}")
    print(f"行走 15s @kp200: Δx={r['walk']['dx_m']}m "
          f"z_min {r['walk']['z_min']} fell={r['walk']['fell_tick']} stayed={r['walk']['stayed_up']}")
    print(f"证据: {EVIDENCE}/rollout.json")
    print(f"VERDICT: {r['verdict']}")
    print("NOTE: rollout 只对齐官方 ONNX/XL330 kp200；HD1910 实机 gait 仍 UNVERIFIED（板离线）。")
    return 0 if r["proven"] else 1


if __name__ == "__main__":
    sys.exit(main())
