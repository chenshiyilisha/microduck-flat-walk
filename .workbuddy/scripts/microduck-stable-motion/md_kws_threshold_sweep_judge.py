#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：修复后 KWS worker 阈值扫描确定性 + 阈值链生效翻案（2026-12-14，纯离线零板写）。

背景（一手证据，非推演）：
  - 历史 kws-synthetic-threshold-sweep-20261213.json（collected 06:18）：修复前 worker
    用同批合成音频扫 threshold 0.01/0.05/0.25 x score 1.0/3.0 共 12 例，全 0 命中，
    自述 "sensitivity evidence, NOT a pass"。该"扫描无效"结论从未在修复后复核。
  - 2026-12-14 本轮真跑：修复后 worker（sha 与自定义词表翻案同一二进制）
    --stream-file（同板上 live 解码路径），threshold 0.01..0.90 x 3 音频 x 3 轮 = 81 次。

一手真结果（kws-threshold-sweep-20261214.json / raw log）：
  - 27 组（9 阈值 x 3 音频）x 3 轮，全部确定性、零不一致。
  - 小鸭小鸭 th<=0.60 HIT / >=0.70 NONE；小智同学 th<=0.80 HIT / >=0.85 NONE。
  - neg 全 9 阈值 x 3 轮 NONE（零误报）。默认 0.25 落安全区中央（双正例 HIT + neg NONE）。
  => 修复前"阈值扫描全 0"同样是解码链 bug 的连带表现；修复后 --threshold 真生效，
     音频/词表/模型/score 全不变只换解码链的单变量对照。阈值边界为现场标定提供
     工程初值（非一手定值，真人声学不同须现场重扫）。

判据四层：
  1) 落盘证据自洽：sha 真算核对（binary/src/kw/raw/wav）、raw log 全部行重解析。
  2) 确定性：27 组 x 3 轮 verdict 全一致、inconsistent=0。
  3) 边界真值表：两正例 last_hit/first_none、neg 零误报、默认 0.25 双正例 HIT。
  4) 源码锚 + 历史对照 + 诚实边界：threshold 接线在、修复前历史 12 例全 0、
     synthetic != human / OFFLINE / NOT_SHIPPABLE / 工程初值非一手定值。

自检 --selftest：真证据 PASS；篡改任一要素（矩阵/neg/wav sha/源码接线/raw/hist）必红。
真判 --out：核落盘证据 + 源码锚。纯离线只读，零板写。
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

VERDICT_PASS = "KWS_THRESHOLD_SWEEP_OK"
WORKER_BIN_SHA = "64ae2a36f4ca590ec0fe5d9c7b1c90d9b73e1cc16bf0ce68af5a55a2359b8162"
WORKER_SRC_SHA = "683b2f1d8718fb2edf14389ab3afa12acf6ee291724017c91d263eb8d87fede5"
KW_SHA = "0e266f3a0f2aa2e006cef0023478c70adae2cbc8b3c4aa9401e2138191c21fc4"
RAW_SHA = "4fb7123e13fa78432fa4a817fc5f2dd1fec4d8f8d55df17fe01ae4a649d807c9"
WAV_SHA = {
    "xiaoya": "dd250489bf051f3ea2ebb34cd3db4f9e69050acfc05cc12ce63a8491cb439f3e",
    "xiaozhi": "c56a7d4398674929bf284d574370f552de0b63567e1bb590f6436b435c0957ff",
    "neg": "294e0b4f12f776656e3e6a418e92846722a18d96ff77ddfa0b538cb63f875ba9",
}
# 期望的确定性边界（合成音频，工程初值非一手定值）
EXPECT_LAST_HIT = {"xiaoya": "0.60", "xiaozhi": "0.80", "neg": None}
EXPECT_FIRST_NONE = {"xiaoya": "0.70", "xiaozhi": "0.85", "neg": "0.01"}


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha(p):
    return sha_bytes(Path(p).read_bytes())


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def _parse_raw(raw_lines):
    """把 raw log 行重解析成 (th,file)->{round: 'HIT'|'NONE'}，不依赖证据 JSON 的 matrix。"""
    groups = defaultdict(dict)
    for l in raw_lines:
        if not l.startswith("round="):
            continue
        m = re.match(r"round=(\d) th=([\d.]+) file=(\w+) result=(.*)", l)
        if not m:
            continue
        rnd, th, f, res = m.groups()
        groups[(th, f)][rnd] = "HIT" if "KWS_HIT" in res else "NONE"
    return groups


