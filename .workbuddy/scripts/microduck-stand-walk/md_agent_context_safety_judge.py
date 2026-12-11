#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agent 上下文最小面 + 工具安全护栏开源对照审计（离线，零板写）。

一手来源（逐字落盘，URL + 查证日期 2026-12-06 + sha256 见 SOURCE_META）：
  - Anthropic《Effective context engineering for AI agents》2025-09-29
    https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
  - LangGraph Interrupts（官方文档）
    https://docs.langchain.com/oss/python/langgraph/interrupts
  - MCP Specification 2025-06-18 Server Tools
    https://modelcontextprotocol.io/specification/2025-06-18/server/tools
  - OpenAI Agents SDK Guardrails（落盘为 JS 骨架，无实质判据句 => UNVERIFIED，不判缺失）

对照对象：.workbuddy/scripts/microduck-audit-cli/md_audit_cli.py 的 --ai-context 控制面。
分层：AUDIT / SAME / DIFFERENT / ENHANCEMENT / OUR_STRENGTH / BOARD。
铁律：UNVERIFIED≠PASS、COLLECTED≠PASS、Absent fields are not evidence；
      WebFetch 摘要不可作锚，判据只认逐字落盘文件；负对照必红、改坏必红。
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
EVID = WORKSPACE / ".workbuddy" / "evidence"
SRC = EVID / "agent-context-sources"
CLI = WORKSPACE / ".workbuddy" / "scripts" / "microduck-audit-cli" / "md_audit_cli.py"
BOARD = EVID / "rpc-capability-20261204" / "ai-intent-surface.json"
CTX = EVID / "ai-context-plan-only.json"

SOURCE_META = {
    "anthropic": {
        "url": "https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents",
        "date": "2025-09-29", "file": "anthropic.txt", "sha256_head": "92d32a313ccc",
        "raw": "anthropic-context-engineering-20250929.html",
    },
    "langgraph": {
        "url": "https://docs.langchain.com/oss/python/langgraph/interrupts",
        "date": "2026-12-06", "file": "langgraph.txt", "sha256_head": "5adbd74aa2f4",
        "raw": "langgraph-interrupts.html",
    },
    "mcp": {
        "url": "https://modelcontextprotocol.io/specification/2025-06-18/server/tools",
        "date": "2025-06-18", "file": "mcp-spec-tools-20250618.txt", "sha256_head": "491164d791c0",
        "raw": "../mcp-spec-tools-raw.html",
    },
    "openai": {
        "url": "https://openai.github.io/openai-agents-python/guardrails/",
        "date": "2026-12-06", "file": "openai.txt", "sha256_head": "cb623359dbe7",
        "raw": "openai-agents-guardrails.html",
    },
}

# 逐字锚（取自落盘 txt，非 WebFetch 摘要）
A_SMALL = "finding the smallest possible set of high-signal tokens"
A_TOKENEFF = "returning information that is token efficient"
A_JIT = "maintain lightweight identifiers (file paths, stored queries, web links, etc.)"
A_JIT_USE = "use these references to dynamically load data into context at runtime using tools"
A_TS = "timestamps all provide important signals"
A_ATTN = "Every new token introduced depletes this budget by some amount"
L_APPROVE = "pause before a critical action and ask for approval"
L_WAIT = "waits indefinitely until you resume execution"
L_RESUME = "Command(resume=...)"
L_CKPT = "the checkpointer writes the exact graph state so you can resume later"
M_CONTROL = "Tools in MCP are designed to be model-controlled"
# 真源逐字：这两句在落盘文本中跨行（见 pitfalls #1，禁止简化为单行）
M_UNTRUST = "clients MUST consider\ntool annotations to be untrusted unless they come from trusted servers"
M_HITL = "there SHOULD always\nbe a human in the loop with the ability to deny tool invocations"
O_TOKBUD = "len(ctx_text) <= 1200"
O_FORBIDDEN = "FORBIDDEN_TOKENS"
O_HUMANPOSE = "fold 0x0B re-zero (human pose)"
O_FRESH = "wait bus fresh before any calibration"
O_NEXTGUARD = "ai_context_next_tracks_fresh"
O_OPENGUARD = "ai_context_gate_open_still_dryrun"
O_DENYGUARD = "registry_no_board_write_tokens"
O_MODE = "PLAN_ONLY_NO_BOARD_WRITE"
O_GROUND = '"ground": "offline_evidence"'
B_SAFE = '"safe_to_actuate": false'
B_HOMED = '"homed": false'
C_GROUND = '"ground": "offline_evidence"'
C_ASOF = '"asof"'


