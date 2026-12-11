#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板上线稳态判定器：区分「舵机上线」「可启 policy」「零位已本机校准」三件事。

铁律：UNVERIFIED≠PASS、舵机 fresh≠可走、contract 声明零位≠本机物理零位、
healthy=false 的根因必须点名，不许糊成一句「板子在线」。

输入：online-probe.json（busStatus/health/model）+ 可选 velstand-contract-read.json。
selftest 含负对照：把 fresh/health/contract 改坏必须变红；CLI --run 真跑。
"""
import json
import os
import sys

PASS_SERVO = "SERVO_BUS_ONLINE"
PASS_GATE = "POLICY_GATE_READY"
CALIB_SAMPLE = "ZERO_FINGERPRINT_SAMPLE"


def _get(d, *path):
    cur = d
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def judge(probe, contract=None, sample_fingerprint=(2281, 2176, 1372, 1599)):
    out = {"verdict": "UNVERIFIED", "servo_online": False, "policy_gate": "BLOCKED",
           "zero_state": "UNKNOWN", "health_reason": None, "reasons": []}

    bs = _get(probe, "rpc", "robot.busStatus", "result") or {}
    nat = bs.get("native") if isinstance(bs, dict) else None
    nat = nat if isinstance(nat, dict) else {}
    health = _get(probe, "rpc", "robot.health", "result") or {}
    health = health if isinstance(health, dict) else {}

    joints = nat.get("joints") if isinstance(nat.get("joints"), list) else []
    n = len(joints)
    all_fresh = bool(nat.get("all_joints_fresh"))
    fresh_cnt = sum(1 for j in joints if isinstance(j, dict) and j.get("feedback_fresh"))
    missing_cnt = sum(1 for j in joints if isinstance(j, dict) and (j.get("consecutive_missing") or 0) > 0)
    volts = [j.get("volts") for j in joints if isinstance(j, dict) and isinstance(j.get("volts"), (int, float))]

    # 1) 舵机总线是否真上线（只读实证）
    servo_ok = (n == 15 and all_fresh and fresh_cnt == 15 and missing_cnt == 0
                and bool(volts) and min(volts) > 6.8)
    out["servo_online"] = servo_ok
    out["joint_count"] = n
    out["fresh_count"] = fresh_cnt
    out["missing_count"] = missing_cnt
    out["volts_min"] = min(volts) if volts else None
    if not servo_ok:
        out["reasons"].append("servo_bus_not_online")

    # 2) policy gate 是否可启（gate 条件 + health）
    hg = bs.get("home_start_guard") if isinstance(bs, dict) else None
    hg = hg if isinstance(hg, dict) else {}
    out["home_ready"] = bool(hg.get("ready"))
    out["homed"] = bool(bs.get("homed")) if isinstance(bs, dict) else False
    out["torque_enabled"] = bool(nat.get("torque_enabled"))
    healthy = bool(health.get("healthy"))
    out["healthy"] = healthy
    out["health_reason"] = health.get("reason")
    # homed 必需；torque_enabled 此刻可为 false（启 policy 先 init），不据此否决
    gate_ok = healthy and out["home_ready"] and out["homed"]
    if gate_ok:
        out["policy_gate"] = PASS_GATE
    else:
        if not healthy:
            out["reasons"].append("health_false")
        if not out["home_ready"]:
            out["reasons"].append("home_not_ready")
        if not out["homed"]:
            out["reasons"].append("not_homed")

    # 3) 零位是否本机校准：contract 声明的 zero_raw 命中样机指纹 ⇒ 不可继承
    if contract is not None:
        hc = _get(contract, "contract", "hardware_calibration", "data", "joints") or []
        zvals = [j.get("zero_raw") for j in hc if isinstance(j, dict) and j.get("zero_raw") is not None]
        hits = [v for v in sample_fingerprint if v in zvals]
        out["zero_contract_hits"] = hits
        out["zero_contract_count"] = len(zvals)
        if hits:
            out["zero_state"] = CALIB_SAMPLE
            out["reasons"].append("contract_zero_is_sample_fingerprint")
        else:
            out["zero_state"] = "NO_SAMPLE_FINGERPRINT"
    else:
        out["reasons"].append("contract_not_provided")

    # 总判定：只有 SERVO_ONLINE 是此工具的 PASS；policy_gate/zero 是独立维度
    if servo_ok:
        out["verdict"] = PASS_SERVO
    return out


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    good = {
        "rpc": {
            "robot.busStatus": {"status": "OK", "result": {
                "homed": True, "home_start_guard": {"ready": True},
                "native": {"all_joints_fresh": True, "torque_enabled": False,
                           "joints": [{"feedback_fresh": True, "consecutive_missing": 0,
                                       "volts": 8.0, "id": i} for i in range(15)]}}},
            "robot.health": {"status": "OK", "result": {"healthy": True}},
            "robot.safeToRestart": {"status": "OK", "result": {"safe": True}},
        }
    }
    good_contract = {"contract": {"hardware_calibration": {"data": {"joints": [
        {"id": 33, "zero_raw": 1599}, {"id": 34, "zero_raw": 1372}]}}}}

    r = judge(good, good_contract)
    ck("good_servo_online", r["verdict"], PASS_SERVO)
    ck("good_policy_gate", r["policy_gate"], PASS_GATE)
    ck("good_zero_sample", r["zero_state"], CALIB_SAMPLE)

    # 负对照：fresh 改坏必须 servo_offline
    bad = json.loads(json.dumps(good))
    bad["rpc"]["robot.busStatus"]["result"]["native"]["joints"][0]["feedback_fresh"] = False
    ck("neg_fresh_broken", judge(bad, good_contract)["servo_online"], False)

    # 负对照：电压低
    bad2 = json.loads(json.dumps(good))
    for j in bad2["rpc"]["robot.busStatus"]["result"]["native"]["joints"]:
        j["volts"] = 6.5
    ck("neg_low_voltage", judge(bad2, good_contract)["servo_online"], False)

    # 负对照：health=false ⇒ gate blocked（即使 servo online）
    bad3 = json.loads(json.dumps(good))
    bad3["rpc"]["robot.health"]["result"]["healthy"] = False
    bad3["rpc"]["robot.health"]["result"]["reason"] = "policy unavailable"
    r3 = judge(bad3, good_contract)
    ck("neg_health_gate", r3["policy_gate"], "BLOCKED")
    ck("neg_health_reason_kept", r3["health_reason"], "policy unavailable")

    # 负对照：not homed ⇒ gate blocked
    bad4 = json.loads(json.dumps(good))
    bad4["rpc"]["robot.busStatus"]["result"]["homed"] = False
    ck("neg_not_homed", judge(bad4, good_contract)["policy_gate"], "BLOCKED")

    # 负对照：contract 无样机指纹 ⇒ zero_state 不误报
    clean_contract = {"contract": {"hardware_calibration": {"data": {"joints": [
        {"id": 33, "zero_raw": 900}, {"id": 34, "zero_raw": 901}]}}}}
    ck("neg_no_sample_fp", judge(good, clean_contract)["zero_state"], "NO_SAMPLE_FINGERPRINT")

    ok = all(p for _, p, _, _ in checks)
    for name, passed, got, want in checks:
        print("  [%-4s] %-26s got=%s want=%s" % ("PASS" if passed else "FAIL", name, got, want))
    print("SELFTEST %d/%d %s" % (sum(1 for _, p, _, _ in checks if p), len(checks),
                                 "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main():
    ap_args = sys.argv[1:]
    if "--selftest" in ap_args:
        return selftest()
    if "--run" not in ap_args:
        print("usage: --selftest | --run <online-probe.json> [--contract <velstand.json>]")
        return 2
    i = ap_args.index("--run")
    if i + 1 >= len(ap_args):
        print("MISSING_PROBE")
        return 2
    probe = json.load(open(ap_args[i + 1], encoding="utf-8"))
    contract = None
    if "--contract" in ap_args:
        j = ap_args.index("--contract")
        if j + 1 < len(ap_args):
            contract = json.load(open(ap_args[j + 1], encoding="utf-8"))
    r = judge(probe, contract)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
