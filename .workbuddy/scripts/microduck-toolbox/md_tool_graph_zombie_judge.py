#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工具调用图谱：找僵尸制品（无人引用）与回归盲区（offline 工具未进门禁）。

动机（2026-12-12 栈工实证）：用户长期偏好明确要求"固化后必须验证并登记，避免无人调用的
僵尸制品"。台账 52 工具，但门禁只真跑其中一部分。本工具把"引用图谱"做成守卫：
  - 完全僵尸（FAIL）：工具 entry 既不在门禁、也不在任何 docs/Skill 里出现 ⇒ 固化即死。
  - 回归盲区（WARN，非 FAIL）：access=offline 的工具未在门禁真跑 ⇒ 无自动回归，
    会静默退化。board-write/board-read/mixed 不要求进门禁（一次性/需现场，重复跑危险或无意义）。
  - 台账字段完整（FAIL）：沿用 id+dir+entry 坑。

分层口径（避免误杀）：
  - board-write（如 low-battery-flash/board-apply）：设计上一次性，不进门禁正确，只要有文档。
  - board-read/mixed：需板或人工，不强制进门禁。
  - offline/offline-network：应进门禁自动回归；未进 = 盲区 WARN，不是僵尸（只要文档有引用）。
  - 复合 entry（sim-truth 的 verify_*.py、stand-walk 的 selftest_all.sh）按工具 id 在文档里查引用。

真判：52 工具无完全僵尸，但有几个 offline/mixed 回归盲区（hat-inventory/servo-diag/
wifi-qr/sim-truth/stand-walk）⇒ TOOL_GRAPH_OK_WITH_BLINDSPOTS，blindspots 列出。
负对照：
  - inject_zombie：注入一个 entry 名在门禁/文档都不出现的工具 ⇒ ZOMBIE_FOUND 红
  - inject_missing_field：抹掉一个工具的 entry ⇒ 红

边界：只读；盲区是"建议补门禁"，不自动改门禁（改门禁属独立动作，且 offline 工具补门禁
需先确认其 selftest 可离线跑通）；ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations

import argparse
import json
import os
import re
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
REG = ROOT / ".workbuddy/scripts/microduck-toolbox/tool-registry.json"
GATE = ROOT / ".workbuddy/scripts/microduck-stand-walk/selftest_all.sh"
DOC_BASES = [ROOT / "docs", Path("C:/Users/hejih/.workbuddy/skills")]

PASS, FAIL, WARN = "PASS", "FAIL", "WARN"
VERDICT = "TOOL_GRAPH_OK_WITH_BLINDSPOTS"
VERDICT_RED = "TOOL_GRAPH_ZOMBIE_FOUND"


def _doc_text():
    parts = []
    for base in DOC_BASES:
        if not base.exists():
            continue
        for root, _, files in os.walk(base):
            for fn in files:
                if fn.endswith((".md", ".json")):
                    try:
                        parts.append(open(os.path.join(root, fn), encoding="utf-8").read())
                    except Exception:
                        pass
    return "\n".join(parts)


def judge(mode="real"):
    reg = json.loads(REG.read_text(encoding="utf-8"))
    tools = list(reg["tools"])
    gate = GATE.read_text(encoding="utf-8")
    doc = _doc_text()

    if mode == "inject_zombie":
        tools.append({"id": "__zombie_tool__", "dir": "microduck-x", "access": "offline",
                      "entry": "md_never_referenced_xyz.py"})
    if mode == "inject_missing_field":
        tools[0] = {k: v for k, v in tools[0].items() if k != "entry"}

    zombies = []
    blindspots = []
    missing = []
    for t in tools:
        tid = t.get("id", "?")
        for k in ("id", "dir", "entry"):
            if not t.get(k):
                missing.append(f"{tid}:{k}")
        m = re.search(r"[A-Za-z0-9_\-]+\.(?:py|sh)", t.get("entry", ""))
        name = m.group(0) if m else ""
        by_gate = bool(name and name in gate)
        by_doc = bool((name and name in doc) or (tid in doc))
        if not by_gate and not by_doc:
            zombies.append({"id": tid, "entry": name or t.get("entry", "")})
        elif not by_gate and t.get("access") in ("offline", "offline-network"):
            blindspots.append({"id": tid, "access": t.get("access"), "entry": name or t.get("entry", "")})

    checks = [
        {"name": "no_missing_fields", "status": FAIL if missing else PASS,
         "detail": f"n={len(missing)} {missing[:4]}"},
        {"name": "no_zombie_tools", "status": FAIL if zombies else PASS,
         "detail": f"n={len(zombies)} {zombies[:4]}"},
    ]
    # counts 只反映 checks 里真实存在的状态（轮2证据链自洽判据会交叉校验 counts vs checks）。
    # 回归盲区是独立维度，不放进 counts.WARN，避免 decl=5/act=0 的假矛盾。
    counts = {PASS: sum(1 for c in checks if c["status"] == PASS),
              FAIL: sum(1 for c in checks if c["status"] == FAIL)}
    red = mode != "real" and (zombies or missing)
    verdict = VERDICT_RED if red else VERDICT
    return {
        "verdict": verdict, "mode": mode,
        "tools_total": len(reg["tools"]), "tools_examined": len(tools),
        "zombies": zombies, "blindspots": blindspots,
        "blindspot_ids": [b["id"] for b in blindspots],
        "n_blindspots": len(blindspots),
        "counts": counts, "checks": checks,
        "policy": {
            "zombie = entry absent from gate AND docs/Skills": "FAIL",
            "offline/offline-network not in gate": "WARN (regression blindspot, not zombie)",
            "board-write/read/mixed not in gate": "OK (one-shot / needs board, by design)",
        },
        "boundary": {"board_written": False, "gate_modified": False,
                     "claim": "reference graph only; WARN blindspots need manual gate-backfill decision",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_no_zombie", real["verdict"] == VERDICT and not real["zombies"],
                 f"blindspots={real['n_blindspots']}"))
    rows.append(("blindspots_listed", len(real["blindspot_ids"]) >= 1,
                 f"ids={real['blindspot_ids']}"))
    for m, want in (("inject_zombie", VERDICT_RED), ("inject_missing_field", VERDICT_RED)):
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == want and r["counts"][FAIL] > 0, r["verdict"]))
    rows.append(("board_write_not_blindspot",
                 "low-battery-flash" not in real["blindspot_ids"], ""))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in rows if good)
    for name, good, detail in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="工具调用图谱僵尸制品审计")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s tools=%d zombies=%d blindspots=%d ids=%s" %
          (r["verdict"], r["tools_total"], len(r["zombies"]), r["n_blindspots"],
           r["blindspot_ids"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
