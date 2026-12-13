#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""具身行为层判决（纯离线、零写板、零 intent、零 torque）。

承接 2026-12-13 的具身智能深挖：RK3566 板的感知层已全部就绪（NPU 鸭子检测、
pet_detect 抚摸、ToF、IMU、电池、mic 常读），但官方 autonomous_behavior.md 明确
`autonomous.rs` 16 状态机在 daemon 里完全不存在 = parity audit 最大 gap。所有感知
输入就绪却没有"大脑"消费成行为。本工具把两个最小可用的具身行为判决做成可自检的
纯逻辑，并钉死门控陷阱，作为安全刷机的前置设计门槛：

行为 A —— 环境声反应（sound reaction, noise vs voice）
  数据源：robotd/src/main.rs:2800 `pet.try_recv_sound()` -> SoundEvent{Noise,Voice}
  现状：只 tracing::debug! 打印，无消费者（官方留出的 brain step 输入）。
  门控（举一反三规范：软件提示与物理门分离、ECO/BALANCED 真值表、不替用户拍板）：
    - self_audio_cooldown：发声后 N 秒内不响应（mic 拾音到自身扬声器，A6 审计确认无 AEC，
      自触发循环是真实风险）——这是本工具最重要的负对照。
      一手门控现状（2026-12-13 逐字核对 worker.rs:140-189）：事件检测已自带 floor×6 阈值、
      ≥1s cooldown_frames=31、petting_hold 抑制抓头噪音，但**没有播放期 mic mute 接口**
      （pet-detect 仅 petting mute；robotd 播放时不通知 worker），故 self-audio 门控必须由
      行为层补。N=8s 是工程保守初值，非一手定值，需现场人耳/录音标定（不编造）。
    - busy/fallen 门控：脚本动作中或跌倒时不回应。
    - 静音 ECO 模式：enabled=false 时完全静默（opt-in，默认保守）。
    - 事件节流：最小间隔，避免连续噪声导致连叫。
  行为映射：Noise->Inquire, Voice->Chirp（复用现有 SoundTag，零新资源）。

行为 B —— NPU 检测→注视/发声 + SORT 跟踪可行性
  数据源：mediad detect.rs sightings（现只推 WebRTC peer，无本地 consumer）。
  一手锚：npu-bringup.md 说检测器终点应是"发布 state 由 behavior 消费"；
  autonomous_behavior.md:70 "duck detector — wanted, waiting on mediad"。
  SORT 事实（microduck-tracking 一手）：已有检测上加跟踪仅 +~4% 帧预算，~15Hz 带跟踪。
  行为映射：seen 上升沿且在冷静态 -> Chirp(发现同伴)；bearing -> robot.look（注视，
  仅头部，标注为需现场物理验证，本判据不声称已驱动）。

排除项（一手查证后不作为落地，避免僵尸功能）：
  - 同伴识别 greet（autonomous_behavior.md:45 "highest charm per line" 官方钦定第一步）：
    btd 已广播/监听 ChoraleBeacon，robotd 经 intents.take_chorale_heard() 收到，但只被
    chorale 状态机消费（默认关）。该行为依赖场里有第二只 duck——本机单鸭，永远触发不了，
    且用户明确"多机合唱不用做"。故不实现（无消费者/无场景 = 僵尸功能）。
  - "环境声回应"虽可做，但自身扬声器回声无 mic mute（A6 无 AEC）→自触发循环风险真实，
    听感/误触发无法远程闭环，故只做设计判据、不刷入自动行为。

诚实边界：
  - 本工具是设计判据 + 门控自检，不证明行为已刷入板上、不证明听感、不证明真鸭子检出。
  - 现场无真鸭子（seen=0 空场正常），物理正对照无法远程闭环。
  - ship_verdict=NOT_SHIPPABLE 不变；零板写、零 intent、零 torque。
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]

# 一手常量（2026-12-13 本地源码逐字核对）
SOUND_EVENTS = ("Noise", "Voice")          # pet-detect/src/worker.rs:30-33
SOUND_TAG_FOR = {"Noise": "Inquire", "Voice": "Chirp"}  # duck-ipc-proto SoundTag:2183/2187
AUTONOMOUS_MISSING = True                  # autonomous_behavior.md:3-6 daemon 中无 autonomous.rs
RK3566_TOPS = 0.8                          # 官方 0.8~1 TOPS INT8
VLA_MIN_TOPS = 20.0                        # SmolVLA 0.45B 门槛（WAIC2026 / domain_search 2026-12-13）
SORT_FRAME_OVERHEAD_PCT = 4.0              # microduck-tracking: tracking effectively free once detection exists


