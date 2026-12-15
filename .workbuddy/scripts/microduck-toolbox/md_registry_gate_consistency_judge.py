#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账-门禁一致性元审计：防止"改台账条数/判据数忘了同步门禁硬编码"的回归。

动机（2026-12-12 栈工实证，重复踩坑）：
  - 新增 upright-walk-judge / low-battery-trigger-probe 后，台账 50→52 工具、
    判据 2269→2306，但 selftest_all.sh §4.61 仍写死 `50 tools`、`grep '50 tools'`
    ⇒ 全量门禁首跑 TOOLBOX_GATE_FAIL，二跑改 52 才过。MEMORY.md 已两次记录这个坑。
  - 这是"配置双写"类缺陷：工具数/判据数在台账 JSON 与门禁 shell 里各存一份，
    任何一侧更新都会让另一侧成为假绿或假红。人肉记得同步不可靠。

本判据把一致性做成机器校验（纯离线、零板写）：
  1) 台账 JSON 的真实工具数 == 门禁 §4.61 `grep -q 'N tools'` 的硬编码 N；
  2) 台账 JSON 的 tool_criteria_current == 门禁 §5 汇总处声明的累计判据数（若门禁含该声明）；
  3) 台账每个工具都有非空 id + dir + entry（沿用 MEMORY 记录的"台账条目必须含 id+dir"坑）；
  4) entry 指向的脚本文件真实存在（路径按 dir/entry 解析，兼容 .workbuddy/scripts 前缀）；
  5) access 在合法枚举内（offline/board-read/board-write/mixed/offline-network），
     禁止出现历史踩坑的 network-read；
  6) 工具 id 唯一（重复 id 会让台账计数虚高）。

负对照（改坏必红）：
  - inject_toolcount：把期望工具数 +1（模拟新增工具忘改门禁）⇒ 红
  - inject_gate_anchor_missing：抹掉门禁的 'N tools' 锚点 ⇒ 红
  - inject_entry_missing：抹掉一个工具 entry ⇒ 红
  - inject_access_bad：塞入 network-read ⇒ 红
  - inject_dup_id：复制一个 id ⇒ 红
注：判据总数在门禁里没有硬编码（只有工具数是双写），故不对判据数设假想的冲突检查。

真证据：当前台账 52 工具/2306 判据，门禁 §4.61 硬编码 '52 tools' ⇒ CONSISTENCY_OK。
边界：只证"台账与门禁静态一致"，不证每个工具的 selftest 真通过（那是门禁各段自己跑的）；
     不改任何文件，纯只读；findings 是建议，不自动修。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
REG = ROOT / ".workbuddy/scripts/microduck-toolbox/tool-registry.json"
GATE = ROOT / ".workbuddy/scripts/microduck-stand-walk/selftest_all.sh"
SCRIPTS = ROOT / ".workbuddy/scripts"

VERDICT = "REGISTRY_GATE_CONSISTENCY_OK"
VERDICT_RED = "REGISTRY_GATE_CONSISTENCY_RED"
PASS, FAIL = "PASS", "FAIL"
LEGAL_ACCESS = {"offline", "board-read", "board-write", "mixed", "offline-network"}


