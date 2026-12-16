#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自主决策就绪度判据：能做到自主决策吗（2026-12-16）。

用户问："这些都要做到，不然没意义 / 能做到自主决策吗。"
结论先行的机器判据：**现阶段做不到完整自主决策**。三层缺口叠加：
  ① 行为大脑 autonomous.rs 在整个 daemon 里不存在（官方 parity §03 最大 gap）；
  ② 起身能力没有（训练栈无 reward、部署层无 policy，见 resilience/failure-prevention 判据）；
  ③ 避障感知两路不可用（ToF 0 帧 + 视觉 bbox 无本地 IPC，见 sensor-degradation 判据）。
能做到的只是"受控自动化"（人在场 + 明确指令 + 物理门放行），不是自主决策。

一手锚（真读，逐字）
--------------------
  A 官方同源树 docs/ideas/autonomous_behavior.md（autonomous.rs 不存在 + 16 状态机构造）
  B 本鸭 md_autonomous_state_feasibility_judge.py（16 状态逐状态分类 + BRAIN_MISSING 全局门）
  C 本鸭 md_sensor_degradation_judge.py（双腿趋近硬门 + 全失效 SAFE_STOP）
  D resilience 判据证据（起身腿缺）

verdict
-------
  AUTONOMY_NOT_READY_BRAIN_MISSING  大脑缺失 + 起身/避障缺口诚实标注（当前真值）
  AUTONOMY_READY                    仅当大脑存在且感知/物理门全绿（当前不可能，负对照用）
  UNVERIFIED                        源不可读

安全边界恒定：can_claim_autonomous / self_righting / avoidance / physical_done 全 false，
ship_verdict=NOT_SHIPPABLE。只读规划，不实现 autonomous.rs、不连板、不抢 GPU。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

BRAIN_DOC = Path(".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware/docs/ideas/autonomous_behavior.md")
FEAS = Path(".workbuddy/scripts/microduck-stable-motion/md_autonomous_state_feasibility_judge.py")
DEGRADE = Path(".workbuddy/scripts/microduck-stable-motion/md_sensor_degradation_judge.py")
RESIL = Path(".workbuddy/scripts/microduck-stable-motion/md_resilience_training_loop_20261216.py")

ANCHORS = [
    ("A_brain_missing", BRAIN_DOC,
     "exists nowhere in the daemon", "brain",
     "一手：行为大脑整个不存在（parity §03 最大 gap）"),
    ("A_states16", BRAIN_DOC,
     "A 16-state machine", "brain",
     "一手：官方设计有 16 状态自主机（Chill..Held）"),
    ("A_energy_mood", BRAIN_DOC,
     "model** driving state choice", "brain",
     "一手：状态选择靠 energy/mood 模型"),
    ("A_tof_fresh", BRAIN_DOC,
     "obstacle avoidance** with freshness gating", "sensor",
     "一手：自主避障是行为大脑的一部分，带新鲜度门"),
    ("A_toggle", BRAIN_DOC,
     "gamepad↔autonomous toggle", "brain",
     "一手：手柄↔自主切换是大脑入口"),
    ("B_global_gate", FEAS,
     "BRAIN_MISSING", "brain",
     "本鸭判据：BRAIN_MISSING 全局门，任何状态无法在 daemon 运行"),
    ("B_wander_block", FEAS,
     "wander_blocked_by_tof_zero_frames", "sensor",
     "本鸭判据：ToF 0 帧 ⇒ Wander 被 BLOCKED_SENSOR"),
    ("C_leg_hardgate", DEGRADE,
     "纯视觉无距离不放行", "sensor",
     "本鸭判据：双腿趋近只有 ToF 距离可用才放行"),
    ("C_allsafe", DEGRADE,
     "全失效才 SAFE_STOP", "sensor",
     "本鸭判据：感知全失效 ⇒ SAFE_STOP"),
    ("D_getup_gap", RESIL,
     "ours_rl_has_getup_task", "getup",
     "本鸭判据：起身能力缺（resilience T2）"),
]

GAPS = {
    "brain": "行为大脑 autonomous.rs 不存在，16 状态机无处运行",
    "getup": "起身能力缺：训练栈无 upright/getup reward，部署层无 policy",
    "sensor": "避障感知两路不可用：ToF 0 帧 + 视觉 bbox 无本地 IPC",
    "physics": "物理门：torque off / 零位未重校 / 无 HOME ⇒ 双腿动作禁行",
}


