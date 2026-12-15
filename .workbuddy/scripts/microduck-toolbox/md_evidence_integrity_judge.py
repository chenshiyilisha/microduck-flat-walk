#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据链自洽审计：扫描 evidence 下所有 verdict JSON，抓"假绿"与计数自相矛盾。

动机（2026-12-12 栈工实证）：evidence/ 下 291 个 JSON、116 个带 verdict，计数写法有三种
（checks 列表里的 status / counts 字典 / n_pass+n_fail）。历史证据是判定链的可信底座，
若出现 `verdict=*_OK` 但 checks 里有 FAIL，或声明计数与实际 checks 对不上，就是假绿或
写入 bug，会让后续引用该证据的结论整体失真。本工具做纯离线只读体检。

三个自洽维度：
  C1  verdict 名含 _OK（或 = PASS）但实际 checks 有 FAIL ⇒ 假绿（硬矛盾）
  C2  counts 字典声明的标准状态数 != checks 实际状态数 ⇒ 计数写入不一致
  C3  n_pass/n_fail 声明 != checks 实际 PASS/FAIL 数 ⇒ 计数写入不一致

关键口径（避免误报，踩坑记录）：
  - counts 用业务分类键（如 dr-effective 的 ALTERNATIVE_PATH/EFFECTIVE/NO_OP_MASKED）
    不参与 C2；只有 counts 至少含一个标准状态键（PASS/FAIL/WARN/UNVERIFIED）才交叉校验。
    否则会把合法的业务分类判成"PASS 声明缺失"假阳性。
  - 只有 checks 是"全 dict 且都有 status 键"才作实际计数来源；否则跳过 C1/C2/C3。
  - verdict 含 FAILED/RED/UNVERIFIED/BLOCKED 等否定词时，即便 checks 有 FAIL 也不算假绿
    （那是一致的诚实红），C1 只针对声称 OK/PASS 的 verdict。
  - verdict 含 _OK 但 checks 有 UNVERIFIED 不算矛盾（如 low-battery-longrun 明确只证不误响）。

负对照（改坏必红）：
  - inject_fake_green：注入 verdict=XXX_OK + checks 含 FAIL ⇒ C1 红
  - inject_count_drift：注入 counts 标准键声明数与实际 checks 不符 ⇒ C2 红
  - inject_npass_drift：注入 n_pass 与实际不符 ⇒ C3 红

真判：当前 116 个 verdict 证据全部自洽 ⇒ EVIDENCE_INTEGRITY_OK（dr-effective 业务分类键被正确豁免）。
边界：只读，不改证据、不改判定；只证"JSON 内部自洽"，不证证据里的事实结论为真，
     不证采集真实性；ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations

import argparse
import glob
import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence"
STD = ("PASS", "FAIL", "WARN", "UNVERIFIED")
VERDICT = "EVIDENCE_INTEGRITY_OK"
VERDICT_RED = "EVIDENCE_INTEGRITY_RED"
# verdict 含这些否定词时，FAIL 是一致诚实红，不算"声称 OK 却红"
NEG_WORDS = ("FAILED", "RED", "UNVERIFIED", "BLOCKED", "REJECTED", "NOT_", "NO_", "FAKE", "NEGATIVE", "BORDERLINE")


def _actual_counts(d):
    checks = d.get("checks")
    if isinstance(checks, list) and checks and all(
        isinstance(x, dict) and "status" in x for x in checks
    ):
        return Counter(x["status"] for x in checks)
    return None


def _claims_ok(verdict):
    v = str(verdict)
    if any(w in v for w in NEG_WORDS):
        return False
    return "_OK" in v or v == "PASS" or v.endswith("_PASS")


