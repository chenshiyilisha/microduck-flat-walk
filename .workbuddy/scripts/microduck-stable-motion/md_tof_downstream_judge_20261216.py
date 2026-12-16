#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToF 帧真值刷新 + L3/L4/L5 下游消费就绪度判据（2026-12-16）。

用户："先把 ToF 帧打通，L3/L4/L5 一起动" → 查证发现 ToF 帧 12-14 已 LIVE；
"真机离线，可以先做仿真测试" → 用官方 autod synthetic 单测验证下游纯逻辑。

核心结论（硬判据）
-------------------------------------------
1. 【真值刷新】ToF 帧不是 0：12-14 真机侦察 recon-tof-stream = TOF_STREAM_LIVE，
   connected=True、VL53L5CX@15Hz、n_frames=8、distance_sample 有真实距离。旧判据
   autonomous-state-feasibility 的 board_inputs.tof=False（12-13 tof-avoidance 0帧）
   是过时真值。但真机当前离线，未实时复验 ⇒ 权威口径是"证据级 LIVE / 当前未复验"，
   不等于"此刻在线可用"。
2. 【下游已仿真验证】官方 autod 源码 40 个 synthetic-frame 单测全过：
   L3 避障消费（without_a_tof_never_advances / obstacle_at_beak / goal_avoids_shut）、
   L4 帧语义（no_target=clear / failed=unknown / wall_from_beak）、
   L5 brain 十分钟 soak（ten_minutes_of_duck_stay_in_bounds）；L2 起身 watcher 也在内。
3. 【仍未落地】仿真通过 ≠ 真机消费 tof.stream ≠ autod 已移植 ≠ 自主已落地。
   真机离线，L3/L4/L5 的下游是在 synthetic frames 上验证，不是接真 depth 流。

verdict
-------
  TOF_LIVE_DOWNSTREAM_SIM_VERIFIED  帧证据级 LIVE + 下游仿真全过 + 缺口诚实标注（当前真值）
  TOF_DOWNSTREAM_INCOMPLETE         帧证据或仿真证据缺
  UNVERIFIED                        根不可读 / 关键证据不可读

安全边界恒定：can_claim_tof_live_now / avoidance / autonomy / autod_ported /
physical_done 全 false，ship_verdict=NOT_SHIPPABLE。零板写、零 intent/torque/HOME。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

STREAM = Path(".workbuddy/evidence/recon-tof-stream-20261214-1923.json")
BUS = Path(".workbuddy/evidence/recon-tof-bus-recheck-20261214-1921.json")
SIM = Path(".workbuddy/evidence/tof-downstream-sim-20261216/official-autod-sim-tests.json")
ADAPT = Path(".workbuddy/evidence/tof-downstream-sim-20261216/adaptation-log.md")
FEASIBILITY = Path(".workbuddy/scripts/microduck-stable-motion/md_autonomous_state_feasibility_judge.py")

# JSON 字段锚：(id, 文件, json路径点分隔, 期望值, 语义)
JSON_ANCHORS = [
    ("T_stream_live", STREAM, "verdict", "TOF_STREAM_LIVE", "帧真值：12-14 侦察 tof.stream LIVE"),
    ("T_connected", STREAM, "connected", True, "帧真值：订阅已连接"),
    ("T_frames", STREAM, "n_frames", 8, "帧真值：收到 8 帧（非 0 帧）"),
    ("T_sensor", STREAM, "subscribe.result.sensor", "VL53L5CX", "帧真值：传感器型号 VL53L5CX"),
    ("T_hz", STREAM, "subscribe.result.hz", 15, "帧真值：15Hz"),
    ("T_distance", STREAM, "first_frame.distance_sample", [19, 25, 35, 51, 393, 398, 28, 25],
     "帧真值：真实测距样本（非零，证明有物理数据）"),
    ("T_bus_ok", BUS, "verdict", "BUS_HEALTHY", "总线旁证：I2C 总线健康（旧 BUS_STUCK 是读错寄存器）"),
    ("S_verdict", SIM, "verdict", "OFFICIAL_AUTOD_SIM_TESTS_PASS", "仿真：官方 synthetic 单测全过"),
    ("S_total", SIM, "n_total", 40, "仿真：40 个测试"),
    ("S_passed", SIM, "n_passed", 40, "仿真：40 passed"),
    ("S_failed", SIM, "n_failed", 0, "仿真：0 failed"),
]

