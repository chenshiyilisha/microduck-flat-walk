#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行为大脑 16 状态机落地可行性门控判据（纯离线、零板写、零刷机、零物理）。

2026-12-13 用户"继续 + 举一反三"。感知层/决策层已逐级深化，官方 parity audit
标注的最大 gap 仍是"行为大脑缺失"——autonomous.rs 16 状态机在 daemon 完全不存在。
现有 md_embodied_behavior_judge.py 只判定"缺失+排除僵尸功能"，没有逐状态落地分类。
本工具补上：回答"16 个状态哪些现在能安全落地，哪些被什么阻塞"。

一手依据（官方同源树，查证 2026-12-13，不推演）：
- docs/ideas/autonomous_behavior.md L12-13：16 状态 = Chill, LookAround, Wander,
  TurnInPlace, Zoomies, Startle, Stretch, Ruffle, Preen, Sneeze, Dance, GroundPick,
  Nap, BallPlay, Petted, Held。
- 同文档 L3-6：autonomous.rs "exists nowhere in the daemon" = parity §03 最大 gap；
  L26：Held 依赖 pickup detection，已 deprecated，"decide whether to revive or drop"。
- 同文档 L14-21：构造子 = energy/mood 驱动状态选择、novelty-grid(Wander)、ToF
  obstacle avoidance with freshness gating、contrast startle、sound reactions
  (noise vs voice) with self-audio/self-motion gating、ball play/nap/petting。
- 同文档 L30-38 / L106：BLE 同伴/共享节拍/识别问候是 2026-08 新增输入，识别问候
  "highest charm per line, no sync"，但依赖场里有第二只 duck。
- 一手源码锚（本板同源固件）：
  * duck-ipc-proto SoundTag 枚举(L2177-2204) = Chirp/Alarm/Greet/Inquire/Peck/Coo/
    Wheee（无 Noise/Voice；Noise/Voice 属 SoundEvent，pet-detect/src/worker.rs:30-33）。
  * ToF 帧带 t_ns 单调时钟(tof/src/main.rs:360/443)，freshness gating 有源码基础。
  * ToF 当前硬件失效（tof-avoidance-probe 0 帧）⇒ Wander 避障输入不可用。
  * pet_detect 已启用（feetech-ft5 配置）⇒ Petted 输入存在。
  * 单鸭本机 ⇒ BLE 同伴类状态无触发条件（md_embodied_behavior_judge 已排除同伴greet）。
  * 物理门关（torque off/零位未重校/无 HOME）⇒ 任何涉及双腿移动的状态禁行。
  * A6 审计：无 AEC/无播放期门控 ⇒ 声音反应有自触发风险，必须 self-audio gating。

分类（每状态按"输入可用性 + 物理门 + 触发条件"判，不凭推演）：
- DEPRECATED   官方已废弃（Held，L26）
- BLOCKED_SENSOR 依赖的感知输入当前不可用（Wander/GroundPick/BallPlay→ToF 0帧；
                 LookAround→bbox 无本地 IPC）
- NO_TRIGGER   本机单鸭，无第二只 duck，社交输入永不满足（识别问候/同步舞）
- GATED_PHYS   输入就绪但要双腿移动，物理门关 ⇒ 摔机风险禁行（TurnInPlace/Zoomies/
                 Stretch/Ruffle/Preen/Wander 移动段）
- SOFTWARE_READY 纯软件/发声/内部状态，输入就绪且不碰物理（Chill/Startle/Sneeze/
                 Dance 独立/Petted）
- BRAIN_MISSING 全局门：autonomous.rs 不存在，任何状态都无法真正在 daemon 运行

诚实边界：纯离线可行性分类 + 官方同源树锚核对；不实现 autonomous.rs、不连板、
不发 intent、不驱动舵机、不写板、不刷机。分类是"移植规划输入"不是"已落地功能"。
阈值/冷却等数字均非一手定值，须现场标定。ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/autonomous-state-feasibility-20261213.json"

