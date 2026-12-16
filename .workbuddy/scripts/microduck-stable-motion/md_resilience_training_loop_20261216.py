#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""韧性训练闭环完整性判据：走 / 起 / 避 三条腿（2026-12-16）。

用户判断："跌倒起身也是训练的一环，只训练走路没意义，而且还要学会自动避障。"
本判据把这个方向判断做成可复核、带负对照、can_claim 恒 false 的机器判据。

判的是"训练规划闭环是否齐备 + 本鸭现状是否诚实标注"，不是再训一次、更不是物理结论。

三条腿
------
  T1 WALK   走路/速度跟踪：本鸭已有（heading A/B 在训），这是唯一有的腿
  T2 GETUP  跌倒起身：本鸭训练栈无 upright/getup reward、部署层无起身 policy
            —— 别人做法：microban 两阶段 getup / HumanUP RSS2025 / XGO xgoduck_getup ONNX
  T3 AVOID  自动避障：本鸭有 ToF 硬件 + 标定 SOP + 降级判据，但 tof-avoidance-probe 0 帧、
            未进控制环 —— 别人做法：XGO forward_avoidance.py（stop100/slow150/margin50/maxage600）

一手锚（真读，逐字，不硬编码结论）
----------------------------------
  A 本鸭训练栈：third_party/microduck_rl（grep 无 upright/getup/alive reward）
  B microban 起身训练：.upstream/Ardupilot-Neural-Mixer/robots/microban/robot/ppo.yaml
     upright: 2.0 + standing_stages 课程
  C 外网交叉：.workbuddy/evidence/failure-prevention-20261216/humanup-external-20261216.json
  D XGO 起身+避障：.upstream/xgoduck_runtime_arduino_ssh/{docs/forward-avoidance.md,python/forward_avoidance.py}
  E 本鸭 ToF 现状：md_autonomous_state_feasibility_judge.py（tof=False）+ tof-avoidance-probe 证据

verdict
-------
  RESILIENCE_LOOP_GAP_ACKNOWLEDGED  三条腿都判清、缺口诚实标注（本鸭只有走路腿）
  RESILIENCE_LOOP_INCOMPLETE        有一条腿未判或把别人的能力冒充本鸭
  UNVERIFIED                        源不可读

安全边界恒定：can_claim_getup_trained / avoid_trained / autonomous / physical_done 全 false，
ship_verdict=NOT_SHIPPABLE。绝不抢 GPU、不碰 heading A/B 训练。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

MB_PPO = Path(".upstream/Ardupilot-Neural-Mixer/robots/microban/robot/ppo.yaml")
MB_POL = Path(".upstream/Ardupilot-Neural-Mixer/robots/microban/policies/README.md")
XGO_FA = Path(".upstream/xgoduck_runtime_arduino_ssh/python/forward_avoidance.py")
XGO_DOC = Path(".upstream/xgoduck_runtime_arduino_ssh/docs/forward-avoidance.md")
DD_RL = Path("third_party/microduck_rl")
DD_AUTON = Path(".workbuddy/scripts/microduck-stable-motion/md_autonomous_state_feasibility_judge.py")
DD_TOF_EV = Path(".workbuddy/evidence/tof-avoidance-probe-20261213.json")
DD_HEAD_AB = Path(".workbuddy/scripts/microduck-training/run_heading_ab_queue_20261216.sh")
DD_FUSION = Path(".workbuddy/scripts/microduck-stable-motion/md_visual_sensor_fusion_judge.py")
DD_DEGRADE = Path(".workbuddy/scripts/microduck-stable-motion/md_sensor_degradation_judge.py")
EXT = Path(".workbuddy/evidence/failure-prevention-20261216/humanup-external-20261216.json")

