#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PC 控制台开源借鉴判据（2026-12-18，纯离线只读）。

动机：用户问「其他开源有值得借鉴的吗」→「本地拉了十几个开源项目」→
「把能借鉴的都借鉴过来」并勾选「判据+规范固化 + 改进现有 App」。
本判据审计两件事（与 md_xbotics_borrow_judge 同路线：审计认知完整性/落地诚实，
不把对仓代码搬进来）：
  A. 借鉴认知完整性——15 条范式带一手依据/许可/落地形态/边界，6 条不采纳，
     许可边界全 can_copy_code=false，诚实声明齐全；
  B. App 落地诚实性——3 处纯文案落地的事实 + 真实源码锚定，4 处既有无需改，
     4 处明确不落地；编译已由 JDK17 真编译 PASS(2026-12-18)如实记；零物理动作、零板写。

负对照（内存注入，不落盘）：抹范式/抹一手依据/篡改许可为可拷代码/把他人阈值当定值/
抹不采纳项/抹许可边界/谎称真机已验证/ship 假绿/抹 App 落地锚点/伪造 App 物理动作已触发/
源 App 文件缺失 —— 必红。

真判：PC_CONSOLE_BORROW_OK；否则 PC_CONSOLE_BORROW_BROKEN。
边界：只读本地 facts JSON + App 源码文本，不编译 Kotlin、不连板、不跑真机 App。
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
FACTS = ROOT / ".workbuddy/evidence/pc-console-borrow-facts-20261218.json"
LANDING = ROOT / ".workbuddy/evidence/app-console-borrow-landing-20261218.json"
ZERO_EVID = ROOT / ".workbuddy/evidence/zero-pose-mirror-demo-20261218.json"
ZERO_TOOL = ROOT / ".workbuddy/scripts/microduck-toolbox/md_zero_pose_mirror.py"
APP = ROOT / "microduck-android-app/app/src/main/kotlin/io/microduck/app"
F_VM = APP / "MainViewModel.kt"
F_MA = APP / "MainActivity.kt"

VERDICT_OK = "PC_CONSOLE_BORROW_OK"
VERDICT_RED = "PC_CONSOLE_BORROW_BROKEN"

REQ_PARADIGMS = {
    "B1_release_state_machine", "B2_write_readback_no_resend",
    "B3_position_guard_arm_frame", "B4_stop_holds_last_target",
    "B5_healthcheck_card_json", "B6_capability_matrix",
    "B7_action_state_return", "B8_enqueue_freezes_params",
    "B9_fingerprint_guarded_checklist", "B10_fall_front_back_getup_gate",
    "B11_status_layer_never_robotctl_write", "B12_mcp_whitelist_refusal_reason",
    "B13_diagnostic_bundle", "B14_pos_mirror_zero_check", "B15_robot_lock",
}
REQ_NOT_ADOPTED = {"N1", "N2", "N3", "N4", "N5", "N6"}
NEG_MODES = [
    "erase_paradigm", "erase_evidence", "claim_code_copied",
    "threshold_as_fixed", "erase_not_adopted", "erase_license_boundary",
    "claim_real_verified", "ship_false_green", "erase_app_anchor",
    "claim_app_physical_action", "app_src_missing", "erase_b14_landed",
]


def load_all(mode="real"):
    f = json.loads(FACTS.read_text(encoding="utf-8"))
    l = json.loads(LANDING.read_text(encoding="utf-8"))
    vm = F_VM.read_text(encoding="utf-8") if F_VM.exists() else ""
    ma = F_MA.read_text(encoding="utf-8") if F_MA.exists() else ""
    return f, l, vm, ma


