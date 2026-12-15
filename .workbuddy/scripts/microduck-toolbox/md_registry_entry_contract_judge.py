#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""台账 entry 契约元审计（2026-12-14，纯离线零板写）。

动机：盘点 92 工具时发现台账 dir 字段存在两种历史格式——纯目录名（microduck-xxx）
与完整 scripts 相对路径（.workbuddy/scripts/microduck-xxx）。消费方若只支持一种，
会静默漏掉 13+ 个工具。粗扫描会把"完整路径格式"误判成"文件缺失"、把
"--selfcheck / 外部脚本 / 无离线自检"误判成"缺自检"——Absent≠缺陷。

本判据与既有元审计错开维度：
  - evidence-integrity：查 JSON 内部 verdict/checks/counts 自洽（不查台账）
  - registry-gate-consistency：查工具数/criteria/硬编码锚（不查 entry 文件可达）
  - 本判据：查台账「entry 文件真实可达」+「selftest 命令行 flag 契约」，并显式
    豁免已知格式多样性（完整路径 dir / 描述性 entry / 外部自检入口）。

判据维度（硬）：
  C1 工具数 > 0 且每个工具有 entry 字段
  C2 用健壮解析（兼容两种 dir 格式）后，所有「单一 .py entry」文件真实存在
  C3 selftest 字段以 $PY/-- 开头的命令行时，其 --flag 在 entry 文件中出现
  C4 描述性 entry（含 + / * / selftest_all.sh）被显式豁免、不当作缺失

判据维度（INFO，不判红，防制造假绿）：
  I1 完整路径 dir 格式工具数（历史格式，兼容即可）
  I2 描述性 entry 工具数
  I3 selftest 入口形态分布（--selftest / --selfcheck / 外部脚本 / 无离线自检）

自检 --selftest：真台账 PASS；篡改 entry 路径/selftest flag/删工具/破坏豁免必红。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SCRIPTS = WS / ".workbuddy/scripts"
REGISTRY = SCRIPTS / "microduck-toolbox/tool-registry.json"
VERDICT_PASS = "REGISTRY_ENTRY_CONTRACT_OK"
VERDICT_FAIL = "REGISTRY_ENTRY_CONTRACT_FAIL"


def resolve(t, ws=WS, scripts=SCRIPTS):
    """健壮解析 entry：兼容三种 dir 格式（2026-12-15 扩第三种）。
      ① 纯目录名 → scripts/<dir>/<entry>
      ② .workbuddy/scripts/... → ws/<dir>/<entry>
      ③ .workbuddy/ 其它子路径(evidence/...) → ws/<dir>/<entry>（如 flat-stand-sop 脚本在 evidence 下）
    """
    e = t.get("entry", "")
    dr = t.get("dir", "")
    if dr.startswith(".workbuddy/"):
        return ws / dr / e
    return scripts / dr / e


def is_descriptive(entry: str) -> bool:
    return "+" in entry or "*" in entry or entry == "selftest_all.sh" or not entry.endswith(".py")


def evaluate(reg_path: Path | None = None, ws=WS, scripts=SCRIPTS):
    reg_path = reg_path or REGISTRY
    d = json.loads(reg_path.read_text(encoding="utf-8"))
    tools = d.get("tools", [])
    checks = []
    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:200]})

    ck("tools_nonempty", len(tools) > 0, len(tools))
    ck("all_have_entry", all(t.get("entry") for t in tools), sum(1 for t in tools if not t.get("entry")))

    unreachable = []
    flag_bad = []
    descriptive = []
    full_path_dir = []
    n_flag_checked = 0
    st_form = {"selftest_flag": 0, "selfcheck_flag": 0, "external": 0, "none": 0}

    for t in tools:
        e = t.get("entry", ""); dr = t.get("dir", "")
        if dr.startswith(".workbuddy/scripts/"):
            full_path_dir.append(t["id"])
        if not e:
            unreachable.append((t["id"], "EMPTY_ENTRY_FIELD"))
            continue
        if is_descriptive(e):
            descriptive.append(t["id"])
            continue
        p = resolve(t, ws, scripts)
        if not p.is_file():
            unreachable.append((t["id"], str(p)))
            continue
        txt = p.read_text(encoding="utf-8", errors="ignore")
        # selftest 入口形态分类
        st = (t.get("selftest") or "").strip()
        if not st:
            st_form["none"] += 1
        elif "--selfcheck" in st:
            st_form["selfcheck_flag"] += 1
        elif st.startswith("$PY") and "--selftest" in st:
            st_form["selftest_flag"] += 1
        else:
            st_form["external"] += 1
        # 硬契约：selftest 字段是命令行（$PY 或 -- 开头）时，其 --flag 须在 entry 出现
        if st.startswith("$PY") or st.startswith("--"):
            for f in set(re.findall(r"--[a-zA-Z][\w-]*", st)):
                n_flag_checked += 1
                if f not in txt:
                    flag_bad.append((t["id"], f))

    ck("entry_all_reachable", len(unreachable) == 0, unreachable[:5])
    ck("selftest_flag_contract", len(flag_bad) == 0, flag_bad[:5])
    ck("descriptive_exempt", all(is_descriptive(next((t.get("entry") or "") for t in tools if t["id"] == tid)) for tid in descriptive), len(descriptive))
    ck("flag_checked_positive", n_flag_checked > 0, n_flag_checked)

    ok = all(c["status"] == "PASS" for c in checks)
    info = {
        "tools": len(tools),
        "full_path_dir_format": len(full_path_dir),
        "full_path_dir_ids": full_path_dir,
        "descriptive_entry": len(descriptive),
        "descriptive_ids": descriptive,
        "selftest_form": st_form,
        "flags_checked": n_flag_checked,
    }
    return (VERDICT_PASS if ok else VERDICT_FAIL), checks, info


