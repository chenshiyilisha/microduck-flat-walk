#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：KWS live 切帧漏检根因 + 单 stream 滚动修复（2026-12-13）。

一手来源：
  - sherpa-onnx 官方 python-api-examples/keyword-spotter-from-microphone.py：
    循环外 create_stream() 一次；每 100ms chunk accept_waveform 到同一 stream；
    while is_ready 内 decode/get_result；命中后 reset 同一 stream。
  - 官方 Rust rust-api-examples/examples/keyword_spotter.rs（wav 模式整段喂入 + tail padding）。

根因链：旧 worker live 每秒 create_stream() 新建、帧间无状态 → 多字唤醒词被
1s 边界切碎、每段都不完整 → 真人喊话 45s/184 帧 0 命中；而官方 wav（整段
喂入）命中 10 词。本地切帧对照坐实：整段 zh_3 命中"文森特卡索/法国"、zh_5
命中"周望军/落实"；切 1s 逐段新建各只剩 1 词。

修复：live 改为单 stream + 100ms 滚动；本地 stream-file 复现同一解码路径，
4/4 官方 wav 全部命中多字词。板上新 worker sha e1f1d0bf...，wav 回归 PASS。

诚实边界：本地滚动逻辑命中 ≠ 板上真人喊话命中（后者依赖人声/发音/麦克风/阈值，
两轮真人窗口仍 0 命中，正对照 UNVERIFIED）；不接线到动作；ship_verdict 不变。

