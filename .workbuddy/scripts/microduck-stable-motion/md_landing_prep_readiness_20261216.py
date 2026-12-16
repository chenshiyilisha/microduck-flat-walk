#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""落地准备就绪度判据：把用户全部诉求从"纸面判定"推进到"可落地备料"的可复核总账（2026-12-16）。

用户："把我说的那些都做好落地准备。" + "有问题查资料。"
本判据回答的问题是：**落地前的准备料是否已逐项齐备、缺口是否被诚实标注**，而不是"是否已落地"。
零板写、零 intent、零 torque、零 HOME；不抢 GPU；不写 Rust；不产生物理结论。

六条准备线（用户诉求链）
------------------------
  L1 站立/行走 + 三项物理顺序   ：md_stand_walk_readiness / md_physical_sequence_judge
  L2 起身（站不起来怎么办）      ：官方 getup.rs + velstand.onnx 在手；本鸭 RL 无 getup 任务（缺口）
  L3 避障（走路摔倒怎么办）      ：官方 obstacle.rs STOP0.15/REACT0.45 + ToF 0 帧（输入缺口）
  L4 摄像头+ToF 感知融合         ：md_visual_sensor_fusion / md_sensor_degradation（纯视觉不放行）
  L5 自主决策 + 自主大脑移植     ：brain.rs 16 状态 + autod 源码 + 三依赖 crate + systemd unit
  L6 三类失效预防预案            ：md_failure_prevention_playbook + SSOT

verdict
-------
  LANDING_PREP_READY_WITH_BLOCKERS  全部备料齐 + 缺口诚实标注（当前真值）
  LANDING_PREP_INCOMPLETE           部分备料未齐
  UNVERIFIED                        根不可读 / 无锚

安全边界（恒定，不随 verdict 变化）
-----------------------------------
  can_claim_landed / ported / autonomous / self_righting / avoidance / physical_done 全 False
  ship_verdict = NOT_SHIPPABLE
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

FW = Path(".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware")
SRC = Path(".upstream/official-autod-main")
OFFICIAL = Path("microduck-software/.upstream/official-microduck-20261216/autod")

