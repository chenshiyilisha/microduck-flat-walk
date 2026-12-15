#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受控最高危动作: robot enable 交策略 + 30s 站立判据 + 秒级异常急停收回。不 intent/不寄存器写/不开步行。

一手依据:
  robot enable --help: "gives the robot to the policy, which then holds it up"; --off=收回策略保持姿态。
  home_start.rs: guard ready/homed 是 enable 前置; MAX_TILT_DEG=10。
  采样口径 md_state_parse: state.safety.gravity[0/1] -> pitch/roll=asin(g), fallen/picked_up。
  判据(沿用已验证 md_stand_walk): n>=1 & fallen/picked 非缺 & 无fallen/picked & max(pitch,roll)<=3° -> STAND_PASS;
                                   fallen/picked 或 max>45° -> 急停; 3°<max<=45° -> TILT_EXCEED。

安全: 不用 30s 长阻塞; 每 ~1s 采一次(单次 monitor 短窗), 异常立即 enable --off。
      finally 保证只要 ENABLED_BY_US 就收回, 避免无人值守长时间上力。
"""
import json, math, os, socket, subprocess, sys, time

LOG = {"kind": "enable_stand_monitored_HAND_ASSISTED", "date": "2026-12-14",
       "hand_assisted": True,
       "autonomous_stand_pass": False,
       "observation_claim": "手扶辅助下策略接管30s受控观测；不构成自主站立/自平衡证明",
       "NOT_claims": ["autonomous_stand", "self_balance", "ship_ready"],
       "ship_verdict": "NOT_SHIPPABLE",
       "never": ["intent", "寄存器写", "0x0B", "HOME写", "goal写", "步行/摇杆输入"]}
ENABLED = False
TILT_LIMIT = 3.0
STAND_SECONDS = 30

def sh(cmd, t=20):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1000], "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": -99, "out": "", "err": str(e)[:150]}

def rpc(method, timeout=3):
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
        return {"error": "%s: %s" % (type(e).__name__, str(e)[:120])}

def guard_now():
    bs = rpc("robot.busStatus"); h = rpc("robot.health")
    r = bs.get("result") if isinstance(bs, dict) else None
    hr = h.get("result") if isinstance(h, dict) else None
    bat = hr.get("battery") if isinstance(hr, dict) else None
    g = r.get("home_start_guard") if isinstance(r, dict) else None
    return {"guard": g, "homed": r.get("homed") if isinstance(r, dict) else None,
            "policy_enabled": r.get("policy_enabled") if isinstance(r, dict) else None,
            "healthy": hr.get("healthy") if isinstance(hr, dict) else None,
            "volt": bat.get("volts") if isinstance(bat, dict) else None}

def sample_state(seconds, interval):
    """复用 md_state_parse 口径: 每 interval 秒跑一次短 monitor --json 取一帧。"""
    ch = sh("timeout %d robotctl monitor --json 2>&1" % (seconds + 2), t=seconds + 5)
    out = []
    for ln in (ch.get("out") or "").splitlines():
        s = parse_state_line(ln)
        if s: out.append(s)
    return out, ch.get("rc")

def parse_state_line(line):
    """一手确认本 build 输出: {"jsonrpc":"2.0","method":"robot.state","params":{...}},
       params.safety={fallen,gain,gravity,limp}, params.policy='held'/'enabled'...
       无 picked_up 字段(该 build safety 只有 fallen/gain/gravity/limp)。"""
    if not isinstance(line, str) or not line.strip().startswith("{"):
        return None
    try:
        d = json.loads(line.strip())
    except Exception:
        return None
    st = d.get("params") if isinstance(d, dict) else None
    if not isinstance(st, dict) or "safety" not in st:
        return None
    safety = st.get("safety", {})
    g = safety.get("gravity"); pitch = roll = None
    if isinstance(g, (list, tuple)) and len(g) >= 3:
        try:
            pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(g[0])))))
            roll = math.degrees(math.asin(max(-1.0, min(1.0, float(g[1])))))
        except Exception:
            pass
    return {"pitch": pitch, "roll": roll, "fallen": safety.get("fallen"),
            "picked_up": safety.get("picked_up"),  # 本 build 可能 None; 判据用可选处理
            "policy": st.get("policy")}

def safe_off(reason):
    global ENABLED
    r = sh("sudo -n robotctl robot enable --off 2>&1 || robotctl robot enable --off 2>&1", 20)
    LOG.setdefault("recover", []).append({"reason": reason, "result": r})
    if r.get("rc") == 0:
        ENABLED = False
    return r

try:
    # ---------- 前置门 ----------
    pre = guard_now(); LOG["pre"] = pre
    g = pre.get("guard") or {}
    pre_ok = (g.get("ready") is True and pre.get("homed") is True
              and pre.get("policy_enabled") is False and pre.get("healthy") is True
              and isinstance(pre.get("volt"), (int, float)) and pre["volt"] >= 7.2)
    LOG["pre_gate"] = {"ready": g.get("ready"), "homed": pre.get("homed"),
                       "policy_off": pre.get("policy_enabled") is False,
                       "healthy": pre.get("healthy"),
                       "volt_ge_7_2": isinstance(pre.get("volt"), (int, float)) and pre["volt"] >= 7.2,
                       "ALL": pre_ok}
    if not pre_ok:
        LOG["verdict"] = "ABORT_PRE_GATE"
        sys.exit(0)

    # ---------- enable ----------
    en = sh("sudo -n robotctl robot enable 2>&1 || robotctl robot enable 2>&1", 25)
    LOG["enable"] = en
    ENABLED = (en.get("rc") == 0)
    if not ENABLED:
        LOG["verdict"] = "ABORT_ENABLE_FAILED"
        sys.exit(0)
    time.sleep(1.0)  # 策略接管 settle

    # ---------- 30s 监测(2s一帧, 异常秒级急停) ----------
    samples = []
    deadline = time.time() + STAND_SECONDS
    frame_n = 0
    emergency = False
    while time.time() < deadline:
        # 每帧跑 ~1.2s 的短 monitor
        chunk, rc = sample_state(1, 1)
        if chunk:
            s = chunk[-1]  # 取该帧最后一读
            samples.append(s); frame_n += 1
            fallen = s.get("fallen"); picked = s.get("picked_up")
            p, r = s.get("pitch"), s.get("roll")
            mtilt = max(abs(p), abs(r)) if (isinstance(p, (int, float)) and isinstance(r, (int, float))) else None
            LOG.setdefault("trace", []).append({"n": frame_n, "pitch": round(p, 2) if isinstance(p, (int, float)) else None,
                                                 "roll": round(r, 2) if isinstance(r, (int, float)) else None,
                                                 "fallen": fallen, "picked": picked,
                                                 "mtilt": round(mtilt, 2) if mtilt is not None else None})
            if fallen is True or picked is True or (mtilt is not None and mtilt > 45.0):
                emergency = True
                safe_off("emergency frame %d" % frame_n)
                break
        else:
            LOG.setdefault("trace", []).append({"n": frame_n, "empty": True, "rc": rc})
        time.sleep(0.8)

    LOG["stand_samples_n"] = len(samples)
    if emergency:
        LOG["verdict"] = "STAND_FALL_EMERGENCY"
    else:
        tilts = [(s["pitch"], s["roll"]) for s in samples
                 if isinstance(s.get("pitch"), (int, float)) and isinstance(s.get("roll"), (int, float))]
        # 一手: 本 build safety 只有 fallen/gain/gravity/limp, 无 picked_up。
        # fallen 必须帧帧有值(跌倒主判据); picked_up 缺失不作废(该 build 不提供)。
        miss_fallen = sum(1 for s in samples if s.get("fallen") is None)
        fallen_n = sum(1 for s in samples if s.get("fallen") is True)
        picked_n = sum(1 for s in samples if s.get("picked_up") is True)
        picked_supported = any(s.get("picked_up") is not None for s in samples)
        max_tilt = max((max(abs(p), abs(r)) for p, r in tilts), default=None)
        tj = {"n": len(tilts), "max_tilt_deg": round(max_tilt, 3) if max_tilt is not None else None,
              "within_3deg": max_tilt is not None and max_tilt <= TILT_LIMIT,
              "fallen_n": fallen_n, "picked_n": picked_n, "picked_up_supported": picked_supported,
              "miss_fallen": miss_fallen, "min_frames": 8, "enough_frames": len(tilts) >= 8}
        LOG["tilt_judge"] = tj
        if len(tilts) < 8 or miss_fallen:
            LOG["verdict"] = "STAND_UNVERIFIED"
            LOG["reason"] = "有效倾角帧<8 或 fallen 缺失 -> 证据不足,UNVERIFIED 不假判 PASS"
        elif fallen_n or picked_n:
            LOG["verdict"] = "STAND_FALL_EMERGENCY"
        elif not tj["within_3deg"]:
            LOG["verdict"] = "STAND_TILT_EXCEED_3DEG"
        else:
            # 倾角合格也只证明"手扶辅助下保持30s", 不升级为自主站立通过
            LOG["verdict"] = "HAND_ASSISTED_HELD_30S_NOT_AUTONOMOUS"
            LOG["reason"] = "倾角合格但全程人手扶助; autonomous_stand_pass=false, 不构成自稳站立证明"
        # 成功也收回(避免无人值守长时间上力)
        safe_off("post_stand_" + LOG["verdict"])

finally:
    if ENABLED:
        safe_off("finally_guard")
    LOG["enabled_flag_cleared"] = (ENABLED is False)
    LOG["post_state"] = guard_now()
    print(json.dumps(LOG, ensure_ascii=False))