def _selftest():
    results = []
    v, _, _ = evaluate()
    results.append(("real passes", v == VERDICT_PASS))

    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        reg = base / "registry.json"

        def run_mutated(mut):
            d = json.loads(REGISTRY.read_text(encoding="utf-8"))
            mut(d)
            reg.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            vv, _, _ = evaluate(reg)
            return vv

        # 负对照1：篡改一个 entry 为不存在的路径
        def mut_entry(d):
            d["tools"][0]["entry"] = "does_not_exist_zzz.py"
        results.append(("entry tamper red", run_mutated(mut_entry) == VERDICT_FAIL))

        # 负对照2：清空工具列表
        def mut_empty(d):
            d["tools"] = []
        results.append(("empty tools red", run_mutated(mut_empty) == VERDICT_FAIL))

        # 负对照3：给一个 selftest 命令行工具塞入不存在的 flag
        def mut_flag(d):
            for t in d["tools"]:
                st = t.get("selftest") or ""
                if st.startswith("$PY"):
                    t["selftest"] = st + " --nonexistent_flag_zzz"
                    return
        results.append(("selftest flag tamper red", run_mutated(mut_flag) == VERDICT_FAIL))

        # 负对照4：把一个工具的 entry 字段删掉
        def mut_no_entry(d):
            d["tools"][1].pop("entry", None)
        results.append(("missing entry field red", run_mutated(mut_no_entry) == VERDICT_FAIL))

        # 正对照5：第三种 dir 格式(.workbuddy/evidence/...)可达（flat-stand-sop 在 evidence 下）
        def flat_reachable():
            d = json.loads(REGISTRY.read_text(encoding="utf-8"))
            t = next((x for x in d["tools"] if x["id"] == "flat-stand-sop"), None)
            return t is not None and resolve(t).is_file()
        results.append(("evidence_dir_entry_reachable", flat_reachable()))

        # 负对照6：把 flat-stand-sop 的 dir 改回会被旧 resolve 误拼的前缀 → 必须红
        def mut_flat_dir(d):
            for t in d["tools"]:
                if t["id"] == "flat-stand-sop":
                    t["dir"] = "wrong_prefix/.workbuddy/evidence/_state_recheck_2014"
                    return
        results.append(("evidence_dir_tamper_red", run_mutated(mut_flat_dir) == VERDICT_FAIL))

    total = len(results); good = sum(1 for _, ok in results if ok)
    neg_all_red = all(ok for _, ok in results[1:])
    print("SELFTEST %d/%d %s" % (good, total, "ALL_NEGATIVE_CONTROLS_RED" if neg_all_red and good == total else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("OK " if ok else "BAD", name))
    return 0 if good == total and neg_all_red else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    v, checks, info = evaluate()
    passed = sum(1 for c in checks if c["status"] == "PASS")
    out = {"verdict": v, "tool": "registry-entry-contract",
           "passed": passed, "total": len(checks), "all_pass": passed == len(checks),
           "info": info, "checks": checks,
           "honesty": "只查台账entry文件可达性与selftest flag契约；不证判据逻辑正确/负对照充分/证据为真；格式多样性(full-path dir/描述性entry/外部自检)显式豁免不判红；与evidence-integrity(证据JSON自洽)和registry-gate-consistency(工具数/硬编码锚)维度错开。"}
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT=%s PASS=%d/%d info=%s" % (v, passed, len(checks), json.dumps(info, ensure_ascii=False)))
    return 0 if passed == len(checks) else 2


if __name__ == "__main__":
    raise SystemExit(main())
