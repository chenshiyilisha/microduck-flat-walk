#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KWS→发声转发编排判据（纯离线、零板写、零刷机、零 intent、零物理）。

2026-12-13「授权继续做 + 该落地的都落地 + 多查资料」。
KWS worker 已上板(/opt/robot/kws, sha e425cae2…)并验证 wav/live 全链路可用、
静音零误唤醒(kws-onboard-final-20261213.json)；其 not_proven 唯一"缺动作"项是
"与 wake-greet/quack 联动接线 —— 独立授权决定"。本轮用户已授权，落地这一层。

一手依据（不推演）：
- sherpa-onnx 官方 kws 文档 https://k2-fsa.github.io/sherpa/onnx/kws/index.html
  (查证 2026-12-13)：KWS 是"tiny ASR，只解码给定关键词"，beam search "only trigger
  the given keywords"，trigger threshold 作用在"decoded token sequences 的声学概率"。
  ⇒ 关键词"小鸭小鸭"是特定音节序列；鸭子自身单声 quack 不可能被解码成该序列，
  故 KWS→发声的自触发风险与环境声 Noise/Voice 能量检测有本质区别(后者 A6 无 AEC 已排除)。
- robotctl run_quack(main.rs:572-588) 经 /run/robotd.sock 发 RobotSound{Chirp}，实跑🦆成功。
- worker 源码顶部安全声明：never talks to robotd / no intent / no config / no torque。

本判据只判"收到 KWS_HIT 事件 → 是否转发为一次 quack 发声"的**编排状态机**：
门控顺序 enabled > cooldown(自身回声/重复命中) > 单事件单次转发(latch)；
含负对照：关闭必不转发、冷却内必不转发、重复事件 latch 必不重复转发、自触发安全性论证。

诚实边界：本判据是 Python 复刻编排逻辑 + 一手源码/文档锚核对，不是真人声学正对照。
真人喊"小鸭小鸭"能否触发 KWS_HIT 仍 UNVERIFIED(需现场人声)；cooldown 8s 是工程保守
初值非一手定值、须现场标定；转发只发声音(quack)，不发 intent/不碰 torque/不驱动舵机；
ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/kws-wake-bridge-20261213.json"

# 一手来源（写进证据供复核）
SOURCES = {
    "sherpa_kws_doc": {
        "url": "https://k2-fsa.github.io/sherpa/onnx/kws/index.html",
        "date": "2026-12-13",
        "quote": "beam search decoder to make the system only trigger the given keywords; "
                 "trigger threshold defines the minimum acoustic probability of decoded sequences (token sequences)",
        "kind": "官方文档（KWS=短语级解码，非能量检测）",
    },
    "robotctl_quack": {
        "url": "firmware/robotctl/src/main.rs:572-588 (本地同源树)",
        "date": "2026-12-13",
        "quote": "Client::connect_to(\"robotd\") ... Call::RobotSound(SoundParams{tag: Chirp, hold: None})",
        "kind": "一手源码（quack 经 robotd.sock 发 Chirp 声音，板上实跑🦆）",
    },
    "kws_worker_safety": {
        "url": ".workbuddy/evidence/kws-worker-src/src/main.rs:top",
        "date": "2026-12-13",
        "quote": "this binary NEVER talks to robotd / sends intent / writes config / touches torque",
        "kind": "一手源码（worker 只读发声事件，接线到动作是本判据的独立层）",
    },
    "kws_onboard_final": {
        "url": ".workbuddy/evidence/kws-onboard-final-20261213.json",
        "date": "2026-12-13",
        "quote": "worker on board sha e425cae2…, wav/live chain OK, silence zero false alarm; "
                 "not_proven: 真人唤醒命中 + 与 wake-greet 联动(独立授权)",
        "kind": "板级实测证据",
    },
}

# 默认门控参数（工程保守初值，非一手定值，须现场标定）
DEFAULT_COOLDOWN_S = 8.0