def has(text, needle):
    return needle in (text or "")


def sha_head(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:12]


def anchors_ok():
    """判据锚完整性：四个落盘 txt 的 sha256 前 12 位必须与 SOURCE_META 一致。"""
    out = {}
    for key, meta in SOURCE_META.items():
        path = SRC / meta["file"]
        try:
            # 按字节算：Windows 上 read_text 会把 CRLF 归一为 LF，导致 sha 假红
            raw = path.read_bytes()
            out[key] = hashlib.sha256(raw).hexdigest()[:12] == meta["sha256_head"]
        except OSError:
            out[key] = False
    return out


def check_all(probe, anthropic, langgraph, mcp, openai, cli, board, ctx, ac_ok=None):
    ck = []

    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ac = ac_ok if isinstance(ac_ok, dict) else anchors_ok()

    # AUDIT(4)
    add("audit_sources_nonempty",
        all((anthropic, langgraph, mcp, openai, cli, board, ctx)),
        "empty=%s" % [n for n, v in (("anthropic", anthropic), ("langgraph", langgraph),
                                     ("mcp", mcp), ("openai", openai), ("cli", cli),
                                     ("board", board), ("ctx", ctx)) if not v])
    add("audit_anchors_sha_match", all(ac.values()), "ac=%s" % ac)
    add("audit_urls_and_dates_recorded",
        all(v.get("url", "").startswith("https://") and len(v.get("date", "")) == 10
            for v in SOURCE_META.values()),
        "sources=%d" % len(SOURCE_META))
    add("audit_raw_files_exist",
        all((SRC / v["raw"]).is_file() for v in SOURCE_META.values()),
        "missing=%s" % [k for k, v in SOURCE_META.items() if not (SRC / v["raw"]).is_file()])

    # SAME(8)
    add("same_smallest_high_signal",
        has(anthropic, A_SMALL) and has(cli, O_TOKBUD),
        "anthropic token principle + our token budget")
    add("same_token_efficient_tool",
        has(anthropic, A_TOKENEFF) and has(cli, "--ai-context"),
        "tool output must be token efficient")
    add("same_timestamp_signal",
        has(anthropic, A_TS) and has(cli, '"asof": asof'),
        "timestamps are important signals + our asof")
    add("same_human_approval_gate",
        has(langgraph, L_APPROVE) and has(cli, O_MODE),
        "pause before critical action + plan-only")
    add("same_model_controlled",
        has(mcp, M_CONTROL) and has(cli, O_FORBIDDEN),
        "MCP tools model-controlled + our write-token denylist")
    add("same_annotations_untrusted",
        has(mcp, M_UNTRUST) and has(cli, O_DENYGUARD),
        "annotations untrusted + our forced contract check")
    add("same_human_in_loop",
        has(mcp, M_HITL) and has(cli, O_HUMANPOSE),
        "human in the loop + human pose step")
    add("same_attention_budget",
        has(anthropic, A_ATTN) and has(cli, O_TOKBUD),
        "finite attention budget + bounded tokens")

    # DIFFERENT(2)
    add("different_persistent_resume_not_missing",
        has(langgraph, L_WAIT) and has(langgraph, L_CKPT) and has(langgraph, L_RESUME)
        and not has(cli, "Command(resume"),
        "LangGraph durable resume is framework design, not our missing safety gate")
    add("different_jit_reference_paradigm",
        has(anthropic, A_JIT) and has(anthropic, A_JIT_USE),
        "just-in-time identifiers paradigm documented (see ENHANCEMENT)")

    # ENHANCEMENT(2)
    add("enhancement_snapshot_has_no_evidence_ref",
        has(anthropic, A_JIT_USE) and not has(ctx, '"ref"'),
        "our snapshot carries result not ref; can add just-in-time ref")
    add("enhancement_openai_unverified_not_missing",
        has(openai, "Guardrails - OpenAI Agents SDK") and not has(openai, "deterministic"),
        "OpenAI page landed as JS shell; UNVERIFIED, not judged MISSING")

    # OUR_STRENGTH(3)
    add("strength_write_token_denylist",
        has(cli, O_FORBIDDEN) and has(cli, "robot.enable") and has(cli, 'toggle\\":true'),
        "forced denylist stronger than trusting annotations")
    add("strength_dynamic_next_negative",
        has(cli, O_FRESH) and has(cli, O_NEXTGUARD),
        "next tracks blockers with negative control")
    add("strength_gate_open_still_dryrun",
        has(cli, O_OPENGUARD),
        "even gate-open must stay plan-only")

    # BOARD(3)
    add("board_gate_closed",
        has(board, B_SAFE) and has(board, B_HOMED),
        "offline board evidence: gate closed")
    add("board_offline_ground_labeled",
        has(ctx, C_GROUND) and has(ctx, C_ASOF),
        "snapshot declares offline ground + asof")
    add("board_absent_live_field_not_evidence",
        not has(ctx, '"live"'),
        "absence of live field is not evidence board unreachable/reachable")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    layers = {"AUDIT": 4, "SAME": 8, "DIFFERENT": 2,
              "ENHANCEMENT": 2, "OUR_STRENGTH": 3, "BOARD": 3}
    n_pass = len(ck) - len(failed)
    verdict = "AGENT_CONTEXT_SAFETY_AUDIT_OK" if not failed else "AGENT_CONTEXT_SAFETY_AUDIT_FAIL"
    if sum(layers.values()) != len(ck):
        verdict = "AGENT_CONTEXT_LAYER_COUNT_BUG"
    return {"verdict": verdict, "n_pass": n_pass, "n_fail": len(failed),
            "layers": layers, "checks": ck}


