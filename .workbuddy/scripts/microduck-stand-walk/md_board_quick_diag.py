#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上电后一键两层只读诊断：网络层(board-link) + 总线层(bus-blackout) 合并结论。

动机（2026-12-06）：每轮上板都要人工重复「网络层分层排障 + 总线静默归因」两套
判定，且两判定器各自独立输出，没有一个统一入口回答「现在能不能写板/下一步测什么」。
本工具把两个已有纯判定器 diag() 聚合起来，一条命令给两层 verdict + 可否低风险写 +
下一步指令。**不重复实现判定逻辑**，只做编排与合并。

边界（红线）：
  - 只吃两份观测 JSON，不连板、不认证、口令不进 argv/日志/证据。
  - 复用 md_board_link_diagnose.diag / md_bus_blackout_judge.diag，判定逻辑单一来源。
  - 任一物理写动作永不由此工具产生；physical_gate_separate 恒 True。
  - UNVERIFIED / INCONCLUSIVE / 缺字段一律不放行（不把缺失当 PASS）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVID = HERE.parents[1] / "evidence"
LINK_OBS = EVID / "board-link-observation-20261206-1805.json"
BUS_OBS = EVID / "bus-blackout-observation-20261206.json"

sys.path.insert(0, str(HERE))
import md_board_link_diagnose as link
import md_bus_blackout_judge as bus

WRITE_TOKENS = ("set_torque", "robot.enable", "0x0B", "--apply", "--write", "toggle\":true")


def quick(obs_link, obs_bus):
    """纯函数：合并两层诊断结论。"""
    l = link.diag(obs_link)
    b = bus.diag(obs_bus)
    link_ok = l["verdict"] == "BOARD_LINK_OK"
    bus_ok = b["verdict"] == "BUS_OK"
    can_write = link_ok and bus_ok and l["can_write_low_risk_software"] and b["can_write_low_risk_software"]
    if can_write:
        verdict = "BOARD_READY_LOW_RISK_ONLY"
    elif not link_ok:
        # 关键归类：link 断在 L3_SERVICE_BUS 且 bus 判总线静默时，真根因在总线层，
        # 不是网络链路（L0-L2 已 PASS）。不能把「网络通但总线静默」误报成网络断。
        if l["broken_layer"] == "L3_SERVICE_BUS" and b["broken_layer"] == "B2_BUS_NO_REPLY":
            verdict = "BOARD_NOT_READY_BUS"
        else:
            verdict = "BOARD_NOT_READY_NETWORK"
    elif not bus_ok:
        verdict = "BOARD_NOT_READY_BUS"
    else:
        verdict = "BOARD_NOT_READY"
    next_steps = [l["next"], b["next"]]
    return {
        "verdict": verdict,
        "link": {"verdict": l["verdict"], "broken_layer": l["broken_layer"],
                 "broken_detail": l["broken_detail"], "next": l["next"]},
        "bus": {"verdict": b["verdict"], "broken_layer": b["broken_layer"],
                "broken_detail": b["broken_detail"], "root_cause": b["root_cause"],
                "next": b["next"]},
        "can_write_low_risk_software": can_write,
        "physical_gate_separate": True,
        "next_steps": next_steps,
        "ship_verdict": "NOT_SHIPPABLE",
    }


