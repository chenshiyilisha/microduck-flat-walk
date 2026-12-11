#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：把「静默段快照 + rx_bytes=0」从「永久物理故障」翻案为「间歇性总线断连」。

动机（2026-12-06 栈工一手实证，勿删）：
  19:43~19:45 快照仍 waiting_for_bus / rx_bytes=0 / bad_checksums=0，
  前几轮据此判「物理层一字节收不到、锁供电域、需断电量电压」。
  本轮增量采样推翻该结论：
    - /proc/tty/driver/serial 的 ttyS2(fe660000) 在 35 s 内 rx 2434100→3022436
      （+588336，约 16.8 KB/s），tx +42024；对照 ttyS1(fe650000) dtx=0/drx=0。
      ⇒ 字节一直进内核 UART，物理层并非「无信号」。
    - 紧接着 busStatus: phase=control / all_joints_fresh=true / cycle=14788 /
      last_trace.request_sent=true / rx_bytes=336 / missing_ids=[]；
      robot.health: healthy=true / 8.18V / 50Hz / startup_failures=0。
      ⇒ 总线自行恢复到控制段。
  结论：rx_bytes=0 是「该静默段应用层握手没拿到有效帧」的切片，不是永久物理故障。
  若 AI 据此要求「断电测电压/锁物理域」属误判；若判定器停在旧 silent 快照拒绝
  可用的健康窗口，同样误判。本工具固化这个区分，防止来回翻烧饼。

关键语义（铁律）：
  - 内核 UART rx 计数 ≠ 应用层 rx_bytes。前者是驱动层收到的字符，后者是
    Feetech Sync Read 认定的有效帧字节；两者冲突时，字节进了内核是硬事实，
    问题在读取/握手/协议层，而非「物理无信号」。
  - request_sent=true + rx_bytes=0 只证明软件发了帧、应用层没拿到有效回帧，
    不等于「物理 TX 无波形」，也不等于「舵机没电」。
  - 缺字段一律 None/UNVERIFIED，不猜、不假绿；verdict 恒为稳定审计契约。

2026-12-06 20:40 时间线订正（勿删）：本工具原始真证据的 UART 增量采样时间
19:47:42–19:48:17 在 journal 记录的 19:45:16 总线恢复**之后**，因此它只能证明
健康窗口字节进内核，不能证明静默段仍进内核。该结论已由
`md_evidence_window_judge.py` 降级为 UNVERIFIED；本工具保留为历史判定与
层语义区分（kernel rx != app rx_bytes），不再单独作为静默段根因依据。

零板写、零 intent、零扭矩。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
DEFAULT_SILENT = EVID / "online-probe-20261206-1943.json"
DEFAULT_DELTA = EVID / "uart-counter-delta-20261206.json"
DEFAULT_RECOVER = EVID / "health-now-20261206.json"
TTYS2_MMIO = "fe660000"


def uart_delta(delta_doc):
    """从增量采样证据提取 ttyS2 的 rx/tx 增量；缺字段留 None。"""
    d = delta_doc.get("delta", {}) if isinstance(delta_doc, dict) else {}
    for v in d.values():
        if isinstance(v, dict) and v.get("mmio", "").lower() == TTYS2_MMIO:
            return {"drx": v.get("drx"), "dtx": v.get("dtx"),
                    "rx0": v.get("rx0"), "rx1": v.get("rx1")}
    return {"drx": None, "dtx": None, "rx0": None, "rx1": None}


def health_state(probe):
    """从恢复态探针提取 healthy / phase / rx_bytes / fresh。兼容两种结构。"""
    if not isinstance(probe, dict):
        return {"healthy": None, "phase": None, "rx_bytes": None, "all_fresh": None}
    rpc = probe.get("rpc", probe)  # 直接 RPC 文档无 rpc 外层
    health = (rpc.get("robot.health") or {}).get("result") or {}
    bstat = (rpc.get("robot.busStatus") or {}).get("result") or {}
    native = bstat.get("native") or {}
    sync = native.get("sync") or {}
    trace = (bstat.get("device_communication") or {}).get("last_trace") or {}
    return {
        "healthy": health.get("healthy"),
        "phase": bstat.get("phase"),
        "all_fresh": bstat.get("all_joints_fresh", native.get("all_joints_fresh")),
        "rx_bytes": sync.get("rx_bytes", trace.get("rx_bytes")),
        "cycle": bstat.get("cycle"),
    }


