#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：修复后解码链 + 自定义唤醒词表本地真跑（2026-12-14，纯离线零板写）。

背景（一手证据，非推演）：
  - 历史 kws-synthetic-positive-20261213.json：修复前 worker 用「同一批」合成音频
    + 自定义词表（小鸭小鸭/小智同学）3 例全 0 命中，阈值扫到 0.01 也 0。
  - kws-streamlogic-verify-20261213/result.json：修复后 worker 只测过「官方词表」
    stream-file 4/4 命中多字词。
  - 从未测过「修复后 worker + 自定义词表 + 同批合成音频」——本轮补上。

本轮真跑（kws-custom-kw-local-20261214.json）：
  小鸭小鸭->HIT 小鸭小鸭；小智同学->HIT 小智同学；neg->KWS_NONE（零误报）。
  三例 wav sha 与历史修复前证据逐字一致 ⇒ 音频不变、词表不变、模型不变，
  只有解码链从「修复前」变「修复后」⇒ 严格对照：历史 0 命中是解码链 bug，
  不是词表错 / 不是 OOV / 不是声学。

判据分三层：
  1) 证据自洽：三例 verdict/stdout/rc、历史同批音频 sha 逐字一致、worker/src sha 锚。
  2) 源码锚：修复后机制（tail-padding / get_result-in-loop / 单 stream / 100ms）仍在；
     修复前快照仍保留「documented limit」自述。
  3) 纯函数 truth table：给定 cases 判定 PASS / 负对照必红。

诚实边界：合成 TTS ≠ 真人；本地 x64 ≠ 板上 aarch64/live 麦克风；真人喊话正对照、
麦克风声压、误唤醒率、功耗仍 UNVERIFIED；不接线到动作；ship_verdict 不变。

自检 --selftest：篡改证据（把 HIT 改 NONE / neg 改 HIT / wav sha 改掉 / 源码改回修复前）
必红。真判 --out：核落盘证据 + 源码锚。
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

WS = Path(__file__).resolve().parents[3]
EV = WS / ".workbuddy/evidence"
EVIDENCE = EV / "kws-custom-kw-local-20261214.json"
HIST = EV / "kws-synthetic-positive-20261213.json"
SRC = EV / "kws-streamlogic-verify-20261213/src/main.rs"
SRC_PRE = EV / "kws-worker-src/src/main.rs.pre-framing-20261213"

