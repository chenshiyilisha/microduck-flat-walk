#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：确认「板子上线」后舵机总线的真实状态。

零写操作：只连 /run/robotd.sock 走只读 RPC；不停服务、不碰 /dev/ttyS2 写、
不 sudo、不改配置。输出单行 JSON。

判定所需事实：
  - robot.busStatus 的 gate 条件（native.all_joints_fresh / imu_ready /
    torque_state_confirmed / held_joint_ids）与关节数、电压、错误计数；
  - robot.health / robot.model / robot.safeToRestart 等只读能力；
  - 每个关节的 present/target/error 是否是可信数值而非超时。
"""
import json
import socket
import sys
import time

SOCK = "/run/robotd.sock"
METHODS = [
    "robot.hello",
    "robot.health",
    "robot.model",
    "robot.busStatus",
    "robot.safeToRestart",
]


def rpc(method, params=None, timeout=3.0):
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
        f.flush()
        line = f.readline().decode("utf-8", errors="replace")
        s.close()
        if not line.strip():
            return {"status": "EMPTY_REPLY"}
        obj = json.loads(line)
        if "error" in obj:
            return {"status": "RPC_ERROR", "error": obj["error"]}
        return {"status": "OK", "result": obj.get("result")}
    except Exception as e:
        return {"status": "EXCEPTION", "err": "%s: %s" % (type(e).__name__, str(e)[:200])}


def dig(obj, *path):
    cur = obj
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return cur


def summarize_bus(result):
    """从 busStatus.result 中提取能判「舵机真上线」的字段，不猜缺失项。"""
    out = {"_type": type(result).__name__}
    if not isinstance(result, dict):
        return out
    out["top_keys"] = sorted(result.keys())
    native = result.get("native")
    out["native_type"] = type(native).__name__
    if isinstance(native, dict):
        out["native_keys"] = sorted(native.keys())
        for k in ("all_joints_fresh", "imu_ready", "torque_state_confirmed",
                  "held_joint_ids", "joint_count", "n_joints", "voltage",
                  "bus_voltage", "bus_state", "mode", "error", "errors"):
            if k in native:
                out["native." + k] = native[k]
        meta = native.get("metadata")
        if isinstance(meta, dict):
            out["native.metadata"] = {k: meta[k] for k in sorted(meta.keys())
                                      if k in ("imu_mount_verified", "imu_bus_protocol",
                                               "firmware", "model")}
        joints = native.get("joints")
        if isinstance(joints, (list, dict)):
            out["native.joints_len"] = len(joints)
            out["native.joints_sample"] = (
                joints[0] if isinstance(joints, list) and joints else
                (list(joints.items())[:1] if isinstance(joints, dict) and joints else None))
    # 有些构建把字段放 busStatus 顶层
    for k in ("all_joints_fresh", "imu_ready", "torque_state_confirmed",
              "held_joint_ids", "joint_count", "voltage", "bus_voltage"):
        if k in result and ("native." + k) not in out:
            out["top." + k] = result[k]
    return out


def selftest():
    """纯函数自检：summarize_bus 对缺字段/错类型不猜，关键 gate 忠实提取。含负对照。"""
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    good = {"native": {"all_joints_fresh": True, "imu_ready": True,
                       "torque_state_confirmed": False, "joints": [{"id": 20}] * 15},
            "mode": "motion"}
    s = summarize_bus(good)
    ck("fresh_true", s.get("native.all_joints_fresh"), True)
    ck("imu_true", s.get("native.imu_ready"), True)
    ck("joints_len_15", s.get("native.joints_len"), 15)
    ck("mode_top", s.get("top.mode") if "top.mode" in s else None, None)  # mode 不在提取列表
    ck("type_dict", s["_type"], "dict")
    # 负对照：非 dict 不猜字段
    ck("neg_not_dict", summarize_bus("junk").get("native_keys"), None)
    ck("neg_no_native", summarize_bus({"mode": "x"}).get("native.all_joints_fresh"), None)
    # 负对照：fake fresh 字符串不当 True
    s2 = summarize_bus({"native": {"all_joints_fresh": "false"}})
    ck("neg_fake_fresh", s2.get("native.all_joints_fresh"), "false")  # 忠实保留原值，不猜
    # 负对照：metadata 只读指定键，不泄漏全量
    s3 = summarize_bus({"native": {"metadata": {"imu_mount_verified": True, "secret": "x"}}})
    ck("metadata_filtered", "secret" in (s3.get("native.metadata") or {}), False)
    ok = all(p for _, p, _, _ in checks)
    for name, passed, got, want in checks:
        print("  [%-4s] %-22s got=%s want=%s" % ("PASS" if passed else "FAIL", name, got, want))
    print("SELFTEST %d/%d %s" % (sum(1 for _, p, _, _ in checks if p), len(checks),
                                 "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        raise SystemExit(selftest())
    facts = {
        "provenance": "BOARD_ONLINE_READONLY_PROBE",
        "sock": SOCK,
        "captured_at_epoch": time.time(),
        "rpc": {},
        "note": "只读 RPC；未停服务、未碰串口写、未改配置；缺失字段一律不猜。",
    }
    for m in METHODS:
        rep = rpc(m)
        facts["rpc"][m] = rep
    bs = facts["rpc"].get("robot.busStatus", {})
    if bs.get("status") == "OK":
        facts["bus_summary"] = summarize_bus(bs.get("result"))
        facts["bus_raw_len"] = len(json.dumps(bs.get("result"), ensure_ascii=False))
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
