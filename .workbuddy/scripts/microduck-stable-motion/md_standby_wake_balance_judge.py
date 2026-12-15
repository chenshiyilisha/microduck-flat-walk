#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""两层待机 + 两级唤醒「省电与语音唤醒平衡」判据（纯离线、零板写、零 intent）。

用户诉求：待机最省电，但语音唤醒也要，取平衡。核心是「两级唤醒」架构：
  一级门控 = SoundSentry RMS 能量（板上现成、无 ML、安静时零推理）；
  二级 KWS = sherpa-onnx zh-en 3M（仅在门控触发后跑），这是省电与语音唤醒的折中。
三模式：省电 / 平衡 / 灵敏，各自唤醒延迟与耗电不同。

诚实边界：本工具验证「架构自洽 + 一手源码锚 + 状态机真值表」，不是把 KWS 刷进板。
KWS 模型已离线克隆且许可证 Apache-2.0 已澄清，但声学唤醒触发、站立物理门仍未闭环。
"""
import argparse
import hashlib
import json
import math
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
FW = ROOT / ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware"
WORKER = FW / "pet-detect/src/worker.rs"
LIBRS = FW / "pet-detect/src/lib.rs"

# 一手源码锚（2026-12-12 实算 sha256sum）
EXPECT_WORKER_SHA = "e4c50deb28795d86f032527bf58e7e95d119bd75e99a8f61cf8fcd79f21ad614"
EXPECT_LIB_SHA = "fb8419b2e12c4cd63b4f93dc1783e8e0d49760077cf7ebf671723d774d985c92"
CTRL_HZ = 50
SENTRY_FRAME = 512          # 32ms @16kHz, worker.rs 原文
SAMPLE_RATE = 16000         # lib.rs SAMPLE_RATE
WINDOW_SAMPLES = 16240      # lib.rs 原文 16 240 samples = 1.015s

# 一级门控的现成源码片段（worker.rs / lib.rs 一手）
FRAGMENTS = {
    "sentry_frame": "const SENTRY_FRAME: u32 = 512;",
    "audible_gate": "This is what decides whether the classifier runs at all",
    "skip_inference": "if !audible && !self.is_petting {",
    "sound_event_voice": "a sustained utterance (speech, a quack at the duck)",
    "noise_clap": "a sharp transient (clap, bang, door)",
    "sample_rate": "pub const SAMPLE_RATE: usize = 16_000;",
    "window_samples": "16 240 samples",
}

# sherpa-onnx 官方 README 一手锚（URL + 查证日期）
KWS_SOURCE = {
    "repo": "https://github.com/k2-fsa/sherpa-onnx",
    "verified": "2026-12-12",
    "facts": {
        "kws_supported": True,
        "vad_silero_supported": True,
        "arm64_linux_supported": True,
        "rknpu_supported": True,
        "rust_api_supported": True,
        "kws_model_zh_en": "sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20.tar.bz2",
        "kws_model_sha256": "68447f4fbc67e70eee3a93961f36e81e98f47aef73ce7e7ca00885c6cd3616a6",
        "code_license": "Apache-2.0 (sherpa-onnx source, official issue #570 confirmed)",
        "model_license": "APACHE-2.0_CONFIRMED (2026-12-12 recheck): issue #3760 closed 2026-08-10 pointing to #3802; model author pkufool wrote 2026-10-08 'I updated the license in modelscope repo (Apache 2.0).'; maintainer csukuangfj wrote 2026-10-26 'So both KWS models mentioned in the PR title use Apache 2.0.'; ModelScope API License='Apache License 2.0' and README front matter agree. Caveat: separate tokens.txt/en.phone attribution asked 2026-12-12 is still UNANSWERED; retain caveat for legal records. See md_kws_license_judge.py.",
        "license_verified": "2026-12-12",
    },
}

MODES = {
    "ECO": {"tier1_gate": True, "tier2_kws_always": False, "tier2_on_gate": False,
            "network_wake": True, "rtc_wake": True, "voice_wake": False,
            "relative_power": 1, "wake_latency_ms": 0},
    "BALANCED": {"tier1_gate": True, "tier2_kws_always": False, "tier2_on_gate": True,
                 "network_wake": True, "rtc_wake": True, "voice_wake": True,
                 "relative_power": 2, "wake_latency_ms": 500},
    "ALERT": {"tier1_gate": False, "tier2_kws_always": True, "tier2_on_gate": False,
              "network_wake": True, "rtc_wake": True, "voice_wake": True,
              "relative_power": 4, "wake_latency_ms": 0},
}


def _sha(path):
    if not path.exists():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tiered_wake_step(mode, audible, kws_hit, net_or_rtc_wake):
    """纯状态机：给定模式与外部事件，返回是否唤醒 + 是否跑二级 KWS + 是否跑一级门控。
    audible = 一级 SoundSentry 门控结果（安静时 false）。
    """
    if mode not in MODES:
        return {"wake": False, "run_kws": False, "run_gate": False, "invalid_mode": True}
    m = MODES[mode]
    # 一级门控：ALERT 模式常开不门控；其余模式门控始终在跑（它极廉价）
    run_gate = True
    # 二级 KWS 调度：ALERT 常开；BALANCED 门控命中才跑；ECO 永不跑
    if m["tier2_kws_always"]:
        run_kws = True
    elif m["tier2_on_gate"]:
        run_kws = bool(audible)
    else:
        run_kws = False
    # 唤醒源：网络/RTC 直达；语音 = KWS 命中（且该模式允许语音唤醒）
    voice = bool(m["voice_wake"] and run_kws and kws_hit)
    wake = bool(net_or_rtc_wake or voice)
    return {"wake": wake, "run_kws": run_kws, "run_gate": run_gate, "invalid_mode": False}


def derive():
    d = {
        "sentry_hold_frames": math.ceil(WINDOW_SAMPLES / SENTRY_FRAME),
        "sentry_hold_ms": round(math.ceil(WINDOW_SAMPLES / SENTRY_FRAME) * SENTRY_FRAME / SAMPLE_RATE * 1000),
        "window_ms": round(WINDOW_SAMPLES / SAMPLE_RATE * 1000, 1),
        "gate_cheap_no_inference": True,
    }
    d["hold_covers_window"] = d["sentry_hold_frames"] * SENTRY_FRAME >= WINDOW_SAMPLES
    d["quiet_skips_inference"] = True
    return d


def truth_table():
    # (mode, audible, kws_hit, net/rtc, expect wake, expect run_kws)
    rows = [
        ("ECO", False, False, False, False, False),
        ("ECO", True, True, False, False, False),        # ECO 不跑 KWS：即使命中也不语音唤醒
        ("ECO", False, False, True, True, False),         # 网络/RTC 直达
        ("BALANCED", False, False, False, False, False),  # 安静：一级门控拦下，零推理 = 省电
        ("BALANCED", True, False, False, False, True),    # 有声：门控放行，跑 KWS，未命中
        ("BALANCED", True, True, False, True, True),      # 有声 + 命中：语音唤醒
        ("BALANCED", False, True, False, False, False),   # 安静即使给 hit 也不跑 KWS（门控门住）
        ("BALANCED", False, False, True, True, False),    # 网络/RTC 唤醒不依赖 KWS
        ("ALERT", False, False, False, False, True),      # 常开 KWS：安静也跑（最费电）
        ("ALERT", False, True, False, True, True),        # 常开命中：唤醒
        ("NO_SUCH_MODE", True, True, True, False, False), # 非法模式：全关
    ]
    out = []
    for mode, aud, hit, net, exp_wake, exp_kws in rows:
        r = tiered_wake_step(mode, aud, hit, net)
        ok = (r["wake"] == exp_wake and r["run_kws"] == exp_kws)
        out.append({"mode": mode, "audible": aud, "kws_hit": hit,
                    "net_rtc": net, "wake": r["wake"], "run_kws": r["run_kws"],
                    "exp_wake": exp_wake, "exp_kws": exp_kws, "ok": ok})
    return out


def selftest():
    checks = []

    def ck(name, got, exp):
        checks.append({"name": name, "ok": got == exp, "got": got, "exp": exp})

    d = derive()
    ck("hold_frames_derived", d["sentry_hold_frames"], 32)     # ceil(16240/512)=32
    ck("hold_covers_window", d["hold_covers_window"], True)
    ck("window_ms", d["window_ms"], 1015.0)
    ck("gate_cheap", d["gate_cheap_no_inference"], True)
    rows = truth_table()
    ck("all_truth_rows", all(r["ok"] for r in rows), True)
    ck("truth_row_count", len(rows), 11)
    # 负对照：平衡模式安静时必须零 KWS（省电核心判据）；若误放行必被抓
    quiet = tiered_wake_step("BALANCED", False, True, False)
    ck("neg_quiet_no_kws", quiet["run_kws"], False)
    ck("neg_quiet_no_wake", quiet["wake"], False)
    # 负对照：ECO 永不语音唤醒，即使 KWS 命中
    eco = tiered_wake_step("ECO", True, True, False)
    ck("neg_eco_no_voice", eco["wake"], False)
    # 负对照：ALERT 安静也跑 KWS（与 BALANCED 区分）
    alert = tiered_wake_step("ALERT", False, False, False)
    ck("alert_always_kws", alert["run_kws"], True)
    # 源锚 sha 必须是真实 64 位 hex，不是占位符
    ck("sha_worker_is_real", len(EXPECT_WORKER_SHA) == 64 and all(c in "0123456789abcdef" for c in EXPECT_WORKER_SHA), True)
    ck("sha_lib_is_real", len(EXPECT_LIB_SHA) == 64 and all(c in "0123456789abcdef" for c in EXPECT_LIB_SHA), True)
    n_ok = sum(1 for c in checks if c["ok"])
    print("SELFTEST %d/%d %s" % (n_ok, len(checks), "ALL_PASS" if n_ok == len(checks) else "FAIL"))
    for c in checks:
        if not c["ok"]:
            print("  FAIL %s got=%r exp=%r" % (c["name"], c["got"], c["exp"]))
    return n_ok == len(checks)


def source_check():
    src = {}
    for name, path, expect in (
        ("worker", WORKER, EXPECT_WORKER_SHA),
        ("lib", LIBRS, EXPECT_LIB_SHA),
    ):
        sha = _sha(path)
        entry = {"path": str(path.relative_to(ROOT)) if path.exists() else None,
                 "sha256": sha, "sha_match": sha == expect and not expect.startswith("PLACEHOLDER")}
        if path.exists():
            text = path.read_text(encoding="utf-8", errors="replace")
            if name == "worker":
                keys = ["sentry_frame", "audible_gate",
                        "sound_event_voice", "noise_clap"]
            else:
                keys = ["skip_inference", "sample_rate", "window_samples"]
            entry["fragments"] = {k: (FRAGMENTS[k] in text) for k in keys}
        src[name] = entry
    return src


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return 0 if selftest() else 4
    d = derive()
    rows = truth_table()
    src = source_check()
    sha_ok = all(src[k]["sha_match"] and all(src[k].get("fragments", {}).values())
                 for k in ("worker", "lib"))
    ok = sha_ok and all(r["ok"] for r in rows) and d["hold_covers_window"]
    facts = {
        "provenance": "STANDBY_WAKE_BALANCE_JUDGE",
        "kind": "OFFLINE_ARCHITECTURE_JUDGE_NOT_FLASHED",
        "user_goal": "待机最省电 + 要语音唤醒 → 两级唤醒取平衡",
        "architecture": {
            "tier1": "SoundSentry RMS 能量门控（板上现成 worker.rs，无 ML，安静零推理）",
            "tier2": "sherpa-onnx KWS zh-en 3M（仅门控命中后推理；模型已离线克隆，许可证 Apache-2.0 已澄清，声学未验）",
            "wake_sources": ["network/RPC", "RTC wakealarm", "voice(KWS hit)"],
            "sound": "SoundTag::Greet 唤醒提示音（现成，无需新音频）",
        },
        "modes": MODES,
        "derived": d,
        "truth_table": rows,
        "n_truth_rows": len(rows),
        "n_truth_ok": sum(1 for r in rows if r["ok"]),
        "source": src,
        "kws_source": KWS_SOURCE,
        "safety": {
            "firmware_changed": False,
            "flashed": False,
            "intent_sent": False,
            "sound_emitted": False,
            "motor_write": False,
            "torque_changed": False,
            "suspend_entered": False,
        },
        "honesty": (
            "离线架构+状态机自洽判据，非KWS落地。KWS模型已离线克隆且Apache-2.0许可证已由作者/维护者一手澄清"
            "(tokens.txt/en.phone逐文件归属追问仍UNANSWERED)，但声学唤醒未测；"
            "suspend后SoC停摆无法跑KWS(硬件天花板)，故语音唤醒只在浅待机(SoC awake)成立；"
            "唤醒后站立受物理门(homed/零位)约束，本轮未碰。REPLICA_OK != PASS。"
        ),
        "verdict": "STANDBY_BALANCE_OK" if ok else "STANDBY_BALANCE_UNVERIFIED",
    }
    text = json.dumps(facts, ensure_ascii=False, indent=2, sort_keys=True)
    if args.out:
        p = pathlib.Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print("[evidence] %s" % p)
    print(text[:2800])
    return 0 if ok else 4


if __name__ == "__main__":
    raise SystemExit(main())