def sound_reaction_step(now: int, enabled: bool, last_emit: int, cooldown: int,
                        last_event_kind_at: dict, min_event_gap: int,
                        kind: str, busy: bool, fallen: bool) -> tuple[int, dict, str]:
    """环境声反应状态机（纯函数）。返回 (new_last_emit, new_last_event_kind_at, action)。

    action ∈ {"Inquire","Chirp","NONE_DISABLED","NONE_SELF_AUDIO","NONE_BUSY","NONE_THROTTLED"}
    门控顺序刻意固定：disabled > self-audio cooldown > busy/fallen > event throttle > emit。
    self-audio cooldown 用 last_emit（发声时刻）而非 last 听到时刻，确保"自己叫完 N 秒内
    听到任何声音（含自己的回声）都不回应"，堵死自触发循环。
    """
    last = last_event_kind_at
    if not enabled:
        return last_emit, last, "NONE_DISABLED"
    if last_emit != 0 and (now - last_emit) < cooldown:
        return last_emit, last, "NONE_SELF_AUDIO"
    if busy or fallen:
        return last_emit, last, "NONE_BUSY"
    prev = last.get(kind, -10**9)
    if (now - prev) < min_event_gap:
        return last_emit, last, "NONE_THROTTLED"
    new_last = dict(last)
    new_last[kind] = now
    return now, new_last, SOUND_TAG_FOR[kind]


def detection_reaction_step(seen_prev: int, seen_now: int, calm: bool,
                            enabled: bool) -> str:
    """NPU 检测冷静态上升沿 -> 发现同伴发声。纯函数。"""
    if not enabled or not calm:
        return "NONE"
    if seen_now > seen_prev:
        return "Chirp"
    return "NONE"


def vla_feasible(tops: float) -> bool:
    """RK3566 能否跑端侧 VLA：算力门槛判决。改坏必红。"""
    return tops >= VLA_MIN_TOPS


def tracking_frame_budget(detector_ms: float, sort_overhead_pct: float) -> dict:
    """已有检测上加 SORT 的帧预算估算（一手：+~4% 帧预算，~15Hz 带跟踪）。"""
    total_ms = detector_ms * (1.0 + sort_overhead_pct / 100.0)
    return {"detector_ms": detector_ms, "overhead_pct": sort_overhead_pct,
            "total_ms": round(total_ms, 2), "approx_hz": round(1000.0 / total_ms, 1)}


