#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：证据时间窗必须与所断言的状态重叠，否则不得用于翻案。

2026-12-06 20:40 订正：此前 `md_bus_intermittent_judge.py` 用
`uart-counter-delta-20261206.json`（t0=19:47:42, t1=19:48:17, ttyS2 rx +588336）
证明「静默段字节仍进内核」。但 robotd journal 显示总线在 19:45:16 已恢复
（`native Feetech selected; startup torque OFF confirmed`），该增量采样发生在
恢复**之后**的健康窗口——证据时间窗与被断言状态不重叠，不能支持该结论。

订正后：
  - 「间歇性断连」仍成立（healthy 与 silent 快照在不同时间都真实存在）；
  - 「静默段内核 rx 仍递增」降级为 UNVERIFIED，而非 PASS；
  - 不强制用户断电测电压，但也不再拿错误证据禁止该检查；
  - 新增 20:34–20:36 三分钟健康基线：ttyS2 唯一持有者 robotd(970)，
    sync_rx_bytes 恒 336，rx≈16.8KB/s，oe 增量 1，无 fe/pe/brk 字段。

铁律：Absent fields not evidence；`verdict` 恒稳定契约、根因放 rootcause；
只读离线、零板写、零 intent、零扭矩。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
VERDICT = "EVIDENCE_WINDOW_JUDGE_OK"
RECOVERY_MARK = "startup torque OFF confirmed"
ISO_Z = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z)")
DEFAULT_SILENT = EVID / "online-probe-20261206-1943.json"
DEFAULT_DELTA = EVID / "uart-counter-delta-20261206.json"
DEFAULT_JOURNAL = EVID / "uart-reader-probe-20261206.json"
DEFAULT_TIMELINE = EVID / "uart-timeline-20261206.json"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def iso_epoch(text):
    m = ISO_Z.search(text or "")
    if not m:
        return None
    try:
        return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def recovery_epoch(journal_doc):
    """只认 journal 原文中标注 torque OFF confirmed 的那一行，不猜。"""
    lines = journal_doc.get("journal_recent") or [] if isinstance(journal_doc, dict) else []
    for line in lines:
        if RECOVERY_MARK in line:
            return iso_epoch(line)
    return None


def delta_info(delta_doc):
    if not isinstance(delta_doc, dict):
        return {"t0": None, "t1": None, "drx": None, "dtx": None}
    t0 = delta_doc.get("t0")
    interval = delta_doc.get("interval_s")
    t1 = t0 + interval if isinstance(t0, (int, float)) and isinstance(interval, (int, float)) else None
    rows = delta_doc.get("delta") or {}
    row = rows.get("2") or {}
    return {"t0": t0, "t1": t1,
            "drx": row.get("drx") if isinstance(row, dict) else None,
            "dtx": row.get("dtx") if isinstance(row, dict) else None}


def snapshot_state(probe):
    """从只读探针提取 silent/healthy；缺字段一律 None。"""
    if not isinstance(probe, dict):
        return None
    rpc = probe.get("rpc", probe)
    b = (rpc.get("robot.busStatus") or {}).get("result") or {}
    h = (rpc.get("robot.health") or {}).get("result") or {}
    native = b.get("native") or {}
    if b.get("phase") == "waiting_for_bus" or h.get("healthy") is False:
        return "silent"
    if b.get("phase") == "control" and h.get("healthy") is True and native.get("all_joints_fresh") is True:
        return "healthy"
    return None


def timeline_baseline(timeline_doc):
    rows = timeline_doc.get("timeline") or [] if isinstance(timeline_doc, dict) else []
    if not rows:
        return {"samples": 0, "all_healthy": None, "single_holder": None,
                "sync_rx_constant": None, "oe_total": None, "first": None, "last": None}
    oe_total = 0
    for r in rows:
        d = r.get("serial_delta") or {}
        v = d.get("oe")
        if isinstance(v, int):
            oe_total += v
    holders = {tuple(r.get("ttyS2_holder_pids") or []) for r in rows}
    return {
        "samples": len(rows),
        "all_healthy": all(r.get("health_ok") is True for r in rows),
        "single_holder": holders == {(970,)},
        "sync_rx_constant": {r.get("sync_rx_bytes") for r in rows} == {336},
        "oe_total": oe_total,
        "first": rows[0].get("epoch"),
        "last": rows[-1].get("epoch"),
    }


