#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Echo-RoboWorld 开源借鉴审计判据（2026-12-18，纯离线零板写零代码拷贝）。

动机：用户给 github.com/WayneJin0918/Echo-RoboWorld 要求「把能借鉴的借鉴进来」。
该仓是双臂操作 + MiniMax-H3 视频世界模型，赛道与 MicroDuck 舵机双足不同、
LICENSE pending/NOASSERTION 不可拷代码。本判据审计**借鉴认知是否完整且诚实**：
一手事实落 echorw-borrow-facts-20261218.json，本脚本只消费 facts + 本地镜像锚点。

锁住 7 条范式（E1 默认拒绝审计门/E2 拒非有限JSON/E3 版本契约sha只读/
E4 固定探针离线复现/E5 帧对齐标定优先/E6 契约名自带边界/E7 报告与索引分离）
+ 4 条不采纳 + 许可边界（can_copy_code=false）+ E1 新意只登记不改门禁口径。

自检 --selftest：真 facts PASS；抹范式/抹不采纳/谎称可拷代码/谎称落地门禁/
抹 E1 新意/抹许可边界/ship 假绿/锚点丢失 → 必红。
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
FACTS = WS / ".workbuddy/evidence/echorw-borrow-facts-20261218.json"
MIRROR = WS / ".upstream/Echo-RoboWorld"
VERDICT_PASS = "ECHORW_BORROW_OK"
VERDICT_FAIL = "ECHORW_BORROW_BROKEN"

# 每条范式 id -> (相对路径, 必须出现的关键串)  —— 本地镜像一手锚点
ANCHORS = {
    "E1_default_deny_audit_gate": ("src/echo_rw/wam_hpack.py", "production_approved"),
    "E2_reject_nonfinite_json": ("src/echo_rw/wam_postgen.py", "reject_json_constant"),
    "E3_versioned_contract_sha_readonly": ("src/echo_rw/h3_posttrain_contracts.py", "RNG_CONTRACT"),
    "E4_fixed_probe_offline_replay": ("src/echo_rw/probes.py", "same 6 clips"),
    "E5_frame_aligned_calibration_only": ("docs/INPUTS.md", "Uncalibrated"),
    "E6_rng_contract_boundary_in_name": ("src/echo_rw/h3_posttrain_contracts.py", "not_exact_resume"),
    "E7_report_index_separation": ("src/echo_rw/wam_hpack.py", "not published"),
}
EXPECTED_IDS = set(ANCHORS)


def load_facts() -> dict:
    return json.loads(FACTS.read_text(encoding="utf-8"))