def judge(evidence: dict) -> dict:
    checks = []

    def ck(name, got, want, detail=""):
        checks.append({"name": name, "ok": got == want, "got": got, "want": want, "detail": detail})

    # 一手锚核对
    ck("sound_events_are_noise_voice", tuple(SOUND_EVENTS), ("Noise", "Voice"))
    ck("autonomous_brain_missing", AUTONOMOUS_MISSING, True,
       "autonomous.rs 不在 daemon = 真正 gap")
    ck("vla_infeasible_on_board", vla_feasible(RK3566_TOPS), False,
       f"{RK3566_TOPS} TOPS < {VLA_MIN_TOPS} TOPS 门槛")

    # 门控真值表（基线：enabled, 冷静, 距上次发声 10s, cooldown=8s）
    e = {}
    _, _, a = sound_reaction_step(100, True, 90, 8, e, 3, "Noise", False, False)
    ck("noise_above_threshold_emits", a, "Inquire")
    _, _, a = sound_reaction_step(101, True, 90, 8, {}, 3, "Voice", False, False)
    ck("voice_above_threshold_emits", a, "Chirp")
    _, _, a = sound_reaction_step(100, False, 90, 8, e, 3, "Noise", False, False)
    ck("disabled_is_silent", a, "NONE_DISABLED", "ECO 默认保守")
    # 自触发门控：刚发声 2s 后听到声音（即使是大声 Voice）必须不回应
    _, _, a = sound_reaction_step(92, True, 90, 8, e, 3, "Voice", False, False)
    ck("self_audio_gated", a, "NONE_SELF_AUDIO", "mic 拾音到自身扬声器=A6 无 AEC 真实风险")
    # busy/fallen 门控
    _, _, a = sound_reaction_step(100, True, 90, 8, e, 3, "Noise", True, False)
    ck("busy_gated", a, "NONE_BUSY")
    _, _, a = sound_reaction_step(100, True, 90, 8, e, 3, "Noise", False, True)
    ck("fallen_gated", a, "NONE_BUSY")
    # 事件节流：同类 1s 内第二次必须被节流
    _, e2, a1 = sound_reaction_step(100, True, 0, 8, {}, 3, "Noise", False, False)
    _, _, a2 = sound_reaction_step(102, True, 0, 8, e2, 3, "Noise", False, False)
    ck("event_throttled", a2, "NONE_THROTTLED", f"first={a1}, second={a2}")

    # 检测行为映射
    ck("detection_rise_emits", detection_reaction_step(0, 1, True, True), "Chirp")
    ck("detection_no_rise_silent", detection_reaction_step(1, 1, True, True), "NONE")
    ck("detection_busy_silent", detection_reaction_step(0, 1, False, True), "NONE")

    # SORT 帧预算：60ms 检测 + 4% 开销 -> ~16Hz 带跟踪
    tb = tracking_frame_budget(60.0, SORT_FRAME_OVERHEAD_PCT)
    ck("tracking_nearly_free", tb["overhead_pct"] <= 5.0, True, f"total={tb['total_ms']}ms ~{tb['approx_hz']}Hz")
    ck("tracking_hz_reasonable", 10 <= tb["approx_hz"] <= 25, True)

    # 证据 exists 检查（若提供了真机证据）
    if evidence:
        ck("evidence_has_duckdetector", bool(evidence.get("duck_detector_enabled")), True)
        ck("evidence_no_fake_claim", "duck_detected" not in json.dumps(evidence), True)

    n_ok = sum(1 for c in checks if c["ok"])
    n_fail = len(checks) - n_ok
    verdict = "EMBODIED_BEHAVIOR_DESIGN_OK" if n_fail == 0 else "EMBODIED_BEHAVIOR_DESIGN_FAIL"
    return {
        "verdict": verdict, "checks": checks, "n_ok": n_ok, "n_fail": n_fail,
        "n_checks": len(checks), "tracking_budget": tracking_frame_budget(60.0, SORT_FRAME_OVERHEAD_PCT),
        "honesty": "设计判据+门控自检，不证明行为已刷入/听感/真鸭子检出；"
                   "自触发门控针对 A6 无 AEC 真实风险；零板写零intent零torque；ship_verdict=NOT_SHIPPABLE。",
        "sources": {
            "autonomous_behavior.md": "L3-6 autonomous.rs 不在 daemon=最大gap; L70-88 duck detector wanted/waiting; L18-20 sound reactions noise vs voice",
            "main.rs": "L2798-2802 ambient sound 无消费者, try_recv_sound() debug-only",
            "worker.rs": "L30-33 SoundEvent{Noise,Voice}; L140-189 事件门控floor×6/cooldown31帧/petting_hold; L418 petting mute; 无播放期mic mute接口",
            "A6-aec-selfwake": "aec-selfwake-20261212.json AEC_SELFWAKE_OK: mic常读/无AEC/无播放期门控 → 自身扬声器回声触发sound event是真实未缓解风险",
            "duck-ipc-proto": "L2177-2191 SoundTag; robot.sound method L677",
            "npu-bringup.md": "检测器终点=发布 state 由 behavior 消费; 2Hz 热限制",
            "microduck-tracking": "tracking adds ~4% frame budget; ~15Hz tracked detection",
        },
    }


def selftest() -> int:
    base = judge({})
    results = [("baseline_ok", base["verdict"] == "EMBODIED_BEHAVIOR_DESIGN_OK", base["verdict"])]
    # 负对照：证明"去掉 self-audio cooldown 就会自触发循环"（门控存在的意义）
    # 有 cooldown=8 -> 被堵；cooldown=0（门控改坏）-> 才 emit。二者必须相反。
    _, _, gated = sound_reaction_step(92, True, 90, 8, {}, 3, "Voice", False, False)
    _, _, ungated = sound_reaction_step(92, True, 90, 0, {}, 3, "Voice", False, False)
    results.append(("neg_self_audio_would_loop",
                    gated == "NONE_SELF_AUDIO" and ungated == "Chirp",
                    "有cooldown堵住/无cooldown会自触发 → 门控有效"))
    # 纯函数负对照：克隆 judge 逻辑改坏常量
    orig_map = dict(SOUND_TAG_FOR)
    try:
        SOUND_TAG_FOR["Noise"] = "Wheee"  # type: ignore
        bad = judge({})
        results.append(("neg_bad_mapping_red", bad["n_fail"] > 0, ""))
    finally:
        SOUND_TAG_FOR.clear(); SOUND_TAG_FOR.update(orig_map)
    results.append(("vla_gate_positive_control", vla_feasible(67.0), True))
    results.append(("tracking_budget_math", tracking_frame_budget(60.0, 4.0)["approx_hz"] == 16.0, ""))
    ok = sum(1 for _, passed, _ in results if passed)
    for name, passed, detail in results:
        print(f"[{'OK' if passed else 'NO'}] {name} {detail}")
    print(f"SELFTEST {ok}/{len(results)} {'ALL_PASS' if ok == len(results) else 'FAIL'}")
    return 0 if ok == len(results) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description="具身行为层判决（纯离线）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=pathlib.Path)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    result = judge({})
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"VERDICT {result['verdict']}  checks {result['n_ok']}/{result['n_checks']}")
    return 0 if result["verdict"] == "EMBODIED_BEHAVIOR_DESIGN_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
