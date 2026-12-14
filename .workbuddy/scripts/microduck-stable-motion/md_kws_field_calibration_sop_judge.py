#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：KWS 真人现场标定 SOP 自洽性（2026-12-14，纯离线零板写）。

背景：三轮离线翻案（自定义词表/threshold/score）全在本地 x64 + 合成 TTS 上，
真人命中/声压/真人阈值仍 UNVERIFIED。板离线期间把现场动作固化为 SOP，
本判据核 SOP 文档是否忠实锚定一手边界（不临场推演）+ 三步顺序 + 诚实边界。

判据维度：
  A. 三轮翻案证据 verdict PASS + 边界真值逐项核对（threshold 0.60/0.70/0.80/0.85，
     score 4.5/5.0/4.0/4.5，neg 全零误报，默认 0.25/1.0）
  B. SOP 文档锚定：引用三轮证据文件名、worker 默认值、能量探针判据 VOICE_DETECTED/
     NO_VOICE_ENERGY、SSH banner 真握手前置、口令 stdin 纪律、24h 误唤醒口径
  C. 三步顺序：能量探针 → 真人正对照/标定 → 物理三项拍板，且步1 verdict→下一步映射正确
  D. 诚实边界：合成TTS≠真人/工程初值非一手定值/本地x64≠板/UNVERIFIED清单/物理门独立拍板

自检 --selftest：真证据 PASS；篡改任一（证据边界/SOP锚文本/顺序/诚实边界）必红。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = WS / ".workbuddy/evidence"
SCRIPTS = WS / ".workbuddy/scripts"
VERDICT_PASS = "KWS_FIELD_CALIBRATION_SOP_OK"
VERDICT_FAIL = "KWS_FIELD_CALIBRATION_SOP_FAIL"

SOP = WS / "docs/active/microduck-KWS真人现场标定SOP-板恢复后执行-2026-12-14.md"
PROBE = SCRIPTS / "microduck-rpc-capability/md_mic_energy_probe_board.py"
WORKER = EV / "kws-streamlogic-verify-20261213/src/main.rs"
E_CUSTOM = EV / "kws-custom-kw-local-20261214.json"
E_TH = EV / "kws-threshold-sweep-20261214.json"
E_SC = EV / "kws-score-sweep-20261214.json"