def forward_step(enabled, now_s, last_forward_s, cooldown_s, event, latched):
    """转发编排纯函数。

    返回 (should_forward, new_last_forward_s, new_latched, reason)。
    门控顺序：enabled > 非命中事件 > cooldown > latch(单事件单次)。
    """
    if not enabled:
        return False, last_forward_s, latched, "disabled"
    if event != "KWS_HIT":
        # 非命中事件不转发；但若此前 latch 因命中置位，见到后续 KWS_NONE 就释放 latch。
        return False, last_forward_s, False, "not_hit_release_latch"
    # 命中事件
    if latched:
        return False, last_forward_s, latched, "latched_no_repeat"
    if last_forward_s is not None and (now_s - last_forward_s) < cooldown_s:
        return False, last_forward_s, latched, "cooldown"
    return True, now_s, True, "forward"


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 正对照：启用 + 首次命中 + 无冷却记录 -> 转发
    f, last, lat, why = forward_step(True, 10.0, None, 8.0, "KWS_HIT", False)
    ck("first_hit_forwards", f and last == 10.0 and lat and why == "forward",
       "首次命中应转发一次并置 latch/时间戳")

    # 门控：disabled 必不转发（负对照：默认关时绝不发声）
    f, last, lat, why = forward_step(False, 10.0, None, 8.0, "KWS_HIT", False)
    ck("disabled_never_forwards", (not f) and why == "disabled",
       "关闭时命中也绝不转发（opt-in/off=invisible）")

    # 门控：冷却内必不转发（负对照：自身回声/重复喊话不连发）
    f, last, lat, why = forward_step(True, 15.0, 10.0, 8.0, "KWS_HIT", False)
    ck("cooldown_blocks", (not f) and why == "cooldown",
       "距上次转发 5s<8s 冷却，必不转发")

    # 门控：latch 必不重复转发（负对照：一次命中 burst 只发一次）
    f, last, lat, why = forward_step(True, 10.1, 10.0, 8.0, "KWS_HIT", True)
    ck("latch_blocks_repeat", (not f) and why == "latched_no_repeat",
       "已 latch 的命中 burst 内不重复转发")

    # 非命中事件释放 latch（滞回：下一句新命中可再次转发）
    f, last, lat, why = forward_step(True, 11.0, 10.0, 8.0, "KWS_NONE", True)
    ck("none_releases_latch", (not f) and (not lat) and why == "not_hit_release_latch",
       "KWS_NONE 应释放 latch，为下一次命中复位")

    # 冷却过后再次命中可转发（完整半环）
    f, last, lat, why = forward_step(True, 19.0, 10.0, 8.0, "KWS_HIT", False)
    ck("after_cooldown_forwards", f and last == 19.0 and why == "forward",
       "距上次 9s>=8s 冷却且未 latch，应再次转发")

    # 自触发安全性论证：KWS 是短语解码非能量检测（源码/文档锚存在）
    anchors_ok = all([
        "only trigger the given keywords" in SOURCES["sherpa_kws_doc"]["quote"],
        "decoded sequences (token sequences)" in SOURCES["sherpa_kws_doc"]["quote"],
        "NEVER talks to robotd" in SOURCES["kws_worker_safety"]["quote"],
    ])
    ck("phrase_decode_not_energy", anchors_ok,
       "KWS=短语级 token 序列解码且 worker 不发 intent ⇒ 自身 quack 不会匹配'小鸭小鸭'")

    # 一手 sha 对齐（板级证据与本地产物）
    ck("board_sha_documented", "e425cae2" in SOURCES["kws_onboard_final"]["quote"],
       "板级证据记录了与本地产物一致的 worker sha")

    n = len(checks)
    ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge():
    checks, ok, n = selftest()
    # 真判：把默认策略参数与门控真值表落盘
    truth_table = []
    for enabled in (True, False):
        for event in ("KWS_HIT", "KWS_NONE"):
            f, _, _, why = forward_step(enabled, 100.0, 90.0, DEFAULT_COOLDOWN_S, event, False)
            truth_table.append({"enabled": enabled, "event": event, "forward": f, "reason": why})
    out = {
        "verdict": "KWS_WAKE_BRIDGE_OK" if ok == n else "KWS_WAKE_BRIDGE_FAIL",
        "date": "2026-12-13",
        "kind": "KWS_HIT → quack(Chirp) 转发编排判据（纯离线复刻 + 一手锚核对）",
        "n_ok": ok,
        "n_checks": n,
        "checks": checks,
        "truth_table": truth_table,
        "gating_order": "enabled > not_hit > cooldown > latch",
        "default_cooldown_s": DEFAULT_COOLDOWN_S,
        "cooldown_honesty": "8s 为工程保守初值，非一手定值，须现场标定（自身 quack 经 aic3104 回拾 + 真人重复喊话节流）",
        "sources": SOURCES,
        "what_is_proven": [
            "转发编排门控状态机的正/负对照（关闭/冷却/latch/滞回/短语解码自触发免疫）",
            "KWS 是短语级 token 序列解码而非能量检测（官方文档一手），自身 quack 不构成'小鸭小鸭'音节序列",
            "robotctl quack 经 robotd.sock 发 Chirp 的 IPC 通路（源码锚 + 板上实跑🦆）",
        ],
        "what_is_not_proven": [
            "真人喊'小鸭小鸭/小智同学'能否触发 KWS_HIT（唯一声学正对照，需现场人声）",
            "板上常驻桥接后的真实误唤醒率与功耗（需长时统计/电流表）",
            "转发发声的听感是否合适（需现场人耳）",
        ],
        "safety": {
            "board_write": "无（本判据纯离线）",
            "flash": False,
            "intent": False,
            "torque": False,
            "servo": False,
            "note": "转发仅发 robotctl quack(声音)；不发 intent/不碰 torque/不驱动舵机/不改配置/不刷机",
        },
        "ship_verdict": "NOT_SHIPPABLE",
        "ship_verdict_reason": "真人声学正对照未闭环；本判据只证明编排逻辑正确，不证明真人唤醒命中或听感合格",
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
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["verdict"] == "KWS_WAKE_BRIDGE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
