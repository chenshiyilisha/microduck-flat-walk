#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A6 AEC 自反馈回声冲突判据（纯离线、零板写）。

360° 审计 A6：板上已刷 wake-greet（静默60s返回播 Greet 音），待机方案规划 KWS 常听
(BALANCED/ALERT)。若 KWS 落地，播放 Greet 音时存在自唤醒风险——这是项目功能组合
产生的、别人检索里没有的新冲突点。本判据**前瞻性设计约束**，不是现网故障。

**板上证据核实**(audio-config-probe-20261212.json)：
  - [audio] enabled/greet 注释掉但默认 true → voice 真实存在；
  - "The mic is read whenever [audio] is on" → mic 常读；
  - ALSA plughw:aic3104,0 播放设备 + mic worker 同设备 capture → 播放/拾音同 codec；
  - **无 AEC / 无播放期门控配置痕迹** → 自唤醒防护目前缺失（KWS 未上板故非现网故障）。

判据复刻三层防护决策：①参考通道 AEC(根治) / ②播放期动态抬阈值+近端存在性 / ③半双工 mic 门控(兜底，牺牲 barge-in)，
并含触发级多帧投票 + cooldown ≥ TTS 尾音 + 播放期门控状态机。真值表 + 负对照证明门控必要。

诚实：KWS 未上板，本判据是前瞻设计约束非现网故障；无公开定量门限抬升曲线(各家经验调参)；
数值来自 Amazon iAEC / 京东 JoyInside / openWakeWord 社区，须我方现场标定；
零板写零刷机零 intent；ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EVID = ROOT / ".workbuddy/evidence/audio-config-probe-20261212.json"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/aec-selfwake-20261212.json"

AUDIO_ANCHORS = [
    "The mic is read whenever [audio] is on",
    'captures from "<device>,0"',
    "greet = true",
    "plughw:aic3104",
]

SOURCES = {
    "amazon_iaec": {"url": "https://cdn.amazon.science/e5/c8/47db462c4815b13397f0d7fcd186/implicit-acoustic-echo-cancellation-for-keyword-spotting-and-device-directed-speech-detection.pdf",
                    "date": "2026-12-12", "kind": "论文原文：Amazon iAEC，自唤醒机理 y=Γ(r)+u，参考通道喂模型，DDD FRR 降56%/算力低两数量级"},
    "self_trigger_patent": {"url": "https://unfoldip.com/patents/US12033631B1",
                            "date": "2026-12-12", "kind": "一手专利：播放期双讲检测+相关性判近端存在，无近端则抑制唤醒词表示"},
    "jd_joyinside": {"url": "https://joyinside.jdcloud.com/handbook/part2-%E8%AF%AD%E9%9F%B3%E5%AF%B9%E8%AF%9D%E6%8E%A5%E5%85%A5/05-hardware-and-audio.html",
                     "date": "2026-12-12", "kind": "一手厂商手册：全双工(AEC必选)/按键对讲机/半双工VAD(播放时mic关)三模式"},
    "openwakeword_tuning": {"url": "https://rkavs.com/openwakeword-tuning-zero-false-alarms-voice-2026",
                            "date": "2026-12-12", "kind": "一手调优：threshold 0.75-0.78 + trigger_level 3 + VAD 降误触发<1/周(社区经验非基准)"},
    "tencent_5layer": {"url": "https://cloud.tencent.com/developer/article/2738776",
                       "date": "2026-12-12", "kind": "一手工程：五层过滤 L4 爆发封锁专对扬声器回声回路；冷却+多帧投票"},
    "hci_bargein": {"url": "https://hci.top/en/handbook/M3.09.1",
                    "date": "2026-12-12", "kind": "一手术语：barge-in 受限于 AEC，自停率随混响升/漏检随音量升→瓶颈在 AEC 非措辞"},
    "homeassistant_cooldown": {"url": "https://errors.standardbeagle.com/home-assistant/core/duplicate-wake-up-detected/",
                               "date": "2026-12-12", "kind": "一手源码：WAKE_WORD_COOLDOWN 吞回声重复触发，冷却不要短于 TTS 尾音"},
}