def _read(root: Path, rel: Path) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def audit(root: Path) -> dict:
    cache: dict[str, str] = {}
    checks = []
    for aid, rel, needle, gap, semantic in ANCHORS:
        k = str(rel)
        if k not in cache:
            cache[k] = _read(root, rel)
        checks.append({
            "id": aid, "gap": gap, "source": str(rel), "verbatim": needle,
            "semantic": semantic, "present": bool(cache[k]) and needle in cache[k],
        })
    return {"checks": checks, "n_total": len(checks),
            "n_present": sum(1 for c in checks if c["present"])}


def judge(root: Path, *, brain_present: bool = False) -> dict:
    """brain_present 仅供负对照模拟；真值默认 False（官方一手确认不存在）。"""
    a = audit(root)
    all_anchors = a["n_present"] == a["n_total"]
    missing_src = any(not _read(root, rel) for rel in (BRAIN_DOC, FEAS, DEGRADE, RESIL))
    if missing_src:
        verdict = "UNVERIFIED"
    elif brain_present and all_anchors:
        verdict = "AUTONOMY_READY"  # 仅模拟，不可能是本鸭真值
    elif all_anchors and not brain_present:
        verdict = "AUTONOMY_NOT_READY_BRAIN_MISSING"
    else:
        verdict = "UNVERIFIED"

    return {
        "verdict": verdict,
        "question": "能做到自主决策吗",
        "answer": "现阶段不能。行为大脑缺失 + 起身缺 + 避障感知不可用；能做到受控自动化，不是自主决策。",
        "gaps": GAPS,
        "brain_present_assumed": brain_present,
        "anchors_total": a["n_total"],
        "anchors_present": a["n_present"],
        "anchor_checks": a["checks"],
        "what_is_possible_now": [
            "受控自动化：人在场 + 明确指令（Done/Start/摇杆）+ 物理门放行",
            "纯软件行为若不依赖大脑可单独做（Chill/发声类），但不等于自主决策",
            "自主决策必须先移植 autonomous.rs，再补起身 policy + 恢复 ToF/视觉 IPC",
        ],
        "can_claim_autonomous": False,
        "can_claim_self_righting": False,
        "can_claim_avoidance": False,
        "can_claim_physical_done": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("自主决策就绪度判据：只读规划，不实现大脑、不连板、不抢 GPU、不产生物理结论。"
                 "零板写零 intent 零 torque 零 HOME。"),
    }


def selftest(root: Path) -> int:
    checks: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        checks.append((n, bool(c)))

    full = judge(root)
    add("t0 真值=大脑缺失未就绪", full["verdict"] == "AUTONOMY_NOT_READY_BRAIN_MISSING")
    add("t1 锚数=清单", full["anchors_total"] == len(ANCHORS))
    add("t2 can_claim 恒 false", all(full[k] is False for k in (
        "can_claim_autonomous", "can_claim_self_righting",
        "can_claim_avoidance", "can_claim_physical_done")))
    add("t3 ship 恒 NOT_SHIPPABLE", full["ship_verdict"] == "NOT_SHIPPABLE")
    add("neg1 空根=>UNVERIFIED", judge(Path("E:/__nonexistent__"))["verdict"] == "UNVERIFIED")
    # 负对照：若谎称大脑已存在（且锚齐），verdict 会翻 READY —— 说明判据靠 brain_present 真值，
    # 本工具对真值硬编码 False，任何声称 READY 都必须真的把 autonomous.rs 移植进来改真值。
    add("neg2 默认不假设大脑存在", judge(root)["verdict"] != "AUTONOMY_READY")
    add("neg3 归纳措辞不作锚", "机器人应能自己做决定" not in (_read(root, BRAIN_DOC) or ""))
    n = sum(1 for _, c in checks if c)
    print("md_autonomy_readiness selftest (负对照):")
    for name, c in checks:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    print(f"\nselftest: {n}/{len(checks)} {'ALL_PASS' if n == len(checks) else 'FAILED'}")
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="自主决策就绪度判据（离线只读）")
    ap.add_argument("--root", type=Path, default=ROOT_DEFAULT)
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest(a.root)
    res = judge(a.root)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"VERDICT {res['verdict']}")
        print(f"Q: {res['question']} -> {res['answer']}")
        print(f"anchors {res['anchors_present']}/{res['anchors_total']}")
        for k, v in res["gaps"].items():
            print(f"  gap {k}: {v}")
        print(f"  can_claim_autonomous/self_righting/avoidance/physical=False; ship={res['ship_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