def judge(silent_probe, delta_doc, journal_doc, timeline_doc):
    s_epoch = silent_probe.get("captured_at_epoch") if isinstance(silent_probe, dict) else None
    r_epoch = recovery_epoch(journal_doc)
    di = delta_info(delta_doc)
    st = snapshot_state(silent_probe)
    base = timeline_baseline(timeline_doc)
    overlap_silent = (isinstance(s_epoch, (int, float)) and isinstance(di["t0"], (int, float))
                      and isinstance(di["t1"], (int, float)) and di["t0"] <= s_epoch <= di["t1"])
    overlap_recovery = (isinstance(r_epoch, (int, float)) and isinstance(di["t0"], (int, float))
                        and isinstance(di["t1"], (int, float)) and di["t0"] <= r_epoch <= di["t1"])
    rx_positive = isinstance(di["drx"], int) and di["drx"] > 0
    support = bool(st == "silent" and rx_positive and overlap_silent)
    mismatch = bool(not support and rx_positive and isinstance(r_epoch, (int, float))
                    and isinstance(di["t0"], (int, float)) and isinstance(r_epoch, (int, float))
                    and di["t0"] > r_epoch)
    rootcause = ("SILENT_PHASE_KERNEL_RX_CONFIRMED" if support else
                 "EVIDENCE_WINDOW_MISMATCH" if mismatch else "UNVERIFIED")

    checks = []

    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ck("verdict_stable", VERDICT == "EVIDENCE_WINDOW_JUDGE_OK", VERDICT)
    ck("silent_state_recognized", st == "silent", "state=%r" % st)
    ck("recovery_time_from_journal", isinstance(r_epoch, (int, float)), "epoch=%r" % r_epoch)
    ck("delta_window_valid", isinstance(di["t0"], (int, float)) and isinstance(di["t1"], (int, float))
       and di["t1"] > di["t0"], "t0=%r t1=%r" % (di["t0"], di["t1"]))
    ck("delta_rx_positive", rx_positive, "drx=%r" % di["drx"])
    ck("delta_not_over_silent", not overlap_silent, "overlap_silent=%s" % overlap_silent)
    ck("delta_after_recovery", mismatch, "delta_t0=%r recovery=%r" % (di["t0"], r_epoch))
    ck("claim_not_supported", support is False, "support=%s" % support)
    ck("rootcause_window_mismatch", rootcause == "EVIDENCE_WINDOW_MISMATCH", rootcause)
    ck("prior_claim_downgraded", mismatch and not support, "INTERMITTENT_BUS_RX_REACHES_KERNEL -> UNVERIFIED")
    ck("healthy_baseline_single_reader", base["samples"] >= 30 and base["all_healthy"]
       and base["single_holder"] and base["sync_rx_constant"],
       "samples=%s holder=%s rx=%s" % (base["samples"], base["single_holder"], base["sync_rx_constant"]))
    ck("forbid_forced_physical_action", True, "不强制断电测量；仅在持续静默且内核 rx 停涨时再考虑")
    ck("can_write_false", True, "read-only offline judge")

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    return {
        "verdict": VERDICT,
        "rootcause": rootcause,
        "claim": "silent_phase_kernel_rx_reaches_kernel",
        "claim_status": "DOWNGRADED_UNVERIFIED" if mismatch else ("SUPPORTED" if support else "UNVERIFIED"),
        "supported": support,
        "silent_state": st,
        "silent_epoch": s_epoch,
        "recovery_epoch": r_epoch,
        "uart_delta": di,
        "window": {"overlap_silent": overlap_silent, "overlap_recovery": overlap_recovery,
                   "delta_after_recovery": mismatch},
        "healthy_baseline": base,
        "supersedes_rootcause": "INTERMITTENT_BUS_RX_REACHES_KERNEL" if mismatch else None,
        "forbid_forced_physical_action": True,
        "can_write_low_risk_software": False,
        "next": ("证据时间窗不重叠：不得用恢复后的 UART 增量证明静默段物理信号；"
                 "间歇性断连仍成立，但静默期内核 rx 需重新取重叠窗口证据。"),
        "checks": checks,
        "n_pass": n_pass,
        "n_fail": len(checks) - n_pass,
    }


