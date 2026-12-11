#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：verify-imu 到底闭环没有，缺的是哪一段。

一手依据 control48 docs/IMU-MODULE.md §3：
  每种 IMU 在 hd1910-calibration.toml 各有一份 [imu_mounts.<source>]，
  没确认过(verified=false)则运动模式拒绝上力。verify-imu 必须摆姿：
  先直立<=5°，再前倾15~30°保持20s（bus 源一次性 --confirmed；模块源两段式）。
  另一条路 B：手动写 verified=true + 归一化四元数（站 HOME 校）。

板现状证据(rezero-preflight)：imu_mount_verified=true, imu_source=bus,
  imu_bus.board=imu_to_dxl, protocol=feetech, configured_imu_profile=legacy,
  identity=[1,1,0,68,77] (legacy_identity) —— 板上是 imu_to_dxl 自定义板，非 0x6B 模块。

本探针只读抓：
  1) 标定文件 imu_mounts 每源的 verified / quat（解析 TOML 段落，纯文本）
  2) 两份 robotd.toml 的 imu source 相关行（[trunk_imu]/source/imu_source）
  3) busStatus.native.imu_bus / imu_mount_verified / imu_source 全量
  4) service.sh 是否存在、bus report 只读回显（不跑 verify-imu，那要摆姿）
零写、零物理动作、零摆姿。
"""
import json
import os
import re
import socket
import subprocess
import sys

SOCK = "/run/robotd.sock"
CAL = "/etc/robot/feetech-ft5/hd1910-calibration.toml"
TOMLS = ["/etc/robot/feetech-ft5/robotd.toml",
         "/etc/robot/feetech-ft5/robotd.saved.toml"]
SVC = "/opt/robot/feetech-ft5-r5/service.sh"


def rpc(method, timeout=3.0):
    req = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps(req, separators=(",", ":")) + "\n").encode())
        f.flush()
        obj = json.loads(f.readline().decode("utf-8", "replace"))
        s.close()
        return {"status": "OK", "result": obj.get("result")} if "error" not in obj else \
               {"status": "RPC_ERROR", "error": obj["error"]}
    except Exception as exc:
        return {"status": "EXCEPTION", "err": "%s: %s" % (type(exc).__name__, str(exc)[:200])}


def parse_imu_mounts(text):
    """从 TOML 文本提取 [imu_mounts.<source>] 段的 verified/quat。纯文本，不依赖 tomllib。"""
    mounts = {}
    cur = None
    for ln in text.splitlines():
        s = ln.strip()
        m = re.match(r'^\[imu_mounts\.([^\]]+)\]', s)
        if m:
            cur = m.group(1).strip().strip('"')
            mounts.setdefault(cur, {})
            continue
        if s.startswith('[') and not s.startswith('[['):
            cur = None
            continue
        if cur is None:
            continue
        kv = re.match(r'^"?(\w+)"?\s*=\s*(.+?)(?:\s*#.*)?$', s)
        if kv:
            k, v = kv.group(1), kv.group(2).strip()
            if k in ("verified", "quat", "quaternion"):
                mounts[cur][k] = v
    return mounts


def read_file(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except Exception as exc:
        return None


def selftest():
    sample = """
[imu_mounts.bno08x]
verified = true
quat = [0.5, 0.5, 0.5, 0.5]
[imu_mounts.lsm6dsv16x]
verified = false
quat = [1.0, 0.0, 0.0, 0.0]
[other]
verified = true
"""
    got = parse_imu_mounts(sample)
    ok = (got.get("bno08x", {}).get("verified") == "true"
          and "quat" in got.get("bno08x", {})
          and got.get("lsm6dsv16x", {}).get("verified") == "false"
          and "other" not in got)
    print(json.dumps({"selftest": ok, "checks": 4, "negative_controls": 2, "got": got}))
    return 0 if ok else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()

    cal_text = read_file(CAL)
    # 顶层 imu 挂载字段（bus 源用这些，不是 [imu_mounts.*] 段）
    cal_top = {}
    if cal_text:
        for ln in cal_text.splitlines():
            s = ln.strip()
            m = re.match(r'^"?(imu_mount_quat|imu_mount_verified)"?\s*=\s*(.+?)(?:\s*#.*)?$', s)
            if m:
                cal_top[m.group(1)] = m.group(2).strip()
    out = {
        "provenance": "BOARD_IMU_VERIFY_PROBE_READONLY",
        "method": "read calibration imu_mounts + robotd.toml source + busStatus imu_bus; NO verify-imu run, NO pose",
        "calibration": {
            "path": CAL,
            "exists": cal_text is not None,
            "imu_mounts": parse_imu_mounts(cal_text) if cal_text else {},
            "top_level_imu": cal_top,
        },
        "tomls": {},
        "svc_exists": os.path.isfile(SVC),
        "rpc": {},
    }
    for p in TOMLS:
        t = read_file(p)
        lines = []
        if t:
            for ln in t.splitlines():
                if re.search(r'imu|trunk|source|verified', ln, re.I) and not ln.strip().startswith('#'):
                    lines.append(ln.strip()[:160])
        out["tomls"][p] = {"exists": t is not None, "lines": lines}

    bs = rpc("robot.busStatus")
    out["rpc"]["robot.busStatus"] = bs
    if bs.get("status") == "OK" and isinstance(bs.get("result"), dict):
        n = bs["result"].get("native", {})
        out["imu_state"] = {
            k: n.get(k) for k in (
                "imu_ready", "imu_mount_verified", "imu_source", "configured_imu_profile",
                "imu_bus", "imu_status", "imu_age_ms", "imu_age_upper_bound_ms",
                "imu_sequence") if k in n
        }
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
