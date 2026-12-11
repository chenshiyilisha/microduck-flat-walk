#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判定器：0x0B 重校零位前置是否齐全。只读证据，不触发任何物理动作。

一手硬前置（microduck-重校零位上板执行单-2026-12-02.md）：
  - battery.volts >= 7.2（healthy 不代表电压够，HealthResult "Reported, never judged"）
  - healthy=true / 15 joints fresh / 50Hz / imu ready
  - policy_enabled=false / torque_enabled=false（安全）
  - safeToRestart.safe=true（可停 robotd 占串口）
  - 黑匣子 duck-rec/duck-journal active（写 0x0B 前必须开，掉电丢证据）
  - calibration.toml 存在且有 .pre-rezero-* 备份
输出 verdict=REZERO_PREFLIGHT_GO / NO_GO，并逐项列理由。
selftest 含负对照（电压低/策略开/扭矩开/黑匣子缺/无备份 → 必须 NO_GO）。
"""
import argparse
import copy
import json
import os
import shutil
import tempfile

BOXES = ("duck-rec.service", "duck-journal.service")


def judge(d):
    ck = []
    add = lambda n, ok, detail="": ck.append({"name": n, "ok": bool(ok), "detail": str(detail)[:200]})
    rpc = d.get("rpc") or {}
    h = (rpc.get("robot.health") or {}).get("result") or {}
    b = (rpc.get("robot.busStatus") or {}).get("result") or {}
    s = (rpc.get("robot.safeToRestart") or {}).get("result") or {}
    nat = b.get("native") if isinstance(b.get("native"), dict) else {}

    volts = h.get("battery", {}).get("volts")
    add("voltage_ge_7_2", isinstance(volts, (int, float)) and volts >= 7.2, volts)
    add("healthy", h.get("healthy") is True, h.get("healthy"))
    add("bus_fresh", b.get("all_joints_fresh") is True and nat.get("all_joints_fresh") is True,
        b.get("all_joints_fresh"))
    hz = h.get("control_loop", {}).get("achieved_hz")
    add("control_50hz", isinstance(hz, (int, float)) and 45 <= hz <= 55, hz)
    add("imu_ready", h.get("imu", {}).get("ready") is True and nat.get("imu_ready") is True,
        h.get("imu", {}).get("ready"))
    add("policy_disabled", b.get("policy_enabled") is False, b.get("policy_enabled"))
    add("torque_disabled", nat.get("torque_enabled") is False, nat.get("torque_enabled"))
    add("safe_to_restart", s.get("safe") is True, s.get("safe"))

    svc = d.get("services") or {}
    for box in BOXES:
        add("blackbox_" + box.split(".")[0].replace("-", "_"), svc.get(box) == "active", svc.get(box))
    cal = d.get("calibration") or {}
    add("calibration_exists", cal.get("exists") is True, cal.get("exists"))
    add("calibration_backup", bool(cal.get("backups")), cal.get("backups"))
    # 零位仍是样机值 = 本次重校的对象存在（不是已经校完）
    zero = d.get("zero_sample_fingerprint")
    add("zero_still_sample", zero is not False, zero)

    ok = all(x["ok"] for x in ck)
    return {"verdict": "REZERO_PREFLIGHT_GO" if ok else "REZERO_PREFLIGHT_NO_GO",
            "checks": ck, "failed": [x["name"] for x in ck if not x["ok"]], "total": len(ck)}


def selftest():
    base = {
        "rpc": {
            "robot.health": {"result": {"healthy": True, "battery": {"volts": 7.48},
                                        "control_loop": {"achieved_hz": 50.0},
                                        "imu": {"ready": True}}},
            "robot.busStatus": {"result": {"all_joints_fresh": True, "policy_enabled": False,
                                           "native": {"all_joints_fresh": True,
                                                      "torque_enabled": False, "imu_ready": True}}},
            "robot.safeToRestart": {"result": {"safe": True}},
        },
        "services": {b: "active" for b in BOXES},
        "calibration": {"exists": True, "backups": ["/etc/x.pre-rezero-1"]},
        "zero_sample_fingerprint": True,
    }
    muts = []
    for name, mut in (
        ("low_voltage", lambda d: d["rpc"]["robot.health"]["result"]["battery"].__setitem__("volts", 6.6)),
        ("policy_on", lambda d: d["rpc"]["robot.busStatus"]["result"].__setitem__("policy_enabled", True)),
        ("torque_on", lambda d: d["rpc"]["robot.busStatus"]["result"]["native"].__setitem__("torque_enabled", True)),
        ("blackbox_missing", lambda d: d["services"].__setitem__(BOXES[0], "inactive")),
        ("no_backup", lambda d: d["calibration"].__setitem__("backups", [])),
        ("unsafe_restart", lambda d: d["rpc"]["robot.safeToRestart"]["result"].__setitem__("safe", False)),
    ):
        d = copy.deepcopy(base)
        mut(d)
        muts.append((name, judge(d)["verdict"] == "REZERO_PREFLIGHT_NO_GO"))
    good = judge(base)
    ok = good["verdict"] == "REZERO_PREFLIGHT_GO" and all(v for _, v in muts)
    print(json.dumps({"selftest": ok, "base": good["verdict"],
                      "negative_controls": muts, "total": good["total"]}))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", help="rezero-preflight.json 证据路径")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.run:
        print(json.dumps({"verdict": "NO_EVIDENCE"}))
        return 2
    try:
        d = json.load(open(a.run, encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"verdict": "BAD_EVIDENCE", "error": repr(exc)}))
        return 2
    r = judge(d)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if r["verdict"] == "REZERO_PREFLIGHT_GO" else 3


if __name__ == "__main__":
    raise SystemExit(main())