# SOP 必须锚定的文本片段（每条都是一手真值，缺一即 SOP 不完整）
SOP_ANCHORS = [
    "VOICE_DETECTED", "NO_VOICE_ENERGY",          # 探针判据
    "md_mic_energy_probe_board.py",                # 步1命令
    "md_board_runner.py",                          # 连板 runner
    "SSH banner 真握手",                           # 板恢复前置
    "口令只从", "stdin",                           # 口令纪律
    "小鸭小鸭", "小智同学",                         # 唤醒词
    "threshold", "score",                          # 标定旋钮
    "0.60", "0.70", "0.80", "0.85",                # threshold 边界
    "4.5", "5.0", "4.0", "4.5",                    # score 边界
    "0.25", "16000", "100ms",                      # worker 默认
    "24h", "误唤醒",                               # 验收口径
    "合成 TTS ≠ 真人", "工程初值", "非一手定值",      # 诚实边界
    "NOT_SHIPPABLE",                               # ship verdict
]
# 三步顺序在 SOP 中的位置（须严格递增）
STEP_ORDER = ["麦克风能量探针", "真人正对照", "物理三项"]


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def evaluate(base: Path | None = None):
    """纯判据函数；base 可注入临时目录做负对照。返回 (verdict, checks)。"""
    root = base or WS
    def P(rel_from_ws: Path) -> Path:
        # base 注入时，把 WS 下的相对路径映射到临时目录同构位置
        if base is None:
            return rel_from_ws
        rel = rel_from_ws.relative_to(WS)
        return base / rel

    checks = []
    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:200]})

    sop_p, probe_p, worker_p = P(SOP), P(PROBE), P(WORKER)
    ec_p, eth_p, esc_p = P(E_CUSTOM), P(E_TH), P(E_SC)

    # A) 三轮证据 verdict + 边界真值
    for p, expect_v in ((ec_p, "CUSTOM_KW_LOCAL_POSITIVE_PASS"),
                        (eth_p, "KWS_THRESHOLD_SWEEP_OK"),
                        (esc_p, "KWS_SCORE_SWEEP_OK")):
        d = load(p) if p.is_file() else {}
        ck("evidence_" + p.stem[:18] + "_verdict", d.get("verdict") == expect_v, d.get("verdict"))

    eth = load(eth_p) if eth_p.is_file() else {}
    b = eth.get("boundary", {})
    ck("th_xiaoya_boundary", b.get("xiaoya", {}).get("last_hit") == "0.60" and b.get("xiaoya", {}).get("first_none") == "0.70", b.get("xiaoya"))
    ck("th_xiaozhi_boundary", b.get("xiaozhi", {}).get("last_hit") == "0.80" and b.get("xiaozhi", {}).get("first_none") == "0.85", b.get("xiaozhi"))
    ck("th_neg_zero", b.get("neg", {}).get("hit_count") == 0, b.get("neg"))
    ck("th_determinism", eth.get("determinism", {}).get("inconsistent") == 0 and eth.get("determinism", {}).get("groups") == 27, eth.get("determinism"))

    esc = load(esc_p) if esc_p.is_file() else {}
    sb = esc.get("results", {}).get("boundary", {})
    ck("sc_xiaoya_boundary", sb.get("xiaoya", {}).get("last_hit") == "4.5" and sb.get("xiaoya", {}).get("first_none") == "5.0", sb.get("xiaoya"))
    ck("sc_xiaozhi_boundary", sb.get("xiaozhi", {}).get("last_hit") == "4.0" and sb.get("xiaozhi", {}).get("first_none") == "4.5", sb.get("xiaozhi"))
    # score 证据 neg 用 hit_scores 空数组表示零命中（非 hit_count 字段）
    sc_neg = sb.get("neg", {})
    ck("sc_neg_zero", sc_neg.get("hit_count", 0) == 0 and len(sc_neg.get("hit_scores", [])) == 0, sc_neg)
    ck("sc_falsealarm_rescue_zero", esc.get("results", {}).get("false_alarm_groups") == 0 and esc.get("results", {}).get("rescue_groups") == 0, esc.get("results"))

    # worker 一手默认值
    wtxt = worker_p.read_text(encoding="utf-8", errors="ignore") if worker_p.is_file() else ""
    ck("worker_sample_rate", "const SAMPLE_RATE: i32 = 16000" in wtxt, "16000")
    ck("worker_defaults", "let mut score = 1.0f32" in wtxt and "let mut threshold = 0.25f32" in wtxt, "score/threshold default")
    ck("worker_chunk_100ms", "chunk_ms = 100" in wtxt, "100ms")

    # 探针判据真实
    ptxt = probe_p.read_text(encoding="utf-8", errors="ignore") if probe_p.is_file() else ""
    ck("probe_verdicts_real", "VOICE_DETECTED" in ptxt and "NO_VOICE_ENERGY" in ptxt, "probe verdict constants")
    ck("probe_rms_gate", "voice_rms_max" in ptxt and "b * 2" in ptxt, "RMS gate from source")

    # B) SOP 锚定文本
    stxt = sop_p.read_text(encoding="utf-8", errors="ignore") if sop_p.is_file() else ""
    for i, anch in enumerate(SOP_ANCHORS):
        ck("sop_anchor_%02d" % i, anch in stxt, anch)
    # 三轮证据文件名被 SOP 引用
    for nm in ("kws-custom-kw-local-20261214.json", "kws-threshold-sweep-20261214.json", "kws-score-sweep-20261214.json"):
        ck("sop_ref_" + nm[:20], nm in stxt, nm)

    # C) 三步顺序严格递增
    pos = [stxt.find(s) for s in STEP_ORDER]
    ck("sop_all_steps_present", all(p >= 0 for p in pos), pos)
    ck("sop_step_order", all(pos[i] < pos[i+1] for i in range(len(pos)-1)) if all(p >= 0 for p in pos) else False, pos)
    # 步1 verdict → 下一步映射：VOICE_DETECTED 才进第2步，NO_VOICE_ENERGY 停
    ck("sop_gate_mapping", "进第 2 步" in stxt and "停" in stxt, "verdict→next mapping")

    # D) 诚实边界
    ck("sop_honesty_unverified", "UNVERIFIED" in stxt and "未验证" in stxt or "UNVERIFIED" in stxt, "UNVERIFIED present")
    ck("sop_honesty_local_vs_board", "本地 x64" in stxt and "aarch64" in stxt, "local!=board")
    ck("sop_physical_separate_approval", "独立拍板" in stxt and "摔机风险" in stxt, "physical gate separate")

    ok = all(c["status"] == "PASS" for c in checks)
    return (VERDICT_PASS if ok else VERDICT_FAIL), checks, sha(sop_p) if sop_p.is_file() else "MISSING"


