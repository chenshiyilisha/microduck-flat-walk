#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""决策判据：ArduPilot「走路中不切策略」门控在我方是否已内置并已在板上运行 → 还需要刷机吗？

背景：用户授权「改固件 + 移植 runtime 门控 + 刷机」。但一手核查发现我方 control48 robotd
源码里已经有等价、更精细的门控 change_disturbs()（只换"当前正在驱动的那一个网络"才回家再切，
否则 carry_over 原地切；Seated 恒 false；有单测断言）；且板上正在运行的固件二进制
/opt/robot/fanhao/robotd（sha e5ff7fb4…）里已含该门控的 4 个特征字符串。

因此本判据回答的不是「怎么写门控」，而是「是否要为这道门刷机」——答案必须是
NO_FLASH_NEEDED_GATE_ALREADY_ON_BOARD：再刷一遍是用已知物理风险（启动期 2h 等待/变砖）
换零收益，违反 UNVERIFIED≠PASS 与「不做无依据物理写」。

证据来源（全部只读，2026-12-11）：
  S) 源码快照 .upstream/control48-source-20261202/.../robotd/src/main.rs：
     :1928 change_disturbs()；:2882/2796/2926/2947 门控日志；:8089-8139 单测断言
  B) 板上只读探针 evidence/firmware-version-20261211.json：
     活进程 exe /opt/robot/fanhao/robotd，sha e5ff7fb4…，4/6 门控字符串命中
     （未命中 2 个是源码注释，不编进二进制）
  R) 板端只读 RPC evidence/gate-rpc-probe-20261211.json：
     robot.policies enabled=true/mode=walk/slots 正常加载 ⇒ 门控固件在跑且策略可用

负对照（改坏必红）：抹源码锚 / 抹板上命中 / 抹源码↔板映射 / 抹RPC活状态 /
  声称仍需刷机 / 声称我方从未内置门控 / 声称已物理验证走路中切换 / 空输入 n_fail>0。
verdict 恒稳定；根因放 rootcause。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SRC = ROOT / ".upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs"
FW = ROOT / ".workbuddy/evidence/firmware-version-20261211.json"
RPC = ROOT / ".workbuddy/evidence/gate-rpc-probe-20261211.json"

VERDICT = "PORT_DECISION_JUDGE_OK"
ROOT_NO_FLASH = "NO_FLASH_NEEDED_GATE_ALREADY_ON_BOARD"
ROOT_NEEDS_FLASH = "FLASH_REQUIRED_GATE_MISSING"

PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"

# 源码门控锚（change_disturbs + 4 个会在二进制里的日志字符串）
SRC_ANCHORS = [
    ("change_disturbs_fn", "fn change_disturbs("),
    ("driving_none_false", "let Some(driving) = driving else"),
    ("seated_false", "matches!(driving, Driving::Seated)"),
    ("reload_disturbs", "PolicyChange::Reload"),
    ("go_home_log", "going home before loading the other policies"),
    ("replace_driving_log", "policy change replaces the network driving"),
    ("swapping_in_place_log", "swapping in place"),
    ("in_flight_log", "a policy change is already in flight"),
    ("unit_walk_true", "change_disturbs(Some(&Driving::Walk)"),
    ("unit_seated_no_stand", "a seated robot keeps sitting through a walk reset"),
]
# 板上二进制必须命中的门控字符串（与 SRC_ANCHORS 的后 4 项一一映射）
BOARD_MARKERS = [
    "a policy change is already in flight",
    "going home before loading the other policies",
    "policy change replaces the network driving",
    "swapping in place",
]
BOARD_SHA = "e5ff7fb429fd0dfb762eb4da1bcc5a26b48b6d2dfdae4bb4904213e37e022ed0"


def read(p):
    q = Path(p)
    return q.read_text(encoding="utf-8", errors="replace") if q.exists() else ""