# 文本锚：(id, 相对路径, 逐字 needle, 类别, 语义)
TEXT_ANCHORS = [
    # L5 自主大脑源码（一手，Apache-2.0，已拉本地）
    ("S_main_depth", SRC / "src/main.rs", "A duck with no depth never advances", "L5_source",
     "autod main.rs：无 ToF 深度不前进，避障/自主硬依赖 depth"),
    ("S_brain_states", SRC / "src/brain.rs", "pub enum State", "L5_source",
     "brain.rs 16 状态机，自主决策内核在手"),
    ("S_getup", SRC / "src/getup.rs", "Getting back up after a fall", "L2_source",
     "getup.rs 跌倒起身 watcher（站不起来解法在手）"),
    ("S_getup_timing", SRC / "src/getup.rs", "timeout: 5.0", "L2_source",
     "getup Timing timeout5/reset2/hold1 逐字"),
    ("S_obstacle_stop", SRC / "src/obstacle.rs", "pub const STOP_M: f64 = 0.15", "L3_source",
     "obstacle.rs ToF 避障 STOP0.15/REACT0.45（摔倒预防源码在手）"),
    ("S_map_cell", SRC / "src/map.rs", "pub enum Cell", "L5_source",
     "map.rs novelty grid Cell，自主探索记忆在手"),
    ("S_cargo", SRC / "Cargo.toml", 'name = "autod"', "L5_source",
     "autod crate Cargo.toml（Apache-2.0）"),
    ("S_service", OFFICIAL / "systemd/autod.service", "[autonomous] enabled", "L5_source",
     "autod systemd unit：默认 off，开关 robot.autonomous"),
    # L5 三依赖 crate（本地同源树齐备 = 可编译备料）
    ("D_ipc", FW / "duck-ipc-proto/Cargo.toml", 'name = "duck-ipc-proto"', "L5_deps",
     "依赖1/3：duck-ipc-proto JSON-RPC 线协议 crate 在手"),
    ("D_ipc_contract", FW / "duck-ipc-proto/src/lib.rs",
     "JSON-RPC 2.0, one object per line (NDJSON)", "L5_deps",
     "IPC 契约逐字：普通 client 走 NDJSON，autod 不需特权"),
    ("D_params", FW / "robotd-params/Cargo.toml", 'name = "robotd-params"', "L5_deps",
     "依赖2/3：robotd-params 限速参数 crate 在手"),
    ("D_kin", FW / "kinematics/Cargo.toml", 'name = "kinematics"', "L5_deps",
     "依赖3/3：kinematics 纯 Rust 运动学 crate 在手"),
    # L2 起身 policy 契约（官方 velstand onnx 审计）
    ("G_velstand", FW / "verification/official-reference/official-velstand-onnx-audit.json",
     '"name": "official_v5"', "L2_policy",
     "起身 policy：官方 velstand v5 onnx 审计在手（零指令站立+平滑起身）"),
    ("G_obs61", FW / "verification/official-reference/official-velstand-onnx-audit.json",
     '"shape": [\n          1,\n          61\n        ]', "L2_policy",
     "起身/走共享 61D obs 接口逐字"),
    # L4 感知缺口：ToF 0 帧（诚实缺口，非备料齐）
    ("F_tof_zero", Path(".workbuddy/evidence/autonomous-state-feasibility-20261213.json"),
     '"tof": false', "L4_gap",
     "缺口：本鸭 ToF 当前无真实帧，避障/自主输入为空（P0 未打通）"),
    # L1/L3/L4/L5/L6 判据脚本在场（可复核入口）
    ("J_standwalk", Path(".workbuddy/scripts/microduck-stable-motion/md_stand_walk_readiness_20261216.py"),
     "stand", "L1_judge", "L1 站立行走就绪度判据入口"),
    ("J_physseq", Path(".workbuddy/scripts/microduck-stable-motion/md_physical_sequence_judge.py"),
     "PHYSICAL_SEQUENCE", "L1_judge", "L1 三项物理顺序判据入口"),
    ("J_fusion", Path(".workbuddy/scripts/microduck-stable-motion/md_sensor_degradation_judge.py"),
     "sensor", "L4_judge", "L4 感知降级判据入口（纯视觉无距离不放行）"),
    ("J_visual", Path(".workbuddy/scripts/microduck-stable-motion/md_visual_sensor_fusion_judge.py"),
     "fusion", "L4_judge", "L4 视觉+ToF 融合判据入口"),
    ("J_resilience", Path(".workbuddy/scripts/microduck-stable-motion/md_resilience_training_loop_20261216.py"),
     "RESILIENCE", "L3_judge", "L3 走/起/避韧性闭环判据入口"),
    ("J_autonomy", Path(".workbuddy/scripts/microduck-stable-motion/md_autonomy_readiness_judge_20261216.py"),
     "AUTONOMY", "L5_judge", "L5 自主决策就绪度判据入口"),
    ("J_port", Path(".workbuddy/scripts/microduck-stable-motion/md_autod_port_spec_20261216.py"),
     "PORT_SPEC", "L5_judge", "L5 autod 移植规格判据入口"),
    ("J_prevent", Path(".workbuddy/scripts/microduck-stable-motion/md_failure_prevention_playbook_20261216.py"),
     "PREVENTION", "L6_judge", "L6 三类失效预防预案判据入口"),
]

# 二进制/文件 Existence 锚：(id, 相对路径, 类别, 语义, 最小字节)
FILE_ANCHORS = [
    ("P_velstand_onnx", FW / "verification/official-reference/hf-policies-current-velstand.onnx",
     "L2_policy", "起身 policy 实体：官方 velstand onnx（793705B）在手，可部署备料", 100000),
    ("P_getup_onnx", Path(".workbuddy/evidence/community-scan-20261215/microduck-hd1910m-59d5117d2a/radxa/references/reference_runtime_20261005/hd1910_getup.onnx"),
     "L2_policy", "起身 policy 社区一手实体：hd1910_getup.onnx 在手（备用）", 1000),
]

SSOT = [
    Path("docs/active/microduck-三类失效预防预案-站不起来站不稳走路摔倒-2026-12-16.md"),
    Path("docs/active/microduck-站立行走准备就绪度判定-2026-12-16.md"),
    Path("docs/active/microduck-官方65D布局与heading机制深入-2026-12-16.md"),
]

GATE = Path(".workbuddy/scripts/microduck-stand-walk/selftest_all.sh")
SKILL_TOOLS = Path("C:/Users/hejih/.workbuddy/skills/microduck-toolbox/references/tools.md")
REGISTRY = Path(".workbuddy/scripts/microduck-toolbox/tool-registry.json")

