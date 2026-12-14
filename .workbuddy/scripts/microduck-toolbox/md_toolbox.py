#!/usr/bin/env python3
"""MicroDuck 统一工具箱 CLI —— 台账单一入口。

把 15 个 microduck-* 工具目录收敛成一条命令：定位工具、给出真实调用命令、
证据路径、只读/写板边界。AI 不再翻 209 份文档。

规范来源（省 token 四形态 + 台账）：
- 脚本=逻辑本体（本文件，--json/--list/--selftest）
- CLI=一句话入口（本文件）
- Skill=~/.workbuddy/skills/microduck-toolbox（触发词+判定规则）
- MCP=mcp_server.py（只读查询，默认不注册）
- 台账=tool-registry.json（机器可读单一索引）

铁律：UNVERIFIED≠PASS；本 CLI 只查询台账，不连板、不发 intent、不写寄存器。
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "tool-registry.json"

ACCESS_RANK = {"offline": 0, "offline-network": 1, "board-read": 2, "mixed": 3, "board-write": 4}


def load_registry(path: Path = REGISTRY) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data


def find_tools(reg: dict, kw: str) -> list[dict]:
    """关键词定位：支持空格分词 AND（每个词都命中才算），兼容原整串子串语义。

    2026-12-14 修正：原实现把整个 kw 当单一子串，AI 用自然语言多词查询
    （如 '标定 SOP 真人'）必返回 0。改为分词 AND，空格/中文逗号皆可分。
    """
    raw = kw.strip().lower()
    if not raw:
        return []
    words = [w for w in raw.replace(",", " ").replace("，", " ").split() if w]
    if not words:
        return []
    hits = []
    for t in reg["tools"]:
        blob = " ".join([
            t["id"], t["dir"], t["name"], " ".join(t.get("triggers", [])),
            t.get("entry", ""), t.get("note", ""),
        ]).lower()
        # 整串命中优先（保留原语义），否则要求每个分词都命中
        if raw in blob or all(w in blob for w in words):
            hits.append(t)
    return hits


def describe(t: dict, brief: bool = False) -> str:
    """brief=True 省掉 note 长文本（AI 只需 cmd/selftest/evidence），节省 token。"""
    lines = [
        "[%s] %s" % (t["id"], t["name"]),
        "  access : %s" % t["access"],
        "  cmd    : %s" % t["cmd"],
        "  selftest: %s" % t.get("selftest", "-"),
    ]
    for k, v in (t.get("common") or {}).items():
        lines.append("  %-9s: %s" % (k, v))
    lines.append("  evidence: %s" % t.get("evidence", "-"))
    if not brief:
        lines.append("  note    : %s" % t.get("note", "-"))
    return "\n".join(lines)


def summarize(reg: dict) -> str:
    tools = reg["tools"]
    by_access = {}
    for t in tools:
        by_access[t["access"]] = by_access.get(t["access"], 0) + 1
    parts = ["%d tools" % len(tools)]
    for k in sorted(by_access, key=lambda x: ACCESS_RANK.get(x, 9)):
        parts.append("%s=%d" % (k, by_access[k]))
    return " / ".join(parts)


# ---------------- selftest (负对照) ----------------
def selftest() -> int:
    reg = load_registry()
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    add("registry_has_v1_schema", reg.get("schema") == "microduck-tool-registry/v1")
    add("registry_has_tools", len(reg.get("tools", [])) >= 10)
    add("all_tools_have_id", all(t.get("id") for t in reg["tools"]))
    add("all_tools_have_cmd", all(t.get("cmd", "").startswith(("$PY", "bash")) for t in reg["tools"]))
    add("all_tools_have_access", all(t.get("access") in ACCESS_RANK for t in reg["tools"]))
    add("all_tools_have_selftest_key", all("selftest" in t for t in reg["tools"]))
    add("all_tools_have_evidence_key", all("evidence" in t for t in reg["tools"]))
    add("find_by_trigger_gate", any(t["id"] == "stable-motion" for t in find_tools(reg, "gate")))
    add("find_by_trigger_wifi", any(t["id"] == "wifi-qr" for t in find_tools(reg, "配网")))
    add("find_by_trigger_ankle", any(t["id"] == "sim-truth" for t in find_tools(reg, "ankle_right")))
    add("find_by_trigger_twin", any(t["id"] == "sim-truth" for t in find_tools(reg, "数字孪生")))
    add("find_by_trigger_bimo", any(t["id"] == "sim-truth" for t in find_tools(reg, "Bimo")))
    add("find_by_trigger_cpg", any(t["id"] == "sim-truth" for t in find_tools(reg, "傅里叶步态")))
    add("find_by_trigger_toddlerbot", any(t["id"] == "sim-truth" for t in find_tools(reg, "ToddlerBot")))
    add("find_by_trigger_fetch", any(t["id"] == "official-fetch" for t in find_tools(reg, "查资料")))
    add("find_by_trigger_codeload", any(t["id"] == "official-fetch" for t in find_tools(reg, "codeload")))
    add("find_by_id", any(t["id"] == "audit-cli" for t in find_tools(reg, "audit-cli")))
    # 多词 AND 定位（2026-12-14）：AI 自然语言查询不扑空
    add("find_multiword_and", any(t["id"] == "kws-field-calibration-sop" for t in find_tools(reg, "标定 SOP 真人")))
    add("find_multiword_comma", any(t["id"] == "kws-field-calibration-sop" for t in find_tools(reg, "标定，SOP，真人")))
    add("find_multiword_nomix_red", not any(t["id"] == "wifi-qr" for t in find_tools(reg, "标定 SOP 真人")))
    # brief 描述省 note
    add("describe_brief_omits_note", "note" not in describe(reg["tools"][0], brief=True))
    add("describe_full_has_note", "note    :" in describe(reg["tools"][0], brief=False))
    add("find_empty_returns_none", find_tools(reg, "") == [])
    add("find_nomatch_returns_none", find_tools(reg, "__no_such_tool__") == [])
    add("board_apply_is_write", next(t for t in reg["tools"] if t["id"] == "board-apply")["access"] == "board-write")
    add("audit_cli_is_offline", next(t for t in reg["tools"] if t["id"] == "audit-cli")["access"] == "offline")
    add("describe_has_cmd", "cmd" in describe(reg["tools"][0]))
    add("summary_nonempty", bool(summarize(reg)))

    # 负对照：改坏台账必须变红
    bad = copy.deepcopy(reg)
    bad["tools"][0]["access"] = "__bogus__"
    add("neg_bad_access_rejected", not all(t.get("access") in ACCESS_RANK for t in bad["tools"]))
    bad2 = copy.deepcopy(reg)
    bad2["tools"][0]["cmd"] = "rm -rf /"
    add("neg_bad_cmd_rejected", not all(t.get("cmd", "").startswith(("$PY", "bash")) for t in bad2["tools"]))
    bad3 = copy.deepcopy(reg)
    bad3["tools"] = []
    add("neg_empty_registry_rejected", not (len(bad3.get("tools", [])) >= 10))

    n_pass = sum(1 for _, ok in checks if ok)
    n_fail = len(checks) - n_pass
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n_pass, len(checks)))
    return 0 if n_fail == 0 else 3


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="MicroDuck 统一工具箱：一条命令定位任意工具")
    ap.add_argument("--list", action="store_true", help="列出全部工具（精简）")
    ap.add_argument("--find", metavar="KW", help="按关键词/触发词定位工具")
    ap.add_argument("--describe", metavar="ID", help="返回某工具的完整调用命令")
    ap.add_argument("--brief", action="store_true", help="describe 省掉 note 长文本（省 token）")
    ap.add_argument("--json", action="store_true", help="结构化输出")
    ap.add_argument("--selftest", action="store_true", help="负对照自检（脱板）")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    reg = load_registry()

    if args.find:
        hits = find_tools(reg, args.find)
        if args.json:
            print(json.dumps({"query": args.find, "n": len(hits),
                              "tools": [t["id"] for t in hits]}, ensure_ascii=False))
        else:
            print("[find] %s -> %d hit(s)" % (args.find, len(hits)))
            for t in hits:
                print("  %-22s %s" % (t["id"], t["name"]))
        return 0 if hits else 2

    if args.describe:
        hit = next((t for t in reg["tools"] if t["id"] == args.describe), None)
        if not hit:
            print("[describe] NOT_FOUND %s" % args.describe)
            return 2
        if args.json:
            obj = dict(hit)
            if args.brief:
                obj.pop("note", None)
            print(json.dumps(obj, ensure_ascii=False, indent=1))
        else:
            print(describe(hit, brief=args.brief))
        return 0

    # default = --list
    if args.json:
        print(json.dumps({"schema": reg["schema"], "summary": summarize(reg),
                          "tools": reg["tools"]}, ensure_ascii=False, indent=1))
    else:
        print("[toolbox] %s" % summarize(reg))
        for t in reg["tools"]:
            print("  %-22s %-10s %s" % (t["id"], t["access"], t["name"]))
        print("[toolbox] 用 --find KW 定位 / --describe ID 看调用命令")
    return 0


if __name__ == "__main__":
    sys.exit(main())