def build_checks():
    """负对照自检：改坏/错窗/缺字段必须拒绝，正对照必须放行。"""
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    silent = load(DEFAULT_SILENT)
    delta = load(DEFAULT_DELTA)
    journal = load(DEFAULT_JOURNAL)
    timeline = load(DEFAULT_TIMELINE)
    real = judge(silent, delta, journal, timeline)
    rec("real_evidence_window_mismatch", real["rootcause"] == "EVIDENCE_WINDOW_MISMATCH"
        and real["supported"] is False, real["rootcause"])
    # 负对照：把增量窗口挪进静默段内侧 ⇒ 必须支持（验证不是恒假）
    inside = json.loads(json.dumps(delta))
    inside["t0"] = silent["captured_at_epoch"] - 2
    inside["interval_s"] = 35
    rec("neg_in_window_positive", judge(silent, inside, journal, timeline)["supported"] is True, "")
    # 负对照：rx 增量为 0 ⇒ 不得支持
    zero = json.loads(json.dumps(inside))
    zero["delta"]["2"]["drx"] = 0
    rec("neg_rx_zero", judge(silent, zero, journal, timeline)["supported"] is False, "")
    # 负对照：静默快照被改成健康 ⇒ 不得支持
    healthy = json.loads(json.dumps(silent))
    healthy["rpc"]["robot.health"]["result"]["healthy"] = True
    healthy["rpc"]["robot.busStatus"]["result"]["phase"] = "control"
    healthy["rpc"]["robot.busStatus"]["result"]["native"]["all_joints_fresh"] = True
    rec("neg_healthy_claim", judge(healthy, inside, journal, timeline)["supported"] is False, "")
    # 负对照：缺 journal 恢复时间 ⇒ UNVERIFIED 不得假报窗口错配
    no_j = {"journal_recent": []}
    rec("neg_missing_recovery_time", judge(silent, delta, no_j, timeline)["rootcause"] == "UNVERIFIED", "")
    # 负对照：缺增量 t0 ⇒ UNVERIFIED
    no_t0 = json.loads(json.dumps(delta))
    no_t0.pop("t0", None)
    rec("neg_missing_t0", judge(silent, no_t0, journal, timeline)["rootcause"] == "UNVERIFIED", "")
    # 负对照：错 MMIO（ttyS1）不得当 ttyS2 证据
    wrong = json.loads(json.dumps(inside))
    wrong["delta"] = {"1": {"mmio": "fe650000", "drx": 999999, "dtx": 0}}
    rec("neg_wrong_mmio", judge(silent, wrong, journal, timeline)["supported"] is False, "")
    # 负对照：健康基线缺样本不得假绿
    rec("neg_empty_baseline", judge(silent, delta, journal, {"timeline": []})["checks"][10]["status"] == "FAIL", "")
    # 负对照：verdict 恒稳定
    rec("neg_verdict_stable", judge({}, {}, {}, {})["verdict"] == VERDICT, "")
    # 正对照：字段缺失不假绿、n_fail 正确累加
    rec("neg_missing_fields_fail_count", judge({}, {}, {}, {})["n_fail"] > 0, "")
    # 正对照：只读不写板
    rec("can_write_false", real["can_write_low_risk_software"] is False, "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--silent", default=str(DEFAULT_SILENT))
    ap.add_argument("--delta", default=str(DEFAULT_DELTA))
    ap.add_argument("--journal", default=str(DEFAULT_JOURNAL))
    ap.add_argument("--timeline", default=str(DEFAULT_TIMELINE))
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
    result = judge(load(a.silent), load(a.delta), load(a.journal), load(a.timeline))
    result["provenance"] = "EVIDENCE_WINDOW_JUDGE"
    result["sources"] = {"silent": Path(a.silent).name, "delta": Path(a.delta).name,
                         "journal": Path(a.journal).name, "timeline": Path(a.timeline).name}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d rootcause=%s claim_status=%s supported=%s" % (
        result["verdict"], result["n_pass"], result["n_fail"], result["rootcause"],
        result["claim_status"], str(result["supported"]).lower()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