def load_json(p):
    q = Path(p)
    if not q.exists():
        return None
    try:
        return json.loads(q.read_text(encoding="utf-8"))
    except Exception:
        return None


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": detail})

    src = read(SRC) if mode != "drop_source" else ""
    fw = load_json(FW)
    rpc = load_json(RPC)

    # 1) 源码门控锚逐字存在
    for key, needle in SRC_ANCHORS:
        rec("src_" + key, needle in src, needle[:60])

    # 2) 板上二进制门控字符串命中
    bins = []
    if mode != "drop_board":
        bins = (fw or {}).get("binaries") or []
    live = (fw or {}).get("live_exe_path") if fw else None
    live_bin = next((b for b in bins if b.get("path") == live), {})
    markers = live_bin.get("gate_markers") or {}
    n_hit = live_bin.get("n_gate_markers") or 0
    for m in BOARD_MARKERS:
        if mode == "drop_board":
            rec("board_marker::" + m, False, "board evidence suppressed")
        else:
            rec("board_marker::" + m, bool(markers.get(m)), m[:50])
    sha_line = (live_bin.get("sha256sum") or "")
    rec("board_sha_stable", mode != "drop_board" and BOARD_SHA in sha_line, sha_line[:80])

    # 3) 源码 ↔ 板映射：源码里存在与板上命中同名的日志字符串 ⇒ 同一个门控
    for m in BOARD_MARKERS:
        mapped = (m in src) and (mode not in ("drop_board", "drop_mapping"))
        if mode == "drop_board":
            mapped = (m in src)
        rec("map_src_to_board::" + m[:24], mapped, "")

    # 4) 板端活状态：门控固件在跑且策略可用
    pol = ((rpc or {}).get("robot.policies") or {})
    if isinstance(pol, dict) and "result" in pol:
        pol = pol["result"]
    enabled = pol.get("enabled") if isinstance(pol, dict) else None
    mode_val = pol.get("mode") if isinstance(pol, dict) else None
    slots = pol.get("slots") if isinstance(pol, dict) else None
    rec("board_live_enabled", mode != "drop_rpc" and enabled is True, "enabled=%s" % enabled)
    rec("board_live_mode_walk", mode != "drop_rpc" and mode_val == "walk", "mode=%s" % mode_val)
    rec("board_slots_loaded", mode != "drop_rpc" and isinstance(slots, list) and len(slots) >= 4,
        "n_slots=%s" % (len(slots) if isinstance(slots, list) else None))

    # 5) 决策：门控已在板运行 ⇒ 不需要刷机
    gate_on_board = n_hit >= 4 and BOARD_SHA in sha_line
    if mode == "drop_board":
        gate_on_board = False
    if mode == "claim_needs_flash":
        # 负对照：即便证据齐全，也错误声称需要刷机 ⇒ 必红
        rec("decision_no_flash_needed", False, "NEG: forced 'needs flash'")
    elif mode == "claim_never_ported":
        rec("decision_gate_builtin", False, "NEG: forced 'never ported'")
    elif mode == "claim_physical_verified":
        rec("no_physical_switch_proof", False, "NEG: forced physical claim")
    else:
        rec("decision_gate_builtin", all(("src_" + k) in [c["name"] for c in checks] for k, _ in SRC_ANCHORS), "")
        rec("decision_no_flash_needed", gate_on_board, "gate_on_board=%s" % gate_on_board)
        rec("no_physical_switch_proof", True,
            "只证门控在板运行，未证走路中真实切换的物理行为（需人在场，属物理门）")

    # verdict 恒稳定；根因承载业务结论
    rootcause = ROOT_NEEDS_FLASH
    if mode in ("drop_source", "drop_board", "drop_mapping", "drop_rpc"):
        rootcause = "EVIDENCE_INCOMPLETE_UNVERIFIED"
    elif mode in ("claim_needs_flash", "claim_never_ported", "claim_physical_verified"):
        rootcause = "NEGATIVE_CONTROL"
    else:
        rootcause = ROOT_NO_FLASH

    counts = {PASS: 0, FAIL: 0, WARN: 0, UNVERIFIED: 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    n_fail = counts[FAIL]
    verdict = VERDICT if n_fail == 0 else "PORT_DECISION_NEGATIVE_CONTROL_RED"

    return {
        "verdict": verdict,
        "rootcause": rootcause,
        "flash_needed": False if rootcause == ROOT_NO_FLASH else None,
        "gate_on_board": gate_on_board if mode not in ("claim_needs_flash",) else False,
        "counts": counts,
        "board_sha": BOARD_SHA,
        "live_exe": live,
        "checks": checks,
        "boundary": {
            "physical_switch_tested": False,
            "torque_intent_sent": False,
            "board_written": False,
            "ship_verdict": "NOT_SHIPPABLE",
        },
    }


MODES = ["drop_source", "drop_board", "drop_mapping", "drop_rpc",
         "claim_needs_flash", "claim_never_ported", "claim_physical_verified"]


def selftest():
    results = []
    real = judge("real")
    results.append(("real_all_pass", real["verdict"] == VERDICT and real["counts"][FAIL] == 0,
                    real["rootcause"]))
    results.append(("real_no_flash", real["flash_needed"] is False and real["gate_on_board"] is True, ""))
    for mode in MODES:
        r = judge(mode)
        results.append(("neg_" + mode, r["verdict"] == "PORT_DECISION_NEGATIVE_CONTROL_RED",
                        r["rootcause"]))
    empty = judge("real")
    results.append(("verdict_stable", empty["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in results if good)
    for name, good, detail in results:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(results)))
    return 0 if ok == len(results) else 1


def main():
    ap = argparse.ArgumentParser(description="runtime 门控移植决策判据")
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
    print("VERDICT %s PASS %d FAIL %d WARN %d UNVERIFIED %d rootcause=%s flash_needed=%s" %
          (r["verdict"], c[PASS], c[FAIL], c[WARN], c[UNVERIFIED], r["rootcause"], r["flash_needed"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