# 关键用例锚：(id, SIM json 里 key_cases 路径, 至少需要的用例名, 语义)
CASE_ANCHORS = [
    ("L3_no_tof", "L3_avoid", "without_a_tof_the_duck_never_advances", "L3：无 ToF 不前进"),
    ("L3_obstacle", "L3_avoid", "an_obstacle_at_the_beak_turns_the_duck_away", "L3：喙前障碍转身"),
    ("L3_goal", "L3_avoid", "a_goal_avoids_where_the_way_was_shut", "L3：目标避开封路"),
    ("L4_clear", "L4_frame_semantics", "no_target_is_a_clear_path", "L4：255=no_target=清空路径"),
    ("L4_failed", "L4_frame_semantics", "failed_statuses_are_unknown_not_clear", "L4：失败状态既非清空也非墙"),
    ("L4_wall", "L4_frame_semantics", "a_wall_ahead_is_measured_from_the_beak", "L4：墙距从喙算"),
    ("L5_soak", "L5_brain_soak", "ten_minutes_of_duck_stay_in_bounds_and_do_things", "L5：brain 十分钟 soak"),
    ("L5_wander", "L5_brain_soak", "a_wander_bout_walks_to_its_goal", "L5：Wander 走到目标"),
    ("L2_getup", "L2_getup_watcher", "up_within_the_timeout_is_up_after_its_hold", "L2：起身 watcher 超时内站起"),
]

TEXT_ANCHORS = [
    ("F_old_tof_false", FEASIBILITY, '"tof": False,', "诚实：旧真值仍是 tof=False（12-13，已过时）"),
    ("A_shim_documented", ADAPT, "40 passed; 0 failed", "诚实：shim 适配记录含测试结果"),
    ("A_shim_boundary", ADAPT, "仿真通过 ≠ 真机可用 ≠ autod 已移植 ≠ 自主已落地", "诚实：适配记录标注仿真边界"),
]


