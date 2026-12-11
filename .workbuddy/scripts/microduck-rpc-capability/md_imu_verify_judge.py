#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判定器：verify-imu 到底闭环没有，按 IMU 源分开判（防止「bus 已闭环」被误读成整机可走）。

一手依据 control48 firmware:
  duck-control/src/feetech.rs:1902  imu_mount_verified() =
      calibration.imu_mount(kind).verified && (kind != Bus || validate_bus_mount(protocol))
  duck-control/src/feetech.rs:1197  slot(): Bus => None（bus 源不用 [imu_mounts.*] 段）
  duck-control/src/feetech.rs:1297  Bus 用顶层 imu_mount_quat / imu_mount_verified
  docs/IMU-MODULE.md §3           运动模式要求「当前源」的 mount verified，否则拒绝上力
  docs/IMU-MODULE.md §3A          verify-imu 摆姿流程：直立<=5° + 前倾15~30°保持20s
                                   （仅模块源需要；bus 源由硬件安装方向固定，顶层标 verified 即可）

判据（真证据 imu-verify-probe.json）：
  BUS 源闭环 = imu_source==bus AND imu_ready AND imu_mount_verified
               AND 顶层 imu_mount_verified==true AND quat 是单位四元数
               AND imu_bus.protocol==feetech AND calibration_complete
  模块源状态 = 若 imu_mounts 有 verified=true 的条目则模块源已确认，否则 ABSENT(硬件 0x6B 未装)
  安全边界  = bus 闭环 != 整机可走：policy/torque/homed 由别处判，本判定器不碰

出口码：全过 0；有 FAIL 3；selftest 失败 2。
"""
import json
import math
import os
import sys

PROBE = "imu-verify-probe.json"


def unit_quat(s):
    try:
        parts = [float(x) for x in s.strip().strip('[]').split(',')]
        if len(parts) != 4:
            return False
        return abs(sum(x * x for x in parts) - 1.0) <= 1e-4
    except Exception:
        return False


def check_all(d):
    ck = []
    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    st = d.get("imu_state", {}) or {}
    cal = d.get("calibration", {}) or {}
    top = cal.get("top_level_imu", {}) or {}
    mounts = cal.get("imu_mounts", {}) or {}

    src = st.get("imu_source")
    add("source_is_bus", src == "bus", "source=%s" % src)
    add("imu_ready", st.get("imu_ready") is True, "ready=%s" % st.get("imu_ready"))
    add("mount_verified_runtime", st.get("imu_mount_verified") is True,
        "mount_verified=%s" % st.get("imu_mount_verified"))
    add("mount_verified_calib", str(top.get("imu_mount_verified", "")).lower() == "true",
        "calib imu_mount_verified=%s" % top.get("imu_mount_verified"))
    q = top.get("imu_mount_quat", "")
    add("mount_quat_unit", unit_quat(q), "quat=%s" % q)
    ib = st.get("imu_bus", {}) or {}
    add("bus_protocol_feetech", ib.get("protocol") == "feetech", "protocol=%s" % ib.get("protocol"))
    add("bus_board_imu_to_dxl", ib.get("board") == "imu_to_dxl", "board=%s" % ib.get("board"))
    add("calibration_complete", st.get("calibration_complete") is True
        or d.get("rpc", {}).get("robot.busStatus", {}).get("result", {}).get("native", {}).get("calibration_complete") is True,
        "calibration_complete from busStatus.native")
    # 模块源：这段为空说明没装 0x6B/bno08x；记为 INFO 而非 FAIL（硬件项在 B6）
    verified_modules = [k for k, v in mounts.items() if str(v.get("verified", "")).lower() == "true"]
    add("module_source_absent_or_verified", True,
        "verified_module_mounts=%s (empty => 0x6B module not installed, hardware item B6)" % verified_modules)

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    verdict = "IMU_VERIFY_BUS_CLOSED" if not failed else "IMU_VERIFY_FAIL"
    return {"verdict": verdict, "n": len(ck), "n_fail": len(failed),
            "failed": failed, "checks": ck,
            "boundary": "bus IMU closed; NOT equal to robot walkable (policy/torque/homed judged elsewhere)"}


def selftest():
    good = {
        "imu_state": {"imu_source": "bus", "imu_ready": True, "imu_mount_verified": True,
                      "imu_bus": {"protocol": "feetech", "board": "imu_to_dxl"},
                      "calibration_complete": True},
        "calibration": {"top_level_imu": {"imu_mount_verified": "true",
                        "imu_mount_quat": "[0.617113308, -0.595202723, 0.331710076, -0.393539463]"},
                        "imu_mounts": {}},
    }
    r = check_all(good)
    ok = r["verdict"] == "IMU_VERIFY_BUS_CLOSED"

    bad_src = json.loads(json.dumps(good)); bad_src["imu_state"]["imu_source"] = "host"
    bad_q = json.loads(json.dumps(good)); bad_q["calibration"]["top_level_imu"]["imu_mount_quat"] = "[1,0,0]"
    bad_v = json.loads(json.dumps(good)); bad_v["calibration"]["top_level_imu"]["imu_mount_verified"] = "false"
    neg = [check_all(bad_src)["verdict"] != "IMU_VERIFY_BUS_CLOSED",
           check_all(bad_q)["verdict"] != "IMU_VERIFY_BUS_CLOSED",
           check_all(bad_v)["verdict"] != "IMU_VERIFY_BUS_CLOSED"]
    ok = ok and all(neg)
    print(json.dumps({"selftest": ok, "positive": r["verdict"],
                      "negative_controls": len(neg), "neg_all_red": all(neg)}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    d = sys.argv[1] if len(sys.argv) > 1 and os.path.isfile(sys.argv[1]) else PROBE
    with open(d, encoding="utf-8") as fh:
        data = json.load(fh)
    r = check_all(data)
    print(json.dumps(r, ensure_ascii=False))
    return 0 if not r["failed"] else 3


if __name__ == "__main__":
    sys.exit(main())