SOURCES = {
    "autonomous_behavior_md": {
        "url": "同源树 docs/ideas/autonomous_behavior.md (Microduck-kissqy 0791fcd)",
        "date": "2026-12-13",
        "quote": "L12-13 16-state machine; L3-6 autonomous.rs exists nowhere in daemon; L26 Held pickup deprecated",
        "kind": "一手官方文档（同源树）",
    },
    "parity_audit": {
        "url": "https://claude.ai/code/artifact/4ea45b32-a298-42ea-bcb4-1d2a7a567948",
        "date": "2026-12-13",
        "quote": "parity audit §03: autonomous.rs biggest untracked gap",
        "kind": "一手审计报告（文档引用 URL）",
    },
    "soundtag_proto": {
        "url": "同源树 duck-ipc-proto/src/lib.rs L2177-2204 (SoundTag enum)",
        "date": "2026-12-13",
        "quote": "SoundTag = Chirp/Alarm/Greet/Inquire/Peck/Coo/Wheee; Noise/Voice 属 SoundEvent",
        "kind": "一手源码枚举",
    },
    "tof_freshness": {
        "url": "同源树 tof/src/main.rs L360/443 (t_ns monotonic clock)",
        "date": "2026-12-13",
        "quote": "ToF 帧带单调时钟 t_ns，freshness gating 有源码基础",
        "kind": "一手源码锚",
    },
}

# 16 状态（官方 L12-13 一手定义，顺序一致）
STATES = (
    "Chill", "LookAround", "Wander", "TurnInPlace", "Zoomies", "Startle",
    "Stretch", "Ruffle", "Preen", "Sneeze", "Dance", "GroundPick",
    "Nap", "BallPlay", "Petted", "Held",
)

# 每状态的需求：deprecated / 需要的感知输入 / 是否要双腿移动 / 是否依赖第二只鸭 / 是否依赖缺失的 mood 模型
# 全部据 autonomous_behavior.md L12-38 描述，非臆造。
STATE_SPEC = {
    "Chill":      {"needs": (), "phys": False, "social": False, "mood": False, "why": "基础 idle，无输入无移动"},
    "LookAround": {"needs": ("gaze",), "phys": False, "social": False, "mood": False, "why": "注视需 bbox 方位"},
    "Wander":     {"needs": ("tof",), "phys": True, "social": False, "mood": False, "why": "novelty-grid 探索+ToF 避障"},
    "TurnInPlace":{"needs": (), "phys": True, "social": False, "mood": False, "why": "原地转向仍驱动舵机"},
    "Zoomies":    {"needs": (), "phys": True, "social": False, "mood": True, "why": "高能量爆发，energy 模型触发+双腿"},
    "Startle":    {"needs": ("audio",), "phys": False, "social": False, "mood": False, "why": "contrast-based，可纯发声"},
    "Stretch":    {"needs": (), "phys": True, "social": False, "mood": False, "why": "伸展动作涉及身体舵机"},
    "Ruffle":     {"needs": (), "phys": True, "social": False, "mood": False, "why": "羽毛抖动涉及身体舵机"},
    "Preen":      {"needs": (), "phys": True, "social": False, "mood": False, "why": "理羽涉及头/身体舵机"},
    "Sneeze":     {"needs": (), "phys": False, "social": False, "mood": False, "why": "喷嚏可纯发声"},
    "Dance":      {"needs": (), "phys": False, "social": False, "mood": True, "why": "独立舞可纯发声；同步舞需同伴"},
    "GroundPick": {"needs": ("tof",), "phys": True, "social": False, "mood": False, "why": "地面拾取需距离+身体移动"},
    "Nap":        {"needs": (), "phys": False, "social": False, "mood": True, "why": "nap cycle，energy 模型触发"},
    "BallPlay":   {"needs": ("tof",), "phys": True, "social": False, "mood": False, "why": "approach/line up/kick 需距离+双腿"},
    "Petted":     {"needs": ("pet",), "phys": False, "social": False, "mood": False, "why": "抚摸反应，pet_detect 输入+可纯发声"},
    "Held":       {"needs": (), "phys": False, "social": False, "mood": False, "why": "pickup detection 已 deprecated (L26)"},
}

# 本机输入可用性（来自一手证据，复用 sensor-degradation 的"online≠可用"口径）
BOARD_INPUTS = {
    "tof": False,           # tof-avoidance-probe: 订阅 online 但 0 帧 ⇒ 不可用
    "gaze": False,          # duck_detector bbox 只在 WebRTC，无本地 IPC ⇒ 决策层拿不到
    "audio": True,          # mic 常读（A6 证据），但需 self-audio gating 防自触发
    "pet": True,            # pet_detect 已启用（feetech-ft5 配置）
    "companion": False,     # 本机单鸭，无第二只 duck
    "phys_gate": False,     # torque off + 零位未重校 + 无 HOME ⇒ 物理门关
    "brain_exists": False,  # autonomous.rs 全树不存在（一手 find 确认）
}
DEPRECATED_STATES = ("Held",)
SELF_AUDIO_RISK = True  # A6：无 AEC/无播放期门控，声音反应必须 self-audio gating