# (id, 源, needle, 腿, 语义)
ANCHORS = [
    ("T1_head_ab_queue", DD_HEAD_AB, "--rel-heading-envs", "T1",
     "本鸭：heading A/B 变体训练队列在（走路腿，GPU 在训）"),
    ("T1_walk_task", MB_PPO, "upright: 2.0", "T2",
     "对照：microban 把站住/upright 写进 reward（本鸭没有）"),
    ("T2_standing_stages", MB_PPO, "standing_stages", "T2",
     "对照：microban 起身课程分阶段"),
    ("T2_getup_policy", MB_POL, "getup.nnm", "T2",
     "对照：microban 有独立起身 policy"),
    ("T2_humanup_ext", EXT, "two-phase approach that follows a curriculum", "T2",
     "外网：HumanUP RSS2025 两阶段起身可学（别人）"),
    ("T2_xgo_getup_onnx", XGO_DOC, "xgoduck_getup", "T2",
     "对照：XGO 有专门起身 ONNX，Duck.Stand 先起身"),
    ("T3_xgo_fa_module", XGO_FA, "Cached forward-only ToF guard", "T3",
     "对照：XGO 前向避障模块（控制环内零硬件 I/O）"),
    ("T3_xgo_fa_thresh", XGO_FA, "stop_mm=100.", "T3",
     "对照：XGO 避障 stop/slow/margin 阈值（不照搬本鸭）"),
    ("T3_xgo_fa_doc", XGO_DOC, "前向限制", "T3",
     "对照：XGO ToF 前向限制文档"),
    ("T3_dd_wander_needs_tof", DD_AUTON, "Wander", "T3",
     "本鸭：自主状态里 Wander 需要 ToF 避障（规划存在）"),
    ("T3_dd_tof_unavailable", DD_AUTON, '"tof": False', "T3",
     "本鸭诚实标注：ToF 0 帧，避障输入不可用"),
    ("T3_fusion_better", DD_DEGRADE, "vision_usable = bbox_available AND local_ipc AND not stale", "T3",
     "本鸭已有视觉+ToF融合判据：多源各自判新鲜度，取有效源（优于单源）"),
    ("T3_distance_hardgate", DD_DEGRADE, "纯视觉无距离不放行", "T3",
     "融合硬门：双腿趋近只有 ToF 距离可用才放行，视觉 bbox 无距离不顶用"),
]

LEGS = ("T1", "T2", "T3")

# 每条腿的本鸭现状（诚实标注，不是能力声明）
STATUS = {
    "T1": {
        "leg": "走路/速度跟踪",
        "ours": "有：heading A/B 变体在 GPU 训练（var 臂 rel=0.30），obs 61D 速度跟踪",
        "evidence": "heading-ab-20261216 队列 + train_heading_variant.py 进程",
        "claim_allowed": False,
    },
    "T2": {
        "leg": "跌倒起身",
        "ours": "缺：训练栈无 upright/getup reward，部署层无起身 policy 与切换状态机，摔了 limp 卸力",
        "evidence": "grep 无 upright/getup；control48 fall detection 仅检测；feetech limp",
        "claim_allowed": False,
    },
    "T3": {
        "leg": "自动避障（视觉+ToF 融合优于单源）",
        "ours": "规划有、硬件有、进环无：视觉 bbox 14/14 但无本地 IPC、ToF online 但 0 帧；"
                "融合判据在(多源各判新鲜度取有效源)，但双腿趋近硬门=只有 ToF 距离可用才放行，纯视觉不顶用",
        "evidence": "md_sensor_degradation_judge 纯视觉无距离不放行；md_autonomous_state_feasibility tof=False",
        "claim_allowed": False,
    },
}


def _read(root: Path, rel: Path) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _has_rl_getup(root: Path) -> bool:
    """本鸭训练源码里是否真的有起身任务（真读，不是猜）。"""
    hits = 0
    base = root / DD_RL
    if not base.is_dir():
        return False
    for p in base.rglob("*.py"):
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for kw in ("getup", "get_up", "upright"):
            if kw in txt.lower():
                hits += 1
                break
    return hits > 0


def audit(root: Path) -> dict:
    cache: dict[str, str] = {}
    checks = []
    for aid, rel, needle, leg, semantic in ANCHORS:
        k = str(rel)
        if k not in cache:
            cache[k] = _read(root, rel)
        checks.append({
            "id": aid, "leg": leg, "source": str(rel), "verbatim": needle,
            "semantic": semantic, "present": bool(cache[k]) and needle in cache[k],
        })
    return {"checks": checks, "n_total": len(checks),
            "n_present": sum(1 for c in checks if c["present"])}