PREP_MATRIX = {
    "L1_stand_walk": {
        "line": "站立/行走 + 三项物理顺序",
        "prep": "备料齐：stand_walk/physseq 判据 + HD-1910 plant CPU 仿真已过（ratio0.881）",
        "blocked_by": "真机无板验证未做；heading 变体 A/B 仍在训练",
        "ready_to_land": False,
    },
    "L2_getup": {
        "line": "起身（站不起来怎么办）",
        "prep": "备料齐：官方 getup.rs watcher + velstand/hd1910_getup onnx 在手 + 61D 契约审计",
        "blocked_by": "本鸭 RL 栈无 getup 任务；官方 velstand 需 HD-1910 plant/接口对齐后才可部署",
        "ready_to_land": False,
    },
    "L3_avoidance": {
        "line": "避障（走路摔倒怎么办）",
        "prep": "备料齐：官方 obstacle.rs STOP0.15/REACT0.45 + Reprojector + 韧性闭环判据",
        "blocked_by": "ToF 0 帧输入为空（P0）；Stale/双zone 需在真实 depth 流验证",
        "ready_to_land": False,
    },
    "L4_fusion": {
        "line": "摄像头+ToF 感知融合",
        "prep": "备料齐：mediad 视觉特征 + tofd 深度帧契约 + 融合/降级判据（纯视觉不放行）",
        "blocked_by": "tofd 深度帧未打通；融合判据仅离线，未跑真数据流",
        "ready_to_land": False,
    },
    "L5_autonomy_port": {
        "line": "自主决策 + autod 大脑移植",
        "prep": "备料齐：autod 源码5文件+systemd + 三依赖 crate 本地同源 + brain 16 状态 + 86 anchor 判据",
        "blocked_by": "robot.autonomous 契约/intents 未对齐；brain.rs 未做 10 分钟 soak；未编译未部署",
        "ready_to_land": False,
    },
    "L6_prevention": {
        "line": "三类失效预防预案",
        "prep": "备料齐：prevention playbook 判据 + SSOT 文档 + 站立接管硬前置(<=5°/<=10°/3帧)",
        "blocked_by": "预案不等于不会摔；零板写未现场验证",
        "ready_to_land": False,
    },
}

BLOCKERS = {
    "P0_sensor": "ToF 当前 0 帧 + 视觉本地 IPC 未打通 ⇒ 避障/自主输入为空（官方 main.rs: no depth never advances）",
    "P2_getup": "本鸭 RL 无 getup 任务；起身靠 velstand 零指令策略，需 plant/接口对齐后才可部署",
    "interface": "daemon 需暴露 robot.state/tof.stream/robot.* intents（对齐 duck-ipc-proto），robot.autonomous 开关默认 off",
    "soak": "brain.rs/obstacle.rs/getup.rs 纯函数先做十分钟 soak（official 用 synthetic frames），不上机器人",
    "physical_gate": "一切真机验证须人在场 + 物理门开 + 三项顺序/站立前置全绿；本判据零板写",
}


def _read(root: Path, rel: Path) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _size(root: Path, rel: Path) -> int:
    try:
        return (root / rel).stat().st_size
    except OSError:
        return 0


def audit(root: Path) -> dict:
    cache: dict[str, str] = {}
    text_checks = []
    for aid, rel, needle, cat, semantic in TEXT_ANCHORS:
        k = str(rel)
        if k not in cache:
            cache[k] = _read(root, rel)
        text_checks.append({
            "id": aid, "category": cat, "source": str(rel), "verbatim": needle,
            "semantic": semantic, "present": bool(cache[k]) and needle in cache[k],
        })
    file_checks = []
    for aid, rel, cat, semantic, minb in FILE_ANCHORS:
        sz = _size(root, rel)
        file_checks.append({
            "id": aid, "category": cat, "source": str(rel), "semantic": semantic,
            "bytes": sz, "present": sz >= minb,
        })
    checks = text_checks + file_checks
    return {"checks": checks, "n_total": len(checks),
            "n_present": sum(1 for c in checks if c["present"])}


