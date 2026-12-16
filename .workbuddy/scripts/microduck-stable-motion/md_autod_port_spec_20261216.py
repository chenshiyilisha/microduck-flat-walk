#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自主行为大脑移植规格判据：autod 移植前置与一手蓝图核对（2026-12-16）。

用户："自主行为大脑 我要移植。" 本判据回答移植工程问题，不写 Rust、不刷板、不抢 GPU。

核心结论（硬判据，2026-12-16 外网一手纠正）
-------------------------------------------
1. 【重要纠正】官方 autod 源码是公开的，已拉到本地：
   `.upstream/official-autod-main/` = main.rs(1264) + brain.rs(2778) + getup.rs(194)
   + obstacle.rs(476) + map.rs(225) + Cargo.toml，Apache-2.0。
   GitHub API 一手确认 `pollen-robotics/microduck` 顶层有 `autod/` crate，README 明写
   "autod is the duck's own brain"。**不用自己写，直接移植官方实现。**
2. 旧快照的"源码不存在"是历史状态：`.upstream/firmware-deep-dive-20261202/pollen-main`
   （旧快照无 autod）与 ideas 文档 "autonomous.rs exists nowhere in the daemon"
   是 0791fcd/v0.15.1 时代的记录；官方 main 后来已移植。保留作诚实脉络，不作当前结论。
3. 官方源码把用户全部追问都实现了：
   - getup.rs：跌倒起身 watcher，Timing{timeout5s/reset2s/hold1s}，cut policy→回init→重试；
   - obstacle.rs：ToF 避障 STOP_M=0.15/REACT_M=0.45，Reprojector 按重力水平化、255=observed
     clear、STALE_S 记忆障碍、双 zone 确认防噪；
   - brain.rs：16 状态机 enum State + energy 模型 + novelty grid 持久化 + Wander odometry 目标。
4. 依赖前置仍需打通：本鸭 tof.frame 当前 0 帧（P0）、起身 policy 缺（P2）⇒ 源码有了但要能跑起来
   还需传感器/起身/daemon intents 契约对齐。移植 ≠ 已落地。

verdict
-------
  PORT_SPEC_SOURCE_AVAILABLE  官方源码已拉到本地、蓝图契约依赖判清（当前真值）
  PORT_SPEC_INCOMPLETE        源码或蓝图或依赖未判清
  UNVERIFIED                  一手源码/设计稿不可读

安全边界：can_claim_autod_ported / autonomous / physical_done 全 false，ship=NOT_SHIPPABLE。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

DESIGN = Path(".upstream/firmware-deep-dive-20261202/pollen-main/docs/design/autonomous.md")
IDEAS = Path(".upstream/firmware-deep-dive-20261202/pollen-v0.15.1/docs/ideas/autonomous_behavior.md")
AUTONOMY = Path(".workbuddy/scripts/microduck-stable-motion/md_autonomy_readiness_judge_20261216.py")
RESIL = Path(".workbuddy/scripts/microduck-stable-motion/md_resilience_training_loop_20261216.py")
# 2026-12-16 外网一手：官方 autod crate 源码（Apache-2.0）已拉到本地
SRC_DIR = Path(".upstream/official-autod-main")
SRC_MAIN = SRC_DIR / "src/main.rs"
SRC_BRAIN = SRC_DIR / "src/brain.rs"
SRC_GETUP = SRC_DIR / "src/getup.rs"
SRC_OBST = SRC_DIR / "src/obstacle.rs"
SRC_MAP = SRC_DIR / "src/map.rs"
SRC_CARGO = SRC_DIR / "Cargo.toml"

