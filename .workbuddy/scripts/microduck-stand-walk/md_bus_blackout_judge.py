#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""整机总线静默（all-ID blackout）分层归因判定器 —— 离线、零板写、零认证。

用途（2026-12-06 板重新在线但总线全灭触发）：
  SBC 层（SSH/ping）活、robotd 活，但 15 个舵机 + IMU200 全部 Sync Read 超时且
  rx_bytes=0 / bad_checksums=0。把「是不是烧坏」「是不是软件 bug」「下一步测什么」
  变成可复核的判据，不靠猜。

分层（自下而上，第一个 FAIL 即停）：
  B0 网络/SBC   SSH banner 真 + ping 通 + robotd active
  B1 串口呈现   /dev/ttyS2 存在且 stty 可开（设备节点层）
  B2 总线应答   有任意一个 ID 的 rx_bytes>0 或 joints 非空
  B3 控制环     ticks>0 且 healthy=true

B2 FAIL 时的归因（不判死因，只给可判定性）：
  - rx_bytes=0 且 bad_checksums=0 + 全 ID missing ⇒ 「整条总线无设备应答」，
    最可能是**舵机侧供电缺失/欠压关断/总线物理断开**（硬件域），
    不是 robotd 软件 bug（软件 bug 不会让 15 颗同时一个字节都不回）。
  - 但本工具**不宣称具体是供电还是接线**——那需要现场万用表/示波器，
    这里只输出 next 指令（量哪两个点），标 UNVERIFIED。

铁律：UNVERIFIED≠PASS、Absent fields are not evidence、accepted≠物理动作。
本工具只吃 JSON 观测文件，不连板、不认证、口令不进 argv。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVID = HERE.parents[1] / "evidence"
DEFAULT_OBS = EVID / "bus-blackout-observation-20261206.json"

NEXT = {
    "B0_NETWORK": "fix host network/proxy first (see md_board_link_diagnose.py); do not write board",
    "B1_TTY": "check /dev/ttyS2 node + dialout group + UART2 mux; do not write board",
    "B2_BUS_NO_REPLY": (
        "MEASURE at the servo bus: (1) battery/servo-rail voltage at HAT input "
        "(expect 7.4V nominal, <6.6V = cutoff); (2) continuity of DATA/GND "
        "between HAT J13/J14 and first servo. Power off before probing. "
        "Keep all physical interventions closed until the bus replies."
    ),
    "B3_CONTROL": "bus replies but control loop degraded: inspect robotd config/state",
    "NONE": "all layers pass; still keep physical gate closed",
}

LAYERS = ["B0_NETWORK", "B1_TTY", "B2_BUS_NO_REPLY", "B3_CONTROL"]


def find(o, key):
    if isinstance(o, dict):
        if key in o:
            return o[key]
        for v in o.values():
            r = find(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find(v, key)
            if r is not None:
                return r
    return None


def diag(obs):
    """纯函数：分层诊断，返回 verdict/断层层/下一步/可否低风险写。"""
    net = (obs.get("ssh_banner_ok") is True and obs.get("ping_ok") is True and
           obs.get("robotd_active") is True)
    tty = obs.get("ttyS2_present") is True
    # B2：任一眼nze 有应答即算总线活；全 missing + rx_bytes=0 才算静默
    any_reply = (obs.get("any_joint_reply") is True or
                 (obs.get("joints_len") or 0) > 0 or
                 (obs.get("rx_bytes") or 0) > 0)
    rx0 = obs.get("rx_bytes")
    bad_crc = obs.get("bad_checksums") or 0
    healthy = obs.get("healthy") is True
    ticks = obs.get("ticks") or 0

    layers = []
    layers.append({"layer": LAYERS[0], "status": "PASS" if net else "FAIL"})
    if not net:
        broken, detail = LAYERS[0], "B0_NET_OR_ROBOTD_DOWN"
    elif not tty:
        layers.append({"layer": LAYERS[1], "status": "FAIL"})
        broken, detail = LAYERS[1], "B1_TTY_NOT_PRESENT"
    elif not any_reply:
        layers.append({"layer": LAYERS[1], "status": "PASS"})
        layers.append({"layer": LAYERS[2], "status": "FAIL"})
        broken = LAYERS[2]
        detail = ("B2_ALL_IDS_SILENT_RX0" if rx0 == 0 and bad_crc == 0
                  else "B2_ALL_IDS_MISSING")
    elif not (healthy and ticks > 0):
        for name in LAYERS[1:3]:
            layers.append({"layer": name, "status": "PASS"})
        layers.append({"layer": LAYERS[3], "status": "FAIL"})
        broken, detail = LAYERS[3], "B3_HEALTH_DEGRADED"
    else:
        for name in LAYERS[1:]:
            layers.append({"layer": name, "status": "PASS"})
        broken, detail = None, None

    return {
        "verdict": "BUS_BLACKOUT" if broken == LAYERS[2] else (
            "BUS_LAYER_FAIL" if broken else "BUS_OK"),
        "broken_layer": broken,
        "broken_detail": detail,
        "layers": layers,
        "next": NEXT.get(broken or "NONE"),
        "can_write_low_risk_software": broken is None,
        "physical_gate_separate": True,
        "root_cause": "UNVERIFIED_ELECTRICAL_OR_WIRING" if broken == LAYERS[2] else "N/A",
    }


def run(obs, out=None):
    d = diag(obs)
    checks = []

    def add(n, ok, detail=""):
        checks.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": detail})

    add("obs_has_host", bool(obs.get("host")), str(obs.get("host")))
    add("sbc_reachable", obs.get("ssh_banner_ok") is True and obs.get("ping_ok") is True,
        "banner=%s ping=%s" % (obs.get("ssh_banner_ok"), obs.get("ping_ok")))
    add("robotd_active", obs.get("robotd_active") is True, str(obs.get("robotd_active")))
    add("ttyS2_present", obs.get("ttyS2_present") is True, str(obs.get("ttyS2_present")))
    # 2026-12-06 修正：自动采集器对无来源字段按 Absent≠evidence 留 None，
    # 不能因为没写 False 就把一份 rx=0/joints=0 的实测观测判成审计失败。
    # 与 diag() 的语义保持一致：只有显式 True 才算有应答；None 在
    # joints_len==0 且 rx_bytes==0 时不冒充应答，也不造假阴性。
    add("no_joint_reply", obs.get("any_joint_reply") is not True and
        (obs.get("joints_len") or 0) == 0 and obs.get("rx_bytes") == 0,
        "joints_len=%s rx=%s any_reply=%r" % (obs.get("joints_len"),
                                             obs.get("rx_bytes"), obs.get("any_joint_reply")))
    add("rx_bytes_zero", obs.get("rx_bytes") == 0, "rx=%s" % obs.get("rx_bytes"))
    add("no_bad_checksum", (obs.get("bad_checksums") or 0) == 0,
        "crc=%s" % obs.get("bad_checksums"))
    add("broken_at_bus", d["broken_layer"] == "B2_BUS_NO_REPLY",
        "broken=%s" % d["broken_layer"])
    add("detail_all_silent", d["broken_detail"] == "B2_ALL_IDS_SILENT_RX0",
        str(d["broken_detail"]))
    add("verdict_blackout", d["verdict"] == "BUS_BLACKOUT", d["verdict"])
    add("root_unverified", d["root_cause"] == "UNVERIFIED_ELECTRICAL_OR_WIRING",
        d["root_cause"])
    add("no_write_when_blackout", d["can_write_low_risk_software"] is False)
    add("next_is_measure_instruction", "MEASURE" in d["next"] and "Power off" in d["next"])
    add("next_no_write_token", not any(t in d["next"] for t in
        ("set_torque", "robot.enable", "0x0B", "HOME")))
    add("physical_gate_separate", d["physical_gate_separate"] is True)

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    res = {"verdict": "BUS_BLACKOUT_JUDGE_OK", "diag": d, "checks": checks,
           "n_pass": n_pass, "n_fail": len(checks) - n_pass}
    if out:
        p = Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(res, observation=obs), ensure_ascii=False, indent=2),
                     encoding="utf-8")
    return res