def _selftest():
    results = []
    v, checks, _ = evaluate()
    results.append(("real passes", v == VERDICT_PASS and all(c["status"] == "PASS" for c in checks)))

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        # 复制全部依赖到同构临时目录
        for src in (SOP, PROBE, WORKER, E_CUSTOM, E_TH, E_SC):
            dst = base / src.relative_to(WS)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

        def run_mutated(mut):
            for src in (SOP, PROBE, WORKER, E_CUSTOM, E_TH, E_SC):
                dst = base / src.relative_to(WS)
                shutil.copy2(src, dst)
            mut(base)
            vv, _, _ = evaluate(base)
            return vv

        # 负对照1：篡改 threshold 边界
        def mut_th(b):
            p = b / E_TH.relative_to(WS); d = json.loads(p.read_text(encoding="utf-8"))
            d["boundary"]["xiaoya"]["last_hit"] = "0.99"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        results.append(("threshold boundary tamper red", run_mutated(mut_th) == VERDICT_FAIL))

        # 负对照2：篡改 score neg 零误报
        def mut_sc(b):
            p = b / E_SC.relative_to(WS); d = json.loads(p.read_text(encoding="utf-8"))
            d["results"]["boundary"]["neg"]["hit_scores"] = ["1.0", "3.0", "5.0"]
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        results.append(("score neg tamper red", run_mutated(mut_sc) == VERDICT_FAIL))

        # 负对照3：SOP 删掉诚实边界锚
        def mut_honesty(b):
            p = b / SOP.relative_to(WS); t = p.read_text(encoding="utf-8")
            p.write_text(t.replace("合成 TTS ≠ 真人", "合成 TTS 等同真人"), encoding="utf-8")
        results.append(("honesty anchor tamper red", run_mutated(mut_honesty) == VERDICT_FAIL))

        # 负对照4：SOP 三步顺序打乱——交换步1与步3的标题关键词，使 STEP_ORDER 位置逆序
        def mut_order(b):
            p = b / SOP.relative_to(WS); t = p.read_text(encoding="utf-8")
            t = t.replace("### 第 1 步：麦克风能量探针", "### 第 1 步：物理三项")
            t = t.replace("### 第 3 步：物理三项（需现场独立拍板", "### 第 3 步：麦克风能量探针（需现场独立拍板")
            p.write_text(t, encoding="utf-8")
        results.append(("step order tamper red", run_mutated(mut_order) == VERDICT_FAIL))

        # 负对照5：worker 默认值篡改
        def mut_worker(b):
            p = b / WORKER.relative_to(WS); t = p.read_text(encoding="utf-8")
            p.write_text(t.replace("let mut threshold = 0.25f32", "let mut threshold = 0.90f32"), encoding="utf-8")
        results.append(("worker default tamper red", run_mutated(mut_worker) == VERDICT_FAIL))

        # 负对照6：探针判据常量篡改
        def mut_probe(b):
            p = b / PROBE.relative_to(WS); t = p.read_text(encoding="utf-8")
            p.write_text(t.replace("VOICE_DETECTED", "SOUND_MAYBE"), encoding="utf-8")
        results.append(("probe verdict tamper red", run_mutated(mut_probe) == VERDICT_FAIL))

    total = len(results); good = sum(1 for _, ok in results if ok)
    neg_all_red = all(ok for _, ok in results[1:])
    print("SELFTEST %d/%d %s" % (good, total, "ALL_NEGATIVE_CONTROLS_RED" if neg_all_red and good == total else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("OK " if ok else "BAD", name))
    return 0 if good == total and neg_all_red else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    v, checks, sop_sha = evaluate()
    passed = sum(1 for c in checks if c["status"] == "PASS")
    out = {"verdict": v, "tool": "kws-field-calibration-sop",
           "passed": passed, "total": len(checks), "all_pass": passed == len(checks),
           "sop_sha256": sop_sha, "checks": checks,
           "honesty": "合成TTS≠真人；阈值/score边界为工程初值非真人一手定值；本地x64≠板上aarch64；真人命中/声压/误唤醒24h/功耗UNVERIFIED；第3步物理门独立拍板；ship_verdict=NOT_SHIPPABLE"}
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT=%s PASS=%d/%d" % (v, passed, len(checks)))
    return 0 if passed == len(checks) else 2


if __name__ == "__main__":
    raise SystemExit(main())
