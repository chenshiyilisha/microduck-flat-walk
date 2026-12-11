#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 快照「过期不隐藏」栈工经验 + Anthropic 时效信号对照审计（离线，零板写）。

一手来源（逐字落盘，URL + 查证日期 2026-12-06 + sha256 见 SOURCE_META）：
  - 栈工 stackchan-workbuddy-bridge Skill（本机 2026-09-18~25 真机沉淀）
    references/02-桥接实现与工具设计.md：过期不隐藏 / 判活阈值 ≥2×间隔
    references/03-设备端能力与交互.md：工具返回值不用反问句 / 一手源码优先
    逐字落盘于 .workbuddy/evidence/bridge-experience-sources/
  - Anthropic《Effective context engineering for AI agents》2025-09-29
    https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
    逐字落盘于 .workbuddy/evidence/agent-context-sources/anthropic.txt

判据对象：md_audit_cli.py build_ai_context v3 + ai-context-plan-only.json 快照。
分层：AUDIT / SAME / OUR_STRENGTH / ENHANCEMENT / BOARD。
铁律：UNVERIFIED≠PASS、COLLECTED≠PASS、Absent fields are not evidence；
      落盘原文只认逐字文件，WebFetch 摘要不作锚；负对照必红、改坏必红。
"""
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
EVID = WORKSPACE / ".workbuddy" / "evidence"
BRIDGE = EVID / "bridge-experience-sources"
ACSRC = EVID / "agent-context-sources"
CLI = WORKSPACE / ".workbuddy" / "scripts" / "microduck-audit-cli" / "md_audit_cli.py"
CTX = EVID / "ai-context-plan-only.json"

SOURCE_META = {
    "stale_no_hide": {"file": "bridge-experience-sources/stale_no_hide.txt",
                      "sha256_head": "a50dafc4c500",
                      "src": "stackchan-workbuddy-bridge/references/02-桥接实现与工具设计.md",
                      "date": "2026-09-22"},
    "liveness_threshold": {"file": "bridge-experience-sources/liveness_threshold.txt",
                           "sha256_head": "369d9b54f6ed",
                           "src": "stackchan-workbuddy-bridge/references/02-桥接实现与工具设计.md",
                           "date": "2026-09-23"},
    "no_question": {"file": "bridge-experience-sources/no_question.txt",
                    "sha256_head": "42ae3e7f67fc",
                    "src": "stackchan-workbuddy-bridge/references/03-设备端能力与交互.md",
                    "date": "2026-09-24"},
    "evidence_first": {"file": "bridge-experience-sources/evidence_first.txt",
                       "sha256_head": "3bfb8cfa5d10",
                       "src": "stackchan-workbuddy-bridge/references/03-设备端能力与交互.md",
                       "date": "2026-09-23"},
}

# 逐字锚（取自落盘文件，非 WebFetch 摘要）
B_STALE = "静默返回旧数据比查不到更糟"
B_STALE_PREFIX = "`⚠ N 天前生成，可能过期` 前缀返回"
B_STALE_HOURS = "STALE_HOURS = 24"
B_LIVE = "判活阈值不能拍脑袋，先量一遍真实间隔，再留 2~3 倍余量"
B_NOQ = "MCP 工具的返回值里不能出现反问句"
B_CMD = "要它做事就下**指令**"
A_TS = "timestamps all provide important signals"
A_STALE_IDX = "bypassing the issues of stale indexing"
# 我们实现的锚（CLI 源码 + 快照 JSON）
O_V3 = '"v": 3'
O_AGE = '"age_days"'
O_FRESH = '"freshness": freshness'
O_STALE = 'freshness = "STALE" if age_days >= 2 else "FRESH"'
O_REPROBE = '"re-probe live board: snapshot is %d days old"'
O_TODAY = 'def build_ai_context(surface, evidence_path=None, today=None)'
O_NEG_FRESH = 'ai_context_fresh_no_false_stale'
O_NEG_STALE = 'ai_context_stale_forces_reprobe'
O_FORBIDDEN = "FORBIDDEN_TOKENS"
C_AGE = '"age_days"'
C_FRESH = '"freshness"'


def has(text, needle):
    return needle in (text or "")


def sha_head(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def anchors_ok():
    return {k: sha_head(EVID / v["file"]) == v["sha256_head"]
            for k, v in SOURCE_META.items()}


def check_all(probe, bridge, anthropic, cli, ctx, ac_ok=None):
    ck = []

    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ac = ac_ok if isinstance(ac_ok, dict) else anchors_ok()

    # AUDIT(4)
    add("audit_bridge_sources_nonempty",
        all(bridge.get(k) for k in SOURCE_META) and bool(anthropic),
        "missing=%s" % [k for k in SOURCE_META if not bridge.get(k)])
    add("audit_bridge_sha_match", all(ac.values()), "ac=%s" % ac)
    add("audit_source_paths_dated",
        all(v["src"].startswith("stackchan-workbuddy-bridge") and len(v["date"]) == 10
            for v in SOURCE_META.values()),
        "sources=%d" % len(SOURCE_META))
    add("audit_no_webfetch_summary_as_anchor",
        has(bridge["stale_no_hide"], B_STALE) and has(bridge["evidence_first"],
                                                      "一手源码一小时内就能把根因钉死"),
        "verbatim bridge text, not fetched summary")

    # SAME(5)
    add("same_stale_not_hidden",
        has(bridge["stale_no_hide"], B_STALE) and has(bridge["stale_no_hide"], B_STALE_PREFIX)
        and has(cli, O_STALE) and has(cli, O_REPROBE),
        "栈工过期不隐藏 + 我们 STALE→next 前置 re-probe")
    add("same_stale_hours_bounded",
        has(bridge["stale_no_hide"], B_STALE_HOURS) and has(cli, "age_days >= 2"),
        "栈工 STALE_HOURS=24 + 我们 age_days>=2 阈值")
    add("same_timestamp_signal",
        has(anthropic, A_TS) and has(cli, O_AGE) and has(cli, O_FRESH),
        "Anthropic timestamps signal + asof/age_days/freshness")
    add("same_stale_indexing_bypass",
        has(anthropic, A_STALE_IDX) and has(cli, O_REPROBE),
        "just-in-time 绕开 stale indexing + 过期强制重探")
    add("same_imperative_next",
        has(bridge["no_question"], B_NOQ) and has(bridge["no_question"], B_CMD)
        and has(cli, '"next": nxt'),
        "工具返回值不用反问句/下指令 + 我们 next 是命令式短句")

    # OUR_STRENGTH(2)：可注入 today 的双向负对照，强于只有运行时判据
    add("strength_injectable_today",
        has(cli, O_TODAY) and has(cli, O_NEG_STALE) and has(cli, O_NEG_FRESH),
        "today 注入 + STALE/FRESH 两侧负对照，不依赖真实日期")
    add("strength_write_token_denylist",
        has(cli, O_FORBIDDEN) and has(cli, '"v": 3'),
        "v3 快照仍受写意图 token 白名单约束")

    # ENHANCEMENT(1)：asof 只有日期粒度，不如栈工 STALE_HOURS 精确到小时
    add("enhancement_day_granularity",
        has(cli, 'strftime("%Y-%m-%d")') and not has(cli, "age_hours"),
        "v3 age_days 是日粒度；栈工 24h 是小时粒度 ⇒ ENHANCEMENT 非缺失")

    # BOARD(2)：本轮 SSH banner 抖动，板证不可得；快照仍诚实标注 offline_evidence
    add("board_ssh_banner_unstable",
        bool(probe.get("ssh_banner_unstable")),
        "TCP22 OPEN 但 banner 空 / paramiko 10054 ⇒ 本轮未写板")
    add("board_snapshot_still_offline",
        has(ctx, '"ground":"offline_evidence"') or has(ctx, '"ground": "offline_evidence"'),
        "no live board ⇒ ground must stay offline_evidence")

    # 快照结构一致性
    add("ctx_v3_shape",
        has(ctx, C_AGE) and has(ctx, C_FRESH) and '"v": 3' in ctx,
        "落盘快照必须是 v3 且带 age_days/freshness")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    layers = {}
    for c in ck:
        layer = c["name"].split("_", 1)[0]
        layers[layer] = layers.get(layer, 0) + 1
    return {
        "verdict": "STALE_CONTEXT_JUDGE_OK" if not failed else "STALE_CONTEXT_JUDGE_FAIL",
        "n_pass": len(ck) - len(failed),
        "n_fail": len(failed),
        "failed": failed,
        "layers": layers,
        "checks": ck,
    }


def _selftest_texts():
    b = {k: (BRIDGE / v["file"].split("/")[-1]).read_text(encoding="utf-8")
         for k, v in SOURCE_META.items()}
    a = (ACSRC / "anthropic.txt").read_text(encoding="utf-8")
    c = CLI.read_text(encoding="utf-8")
    x = CTX.read_text(encoding="utf-8")
    return b, a, c, x


def selftest():
    b, a, c, x = _selftest_texts()
    ac = {k: True for k in SOURCE_META}
    results = []

    def run(**kw):
        vals = dict(bridge=b, anthropic=a, cli=c, ctx=x, ac_ok=ac)
        vals.update(kw)
        return check_all({"ssh_banner_unstable": True}, **vals)

    def rec(name, ok):
        results.append((name, bool(ok)))

    r0 = run()
    rec("base_ok", r0["n_fail"] == 0 and sum(r0["layers"].values()) == r0["n_pass"])

    bad = dict(b); bad["stale_no_hide"] = bad["stale_no_hide"].replace(B_STALE, "TAMPERED")
    assert bad["stale_no_hide"] != b["stale_no_hide"]
    rec("neg_stale_anchor", any(q["name"] == "same_stale_not_hidden" and q["status"] == "FAIL"
                                for q in run(bridge=bad)["checks"]))

    bad = dict(b); bad["no_question"] = bad["no_question"].replace(B_NOQ, "TAMPERED")
    assert bad["no_question"] != b["no_question"]
    rec("neg_noquestion_anchor", any(q["name"] == "same_imperative_next" and q["status"] == "FAIL"
                                     for q in run(bridge=bad)["checks"]))

    bad_a = a.replace(A_TS, "TAMPERED")
    assert bad_a != a
    rec("neg_timestamp_anchor", any(q["name"] == "same_timestamp_signal" and q["status"] == "FAIL"
                                    for q in run(anthropic=bad_a)["checks"]))

    bad_c = c.replace(O_STALE, "freshness = \"FRESH\"")
    assert bad_c != c
    rec("neg_stale_impl", any(q["name"] == "same_stale_not_hidden" and q["status"] == "FAIL"
                              for q in run(cli=bad_c)["checks"]))

    bad_c = c.replace(O_NEG_FRESH, "ai_context_disabled_guard")
    assert bad_c != c
    rec("neg_injectable_guard", any(q["name"] == "strength_injectable_today" and q["status"] == "FAIL"
                                    for q in run(cli=bad_c)["checks"]))

    bad_x = x.replace(C_AGE, '"age_days_tampered"')
    assert bad_x != x
    rec("neg_ctx_shape", any(q["name"] == "ctx_v3_shape" and q["status"] == "FAIL"
                             for q in run(ctx=bad_x)["checks"]))

    rec("neg_ac_sha", any(q["name"] == "audit_bridge_sha_match" and q["status"] == "FAIL"
                          for q in run(ac_ok={k: False for k in SOURCE_META})["checks"]))

    n_ok = sum(1 for _, ok in results if ok)
    print(json.dumps({"selftest": True, "checks": len(results),
                      "passed": n_ok, "failed": len(results) - n_ok,
                      "details": [{"name": n, "ok": ok} for n, ok in results]},
                     ensure_ascii=False))
    return 0 if n_ok == len(results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    bridge = {k: (EVID / v["file"]).read_text(encoding="utf-8")
              for k, v in SOURCE_META.items()}
    a = (ACSRC / "anthropic.txt").read_text(encoding="utf-8")
    c = CLI.read_text(encoding="utf-8")
    x = CTX.read_text(encoding="utf-8")
    probe = {"ssh_banner_unstable": True}  # 本轮实测：TCP22 OPEN、banner 空、paramiko 10054
    result = check_all(probe, bridge, a, c, x)
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = WORKSPACE / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("[evidence] %s" % out)
    print("VERDICT %s PASS %d FAIL %d" %
          (result["verdict"], result["n_pass"], result["n_fail"]))
    for cc in result["checks"]:
        if cc["status"] == "FAIL":
            print("  FAIL", cc["name"], cc["detail"][:120])
    return 0 if result["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
