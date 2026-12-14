#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：修复后 KWS worker score 维度扫描 + 误唤醒压力测试（2026-12-14，纯离线零板写）。

背景（一手证据，非推演）：
  - 历史 kws-synthetic-threshold-sweep-20261213.json 扫过 score=1.0/3.0（修复前 worker），
    全 0 命中，是解码链 bug 连带表现。修复后只翻过 threshold / 自定义词表，score 维度从没验证。
  - 一手源码（sherpa v2.0.4，sha 锚）：判定门 ys_prob = mean(exp(logprob)) 只含声学后验，
    boosting score 只加在 log_prob 用于 beam 排序（decoder.cc:126-143），**不进入判定门**
    ⇒ score 不是灵敏度旋钮，"调高 score 会误报"是常识推演错误。

本轮真跑（kws-score-sweep-20261214.json / raw log 120 行）：
  - A 段：score∈{0,1,2,3,3.5,4,4.5,5} x 3 音频 x 3 轮 @th=0.25（score 边界）。
  - B 段：neg x score∈{0,1,3,5,10} x th∈{0.01,0.25} x 3 轮（误唤醒压力）。
  - C 段：xiaoya/xiaozhi x score∈{1,3,5} x 3 轮 @th=0.85（score 救回高 threshold）。
  - 40 组 x 3 轮全确定性；边界 xiaoya last_hit=4.5/first_none=5.0、xiaozhi 4.0/4.5、
    neg 全零；误唤醒压力 0 组、救回 0 组。反直觉：score>=5 正例全漏（有上界）。

判据五层：
  1) 落盘 sha 真算 + raw 独立重解析；2) 40 组 x3 轮确定性；
  3) score 边界真值表 + 误唤醒/救回零组；4) 源码机理锚（逐行核对）；
  5) 历史修复前 score=3.0 全 0 对照 + 诚实边界。