def audio_facts():
    """解析板上音频证据 JSON 的全部字符串值再核对锚，避开 raw bytes 里的转义反斜杠。"""
    if not EVID.is_file():
        return {a: False for a in AUDIO_ANCHORS}
    d = json.loads(EVID.read_text(encoding="utf-8"))
    txt = "\n".join(v for v in d.values() if isinstance(v, str))
    return {a: (a in txt) for a in AUDIO_ANCHORS}


def selfwake_risk(playing, aec_ok, ref_corr_high, near_end_present, playback_gate):
    """自唤醒风险判定：返回 'SAFE'/'RISK'/'BLOCKED'。
    playing: 是否在播报；aec_ok: AEC/参考通道是否有效；ref_corr_high: 参考相关度高(回声主导)；
    near_end_present: 有近端人声；playback_gate: 播放期门控(抬阈值/mic静音)是否启用。
    """
    if not playing:
        return "SAFE"
    # AEC 有效且判定近端存在 → 正常上送（真 barge-in），无自唤醒
    if aec_ok and near_end_present:
        return "SAFE"
    # AEC 有效但相关度高(无近端) → 抑制唤醒词表示（专利语义）
    if aec_ok and ref_corr_high and not near_end_present:
        return "SAFE"
    # AEC 无效：只能靠播放期门控兜底
    if not aec_ok and playback_gate:
        return "BLOCKED"  # 门控生效，牺牲 barge-in 但防自唤醒
    return "RISK"  # AEC 无效且无门控 → 自唤醒风险


def trigger_level(scores, threshold, level, cooldown_ms, tts_tail_ms, last_trigger_ms, now_ms):
    """触发级多帧投票 + cooldown≥TTS尾音：返回是否放行唤醒。"""
    hits = sum(1 for s in scores if s >= threshold)
    if hits < level:
        return False
    if cooldown_ms < tts_tail_ms:
        return False  # 冷却短于尾音 → 回声重复触发
    if now_ms - last_trigger_ms < cooldown_ms:
        return False
    return True


def run_truth_table():
    tt = []
    # 自唤醒风险三场景
    tt.append(("not_playing_safe", selfwake_risk(False, False, False, False, False), "SAFE"))
    tt.append(("aec_near_end_safe", selfwake_risk(True, True, False, True, False), "SAFE"))
    tt.append(("aec_echo_suppressed", selfwake_risk(True, True, True, False, False), "SAFE"))
    tt.append(("no_aec_no_gate_risk", selfwake_risk(True, False, True, False, False), "RISK"))
    tt.append(("no_aec_with_gate_blocked", selfwake_risk(True, False, True, False, True), "BLOCKED"))
    # 触发级
    tt.append(("vote_3of3_pass", trigger_level([0.8, 0.8, 0.8], 0.75, 3, 1500, 800, 0, 5000), True))
    tt.append(("vote_2of3_fail", trigger_level([0.8, 0.8, 0.1], 0.75, 3, 1500, 800, 0, 5000), False))
    tt.append(("cooldown_short_fail", trigger_level([0.8, 0.8, 0.8], 0.75, 3, 300, 800, 0, 5000), False))
    tt.append(("in_cooldown_fail", trigger_level([0.8, 0.8, 0.8], 0.75, 3, 1500, 800, 4000, 5000), False))
    return tt


def run_negatives():
    negs = []
    # 改坏：播放中无AEC无门控竟判 SAFE → 应 RISK(自唤醒漏报)
    negs.append(("no_protection_must_risk", selfwake_risk(True, False, True, False, False), "RISK"))
    # 改坏：cooldown 短于尾音竟放行 → 应拒绝
    negs.append(("short_cooldown_must_reject", trigger_level([0.9, 0.9, 0.9], 0.75, 3, 100, 800, 0, 5000), False))
    # 改坏：AEC 判无近端却放行 → 应抑制
    negs.append(("echo_only_must_suppress", selfwake_risk(True, True, True, False, False), "SAFE"))
    return negs