ANCHORS = [
    ("D_autod_shape", DESIGN, "`autod` — the autonomous brain", "blueprint",
     "一手设计稿：autod 是要移植的大脑 daemon"),
    ("D_socket_client", DESIGN, "unprivileged socket client", "contract",
     "输入契约：autod 是无特权 socket client，像 padd"),
    ("D_inputs", DESIGN, "reads `robot.state` from `robotd`", "contract",
     "输入：robot.state 50Hz"),
    ("D_tof", DESIGN, "tof.frame", "contract",
     "输入：tof.frame 15Hz（当前 0 帧 ⇒ 依赖未通）"),
    ("D_intents", DESIGN, "sends ordinary intents back", "contract",
     "输出：普通 intents，无特权"),
    ("D_brain_pure", DESIGN, "is pure: it reads a snapshot", "blueprint",
     "结构：brain.rs 纯函数，不碰 socket，可 10 分钟 soak 测试"),
    ("D_switch", DESIGN, "robot.autonomous", "blueprint",
     "开关：robotd 持有 robot.autonomous，默认 off"),
    ("D_standup", DESIGN, "Standing up without a pad", "blueprint",
     "能力：无需手柄 robot.enable 站立（依赖起身 policy）"),
    ("D_novelty_disk", DESIGN, "novelty grid is kept on disk", "blueprint",
     "记忆：novelty grid 磁盘持久化"),
    ("D_draft", DESIGN, "Status: draft", "honesty",
     "诚实：官方设计稿状态是 draft，不是成品源码"),
    ("I_source_missing", IDEAS, "exists nowhere in the daemon", "honesty",
     "历史状态：旧快照/ideas 记录源码不存在（官方 main 后来已移植，非当前结论）"),
    # 2026-12-16 外网一手纠正：官方 autod 源码公开且已拉到本地
    ("S_main", SRC_MAIN, "the autonomous brain, as an intent client", "source",
     "官方源码：autod main.rs 是 intent client daemon"),
    ("S_brain_states", SRC_BRAIN, "pub enum State", "source",
     "官方源码：brain.rs 有 16 状态机 enum State"),
    ("S_brain_energy", SRC_BRAIN, "a randomised state machine on an energy model", "source",
     "官方源码：brain.rs 是 energy 模型驱动的随机状态机"),
    ("S_getup", SRC_GETUP, "Getting back up after a fall", "source",
     "官方源码：getup.rs 跌倒起身 watcher（用户问的站不起来解法）"),
    ("S_getup_timing", SRC_GETUP, "timeout: 5.0", "source",
     "官方源码：getup Timing timeout5/reset2/hold1"),
    ("S_obstacle", SRC_OBST, "pub const STOP_M: f64 = 0.15", "source",
     "官方源码：obstacle.rs ToF 避障 STOP_M/REACT_M（用户问的避障）"),
    ("S_obstacle_reproject", SRC_OBST, "Reprojector", "source",
     "官方源码：障碍 beam 按重力水平化（比朴素阈值成熟）"),
    ("S_cargo", SRC_CARGO, 'name = "autod"', "source",
     "官方源码：autod crate Cargo.toml（Apache-2.0）"),
    ("R_brain_missing", AUTONOMY, "AUTONOMY_NOT_READY_BRAIN_MISSING", "deps",
     "依赖：自主就绪度判据大脑缺失"),
    ("R_getup_gap", RESIL, "ours_rl_has_getup_task", "deps",
     "依赖：起身能力缺（P2）"),
]

PRECOND = {
    "source": "已解决：官方 autod 源码(main/brain/getup/obstacle/map.rs)已拉到本地 .upstream/official-autod-main，Apache-2.0，不用自己写",
    "P0_sensor": "tof.frame 必须有真实帧（当前 0 帧）+ 视觉本地 IPC 打通，否则避障/自主输入为空；官方 main.rs 明写'A duck with no depth never advances'",
    "P2_getup": "官方 getup.rs 是 watcher，真正站起靠官方 velstand.onnx（默认 perpetual 策略：零指令站立+摔倒平滑起身，microduck-policies 已发布）；本鸭 kissqy 自有 policy 缺此能力，可考虑部署官方 velstand（需 HD-1910 plant/接口对齐）",
    "interface": "本机 daemon 需暴露 robot.state/tof.stream/robot.* intents 契约（对齐官方 duck-ipc-proto；本机同源树有该 crate）",
    "soak": "brain.rs 纯函数先做十分钟 soak 测试，不上机器人（对齐 §D_brain_pure 与官方源码注释）",
}


def _read(root: Path, rel: Path) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def audit(root: Path) -> dict:
    cache: dict[str, str] = {}
    checks = []
    for aid, rel, needle, cat, semantic in ANCHORS:
        k = str(rel)
        if k not in cache:
            cache[k] = _read(root, rel)
        checks.append({
            "id": aid, "category": cat, "source": str(rel), "verbatim": needle,
            "semantic": semantic, "present": bool(cache[k]) and needle in cache[k],
        })
    return {"checks": checks, "n_total": len(checks),
            "n_present": sum(1 for c in checks if c["present"])}


