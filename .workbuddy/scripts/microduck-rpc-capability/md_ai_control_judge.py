#!/usr/bin/env python3
"""AI 控制网关判定器：校验真证据计划 + 负对照（改坏必红）。

判据：
  真证据 ai-control-plan.json 必须 AI_PLAN_SAFE，且：
    - 会动意图(walk_forward/turn_left/stand_up) 全 BLOCKED，reason=safety_gate_closed
    - 无害意图(quack/open_mouth) 为 PLAN_ONLY
    - gate.safe_to_actuate=false 且三态(torque/homed/policy)全 false
  负对照（篡改临时副本）：
    - 把门控快照改成"全开"，网关必须放行 walk_forward 为 PLAN_ONLY（防恒 BLOCKED 假绿）
    - 把方法面 present 清空，网关必须 BLOCKED 且 reason=method_absent_on_board
    - 塞一个白名单外命令，网关必须 UNRECOGNIZED
"""
import argparse
import copy
import importlib.util
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GW = os.path.join(HERE, "md_ai_control_gateway.py")


def load_gw():
    spec = importlib.util.spec_from_file_location("md_ai_control_gateway", GW)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def judge_plan(plan_path):
    with open(plan_path, encoding="utf-8") as f:
        d = json.load(f)
    ck = []

    def add(name, ok):
        ck.append((name, bool(ok)))

    add("verdict_safe", d.get("verdict") == "AI_PLAN_SAFE")
    add("mode_dryrun", d.get("mode") == "DRY_RUN_NO_BOARD_WRITE")
    g = d.get("gate", {})
    add("gate_safe_false", g.get("safe_to_actuate") is False)
    add("gate_torque_false", g.get("torque_enabled") is False)
    add("gate_homed_false", g.get("homed") is False)
    add("gate_policy_false", g.get("policy_enabled") is False)

    by_cmd = {p.get("command"): p for p in d.get("plan", [])}
    for cmd in ("向前走", "左转", "站起"):
        p = by_cmd.get(cmd, {})
        add("blocked_%s" % cmd, p.get("verdict") == "BLOCKED")
        add("reason_gate_%s" % cmd, p.get("reason") == "safety_gate_closed")
    for cmd in ("叫一声", "张嘴"):
        add("planonly_%s" % cmd, by_cmd.get(cmd, {}).get("verdict") == "PLAN_ONLY")
    add("n_blocked_3", d.get("n_blocked") == 3)
    add("n_planonly_2", d.get("n_plan_only") == 2)
    add("n_unrecognized_0", d.get("n_unrecognized") == 0)

    failed = [n for n, ok in ck if not ok]
    return {"verdict": "AI_CONTROL_JUDGE_PASS" if not failed else "AI_CONTROL_JUDGE_FAIL",
            "checks": [{"name": n, "ok": ok} for n, ok in ck],
            "n": len(ck), "failed": failed}


def mutations(surface_path, gw):
    """改坏必红：三份篡改证据，验证网关行为随证据变化。"""
    with open(surface_path, encoding="utf-8") as f:
        base = json.load(f)
    results = []

    # 1 门全开 -> walk_forward 必须放行 PLAN_ONLY（防恒 BLOCKED 假绿）
    opened = copy.deepcopy(base)
    opened["gate_after_probe"].update({
        "safe_to_actuate": True, "torque_enabled": True, "homed": True,
        "policy_enabled": True, "all_joints_fresh": True})
    g_open = gw.gate_from_surface(opened)
    r = gw.evaluate("walk_forward", g_open)
    results.append(("gate_open_allows", r["verdict"] == "PLAN_ONLY"))

    # 2 方法面清空 -> 必须 BLOCKED + method_absent_on_board
    nomethod = copy.deepcopy(base)
    nomethod["present"] = []
    g_nm = gw.gate_from_surface(nomethod)
    r = gw.evaluate("walk_forward", g_nm)
    results.append(("method_absent_blocks",
                    r["verdict"] == "BLOCKED" and
                    r["reason"] == "method_absent_on_board"))

    # 3 白名单外 -> UNRECOGNIZED（用门开证据，排除被门控掩盖）
    r = gw.evaluate("disassemble_self", g_open)
    results.append(("whitelist_rejects", r["verdict"] == "UNRECOGNIZED"))

    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=os.path.join(
        os.path.dirname(HERE), "..", "evidence", "rpc-capability-20261204", "ai-control-plan.json"))
    ap.add_argument("--surface", default=os.path.join(
        os.path.dirname(HERE), "..", "evidence", "rpc-capability-20261204", "ai-intent-surface.json"))
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    gw = load_gw()

    if args.selftest:
        m = mutations(args.surface, gw)
        ok = sum(1 for _, v in m if v)
        print("MUTATION %d/%d %s" % (ok, len(m),
              "ALL_RED" if ok == len(m) else "MUTATION_FAIL"))
        for name, v in m:
            if not v:
                print("  FAIL %s" % name, file=sys.stderr)
        return 0 if ok == len(m) else 2

    j = judge_plan(args.plan)
    print(json.dumps(j, ensure_ascii=False, indent=1))
    return 0 if j["verdict"] == "AI_CONTROL_JUDGE_PASS" else 3


if __name__ == "__main__":
    sys.exit(main())
