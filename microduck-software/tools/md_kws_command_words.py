#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""L3 命令词表生成器——单 worker 多关键词同表（官方设计内能力，非分 worker）。

用户 2026-12-19「查资料，按最优的来」。一手查证结论（见 L3 设计文档 §8）：
- sherpa-official KWS 文档（k2-fsa.github.io/sherpa/onnx/kws/index.html，查证 2026-12-19）：
  keywords 文件一行一词，可每词带 `:boosting_score` / `#trigger_threshold`；官方 example
  同一文件放 HELLO WORLD / HI GOOGLE / HEY SIRI 三词——多关键词同表是设计内能力。
- sherpa-onnx 2.0.4 Rust crate（本地 sherpa-crate-probe/sherpa-onnx-2.0.4/src/kws.rs:141-174）：
  `create_stream()` 用配置关键词表、`create_stream_with_keywords()` 可 per-stream 覆盖、
  `decode_multiple_streams()` 一份音频多 stream 并行解码——要隔离唤醒词/命令词无需多进程。
- KWS worker（kws-worker-src/src/main.rs:60-67）把 keywords_file 直接交给 KeywordSpotter，
  行内 `:score #threshold` 由 sherpa 库解析（非 worker 自身），故单 worker 一张表即可承载
  唤醒词 + 命令词的不同灵敏度。
- 板载 mic 走 dsnoop:CARD=aic3104（worker 源码注释：dsnoop 提供 ALSA 多客户端复用）。

⇒ 最优形态 = 单 worker 一张多关键词表 + 命令词专用编排（per-keyword 冷却，见 md_voice_bridge）。
"命令词分 worker" 是伪需求（多进程重复 arecord + 模型，dsnoop 虽可复用但无必要）。

本工具：从 g2p.dict 全拼 + tokens.txt 生成 ppinyin 编码的关键词表，逐 token 校验可解码。
- 拆分算法以现有 keywords.txt 两唤醒词为**正对照锚**（必须能逐字还原 x iǎo y ā...）。
- 负对照：表外词/缺 token 必须编码失败（fail-closed，不吐半截表）。
- 纯离线：不连板、不喂音频、不发 intent、不刷机。生成的表是**待现场标定的准备态**，
  每词阈值是工程初值非一手定值；真人命中率 UNVERIFIED，须按现场 SOP 标定。
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOKENS = ROOT / ".workbuddy/evidence/kws-positive-control-20261213/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/tokens.txt"
G2P = ROOT / ".workbuddy/evidence/kws-model-20261212/modelscope-zh-en-3M/data/lang_phone/g2p.dict"
EXISTING_KW = ROOT / ".workbuddy/evidence/kws-worker-src/keywords.txt"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/l3-command-keywords-20261219.txt"

# ppinyin：声母（多字母优先 zh/ch/sh）| 韵母（带调）。现有唤醒词锚证。
INITIALS = ("zh", "ch", "sh", "b", "p", "m", "f", "d", "t", "n", "l", "g", "k", "h",
            "j", "q", "x", "r", "z", "c", "s", "y", "w")
# 零声母字（a/o/e 起头）直接取韵母；本词表暂无此类，保留结构供扩展。

# 每词 (显示词, 中文原串, boosting score, trigger threshold)。
# 阈值是工程保守初值：唤醒词沿用板上现值 score=1.0/threshold=0.25（worker 默认值，
# 现 keywords.txt 未写行内值即走此默认）；命令词略提高 threshold 抑制误触发，
# 均须现场真人标定，非一手定值。
WORDS = [
    ("小鸭小鸭", "小鸭小鸭", None, None),   # 沿用全局默认
    ("小智同学", "小智同学", None, None),
    ("坐下", "坐下", 1.0, 0.35),
    ("起来", "起来", 1.0, 0.35),
    ("走", "走", 1.0, 0.40),
    ("叫一声", "叫一声", 1.0, 0.30),
]


def load_tokens(path=TOKENS):
    toks = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts:
            toks.add(parts[0])
    return toks


def load_g2p(path=G2P):
    m = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) >= 3 and len(parts[0]) == 1:
            m.setdefault(parts[0], parts[2])  # 字 -> 全拼带调（首音，多音字取首）
    return m


def ppinyin(full, toks):
    """全拼带调 -> ppinyin token 列表；拆不出/缺 token 抛错（fail-closed）。"""
    s = full.strip().lower()
    initial = ""
    for ini in INITIALS:
        if s.startswith(ini):
            initial = ini
            break
    final = s[len(initial):]
    if not final:
        raise ValueError("no final in %r" % full)
    units = ([initial] if initial else []) + [final]
    for u in units:
        if u not in toks:
            raise ValueError("token %r (from %r) absent in tokens.txt" % (u, full))
    return units


def encode_phrase(chars, g2p, toks):
    units = []
    for ch in chars:
        if ch not in g2p:
            raise ValueError("char %r absent in g2p.dict" % ch)
        units.extend(ppinyin(g2p[ch], toks))
    return units