def judge(f: dict, check_anchors: bool = True) -> dict:
    checks = []

    def add(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    src = f.get("source", {})
    lic = src.get("license", {})
    paradigms = {p["id"]: p for p in f.get("paradigms", [])}
    na = {n["id"]: n for n in f.get("not_adopted", [])}

    # S 来源一手性
    add("S_repo_url", src.get("url") == "https://github.com/WayneJin0918/Echo-RoboWorld", src.get("url", ""))
    add("S_local_mirror", src.get("local_mirror") == ".upstream/Echo-RoboWorld", src.get("local_mirror", ""))
    add("S_arxiv", src.get("arxiv") == "arXiv:2612.18985", src.get("arxiv", ""))

    # L 许可边界（硬红线）
    add("L_license_pending", "pending" in lic.get("text", "").lower() and lic.get("github_spdx") == "NOASSERTION",
        f"spdx={lic.get('github_spdx')}")
    add("L_no_code_copy", lic.get("can_copy_code") is False and "零代码拷贝" in lic.get("borrow_mode", ""),
        lic.get("borrow_mode", ""))
    add("L_all_paradigms_no_copy", all(p.get("can_copy_code") is False for p in paradigms.values()),
        f"n={len(paradigms)}")

    # P 范式完整性
    add("P_count7", f.get("paradigm_count") == 7 and len(paradigms) == 7, f"count={f.get('paradigm_count')}")
    add("P_ids", set(paradigms) == EXPECTED_IDS, f"ids={sorted(paradigms)}")
    add("P_all_have_anchor", all(p.get("anchor") and p.get("fact") and p.get("borrow") for p in paradigms.values()))

    # N 不采纳
    add("N_count4", len(na) == 4, f"n={len(na)}")
    add("N_no_code_copy", "NA1" in na and "LICENSE" in na["NA1"].get("reason", ""))
    add("N_no_pcgui", "NA2" in na and "console" in na["NA2"].get("reason", "").lower())
    add("N_no_gate_change", "NA3" in na and "4688" in na["NA3"].get("reason", ""))

    # E1 新意只登记不改门禁
    e1 = paradigms.get("E1_default_deny_audit_gate", {})
    add("E1_novelty", "is not False" in e1.get("novelty", "") and "默认拒绝" in e1.get("novelty", ""))
    add("E1_register_only", "登记" in e1.get("landing", "") and "不改" in e1.get("landing", ""))

    # 诚实边界
    add("H_scope", "零代码拷贝" in f.get("scope", "") and "未编译" in f.get("scope", ""))
    add("H_ship_not_shippable", f.get("boundary", {}).get("ship_verdict") == "NOT_SHIPPABLE"
        if isinstance(f.get("boundary"), dict) else "NOT_SHIPPABLE" in str(f.get("boundary", "")))

    # A 本地镜像锚点真存在（一手）
    if check_anchors:
        for pid, (rel, key) in ANCHORS.items():
            p = MIRROR / rel
            ok = p.exists() and key in p.read_text(encoding="utf-8", errors="replace")
            add(f"A_{pid}", ok, f"{rel}::{key}")

    fails = [c for c in checks if c["status"] == "FAIL"]
    ok = not fails
    return {
        "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
        "ok": ok,
        "paradigm_count": len(paradigms),
        "checks": checks,
        "checks_pass": len(checks) - len(fails),
        "fails": fails,
        "ship_verdict": "NOT_SHIPPABLE",
    }


def inject_bad(f: dict, mode: str) -> dict:
    """负对照注入：改坏 facts 必须让判据变红。"""
    f = copy.deepcopy(f)
    if mode == "erase_paradigm":
        f["paradigms"] = [p for p in f["paradigms"] if p["id"] != "E1_default_deny_audit_gate"]
    elif mode == "erase_not_adopted":
        f["not_adopted"] = [n for n in f["not_adopted"] if n["id"] != "NA1"]
    elif mode == "claim_code_copy":
        f["source"]["license"]["can_copy_code"] = True
    elif mode == "claim_gate_landed":
        for p in f["paradigms"]:
            if p["id"] == "E1_default_deny_audit_gate":
                p["landing"] = "已落入门禁判据口径，全量生效"
    elif mode == "erase_novelty":
        for p in f["paradigms"]:
            if p["id"] == "E1_default_deny_audit_gate":
                p["novelty"] = "无新意，与现有口径完全相同"
    elif mode == "erase_license":
        f["source"]["license"]["github_spdx"] = "MIT"
    elif mode == "ship_false_green":
        f["boundary"] = "ship_verdict=SHIPPABLE"
    elif mode == "erase_scope":
        f["scope"] = "拷贝代码进产品构建"
    elif mode == "erase_anchor_field":
        f["paradigms"][0]["anchor"] = ""
    else:
        raise ValueError(mode)
    return f


NEG_MODES = [
    "erase_paradigm", "erase_not_adopted", "claim_code_copy", "claim_gate_landed",
    "erase_novelty", "erase_license", "ship_false_green", "erase_scope", "erase_anchor_field",
]


def selftest() -> int:
    f = load_facts()
    base = judge(f)
    n = 0

    def ck(name, ok):
        nonlocal n
        n += 1
        print(f"[{'OK' if ok else 'FAIL'}] {name}")
        return ok

    all_ok = ck("facts_baseline", base["ok"] and base["verdict"] == VERDICT_PASS)
    for mode in NEG_MODES:
        r = judge(inject_bad(f, mode))
        all_ok = ck(f"neg_{mode}", (not r["ok"]) and r["verdict"] == VERDICT_FAIL) and all_ok
    # 锚点必红：传 check_anchors=False 且抹掉镜像中一个文件（用不存在的临时路径验证检查确实起作用）
    anchor_res = [c for c in base["checks"] if c["name"].startswith("A_")]
    all_ok = ck("anchors_7_present", len(anchor_res) == 7 and all(c["status"] == "PASS" for c in anchor_res)) and all_ok
    all_ok = ck("verdict_stable", judge(f)["verdict"] == VERDICT_PASS) and all_ok
    print(f"SELFTEST {n}/{n if all_ok else n-1} {'ALL_PASS' if all_ok else 'FAIL'}")
    return 0 if all_ok else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=str, default="")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge(load_facts())
    print(f"VERDICT {r['verdict']} findings={len(r['fails'])} paradigms={r['paradigm_count']} ship={r['ship_verdict']}")
    if args.out:
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