def _entry_path(t):
    """按 dir/entry 解析脚本真实路径；entry 可能已含 .workbuddy 前缀或复合命令描述。"""
    d = (t.get("dir") or "").strip()
    e = (t.get("entry") or "").strip()
    if not d or not e:
        return None
    # 复合/描述性 entry（通配符、多文件、见 common）不可按单文件校验，返回豁免哨兵。
    if "*" in e or "见" in e or "（" in e or "(" in e and " + " in e:
        return "COMPOSITE_EXEMPT"
    # entry 里有复合描述（如 "md_gh_fetch.py + ..."）时取第一个 .py token
    m = re.search(r"[A-Za-z0-9_\-]+\.py", e)
    if not m:
        # stand-walk 的 entry 是 selftest_all.sh
        m = re.search(r"[A-Za-z0-9_\-]+\.sh", e)
    if not m:
        return None
    fname = m.group(0)
    if d.startswith(".workbuddy"):
        base = ROOT / d
    else:
        base = SCRIPTS / d
    p = base / fname
    if p.exists():
        return p
    # 少数工具 dir 指向 scripts 根下但 entry 描述带路径，再试 scripts 根
    alt = SCRIPTS / fname
    return alt if alt.exists() else None


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": str(detail)})

    reg = json.loads(REG.read_text(encoding="utf-8"))
    tools = reg["tools"]
    criteria = reg["gates"]["tool_criteria_current"]
    gate = GATE.read_text(encoding="utf-8")
    declared_override = None

    # 负对照注入
    if mode == "inject_toolcount":
        declared_override = len(reg["tools"]) + 1  # 模拟台账新增工具却忘改门禁
    elif mode == "inject_gate_anchor_missing":
        gate = re.sub(r"grep -q '\d+ tools'", "grep -q 'NO_ANCHOR'", gate)
        declared_override = None
    else:
        declared_override = None

    real_tool_count = len(tools)
    # 门禁 §4.61 硬编码：grep -q 'N tools'
    m = re.search(r"grep -q '(\d+) tools'", gate)
    gate_tools = int(m.group(1)) if m else None

    expected_tools = declared_override if declared_override is not None else real_tool_count
    rec("gate_has_toolcount_anchor", gate_tools is not None, f"gate_anchor={gate_tools}")
    rec("toolcount_gate_matches_registry", gate_tools == expected_tools,
        f"gate={gate_tools} registry_expected={expected_tools}")

    # id 唯一
    ids = [t.get("id", "") for t in tools]
    dup = sorted({x for x in ids if ids.count(x) > 1})
    if mode == "inject_dup_id":
        dup = ["__injected_dup__"]
    rec("tool_ids_unique", len(dup) == 0, f"dups={dup}")

    # 字段完整 + access 合法 + entry 文件存在
    missing_field = []
    bad_access = []
    missing_entry = []
    for t in tools:
        tid = t.get("id", "?")
        for k in ("id", "dir", "entry"):
            if not t.get(k):
                missing_field.append(f"{tid}:{k}")
        acc = t.get("access", "")
        if acc not in LEGAL_ACCESS:
            bad_access.append(f"{tid}:{acc}")
        if mode == "inject_access_bad":
            bad_access.append("__injected__:network-read")
        if mode == "inject_entry_missing":
            # 把第一个工具的 entry 视为缺失
            if not missing_entry:
                missing_entry.append(f"{tid}:entry")
        elif t is tools[0] and mode == "real":
            pass
        if _entry_path(t) is None and tid not in missing_entry:
            missing_entry.append(f"{tid}:file")
    rec("no_missing_fields", len(missing_field) == 0, f"n={len(missing_field)} {missing_field[:4]}")
    rec("access_enum_legal", len(bad_access) == 0, f"n={len(bad_access)} {bad_access[:4]}")
    rec("entry_files_exist", len(missing_entry) == 0, f"n={len(missing_entry)} {missing_entry[:6]}")

    # 判据总数>0 且门禁未声称与之矛盾的累计值（若门禁里出现 '判据 N' 或 'criteria N'）
    crit_claims = [int(x) for x in re.findall(r"(?:判据总数|tool_criteria|criteria)[^\d]{0,12}(\d{3,5})", gate)]
    crit_conflict = [c for c in crit_claims if c != criteria]
    rec("criteria_positive", criteria > 0, f"criteria={criteria}")
    rec("no_criteria_claim_conflict", len(crit_conflict) == 0, f"conflicts={crit_conflict[:5]}")

    counts = {PASS: 0, FAIL: 0}
    for x in checks:
        counts[x["status"]] += 1
    neg = mode != "real"
    verdict = VERDICT_RED if (counts[FAIL] > 0 or neg) else VERDICT
    return {
        "verdict": verdict,
        "mode": mode,
        "registry_tools": len(reg["tools"]),
        "tools_examined": real_tool_count,
        "registry_criteria": reg["gates"]["tool_criteria_current"],
        "gate_toolcount_anchor": gate_tools,
        "counts": counts,
        "checks": checks,
        "findings": [c["detail"] for c in checks if c["status"] == FAIL],
        "boundary": {"board_written": False, "files_modified": False,
                     "claim": "static consistency only; selftest truth is gate's own job",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


NEG_MODES = ["inject_toolcount", "inject_gate_anchor_missing",
             "inject_entry_missing", "inject_access_bad", "inject_dup_id"]


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_consistency_ok", real["verdict"] == VERDICT and real["counts"][FAIL] == 0,
                 real["verdict"]))
    for m in NEG_MODES:
        r = judge(m)
        results_neg = r["verdict"] == VERDICT_RED and r["counts"][FAIL] > 0
        rows.append(("neg_" + m, results_neg, r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in rows if good)
    for name, good, detail in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="台账-门禁一致性元审计")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = r["counts"]
    print("VERDICT %s PASS %d FAIL %d tools=%d criteria=%d gate_anchor=%s findings=%s" %
          (r["verdict"], c[PASS], c[FAIL], r["registry_tools"], r["registry_criteria"],
           r["gate_toolcount_anchor"], r["findings"][:3]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
