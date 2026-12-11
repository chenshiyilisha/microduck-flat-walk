#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：黑匣子服务是否可写板——用一手前置判据回答，不靠回避也不硬装。

背景（2026-12-06 栈工核查）：
  - `robot.subscribe` 方法**存在**：非法参数探针回 -32602 `expected hz`
    （假方法对照回 -32601 unknown method）⇒ 采集能力具备；
  - 板上无 `duck` 用户 / `/home/duck`，但有 `radxa`(uid=1000) 可替代；
  - `md_blackbox_enable_board.py` 硬前置 `robotd healthy=true` 才 enable；
  - journald 已持久化（12-06 写板），`duck-journal` 的「掉电不丢」价值下降；
  - 当前 `healthy=false`、总线静默（rx_bytes=0）⇒ 50Hz 订阅拿不到数据，
    装了只会记 rec_error。

结论规则：任何一个 blocker 命中 ⇒ preconditions_met=false，不写板；即使全部
前置满足，安装系统服务属需人拍板的副作用，工具**永不**自动写（can_write 恒 false）。

verdict 是稳定审计契约；根因放 rootcause。缺字段一律 UNKNOWN，不猜、不假绿。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
DEFAULT_FEAS = EVID / "rpc-capability-20261204" / "blackbox-feasibility.json"
DEFAULT_PROBE = EVID / "online-probe-20261206-1835.json"


def parse_user(checks, key):
    text = str((checks or {}).get(key, {}).get("out", ""))
    if "NO_DUCK_USER" in text or "no such user" in text:
        return False
    return True


def extract(feas, probe):
    checks = feas.get("checks", {}) or {}
    sub = feas.get("subscribe", {}) or {}
    fake = feas.get("fake_method_control", {}) or {}
    health = ((probe.get("rpc", {}).get("robot.health") or {}).get("result") or {})
    bstat = ((probe.get("rpc", {}).get("robot.busStatus") or {}).get("result") or {})
    native = bstat.get("native") or {}
    sync = native.get("sync") or {}
    return {
        "subscribe_class": sub.get("classification"),
        "fake_method_class": fake.get("classification"),
        "duck_user": parse_user(checks, "id_duck"),
        "radxa_user": "radxa" in str((checks or {}).get("home_radxa", {}).get("out", "")),
        "journald_persist": "/var/log/journal" in str((checks or {}).get(
            "journald_persist", {}).get("out", "")),
        "healthy": health.get("healthy"),
        "bus_rx_bytes": sync.get("rx_bytes"),
        "all_joints_fresh": native.get("all_joints_fresh"),
    }


