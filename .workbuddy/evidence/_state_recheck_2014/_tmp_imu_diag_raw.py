#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""纯只读诊断: ID200 identity(0/5) + 56/15 与 124/20 两种读法的raw全字节对比.
判明 imu_to_dxl 板到底哪种格式给有效 SFLP 四元数. 零写/零torque/不启robotd."""
import json, subprocess, sys, time
sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

IMU_ID = 200
LOG = {"kind": "imu_diag_raw", "date": "2026-12-14",
       "never": ["寄存器写", "torque写", "启停robotd"]}

def sh(cmd, t=10):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()
    except Exception as e:
        return "ERR:" + str(e)[:100]

def rd(addr, count, tries=3):
    out=[]
    for _ in range(tries):
        tty=core.Tty("/dev/ttyS2")
        raw=None
        try: raw=core.query(tty, IMU_ID, addr, count, 0.10)
        finally: tty.close()
        out.append(list(raw) if raw else None)
        time.sleep(0.1)
    return out

LOG["svc_robotd"]=sh("systemctl is-active robotd")
LOG["identity_0_5"]=rd(0,5)
LOG["read_56_15"]=rd(56,15)
LOG["read_124_20"]=rd(124,20)
# 幽灵负对照
tty=core.Tty("/dev/ttyS2")
try: ghost=core.query(tty,201,56,15,0.05)
finally: tty.close()
LOG["ghost201_answered"]=ghost is not None
print(json.dumps(LOG,ensure_ascii=False))