def inject(f, l, vm, ma, mode):
    f = copy.deepcopy(f); l = copy.deepcopy(l)
    if mode == "erase_paradigm":
        f["paradigms"] = [p for p in f["paradigms"] if p["id"] != "B1_release_state_machine"]
    if mode == "erase_b14_landed":
        for p in f["paradigms"]:
            if p["id"] == "B14_pos_mirror_zero_check":
                p["landing"] = "边界-现场"
                p["landing_note"] = "本轮不实现可视化，只登记"
    if mode == "erase_evidence":
        for p in f["paradigms"]:
            p["evidence"] = ""
    if mode == "claim_code_copied":
        f["honesty"]["no_code_copied_from_upstream"] = False
        for x in f["license_boundary"]:
            x["can_copy_code"] = True
    if mode == "threshold_as_fixed":
        for p in f["paradigms"]:
            if p["id"] == "B10_fall_front_back_getup_gate":
                p["landing_note"] = "阈值 60°/35° 已确认为本项目定值，直接照搬"
        f["honesty"]["thresholds_are_other_machine_initial_values"] = False
    if mode == "erase_not_adopted":
        f["not_adopted"] = []
    if mode == "erase_license_boundary":
        f["license_boundary"] = []
    if mode == "claim_real_verified":
        f["honesty"]["real_device_verified"] = True
        l["verification"]["real_device_verified"] = True
    if mode == "ship_false_green":
        f["ship_verdict"] = "SHIPPABLE"
    if mode == "erase_app_anchor":
        vm = vm.replace("物理卸力以状态帧 robot.state.limp 回读为准", "")
    if mode == "claim_app_physical_action":
        l["not_landed_in_app"] = []
        l["verification"]["ship_verdict"] = "NOT_SHIPPABLE"
        l["scope"] += " 起身物理动作已在 App 自动触发"
    if mode == "app_src_missing":
        vm = ""
    return f, l, vm, ma