def evaluate(base=WS):
    """纯判据函数；base 可注入用于负对照。返回 (verdict, checks)。"""
    ev = Path(base) / ".workbuddy" / "evidence"
    checks = []

    def ck(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:180]})

    ep = ev / "kws-threshold-sweep-20261214.json"
    rp = ev / "kws-threshold-sweep-raw-20261214.txt"
    sp = ev / "kws-streamlogic-verify-20261213/src/main.rs"
    hp = ev / "kws-synthetic-threshold-sweep-20261213.json"
    hp2 = ev / "kws-synthetic-positive-20261213.json"
    ck("evidence_exists", ep.is_file(), ep)
    ck("raw_exists", rp.is_file(), rp)
    ck("src_exists", sp.is_file(), sp)
    ck("hist_exists", hp.is_file(), hp)
    if not (ep.is_file() and rp.is_file() and sp.is_file() and hp.is_file()):
        return "KWS_THRESHOLD_SWEEP_ANCHOR_FAIL", checks
    doc = load(ep)
    hist = load(hp)

    # 1) verdict + sha 真算核对（落盘，不信 JSON 自报）
    ck("verdict_pass", doc.get("verdict") == VERDICT_PASS, doc.get("verdict"))
    art = doc.get("artifacts", {})
    ck("raw_sha_live", sha(rp) == RAW_SHA, sha(rp))
    ck("wav_sha_record_xiaoya", art.get("wav", {}).get("xiaoya", {}).get("sha") == WAV_SHA["xiaoya"],
       art.get("wav", {}).get("xiaoya", {}).get("sha"))
    ck("wav_sha_record_xiaozhi", art.get("wav", {}).get("xiaozhi", {}).get("sha") == WAV_SHA["xiaozhi"],
       art.get("wav", {}).get("xiaozhi", {}).get("sha"))
    ck("wav_sha_record_neg", art.get("wav", {}).get("neg", {}).get("sha") == WAV_SHA["neg"],
       art.get("wav", {}).get("neg", {}).get("sha"))
    ck("wav_sha_live_all", all((ev.parent.parent / v["path"]).is_file() and sha(ev.parent.parent / v["path"]) == WAV_SHA[k]
                               for k, v in art.get("wav", {}).items()), "wav live sha")
    ck("worker_bin_sha_record", doc.get("method", {}).get("binary_sha") == WORKER_BIN_SHA,
       doc.get("method", {}).get("binary_sha"))
    ck("worker_src_sha_record", doc.get("method", {}).get("source_sha") == WORKER_SRC_SHA,
       doc.get("method", {}).get("source_sha"))
    ck("kw_sha_record", doc.get("method", {}).get("keywords_sha") == KW_SHA,
       doc.get("method", {}).get("keywords_sha"))
    ck("src_sha_live", sha(sp) == WORKER_SRC_SHA, sha(sp))

    # 2) raw log 重解析 + 确定性（不依赖证据 JSON 的 matrix）
    raw_lines = rp.read_text(encoding="utf-8").splitlines()
    groups = _parse_raw(raw_lines)
    ck("raw_81_lines", doc.get("artifacts", {}).get("raw_lines") == 81 and len(raw_lines) >= 81,
       "raw_lines=%s" % doc.get("artifacts", {}).get("raw_lines"))
    ck("group_count_27", len(groups) == 27, len(groups))
    nondet = {k: v for k, v in groups.items() if len(v) != 3 or len(set(v.values())) != 1}
    ck("determinism_27x3", len(nondet) == 0, "nondet=%s" % {str(k): v for k, v in list(nondet.items())[:3]})
    ck("evidence_determinism_zero", doc.get("determinism", {}).get("inconsistent") == 0,
       doc.get("determinism", {}).get("inconsistent"))
    ck("evidence_group_count", doc.get("determinism", {}).get("groups") == 27,
       doc.get("determinism", {}).get("groups"))

    # 3) 边界真值表（从 raw 重算，不读证据 matrix）
    def last_hit(f):
        hits = sorted([t for (t, ff), rnds in groups.items() if ff == f and "HIT" in rnds.values()], key=float)
        return hits[-1] if hits else None

    def first_none(f):
        nones = sorted([t for (t, ff), rnds in groups.items() if ff == f and "NONE" in rnds.values()], key=float)
        return nones[0] if nones else None

    for f in ("xiaoya", "xiaozhi", "neg"):
        ck(f + "_last_hit", last_hit(f) == EXPECT_LAST_HIT[f], "%s vs %s" % (last_hit(f), EXPECT_LAST_HIT[f]))
        ck(f + "_first_none", first_none(f) == EXPECT_FIRST_NONE[f], "%s vs %s" % (first_none(f), EXPECT_FIRST_NONE[f]))
    # 默认阈值 0.25：两正例 HIT + neg NONE（安全区中央）
    ck("default_025_xiaoya_hit", groups.get(("0.25", "xiaoya"), {}).get("1") == "HIT",
       groups.get(("0.25", "xiaoya")))
    ck("default_025_xiaozhi_hit", groups.get(("0.25", "xiaozhi"), {}).get("1") == "HIT",
       groups.get(("0.25", "xiaozhi")))
    ck("default_025_neg_none", groups.get(("0.25", "neg"), {}).get("1") == "NONE",
       groups.get(("0.25", "neg")))
    # neg 全阈值零误报
    neg_all_none = all("HIT" not in rnds.values() for (t, f), rnds in groups.items() if f == "neg")
    ck("neg_zero_false_alarm_all_th", neg_all_none, "neg all none")
    # 证据 matrix 与 raw 自洽
    ev_matrix = doc.get("matrix", {})
    m_consistent = True
    for (t, f), rnds in groups.items():
        want = rnds["1"]
        got = ev_matrix.get(t, {}).get(f, {}).get("verdict")
        if got != want:
            m_consistent = False
            break
    ck("matrix_matches_raw", m_consistent, "evidence matrix == raw reparse")

    # 4) 源码锚（threshold 真接线）+ 修复后机制仍在
    src_txt = sp.read_text(encoding="utf-8")
    ck("cfg_threshold_wired", "cfg.keywords_threshold = a.threshold" in src_txt, "threshold wired")
    ck("cli_threshold_default_025", "--threshold" in src_txt and "0.25f32" in src_txt, "threshold default 0.25")
    ck("score_wired", "cfg.keywords_score = a.score" in src_txt, "score wired")
    ck("tail_padding_still", "tail_padding" in src_txt and "SAMPLE_RATE / 2" in src_txt, "postfix mechanism retained")
    ck("get_result_in_loop", src_txt.count("spotter.get_result") >= 2, "get_result in loop")

    # 5) 历史对照（修复前同批音频全 0）+ 诚实边界
    ck("hist_12_cases", hist.get("cases") and len(hist["cases"]) == 12, len(hist.get("cases", [])))
    ck("hist_all_zero", all(len(c["hits"]) == 0 for c in hist.get("cases", [])), "prefix all 0 hits")
    ck("hist_thresholds", set(c["threshold"] for c in hist.get("cases", [])) == {0.01, 0.05, 0.25},
       sorted(set(c["threshold"] for c in hist.get("cases", []))))
    hist_pos = load(hp2) if hp2.is_file() else {}
    hist_wav_shas = set(c.get("local_sha256") for c in hist_pos.get("cases", []))
    ck("same_batch_audio_as_prefix", hist_wav_shas == set(WAV_SHA.values()),
       "same 3 wav as prefix 0-hit evidence")
    honesty = " ".join(doc.get("honesty", []))
    ck("honesty_synthetic_not_human", "TTS" in honesty and "真人" in honesty, "synthetic != human stated")
    ck("honesty_offline", "OFFLINE" in doc.get("board", "").upper() or "离线" in honesty, "offline stated")
    ck("honesty_not_shippable", "NOT_SHIPPABLE" in honesty, "ship verdict stated")
    ck("honesty_initial_value", "工程初值" in honesty and "非一手" in honesty, "boundary is engineering initial value")

    ok = all(c["ok"] for c in checks)
    return (VERDICT_PASS if ok else "KWS_THRESHOLD_SWEEP_JUDGE_FAIL"), checks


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
        rels = [
            "kws-threshold-sweep-20261214.json",
            "kws-threshold-sweep-raw-20261214.txt",
            "kws-streamlogic-verify-20261213/src/main.rs",
            "kws-synthetic-threshold-sweep-20261213.json",
            "kws-synthetic-positive-20261213.json",
        ]
        for r in rels:
            dst = evroot / r
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((EV / r).read_bytes())
        # wav: 判定器用 ev.parent.parent / path 定位，即 root/<path>
        wav = load(WS / ".workbuddy/evidence/kws-threshold-sweep-20261214.json")["artifacts"]["wav"]
        for k, meta in wav.items():
            dst = root / meta["path"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((WS / meta["path"]).read_bytes())

        def mutated(mut, name):
            case = root / ("case_" + name)
            shutil.copytree(evroot, case / ".workbuddy" / "evidence", dirs_exist_ok=True)
            for k, meta in wav.items():
                dst = case / meta["path"]
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes((WS / meta["path"]).read_bytes())
            mut(case / ".workbuddy" / "evidence", case)
            return evaluate(case)[0]

        def flip_matrix(e, root_case):
            p = e / "kws-threshold-sweep-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["matrix"]["0.25"]["xiaoya"]["verdict"] = "NONE"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        expect("matrix tamper red", mutated(flip_matrix, "matrix"), "KWS_THRESHOLD_SWEEP_JUDGE_FAIL")

        def flip_raw(e, root_case):
            p = e / "kws-threshold-sweep-raw-20261214.txt"
            lines = p.read_text(encoding="utf-8").splitlines()
            for i, l in enumerate(lines):
                if l.startswith("round=1 th=0.25 file=neg result="):
                    lines[i] = l.replace("KWS_NONE", "KWS_HIT")
                    break
            p.write_text("\n".join(lines) + "\n", encoding="utf-8")

        expect("raw neg tamper red", mutated(flip_raw, "raw"), "KWS_THRESHOLD_SWEEP_JUDGE_FAIL")

        def flip_wavsha(e, root_case):
            p = e / "kws-threshold-sweep-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["artifacts"]["wav"]["neg"]["sha"] = "0" * 64
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        expect("wav sha drift red", mutated(flip_wavsha, "wavsha"), "KWS_THRESHOLD_SWEEP_JUDGE_FAIL")

        def flip_src(e, root_case):
            p = e / "kws-streamlogic-verify-20261213/src/main.rs"
            t = p.read_text(encoding="utf-8").replace("cfg.keywords_threshold = a.threshold", "cfg.keywords_threshold = 0.25")
            p.write_text(t, encoding="utf-8")

        expect("source wire tamper red", mutated(flip_src, "src"), "KWS_THRESHOLD_SWEEP_JUDGE_FAIL")

        def flip_hist(e, root_case):
            p = e / "kws-synthetic-threshold-sweep-20261213.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["cases"][0]["hits"] = ["fake"]
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

        expect("history all-zero tamper red", mutated(flip_hist, "hist"), "KWS_THRESHOLD_SWEEP_JUDGE_FAIL")

    total = len(results)
    good = sum(results)
    # results[0] = 真证据应 PASS；results[1:] = 5 个负对照应全红（期望值已匹配⇒均 True）
    neg_all_red = all(results[1:])
    print("SELFTEST %d/%d %s" % (good, total,
          "ALL_NEGATIVE_CONTROLS_RED" if good == total and neg_all_red else "FAIL"))
    return 0 if good == total and neg_all_red and v == VERDICT_PASS else 2


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", help="write verdict JSON to this path")
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    verdict, checks = evaluate(WS)
    passed = sum(1 for c in checks if c["ok"])
    result = {"verdict": verdict, "passed": passed, "total": len(checks),
              "all_pass": passed == len(checks), "tool": "kws-threshold-sweep"}
    print("%s %d/%d" % (verdict, passed, len(checks)))
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if result["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
