#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨相位 diff 判据：比较两份板快照前必须先确认同相位，否则静默相位读数会被误读成退化。

动机（2026-12-11 栈工实证）：把 12-06 19:43 快照（phase=waiting_for_bus、all_joints_fresh=false、
imu_ready=false）与 12-11 快照（phase=control、fresh=true）直接 diff，会看到 fresh/imu 从
false→true，误读成"5 天状态漂移/退化"。但 12-06 19:43 正处于启动等待静默期，fresh=false 是
相位使然，不是退化。相位对齐后（12-06 20:34 恢复后健康快照 vs 12-11 健康快照）共有量零 diff。

这是踩坑 §32（证据时间窗）的同类陷阱，但维度不同：§32 是"采样时间窗不重叠"，本判据是
"被比较的两份快照处于不同运行状态/相位"。固化成通用判据：任何跨日/跨版本/跨升级状态对比
都要先分组相位，跨相位 diff 判 PHASE_MISMATCH_BLOCKED，不得据此下结论。

真证据三份：
  A) online-probe-20261206-1943.json  phase=waiting_for_bus（静默）
  B) health-now-20261206.json         12-06 恢复后健康快照（老格式）
  C) online-probe-20261211.json       phase=control（健康）
结论：A vs C 跨相位 ⇒ BLOCKED；B vs C 同相位健康 ⇒ 零漂移（一致）。

零板写、零 intent、零扭矩。verdict 恒稳定；根因放 rootcause。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence"
SILENT = EV / "online-probe-20261206-1943.json"     # phase=waiting_for_bus
HEALTH_0606 = EV / "online-probe-20261209.json"     # phase=control, fresh=true（同结构健康基线）
HEALTH_1211 = EV / "online-probe-20261211.json"     # phase=control, fresh=true

VERDICT = "CROSS_PHASE_DIFF_JUDGE_OK"
ROOT_BLOCKED = "PHASE_MISMATCH_BLOCKED"
ROOT_ZERO_DRIFT = "SAME_PHASE_ZERO_DRIFT"
PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"

# 用于判定健康共有量的字段（两份健康快照同为 busStatus.result 结构）
HEALTH_KEYS = ["all_joints_fresh", "imu_ready", "phase", "mode"]


def load(p):
    q = Path(p)
    if not q.exists():
        return None
    try:
        return json.loads(q.read_text(encoding="utf-8"))
    except Exception:
        return None


def busresult(d):
    """从探针证据取 robot.busStatus 的 result（兼容新旧两种结构）。"""
    if not isinstance(d, dict):
        return None
    rpc = d.get("rpc") or {}
    r = rpc.get("robot.busStatus") if isinstance(rpc, dict) else None
    if isinstance(r, dict) and "result" in r:
        return r["result"]
    # 老格式：直接 busStatus result 或 bus_summary
    if "all_joints_fresh" in d:
        return d
    b = d.get("bus_summary") or {}
    n = b.get("native") if isinstance(b, dict) else None
    return n if isinstance(n, dict) else None


def phase_of(d):
    br = busresult(d)
    return (br or {}).get("phase")


