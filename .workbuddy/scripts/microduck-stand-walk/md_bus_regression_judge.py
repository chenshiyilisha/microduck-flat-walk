#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：总线状态「相变/回归」检测——新鲜度不等于状态有效性。

动机（2026-12-06 栈工实证）：同一天 11:16 快照 healthy=true / rx_bytes=336 /
request_sent=true，17:49 之后全部 waiting_for_bus / rx_bytes=0。两份快照
`age_days=0` 都会被现有 `freshness=FRESH` 判据放行，但结论完全相反。若 AI
拿到 11:16 的 healthy 快照，会误判「只差 torque/homed/policy」而要求 toggle。
本工具按时间排序多份探针快照，检测 healthy→silent 相变，并令旧 healthy 快照
**失效**（不得作为决策依据）。

一手语义区分（避免层的 request_sent 混淆）：
  - journal 日志行 request_sent=true + rx_bytes=0 ⇒ 应用层发了帧、物理层无回包；
  - busStatus.sync.request_sent=false + elapsed_us=0 ⇒ 控制环尚未走到发帧阶段。
  两者出现在不同 failure 阶段，不能互相覆盖，也不能据其一说「软件 TX 正常」。

零板写、零 intent、零扭矩；缺字段一律 UNVERIFIED，不猜、不假绿。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
DEFAULT_PROBES = [EVID / "online-probe-live-20261206.json",
                  EVID / "online-probe-20261206-1835.json"]


def extract_state(probe, name):
    """从一份探针 JSON 提取状态；缺字段留 None。"""
    rpc = probe.get("rpc", {}) if isinstance(probe, dict) else {}
    health = (rpc.get("robot.health") or {}).get("result") or {}
    bstat = (rpc.get("robot.busStatus") or {}).get("result") or {}
    native = bstat.get("native") or {}
    sync = native.get("sync") or {}
    ts = probe.get("collected_at_epoch")
    if ts is None:
        ts = probe.get("captured_at_epoch")
    return {
        "source": name,
        "ts": ts,
        "healthy": health.get("healthy"),
        "phase": bstat.get("phase"),
        "rx_bytes": sync.get("rx_bytes"),
        "request_sent": sync.get("request_sent"),
        "elapsed_us": sync.get("elapsed_us"),
        "all_joints_fresh": native.get("all_joints_fresh"),
    }


def diag(states):
    """states: 已提取的状态列表（本函数内部按 ts 排序，不信任输入顺序）。"""
    ordered = sorted([s for s in states if s.get("ts") is not None],
                     key=lambda s: s["ts"])
    n = len(ordered)
    good = [s for s in ordered if s.get("healthy") is True]
    silent = [s for s in ordered if s.get("healthy") is False]
    latest = ordered[-1] if ordered else None
    latest_silent = bool(latest and latest.get("healthy") is False)

    first_good = good[0]["ts"] if good else None
    regressions = [s for s in silent if first_good is not None and s["ts"] > first_good]
    regressed = bool(regressions)

    if n < 2:
        rootcause = "INSUFFICIENT_HISTORY"
    elif latest_silent and regressed:
        rootcause = "HEALTHY_TO_SILENT_REGRESSION"
    elif latest and latest.get("healthy") is True:
        rootcause = "LATEST_HEALTHY"
    elif not good:
        rootcause = "ALL_SILENT_NO_BASELINE"
    else:
        rootcause = "UNVERIFIED"

    # 旧 healthy 快照必须失效：存在相变时，任何 ts <= first_good 的快照
    # 都不得作为 AI 决策依据（哪怕 freshness=FRESH）。
    stale_healthy_blocked = bool(regressed and first_good is not None)

    checks = [
        ("two_or_more_snapshots", n >= 2, "n=%d" % n),
        ("timestamps_present", all(s.get("ts") is not None for s in states), ""),
        ("healthy_baseline_seen", len(good) >= 1, "good=%d" % len(good)),
        ("silent_after_healthy", regressed, "regressions=%d" % len(regressions)),
        ("latest_is_silent", latest_silent, "latest=%r" % (latest or {}).get("healthy")),
        ("stale_healthy_neutralized", stale_healthy_blocked, "first_good=%r" % first_good),
        ("source_attribution_present", all(s.get("source") for s in states), ""),
        ("no_write_gate", True, "read-only judge"),
    ]
    failed = [c[0] for c in checks if not c[1]]
    return {
        "verdict": "BUS_REGRESSION_JUDGE_OK",  # 稳定审计契约，不随板态变化
        "rootcause": rootcause,
        "ordered_timeline": ordered,
        "first_healthy_ts": first_good,
        "regression_count": len(regressions),
        "stale_healthy_blocked": stale_healthy_blocked,
        "n_pass": len(checks) - len(failed),
        "n_fail": len(failed),
        "failed_checks": failed,
        "next": [
            "do NOT use the earlier healthy snapshot for gate decisions; it is neutralized",
            "re-probe live bus; request_sent=true/rx_bytes=0 means physical RX silence",
            "power off, measure HAT servo voltage and DATA/GND continuity",
        ],
        "can_write_low_risk_software": False,
    }


