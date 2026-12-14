#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控高危动作: robot init (上力 ramp 到 HOME ~2s) + 只读回读 guard, 不 enable/不 intent/不寄存器写.

一手依据:
  robot init --help: "Power the joints and ramp to the home pose, over about two seconds",
                     "This moves every joint. Have the robot on its stand, or hold it", 无确认门。
  robot relax --help: "Cut power to the joints", "--yes Let go without asking",
                      "the only way back to limp short of cutting power" —— 受控收回用它。
  home_start.rs: MAX_JOINT_ERROR_DEG=5, MAX_TILT_DEG=10, ready=reason.is_none()&&stable>=3;
                 reason '尚未完成回 HOME' 仅在 !home_phase (init 前)。

流程: 前置门(robotd active+volt+healthy+imu_ready+policy off) → robot init → 回读guard
      → guard.ready且mje<=5且tilt<=10且homed → INIT_GUARD_READY(保持上力站姿,仍未enable)
      → 否则 robot relax --yes 受控收回(卸力,现场人扶着)。
"""
import json, os, socket, subprocess, sys, time

LOG = {"kind": "robot_init_controlled", "date": "2026-12-14",
       "never": ["robot enable", "policy load", "intent", "寄存器写", "0x0B", "HOME写", "goal写"]}

def sh(cmd, t=45):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1000], "err": p.stderr.strip()[:400]}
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
    hr = h.get("result") if isinstance(h, dict) else None
    bat = hr.get("battery") if isinstance(hr, dict) else None
    imu_raw = hr.get("imu") if isinstance(hr, dict) else None
    imu = imu_raw if isinstance(imu_raw, dict) else None
    g = r.get("home_start_guard") if isinstance(r, dict) else None
    return {"tag": tag, "guard": g,
            "homed": r.get("homed") if isinstance(r, dict) else None,
            "phase": r.get("phase") if isinstance(r, dict) else None,
            "mode": r.get("mode") if isinstance(r, dict) else None,
            "policy_enabled": r.get("policy_enabled") if isinstance(r, dict) else None,
            "healthy": hr.get("healthy") if isinstance(hr, dict) else None,
            "imu_ready": imu.get("ready") if isinstance(imu, dict) else None,
            "volt": bat.get("volts") if isinstance(bat, dict) else None,
            "percent": bat.get("percent") if isinstance(bat, dict) else None}

def relax_back(reason):
    r = sh("sudo -n robotctl robot relax --yes 2>&1 || robotctl robot relax --yes 2>&1", 30)
    LOG.setdefault("controlled_recover", []).append({"reason": reason, "relax": r})
    return r

# ---------- 前置门 ----------
pre = snapshot("S0_pre_init")
LOG["pre"] = pre
svc = sh("systemctl is-active robotd 2>&1", 10).get("out")
LOG["pre_svc"] = svc
pre_ok = (svc == "active"
          and isinstance(pre.get("volt"), (int, float)) and pre["volt"] >= 7.2
          and pre.get("healthy") is True
          and pre.get("imu_ready") is True
          and pre.get("policy_enabled") is False)
LOG["pre_gate"] = {"svc_active": svc == "active", "volt_ge_7_2": isinstance(pre.get("volt"), (int, float)) and pre["volt"] >= 7.2,
                   "healthy": pre.get("healthy"), "imu_ready": pre.get("imu_ready"),
                   "policy_off": pre.get("policy_enabled") is False, "ALL": pre_ok}
if not pre_ok:
    LOG["verdict"] = "ABORT_PRE_GATE"
    print(json.dumps(LOG, ensure_ascii=False)); sys.exit(0)

# ---------- robot init ----------
init = sh("sudo -n robotctl robot init 2>&1 || robotctl robot init 2>&1", 45)
LOG["init"] = init
if init.get("rc") != 0:
    LOG["verdict"] = "ABORT_INIT_FAILED"
    print(json.dumps(LOG, ensure_ascii=False)); sys.exit(0)

# ---------- 回读 guard ----------
# 一手: main.rs:128 HOME_RAMP=2s; Bringup::Ready 在 homing_target().is_none()(ramp走满2s)才置位;
#       源码测试 main.rs:11336 sleep(HOME_RAMP + 300ms) 再判。首轮我等1.6s就relax打断了ramp,
#       homed/mje 未收敛是等待不足,非姿态问题。此处等 3.0s(2s ramp+1s settle)再判定/收回。
time.sleep(3.0)
s1 = snapshot("S1_after_ramp")
time.sleep(0.6)
s2 = snapshot("S2_settled")
LOG["snaps"] = [s1, s2]
g = (s2.get("guard") or {})
mje = g.get("max_joint_error_deg")
tilt = g.get("tilt_deg")
judge = {"ready": g.get("ready"),
         "mje": mje, "mje_le_5": isinstance(mje, (int, float)) and mje <= 5.0,
         "tilt": tilt, "tilt_le_10": isinstance(tilt, (int, float)) and tilt <= 10.0,
         "homed": s2.get("homed"), "reason": g.get("reason"),
         "stable": g.get("stable_samples"), "policy_enabled": s2.get("policy_enabled")}
LOG["judge"] = judge

gate_ok = (judge["ready"] is True and judge["mje_le_5"] and judge["tilt_le_10"]
           and judge["homed"] is True and judge["policy_enabled"] is False)
if gate_ok:
    # 保持上力站姿, 不 enable(交策略留给下一步拍板)
    LOG["verdict"] = "INIT_GUARD_READY_NOT_ENABLED"
else:
    relax_back("init 后 guard 未就绪/姿态异常 —— 受控收回卸力")
    LOG["verdict"] = "INIT_GUARD_NOT_READY_RELAXED_BACK"
print(json.dumps(LOG, ensure_ascii=False))