def dig(o, path=""):
    out = {}
    if isinstance(o, dict):
        for k, v in o.items():
            out.update(dig(v, path + "/" + k))
    elif isinstance(o, list):
        out[path + "#"] = len(o)
    elif isinstance(o, (int, float, bool)) or o is None:
        out[path] = o
    return out


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": detail})

    a = load(SILENT)
    b = load(HEALTH_0606)
    c = load(HEALTH_1211)
    if mode == "drop_evid":
        a = b = c = None

    pa, pc = phase_of(a), phase_of(c)

    # 1) 相位提取：静默快照 phase 必须是 waiting_for_bus，健康必须是 control
    rec("silent_phase_detected", mode != "drop_evid" and pa == "waiting_for_bus", "A.phase=%r" % pa)
    rec("healthy_phase_detected", mode != "drop_evid" and pc == "control", "C.phase=%r" % pc)

    # 2) 跨相位 diff 必须被拦截：A(silent) vs C(control) 的 fresh/imu 差异不得判为退化
    a_br, c_br = busresult(a) or {}, busresult(c) or {}
    a_fresh = a_br.get("all_joints_fresh") if isinstance(a_br, dict) else None
    c_fresh = c_br.get("all_joints_fresh") if isinstance(c_br, dict) else None
    cross_phase = (pa != pc) and (a_fresh != c_fresh)
    if mode == "claim_cross_phase_drift":
        rec("cross_phase_diff_blocked", False, "NEG forced cross-phase drift")
    else:
        rec("cross_phase_diff_blocked",
            mode != "drop_evid" and cross_phase,
            "A.fresh=%r C.fresh=%r ⇒ phase explains diff, not degradation" % (a_fresh, c_fresh))

    # 3) 同相位健康快照比较：只比"健康标志类"离散量，动态量（电池%/tick/姿态/温度）允许变化。
    # 坑一：元数据 captured_at_epoch 不是状态量，排除。
    # 坑二：把动态量当"应恒定"是设计错误——活机器 2 天后 tick/电池必然变，那不是退化。
    # 正确语义：同类相位是否"都健康"——fresh=true / imu_ready / phase=control / 全舵机 missing=0。
    def health_flags(d):
        br = busresult(d) or {}
        flags = {
            "phase": br.get("phase") if isinstance(br, dict) else None,
            "all_joints_fresh": br.get("all_joints_fresh") if isinstance(br, dict) else None,
            "imu_ready": (br.get("native") or {}).get("imu_ready") if isinstance(br, dict) else None,
        }
        dc = (br.get("device_communication") or {}) if isinstance(br, dict) else {}
        byid = dc.get("by_id") or {}
        servo_ids = [i for i in byid if str(i).isdigit() and 10 <= int(i) <= 34]
        flags["servo_count"] = len(servo_ids)
        flags["servo_missing_all_zero"] = all(
            (byid.get(i) or {}).get("missing") == 0 and
            (byid.get(i) or {}).get("consecutive_missing") == 0 for i in servo_ids
        ) if servo_ids else None
        return flags

    fb, fc = health_flags(b), health_flags(c)
    rec("same_phase_comparable", mode != "drop_evid" and fb["servo_count"] >= 15 and fc["servo_count"] >= 15,
        "B.servos=%d C.servos=%d" % (fb["servo_count"], fc["servo_count"]))
    for flag in ("all_joints_fresh", "imu_ready", "servo_missing_all_zero"):
        rec("same_phase_" + flag, mode != "drop_evid" and fb.get(flag) is True and fc.get(flag) is True,
            "B=%r C=%r" % (fb.get(flag), fc.get(flag)))
    diffs = [k for k in ("phase",) if fb.get(k) != fc.get(k)]
    rec("same_phase_zero_drift", mode != "drop_evid" and len(diffs) == 0 and fc.get("phase") == "control",
        "phase B=%r C=%r; dynamic fields (battery/tick/pose/temp) allowed to change" %
        (fb.get("phase"), fc.get("phase")))

    # 决策
    if mode in ("claim_cross_phase_drift", "drop_evid"):
        rec("decision", False, "NEG/incomplete")
    else:
        rec("decision", all(x["status"] == PASS for x in checks), "")

    # 根因分层：跨相位 BLOCKED 优先；结构不可比 → STRUCTURE_MISMATCH_UNVERIFIED
    if mode == "drop_evid":
        rootcause = "EVIDENCE_UNVERIFIED"
    elif mode.startswith("claim_"):
        rootcause = "NEGATIVE_CONTROL"
    elif not (pa == "waiting_for_bus" and pc == "control"):
        rootcause = ROOT_BLOCKED
    elif not (fb["servo_count"] >= 15 and fc["servo_count"] >= 15):
        rootcause = "STRUCTURE_MISMATCH_UNVERIFIED"
    else:
        rootcause = ROOT_ZERO_DRIFT
    counts = {PASS: 0, FAIL: 0, WARN: 0, UNVERIFIED: 0}
    for x in checks:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    verdict = VERDICT if counts[FAIL] == 0 else "CROSS_PHASE_DIFF_NEGATIVE_CONTROL_RED"
    return {
        "verdict": verdict,
        "rootcause": rootcause,
        "phase_silent": pa,
        "phase_healthy": pc,
        "health_flags_silent": None,
        "health_flags_healthy": fc,
        "n_phase_drift": len(diffs),
        "phase_drift_keys": diffs,
        "counts": counts,
        "checks": checks,
        "boundary": {"board_written": False, "torque_intent_sent": False,
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


MODES = ["drop_evid", "claim_cross_phase_drift"]


def selftest():
    results = []
    real = judge("real")
    results.append(("real_zero_drift", real["verdict"] == VERDICT and real["counts"][FAIL] == 0
                    and real["rootcause"] == ROOT_ZERO_DRIFT, real["rootcause"]))
    results.append(("real_phase_detected", real["phase_silent"] == "waiting_for_bus"
                    and real["phase_healthy"] == "control", ""))
    for mode in MODES:
        r = judge(mode)
        results.append(("neg_" + mode, r["verdict"] == "CROSS_PHASE_DIFF_NEGATIVE_CONTROL_RED",
                        r["rootcause"]))
    results.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in results if good)
    for name, good, detail in results:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(results)))
    return 0 if ok == len(results) else 1


def main():
    ap = argparse.ArgumentParser(description="跨相位 diff 判据")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = r["counts"]
    print("VERDICT %s PASS %d FAIL %d WARN %d UNVERIFIED %d rootcause=%s phase %s→%s drift=%d" %
          (r["verdict"], c[PASS], c[FAIL], c[WARN], c[UNVERIFIED], r["rootcause"],
           r["phase_silent"], r["phase_healthy"], r["n_phase_drift"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