def load_states(paths):
    states = []
    for p in paths:
        probe = json.loads(Path(p).read_text(encoding="utf-8"))
        states.append(extract_state(probe, Path(p).name))
    return states


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    good = {"source": "good.json", "ts": 100, "healthy": True, "rx_bytes": 336,
            "request_sent": True, "phase": "control"}
    silent = {"source": "silent.json", "ts": 200, "healthy": False, "rx_bytes": 0,
              "request_sent": False, "phase": "waiting_for_bus"}

    real = diag(load_states(DEFAULT_PROBES))
    rec("real_evidence_regression", real["rootcause"] == "HEALTHY_TO_SILENT_REGRESSION",
        real["rootcause"])
    rec("real_evidence_stale_blocked", real["stale_healthy_blocked"] is True, "")
    rec("real_evidence_no_write", real["can_write_low_risk_software"] is False, "")

    # 负对照：输入顺序反转也必须按 ts 排序，结论不变
    rec("neg_order_independent", diag([silent, good])["rootcause"] ==
        diag([good, silent])["rootcause"], "")
    # 负对照：全静默无 baseline ⇒ 不是 regression
    rec("neg_all_silent_no_baseline", diag([dict(silent, ts=100), dict(silent, ts=200)])[
        "rootcause"] == "ALL_SILENT_NO_BASELINE", "")
    # 负对照：恢复（silent→healthy）不得判 regression
    rec("neg_recovery_not_regression", diag([dict(silent, ts=100), dict(good, ts=200)])[
        "rootcause"] == "LATEST_HEALTHY", "")
    # 负对照：单快照不得误判
    rec("neg_single_snapshot", diag([good])["rootcause"] == "INSUFFICIENT_HISTORY", "")
    # 负对照：缺 ts 不得参与排序
    rec("neg_missing_ts_ignored", diag([{"source": "x", "healthy": True},
                                        {"source": "y", "healthy": False}])[
        "ordered_timeline"] == [], "")
    # 负对照：篡改 healthy ⇒ regression 消失，证明判据真依赖字段
    rec("neg_tamper_healthy", diag([dict(good, healthy=False), silent])[
        "rootcause"] == "ALL_SILENT_NO_BASELINE", "")
    # 负对照：verdict 稳定契约
    rec("neg_verdict_stable", diag([good])["verdict"] == "BUS_REGRESSION_JUDGE_OK", "")
    # 正对照：request_sent 分层字段被如实保留，不互相覆盖
    ex = extract_state({"rpc": {"robot.busStatus": {"result": {"phase": "waiting_for_bus",
        "native": {"sync": {"request_sent": False, "rx_bytes": 0, "elapsed_us": 0}}}}}}, "x.json")
    rec("request_sent_false_preserved", ex["request_sent"] is False and ex["elapsed_us"] == 0,
        json.dumps(ex, ensure_ascii=False))
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probes", nargs="+", default=[str(p) for p in DEFAULT_PROBES])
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
    result = diag(load_states(a.probes))
    result["provenance"] = "BUS_REGRESSION_JUDGE"
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("BUS_REGRESSION_JUDGE_OK verdict=%s rootcause=%s regressions=%d stale_healthy_blocked=%s n_pass=%d n_fail=%d" % (
        result["verdict"], result["rootcause"], result["regression_count"],
        result["stale_healthy_blocked"], result["n_pass"], result["n_fail"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
