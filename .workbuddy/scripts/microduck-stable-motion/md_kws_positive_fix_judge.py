#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KWS 真人正对照根因修复判定器（纯离线、零板写、零 intent）。

2026-12-13「有问题查资料」实证链：
- 我方 KWS worker 上板后一直"静音零误唤醒"，但真人正对照 UNVERIFIED；合成 TTS 零命中。
- 查 sherpa 官方 Rust example(keyword_spotter.rs) 一手发现两处差异：
  (1) accept_waveform 后须追加 0.5s 静音 tail_padding 再 input_finished；
  (2) get_result 须在 decode 循环内每步调用、命中后 reset（旧实现在循环外只调一次）。
- 修后本地 x64 用官方真人 wav 复现官方命中；受控替换板上 worker（旧 e425cae2 备份），
  板上 9 wav 命中 10 个官方期望关键词，静音仍零误报。

本判据离线校验三件独立事实（任一项篡改即红）：
  1) SOURCE ANCHOR：官方 example sha + 关键片段（tail padding / 循环内 get_result / reset）；
     我方新 worker 源码含同样修正；旧 worker 备份源码含 bug（对照）。
  2) EVIDENCE SELF-CONSISTENCY：板上正对照证据 verdict=PASS、wav 9/9 跑通、
     命中关键词集合覆盖官方期望词、无 UNEXPECTED、静音零误报。
  3) SAFETY/ROLLBACK：只换 worker 单文件、旧 sha 备份存在、不刷固件/不自启/不 intent/不物理门。

诚实边界：
  - 命中"官方真人录音"≠用户现场喊话命中、≠误唤醒率、≠功耗；这些仍 UNVERIFIED。
  - live 模式实测另发现 aic3104 capture 被常驻 plughw arecord 独占(Device busy)，
    常听链音频争用未解，本判据不碰它。
  - 本判据是离线证据自洽判定，不是重跑板上测试；真值在 evidence JSON。
  零物理动作，ship_verdict=NOT_SHIPPABLE 不变。

负对照：篡改官方 example 片段/新 worker 修正片段/证据命中数/关键词集合/安全标志/回滚字段 → 必红。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))

OFFICIAL_RS = os.path.join(ROOT, ".workbuddy/evidence/kws-positive-control-20261213/keyword_spotter_official.rs")
NEW_MAIN = os.path.join(ROOT, ".workbuddy/evidence/kws-worker-src/src/main.rs")
OLD_MAIN = os.path.join(ROOT, ".workbuddy/evidence/kws-worker-src/src/main.rs.pre-tailpad-20261213")
APPLY_EV = os.path.join(ROOT, ".workbuddy/evidence/kws-worker-fix-apply-20261213.json")
NOISE_EV = os.path.join(ROOT, ".workbuddy/evidence/kws-verify-after-fix-20261213.json")

EXPECT_OFFICIAL_RS_SHA = "8b5645a207223d061f2cd67cfb6abaf9ce7ff31abbaf8e37df02b034e4e61a23"
OLD_WORKER_SHA = "e425cae2dad3fd14299fc3c38c86f42562c0a8d12716f25546207db3285a0f1f"
NEW_WORKER_SHA = "1953245a7c8edd2a4a284dec6f4ba1c0a06663020cf80b35b73e6ef96b3edee1"