VERDICT_PASS = "CUSTOM_KW_LOCAL_POSITIVE_PASS"
WORKER_BIN_SHA = "64ae2a36f4ca590ec0fe5d9c7b1c90d9b73e1cc16bf0ce68af5a55a2359b8162"
WORKER_SRC_SHA = "683b2f1d8718fb2edf14389ab3afa12acf6ee291724017c91d263eb8d87fede5"
KW_SHA = "0e266f3a0f2aa2e006cef0023478c70adae2cbc8b3c4aa9401e2138191c21fc4"
SRC_PRE_SHA = "a8cf4fb4d42992572461fa0c83dc8457f550d8deb14c87d229907e3ae0a1df80"


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha(p):
    return sha_bytes(Path(p).read_bytes())


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def evaluate(base=WS):
    """纯判据函数；base 可注入用于负对照。返回 (verdict, checks)。"""
    ev = Path(base) / ".workbuddy/evidence"
    checks = []

    def ck(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:180]})

    ep = ev / "kws-custom-kw-local-20261214.json"
    hp = ev / "kws-synthetic-positive-20261213.json"
    sp = ev / "kws-streamlogic-verify-20261213/src/main.rs"
    sprp = ev / "kws-worker-src/src/main.rs.pre-framing-20261213"
    ck("evidence_exists", ep.is_file(), ep)
    ck("hist_exists", hp.is_file(), hp)
    if not (ep.is_file() and hp.is_file()):
        return "CUSTOM_KW_LOCAL_ANCHOR_FAIL", checks
    doc = load(ep)
    hist = load(hp)

    # 1) 证据 verdict / 三例
    ck("verdict_pass", doc.get("verdict") == VERDICT_PASS, doc.get("verdict"))
    cases = {c["name"]: c for c in doc.get("cases", [])}
    ck("three_cases", set(cases) == {"xiaoya_hit", "xiaozhi_hit", "neg_no_false_alarm"}, sorted(cases))
    for n in ("xiaoya_hit", "xiaozhi_hit", "neg_no_false_alarm"):
        ck(n + "_ok", cases.get(n, {}).get("ok") is True, cases.get(n, {}).get("ok"))
        ck(n + "_rc0", cases.get(n, {}).get("rc") == 0, cases.get(n, {}).get("rc"))

    def hit_kw(name):
        try:
            return json.loads(cases[name]["stdout"])["keyword"]
        except Exception:
            return None

    ck("xiaoya_kw", hit_kw("xiaoya_hit") == "小鸭小鸭", hit_kw("xiaoya_hit"))
    ck("xiaozhi_kw", hit_kw("xiaozhi_hit") == "小智同学", hit_kw("xiaozhi_hit"))
    try:
        neg_ev = json.loads(cases["neg_no_false_alarm"]["stdout"])["event"]
    except Exception:
        neg_ev = None
    ck("neg_event_none", neg_ev == "KWS_NONE", neg_ev)

    # 2) 同批音频 sha 逐字一致（严格对照的前提：音频没变）
    wav = doc.get("artifacts", {}).get("wav", {})
    cur = {k: v["sha256"] for k, v in wav.items()}
    hist_shas = set(hist.get("summary", {}).get("_unused", []) or [])
    # 历史证据 per-case 里带 local_sha256，按文件名映射
    hist_by_file = {c["file"]: c["local_sha256"] for c in hist.get("cases", [])}
    pair = {
        "xiaoya": ("kws-tts-xiaoya-16k.wav", "dd250489bf051f3ea2ebb34cd3db4f9e69050acfc05cc12ce63a8491cb439f3e"),
        "xiaozhi": ("kws-tts-xiaozhi-16k.wav", "c56a7d4398674929bf284d574370f552de0b63567e1bb590f6436b435c0957ff"),
        "neg": ("kws-tts-neg-16k.wav", "294e0b4f12f776656e3e6a418e92846722a18d96ff77ddfa0b538cb63f875ba9"),
    }
    for key, (fname, known) in pair.items():
        ck(key + "_wav_sha_known", cur.get(key) == known, cur.get(key))
        ck(key + "_same_as_prefix", hist_by_file.get(fname) == cur.get(key),
           "hist=%s cur=%s" % (hist_by_file.get(fname), cur.get(key)))
    ck("prefix_all_zero", hist.get("summary", {}).get("synthetic_positive_hits") == 0
       and hist.get("summary", {}).get("synthetic_negative_hits") == 0,
       "prefix 0-hit from historical evidence")

    # 3) 二进制 / 词表 / 模型 sha 锚 + 字节数
    art = doc.get("artifacts", {})
    ck("worker_bin_sha", art.get("worker_bin", {}).get("sha256") == WORKER_BIN_SHA,
       art.get("worker_bin", {}).get("sha256"))
    ck("worker_src_sha", art.get("worker_src", {}).get("sha256") == WORKER_SRC_SHA,
       art.get("worker_src", {}).get("sha256"))
    ck("kw_sha", art.get("keywords", {}).get("sha256") == KW_SHA,
       art.get("keywords", {}).get("sha256"))
    m = art.get("model", {})
    ck("model_files", {"encoder_int8", "decoder", "joiner_int8", "tokens"} <= set(m), sorted(m))
    ck("method_stream_file", "stream-file" in doc.get("method", ""), doc.get("method", "")[:80])

    # 4) 源码锚：修复后机制仍在，修复前快照仍保留
    src_txt = sp.read_text(encoding="utf-8") if sp.is_file() else ""
    ck("src_exists", sp.is_file(), sp)
    ck("src_sha_anchor", sp.is_file() and sha(sp) == WORKER_SRC_SHA, sha(sp) if sp.is_file() else "NA")
    ck("tail_padding", "tail_padding" in src_txt and "SAMPLE_RATE / 2" in src_txt, "tail padding present")
    ck("get_result_in_loop", src_txt.count("spotter.get_result") >= 2, "get_result in wav+live/stream paths")
    ck("persistent_stream", "let stream = spotter.create_stream();" in src_txt, "one persistent stream")
    ck("chunk_100ms", "chunk_ms = 100" in src_txt and "0.1" in src_txt, "100ms chunks")
    pre_txt = sprp.read_text(encoding="utf-8") if sprp.is_file() else ""
    ck("pre_snapshot_exists", sprp.is_file(), sprp)
    ck("pre_snapshot_sha", sprp.is_file() and sha(sprp) == SRC_PRE_SHA, sha(sprp) if sprp.is_file() else "NA")
    ck("pre_documented_limit", "longer keywords need a rolling stream" in pre_txt,
       "pre-fix self-documented limit retained")

    # 5) 诚实边界仍在
    honesty = " ".join(doc.get("honesty", []))
    ck("honesty_synthetic_not_human", "NOT human voice" in honesty, "synthetic != human stated")
    ck("honesty_board_offline", "offline" in honesty.lower() or "OFFLINE" in doc.get("board", ""),
       "board offline stated")
    ck("ship_not_shippable", "NOT_SHIPPABLE" in honesty, "ship verdict stated")

    ok = all(c["ok"] for c in checks)
    verdict = VERDICT_PASS if ok else "CUSTOM_KW_LOCAL_JUDGE_FAIL"
    return verdict, checks