自检 --selftest：纯函数 + 篡改证据必红。真判 --out：核落盘证据 + 源码锚点。
"""
import hashlib
import json
import sys
from pathlib import Path

WS = Path(__file__).resolve().parents[3]
EV = WS / ".workbuddy/evidence"
SRC = EV / "kws-worker-src/src/main.rs"
SRC_PRE = EV / "kws-worker-src/src/main.rs.pre-framing-20261213"
FRAMING_LOSS = EV / "kws-framing-loss-local-20261213.json"
STREAM_VERIFY = EV / "kws-streamlogic-verify-20261213/result.json"
APPLY = EV / "kws-framing-fix-apply-20261213.json"
REALVOICE_OLD = EV / "kws-realvoice-positivecontrol-20261213.json"
REALVOICE_NEW = EV / "kws-realvoice-positivecontrol-framing-fix-20261213.json"

NEW_WORKER_SHA = "e1f1d0bfff66388b3bdde059360bdb883a4b27dcb81a9d57829143da6a38b88f"
OLD_WORKER_SHA = "1953245a7c8edd2a4a284dec6f4ba1c0a06663020cf80b35b73e6ef96b3edee1"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def evaluate(base=WS):
    """纯判据函数；base 可注入用于负对照。返回 (verdict, checks)。"""
    ev = Path(base) / ".workbuddy/evidence"
    src = ev / "kws-worker-src/src/main.rs"
    src_pre = ev / "kws-worker-src/src/main.rs.pre-framing-20261213"
    checks = []

    def ck(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": str(detail)[:200]})

    # 1) 源码存在 + 新源码 sha 锚
    ck("src_exists", src.is_file(), src)
    src_txt = src.read_text(encoding="utf-8") if src.is_file() else ""
    ck("src_sha", sha(src) == "4c2a160b3532882dc8563a1757713ec5404112c4bd59176ccd695c3a7d190def", sha(src))
    # 2) 修复后 live 用单 stream + 100ms + reset 同 stream；不再每秒 create_stream
    ck("persistent_stream_decl", "let stream = spotter.create_stream();" in src_txt, "single stream declared once")
    ck("chunk_100ms", "chunk_ms = 100" in src_txt, "100ms chunk")
    ck("accept_in_loop", "stream.accept_waveform(SAMPLE_RATE, &samples);" in src_txt, "rolling accept_waveform")
    ck("reset_same_stream", "spotter.reset(&stream);" in src_txt, "reset same stream on hit")
    code_lines = [ln for ln in src_txt.splitlines() if not ln.strip().startswith("///") and not ln.strip().startswith("//")]
    n_create = sum(ln.count("create_stream()") for ln in code_lines)
    ck("no_decode_samples_in_live", n_create == 2, "create_stream() code calls=%d (wav+live, no per-frame)" % n_create)
    ck("old_announcement_gone", "longer keywords need a rolling stream (documented limit)" not in src_txt,
       "old 'documented limit' caveat removed")
    # 3) 旧源码快照仍保留每秒新建 stream 的证据
    pre_txt = src_pre.read_text(encoding="utf-8") if src_pre.is_file() else ""
    ck("old_src_snapshot", sha(src_pre) == "a8cf4fb4d42992572461fa0c83dc8457f550d8deb14c87d229907e3ae0a1df80", sha(src_pre))
    ck("old_had_frame_limit", "longer keywords need a rolling stream" in pre_txt, "old code documented the limit")

    # 4) 本地切帧对照证据：整段命中数 > 逐段命中数
    loss = load(ev / "kws-framing-loss-local-20261213.json")
    for name in ("zh_3.wav", "zh_5.wav"):
        base_n = len(loss["baseline"][name])
        seg_n = sum(len(s["hits"]) for s in loss["per_1s_stream"][name])
        ck("framing_loss_" + name[:5], base_n > seg_n, "baseline=%d per1s=%d" % (base_n, seg_n))

    # 5) 本地滚动逻辑验证：4/4 官方 wav 命中多字词
    sv = load(ev / "kws-streamlogic-verify-20261213/result.json")
    ck("stream_logic_verdict", sv.get("verdict") == "STREAM_LOGIC_OK", sv.get("verdict"))
    for name, expect in (("zh_3.wav", {"文森特卡索", "法国"}),
                         ("zh_5.wav", {"周望军", "落实"}),
                         ("zh_4.wav", {"蒋友伯", "女儿"}),
                         ("zh_6.wav", {"朱丽楠", "见面会"})):
        got = set(sv["cases"][name]["hits"])
        ck("stream_hits_" + name[:5], expect.issubset(got), "got=%s" % sorted(got))

    # 6) 板上部署证据
    ap = load(ev / "kws-framing-fix-apply-20261213.json")
    ck("apply_pre_sha", ap.get("pre_sha_matches_expected") is True, ap.get("pre_sha_on_board"))
    ck("apply_new_sha", ap.get("new_sha_matches") is True, ap.get("new_sha_on_board"))
    ck("apply_backup_rc", ap.get("backup_rc") == 0, ap.get("backup_rc"))
    ck("apply_wav_regression", ap.get("positive_result", {}).get("verdict") == "OFFICIAL_POSITIVE_PASS",
       ap.get("positive_result", {}).get("verdict"))
    ck("apply_wav_hits", ap.get("positive_result", {}).get("total_hits", 0) >= 10,
       ap.get("positive_result", {}).get("total_hits"))

    # 7) 真人两轮窗口：旧版 184 帧 0 命中（根因现象）；新版标记 persistent 但正对照仍 UNVERIFIED
    rv_old = load(ev / "kws-realvoice-positivecontrol-20261213.json")
    ck("old_realvoice_nohit", rv_old.get("hit_count") == 0 and rv_old.get("frames_none", 0) >= 100,
       "hits=%s frames=%s" % (rv_old.get("hit_count"), rv_old.get("frames_none")))
    rv_new = load(ev / "kws-realvoice-positivecontrol-framing-fix-20261213.json")
    ck("new_worker_persistent_marker", "stream=persistent" in rv_new.get("stderr_head", ""),
       rv_new.get("stderr_head", "")[:120])
    ck("new_realvoice_still_unverified", rv_new.get("hit_count") == 0,
       "honesty: 真人命中仍 UNVERIFIED，不假装 PASS")

    verdict = "KWS_FRAMING_FIX_OK" if all(c["ok"] for c in checks) else "KWS_FRAMING_FIX_FAIL"
    return verdict, checks


def selftest():
    checks = []
    v, c = evaluate(WS)
    checks.append(("real_all_pass", v == "KWS_FRAMING_FIX_OK" and all(x["ok"] for x in c), "%s %d checks" % (v, len(c))))
    # 负对照：篡改切帧证据（把 per1s 命中补成与基线相等）必红
    import copy
    import tempfile
    import shutil
    tmp = Path(tempfile.mkdtemp(prefix="md_framing_neg_"))
    try:
        (tmp / ".workbuddy/evidence").mkdir(parents=True)
        shutil.copytree(EV / "kws-worker-src", tmp / ".workbuddy/evidence/kws-worker-src")
        for f in ("kws-framing-loss-local-20261213.json", "kws-streamlogic-verify-20261213",
                  "kws-framing-fix-apply-20261213.json", "kws-realvoice-positivecontrol-20261213.json",
                  "kws-realvoice-positivecontrol-framing-fix-20261213.json"):
            s = EV / f
            d = tmp / ".workbuddy/evidence" / f
            if s.is_dir():
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)
        # 篡改：把切帧逐段命中抬高到与基线一致 → framing_loss 应失败
        p = tmp / ".workbuddy/evidence/kws-framing-loss-local-20261213.json"
        d = json.loads(p.read_text(encoding="utf-8"))
        for name in ("zh_3.wav", "zh_5.wav"):
            for seg in d["per_1s_stream"][name]:
                seg["hits"] = list(d["baseline"][name])
        p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        v2, c2 = evaluate(tmp)
        bad = [x["name"] for x in c2 if not x["ok"]]
        checks.append(("neg_framing_tamper_red", v2 == "KWS_FRAMING_FIX_FAIL" and
                       any(n.startswith("framing_loss") for n in bad), "bad=%s" % bad))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    failed = [n for n, ok, _ in checks if not ok]
    for n, ok, d in checks:
        print("%s %s | %s" % ("PASS" if ok else "FAIL", n, d))
    print("SELFTEST %d/%d PASS" % (len(checks) - len(failed), len(checks)))
    return 2 if failed else 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    verdict, checks = evaluate(WS)
    out = {"kind": "KWS_FRAMING_FIX_JUDGE", "verdict": verdict, "n_checks": len(checks),
           "n_pass": sum(1 for c in checks if c["ok"]), "n_fail": sum(1 for c in checks if not c["ok"]),
           "checks": checks,
           "honesty": ("本地滚动解码验证+板上部署≠真人喊话命中；两轮真人窗口仍 0 命中，"
                       "正对照 UNVERIFIED，需带能量诊断的人声复测；未接线到动作；"
                       "ship_verdict=NOT_SHIPPABLE 不变。"),
           "safety": {"board_write": False, "flash": False, "intent": False, "torque": False}}
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if "--out" in sys.argv:
        p = Path(sys.argv[sys.argv.index("--out") + 1])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n", encoding="utf-8")
        print("OUT " + str(p))
    print(text)
    return 0 if verdict == "KWS_FRAMING_FIX_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
