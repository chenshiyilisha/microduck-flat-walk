#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只读服务器: 扶起后验机身直立(tilt), 不启动robotd(启动会confirm_startup_limp卸力毁锁定).

一手依据(现行源码树 control48-full/Microduck-kissqy):
  robotd/src/home_start.rs:16  tilt_deg(g)=acos(-z/norm), 直立=[0,0,-1]->0deg, 横躺->90deg; MAX_TILT_DEG=10
  duck-control/src/feetech.rs:25-31  IMU_ID=200, DIAG_ADDR=124, DIAG_LEN=20
  duck-control/src/feetech.rs:1058 decode_diagnostic: block=raw[0..12], ready=raw[18]&1, age=[16,17]
  duck-control/src/imu.rs:250 sflp_quaternion: x/y/z=half(raw[6..12] LE), w=sqrt(1-x2-y2-z2), scalar-first
  duck-control/src/imu.rs:137 TrunkFrame.push: q=normalize(mul(sensor_quat, mount_inv)), mount_inv=[w,-x,-y,-z]
  duck-control/src/imu.rs:309 rotate_inverse(q,[0,0,-1]) -> gravity(body), :334 normalise
  duck-control/src/imu.rs:260 median3_each over 3 samples

mount 用板上 calib 实际值 imu_mount_quat(scalar-first), 非源码默认. 零寄存器写/零torque/零init/零enable.
"""
import json
import math
import re
import struct
import subprocess
import sys
import time

sys.path.insert(0, "/tmp")
import md_rezero_0x0b as core

CAL = "/etc/robot/feetech-ft5/hd1910-calibration.toml"
DIAG_ADDR, DIAG_LEN, IMU_ID = 124, 20, 200
MAX_TILT_DEG = 10.0
LOG = {"kind": "imu_tilt_readonly", "date": "2026-12-14",
       "never": ["寄存器写", "torque写", "goal写", "启停robotd", "init", "enable", "relax"]}


def sh(cmd, t=10):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t).stdout.strip()
    except Exception as e:
        return "ERR:" + str(e)[:100]


def half(bits):
    sign = -1.0 if bits & 0x8000 else 1.0
    exp = (bits >> 10) & 0x1F
    frac = bits & 0x3FF
    if exp == 0:
        return sign * frac * 2.0 ** -24
    if exp == 0x1F:
        return float("nan") if frac else sign * float("inf")
    return sign * (1.0 + frac / 1024.0) * 2.0 ** (exp - 15)


def mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return [aw*bw-ax*bx-ay*by-az*bz,
            aw*bx+ax*bw+ay*bz-az*by,
            aw*by-ax*bz+ay*bw+az*bx,
            aw*bz+ax*by-ay*bx+az*bw]


def rotate_inverse(q, v):
    x, y, z = q[1], q[2], q[3]
    t = [(y*v[2]-z*v[1])*2.0, (z*v[0]-x*v[2])*2.0, (x*v[1]-y*v[0])*2.0]
    c = [y*t[2]-z*t[1], z*t[0]-x*t[2], x*t[1]-y*t[0]]
    return [v[0]-q[0]*t[0]+c[0], v[1]-q[0]*t[1]+c[1], v[2]-q[0]*t[2]+c[2]]


def normalise(v):
    mag = math.sqrt(sum(x*x for x in v))
    return [x/mag for x in v] if mag > 0.1 else [0.0, 0.0, -1.0]


def tilt_deg(g):
    norm = math.sqrt(sum(x*x for x in g))
    if not (math.isfinite(norm) and 0.5 < norm < 1.5):
        return None
    return math.degrees(math.acos(max(-1.0, min(1.0, -g[2]/norm))))


def median3(a, b, c):
    return max(min(a, b), min(max(a, b), c))


def gravity_from_block(block, mount):
    packed = [struct.unpack("<H", bytes(block[6+i*2:8+i*2]))[0] for i in range(3)]
    xyz = [half(p) for p in packed]
    if packed == [0, 0, 0]:
        return None, None  # SFLP 未产出
    ns = sum(x*x for x in xyz)
    if not (all(math.isfinite(x) for x in xyz) and ns <= 1.02):
        return None, None
    w = math.sqrt(max(0.0, 1.0-ns))
    sensor_q = [w, xyz[0], xyz[1], xyz[2]]  # scalar-first
    mount_inv = [mount[0], -mount[1], -mount[2], -mount[3]]
    q = mul(sensor_q, mount_inv)
    n = math.sqrt(sum(x*x for x in q))
    if n <= 0.5:
        return None, None
    q = [x/n for x in q]
    g = normalise(rotate_inverse(q, [0.0, 0.0, -1.0]))
    return g, sensor_q


# ---------- 板上实际 mount quat ----------
cal = sh("cat " + CAL + " 2>/dev/null")
m = re.search(r"imu_mount_quat\s*=\s*\[([^\]]+)\]", cal or "")
if not m:
    LOG["verdict"] = "NO_MOUNT_QUAT"
    print(json.dumps(LOG, ensure_ascii=False)); sys.exit(0)
mount = [float(x.strip()) for x in m.group(1).split(",")]
LOG["mount_quat"] = mount
LOG["svc_robotd"] = sh("systemctl is-active robotd")
LOG["fuser_ttyS2"] = sh("fuser /dev/ttyS2 2>&1; echo RC=$?")

# ---------- 负对照: 幽灵ID 201 不应应答 ----------
tty = core.Tty("/dev/ttyS2")
ghost = None
try:
    ghost = core.query(tty, 201, DIAG_ADDR, DIAG_LEN, 0.05)
finally:
    tty.close()
LOG["negative_control_ghost201"] = {"answered": ghost is not None, "pass": ghost is None}

# ---------- 连续3次读 IMU diagnostic ----------
samples = []
for k in range(3):
    tty = core.Tty("/dev/ttyS2")
    raw = None
    try:
        raw = core.query(tty, IMU_ID, DIAG_ADDR, DIAG_LEN, 0.10)
    finally:
        tty.close()
    rec = {"i": k, "raw_len": len(raw) if raw else 0}
    if raw and len(raw) == DIAG_LEN:
        schema_ok = (raw[19] == 1 and (raw[18] & ~1) == 0)
        ready = bool(raw[18] & 1)
        age_ms = struct.unpack("<H", bytes(raw[16:18]))[0]
        block = raw[:12]
        g, sq = gravity_from_block(block, mount)
        rec.update({"schema_ok": schema_ok, "ready": ready, "age_ms": age_ms,
                    "gravity": [round(x, 5) for x in g] if g else None,
                    "tilt_deg": round(tilt_deg(g), 3) if g else None,
                    "sensor_quat": [round(x, 5) for x in sq] if sq else None})
    else:
        rec.update({"schema_ok": False, "ready": False})
    samples.append(rec)
    time.sleep(0.12)
LOG["samples"] = samples

good = [s for s in samples if s.get("schema_ok") and s.get("ready")
        and s.get("gravity") and s.get("age_ms", 999) < 50 and s.get("tilt_deg") is not None]
if not good:
    LOG["verdict"] = "NO_FRESH_IMU"
else:
    gs = [s["gravity"] for s in good]
    gmed = [median3(gs[0][i], gs[len(gs)//2][i], gs[-1][i]) for i in range(3)]
    LOG["gravity_median"] = [round(x, 5) for x in gmed]
    LOG["tilt_deg_median"] = round(tilt_deg(gmed), 3)
    LOG["upright"] = LOG["tilt_deg_median"] <= MAX_TILT_DEG
    LOG["verdict"] = "UPRIGHT" if LOG["upright"] else "TILTED"
LOG["tilt_limit_deg"] = MAX_TILT_DEG
print(json.dumps(LOG, ensure_ascii=False))