def _selftest():
    """真证据应 PASS；任一篡改必红（负对照）。"""
    v, checks = evaluate(WS)
    ok = 0
    total = 0

    def expect(name, got_v, want):
        nonlocal ok, total
        total += 1
        good = got_v == want
        ok += good
        print("%s %s: got=%s want=%s" % ("PASS" if good else "FAIL", name, got_v, want))

    expect("real evidence passes", v, VERDICT_PASS)

    # 负对照：在临时目录篡改证据各要素，判据必须翻红。
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        evroot = root / ".workbuddy" / "evidence"
        evroot.mkdir(parents=True)
        # 复制依赖文件
        for rel in [
            "kws-custom-kw-local-20261214.json",
            "kws-synthetic-positive-20261213.json",
            "kws-streamlogic-verify-20261213/src/main.rs",
            "kws-worker-src/src/main.rs.pre-framing-20261213",
        ]:
            dst = evroot / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((EV / rel).read_bytes())

        def mutated(mut, name):
            r = root / ("case_" + name)
            import shutil
            shutil.copytree(evroot, r / ".workbuddy" / "evidence", dirs_exist_ok=True)
            mut(r / ".workbuddy" / "evidence")
            return evaluate(r)[0]

        def flip_hit(e):
            p = e / "kws-custom-kw-local-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["cases"][0]["stdout"] = '{"event":"KWS_NONE","tag":"stream-file"}'
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        expect("xiaoya HIT->NONE red", mutated(flip_hit, "fliphit"), "CUSTOM_KW_LOCAL_JUDGE_FAIL")

        def flip_neg(e):
            p = e / "kws-custom-kw-local-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["cases"][2]["stdout"] = '{"event":"KWS_HIT","keyword":"小鸭小鸭","tag":"stream-file"}'
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        expect("neg->HIT false alarm red", mutated(flip_neg, "flipneg"), "CUSTOM_KW_LOCAL_JUDGE_FAIL")

        def flip_wavsha(e):
            p = e / "kws-custom-kw-local-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["artifacts"]["wav"]["xiaoya"]["sha256"] = "0" * 64
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        expect("wav sha drift red", mutated(flip_wavsha, "flipsha"), "CUSTOM_KW_LOCAL_JUDGE_FAIL")

        def flip_src(e):
            p = e / "kws-streamlogic-verify-20261213/src/main.rs"
            t = p.read_text(encoding="utf-8").replace("tail_padding", "removed_padding")
            p.write_text(t, encoding="utf-8")
        expect("src tail-padding removed red", mutated(flip_src, "flipsrc"), "CUSTOM_KW_LOCAL_JUDGE_FAIL")

        def flip_verdict(e):
            p = e / "kws-custom-kw-local-20261214.json"
            d = json.loads(p.read_text(encoding="utf-8"))
            d["verdict"] = "FAKE_PASS"
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        expect("verdict forged red", mutated(flip_verdict, "flipverdict"), "CUSTOM_KW_LOCAL_JUDGE_FAIL")

    print("SELFTEST %d/%d %s" % (ok, total, "ALL_PASS" if ok == total else "FAIL"))
    return 0 if ok == total else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest()
    verdict, checks = evaluate(WS)
    passed = sum(1 for c in checks if c["ok"])
    result = {
        "verdict": verdict,
        "checks": checks,
        "passed": passed,
        "total": len(checks),
        "honesty": "evidence-only judge: verifies落盘证据自洽 + 源码锚; NOT a re-run of the binary, NOT proof of human-voice/board/mic. ship_verdict=NOT_SHIPPABLE.",
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text + "\n", encoding="utf-8")
        print("wrote " + a.out)
    print("verdict=%s checks=%d/%d" % (verdict, passed, len(checks)))
    return 0 if verdict == VERDICT_PASS else 4


if __name__ == "__main__":
    sys.exit(main())