def run(obs_link, obs_bus, out=None):
    d = quick(obs_link, obs_bus)
    checks = []

    def add(n, ok, detail=""):
        checks.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": detail})

    add("obs_link_has_host", bool(obs_link.get("host")))
    add("obs_bus_has_host", bool(obs_bus.get("host")))
    # 正对照：两层都好才放行低风险写
    good_link = {"host": "h", "tcp22_open": True, "neg_port_9999_closed": True,
                 "banner": "SSH-2.0-OpenSSH_9.3", "banner_error": "",
                 "ssh_auth_ok": True, "hostkey_verified": True,
                 "services_active": True, "bus_fresh": True}
    good_bus = {"host": "h", "ssh_banner_ok": True, "ping_ok": True, "robotd_active": True,
                "ttyS2_present": True, "any_joint_reply": True, "joints_len": 15,
                "rx_bytes": 100, "bad_checksums": 0, "healthy": True, "ticks": 5}
    add("pos_both_ok_ready", quick(good_link, good_bus)["verdict"] == "BOARD_READY_LOW_RISK_ONLY")
    add("pos_both_ok_can_write", quick(good_link, good_bus)["can_write_low_risk_software"] is True)
    # 负对照：任一层坏都不放行
    add("neg_link_bad_blocks_write",
        quick(dict(good_link, tcp22_open=False), good_bus)["verdict"] == "BOARD_NOT_READY_NETWORK")
    add("neg_bus_bad_blocks_write",
        quick(good_link, dict(good_bus, rx_bytes=0, bad_checksums=0, joints_len=0,
                              any_joint_reply=False, healthy=False, ticks=0))["verdict"] == "BOARD_NOT_READY_BUS")
    add("neg_missing_field_not_ready", quick(good_link, {"host": "h"})["can_write_low_risk_software"] is False)
    add("physical_gate_always_separate", d["physical_gate_separate"] is True)
    add("ship_always_not_shippable", d["ship_verdict"] == "NOT_SHIPPABLE")
    # 写 token 不得出现在输出结论/next 文案（next 里原判定器已去写 token）
    text = json.dumps(d, ensure_ascii=False)
    add("no_write_token_in_verdict", not any(t in text for t in WRITE_TOKENS))
    npass = sum(1 for c in checks if c["status"] == "PASS")
    res = {"verdict": "BOARD_QUICK_DIAG_OK", "diag": d, "checks": checks,
           "n_pass": npass, "n_fail": len(checks) - npass}
    if out:
        Path(out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def selftest():
    checks = []

    def rec(n, ok, detail=""):
        checks.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": detail})

    # 真证据存在且能跑通合并
    if LINK_OBS.exists() and BUS_OBS.exists():
        ol = json.loads(LINK_OBS.read_text(encoding="utf-8"))
        ob = json.loads(BUS_OBS.read_text(encoding="utf-8"))
        r = run(ol, ob)
        rec("pos_real_evidence_no_fail", r["n_fail"] == 0, "%s %d/%d" % (r["verdict"], r["n_pass"], r["n_fail"]))
        rec("pos_real_evidence_not_ready", r["diag"]["verdict"] != "BOARD_READY_LOW_RISK_ONLY")
        rec("pos_real_evidence_no_write", r["diag"]["can_write_low_risk_software"] is False)
        # 归类区分：当前真状态=网络通+总线静默，必须归 BUS，不能误报 NETWORK
        rec("pos_real_classified_bus_not_network",
            r["diag"]["verdict"] == "BOARD_NOT_READY_BUS", r["diag"]["verdict"])
        # 负对照：把网络改成假 OPEN ⇒ 必须归 NETWORK（证明归类逻辑真在分流）
        fake_net = dict(ol, fake_ip_tcp22_open=True, banner="", banner_error="Error reading SSH protocol banner[WinError 10054]")
        rec("neg_fake_open_classified_network",
            quick(fake_net, json.loads(BUS_OBS.read_text(encoding="utf-8")))["verdict"] == "BOARD_NOT_READY_NETWORK")
    else:
        rec("pos_real_evidence_no_fail", False, "obs files missing")
    # 改坏必红
    good_link = {"host": "h", "tcp22_open": True, "neg_port_9999_closed": True,
                 "banner": "SSH-2.0-OpenSSH_9.3", "banner_error": "",
                 "ssh_auth_ok": True, "hostkey_verified": True,
                 "services_active": True, "bus_fresh": True}
    good_bus = {"host": "h", "ssh_banner_ok": True, "ping_ok": True, "robotd_active": True,
                "ttyS2_present": True, "any_joint_reply": True, "joints_len": 15,
                "rx_bytes": 100, "bad_checksums": 0, "healthy": True, "ticks": 5}
    rec("neg_fake_ip_overrides_ready",
        quick(dict(good_link, fake_ip_tcp22_open=True), good_bus)["can_write_low_risk_software"] is False)
    rec("neg_all_bus_silent_blocks",
        quick(good_link, dict(good_bus, rx_bytes=0, bad_checksums=0, joints_len=0,
                              any_joint_reply=False, healthy=False, ticks=0))["can_write_low_risk_software"] is False)
    npass = sum(1 for c in checks if c["status"] == "PASS")
    print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if npass == len(checks) else "FAIL"))
    for c in checks:
        if c["status"] == "FAIL":
            print("FAIL %s %s" % (c["name"], c["detail"][:80]))
    return 0 if npass == len(checks) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="上电后一键两层只读诊断（网络层+总线层，零板写）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--link-obs", default=str(LINK_OBS))
    ap.add_argument("--bus-obs", default=str(BUS_OBS))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    ol = json.loads(Path(a.link_obs).read_text(encoding="utf-8"))
    ob = json.loads(Path(a.bus_obs).read_text(encoding="utf-8"))
    res = run(ol, ob, a.out)
    d = res["diag"]
    print("%s verdict=%s can_write=%s link=%s bus=%s n_pass=%d n_fail=%d" %
          (res["verdict"], d["verdict"], d["can_write_low_risk_software"],
           d["link"]["verdict"], d["bus"]["verdict"], res["n_pass"], res["n_fail"]))
    print("ship=%s physical_gate_separate=%s" % (d["ship_verdict"], d["physical_gate_separate"]))
    for s in d["next_steps"]:
        print("next: %s" % s[:160])
    return 0 if res["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