自检 --selftest：真证据 PASS；篡改任一要素必红。纯离线只读零板写。
"""
import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

WS = Path(__file__).resolve().parents[3]
EV = WS / ".workbuddy" / "evidence"

VERDICT_PASS = "KWS_SCORE_SWEEP_OK"
WORKER_BIN_SHA = "64ae2a36f4ca590ec0fe5d9c7b1c90d9b73e1cc16bf0ce68af5a55a2359b8162"
WORKER_SRC_SHA = "683b2f1d8718fb2edf14389ab3afa12acf6ee291724017c91d263eb8d87fede5"
KW_SHA = "0e266f3a0f2aa2e006cef0023478c70adae2cbc8b3c4aa9401e2138191c21fc4"
RAW_SHA = "b4004f738032d370e2abe15113460c73026470172e6e7e3308cb71e2225f437f"
DECODER_SHA = "61c2d6aaebe4395a88632f162247000918e77aef2fa032328b169b2b7b8a0b8d"
WAV_SHA = {
    "xiaoya": "dd250489bf051f3ea2ebb34cd3db4f9e69050acfc05cc12ce63a8491cb439f3e",
    "xiaozhi": "c56a7d4398674929bf284d574370f552de0b63567e1bb590f6436b435c0957ff",
    "neg": "294e0b4f12f776656e3e6a418e92846722a18d96ff77ddfa0b538cb63f875ba9",
}
EXPECT_LAST_HIT = {"xiaoya": "4.5", "xiaozhi": "4.0", "neg": None}
EXPECT_FIRST_NONE = {"xiaoya": "5.0", "xiaozhi": "4.5", "neg": "0.0"}


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _parse_raw(raw_lines):
    g = defaultdict(dict)
    for l in raw_lines:
        m = re.match(r"section=(\w+) round=(\d) score=([\d.]+) th=([\d.]+) file=(\w+) result=(.*)", l)
        if not m:
            continue
        sec, rnd, sc, th, f, res = m.groups()
        g[(sec, sc, th, f)][rnd] = "HIT" if "KWS_HIT" in res else "NONE"
    return g


def evaluate(base=WS):
    ev = Path(base) / ".workbuddy" / "evidence"
    checks = []

    def ck(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:180]})

    ep = ev / "kws-score-sweep-20261214.json"
    rp = ev / "kws-score-sweep-raw-20261214.txt"
    decp = ev / "kws-decision-gate-20261212/transducer-keyword-decoder.cc"
    implp = ev / "kws-decision-gate-20261212/keyword-spotter-transducer-impl.h"
    srcp = ev / "kws-streamlogic-verify-20261213/src/main.rs"
    hp = ev / "kws-synthetic-threshold-sweep-20261213.json"
    for nm, p in [("evidence", ep), ("raw", rp), ("decoder", decp), ("impl", implp), ("src", srcp), ("hist", hp)]:
        ck(nm + "_exists", p.is_file(), p)
    if not all(p.is_file() for p in (ep, rp, decp, implp, srcp, hp)):
        return "KWS_SCORE_SWEEP_ANCHOR_FAIL", checks
    doc = load(ep)
    hist = load(hp)

    # 1) verdict + sha 真算
    ck("verdict_pass", doc.get("verdict") == VERDICT_PASS, doc.get("verdict"))
    ck("raw_sha_live", sha(rp) == RAW_SHA, sha(rp))
    ck("raw_120_lines", doc.get("artifacts", {}).get("raw_lines") == 120,
       doc.get("artifacts", {}).get("raw_lines"))
    art = doc.get("artifacts", {})
    ck("decoder_sha_live", sha(decp) == DECODER_SHA, sha(decp))
    ck("decoder_sha_record", art.get("source_anchor", {}).get("decoder_sha") == DECODER_SHA,
       art.get("source_anchor", {}).get("decoder_sha"))
    for k, want in WAV_SHA.items():
        meta = art.get("wav", {}).get(k, {})
        ck(k + "_wav_sha_record", meta.get("sha") == want, meta.get("sha"))
        wp = WS / meta.get("path", "")
        ck(k + "_wav_sha_live", wp.is_file() and sha(wp) == want, "live")
    mth = doc.get("method", {})
    ck("worker_bin_sha", mth.get("binary_sha") == WORKER_BIN_SHA, mth.get("binary_sha"))
    ck("worker_src_sha", mth.get("source_sha") == WORKER_SRC_SHA, mth.get("source_sha"))
    ck("kw_sha", mth.get("keywords_sha") == KW_SHA, mth.get("keywords_sha"))
    ck("src_sha_live", sha(srcp) == WORKER_SRC_SHA, sha(srcp))

    # 2) raw 独立重解析 + 确定性
    g = _parse_raw(rp.read_text(encoding="utf-8").splitlines())
    ck("group_count_40", len(g) == 40, len(g))
    nondet = {k: v for k, v in g.items() if len(v) != 3 or len(set(v.values())) != 1}
    ck("determinism_40x3", len(nondet) == 0, "nondet=%s" % len(nondet))
    ck("evidence_determinism_zero",
       doc.get("results", {}).get("determinism", {}).get("nondeterministic") == 0,
       doc.get("results", {}).get("determinism", {}))
    ck("evidence_group_40", doc.get("results", {}).get("determinism", {}).get("groups") == 40,
       doc.get("results", {}).get("determinism", {}).get("groups"))

    # 3) score 边界真值表（从 raw 重算）
    def consensus(k):
        return list(g[k].values())[0]

    for f in ("xiaoya", "xiaozhi", "neg"):
        scores = sorted(set(k[1] for k in g if k[0] == "A" and k[3] == f), key=float)
        hits = [s for s in scores if consensus(("A", s, "0.25", f)) == "HIT"]
        last = hits[-1] if hits else None
        first_none = next((s for s in scores if s not in hits), None)
        ck(f + "_last_hit", last == EXPECT_LAST_HIT[f], "%s vs %s" % (last, EXPECT_LAST_HIT[f]))
        ck(f + "_first_none", first_none == EXPECT_FIRST_NONE[f],
           "%s vs %s" % (first_none, EXPECT_FIRST_NONE[f]))
        # 证据 JSON 的 boundary 字段必须与 raw 重算一致（防篡改 JSON 掩盖真结果）
        ev_b = doc.get("results", {}).get("boundary", {}).get(f, {})
        ck(f + "_evidence_boundary_matches_raw",
           ev_b.get("last_hit") == last and ev_b.get("first_none") == first_none,
           "ev=%s/%s raw=%s/%s" % (ev_b.get("last_hit"), ev_b.get("first_none"), last, first_none))
    # 反直觉上界：score=5.0 两正例全漏
    ck("score5_xiaoya_all_miss", all(v == "NONE" for k, v in g.items() if k[0] == "A" and k[1] == "5.0" and k[3] == "xiaoya" for v in [consensus(k)]),
       "score5 xiaoya")
    ck("score5_xiaozhi_all_miss", all(consensus(k) == "NONE" for k in g if k[0] == "A" and k[1] == "5.0" and k[3] == "xiaozhi"),
       "score5 xiaozhi")
    # 误唤醒压力：B 段全 NONE
    fa = [k for k, v in g.items() if k[0] == "B" and "HIT" in v.values()]
    ck("false_alarm_zero", len(fa) == 0, "false_alarm_groups=%s" % len(fa))
    ck("evidence_false_alarm_zero", doc.get("results", {}).get("false_alarm_groups") == 0,
       doc.get("results", {}).get("false_alarm_groups"))
    # 救回：C 段全 NONE
    resc = [k for k, v in g.items() if k[0] == "C" and "HIT" in v.values()]
    ck("rescue_zero", len(resc) == 0, "rescue_groups=%s" % len(resc))
    ck("evidence_rescue_zero", doc.get("results", {}).get("rescue_groups") == 0,
       doc.get("results", {}).get("rescue_groups"))

    # 4) 源码机理锚（逐行核对）
    dec_txt = decp.read_text(encoding="utf-8")
    impl_txt = implp.read_text(encoding="utf-8")
    ck("ys_prob_from_logprob", "ys_probs.push_back(\n              exp(logprobs[hyp_index * vocab_size + new_token]))" in dec_txt
       or ("ys_probs.push_back(" in dec_txt and "exp(logprobs" in dec_txt), "ys_prob=exp(logprob) no score")
    ck("score_only_in_logprob", "new_hyp.log_prob = p_logprob[k] + context_score" in dec_txt,
       "score added to log_prob (beam)")
    ck("judge_gate_threshold", "ys_prob >= matched_state->ac_threshold" in dec_txt,
       "judge gate = ys_prob vs threshold")
    ck("score_and_threshold_passed", "config_.keywords_score" in impl_txt and "config_.keywords_threshold" in impl_txt,
       "both passed to ContextGraph")
    ck("defaults", "keywords_score = 1.0" in (EV / "kws-decision-gate-20261212/keyword-spotter.h").read_text(encoding="utf-8")
       and "keywords_threshold = 0.25" in (EV / "kws-decision-gate-20261212/keyword-spotter.h").read_text(encoding="utf-8"),
       "defaults 1.0/0.25")

    # 5) 历史对照 + 诚实边界
    hist_high = [c for c in hist.get("cases", []) if c["score"] == 3.0]
    ck("hist_score3_cases", len(hist_high) == 3, len(hist_high))
    ck("hist_score3_all_zero", all(len(c["hits"]) == 0 for c in hist_high), "prefix score3 all 0")
    ck("hist_prefix_all_zero", all(len(c["hits"]) == 0 for c in hist.get("cases", [])), "prefix all 0")
    honesty = " ".join(doc.get("honesty", []))
    ck("honesty_synthetic_not_human", "TTS" in honesty and "真人" in honesty, "synthetic != human")
    ck("honesty_offline", "OFFLINE" in doc.get("board", "").upper(), "offline")
    ck("honesty_initial_value", "工程初值" in honesty and "非一手" in honesty, "initial value")
    ck("honesty_not_shippable", "NOT_SHIPPABLE" in honesty, "ship verdict")

    ok = all(c["ok"] for c in checks)
    return (VERDICT_PASS if ok else "KWS_SCORE_SWEEP_JUDGE_FAIL"), checks


def _selftest():
    import shutil
    import tempfile
    v, checks = evaluate(WS)
    passed = sum(1 for c in checks if c["ok"])
    print("REAL: verdict=%s checks=%d/%d" % (v, passed, len(checks)))
    results = []

    def expect(name, got, want):
        good = got == want
        results.append(good)
        print("%s %s: got=%s want=%s" % ("PASS" if good else "FAIL", name, got, want))

    expect("real evidence passes", v, VERDICT_PASS)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        evroot = root / ".workbuddy" / "evidence"
        evroot.mkdir(parents=True)
        rels = ["kws-score-sweep-20261214.json", "kws-score-sweep-raw-20261214.txt",
                "kws-decision-gate-20261212/transducer-keyword-decoder.cc",
                "kws-decision-gate-20261212/keyword-spotter-transducer-impl.h",
                "kws-decision-gate-20261212/keyword-spotter.h",
                "kws-streamlogic-verify-20261213/src/main.rs",
                "kws-synthetic-threshold-sweep-20261213.json"]
        wav = load(WS / ".workbuddy/evidence/kws-score-sweep-20261214.json")["artifacts"]["wav"]

        def setup(dst_root):
            for r in rels:
                d = dst_root / ".workbuddy" / "evidence" / r
                d.parent.mkdir(parents=True, exist_ok=True)
                d.write_bytes((EV / r).read_bytes())
            for k, meta in wav.items():
                d = dst_root / meta["path"]
                d.parent.mkdir(parents=True, exist_ok=True)
                d.write_bytes((WS / meta["path"]).read_bytes())

        def mutated(mut, name):
            case = root / ("case_" + name)
            setup(case)
            mut(case / ".workbuddy" / "evidence", case)
            return evaluate(case)[0]

        def flip_boundary(e, _):
            p = e / "kws-score-sweep-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["results"]["boundary"]["xiaoya"]["last_hit"] = "3.0"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        expect("boundary tamper red", mutated(flip_boundary, "boundary"), "KWS_SCORE_SWEEP_JUDGE_FAIL")

        def flip_fa(e, _):
            p = e / "kws-score-sweep-raw-20261214.txt"
            lines = p.read_text(encoding="utf-8").splitlines()
            for i, l in enumerate(lines):
                if l.startswith("section=B ") and "KWS_NONE" in l:
                    lines[i] = l.replace("KWS_NONE", "KWS_HIT")
                    break
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")

        expect("false-alarm tamper red", mutated(flip_fa, "fa"), "KWS_SCORE_SWEEP_JUDGE_FAIL")

        def flip_decoder(e, _):
            p = e / "kws-decision-gate-20261212/transducer-keyword-decoder.cc"
            t = p.read_text(encoding="utf-8").replace("ys_prob >= matched_state->ac_threshold", "ys_prob >= 0.0f")
            p.write_text(t, encoding="utf-8")

        expect("judge-gate anchor tamper red", mutated(flip_decoder, "decoder"), "KWS_SCORE_SWEEP_JUDGE_FAIL")

        def flip_wavsha(e, _):
            p = e / "kws-score-sweep-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["artifacts"]["wav"]["neg"]["sha"] = "0" * 64
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        expect("wav sha drift red", mutated(flip_wavsha, "wavsha"), "KWS_SCORE_SWEEP_JUDGE_FAIL")

        def flip_hist(e, _):
            p = e / "kws-synthetic-threshold-sweep-20261213.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["cases"][9]["hits"] = ["fake"]
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        expect("history score3 tamper red", mutated(flip_hist, "hist"), "KWS_SCORE_SWEEP_JUDGE_FAIL")

    total = len(results)
    good = sum(results)
    neg_all_red = all(results[1:])
    print("SELFTEST %d/%d %s" % (good, total, "ALL_NEGATIVE_CONTROLS_RED" if good == total and neg_all_red else "FAIL"))
    return 0 if good == total and neg_all_red and v == VERDICT_PASS else 2


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", help="write verdict JSON")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    verdict, checks = evaluate(WS)
    passed = sum(1 for c in checks if c["ok"])
    result = {"verdict": verdict, "passed": passed, "total": len(checks),
              "all_pass": passed == len(checks), "tool": "kws-score-sweep"}
    print("%s %d/%d" % (verdict, passed, len(checks)))
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