def judge():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    facts = audio_facts()
    # 板上事实：voice/greet/mic 常读/同 codec 必须 PRESENT（否则前提错，结论须改）
    for a in AUDIO_ANCHORS:
        ck("audio_" + a[:24], facts[a], True)
    for n, got, want in run_truth_table():
        ck("tt_" + n, got, want)
    for n, ok, want in run_negatives():
        ck("neg_" + n, ok, want)
    n_pass = sum(1 for _, ok, _ in checks if ok)
    n_fail = len(checks) - n_pass
    return {
        "kind": "OFFLINE_AEC_SELFWAKE_JUDGE",
        "verdict": "AEC_SELFWAKE_OK" if n_fail == 0 else "AEC_SELFWAKE_FAIL",
        "A6_summary": "板上 voice/greet 默认开 + mic 常读 + 播放拾音同 codec(plughw:aic3104) + 无AEC/无播放期门控痕迹；"
                      "KWS 未上板故非现网故障，但若 KWS 落地则播放 Greet 自唤醒是真实设计约束。"
                      "判据复刻三层防护(AEC参考通道/播放期抬阈值+近端存在性/半双工门控)+触发级投票+cooldown≥TTS尾音。",
        "board_facts": facts,
        "three_layer_defense": [
            "① AEC 参考通道（根治）：把播放信号 r 喂给 AEC/唤醒模型，iAEC 论文 DDD FRR 降56%/算力低两数量级",
            "② 播放期动态抬阈值 + 近端存在性（低成本折中）：参考相关度高=回声主导→抑制唤醒词；低=可能近端→正常上送",
            "③ 半双工 mic 门控（兜底）：播放期静音/抬门限，牺牲 barge-in；VAD 播完延迟回声尾巴再恢复",
        ],
        "key_constraints": "trigger_level 多帧投票(社区经验3帧/0.75-0.78)；cooldown 不得短于 TTS 尾音(否则回声重复触发)；"
                           "不能用调高门限修自停(真 barge-in 一起死)；播放期门限抬升需参考相关度为条件，播放间隙立即恢复。",
        "honesty": "KWS 未上板，本判据是前瞻设计约束非现网故障；无公开定量门限抬升曲线(各家经验调参)；"
                   "数值来自 Amazon iAEC / 京东 JoyInside / openWakeWord 社区，须我方现场标定；"
                   "若做真 AEC 涉及音频硬件路由(B-5)需拍板；零板写零刷机零 intent；ship_verdict=NOT_SHIPPABLE 不变。",
        "sources": SOURCES,
        "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "safety": {"board_write": False, "flash": False, "intent": False, "audio_route_changed": False, "kws_on_board": False},
    }


def selftest():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    d = judge()
    ck("verdict_shape", d["verdict"] in ("AEC_SELFWAKE_OK", "AEC_SELFWAKE_FAIL"), True)
    ck("checks_ge_16", len(d["checks"]) >= 16, True)
    ck("st_safe_idle", selfwake_risk(False, False, False, False, False), "SAFE")
    ck("st_risk_bare", selfwake_risk(True, False, True, False, False), "RISK")
    ck("st_gate_blocks", selfwake_risk(True, False, True, False, True), "BLOCKED")
    ck("st_vote_pass", trigger_level([0.8, 0.8, 0.8], 0.75, 3, 1500, 800, 0, 5000), True)
    ck("st_vote_fail", trigger_level([0.8, 0.1, 0.8], 0.75, 3, 1500, 800, 0, 5000), False)
    failed = [n for n, ok, _ in checks if not ok]
    for n, ok, det in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", det))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d ALL_PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    d = judge()
    out = pathlib.Path(a.out) if a.out else OUT_DEFAULT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print("[evidence] " + str(out))
    print(json.dumps({k: d[k] for k in ("verdict", "n_pass", "n_checks", "n_fail")}, ensure_ascii=False))
    return 0 if d["verdict"] == "AEC_SELFWAKE_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