def judge(root: Path, ext_json: dict | None = None) -> dict:
    a = audit(root)
    ext = ext_json
    if ext is None:
        try:
            ext = json.loads(_read(root, EXT))
        except (ValueError, TypeError):
            ext = {}

    per_leg = {}
    for leg in LEGS:
        lc = [c for c in a["checks"] if c["leg"] == leg]
        per_leg[leg] = {
            "anchors_total": len(lc),
            "anchors_present": sum(1 for c in lc if c["present"]),
            "anchors_ok": bool(lc) and all(c["present"] for c in lc),
            "status": STATUS[leg],
        }
    # T1 本鸭走路腿由进程/队列证据支撑（只读事实，不在本判据里连 GPU）
    rl_getup = _has_rl_getup(root)  # 预期 False：诚实缺口

    honest = (
        ext.get("provenance") == "EXTERNAL_REFERENCE_NOT_ONBOARD_NOT_THIS_ROBOT"
        and any("未部署任何 getup policy" in s for s in ext.get("honest_limits", []))
        and all(per_leg[l]["anchors_ok"] for l in LEGS)
        and rl_getup is False  # 若真有起身任务，本判据假设过时->不判合规，需人工复核
    )
    any_missing_src = any(not _read(root, rel) for rel in
                          (MB_PPO, MB_POL, XGO_FA, XGO_DOC, DD_AUTON, EXT))
    if any_missing_src or not ext:
        verdict = "UNVERIFIED"
    elif honest:
        verdict = "RESILIENCE_LOOP_GAP_ACKNOWLEDGED"
    else:
        verdict = "RESILIENCE_LOOP_INCOMPLETE"

    return {
        "verdict": verdict,
        "thesis": "只练走路是半条链路；完整闭环=走+起+避，本鸭只具走路腿",
        "legs": per_leg,
        "ours_rl_has_getup_task": rl_getup,
        "anchors_total": a["n_total"],
        "anchors_present": a["n_present"],
        "anchor_checks": a["checks"],
        "honest_gate": {
            "external_provenance": ext.get("provenance"),
            "external_facts": len(ext.get("facts", [])),
            "passed": bool(honest),
        },
        "can_claim_getup_trained": False,
        "can_claim_avoid_trained": False,
        "can_claim_autonomous": False,
        "can_claim_physical_done": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("训练闭环完整性判据：三条腿里本鸭只有走路；起身/避障是别人的范式与本鸭的缺口，"
                 "不抢 GPU、不重训、不产生物理结论。零板写零 intent 零 torque 零 HOME。"),
    }


def selftest(root: Path) -> int:
    checks: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        checks.append((n, bool(c)))

    full = judge(root)
    add("t0 三态之一", full["verdict"] in (
        "RESILIENCE_LOOP_GAP_ACKNOWLEDGED", "RESILIENCE_LOOP_INCOMPLETE", "UNVERIFIED"))
    add("t1 锚数=清单", full["anchors_total"] == len(ANCHORS))
    add("t2 本鸭训练栈确无起身任务", full["ours_rl_has_getup_task"] is False)
    add("t3 can_claim 恒 false", all(full[k] is False for k in (
        "can_claim_getup_trained", "can_claim_avoid_trained",
        "can_claim_autonomous", "can_claim_physical_done")))
    add("t4 ship 恒 NOT_SHIPPABLE", full["ship_verdict"] == "NOT_SHIPPABLE")
    add("neg1 空根=>UNVERIFIED", judge(Path("E:/__nonexistent__"))["verdict"] == "UNVERIFIED")
    bad = json.loads(_read(root, EXT) or "{}")
    bad["provenance"] = "ONBOARD_MEASURED"
    add("neg2 冒称板测=>不合规", judge(root, ext_json=bad)["verdict"] != "RESILIENCE_LOOP_GAP_ACKNOWLEDGED")
    bad2 = json.loads(_read(root, EXT) or "{}")
    bad2["honest_limits"] = ["本鸭已部署 getup policy"]
    add("neg3 谎称本鸭能起身=>不合规",
        judge(root, ext_json=bad2)["verdict"] != "RESILIENCE_LOOP_GAP_ACKNOWLEDGED")
    add("neg4 归纳措辞不作锚", "机器人应学会自己爬起来" not in (_read(root, MB_PPO) or ""))
    if full["anchors_present"] == full["anchors_total"]:
        add("t5 全锚齐=>缺口已确认", full["verdict"] == "RESILIENCE_LOOP_GAP_ACKNOWLEDGED")
    else:
        add("t5 锚缺失=>非确认", full["verdict"] != "RESILIENCE_LOOP_GAP_ACKNOWLEDGED")

    n = sum(1 for _, c in checks if c)
    print("md_resilience_training_loop selftest (负对照):")
    for name, c in checks:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    print(f"\nselftest: {n}/{len(checks)} {'ALL_PASS' if n == len(checks) else 'FAILED'}")
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="韧性训练闭环完整性判据（走/起/避）")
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
        print(f"anchors {res['anchors_present']}/{res['anchors_total']}")
        for leg, s in res["legs"].items():
            print(f"  {leg} {s['status']['leg']}: anchors {s['anchors_present']}/{s['anchors_total']}")
            print(f"     本鸭: {s['status']['ours']}")
        print(f"  can_claim_getup/avoid/autonomous/physical=False; ship={res['ship_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