def judge(root: Path) -> dict:
    """源码已在本地（官方开源），真值由源码锚是否存在派生，不再有 source_obtained 开关。"""
    a = audit(root)
    all_anchors = a["n_present"] == a["n_total"]
    design_readable = bool(_read(root, DESIGN))
    source_anchors = [c for c in a["checks"] if c["category"] == "source"]
    source_in_hand = bool(source_anchors) and all(c["present"] for c in source_anchors)
    if not design_readable or not source_anchors:
        verdict = "UNVERIFIED"
    elif all_anchors and source_in_hand:
        verdict = "PORT_SPEC_SOURCE_AVAILABLE"
    else:
        verdict = "PORT_SPEC_INCOMPLETE"

    return {
        "verdict": verdict,
        "question": "自主行为大脑能移植吗 / 没有公开源码能不能自己写",
        "answer": ("不用自己写：官方 autod 源码已公开（Apache-2.0）且已拉到本地，含 16 状态"
                   "brain.rs + 起身 getup.rs + 避障 obstacle.rs；直接移植官方实现。"
                   "但本鸭 ToF 0 帧/起身 policy 缺/接口需对齐，移植≠已落地，仍不抢 GPU 不刷板。"),
        "anchors_total": a["n_total"],
        "anchors_present": a["n_present"],
        "anchor_checks": a["checks"],
        "source_code_in_hand": source_in_hand,
        "source_files": [str(SRC_MAIN), str(SRC_BRAIN), str(SRC_GETUP), str(SRC_OBST), str(SRC_MAP), str(SRC_CARGO)],
        "preconditions": PRECOND,
        "port_steps_from_official": [
            "1 源码已到手：.upstream/official-autod-main（Apache-2.0，GitHub API 一手确认 autod/ crate 公开）",
            "2 读 main.rs 三连接（commands/state/depth）+ brain.rs 纯函数 + obstacle.rs + getup.rs + map.rs",
            "3 brain.rs/obstacle.rs/getup.rs 纯函数先 soak 测试不上机器人（官方测试用 synthetic frames）",
            "4 对齐本机 daemon 契约 duck-ipc-proto/robotd-params/kinematics（同源树都有）+ robot.autonomous 开关",
            "5 部署官方 standing policy（Get back up ONNX）+ 打通 ToF 帧，才在人在场+物理门开条件下现场验证",
        ],
        "can_claim_autod_ported": False,
        "can_claim_autonomous": False,
        "can_claim_physical_done": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("移植规格判据：只核对一手设计稿/输入契约/依赖前置，不写 Rust、不刷板、不抢 GPU、"
                 "不产生物理结论。零板写零 intent 零 torque 零 HOME。"),
    }


def selftest(root: Path) -> int:
    checks: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        checks.append((n, bool(c)))

    full = judge(root)
    add("t0 真值=源码已在手可移植", full["verdict"] == "PORT_SPEC_SOURCE_AVAILABLE")
    add("t1 锚数=清单", full["anchors_total"] == len(ANCHORS))
    add("t2 源码锚全在手", full["source_code_in_hand"] is True)
    add("t3 can_claim 恒 false", all(full[k] is False for k in (
        "can_claim_autod_ported", "can_claim_autonomous", "can_claim_physical_done")))
    add("t4 ship 恒 NOT_SHIPPABLE", full["ship_verdict"] == "NOT_SHIPPABLE")
    add("neg1 空根=>UNVERIFIED", judge(Path("E:/__nonexistent__"))["verdict"] == "UNVERIFIED")
    # 负对照：源码在手也不宣称已移植（判据只核规格，不实现/不刷板）
    add("neg2 源码在手也不声称已移植", full["can_claim_autod_ported"] is False)
    add("neg3 归纳措辞不作锚", "应实现一个自主大脑" not in (_read(root, SRC_BRAIN) or ""))
    n = sum(1 for _, c in checks if c)
    print("md_autod_port_spec selftest (负对照):")
    for name, c in checks:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    print(f"\nselftest: {n}/{len(checks)} {'ALL_PASS' if n == len(checks) else 'FAILED'}")
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="自主行为大脑移植规格判据（离线只读）")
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
        print(f"anchors {res['anchors_present']}/{res['anchors_total']}  source_in_hand={res['source_code_in_hand']}")
        for k, v in res["preconditions"].items():
            print(f"  precond {k}: {v}")
        print(f"  can_claim_autod_ported/autonomous/physical=False; ship={res['ship_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