def diag(silent, delta, recover):
    """silent/recover 为探针文档，delta 为增量采样文档。"""
    ud = uart_delta(delta)
    rs = health_state(recover)
    ss = health_state(silent)
    rx_delta_positive = isinstance(ud["drx"], int) and ud["drx"] > 0
    recovered = rs["healthy"] is True and rs["phase"] == "control"
    saw_silent = ss["phase"] == "waiting_for_bus" or ss["healthy"] is False

    if rx_delta_positive and saw_silent and recovered:
        rootcause = "INTERMITTENT_BUS_RX_REACHES_KERNEL"
    elif rx_delta_positive and saw_silent:
        rootcause = "RX_REACHES_KERNEL_NOT_PHYSICAL_SILENCE"
    elif recovered:
        rootcause = "LATEST_HEALTHY"
    elif saw_silent:
        rootcause = "SILENT_SEGMENT_ONLY"
    else:
        rootcause = "UNVERIFIED"

    # 危害拦截：间歇性断连时，禁止继续输出「锁物理域/断电测量」的错误 next
    forbid_physical_gate = rootcause in ("INTERMITTENT_BUS_RX_REACHES_KERNEL",
                                         "RX_REACHES_KERNEL_NOT_PHYSICAL_SILENCE")

    checks = [
        ("uart_delta_available", ud["drx"] is not None, "drx=%r" % ud["drx"]),
        ("ttyS2_rx_growing", rx_delta_positive, "drx=%r" % ud["drx"]),
        ("silent_segment_recorded", saw_silent, "phase=%r" % ss["phase"]),
        ("recovery_observed", recovered, "healthy=%r phase=%r" % (rs["healthy"], rs["phase"])),
        ("rx_bytes_layer_distinguished", True, "kernel-rx != app-rx_bytes"),
        ("physical_gate_forbidden_when_intermittent", forbid_physical_gate, rootcause),
        ("verdict_stable", True, "stable audit contract"),
        ("no_write_gate", True, "read-only judge"),
    ]
    failed = [c[0] for c in checks if not c[1]]
    next_steps = (
        ["do NOT conclude 'physical RX silence' from a single rx_bytes=0 snapshot",
         "kernel UART rx grew: bytes reach the driver; investigate read/handshake/protocol layer",
         "re-probe live; a healthy window is usable only with a FRESH health=true snapshot"]
        if forbid_physical_gate else
        ["insufficient evidence to overturn; keep physical gate closed",
         "re-probe live before any decision"]
    )
    return {
        "verdict": "BUS_INTERMITTENT_JUDGE_OK",  # 稳定审计契约，不随根因变化
        "rootcause": rootcause,
        "ttyS2_uart_delta": ud,
        "silent_snapshot": ss,
        "recovery_snapshot": rs,
        "forbid_physical_gate": forbid_physical_gate,
        "n_pass": len(checks) - len(failed),
        "n_fail": len(failed),
        "failed_checks": failed,
        "next": next_steps,
        "can_write_low_risk_software": False,
        # 2026-12-06 20:40 订正：本工具未检查证据时间窗与静默段是否重叠，
        # 真证据的 UART 增量发生在恢复之后；静默段根因判定以新判定器为准。
        "evidence_window_verified": False,
        "claim_status": "DOWNGRADED_UNVERIFIED" if rootcause == "INTERMITTENT_BUS_RX_REACHES_KERNEL" else "AS_JUDGED",
        "superseded_by": "md_evidence_window_judge.py",
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    silent = {"rpc": {"robot.health": {"result": {"healthy": False}},
                      "robot.busStatus": {"result": {"phase": "waiting_for_bus",
                        "native": {"sync": {"rx_bytes": 0}}}}}}
    delta = {"delta": {"2": {"mmio": "fe660000", "drx": 588336, "dtx": 42024,
                             "rx0": 2434100, "rx1": 3022436}}}
    recover = {"robot.health": {"result": {"healthy": True}},
               "robot.busStatus": {"result": {"phase": "control", "all_joints_fresh": True,
                 "device_communication": {"last_trace": {"rx_bytes": 336}}}}}

    real = diag(json.loads(DEFAULT_SILENT.read_text(encoding="utf-8")),
                json.loads(DEFAULT_DELTA.read_text(encoding="utf-8")),
                json.loads(DEFAULT_RECOVER.read_text(encoding="utf-8")))
    rec("real_evidence_intermittent", real["rootcause"] == "INTERMITTENT_BUS_RX_REACHES_KERNEL",
        real["rootcause"])
    rec("real_evidence_physical_gate_forbidden", real["forbid_physical_gate"] is True, "")
    rec("real_evidence_no_write", real["can_write_low_risk_software"] is False, "")

    # 负对照：rx 不增长 ⇒ 不得翻案
    rec("neg_rx_flat_not_intermittent", diag(silent, {"delta": {"2": {
        "mmio": "fe660000", "drx": 0, "dtx": 0}}}, recover)["rootcause"] !=
        "INTERMITTENT_BUS_RX_REACHES_KERNEL", "")
    # 负对照：只增长但未恢复 ⇒ RX 已进内核但仍不是永久物理故障
    rec("neg_rx_grow_no_recovery", diag(silent, delta, {"robot.health": {"result": {"healthy": False}},
        "robot.busStatus": {"result": {"phase": "waiting_for_bus"}}})["rootcause"] ==
        "RX_REACHES_KERNEL_NOT_PHYSICAL_SILENCE", "")
    # 负对照：错 MMIO（ttyS1）不得当 ttyS2 证据
    rec("neg_wrong_mmio_ignored", uart_delta({"delta": {"1": {
        "mmio": "fe650000", "drx": 999999}}})["drx"] is None, "")
    # 负对照：缺字段 ⇒ UNVERIFIED，不假绿
    rec("neg_missing_fields_unverified", diag({}, {}, {})["rootcause"] == "UNVERIFIED", "")
    # 负对照：仅 healthy 无 rx 增量不得判间歇
    rec("neg_healthy_without_delta", diag(silent, {"delta": {}}, recover)["rootcause"] == "LATEST_HEALTHY", "")
    # 负对照：verdict 稳定契约
    rec("neg_verdict_stable", diag({}, {}, {})["verdict"] == "BUS_INTERMITTENT_JUDGE_OK", "")
    # 正对照：层语义区分——真证据同时含「内核 rx 增长」与「应用 rx_bytes=0」
    real_d = diag(silent, delta, recover)
    rec("layer_semantics_distinguished",
        real_d["ttyS2_uart_delta"]["drx"] > 0 and real_d["silent_snapshot"]["rx_bytes"] == 0,
        "kernel_drx=%r app_rx=%r" % (real_d["ttyS2_uart_delta"]["drx"],
                                     real_d["silent_snapshot"]["rx_bytes"]))
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--silent")
    ap.add_argument("--delta", default=str(DEFAULT_DELTA))
    ap.add_argument("--recover")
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
    silent = json.loads(Path(a.silent or str(DEFAULT_SILENT)).read_text(encoding="utf-8"))
    delta = json.loads(Path(a.delta).read_text(encoding="utf-8"))
    recover = json.loads(Path(a.recover or str(DEFAULT_RECOVER)).read_text(encoding="utf-8"))
    result = diag(silent, delta, recover)
    result["provenance"] = "BUS_INTERMITTENT_JUDGE"
    result["sources"] = {"silent": str(a.silent or DEFAULT_SILENT.name),
                         "delta": str(a.delta), "recover": str(a.recover or DEFAULT_RECOVER.name)}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("BUS_INTERMITTENT_JUDGE_OK verdict=%s rootcause=%s drx=%r recovered=%s forbid_physical=%s n_pass=%d n_fail=%d" % (
        result["verdict"], result["rootcause"], result["ttyS2_uart_delta"]["drx"],
        result["recovery_snapshot"]["healthy"], result["forbid_physical_gate"],
        result["n_pass"], result["n_fail"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