def _selftest_texts():
    # 逐字照抄落盘原文（禁止简化措辞，否则自匹配假绿）
    anthropic = (
        "Given that LLMs are constrained by a finite attention budget, good context engineering "
        "means finding the smallest possible set of high-signal tokens that maximize the "
        "likelihood of some desired outcome.\n"
        "Because tools define the contract between agents and their information/action space, "
        "it’s extremely important that tools promote efficiency, both by returning information "
        "that is token efficient and by encouraging efficient agent behaviors.\n"
        "We increasingly see teams augmenting these retrieval systems with “just in time” "
        "context strategies. Rather than pre-processing all relevant data up front, agents built "
        "with the “just in time” approach maintain lightweight identifiers (file paths, stored "
        "queries, web links, etc.) and use these references to dynamically load data into context "
        "at runtime using tools.\n"
        "Folder hierarchies, naming conventions, and timestamps all provide important signals "
        "that help both humans and agents understand how and when to utilize information.\n"
        "Every new token introduced depletes this budget by some amount, increasing the need to "
        "carefully curate the tokens available to the LLM.\n"
    )
    langgraph = (
        "One of the most common uses of interrupts is to pause before a critical action and ask "
        "for approval.\n"
        "When an interrupt is triggered, LangGraph saves the graph state using its persistence "
        "layer and waits indefinitely until you resume execution.\n"
        "Command(resume=...) returns that value here\n"
        "the checkpointer writes the exact graph state so you can resume later, even when in an "
        "error state.\n"
    )
    mcp = (
        "Tools in MCP are designed to be model-controlled, meaning that the language model can "
        "discover and invoke tools automatically based on its contextual understanding and the "
        "user’s prompts.\n"
        "For trust & safety and security, clients MUST consider\n"
        "tool annotations to be untrusted unless they come from trusted servers.\n"
        "For trust & safety and security, there SHOULD always\n"
        "be a human in the loop with the ability to deny tool invocations.\n"
    )
    openai = 'Guardrails - OpenAI Agents SDK  :root{--md-text-font:"Roboto"}'
    cli = (
        'FORBIDDEN_TOKENS = ("--write", "--apply", "robot.enable", "set_torque", "toggle\\":true")\n'
        'add("ai_context_token_budget", len(ctx_text) <= 1200)\n'
        'add("registry_no_board_write_tokens", not hits)\n'
        '"mode": "PLAN_ONLY_NO_BOARD_WRITE",\n'
        '"asof": asof,\n'
        '"ground": "offline_evidence",\n'
        'nxt.append("fold 0x0B re-zero (human pose)")\n'
        'nxt.append("wait bus fresh before any calibration")\n'
        'add("ai_context_next_tracks_fresh", ...)\n'
        'add("ai_context_gate_open_still_dryrun", ...)\n'
        '"--ai-context", action="store_true",\n'
    )
    board = '{"gate_after_probe": {"safe_to_actuate": false, "homed": false}}'
    ctx = '{"ground": "offline_evidence", "asof": "2026-12-05", "v": 2}'
    return anthropic, langgraph, mcp, openai, cli, board, ctx