def selftest():
    checks = []

    def rec(n, ok, detail=""):
        checks.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": detail})

    good = {
        "host": "192.168.50.216", "ssh_banner_ok": True, "ping_ok": True,
        "robotd_active": True, "ttyS2_present": True, "any_joint_reply": False,
        "joints_len": 0, "rx_bytes": 0, "bad_checksums": 0,
        "healthy": False, "ticks": 0,
    }
    rec("pos_blackout", diag(good)["broken_layer"] == "B2_BUS_NO_REPLY")
    rec("neg_network_down", diag(dict(good, ping_ok=False))["broken_layer"] == "B0_NETWORK")
    rec("neg_tty_missing", diag(dict(good, ttyS2_present=False))["broken_layer"] == "B1_TTY")
    rec("neg_joint_reply", diag(dict(good, any_joint_reply=True))["broken_layer"] == "B3_CONTROL")
    rec("neg_rx_nonzero", diag(dict(good, rx_bytes=12))["broken_detail"] != "B2_ALL_IDS_SILENT_RX0")
    rec("neg_bad_crc", diag(dict(good, bad_checksums=3))["broken_detail"] != "B2_ALL_IDS_SILENT_RX0")
    rec("neg_no_write_when_ok", diag(dict(good, any_joint_reply=True, healthy=True, ticks=5))[
        "can_write_low_risk_software"] is True)
    # 负对照：自动采集器对无来源字段留 None 时，只要 rx=0/joints=0 仍须全绿；
    # 反过来显式 True 必须把 no_joint_reply 判红，防止放宽成永远 PASS。
    absent = run(dict(good, any_joint_reply=None))
    rec("pos_absent_any_reply_accepted", absent["n_fail"] == 0,
        "n_fail=%d" % absent["n_fail"])
    explicit = run(dict(good, any_joint_reply=True))
    rec("neg_explicit_reply_rejected", any(
        c["name"] == "no_joint_reply" and c["status"] == "FAIL"
        for c in explicit["checks"]), "any_reply=True must fail no_joint_reply")
    rec("pos_real_evidence", run(json.loads(DEFAULT_OBS.read_text(encoding="utf-8")))["n_fail"] == 0)
    npass = sum(1 for c in checks if c["status"] == "PASS")
    print("SELFTEST %d/%d %s" % (npass, len(checks),
                                 "ALL_PASS" if npass == len(checks) else "FAIL"))
    for c in checks:
        if c["status"] == "FAIL":
            print("FAIL %s %s" % (c["name"], c["detail"][:80]))
    return 0 if npass == len(checks) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description="整机总线静默分层归因（离线、零板写）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--obs", default=str(DEFAULT_OBS))
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    obs = json.loads(Path(a.obs).read_text(encoding="utf-8"))
    res = run(obs, a.out)
    print("%s %s broken=%s detail=%s n_pass=%d n_fail=%d" %
          (res["verdict"], res["diag"]["verdict"], res["diag"]["broken_layer"],
           res["diag"]["broken_detail"], res["n_pass"], res["n_fail"]))
    print("next: %s" % res["diag"]["next"])
    return 0 if res["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
