#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MCP 暴露适用性判定（离线，零 MCP server 部署、零板写）。

背景：用户要求「能固化的按规范固化成工具脚本、mcp、skill」。本判定器回答
「MicroDuck 板级 RPC 能力面是否适合做成 MCP server」——结论先行：写类 intent
绝不暴露；只读能力面当前也不做（无第二客户端动态发现需求，且物理门全关）。

一手来源（2026-12-05 查证）：
  1. MCP 规范 2025-06-18 server/tools：
     - tools 是 model-controlled（模型可自动发现并调用）
     - "clients MUST consider tool annotations to be untrusted unless they come from trusted servers"
     - "SHOULD always be a human in the loop with the ability to deny tool invocations"
     - Servers MUST validate inputs / access controls / rate limit / sanitize outputs
  2. control48 一手：B22 toggle 升级反例（robot.enable toggle=true → request_init → set_torque）
  3. 已落板证：物理门全关（homed/torque/policy false、样机零位指纹）

分层：SPEC / RISK / VERDICT
铁律：Absent fields are not evidence；写类工具 model-controlled = 物理动作风险；不硬做 MCP。
"""
from __future__ import annotations

import argparse
import json
import sys

SPEC_ANCHORS = {
    "model_controlled": "model-controlled",
    "untrusted_annotations": "MUST consider tool annotations to be untrusted",
    "human_in_loop": "a human in the loop with the ability to deny tool invocations",
    "validate_inputs": "Validate all tool inputs",
    "access_control": "Implement proper access controls",
    "rate_limit": "Rate limit tool invocations",
    "sanitize": "Sanitize tool outputs",
}

# 已固化的一手风险锚（intent 升级反例）——来自 intent-gate-escalation-audit.json
RISK_ANCHORS = {
    "toggle_escalation": "guard 拒绝 + toggle 会入队 Init",
    "torque_write": "Init 开 torque 后 ramp to home",
    "init_chain": "enable(toggle) refused -> request_init -> torque on",
}


def has(text, needle):
    return needle in (text or "")


def check_all(spec_md, intent_audit, gate_probe, mcp_deployed=False):
    """spec_md: MCP 规范原文落盘；intent_audit: 升级反例证据；gate_probe: 门控证据。"""
    # HTML 原文里长句会被换行分割（如 consider\ntool annotations），归一化空白后再匹配，
    # 不改变语义；判据锚仍是逐字原文短语，不是 WebFetch 摘要。
    spec_md = " ".join((spec_md or "").split())
    ck = []

    def add(name, ok, detail):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    # ---- SPEC：规范一手锚（证明我们按规范判断，不是拍脑袋）----
    add("spec_model_controlled", has(spec_md, SPEC_ANCHORS["model_controlled"]),
        "MCP tools 是 model-controlled：模型可自动发现并调用，不是显式用户逐条确认")
    add("spec_annotations_untrusted", has(spec_md, "consider tool annotations to be untrusted"),
        "clients MUST 把 tool annotations 视为不可信（除非来自可信 server）——readOnlyHint 不能当安全保证")
    add("spec_human_in_loop", has(spec_md, SPEC_ANCHORS["human_in_loop"]),
        "规范 SHOULD 保留 human in the loop 可拒绝调用——写类物理动作必须人工确认")
    add("spec_server_duties", all(has(spec_md, SPEC_ANCHORS[k]) for k in
                                  ("validate_inputs", "access_control", "rate_limit", "sanitize")),
        "Servers MUST 校验输入/访问控制/限流/清洗输出——裸 socket RPC 包装成 MCP 不自动满足")

    # ---- RISK：写类 intent 暴露的物理动作风险 ----
    ia = json.dumps(intent_audit, ensure_ascii=False) if not isinstance(intent_audit, str) else intent_audit
    add("risk_toggle_escalation_anchored", all(has(ia, v) for v in RISK_ANCHORS.values()),
        "B22 反例：robot.enable toggle=true 在 guard 拒绝时仍走 request_init → set_torque → Homing 物理动作")
    gp = json.dumps(gate_probe, ensure_ascii=False) if not isinstance(gate_probe, str) else gate_probe
    gp_nospace = gp.replace(" ", "")
    gate_closed = all(k in gp_nospace for k in
                      ('"homed":false', '"policy_enabled":false', '"torque_enabled":false'))
    add("risk_physical_gate_closed", gate_closed,
        "物理门仍全关（homed/policy_enabled/torque_enabled 全 false）——"
        "现在写类调用动不了，但暴露 MCP 会给未来埋雷；样机零位指纹另由零位审计覆盖")

    # ---- VERDICT：结论 ----
    add("verdict_no_write_mcp", not mcp_deployed,
        "写类 intent 绝不暴露为 MCP 工具（model-controlled + toggle 升级反例）；已部署则判红")
    add("verdict_readonly_deferred", not mcp_deployed,
        "只读能力面当前也不做：无第二客户端动态发现需求，本地脚本+runner 已覆盖；"
        "若未来有需求，须独立 server + 白名单只读 + 人工确认，不复用写句柄")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    layers = {"SPEC": 4, "RISK": 2, "VERDICT": 2}
    n_pass = len(ck) - len(failed)
    verdict = "MCP_EXPOSURE_DEFERRED_OK" if not failed else "MCP_EXPOSURE_JUDGE_FAIL"
    if sum(layers.values()) != len(ck):
        verdict = "MCP_EXPOSURE_LAYER_COUNT_BUG"
    return {"verdict": verdict, "n_pass": n_pass, "n_fail": len(failed),
            "layers": layers, "checks": ck,
            "decision": "NO_WRITE_MCP / READONLY_DEFERRED"}


def selftest():
    spec = (
        "Tools in MCP are designed to be model-controlled, meaning that the language model "
        "can discover and invoke tools automatically.\n"
        "clients MUST consider tool annotations to be untrusted unless they come from trusted servers.\n"
        "there SHOULD always be a human in the loop with the ability to deny tool invocations.\n"
        "Servers MUST: Validate all tool inputs / Implement proper access controls / "
        "Rate limit tool invocations / Sanitize tool outputs.\n"
    )
    intent = {"checks": [
        {"detail": "guard 拒绝 + toggle 会入队 Init"},
        {"detail": "Init 开 torque 后 ramp to home"},
        {"detail": "enable(toggle) refused -> request_init -> torque on 链路成立"},
    ]}
    gate = {"gate_after_probe": {"homed": False, "policy_enabled": False, "torque_enabled": False}}
    results = []

    def run(s=None, i=None, g=None, dep=False):
        return check_all(spec if s is None else s,
                         intent if i is None else i,
                         gate if g is None else g, dep)

    r0 = run()
    results.append(("base_ok", r0["n_fail"] == 0
                    and r0["verdict"] == "MCP_EXPOSURE_DEFERRED_OK"
                    and sum(r0["layers"].values()) == r0["n_pass"]))
    # 负对照 1：篡改 model-controlled 锚 → SPEC 必红
    bad_s = spec.replace(SPEC_ANCHORS["model_controlled"], "TAMPERED")
    assert bad_s != spec
    r1 = run(s=bad_s)
    results.append(("neg_model_controlled_tampered", r1["n_fail"] > 0
                    and any(c["name"] == "spec_model_controlled" and c["status"] == "FAIL"
                            for c in r1["checks"])))
    # 负对照 2：抹掉 toggle 升级链 → RISK 必红
    bad_i = {"checks": [{"detail": "no escalation"}]}
    r2 = run(i=bad_i)
    results.append(("neg_toggle_chain_tampered", r2["n_fail"] > 0
                    and any(c["name"] == "risk_toggle_escalation_anchored" and c["status"] == "FAIL"
                            for c in r2["checks"])))
    # 负对照 3：物理门开着 → RISK 必红
    bad_g = {"gate_after_probe": {"homed": True, "policy_enabled": False, "torque_enabled": False}}
    r3 = run(g=bad_g)
    results.append(("neg_gate_open", r3["n_fail"] > 0
                    and any(c["name"] == "risk_physical_gate_closed" and c["status"] == "FAIL"
                            for c in r3["checks"])))
    # 负对照 4：假设已部署 MCP → VERDICT 必红（防止「做了还说没做」）
    r4 = run(dep=True)
    results.append(("neg_mcp_deployed", r4["n_fail"] > 0
                    and any(c["name"] == "verdict_no_write_mcp" and c["status"] == "FAIL"
                            for c in r4["checks"])))

    print("SELFTEST %d/%d ALL_%s" % (
        sum(1 for _, ok in results if ok), len(results),
        "PASS" if all(ok for _, ok in results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if all(ok for _, ok in results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--spec-md")
    ap.add_argument("--intent-audit")
    ap.add_argument("--gate-probe")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not all((args.spec_md, args.intent_audit, args.gate_probe)):
        ap.error("need --spec-md --intent-audit --gate-probe")
    spec = open(args.spec_md, encoding="utf-8").read()
    intent = json.load(open(args.intent_audit, encoding="utf-8"))
    gate = json.load(open(args.gate_probe, encoding="utf-8"))
    r = check_all(spec, intent, gate)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(json.dumps(r, ensure_ascii=False, indent=2) + "\n")
    print("VERDICT %s PASS %d FAIL %d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
