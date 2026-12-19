#!/usr/bin/env python3
"""P4b 遥操作 reward 防"站着不动"退化 —— 离线判据 + 权重调整建议（方向⑤）。

一手依据：
- `.upstream/microduck_rl-develop/src/mjlab_microduck/tasks/microduck_joy_env_cfg.py`：
    pose.weight=.15（被 pop 后）；joy_feet weight=12；joy_ds 有值；joy_head=3；
    joy_balance=5；joy_drift=100；action_rate_l2=-.05；
    joy_drift_cost = -2*pos（位置惩罚，权重100 会把策略压向"站着不动"）。
- `tools/eval_joy_in_sim.py` GATES：feet_peak_m>0.008、max_drift_m<0.08、
    min_upright>0.9、end_upright>0.95、pose_power_above_8hz_ratio<0.01 等；
    context 有 foot_support_proxy / 8hz_ratio_foot / 8hz_ratio_knee / foot_ac_rms_m。
- SSOT P4b：joy_drift/joy_balance 权重过大会把 feet_peak 压到 6.16mm FAIL；
    kp8 重训前须先确认 reward 不教"站着不动"。
- docs/reference/microduck-mjlab-GPU与三个新仓库.md:217：位置反算 -2*pos，
    加权重 100 的 joy_drift，设计上抗拒偏移。

本工具只读、离线、零写板零训练：吃 eval_joy_in_sim.py 的 JSON，判定是否存在
"站着不动退化"，并给出 reward 权重调整建议（建议不改代码，由人拍板后再改）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SW = Path(__file__).resolve().parents[2]
FEET_PEAK_GATE = 0.008        # 8mm，eval_joy_in_sim.py GATES
DRIFT_GATE = 0.08            # max_drift 上限（站着不动时 drift 极小）
# 站着不动退化的辅助代理阈值（工程取值，非一手常量）：
# 脚部 AC RMS 极低 + 位移极小 + feet_peak 不达标，三者同时成立才判退化。
FOOT_AC_RMS_QUIET = 0.003     # m，低于此视为脚几乎不动
DRIFT_QUIET = 0.02            # m，低于此视为几乎没位移


def _g(doc: dict, name: str) -> float | None:
    gates = doc.get("gates", {})
    if name in gates and isinstance(gates[name], dict):
        return gates[name].get("value")
    v = doc.get(name)
    return float(v) if isinstance(v, (int, float)) else None


def diagnose(doc: dict) -> dict:
    fp = _g(doc, "feet_peak_m")
    drift = _g(doc, "max_drift_m")
    ctx = doc.get("context", {})
    foot_ac = ctx.get("foot_ac_rms_m")
    ratio_8hz = ctx.get("8hz_ratio_foot")
    hz_knee = ctx.get("8hz_ratio_knee")
    support = ctx.get("foot_support_proxy")

    missing = [n for n, v in (("feet_peak_m", fp), ("max_drift_m", drift)) if v is None]
    if missing:
        return {"ok": False, "error": f"缺字段: {missing}", "verdict": "INDETERMINATE"}

    feet_fail = fp <= FEET_PEAK_GATE
    # 活跃度代理：foot_ac_rms 低，或 8hz 高频比低（任一可得即可）
    quiet = None
    if foot_ac is not None:
        quiet = foot_ac < FOOT_AC_RMS_QUIET
    elif ratio_8hz is not None:
        quiet = ratio_8hz < 0.5  # 高频占比低 → 动作平滑/静止
    drift_quiet = drift < DRIFT_QUIET
    stagnant = bool(feet_fail and drift_quiet and (quiet is True))

    suggestion = None
    if stagnant:
        suggestion = {
            "root": "joy_drift 权重 100 的位置惩罚(-2*pos) + joy_balance 5 压过 joy_feet 12，"
                    "argmax 退化为站着不动（脚不抬→feet_peak 低）",
            "actions": [
                "joy_drift 100 → 降一档（先试 30–50），削弱位置惩罚的静默吸引",
                "joy_balance 5 → 降（先试 2–3），避免平衡项压过抬脚项",
                "joy_feet 12 → 升（先试 18–25），强化抬脚 reward 权重",
                "保持 pose.weight=.15、action_rate_l2=-.05 不变，避免引入新的静默模式",
                "重训后必须重跑 eval_joy_in_sim.py 512env/cuda:0，确认 feet_peak>8mm 且非静止",
            ],
            "caveat": "权重数值是建议区间非一手实测；改 reward 前须单拍板，"
                      "本脚本不改代码、不启训、不写板",
        }
    return {
        "ok": True,
        "verdict": "STANDING_STILL_REGRESSION" if stagnant else "NOT_STAGNANT",
        "feet_peak_m": fp, "feet_peak_gate_m": FEET_PEAK_GATE, "feet_fail": feet_fail,
        "max_drift_m": drift, "drift_quiet": drift_quiet,
        "foot_ac_rms_m": foot_ac, "hz_ratio_foot": ratio_8hz, "hz_ratio_knee": hz_knee,
        "foot_support_proxy": support,
        "movement_quiet": quiet,
        "thresholds": {"foot_ac_rms_quiet_m": FOOT_AC_RMS_QUIET,
                       "drift_quiet_m": DRIFT_QUIET, "feet_peak_gate_m": FEET_PEAK_GATE},
        "suggestion": suggestion,
        "note": "判据是三信号同真（feet_peak FAIL + drift 极小 + 动作静止）；"
                "阈值工程取值非一手常量；站立不稳/摔倒导致的低 feet_peak 不判为退化",
    }


def reward_weights() -> dict:
    return {
        "source": ".upstream/microduck_rl-develop/.../microduck_joy_env_cfg.py（一手权重）",
        "weights": {"pose": 0.15, "joy_feet": 12.0, "joy_balance": 5.0,
                    "joy_drift": 100.0, "joy_head": 3.0, "action_rate_l2": -0.05},
        "joy_drift_fn": "mdp.joy_drift_cost = -2*pos（位置惩罚，越大越抗拒偏移）",
        "risk": "joy_drift(100) + joy_balance(5) 压过 joy_feet(12) → argmax 站着不动",
        "feet_peak_gate_m": FEET_PEAK_GATE,
    }


def selftest() -> int:
    r = []
    def add(n, c): r.append((n, bool(c)))
    rw = reward_weights()
    add("weights_one_hand", rw["weights"]["joy_drift"] == 100.0 and rw["weights"]["joy_feet"] == 12.0)
    add("drift_fn", "-2*pos" in rw["joy_drift_fn"])
    # 合成：站立不动退化（feet_peak 6.16mm FAIL + drift 极小 + 脚静止）
    stagnant = {"gates": {"feet_peak_m": {"value": 0.00616},
                          "max_drift_m": {"value": 0.005}},
                "context": {"foot_ac_rms_m": 0.001, "8hz_ratio_foot": 0.1,
                            "8hz_ratio_knee": 0.1, "foot_support_proxy": 0.95}}
    ds = diagnose(stagnant)
    add("detect_stagnant", ds["verdict"] == "STANDING_STILL_REGRESSION")
    add("suggestion_present", ds["suggestion"] is not None and len(ds["suggestion"]["actions"]) >= 4)
    # 合成：正常走动（feet_peak 达标）→ 不判退化
    active = {"gates": {"feet_peak_m": {"value": 0.012}, "max_drift_m": {"value": 0.05}},
              "context": {"foot_ac_rms_m": 0.02, "8hz_ratio_foot": 0.4}}
    add("not_stagnant_when_active", diagnose(active)["verdict"] == "NOT_STAGNANT")
    # 合成：feet_peak FAIL 但在动（摔倒/不稳）→ 不误判为退化
    moving_fail = {"gates": {"feet_peak_m": {"value": 0.006}, "max_drift_m": {"value": 0.06}},
                   "context": {"foot_ac_rms_m": 0.03}}
    add("no_false_positive", diagnose(moving_fail)["verdict"] == "NOT_STAGNANT")
    # 缺字段 fail-closed
    add("missing_fail_closed", diagnose({"gates": {}})["verdict"] == "INDETERMINATE")
    add("gate_8mm", FEET_PEAK_GATE == 0.008)
    ok = sum(1 for _, v in r if v)
    for n, v in r: print(f"{'PASS' if v else 'FAIL'} {n}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("diagnose", "weights", "selftest"))
    ap.add_argument("--json", type=Path, help="eval_joy_in_sim.py 产出的 JSON")
    args = ap.parse_args()
    if args.mode == "weights":
        print(json.dumps(reward_weights(), ensure_ascii=False, indent=2)); return 0
    if args.mode == "selftest":
        return selftest()
    if not args.json or not args.json.exists():
        print(f"[joy-antidrift] JSON not found: {args.json}", file=sys.stderr); return 2
    doc = json.loads(args.json.read_text(encoding="utf-8"))
    print(json.dumps(diagnose(doc), ensure_ascii=False, indent=2)); return 0


if __name__ == "__main__":
    raise SystemExit(main())