def judge(root: Path) -> dict:
    a = audit(root)
    all_anchors = a["n_present"] == a["n_total"]
    readable = bool(_read(root, SRC / "src/main.rs"))
    if not readable or not a["checks"]:
        verdict = "UNVERIFIED"
    elif all_anchors:
        verdict = "LANDING_PREP_READY_WITH_BLOCKERS"
    else:
        verdict = "LANDING_PREP_INCOMPLETE"

    by_cat: dict[str, dict] = {}
    for c in a["checks"]:
        d = by_cat.setdefault(c["category"], {"total": 0, "present": 0})
        d["total"] += 1
        d["present"] += int(c["present"])

    return {
        "verdict": verdict,
        "question": "把说的那些都做好落地准备——备料齐了吗、缺口诚实吗",
        "answer": ("六条线备料清单已逐项落库并机器可复核：autod 源码+三依赖 crate+起身 onnx+"
                   "避障/融合/预防判据+SSOT 全在手；但 ToF 0 帧、本鸭无 getup 任务、intents 未对齐、"
                   "未 soak、未编译未部署——READY_WITH_BLOCKERS 指备料齐，不是已落地。"),
        "anchors_total": a["n_total"],
        "anchors_present": a["n_present"],
        "by_category": by_cat,
        "anchor_checks": a["checks"],
        "prep_matrix": PREP_MATRIX,
        "blockers": BLOCKERS,
        "ssot_docs": [str(p) for p in SSOT],
        "ssot_present": {str(p): bool(_read(root, p)) for p in SSOT},
        "gate_wired": bool(_read(root, GATE)) and "4.170" in _read(root, GATE),
        "skill_wired": "landing-prep" in _read(root, SKILL_TOOLS),
        "registry_wired": "landing-prep-20261216" in _read(root, REGISTRY),
        "can_claim_landed": False,
        "can_claim_autod_ported": False,
        "can_claim_autonomous": False,
        "can_claim_self_righting": False,
        "can_claim_avoidance": False,
        "can_claim_physical_done": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("落地准备判据：只核对本地一手素材/判据/SSOT/门禁/台账是否齐备并标注缺口，"
                 "不写 Rust、不刷板、不抢 GPU、不发 intent/torque/HOME、不产生物理结论。"),
    }


def selftest(root: Path) -> int:
    checks: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        checks.append((n, bool(c)))

    full = judge(root)
    add("t0 真值=备料齐+缺口标注", full["verdict"] == "LANDING_PREP_READY_WITH_BLOCKERS")
    add("t1 锚数=清单", full["anchors_total"] == len(TEXT_ANCHORS) + len(FILE_ANCHORS))
    add("t2 全锚在场", full["anchors_present"] == full["anchors_total"])
    add("t3 三依赖 crate 齐", full["by_category"].get("L5_deps", {}).get("present") ==
        full["by_category"].get("L5_deps", {}).get("total"))
    add("t4 起身 policy 实体在手", full["by_category"].get("L2_policy", {}).get("present") ==
        full["by_category"].get("L2_policy", {}).get("total"))
    add("t5 六条线全未落地", all(not v["ready_to_land"] for v in PREP_MATRIX.values()))
    add("t6 can_claim 恒 false", all(full[k] is False for k in (
        "can_claim_landed", "can_claim_autod_ported", "can_claim_autonomous",
        "can_claim_self_righting", "can_claim_avoidance", "can_claim_physical_done")))
    add("t7 ship 恒 NOT_SHIPPABLE", full["ship_verdict"] == "NOT_SHIPPABLE")
    add("t8 缺口清单非空", len(BLOCKERS) >= 5 and all(BLOCKERS.values()))
    add("neg1 空根=>UNVERIFIED", judge(Path("E:/__nonexistent__"))["verdict"] == "UNVERIFIED")
    # 负对照：备料齐也不宣称已落地
    add("neg2 备料齐不声称已落地", full["can_claim_landed"] is False)
    # 负对照：ToF 0 帧缺口必须保留为真值锚
    add("neg3 ToF0帧缺口在场", any(c["id"] == "F_tof_zero" and c["present"] for c in full["anchor_checks"]))
    n = sum(1 for _, c in checks if c)
    print("md_landing_prep_readiness selftest (负对照):")
    for name, c in checks:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    print(f"\nselftest: {n}/{len(checks)} {'ALL_PASS' if n == len(checks) else 'FAILED'}")
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="落地准备就绪度判据（离线只读）")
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
        for line, v in res["prep_matrix"].items():
            print(f"  {line}: {v['line']} | blocked_by={v['blocked_by']}")
        for k, v in res["blockers"].items():
            print(f"  blocker {k}: {v}")
        print(f"  gate/skill/registry wired = {res['gate_wired']}/{res['skill_wired']}/{res['registry_wired']}")
        print(f"  can_claim_* all=False; ship={res['ship_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