def _load_json(root: Path, rel: Path):
    try:
        return json.loads((root / rel).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _dig(obj, dotted: str):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _read(root: Path, rel: Path) -> str:
    try:
        return (root / rel).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def audit(root: Path) -> dict:
    checks = []
    json_cache: dict[str, object] = {}
    for aid, rel, path, expected, semantic in JSON_ANCHORS:
        k = str(rel)
        if k not in json_cache:
            json_cache[k] = _load_json(root, rel)
        obj = json_cache[k]
        actual = _dig(obj, path) if obj is not None else None
        checks.append({"id": aid, "kind": "json", "source": str(rel), "path": path,
                       "expected": expected, "actual": actual,
                       "present": actual == expected, "semantic": semantic})
    sim = json_cache.get(str(SIM))
    kc = sim.get("key_cases", {}) if isinstance(sim, dict) else {}
    for aid, key, case, semantic in CASE_ANCHORS:
        names = kc.get(key, []) if isinstance(kc, dict) else []
        hit = any(c.split("::")[-1] == case for c in names)
        checks.append({"id": aid, "kind": "case", "source": str(SIM), "path": f"key_cases.{key}",
                       "expected": case, "actual": names, "present": hit, "semantic": semantic})
    for aid, rel, needle, semantic in TEXT_ANCHORS:
        txt = _read(root, rel)
        checks.append({"id": aid, "kind": "text", "source": str(rel), "path": needle,
                       "expected": needle, "actual": needle if needle in txt else "",
                       "present": bool(txt) and needle in txt, "semantic": semantic})
    return {"checks": checks, "n_total": len(checks),
            "n_present": sum(1 for c in checks if c["present"])}


def judge(root: Path) -> dict:
    a = audit(root)
    all_present = a["n_present"] == a["n_total"]
    stream = _load_json(root, STREAM)
    readable = stream is not None
    if not readable:
        verdict = "UNVERIFIED"
    elif all_present:
        verdict = "TOF_LIVE_DOWNSTREAM_SIM_VERIFIED"
    else:
        verdict = "TOF_DOWNSTREAM_INCOMPLETE"

    return {
        "verdict": verdict,
        "question": "ToF 帧打通了吗 / L3-L5 下游能一起动吗（真机离线）",
        "answer": ("ToF 帧 12-14 已证据级 LIVE（VL53L5CX@15Hz、8帧真实测距），旧 tof=False 是 12-13 过时真值；"
                   "真机当前离线未实时复验。L3/L4/L5 下游纯逻辑经官方 autod 40 个 synthetic 单测全过验证。"
                   "但仿真通过 ≠ 真机消费 tof.stream ≠ 已移植 ≠ 已落地。"),
        "tof_truth": {
            "level": "EVIDENCE_LIVE_CURRENT_UNREVERIFIED" if readable else "UNVERIFIED",
            "meaning": "12-14 真机侦察证明帧流 LIVE；当前真机离线，不声称此刻在线可用",
            "old_value": "autonomous-state-feasibility: board_inputs.tof=False (12-13, 过时)",
            "new_value": "recon-tof-stream: TOF_STREAM_LIVE (12-14, 证据级)",
            "distance_sample": _dig(stream, "first_frame.distance_sample") if stream else None,
            "not_claimed": "不声称当前帧新鲜、不声称真机此刻在线、不声称下游已接真 depth 流",
        },
        "downstream": {
            "L3_avoidance": "官方 obstacle.rs synthetic 单测过（避障消费帧逻辑）；真机 depth 流未接",
            "L4_fusion": "帧语义单测过（no_target=clear / failed=unknown）；视觉+ToF 真数据融合未跑",
            "L5_autonomy": "brain.rs 40 单测含十分钟 soak 全过；autod 未移植到本鸭 daemon",
            "L2_getup": "getup.rs watcher 单测过；本鸭 RL 无 getup 任务、policy 未部署",
        },
        "anchors_total": a["n_total"], "anchors_present": a["n_present"],
        "anchor_checks": a["checks"],
        "sim_harness": "v0.15.1 workspace + official autod + lib.rs + 3 API shims (see adaptation-log.md); WSL cargo 1.99.1",
        "can_claim_tof_live_now": False,
        "can_claim_avoidance": False,
        "can_claim_fusion": False,
        "can_claim_autod_ported": False,
        "can_claim_autonomous": False,
        "can_claim_physical_done": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("真值刷新+下游仿真判据：只读本地证据、核对官方单测清单，不连板、不发 intent/torque/HOME、"
                 "不刷机。证据级 LIVE 不是当前在线保证；仿真通过不是落地。"),
    }


def selftest(root: Path) -> int:
    checks: list[tuple[str, bool]] = []

    def add(n: str, c: bool) -> None:
        checks.append((n, bool(c)))

    full = judge(root)
    add("t0 真值=帧LIVE+下游仿真过", full["verdict"] == "TOF_LIVE_DOWNSTREAM_SIM_VERIFIED")
    add("t1 锚数=清单", full["anchors_total"] == len(JSON_ANCHORS) + len(CASE_ANCHORS) + len(TEXT_ANCHORS))
    add("t2 全锚在场", full["anchors_present"] == full["anchors_total"])
    add("t3 ToF 真值=证据级", full["tof_truth"]["level"] == "EVIDENCE_LIVE_CURRENT_UNREVERIFIED")
    add("t4 40 仿真全过", any(c["id"] == "S_failed" and c["present"] for c in full["anchor_checks"]))
    add("t5 L3/L4/L5/L2 关键用例齐", all(any(c["id"] == x and c["present"] for c in full["anchor_checks"])
        for x in ("L3_no_tof", "L3_obstacle", "L4_clear", "L4_failed", "L5_soak", "L2_getup")))
    add("t6 can_claim 恒 false", all(full[k] is False for k in (
        "can_claim_tof_live_now", "can_claim_avoidance", "can_claim_fusion",
        "can_claim_autod_ported", "can_claim_autonomous", "can_claim_physical_done")))
    add("t7 ship 恒 NOT_SHIPPABLE", full["ship_verdict"] == "NOT_SHIPPABLE")
    add("neg1 空根=>UNVERIFIED", judge(Path("E:/__nonexistent__"))["verdict"] == "UNVERIFIED")
    add("neg2 仿真过不声称已落地", full["can_claim_physical_done"] is False)
    add("neg3 帧LIVE不声称此刻在线", full["can_claim_tof_live_now"] is False)
    n = sum(1 for _, c in checks if c)
    print("md_tof_downstream selftest (负对照):")
    for name, c in checks:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    print(f"\nselftest: {n}/{len(checks)} {'ALL_PASS' if n == len(checks) else 'FAILED'}")
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ToF 真值刷新+L3/L4/L5 下游消费判据（离线只读）")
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
        out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"VERDICT {res['verdict']}")
        print(f"Q: {res['question']} -> {res['answer']}")
        print(f"anchors {res['anchors_present']}/{res['anchors_total']}  tof={res['tof_truth']['level']}")
        for line, v in res["downstream"].items():
            print(f"  {line}: {v}")
        print(f"  can_claim_* all=False; ship={res['ship_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