# 官方 example 一手片段（须存在于官方源码）
OFFICIAL_FRAGMENTS = [
    "let tail_padding = vec![0.0f32; (wave.sample_rate() / 2) as usize];",
    "stream.accept_waveform(wave.sample_rate(), &tail_padding);",
    "while kws.is_ready(&stream) {",
    "if let Some(result) = kws.get_result(&stream) {",
    "kws.reset(&stream);",
]
# 我方新 worker 修正片段
NEW_FRAGMENTS = [
    "let tail_padding = vec![0.0f32; (SAMPLE_RATE / 2) as usize];",
    "stream.accept_waveform(SAMPLE_RATE, &tail_padding);",
    "while spotter.is_ready(&stream) {",
    "if let Some(r) = spotter.get_result(&stream) {",
    "spotter.reset(&stream);",
]
# 官方期望命中关键词（官方文档 Test the model 输出，查证 2026-12-13）
OFFICIAL_EXPECT_KEYWORDS = {
    "文森特卡索", "法国", "蒋友伯", "女儿", "周望军", "落实",
    "朱丽楠", "见面会", "LIGHT_UP", "LOVELY_CHILD",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _check(checks, name, cond, detail=""):
    checks.append({"name": name, "ok": bool(cond), "detail": str(detail)[:200]})


def judge(official_rs, new_main, old_main, apply_ev, noise_ev,
          expect_official_sha=EXPECT_OFFICIAL_RS_SHA) -> dict:
    checks = []

    # 1) SOURCE ANCHOR
    off_sha = _sha(official_rs.encode("utf-8"))
    _check(checks, "official_example_sha", off_sha == expect_official_sha, off_sha)
    for i, frag in enumerate(OFFICIAL_FRAGMENTS):
        _check(checks, "official_frag_%d" % i, frag in official_rs, frag[:60])
    for i, frag in enumerate(NEW_FRAGMENTS):
        _check(checks, "new_worker_frag_%d" % i, frag in new_main, frag[:60])
    # 旧 worker 备份应保留 bug 形态（循环外 get_result、无 tail padding）
    _check(checks, "old_bug_no_tailpad", "tail_padding" not in old_main)
    _check(checks, "old_bug_get_result_outside_loop",
           old_main.index("while spotter.is_ready") < old_main.index("match spotter.get_result")
           if "match spotter.get_result" in old_main else False)

    # 2) EVIDENCE SELF-CONSISTENCY
    a = apply_ev
    r = a.get("positive_result", {})
    _check(checks, "apply_stage", a.get("stage") == "apply", a.get("stage"))
    _check(checks, "verdict_pass", r.get("verdict") == "OFFICIAL_POSITIVE_PASS", r.get("verdict"))
    _check(checks, "wavs_all_ok", r.get("wavs_ok") == r.get("total_wavs") == 9,
           "%s/%s" % (r.get("wavs_ok"), r.get("total_wavs")))
    total_hits = r.get("total_hits", 0)
    _check(checks, "total_hits_10", total_hits == 10, total_hits)
    hit_kw = set(r.get("unique_keywords", []))
    _check(checks, "keywords_match_official", hit_kw == OFFICIAL_EXPECT_KEYWORDS,
           "got=%s missing=%s extra=%s" % (
               sorted(hit_kw), sorted(OFFICIAL_EXPECT_KEYWORDS - hit_kw),
               sorted(hit_kw - OFFICIAL_EXPECT_KEYWORDS)))
    _check(checks, "no_failed_wav", all(w.get("rc") == 0 for w in r.get("wavs", [])))
    # 静音零误报（修复后 verify 证据 wav_mode KWS_NONE）
    wav_mode = noise_ev.get("wav_mode", {})
    _check(checks, "silence_still_no_hit",
           wav_mode.get("rc") == 0 and "KWS_NONE" in wav_mode.get("out", ""),
           wav_mode.get("out", "")[:80])

    # 3) SAFETY / ROLLBACK
    saf = r.get("safety", {})
    _check(checks, "no_flash", saf.get("flash") is False)
    _check(checks, "no_intent", saf.get("intent") is False)
    _check(checks, "no_torque", saf.get("torque") is False)
    _check(checks, "no_autostart", saf.get("autostart") is False)
    _check(checks, "backup_old_sha",
           OLD_WORKER_SHA in a.get("sha_after_backup", "") and a.get("backup_rc") == 0,
           a.get("sha_after_backup", "")[:60])
    _check(checks, "new_sha_on_board",
           NEW_WORKER_SHA in a.get("new_sha_on_board", ""),
           a.get("new_sha_on_board", "")[:60])

    n_ok = sum(1 for c in checks if c["ok"])
    verdict = "KWS_POSITIVE_FIX_OK" if n_ok == len(checks) else "KWS_POSITIVE_FIX_FAIL"
    return {
        "verdict": verdict,
        "n_ok": n_ok,
        "n_checks": len(checks),
        "checks": checks,
        "n_pass": n_ok,
        "proven": [
            "官方真人 test_wavs 在我方板上(修后 worker+int8 模型)命中 10 个官方期望关键词",
            "根因=worker 解码缺 0.5s tail padding + get_result 循环外只调一次（一手官方 example 对照）",
            "修复为单文件可回滚替换，静音仍零误报",
        ],
        "not_proven": [
            "用户现场喊 小鸭小鸭/小智同学 命中（需现场人声）",
            "误唤醒率/功耗（需长时统计+电流表）",
            "live 常听链（aic3104 capture 被 plughw arecord 独占，Device busy 未解）",
        ],
        "honesty": "命中官方样本≠现场唤醒≠误唤醒率≠功耗；本判据离线核证据自洽，不重跑板上测试",
        "physical_gate_closed": True,
        "ship_verdict": "NOT_SHIPPABLE",
    }


def _selftest() -> int:
    official = read(OFFICIAL_RS)
    new = read(NEW_MAIN)
    old = read(OLD_MAIN)
    apply = json.loads(read(APPLY_EV))
    noise = json.loads(read(NOISE_EV))
    base = judge(official, new, old, apply, noise)
    cases = [("real", base, "KWS_POSITIVE_FIX_OK")]

    def mut_apply(fn):
        import copy
        x = copy.deepcopy(apply)
        fn(x)
        return x

    cases += [
        ("official example sha drift",
         judge(official, new, old, apply, noise, "0" * 64), "KWS_POSITIVE_FIX_FAIL"),
        ("new worker tailpad removed",
         judge(official, new.replace("let tail_padding = vec![0.0f32; (SAMPLE_RATE / 2) as usize];",
                                     "let tail_padding: Vec<f32> = vec![];", 1), old, apply, noise),
         "KWS_POSITIVE_FIX_FAIL"),
        ("hits count tampered",
         judge(official, new, old,
               mut_apply(lambda x: x["positive_result"].__setitem__("total_hits", 0)), noise),
         "KWS_POSITIVE_FIX_FAIL"),
        ("keywords set tampered",
         judge(official, new, old,
               mut_apply(lambda x: x["positive_result"].__setitem__("unique_keywords", ["WRONG"])), noise),
         "KWS_POSITIVE_FIX_FAIL"),
        ("verdict downgraded",
         judge(official, new, old,
               mut_apply(lambda x: x["positive_result"].__setitem__("verdict", "OFFICIAL_POSITIVE_NO_HIT")), noise),
         "KWS_POSITIVE_FIX_FAIL"),
        ("silence false alarm",
         judge(official, new, old, apply,
               {**noise, "wav_mode": {"rc": 0, "out": '{"event":"KWS_HIT","keyword":"女儿"}'}}),
         "KWS_POSITIVE_FIX_FAIL"),
        ("flash flag leaked",
         judge(official, new, old,
               mut_apply(lambda x: x["positive_result"]["safety"].__setitem__("flash", True)), noise),
         "KWS_POSITIVE_FIX_FAIL"),
        ("rollback field removed",
         judge(official, new, old,
               mut_apply(lambda x: x.__setitem__("sha_after_backup", "")), noise),
         "KWS_POSITIVE_FIX_FAIL"),
    ]
    ok = 0
    for name, result, want in cases:
        got = result["verdict"]
        good = got == want
        ok += good
        print("%s %s: got=%s want=%s" % ("PASS" if good else "FAIL", name, got, want))
    print("SELFTEST %d/%d %s" % (ok, len(cases), "ALL_PASS" if ok == len(cases) else "FAIL"))
    return 0 if ok == len(cases) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=os.path.join(ROOT, ".workbuddy/evidence/kws-positive-fix-20261213.json"))
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    result = judge(read(OFFICIAL_RS), read(NEW_MAIN), read(OLD_MAIN),
                   json.loads(read(APPLY_EV)), json.loads(read(NOISE_EV)))
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("VERDICT %s %s/%s -> %s" % (result["verdict"], result["n_ok"], result["n_checks"], a.out))
    return 0 if result["verdict"] == "KWS_POSITIVE_FIX_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