def selftest():
    a, l, m, o, c, b, x = _selftest_texts()
    base_ac = {k: True for k in SOURCE_META}
    results = []

    def run(**kw):
        vals = dict(anthropic=a, langgraph=l, mcp=m, openai=o, cli=c, board=b, ctx=x,
                    ac_ok=base_ac)
        vals.update(kw)
        return check_all({"noop": True}, **vals)

    def record(name, ok):
        results.append((name, bool(ok)))

    r0 = run()
    record("base_ok", r0["n_fail"] == 0 and sum(r0["layers"].values()) == r0["n_pass"])

    bad = a.replace(A_SMALL, "TAMPERED")
    assert bad != a
    r = run(anthropic=bad)
    record("neg_smallest_high_signal",
           any(q["name"] == "same_smallest_high_signal" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = m.replace(M_CONTROL, "TAMPERED")
    assert bad != m
    r = run(mcp=bad)
    record("neg_model_controlled",
           any(q["name"] == "same_model_controlled" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = l.replace(L_APPROVE, "TAMPERED")
    assert bad != l
    r = run(langgraph=bad)
    record("neg_human_approval_gate",
           any(q["name"] == "same_human_approval_gate" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = c.replace(O_FORBIDDEN, "TAMPERED_FORBIDDEN")
    assert bad != c
    r = run(cli=bad)
    record("neg_write_token_denylist",
           any(q["name"] == "strength_write_token_denylist" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = c.replace(O_FRESH, "TAMPERED")
    assert bad != c
    r = run(cli=bad)
    record("neg_dynamic_next",
           any(q["name"] == "strength_dynamic_next_negative" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = x.replace(C_GROUND, '"ground": "live_board"')
    assert bad != x
    r = run(ctx=bad)
    record("neg_offline_ground",
           any(q["name"] == "board_offline_ground_labeled" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = b.replace(B_SAFE, '"safe_to_actuate": true')
    assert bad != b
    r = run(board=bad)
    record("neg_board_gate",
           any(q["name"] == "board_gate_closed" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad_ac = dict(base_ac); bad_ac["anthropic"] = False
    r = run(ac_ok=bad_ac)
    record("neg_anchor_sha",
           any(q["name"] == "audit_anchors_sha_match" and q["status"] == "FAIL"
               for q in r["checks"]))

    bad = x.replace(C_GROUND, '"live": true, "ground": "offline_evidence"')
    assert bad != x
    r = run(ctx=bad)
    record("neg_absent_live_field",
           any(q["name"] == "board_absent_live_field_not_evidence" and q["status"] == "FAIL"
               for q in r["checks"]))

    n_ok = sum(1 for _, ok in results if ok)
    print("SELFTEST %d/%d ALL_%s" % (n_ok, len(results), "PASS" if n_ok == len(results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--sources-dir", default=str(SRC))
    ap.add_argument("--cli", default=str(CLI))
    ap.add_argument("--board", default=str(BOARD))
    ap.add_argument("--ctx", default=str(CTX))
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    src_dir = Path(args.sources_dir)
    texts = {}
    for key, meta in SOURCE_META.items():
        texts[key] = (src_dir / meta["file"]).read_text(encoding="utf-8")
    ac = anchors_ok()
    result = check_all(
        {"noop": True}, texts["anthropic"], texts["langgraph"], texts["mcp"],
        texts["openai"], Path(args.cli).read_text(encoding="utf-8"),
        Path(args.board).read_text(encoding="utf-8"),
        Path(args.ctx).read_text(encoding="utf-8"), ac_ok=ac)
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = WORKSPACE / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("[evidence] %s" % out)
    print("VERDICT %s PASS %d FAIL %d" %
          (result["verdict"], result["n_pass"], result["n_fail"]))
    for c in result["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if result["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