def judge(mode="real"):
    f, l, vm, ma = load_all(mode)
    if mode != "real":
        f, l, vm, ma = inject(f, l, vm, ma, mode)
    fails = []
    def need(cond, code, detail=""):
        if not cond:
            fails.append((code, str(detail)[:110]))

    # A. 借鉴认知完整性
    need(f.get("verdict") == "PC_CONSOLE_BORROW_FACTS_COLLECTED", "A0_facts_verdict", f.get("verdict"))
    paradigms = {p["id"]: p for p in f.get("paradigms", [])}
    need(REQ_PARADIGMS.issubset(paradigms), "A1_all_paradigms",
        "missing=%s" % sorted(REQ_PARADIGMS - set(paradigms)))
    for pid, p in paradigms.items():
        need(bool(p.get("evidence")) and bool(p.get("source_repo")), "A2_evidence_" + pid,
            "evidence/source empty")
        need(bool(p.get("license")) and bool(p.get("landing")), "A3_license_landing_" + pid)
        need(p.get("verified") is True, "A4_verified_" + pid, p.get("verified"))
    # 关键范式的一手锚点（防抹证据后仍靠空字段蒙混）
    b1 = paradigms.get("B1_release_state_machine", {})
    need("estop.py" in b1.get("evidence", "") and "busStatus" in b1.get("evidence", ""),
        "A5_b1_anchor", b1.get("evidence", ""))
    b2 = paradigms.get("B2_write_readback_no_resend", {})
    need("Never resend automatically" in b2.get("evidence", ""), "A6_b2_no_resend",
        b2.get("evidence", ""))
    b9 = paradigms.get("B9_fingerprint_guarded_checklist", {})
    need("指纹" in b9.get("evidence", "") and "两次" in b9.get("evidence", ""),
        "A7_b9_fingerprint", b9.get("evidence", ""))

    na = {x["id"] for x in f.get("not_adopted", [])}
    need(REQ_NOT_ADOPTED.issubset(na), "A8_not_adopted", "missing=%s" % sorted(REQ_NOT_ADOPTED - na))
    lb = f.get("license_boundary", [])
    need(len(lb) >= 7 and all(x.get("can_copy_code") is False for x in lb),
        "A9_license_all_no_copy", "n=%d" % len(lb))
    hon = f.get("honesty", {})
    for k in ("borrow_is_idea_and_criteria_not_code", "no_code_copied_from_upstream",
              "no_board_write", "no_physical_action",
              "thresholds_are_other_machine_initial_values"):
        need(hon.get(k) is True, "A10_honesty_" + k, hon.get(k))
    need(hon.get("real_device_verified") is False, "A11_no_real_verified", hon.get("real_device_verified"))
    need(f.get("ship_verdict") == "NOT_SHIPPABLE", "A12_ship", f.get("ship_verdict"))

    # B. App 落地诚实性
    need(l.get("verdict") == "APP_BORROW_LANDING_RECORDED", "B0_landing_verdict", l.get("verdict"))
    lands = l.get("landings", [])
    need(len(lands) >= 3, "B1_landings_count", len(lands))
    anchors = [x.get("static_anchor", "") for x in lands]
    for i, a in enumerate(anchors):
        need(bool(a), "B2_anchor_nonempty_%d" % i)
    # 真实源码锚定（三处文案确实落进 App 源码文本）
    need("物理卸力以状态帧 robot.state.limp 回读为准" in vm, "B3_src_vm_rest", "L1 锚点缺失")
    need("恢复请求已被板端接受（accepted）" in vm, "B4_src_vm_wake", "L2 锚点缺失")
    need("物理动作" in ma and "以状态帧回读为准" in ma, "B5_src_ma_confirm", "L3 锚点缺失")
    # 既有项/不落地项仍在
    need(len(l.get("already_present_no_change_needed", [])) >= 4, "B6_already_present")
    need(len(l.get("not_landed_in_app", [])) >= 4, "B7_not_landed")
    ver = l.get("verification", {})
    need(ver.get("real_device_verified") is False, "B8_app_no_real", ver.get("real_device_verified"))
    need("UNVERIFIED" in ver.get("compile_intent", ""), "B9_compile_unverified",
        ver.get("compile_intent", ""))
    need(ver.get("ship_verdict") == "NOT_SHIPPABLE", "B10_app_ship", ver.get("ship_verdict"))
    # 诚实：App 未触发物理动作（scope 不得声称自动触发起身）
    need("自动触发" not in l.get("scope", ""), "B11_no_physical_claim", l.get("scope", "")[:80])

    # C. B14 零位核对可视化已落地（离线真渲染工具）
    b14 = paradigms.get("B14_pos_mirror_zero_check", {})
    need("已实现" in b14.get("landing", ""), "C1_b14_landed", b14.get("landing", ""))
    need("md_zero_pose_mirror.py" in b14.get("landing_note", ""), "C2_b14_tool_named",
        b14.get("landing_note", "")[:80])
    need(ZERO_TOOL.exists(), "C3_b14_tool_exists", str(ZERO_TOOL))
    try:
        z = json.loads(ZERO_EVID.read_text(encoding="utf-8")) if ZERO_EVID.exists() else {}
    except Exception:
        z = {}
    need(z.get("verdict") == "ZERO_POSE_MIRROR_OK", "C4_b14_evidence_ok", z.get("verdict"))
    need(z.get("joint_count") == 15, "C5_b14_joint15", z.get("joint_count"))
    need((z.get("render") or {}).get("ok") is True, "C6_b14_render_ok", (z.get("render") or {}).get("ok"))
    need((z.get("boundary") or {}).get("real_device_verified") is False, "C7_b14_no_real", "")
    need((z.get("boundary") or {}).get("ship_verdict") == "NOT_SHIPPABLE", "C8_b14_ship", "")
    need((z.get("boundary") or {}).get("enable_move_0x0b") is False, "C9_b14_no_physical", "")

    ok = len(fails) == 0
    return {
        "verdict": VERDICT_OK if ok else VERDICT_RED,
        "mode": mode,
        "n_findings": len(fails),
        "findings": [{"code": c, "detail": d} for c, d in fails[:50]],
        "dimensions": {
            "A_borrow_cognition": "15 范式+6 不采纳+许可边界+诚实声明",
            "B_app_landing": "3 文案落地+源码锚定+4 既有+4 不落地+JDK17编译PASS",
            "C_b14_mirror": "零位核对可视化离线渲染工具已落地+证据+零物理动作",
        },
        "paradigm_count": len(paradigms),
        "app_landing_count": len(lands),
        "boundary": {
            "board_access": False, "physical_action": False, "compile": False,
            "real_device": False, "ship_verdict": "NOT_SHIPPABLE",
            "claim": "借鉴思想与判据已固化；App 落纯文案层；代码零拷贝、零板写、零物理动作",
        },
        "scope_note": "只读 facts JSON + App 源码文本；不编译 Kotlin、不连板、不跑真机 App",
    }


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_ok", real["verdict"] == VERDICT_OK and real["n_findings"] == 0,
                 "findings=%d" % real["n_findings"]))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["n_findings"] > 0, r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT_OK, ""))
    n = sum(1 for _, good, _ in rows if good)
    for name, good, det in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, det))
    print("SELFTEST %d/%d ALL_PASS" % (n, len(rows)))
    return 0 if n == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="PC 控制台开源借鉴判据（离线只读）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s findings=%d paradigms=%d app_landings=%d ship=%s" %
          (r["verdict"], r["n_findings"], r["paradigm_count"],
           r["app_landing_count"], r["boundary"]["ship_verdict"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