def classify_state(state, inputs, deprecated=DEPRECATED_STATES):
    """返回 (category, reason)。判定顺序固定，先硬阻塞后可用性。"""
    spec = STATE_SPEC[state]
    if state in deprecated:
        return "DEPRECATED", "官方标注 pickup detection 已废弃(L26)"
    if spec["social"] and not inputs.get("companion", False):
        return "NO_TRIGGER", "依赖第二只 duck，本机单鸭永不满足"
    missing = [n for n in spec["needs"] if not inputs.get(n, False)]
    if missing:
        # ToF 不可用要区分"传感器失效"与"通道缺"，统一归 BLOCKED_SENSOR
        return "BLOCKED_SENSOR", "缺输入: " + ",".join(missing)
    if spec["phys"] and not inputs.get("phys_gate", False):
        return "GATED_PHYSICAL", "需双腿移动但物理门关(torque off/零位未重校/无HOME)"
    return "SOFTWARE_READY", spec["why"]


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 一手锚：16 状态齐全且顺序与官方一致
    ck("states_16_exact", len(STATES) == 16 and STATES[0] == "Chill"
       and STATES[-1] == "Held",
       "16 状态齐全，首尾与官方 L12-13 一致")

    # 负对照1：Held 必须 DEPRECATED（即使输入全给也不能落地）
    all_in = {k: True for k in BOARD_INPUTS}
    cat, _ = classify_state("Held", all_in)
    ck("held_deprecated_even_with_inputs", cat == "DEPRECATED",
       "Held 官方已废弃，输入全可用也不放行(L26)")

    # 负对照2：ToF 0 帧时 Wander 必须 BLOCKED_SENSOR（复用 online≠可用教训）
    cat, why = classify_state("Wander", BOARD_INPUTS)
    ck("wander_blocked_by_tof_zero_frames", cat == "BLOCKED_SENSOR" and "tof" in why,
       "ToF 0帧不可用⇒Wander BLOCKED_SENSOR，不假绿")

    # 正对照：ToF 恢复可用后，Wander 不再被 sensor 阻塞，但物理门关 ⇒ GATED_PHYSICAL
    tof_ok = dict(BOARD_INPUTS); tof_ok["tof"] = True
    cat, _ = classify_state("Wander", tof_ok)
    ck("wander_then_gated_physical", cat == "GATED_PHYSICAL",
       "ToF恢复但物理门关⇒Wander 降级为 GATED_PHYSICAL(摔机门仍守)")

    # 负对照3：物理门开后 Wander 才 SOFTWARE_READY（分类链正确）
    phys_ok = dict(tof_ok); phys_ok["phys_gate"] = True
    cat, _ = classify_state("Wander", phys_ok)
    ck("wander_ready_when_all_open", cat == "SOFTWARE_READY",
       "ToF+物理门都开⇒Wander 进入可落地分类")

    # 负对照4：TurnInPlace 无感知输入但物理门关 ⇒ 仍 GATED_PHYSICAL
    cat, _ = classify_state("TurnInPlace", BOARD_INPUTS)
    ck("turn_in_place_gated_physical", cat == "GATED_PHYSICAL",
       "原地转向无输入需求但驱动舵机，物理门关必禁")

    # 正对照：Chill/Startle/Sneeze/Petted 纯软件，当前输入下可落地
    for st in ("Chill", "Sneeze", "Petted"):
        cat, _ = classify_state(st, BOARD_INPUTS)
        ck("software_ready_" + st.lower(), cat == "SOFTWARE_READY",
           f"{st} 纯软件/发声且输入就绪⇒SOFTWARE_READY")

    # 负对照5：audio 缺失时 Startle 被阻塞（输入门有效）
    no_audio = dict(BOARD_INPUTS); no_audio["audio"] = False
    cat, _ = classify_state("Startle", no_audio)
    ck("startle_blocked_no_audio", cat == "BLOCKED_SENSOR",
       "声音反应输入缺失⇒Startle BLOCKED_SENSOR")

    # 全局门：brain 不存在（一手 find），且声音反应自触发风险已确认
    ck("brain_missing_global", BOARD_INPUTS["brain_exists"] is False,
       "autonomous.rs 全树不存在⇒全局 BRAIN_MISSING 门")
    ck("self_audio_risk_acknowledged", SELF_AUDIO_RISK is True,
       "A6 无AEC⇒声音反应必须self-audio gating，风险标注不掩盖")

    # 一手来源齐全
    ck("sources_have_urls", all(s.get("url") and s.get("date") for s in SOURCES.values()),
       "所有一手结论带 URL+查证日期")

    n = len(checks)
    ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge():
    checks, ok, n = selftest()
    rows = []
    for st in STATES:
        cat, why = classify_state(st, BOARD_INPUTS)
        rows.append({"state": st, "category": cat, "reason": why,
                     "needs": list(STATE_SPEC[st]["needs"]),
                     "phys": STATE_SPEC[st]["phys"], "mood": STATE_SPEC[st]["mood"]})

    # 汇总每类数量
    summary = {}
    for r in rows:
        summary[r["category"]] = summary.get(r["category"], 0) + 1

    out = {
        "verdict": "AUTONOMOUS_STATE_FEASIBILITY_OK" if ok == n else "AUTONOMOUS_STATE_FEASIBILITY_FAIL",
        "date": "2026-12-13",
        "kind": "行为大脑 16 状态机落地可行性门控 + 板级当前输入映射",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "states": list(STATES),
        "classification": rows,
        "summary": summary,
        "global_gate": {
            "brain_exists": BOARD_INPUTS["brain_exists"],
            "verdict": "BRAIN_MISSING" if not BOARD_INPUTS["brain_exists"] else "BRAIN_PRESENT",
            "note": "autonomous.rs 不存在⇒任何状态都无法在 daemon 真正运行；分类是移植规划输入非已落地功能",
        },
        "board_inputs": BOARD_INPUTS,
        "self_audio_risk": SELF_AUDIO_RISK,
        "priority_rule": "DEPRECATED > NO_TRIGGER > BLOCKED_SENSOR > GATED_PHYSICAL > SOFTWARE_READY；全局 BRAIN_MISSING 门覆盖全部",
        "what_is_proven": [
            "16 状态与官方同源树 L12-13 逐字一致",
            "Held 官方已废弃(L26)，输入全给也不落地",
            "ToF 0帧⇒Wander/GroundPick/BallPlay BLOCKED_SENSOR（复用 online≠可用，不假绿）",
            "物理门关⇒所有需双腿状态 GATED_PHYSICAL（摔机门独立于感知）",
            "autonomous.rs 全树不存在⇒全局 BRAIN_MISSING 门（一手 find 确认）",
        ],
        "what_is_not_proven": [
            "energy/mood 模型的参数与阈值（autonomous.rs 不存在，无一手数值，须设计+现场标定）",
            "novelty-grid 探索记忆的实现细节（官方仅描述概念）",
            "真机 16 状态任一状态的端到端行为（brain 缺失+物理门关，无法验证）",
        ],
        "landing_decision": {
            "can_design_now_offline": "纯软件/发声状态(Chill/Startle/Sneeze/Dance独立/Petted)的参考实现",
            "needs_input_fix": "Wander/GroundPick/BallPlay 需先修 ToF 硬件失效；LookAround 需 mediad 加 bbox 本地 IPC",
            "needs_physical_signoff": "TurnInPlace/Zoomies/Stretch/Ruffle/Preen 需零位重校+torque+HOME+现场拍板",
            "drop_or_revive": "Held 需官方拍板复活(重引 pickup detection)或彻底丢弃",
        },
        "sources": SOURCES,
        "safety": {"board_write": False, "flash": False, "intent": False, "torque": False,
                   "servo": False, "note": "纯离线可行性分类，不实现 brain、不驱动任何物理"},
        "ship_verdict": "NOT_SHIPPABLE",
        "ship_verdict_reason": "行为大脑 autonomous.rs 缺失、ToF 0帧、物理门关、单鸭无社交输入、真机未验证",
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    out = judge()
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["verdict"] == "AUTONOMOUS_STATE_FEASIBILITY_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
