#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控第一步: 启动 robotd + 只读回读 guard, 不 init/不 enable/不 intent/不寄存器写.

启动会 confirm_startup_limp(main.rs:1601)自动卸力 —— 现场人必须扶稳。
目的: 验证用户摆的位是否≈官方HOME(max_joint_error<=5°)+机身直立(tilt<=10°),
为是否值得走 init/enable 提供一手依据。读完保持 robotd active(torque off=limp,人扶着)。
回滚: systemctl stop robotd (停服不会自动上力,仍limp)。
"""
import json, os, socket, subprocess, sys, time

LOG = {"kind": "robotd_start_guardread", "date": "2026-12-14",
       "never": ["robot init", "robot enable", "policy load", "intent", "寄存器写", "0x0B", "HOME写", "goal写"]}

def sh(cmd, t=30):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:800], "err": p.stderr.strip()[:400]}
    except Exception as e:
        return {"rc": -99, "out": "", "err": str(e)[:200]}

def rpc(method, timeout=4):
    path = "/run/robotd.sock"
    if not os.path.exists(path):
        return {"error": "socket_absent"}
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout); s.connect(path)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method}) + "\n").encode())
        buf = b""
        while len(buf) < 262144:
            d = s.recv(8192)
            if not d: break
            buf += d
            if b"\n" in buf: break
        s.close()
        return json.loads(buf.decode("utf-8", "replace").split("\n", 1)[0])
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:150])}

def snapshot(tag):
    bs = rpc("robot.busStatus"); h = rpc("robot.health")
    r = bs.get("result") if isinstance(bs, dict) else None
    nat = r.get("native") if isinstance(r, dict) else None
    hr = h.get("result") if isinstance(h, dict) else None
    bat = hr.get("battery") if isinstance(hr, dict) else None
    imu_raw = hr.get("imu") if isinstance(hr, dict) else None
    imu = imu_raw if isinstance(imu_raw, dict) else None
    g = r.get("home_start_guard") if isinstance(r, dict) else None
    return {"tag": tag,
            "guard": g,
            "homed": r.get("homed") if isinstance(r, dict) else None,
            "phase": r.get("phase") if isinstance(r, dict) else None,
            "mode": r.get("mode") if isinstance(r, dict) else None,
            "policy_enabled": r.get("policy_enabled") if isinstance(r, dict) else None,
            "healthy": hr.get("healthy") if isinstance(hr, dict) else None,
            "imu_ready": imu.get("ready") if isinstance(imu, dict) else None,
            "volt": bat.get("volts") if isinstance(bat, dict) else None,
            "percent": bat.get("percent") if isinstance(bat, dict) else None,
            "bus_healthy": r.get("healthy") if isinstance(r, dict) else None,
            "joints_n": len(nat.get("joints", [])) if isinstance(nat, dict) else None}

# ---------- 前置 ----------
LOG["pre_svc"] = sh("systemctl is-active robotd 2>&1", 10)
LOG["pre_sock"] = os.path.exists("/run/robotd.sock")

# ---------- 启动 ----------
LOG["start"] = sh("sudo -n systemctl start robotd 2>&1 || systemctl start robotd 2>&1", 40)
LOG["post_svc"] = sh("systemctl is-active robotd 2>&1", 10)

# ---------- 等 RPC 就绪 ----------
ready = False
for i in range(20):
    time.sleep(0.8)
    if os.path.exists("/run/robotd.sock"):
        h = rpc("robot.health", 3)
        if isinstance(h, dict) and "result" in h:
            ready = True
            LOG["rpc_ready_after_s"] = round((i + 1) * 0.8, 1)
            break
LOG["rpc_ready"] = ready

# ---------- 回读 guard (启动后 settle 几帧) ----------
time.sleep(1.0)
LOG["snap_startup"] = snapshot("S0_after_start")
time.sleep(0.5)
LOG["snap_settle"] = snapshot("S1_settled")

# ---------- 判定 ----------
g = (LOG["snap_settle"].get("guard") or {})
mje = g.get("max_joint_error_deg")
tilt = g.get("tilt_deg")
LOG["judge"] = {
    "max_joint_error_deg": mje,
    "mje_le_5": isinstance(mje, (int, float)) and mje <= 5.0,
    "tilt_deg": tilt,
    "tilt_le_10": isinstance(tilt, (int, float)) and tilt <= 10.0,
    "homed": LOG["snap_settle"].get("homed"),
    "ready": g.get("ready"),
    "reason": g.get("reason"),
    "policy_enabled": LOG["snap_settle"].get("policy_enabled"),
}
LOG["verdict"] = ("GUARD_READ_OK" if ready and g else "GUARD_READ_PARTIAL")
print(json.dumps(LOG, ensure_ascii=False))
