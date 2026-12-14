"""站立分步受控执行器（板侧，经 md_board_runner sudo 执行；口令走 runner stdin）。

流程（每步证据累加，异常立即受控收回，不做 C 迈步）：
  S0 前置只读复核：boot_id/服务/sock/电压(health)/当前guard/当前pose
  S1 硬前置门：voltage>=7.2 + healthy + imu_ready + robotd active + 当前未 homed
  S2 robot init（ramp fold→HOME 约2s）→ 回读 guard.ready / max_joint_error / pose
  S3 guard 硬门：ready=true 且 max_joint_error<=5° 且 tilt<=10° —— 不过则 ABORT，不上 enable
  S4 robot enable（交策略上力）→ 立即置 enabled_flag
  S5 30s 采 robot.state（monitor --json）→ 判 pitch/roll ±3° + fallen/picked_up
  S6 结论：全程 PASS 才 STAND_PASS；任一异常/超阈/跌倒 → robot enable --off 受控收回

不做：C 迈步、intent 写、寄存器写、0x0B、HOME 直接置位、policy load。
急停：STEP 超阈值/fallen/picked_up/采样缺失 → enable --off（受控收回策略，不卸力不摔机）。
"""
import json, os, subprocess, sys, time

LOG = {"kind": "stand_exec_board", "date": "2026-12-14",
       "never": ["C迈步", "intent", "寄存器写", "0x0B", "HOME直接置位", "policy load"]}
STEP = None
if "--step" in sys.argv:
    STEP = sys.argv[sys.argv.index("--step") + 1]


def sh(cmd, t=30):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=t)
        return {"rc": p.returncode, "out": p.stdout.strip()[:2500], "err": p.stderr.strip()[:600]}
    except subprocess.TimeoutExpired:
        return {"rc": -99, "out": "TIMEOUT", "err": "exceeded %ss" % t}
    except Exception as e:
        return {"rc": -98, "out": "", "err": str(e)[:200]}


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


import socket  # noqa: E402

ENABLED_BY_US = False


def safe_off(reason=""):
    global ENABLED_BY_US
    r = sh("sudo -n robotctl robot enable --off 2>&1 || robotctl robot enable --off 2>&1", t=20)
    LOG.setdefault("safe_off", []).append({"reason": reason, "result": r})
    # rc=0 才清标志（与 md_stand_walk.py 加固版一致）
    if r.get("rc") == 0:
        ENABLED_BY_US = False
    return r


def guard_snapshot(tag):
    bs = rpc("robot.busStatus")
    h = rpc("robot.health")
    r = bs.get("result") if isinstance(bs, dict) else None
    nat = r.get("native") if isinstance(r, dict) else None
    hr = h.get("result") if isinstance(h, dict) else None
    bat = hr.get("battery") if isinstance(hr, dict) else None
    imu = hr.get("imu") if isinstance(hr, dict) else None
    snap = {
        "tag": tag,
        "guard": r.get("home_start_guard") if isinstance(r, dict) else None,
        "homed": r.get("homed") if isinstance(r, dict) else None,
        "phase": r.get("phase") if isinstance(r, dict) else None,
        "mode": r.get("mode") if isinstance(r, dict) else None,
        "policy_enabled": r.get("policy_enabled") if isinstance(r, dict) else None,
        "healthy": hr.get("healthy") if isinstance(hr, dict) else None,
        "imu_ready": imu.get("ready") if isinstance(imu, dict) else None,
        "volt": bat.get("volts") if isinstance(bat, dict) else None,
        "percent": bat.get("percent") if isinstance(bat, dict) else None,
        "joints": [{"id": j.get("id"), "raw": j.get("position_raw"),
                    "rad": round(j.get("position_rad"), 4) if isinstance(j.get("position_rad"), (int, float)) else None}
                   for j in (nat.get("joints") if isinstance(nat, dict) else None) or []
                   if j.get("id") in (10, 11, 12, 13, 14, 20, 21, 22, 23, 24)],
    }
    LOG.setdefault("snapshots", []).append(snap)
    return snap


def parse_state_line(line):
    """与 md_state_parse.parse_state_line 同口径（板侧内联，避免依赖上传模块）。"""
    if not isinstance(line, str) or not line.strip().startswith("{"):
        return None
    try:
        d = json.loads(line.strip())
    except Exception:
        return None
    st = d
    for key in ("state", "result", "params"):
        if isinstance(st, dict) and key in st and isinstance(st[key], dict):
            st = st[key]; break
    if not isinstance(st, dict) or "safety" not in st:
        return None
    safety = st.get("safety", {})
    g = safety.get("gravity")
    pitch = roll = None
    if isinstance(g, (list, tuple)) and len(g) >= 3:
        try:
            import math
            pitch = math.degrees(math.asin(max(-1.0, min(1.0, float(g[0])))))
            roll = math.degrees(math.asin(max(-1.0, min(1.0, float(g[1])))))
        except Exception:
            pass
    return {"pitch": pitch, "roll": roll,
            "fallen": safety.get("fallen"), "picked_up": safety.get("picked_up"),
            "policy": st.get("policy")}


def sample_state(seconds, interval):
    """经 subprocess 跑 timeout robotctl monitor --json，采 seconds 秒。"""
    ch = sh("timeout %d robotctl monitor --json 2>&1" % (seconds + 3), t=seconds + 8)
    lines = (ch.get("out") or "").splitlines()
    samples = [s for ln in lines if (s := parse_state_line(ln))]
    return samples, lines[:5], ch.get("rc")


