#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToF 8×8 感知+避障判决探针（板侧只读，零刷机/零intent/零物理）。

2026-12-13「感知层/决策层/执行层强化完善 + 多查资料 + 举一反三①复用现成通道」。
一手查证纠正：tofd 的 socket 是 /run/tofd/tof.sock（子目录，先前 ls /run/*.sock 漏看），
协议 tof.stream 订阅 → tof.frame 通知，TofFrame{rows,cols,distance_mm[i16],status[u8]} 行主序，
status 是 ST VL53L5CX 原始三态（range / 无目标 / 测失败），消费者应用 tof::Frame::zone 语义。

本探针做三层里【感知层 + 决策层判决】的真机落地：
  感知：连 tof.sock 订阅流，真读 N 帧 8×8 深度（含 seq/at_us/t_ns 新鲜度）。
  决策：几何分区（近身左/中/右 + 脚下地面），逐区取有效距离，避障仲裁真值表判 STOP/AVOID/IDLE。
  执行：本探针【不执行】——只输出决策，物理执行(转头/行走)需独立拍板(举一反三④)。

安全：纯只读订阅；不发光/不发 intent/不碰 torque/不驱动舵机/不写配置。断开 socket 即退出。
诚实：空场无真人/实物，检出率/误判率需现场验证；传感器日志曾见 lost/found 抖动，
      t_ns 新鲜度门用于识别；本探针证明"通道可用+判决可跑"，不声称真避障成功。
"""
import argparse
import json
import socket
import sys
import time

TOF_SOCK = "/run/tofd/tof.sock"
# ST VL53L5CX status 语义（一手：tof crate Frame::zone；这里用保守判据）
# status 0=valid range, 其他按"无效/超量程/失败"处理；不自行推距离阈值，只用距离分区。
STATUS_VALID = 0
# 分区距离阈值(mm)：工程初值，须现场标定（非一手定值）
NEAR_MM = 300      # 近身障碍带 ≤0.3m（调研：8×8 ToF 主场在近身0.3m）
FLOOR_BAND = 2     # 底部两行近似脚下地面带（布局假设，须按安装角标定）


def call(sock, method, params=None, timeout=2.0):
    sock.settimeout(timeout)
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or {}}, separators=(",", ":"))
    sock.sendall((line + "\n").encode())
    f = sock.makefile("rb")
    deadline = time.time() + timeout
    while time.time() < deadline:
        raw = f.readline()
        if not raw:
            break
        obj = json.loads(raw.decode("utf-8", "replace"))
        if obj.get("id") == 1:  # 订阅应答
            return obj
        # 其他通知先丢弃（首帧可能先到）
    return {"error": {"message": "no subscribe reply"}}


def parse_frame(obj):
    """只认 tof.frame 通知，返回结构化帧或 None。"""
    if obj.get("method") != "tof.frame":
        return None
    p = obj.get("params") or {}
    rows, cols = p.get("rows"), p.get("cols")
    dist, status = p.get("distance_mm"), p.get("status")
    if not (rows and cols and dist and status and len(dist) == rows * cols
            and len(status) == rows * cols):
        return None
    return {"seq": p.get("seq"), "at_us": p.get("at_us"), "t_ns": p.get("t_ns", 0),
            "rows": rows, "cols": cols, "distance_mm": dist, "status": status}


def zones(frame):
    """几何分区：近身左/中/右 + 脚下地面。每区取有效距离最小值(最近障碍)。"""
    rows, cols = frame["rows"], frame["cols"]
    dist, status = frame["distance_mm"], frame["status"]

    def zmin(r0, r1, c0, c1):
        vals = []
        for r in range(r0, min(r1, rows)):
            for c in range(c0, min(c1, cols)):
                i = r * cols + c
                if status[i] == STATUS_VALID and dist[i] > 0:
                    vals.append(dist[i])
        return min(vals) if vals else None

    mid = cols // 2
    return {
        "near_left": zmin(rows - FLOOR_BAND, rows, 0, mid),
        "near_right": zmin(rows - FLOOR_BAND, rows, mid, cols),
        "near_center": zmin(0, rows - FLOOR_BAND, mid - 1, mid + 1),
        "floor": zmin(rows - FLOOR_BAND, rows, 0, cols),
    }


def decide(z, now_ns, frame_tns, stale_ns=500_000_000):
    """避障仲裁：感知超时→STOP；近身中/左右有障碍→AVOID；否则 IDLE(无跟随信号)。"""
    if frame_tns and now_ns - frame_tns > stale_ns:
        return "STOP", "sensor_stale"
    near_vals = [v for k, v in z.items() if k.startswith("near") and v is not None]
    if any(v <= NEAR_MM for v in near_vals):
        return "AVOID", "near_obstacle"
    return "IDLE", "clear"


def selftest():
    """纯函数自检：分区+判决，含负对照。"""
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 构造 8×8 全有效 1000mm 帧
    d = [1000] * 64
    s = [0] * 64
    frame = {"seq": 1, "at_us": 1, "t_ns": 2_000_000_000, "rows": 8, "cols": 8,
             "distance_mm": d, "status": s}
    z = zones(frame)
    ck("zones_clear", all(v == 1000 for v in z.values()), "无障碍帧四区皆1000mm")
    cmd, why = decide(z, 2_100_000_000, frame["t_ns"])
    ck("clear_idle", cmd == "IDLE", "无障碍→IDLE")

    # 近身正中塞 200mm 障碍
    d2 = d[:]; s2 = s[:]
    d2[6 * 8 + 4] = 200
    z2 = zones({"seq": 2, "at_us": 2, "t_ns": 2_100_000_000, "rows": 8, "cols": 8,
                "distance_mm": d2, "status": s2})
    cmd2, why2 = decide(z2, 2_200_000_000, 2_100_000_000)
    ck("near_avoid", cmd2 == "AVOID" and "near" in why2, "近身200mm障碍→AVOID")

    # status 无效必须忽略（负对照：测失败不算障碍）
    d3 = d[:]; s3 = s[:]
    d3[6 * 8 + 4] = 50  # 极近但测失败
    s3[6 * 8 + 4] = 2
    z3 = zones({"seq": 3, "at_us": 3, "t_ns": 2_200_000_000, "rows": 8, "cols": 8,
                "distance_mm": d3, "status": s3})
    cmd3, _ = decide(z3, 2_300_000_000, 2_200_000_000)
    ck("invalid_status_ignored", cmd3 == "IDLE", "测失败(zone)的50mm不算障碍")

    # 感知超时→STOP（负对照）
    cmd4, why4 = decide(z, 9_000_000_000, frame["t_ns"])
    ck("stale_stop", cmd4 == "STOP" and "stale" in why4, "感知超时→STOP（独立安全）")

    # 帧结构非法→parse_frame 拒绝（负对照）
    bad = {"method": "tof.frame", "params": {"rows": 8, "cols": 8, "distance_mm": [1, 2]}}
    ck("bad_frame_rejected", parse_frame(bad) is None, "长度不符的坏帧被拒")

    # 订阅状态提取：accepted=true 但无传感器 → online=False（负对照：假绿必红）
    fake = {"result": {"accepted": True, "sensor": None,
                       "unavailable": "device 0x00 revision 0x00, neither VL53L5CX nor VL53L8CX"}}
    st_fake = sensor_status(fake)
    ck("fake_accepted_not_online", st_fake["accepted"] and not st_fake["online"],
       "accepted=true 但 sensor=None/unavailable≠空 ⇒ online=False（不假绿）")
    real = {"result": {"accepted": True, "sensor": "VL53L5CX", "unavailable": None}}
    ck("real_sensor_online", sensor_status(real)["online"],
       "sensor=VL53L5CX 且无 unavailable ⇒ online=True")

    n = len(checks); ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def sensor_status(sub):
    """从 tof.stream 订阅应答提取真实传感器状态。

    一手依据（tof/src/status.rs TofStreamResult::result，板上同源 rev 1fa8438）：
      accepted 永远为 true —— 只表示"订阅有效，帧来了会推给你"，不代表传感器在线。
      sensor   有芯片才非空（如 'VL53L5CX'）；
      unavailable 无芯片时给出原因（如 'device 0x00 revision 0x00...'）。
    只读 accepted 会把"传感器不存在"误标成订阅成功（假绿），必须读这两个字段。
    """
    res = (sub or {}).get("result") or {}
    sensor = res.get("sensor")
    unavailable = res.get("unavailable")
    return {
        "accepted": bool(res.get("accepted", False)),
        "sensor": sensor,
        "unavailable": unavailable,
        "online": bool(sensor) and not unavailable,
    }


def run_probe(n_frames, subscribe_timeout):
    """真机订阅 tof.sock 抓帧。返回证据 dict。"""
    result = {"connected": False, "subscribe": None, "sensor_status": None,
              "frames": [], "decisions": []}
    s = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(subscribe_timeout)
        s.connect(TOF_SOCK)
        result["connected"] = True
        sub = call(s, "tof.stream", {}, subscribe_timeout)
        result["subscribe"] = sub
        result["sensor_status"] = sensor_status(sub)
        f = s.makefile("rb")
        s.settimeout(min(subscribe_timeout, 2.0))
        deadline = time.time() + subscribe_timeout
        while time.time() < deadline and len(result["frames"]) < n_frames:
            try:
                raw = f.readline()
            except socket.timeout:
                continue
            if not raw:
                break
            obj = json.loads(raw.decode("utf-8", "replace"))
            fr = parse_frame(obj)
            if fr is None:
                continue
            z = zones(fr)
            now_ns = time.time_ns()
            cmd, why = decide(z, now_ns, fr["t_ns"])
            result["frames"].append({"seq": fr["seq"], "at_us": fr["at_us"],
                                     "t_ns": fr["t_ns"], "zones": z})
            result["decisions"].append({"seq": fr["seq"], "command": cmd, "reason": why})
    except Exception as e:
        result["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    finally:
        if s is not None:
            try: s.close()
            except Exception: pass
    result["n_frames"] = len(result["frames"])
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe", action="store_true", help="真机订阅抓帧（须在板上跑）")
    ap.add_argument("--frames", type=int, default=8)
    ap.add_argument("--timeout", type=float, default=12.0)
    ap.add_argument("--out", default=".workbuddy/evidence/tof-avoidance-probe-20261213.json")
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    if a.probe:
        r = run_probe(a.frames, a.timeout)
        checks, ok, n = selftest()
        ss = r.get("sensor_status") or {}
        # accepted=true 是订阅有效，不是传感器在线（status.rs 源码事实）。
        # 传感器明确 down（unavailable 非空 / sensor 空）时给独立 verdict，但一律不放绿。
        sensor_down = bool(ss) and not ss.get("online")
        verdict = ("TOF_AVOIDANCE_PROBE_OK" if ok == n and r.get("connected")
                   and r["n_frames"] > 0 else
                   "TOF_AVOIDANCE_SENSOR_DOWN" if sensor_down else
                   "TOF_AVOIDANCE_PROBE_INCOMPLETE")
        out = {
            "verdict": verdict,
            "date": "2026-12-13", "socket": TOF_SOCK,
            "selftest": "%d/%d" % (ok, n), "checks": checks,
            "sensor_status": ss,
            "probe": r,
            "three_layers": {
                "perception": "连tof.sock订阅流真读8×8深度(seq/at_us/t_ns+距离+status)",
                "decision": "几何分区(近身左/中/右+脚下)+避障仲裁(近障碍AVOID/超时STOP/否则IDLE)",
                "execution": "本探针不执行; 转头/行走属物理需独立拍板(零位未重校+torque off)",
            },
            "honesty": "只读订阅证明通道可用+判决可跑; 空场无实物, 检出率/误判率需现场验证; "
                       "分区距离阈值(300mm)/脚下带(2行)是工程初值须标定非一手定值; "
                       "t_ns新鲜度门识别传感器lost/found抖动; 零intent零torque零舵机零写板。",
        }
        with open(a.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print(json.dumps({k: out[k] for k in ("verdict", "selftest", "n_frames") if k in out}, ensure_ascii=False))
        print("probe n_frames=%d error=%s" % (r["n_frames"], r.get("error", "none")))
        print("subscribe=%s" % json.dumps(r.get("subscribe"), ensure_ascii=False)[:300])
        return 0 if out["verdict"] == "TOF_AVOIDANCE_PROBE_OK" else 1
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