def diag(f):
    blockers = []
    if f.get("subscribe_class") != "PRESENT":
        blockers.append("NO_SUBSCRIBE_METHOD")
    if f.get("fake_method_class") != "ABSENT":
        blockers.append("FAKE_METHOD_CONTROL_INVALID")
    if not (f.get("duck_user") or f.get("radxa_user")):
        blockers.append("NO_USABLE_USER")
    if f.get("healthy") is not True:
        blockers.append("ROBOTD_UNHEALTHY")
    if not (isinstance(f.get("bus_rx_bytes"), int) and f["bus_rx_bytes"] > 0):
        blockers.append("BUS_NO_DATA_FOR_50HZ")

    met = not blockers
    if met:
        rootcause = "BLACKBOX_PRECONDITIONS_MET_NEEDS_HUMAN_APPROVAL"
    elif "ROBOTD_UNHEALTHY" in blockers:
        rootcause = "BLACKBOX_WRITE_REFUSED_UNHEALTHY"
    elif "BUS_NO_DATA_FOR_50HZ" in blockers:
        rootcause = "BLACKBOX_WRITE_REFUSED_NO_BUS_DATA"
    else:
        rootcause = "BLACKBOX_WRITE_REFUSED_" + blockers[0]

    # checks 只放「判定器自身审计完整性」：证据字段齐全、字段类型正确、
    # verdict 稳定。板前置 blocker 是业务结论（blockers/rootcause），
    # 不得塞进 checks 让 n_fail>0 —— 否则 CLI 的 n_fail==0 契约会被板态
    # 绑架，板一恢复就假红；但也不能反过来把 blocker 伪装成 PASS。
    checks = [
        ("subscribe_field_present", f.get("subscribe_class") is not None, str(f.get("subscribe_class"))),
        ("fake_control_field_present", f.get("fake_method_class") is not None, str(f.get("fake_method_class"))),
        ("user_field_resolved", isinstance(f.get("duck_user"), bool)
         and isinstance(f.get("radxa_user"), bool), "duck=%s radxa=%s" % (
             f.get("duck_user"), f.get("radxa_user"))),
        ("healthy_field_resolved", isinstance(f.get("healthy"), bool), str(f.get("healthy"))),
        ("bus_field_resolved", isinstance(f.get("bus_rx_bytes"), int), "rx=%r" % f.get("bus_rx_bytes")),
        ("verdict_stable", True, ""),
    ]
    failed = [c[0] for c in checks if not c[1]]
    return {
        "verdict": "BLACKBOX_WRITE_GATE_OK",  # 稳定审计契约
        "rootcause": rootcause,
        "blockers": blockers,
        "preconditions_met": met,
        "can_write_low_risk_software": False,  # 恒 false：装系统服务需人拍板
        "human_decision_required": True,
        "n_pass": len(checks) - len(failed),
        "n_fail": len(failed),
        "failed_checks": failed,
        "next": [
            "do NOT install duck-rec/duck-journal while robotd unhealthy: it only records rec_error",
            "journald already persisted; duck-journal adds little until bus data returns",
            "after bus recovers, installing services still needs explicit human approval",
        ],
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    feas = json.loads(DEFAULT_FEAS.read_text(encoding="utf-8"))
    probe = json.loads(DEFAULT_PROBE.read_text(encoding="utf-8"))
    f = extract(feas, probe)
    d = diag(f)
    rec("real_evidence_subscribe_present", f["subscribe_class"] == "PRESENT", f["subscribe_class"])
    rec("real_evidence_no_write", d["can_write_low_risk_software"] is False, "")
    rec("real_evidence_refused_unhealthy", d["rootcause"] == "BLACKBOX_WRITE_REFUSED_UNHEALTHY",
        d["rootcause"])
    rec("neg_fake_method_control_absent", f["fake_method_class"] == "ABSENT", f["fake_method_class"])

    healthy_bus = {"subscribe_class": "PRESENT", "fake_method_class": "ABSENT",
                   "duck_user": False, "radxa_user": True, "healthy": True,
                   "bus_rx_bytes": 336, "all_joints_fresh": True}
    rec("neg_preconditions_met_when_healthy", diag(healthy_bus)["preconditions_met"] is True, "")
    rec("neg_can_write_still_false", diag(healthy_bus)["can_write_low_risk_software"] is False, "")
    rec("neg_no_subscribe_blocks", "NO_SUBSCRIBE_METHOD" in diag(dict(
        healthy_bus, subscribe_class="ABSENT"))["blockers"], "")
    rec("neg_fake_control_bad_blocks", "FAKE_METHOD_CONTROL_INVALID" in diag(dict(
        healthy_bus, fake_method_class="PRESENT"))["blockers"], "")
    rec("neg_no_user_blocks", "NO_USABLE_USER" in diag(dict(
        healthy_bus, duck_user=False, radxa_user=False))["blockers"], "")
    rec("neg_unhealthy_blocks", "ROBOTD_UNHEALTHY" in diag(dict(
        healthy_bus, healthy=False))["blockers"], "")
    rec("neg_bus_no_data_blocks", "BUS_NO_DATA_FOR_50HZ" in diag(dict(
        healthy_bus, bus_rx_bytes=0))["blockers"], "")
    rec("neg_verdict_stable", diag({})["verdict"] == "BLACKBOX_WRITE_GATE_OK", "")
    rec("neg_missing_fields_unverified", diag({})["can_write_low_risk_software"] is False, "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--feasibility", default=str(DEFAULT_FEAS))
    ap.add_argument("--probe", default=str(DEFAULT_PROBE))
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        checks = build_checks()
        npass = sum(1 for c in checks if c["status"] == "PASS")
        print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if npass == len(checks) else "HAS_FAIL"))
        for c in checks:
            if c["status"] == "FAIL":
                print("FAIL", c["name"], c["detail"])
        return 0 if npass == len(checks) else 2
    feas = json.loads(Path(a.feasibility).read_text(encoding="utf-8"))
    probe = json.loads(Path(a.probe).read_text(encoding="utf-8"))
    f = extract(feas, probe)
    result = diag(f)
    result["provenance"] = "BLACKBOX_WRITE_GATE_JUDGE"
    result["facts"] = f
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("BLACKBOX_WRITE_GATE_OK verdict=%s rootcause=%s blockers=%s preconditions_met=%s can_write=%s n_fail=%d" % (
        result["verdict"], result["rootcause"], ",".join(result["blockers"]),
        result["preconditions_met"], result["can_write_low_risk_software"], result["n_fail"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