try:
    LOG["step_requested"] = STEP or "ALL"

    # ---------- S0/S1 前置只读复核 + 硬门 ----------
    s0 = guard_snapshot("S0_pre")
    LOG["boot_id"] = sh("cat /proc/sys/kernel/random/boot_id")["out"]
    LOG["svc"] = {x: sh("systemctl is-active %s" % x)["out"] for x in ("robotd", "configd", "padd")}
    pre = {
        "robotd_active": LOG["svc"].get("robotd") == "active",
        "sock_ok": os.path.exists("/run/robotd.sock"),
        "healthy": s0.get("healthy") is True,
        "imu_ready": s0.get("imu_ready") is True,
        "volt_ge_7_2": isinstance(s0.get("volt"), (int, float)) and s0["volt"] >= 7.2,
        "not_homed_yet": s0.get("homed") is False,
    }
    LOG["pre_gate"] = pre
    if not all(pre.values()):
        LOG["verdict"] = "ABORT_PRE_GATE"
        LOG["abort_reason"] = "前置门不全绿，拒绝 init: " + json.dumps(pre, ensure_ascii=False)
        sys.exit(0)  # JSON 由 finally 统一打印，避免两个对象

    if STEP == "PREONLY":
        LOG["verdict"] = "PRE_GATE_OK_NOT_EXECUTED"
        sys.exit(0)

    # ---------- S2 robot init ----------
    init = sh("sudo -n robotctl robot init 2>&1 || robotctl robot init 2>&1", t=45)
    LOG["init"] = init
    s2 = guard_snapshot("S2_after_init")
    # 给 ramp/cluster 一点稳定时间
    time.sleep(2)
    s2b = guard_snapshot("S2b_after_init_settle")

    # ---------- S3 guard 硬门 ----------
    g = (s2b.get("guard") or {})
    mje = g.get("max_joint_error_deg")
    tilt = g.get("tilt_deg")
    ready = g.get("ready") is True
    s3 = {
        "ready": ready,
        "max_joint_error_deg": mje,
        "mje_le_5": isinstance(mje, (int, float)) and mje <= 5.0,
        "tilt_deg": tilt,
        "tilt_le_10": isinstance(tilt, (int, float)) and tilt <= 10.0,
        "homed": s2b.get("homed"),
    }
    LOG["guard_gate"] = s3
    if not (s3["ready"] and s3["mje_le_5"] and s3["tilt_le_10"] and s3["homed"] is True):
        LOG["verdict"] = "ABORT_GUARD_NOT_READY_AFTER_INIT"
        LOG["abort_reason"] = "init 后 guard 未就绪/关节误差未收敛/未 homed —— 不 enable，姿态或零位不可信"
        sys.exit(0)

    if STEP == "INITONLY":
        LOG["verdict"] = "INIT_OK_GUARD_READY_NOT_ENABLED"
        sys.exit(0)

    # ---------- S4 robot enable ----------
    en = sh("sudo -n robotctl robot enable 2>&1 || robotctl robot enable 2>&1", t=30)
    LOG["enable"] = en
    ENABLED_BY_US = (en.get("rc") == 0)
    if not ENABLED_BY_US:
        LOG["verdict"] = "ABORT_ENABLE_FAILED"
        sys.exit(0)

    # ---------- S5 30s 站立观察 ----------
    samples, raw5, rc5 = sample_state(30, 2)
    LOG["stand_samples_n"] = len(samples)
    LOG["stand_sample_head"] = raw5
    LOG["monitor_rc"] = rc5
    tilts = [(s["pitch"], s["roll"]) for s in samples if s["pitch"] is not None]
    miss_fallen = sum(1 for s in samples if s.get("fallen") is None)
    miss_picked = sum(1 for s in samples if s.get("picked_up") is None)
    fallen_n = sum(1 for s in samples if s.get("fallen") is True)
    picked_n = sum(1 for s in samples if s.get("picked_up") is True)
    max_tilt = max((max(abs(p), abs(r)) for p, r in tilts), default=None)
    tj = {
        "n": len(tilts),
        "max_tilt_deg": round(max_tilt, 3) if max_tilt is not None else None,
        "within_3deg": max_tilt is not None and max_tilt <= 3.0,
        "fallen_n": fallen_n, "picked_n": picked_n,
        "miss_fallen": miss_fallen, "miss_picked": miss_picked,
        "emergency": fallen_n > 0 or picked_n > 0 or (max_tilt is not None and max_tilt > 45.0),
        "sample_head": [(round(p, 2), round(r, 2)) for p, r in tilts[:6]],
    }
    LOG["tilt_judge"] = tj

    if len(tilts) == 0 or miss_fallen or miss_picked:
        LOG["verdict"] = "STAND_UNVERIFIED"
        LOG["reason"] = "无倾角或 fallen/picked 缺失 -> UNVERIFIED 不假判 PASS"
    elif tj["emergency"]:
        LOG["verdict"] = "STAND_FALL_EMERGENCY"
    elif not tj["within_3deg"]:
        LOG["verdict"] = "STAND_TILT_EXCEED_3DEG"
    else:
        LOG["verdict"] = "STAND_PASS"

    # ---------- S6 受控收回（站立成功后也收回，避免长时间无人值守上力）----------
    off = safe_off("post_stand_" + LOG["verdict"])
    LOG["final_snapshot"] = guard_snapshot("S6_after_off")

finally:
    if ENABLED_BY_US:
        safe_off("finally_guard")
    LOG["enabled_flag_cleared"] = (ENABLED_BY_US is False)
    print(json.dumps(LOG, ensure_ascii=False))