def format_line(label, chars, score, threshold, g2p, toks):
    units = encode_phrase(chars, g2p, toks)
    parts = list(units)
    if score is not None:
        parts.append(":%s" % score)
    if threshold is not None:
        parts.append("#%s" % threshold)
    parts.append("@%s" % label)
    return " ".join(parts)


def selftest():
    checks = []

    def ck(name, ok, desc=""):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    toks = load_tokens()
    g2p = load_g2p()

    # 正对照锚：拆分算法必须逐字还原现有 keywords.txt 两唤醒词（证明 ppinyin 规则正确）
    existing = [l.strip() for l in EXISTING_KW.read_text(encoding="utf-8").splitlines() if l.strip()]
    anchor_words = [l.split("@")[-1] for l in existing]
    for line, word in zip(existing, anchor_words):
        try:
            gen = format_line(word, word, None, None, g2p, toks)
            ck("anchor_%s" % word, gen == line, "期望 %r 实得 %r" % (line, gen))
        except Exception as e:
            ck("anchor_%s" % word, False, str(e))

    # 三词 + 叫一声：每词可编码且逐 token 在表
    for label, chars, sc, th in WORDS:
        try:
            line = format_line(label, chars, sc, th, g2p, toks)
            units = line.split("@")[0].split()
            units = [u for u in units if not u.startswith((":","#"))]
            ck("encodable_%s" % label, all(u in toks for u in units), " ".join(units))
        except Exception as e:
            ck("encodable_%s" % label, False, str(e))

    # 负对照：表外字缺 g2p 必须 fail-closed。注意 g2p.dict 覆盖极广（龘/靐/麤/囧/焱/㙻
    # 全在表），非汉字 emoji 🦆 才稳定 OOV——2026-12-19 实测。
    try:
        encode_phrase("🦆", g2p, toks)
        ck("oov_fail_closed", False, "表外字符竟编码成功")
    except ValueError:
        ck("oov_fail_closed", True)

    # 负对照：伪造缺 token 的拆分必须被拒
    try:
        ppinyin("zuò", set())  # 空 token 表
        ck("missing_token_fail_closed", False)
    except ValueError:
        ck("missing_token_fail_closed", True)

    # 多字母声母优先（zh 不被拆成 z+h）
    ck("initial_zh", ppinyin("zhì", toks) == ["zh", "ì"], str(ppinyin("zhì", toks)))

    ok = sum(1 for c in checks if c["ok"])
    print("SELFTEST %d/%d %s" % (ok, len(checks), "ALL_PASS" if ok == len(checks) else "FAIL"))
    for c in checks:
        if not c["ok"]:
            print("  FAIL %s: %s" % (c["name"], c["desc"]), file=sys.stderr)
    return checks, ok, len(checks)


def build(out):
    toks = load_tokens()
    g2p = load_g2p()
    lines = [format_line(label, chars, sc, th, g2p, toks)
             for label, chars, sc, th in WORDS]
    text = "\r\n".join(lines) + "\r\n"  # 对齐现有 keywords.txt 的 CRLF
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(text.encode("utf-8"))
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    ap.add_argument("--print", action="store_true", help="打印生成的词表到 stdout")
    args = ap.parse_args()

    if args.selftest:
        _, ok, n = selftest()
        return 0 if ok == n else 2

    checks, ok, n = selftest()
    if ok != n:
        print("BUILD ABORT: selftest %d/%d" % (ok, n), file=sys.stderr)
        return 2
    lines = build(Path(args.out))
    if args.print:
        for l in lines:
            print(l)
    evidence = {
        "tool": "md_kws_command_words",
        "verdict": "L3_COMMAND_WORDS_READY" if ok == n else "L3_COMMAND_WORDS_FAIL",
        "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "OFFLINE_PREPARATION",
        "keywords_file": str(Path(args.out).relative_to(ROOT)),
        "words": WORDS,
        "selftest": "%d/%d" % (ok, n),
        "sources": {
            "sherpa_kws_doc": "https://k2-fsa.github.io/sherpa/onnx/kws/index.html (查证 2026-12-19, 多关键词同表+行内:score/#threshold)",
            "sherpa_crate_kws": ".workbuddy/evidence/sherpa-crate-probe/sherpa-onnx-2.0.4/src/kws.rs:141-174 (create_stream_with_keywords/decode_multiple_streams)",
            "g2p": str(G2P.relative_to(ROOT)),
            "tokens": str(TOKENS.relative_to(ROOT)),
            "anchor": str(EXISTING_KW.relative_to(ROOT)),
        },
        "honesty": {
            "thresholds": "score/threshold 为工程保守初值，非一手定值，须按现场 SOP 真人标定",
            "human_hit": "UNVERIFIED（真人喊话命中未测）",
            "board_write": "无（本工具只生成离线词表文件，不刷机）",
            "not_shippable": True,
        },
    }
    ev_path = Path(args.out).with_suffix(".json")
    ev_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("[keywords] %s" % args.out)
    print("[evidence] %s" % ev_path)
    print("[verdict] %s (selftest %d/%d)" % (evidence["verdict"], ok, n))
    return 0


if __name__ == "__main__":
    sys.exit(main())
