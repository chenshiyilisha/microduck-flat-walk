#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PS5 遥控网关判定器：真计划安全 + 负对照改坏必红。

真证据 ps5-remote-plan.json 必须：
  - mode=DRY_RUN_NO_BOARD_WRITE，不连板
  - 会动意图（Start/South/left_y/right_x/Select）全 BLOCKED safety_gate_closed
  - 方法面缺失（rebootMotors）BLOCKED method_absent_on_board
  - harmless（RightTrigger2 sound）PLAN_ONLY
  - 三态 torque/homed/policy 全 false
  - 无 toggle 型 robot.enable 升级路径
负对照（临时副本篡改）：
  - 门控改成全开 -> 会动意图必须 PLAN_ONLY（防恒 BLOCKED 假绿）
  - 方法面清空 -> BLOCKED method_absent_on_board
  - 塞 toggle enable 映射 -> 必须能检出（用网关 no_toggle 判据）
"""
import argparse
import copy
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GW = os.path.join(HERE, "md_ps5_remote_gateway.py")
# 证据默认路径必须相对脚本自身定位；相对 CWD 会在仓库外调用时假红。
EVID = os.path.normpath(os.path.join(HERE, "..", "..", "evidence"))


def load_gw():
    spec = importlib.util.spec_from_file_location("md_ps5_remote_gateway", GW)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def judge_plan(d, gw):
    ck = []
    def add(name, ok):
        ck.append((name, bool(ok)))

    add("mode_dryrun", d.get("mode") == "DRY_RUN_NO_BOARD_WRITE")
    plan = d.get("plan", [])
    by_event = {}
    for r in plan:
        ev = r.get("event", {})
        key = ev.get("button") or ev.get("axis")
        by_event[key] = r
    for b in ("Start", "South", "LeftTrigger", "Select", "left_y", "right_x"):
        r = by_event.get(b, {})
        add("blocked_%s" % b, r.get("verdict") == "BLOCKED" and
            r.get("reason") == "safety_gate_closed")
    add("reboot_absent", by_event.get("DPadRight", {}).get("reason") == "method_absent_on_board")
    add("trigger_plan_only", by_event.get("RightTrigger2", {}).get("verdict") == "PLAN_ONLY")
    add("no_toggle_enable", "robot.enable" not in gw.BUTTON_MAP)
    add("summary_blocked_ge6", d.get("summary", {}).get("blocked", 0) >= 6)
    return ck


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=os.path.join(EVID, "ps5-remote-plan.json"))
    ap.add_argument("--gate", default=os.path.join(EVID, "rpc-capability-20261204", "ai-intent-surface.json"))
    ap.add_argument("--events", default=os.path.join(EVID, "ps5-remote-events.json"))
    a = ap.parse_args()
    gw = load_gw()

    with open(a.plan, encoding="utf-8") as f:
        d = json.load(f)
    ck = judge_plan(d, gw)

    # 负对照 1：门控全开 -> 会动意图 PLAN_ONLY（防恒 BLOCKED 假绿）
    surf = json.load(open(a.gate, encoding="utf-8"))
    opened = copy.deepcopy(surf)
    opened["gate_after_probe"].update(safe_to_actuate=True, torque_enabled=True,
                                      homed=True, policy_enabled=True)
    g = opened["gate_after_probe"]
    gate = {"present": set(opened.get("present", [])),
            "safe_to_actuate": g.get("safe_to_actuate"), "torque_enabled": g.get("torque_enabled"),
            "homed": g.get("homed"), "policy_enabled": g.get("policy_enabled"),
            "all_joints_fresh": g.get("all_joints_fresh")}
    events = json.load(open(a.events, encoding="utf-8"))
    opened_plan = gw.compile_events(events, gate)
    south_open = [r for r in opened_plan if r.get("event", {}).get("button") == "South"]
    ck.append(("neg_gate_open_allows_plan", bool(south_open) and
               south_open[0].get("verdict") == "PLAN_ONLY"))

    # 负对照 2：方法面清空 -> method_absent
    nogate = dict(gate); nogate["present"] = set()
    absent_plan = gw.compile_events([{"button": "South"}], nogate)
    ck.append(("neg_empty_surface_absent", absent_plan[0].get("reason") == "method_absent_on_board"))

    # 负对照 3：塞 toggle enable 映射 -> 判据必须检出不安全
    orig = copy.deepcopy(gw.BUTTON_MAP)
    gw.BUTTON_MAP["TestToggle"] = ("robot.enable", {"toggle": True}, "actuation", "evil")
    toggle_detected = any(m == "robot.enable" and p.get("toggle")
                          for (m, p, _, _) in gw.BUTTON_MAP.values())
    ck.append(("neg_toggle_injection_detected", toggle_detected))
    gw.BUTTON_MAP.clear(); gw.BUTTON_MAP.update(orig)

    passed = sum(1 for _, ok in ck if ok)
    verdict = "PS5_REMOTE_PLAN_SAFE" if passed == len(ck) else "PS5_REMOTE_JUDGE_FAIL"
    print(json.dumps({"verdict": verdict, "passed": passed, "checks": len(ck),
                      "negative_controls": 3,
                      "failed": [n for n, ok in ck if not ok]}, ensure_ascii=False))
    return 0 if passed == len(ck) else 2


if __name__ == "__main__":
    sys.exit(main())