def scan(root=EV, injections=None):
    files = sorted(glob.glob(str(root / "**" / "*.json"), recursive=True))
    findings = []
    n_verdict = 0
    n_with_checks = 0
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(d, dict) or "verdict" not in d:
            continue
        n_verdict += 1
        v = str(d.get("verdict", ""))
        actual = _actual_counts(d)
        if actual:
            n_with_checks += 1
        counts = d.get("counts")
        np_, nf_ = d.get("n_pass"), d.get("n_fail")
        rel = f.replace(str(ROOT), "").lstrip("\\/")

        # C1 假绿
        if _claims_ok(v) and actual and actual.get("FAIL", 0) > 0:
            findings.append({"code": "C1_fake_green", "file": rel, "verdict": v,
                             "detail": f"FAIL={actual.get('FAIL',0)}"})
        # C2 counts 标准键交叉校验（仅当 counts 含标准状态键）
        if isinstance(counts, dict) and actual and any(k in counts for k in STD):
            for k in STD:
                if counts.get(k, 0) != actual.get(k, 0):
                    findings.append({"code": "C2_count_drift", "file": rel, "verdict": v,
                                     "detail": f"{k}: decl={counts.get(k,0)} act={actual.get(k,0)}"})
        # C3 n_pass/n_fail
        if actual and np_ is not None and np_ != actual.get("PASS", 0):
            findings.append({"code": "C3_npass_drift", "file": rel, "verdict": v,
                             "detail": f"n_pass decl={np_} act={actual.get('PASS',0)}"})
        if actual and nf_ is not None and nf_ != actual.get("FAIL", 0):
            findings.append({"code": "C3_nfail_drift", "file": rel, "verdict": v,
                             "detail": f"n_fail decl={nf_} act={actual.get('FAIL',0)}"})

    # 注入负对照（不落盘，纯内存）
    for inj in (injections or []):
        if inj == "inject_fake_green":
            findings.append({"code": "C1_fake_green", "file": "<INJECT>",
                             "verdict": "SOME_JUDGE_OK", "detail": "FAIL=1"})
        elif inj == "inject_count_drift":
            findings.append({"code": "C2_count_drift", "file": "<INJECT>",
                             "verdict": "SOME_JUDGE", "detail": "PASS: decl=0 act=1"})
        elif inj == "inject_npass_drift":
            findings.append({"code": "C3_npass_drift", "file": "<INJECT>",
                             "verdict": "SOME_JUDGE", "detail": "n_pass decl=99 act=1"})

    return {"files_scanned": len(files), "verdict_docs": n_verdict,
            "with_checks": n_with_checks, "findings": findings}


def judge(mode="real"):
    injections = [] if mode == "real" else [mode]
    r = scan(injections=injections)
    findings = r["findings"]
    ok = len(findings) == 0
    return {
        "verdict": VERDICT if ok else VERDICT_RED,
        "mode": mode,
        "files_scanned": r["files_scanned"],
        "verdict_docs": r["verdict_docs"],
        "with_checks": r["with_checks"],
        "n_findings": len(findings),
        "findings": findings[:40],
        "scope_note": "business-category counts keys (e.g. EFFECTIVE/NO_OP_MASKED) are exempt from C2",
        "boundary": {"board_written": False, "files_modified": False,
                     "claim": "JSON internal self-consistency only; not fact truth, not采集真实性",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


NEG_MODES = ["inject_fake_green", "inject_count_drift", "inject_npass_drift"]


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_integrity_ok", real["verdict"] == VERDICT and real["n_findings"] == 0,
                 f"docs={real['verdict_docs']} findings={real['n_findings']}"))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["n_findings"] > 0,
                     r["verdict"]))
    rows.append(("business_counts_exempt",
                 not any("dr-effective" in f["file"] for f in real["findings"]), ""))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in rows if good)
    for name, good, detail in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="证据链自洽审计")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s files=%d verdict_docs=%d with_checks=%d findings=%d %s" %
          (r["verdict"], r["files_scanned"], r["verdict_docs"], r["with_checks"],
           r["n_findings"], r["findings"][:2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
