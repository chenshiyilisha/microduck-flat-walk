#!/usr/bin/env python3
"""MicroDuck 全硬件感知环 v3：摄像头 + ToF + i2c 头 IMU + 音频反馈 + 麦克风输入。

v2 → v3 唯一增量：新增第 4 路【麦克风输入】（此前只有音频输出 quack）。

一手事实（2026-12-22 现场核证，全部可复现）：
1. 麦克风已在用：robotd spawn pet-detect worker（日志 `petting detection listening`），
   `arecord -D md_mic_shared -f S16_LE -r 16000 -c 1 -t raw` 常驻，摸头→coo、环境声哨兵。
2. 官方 main.rs:2161 原话：「Ambient sound events have no consumer until the autonomous
   brain arrives; surfaced at debug so mic tuning on a bench has data to look at.」
   ⇒ 环境声事件（Noise/Voice）当前只打 debug 日志，无 RPC/socket 消费者 = 没进协同的真相。
3. `md_mic_shared` = `plug → dsnoop:CARD=aic3104,DEV=0`（/etc/asound.conf 一手）——dsnoop 是
   ALSA 多客户端共享插件。实测第二路 arecord 与 robotd 那路共存，3s 录到 93434 字节零冲突。
   ⇒ 之前「麦克风被独占不能接」的假设证伪。
4. 判据对齐官方 pet-detect worker.rs::SoundSentry（逐条照抄阈值，不掺私货）：
   on=floor*6 max 0.002 / off=floor*3 max 0.0012 / floor 0.995+0.005 慢自适应 /
   >94帧吸收为连续噪声 / quiet>=3 出事件 / dur<=12帧=Noise 否则 Voice / cooldown 31帧。

设计护栏：
- 麦克风默认关闭，必须 --mic 显式开启（不每次 spawn 额外进程）。
- 第二路 dsnoop 只读采集，零 intent、零 robotd 写、零关节物理、不碰 robotd pet-detect 那路。
- 感知结果当前不进 65D 策略 obs（OBS_LEN=65）；接策略需改 obs 并重训，不在本环范围。
"""
import argparse
import hashlib
import json
import math
import os
import socket
import subprocess
import sys
import time

# OpenLoong DataLogger::finishLine 模式：逐帧声明字段齐全 + 帧龄不过期才写入证据
from md_frame_completeness import FrameIncompleteError, TOF_FRAME_SCHEMA, validate_frame

MEDIA_SOCK = "/run/mediad/media.sock"
TOF_SOCK = "/run/tofd/tof.sock"
I2C_BUS = "/dev/i2c-3"
IMU_ADDR = 0x6A
MIC_ALSA = "md_mic_shared"
MIC_RATE = 16000
TOF_STATUS_VALID = (5, 9)
NEAR_MM = 250
STALE_NS = 500_000_000
# 官方 IsaacLab ToF 避障一手口径（.upstream/isaaclab-microduck-tof-nav-20261223/
# scripts/deploy/microduck_tof_nav/nav_pad.py:88-97,212-216,221-225）：
# status∈{5,9} 且 0.12–4.0 m；中心四列排除底两行(6,7)做 0.20 m 刹车。
TOF_MIN_MM, TOF_MAX_MM = 120, 4000
BRAKE_IGNORE_ROWS = (6, 7)
BRAKE_CENTER_COLS = 4

# ---- i2c SMBUS/IOCTL（一手：tof/vendor/platform.c 同款 I2C_RDWR）----
# fcntl 仅板上用（Linux），try 导入让本地 selftest 可跑（selftest 不碰 i2c 硬件函数）。
import ctypes
try:
    import fcntl
except ImportError:
    fcntl = None

class I2CMsg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_ushort), ("flags", ctypes.c_ushort),
                ("len", ctypes.c_ushort), ("buf", ctypes.POINTER(ctypes.c_uint8))]
class I2CRdwr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(I2CMsg)), ("nmsgs", ctypes.c_int)]
I2C_RDWR = 0x0707

def i2c_read_bytes(addr, reg, n, fd=None):
    own = fd is None
    if own:
        fd = os.open(I2C_BUS, os.O_RDWR)
    try:
        tx = (ctypes.c_uint8 * 1)(reg)
        rx = (ctypes.c_uint8 * n)()
        m0 = I2CMsg(addr, 0, 1, tx)
        m1 = I2CMsg(addr, 1, n, rx)
        arr = (I2CMsg * 2)(m0, m1)
        arg = I2CRdwr(arr, 2)
        fcntl.ioctl(fd, I2C_RDWR, arg)
        return bytes(rx)
    finally:
        if own:
            os.close(fd)

def imu_snapshot():
    out = {"ok": False, "sensor": "head_imu_i2c"}
    try:
        fd = os.open(I2C_BUS, os.O_RDWR)
        who = i2c_read_bytes(IMU_ADDR, 0x0F, 1, fd)[0]
        acc = i2c_read_bytes(IMU_ADDR, 0x28, 6, fd)
        gyr = i2c_read_bytes(IMU_ADDR, 0x22, 6, fd)
        ctrl1 = i2c_read_bytes(IMU_ADDR, 0x10, 1, fd)[0]
        ctrl2 = i2c_read_bytes(IMU_ADDR, 0x11, 1, fd)[0]
        os.close(fd)
        ax, ay, az = [int.from_bytes(acc[i:i+2], "little", signed=True) / 8192.0
                      for i in (0, 2, 4)]
        gx, gy, gz = [int.from_bytes(gyr[i:i+2], "little", signed=True) / 65.5
                      for i in (0, 2, 4)]
        mag = math.sqrt(ax*ax + ay*ay + az*az)
        tilt = math.degrees(math.acos(min(1.0, abs(az) / mag))) if mag > 0 else 0.0
        out.update({"ok": who == 0x70 and 0.5 < mag < 1.5,
                    "who_am_i": hex(who), "ctrl1_xl": hex(ctrl1), "ctrl2_g": hex(ctrl2),
                    "accel_g": [round(ax, 4), round(ay, 4), round(az, 4)],
                    "gyro_dps": [round(gx, 3), round(gy, 3), round(gz, 3)],
                    "gravity_mag_g": round(mag, 4), "tilt_from_vertical_deg": round(tilt, 2),
                    "recv_ns": time.time_ns()})
        return out
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        return out

# ---- 摄像头 media.frame ----
def _rpc_line(sock, method, params=None, timeout=2.0):
    sock.settimeout(timeout)
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or {}}, separators=(",", ":"))
    sock.sendall((line + "\n").encode())
    buf = b""
    while b"\n" not in buf:
        c = sock.recv(65536)
        if not c:
            break
        buf += c
    if b"\n" not in buf:
        return {"error": {"message": "no reply line"}}, b""
    head, rest = buf.split(b"\n", 1)
    try:
        return json.loads(head.decode("utf-8", "replace")), rest
    except Exception as e:
        return {"error": {"message": "bad json: %s" % e}}, rest

def camera_frame(timeout=3.0, with_pixels=False):
    out = {"ok": False, "sensor": "camera"}
    s = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.connect(MEDIA_SOCK)
        obj, rest = _rpc_line(s, "media.frame", {}, timeout)
        if "error" in obj:
            out["error"] = obj["error"]
            return out
        r = obj.get("result") or {}
        n = r.get("bytes")
        if not (n and r.get("width") and r.get("height") and r.get("format")):
            out["error"] = {"message": "bad header"}
            return out
        deadline = time.time() + timeout
        while len(rest) < n and time.time() < deadline:
            c = s.recv(min(65536, n - len(rest)))
            if not c:
                break
            rest += c
        got = len(rest)
        out.update({"ok": got == n, "bytes": n, "got_bytes": got,
                    "format": r.get("format"), "width": r.get("width"),
                    "height": r.get("height"), "rotate": r.get("rotate"),
                    "captured_at_unix_us": r.get("captured_at_unix_us"),
                    "recv_ns": time.time_ns()})
        if got == n:
            out["sha256_16"] = hashlib.sha256(rest[:n]).hexdigest()[:16]
            if with_pixels:
                out["pixels"] = rest[:n]
        return out
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        return out
    finally:
        if s:
            try:
                s.close()
            except Exception:
                pass

# ---- ToF tof.stream ----
def tof_frame(raw, recv_ns=None):
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except Exception:
        return None
    if obj.get("method") != "tof.frame":
        return None
    p = obj.get("params") or {}
    rows, cols, d, st = p.get("rows"), p.get("cols"), p.get("distance_mm"), p.get("status")
    if not (rows and cols and d and st and len(d) == rows*cols and len(st) == rows*cols):
        return None
    return {"seq": p.get("seq"), "at_us": p.get("at_us"),
            "recv_ns": recv_ns if recv_ns is not None else time.time_ns(),
            "rows": rows, "cols": cols, "distance_mm": d, "status": st}

def tof_zones(fr):
    rows, cols, d, st = fr["rows"], fr["cols"], fr["distance_mm"], fr["status"]
    def zmin(r0, r1, c0, c1):
        vals = [d[r*cols+c] for r in range(r0, min(r1, rows)) for c in range(c0, min(c1, cols))
                if st[r*cols+c] in TOF_STATUS_VALID and d[r*cols+c] > 0]
        return min(vals) if vals else None
    mid = cols // 2
    return {"near_left": zmin(rows-2, rows, 0, mid),
            "near_right": zmin(rows-2, rows, mid, cols),
            "near_center": zmin(0, rows-2, mid-1, mid+1),
            "floor": zmin(rows-2, rows, 0, cols)}

def tof_metrics(fr, now_ns=None):
    """Official nav_pad-compatible raw ToF evidence: valid mask + centred clearance + age.

    Returns None when the frame is not 8x8 (no invented defaults). `ranges_mm` keeps raw
    readings for audit; `valid` is the official mask (status {5,9} AND 0.12-4.0 m);
    `center_min_m` is the nearest valid reading in cols [2:6], rows except (6,7).
    """
    if not fr or fr.get("rows") != 8 or fr.get("cols") != 8:
        return None
    d, st = fr["distance_mm"], fr["status"]
    if len(d) != 64 or len(st) != 64:
        return None
    now_ns = time.time_ns() if now_ns is None else now_ns
    valid = [int(s in TOF_STATUS_VALID and isinstance(v, (int, float))
                 and not isinstance(v, bool) and TOF_MIN_MM <= v <= TOF_MAX_MM)
             for v, s in zip(d, st)]
    mid = 4
    c0, c1 = mid - BRAKE_CENTER_COLS // 2, mid + BRAKE_CENTER_COLS // 2  # [2:6]
    vals = [d[r * 8 + c] / 1000.0 for r in range(8) if r not in BRAKE_IGNORE_ROWS
            for c in range(c0, c1) if valid[r * 8 + c]]
    recv_ns = fr.get("recv_ns") or 0
    return {"age_s": max(0.0, (now_ns - recv_ns) / 1e9) if recv_ns else None,
            "ranges_mm": list(d), "valid": valid, "valid_count": sum(valid),
            "center_min_m": min(vals) if vals else None}

def fresh(recv_ns, now_ns, stale_ns=STALE_NS):
    return "fresh" if recv_ns and now_ns - recv_ns <= stale_ns else "stale"

# ---- 音频输出反馈（可选，不碰物理）----
def audio_quack():
    try:
        r = subprocess.run(["robotctl", "quack"], capture_output=True, text=True, timeout=8)
        return {"ok": r.returncode == 0, "rc": r.returncode,
                "stdout": r.stdout.strip()[:80], "stderr": r.stderr.strip()[-120:]}
    except Exception as e:
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, str(e)[:120])}

# ---- 麦克风输入（v3 新增）—— 判据对齐官方 pet-detect SoundSentry ----
SENTRY_FRAME = 512          # 32ms @16kHz，与官方一致
FLOOR_INIT = 0.003
COOLDOWN_FRAMES = 31

class SoundSentry:
    """官方 worker.rs::SoundSentry 的逐条 Python 移植（只读判据，不改官方阈值）。"""
    def __init__(self, floor=FLOOR_INIT):
        self.floor = floor
        self.in_event = False
        self.event_frames = 0
        self.quiet_frames = 0
        self.cooldown_frames = 0
        self.event_peak = 0.0

    def push_rms(self, rms):
        """喂一个 SENTRY_FRAME 的 RMS，返回事件列表（Noise/Voice）。"""
        out = []
        on_thresh = max(self.floor * 6.0, 0.002)
        off_thresh = max(self.floor * 3.0, 0.0012)
        if not self.in_event:
            self.floor = 0.995 * self.floor + 0.005 * rms
            if rms > on_thresh and self.cooldown_frames == 0:
                self.in_event = True
                self.event_frames = 1
                self.quiet_frames = 0
                self.event_peak = rms
        else:
            self.event_frames += 1
            self.event_peak = max(self.event_peak, rms)
            if rms < off_thresh:
                self.quiet_frames += 1
            else:
                self.quiet_frames = 0
            if self.event_frames > 94:
                self.in_event = False
                self.floor = max(self.floor, rms * 0.5)
                self.cooldown_frames = COOLDOWN_FRAMES
            elif self.quiet_frames >= 3:
                self.in_event = False
                self.cooldown_frames = COOLDOWN_FRAMES
                dur = self.event_frames - self.quiet_frames
                out.append("Noise" if dur <= 12 else "Voice")
        if self.cooldown_frames > 0:
            self.cooldown_frames -= 1
        return out

def _rms(ih16):
    """int16 raw → RMS（归一化 ±1），对齐官方 i16_to_f32。"""
    n = len(ih16) // 2
    if n == 0:
        return 0.0
    s = sum((int.from_bytes(ih16[i:i+2], "little", signed=True) / 32768.0) ** 2
            for i in range(0, n*2, 2))
    return math.sqrt(s / n)

def mic_snapshot(ms=1500):
    """第二路 dsnoop arecord 采 raw → 分帧 RMS → SoundSentry 事件。只读零 intent。"""
    out = {"ok": False, "sensor": "mic", "alsa": MIC_ALSA, "events": [], "frames": 0}
    proc = None
    try:
        proc = subprocess.Popen(
            ["arecord", "-D", MIC_ALSA, "-f", "S16_LE", "-r", str(MIC_RATE), "-c", "1", "-t", "raw"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        deadline = time.time() + ms / 1000.0
        buf = bytearray()
        need = SENTRY_FRAME * 2
        sentry = SoundSentry()
        peak_rms = 0.0
        while time.time() < deadline:
            chunk = proc.stdout.read(need - len(buf))
            if not chunk:
                break
            buf.extend(chunk)
            while len(buf) >= need:
                frame = bytes(buf[:need])
                del buf[:need]
                rms = _rms(frame)
                peak_rms = max(peak_rms, rms)
                out["frames"] += 1
                for ev in sentry.push_rms(rms):
                    out["events"].append({"event": ev, "at_frame": out["frames"],
                                          "peak_rms": round(sentry.event_peak, 6)})
        out.update({"ok": out["frames"] > 0, "peak_rms": round(peak_rms, 6),
                    "floor_final": round(sentry.floor, 6), "bytes": out["frames"] * need,
                    "recv_ns": time.time_ns()})
        return out
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        return out
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

def selftest():
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})
    d = [1000]*64
    fr5 = tof_frame(json.dumps({"method":"tof.frame","params":{
        "seq":1,"rows":8,"cols":8,"distance_mm":d,"status":[5]*64}}).encode(), 2_000_000_000)
    ck("tof_status5", all(v == 1000 for v in tof_zones(fr5).values()), "status=5 有效")
    fr0 = tof_frame(json.dumps({"method":"tof.frame","params":{
        "seq":2,"rows":8,"cols":8,"distance_mm":d,"status":[0]*64}}).encode(), 2_000_000_000)
    ck("tof_status0_ignored", all(v is None for v in tof_zones(fr0).values()), "status=0 无效(假绿回归)")
    ck("fresh_100ms", fresh(2_000_000_000, 2_100_000_000) == "fresh", "100ms=fresh")
    ck("stale_600ms", fresh(2_000_000_000, 2_600_000_000) == "stale", "600ms=stale")
    ck("reject_other_method", tof_frame(b'{"method":"robot.state"}') is None, "非tof.frame被拒")
    # 官方 nav_pad 中心刹车口径（status/量程/底两行/中心四列/帧龄）
    def _mk(d_vals, st_vals, recv_ns=2_000_000_000):
        return tof_frame(json.dumps({"method": "tof.frame", "params": {
            "seq": 9, "rows": 8, "cols": 8, "distance_mm": d_vals,
            "status": st_vals}}).encode(), recv_ns)
    m5 = tof_metrics(_mk([1000]*64, [5]*64), 2_250_000_000)
    ck("metrics_age_and_clear", m5 and abs(m5["age_s"] - 0.25) < 1e-6
       and m5["center_min_m"] == 1.0 and m5["valid_count"] == 64, "age=0.25s center=1.0m")
    d_near = [1000]*64; d_near[0*8+3] = 180
    m_near = tof_metrics(_mk(d_near, [5]*64), 2_100_000_000)
    ck("metrics_center_brake_180mm", m_near and abs(m_near["center_min_m"] - 0.18) < 1e-9,
       "中心四列180mm→0.18m")
    d_floor = [1000]*64; d_floor[6*8+3] = 180; d_floor[7*8+3] = 150
    m_floor = tof_metrics(_mk(d_floor, [5]*64), 2_100_000_000)
    ck("metrics_ignore_floor_rows", m_floor and m_floor["center_min_m"] == 1.0,
       "底两行(6,7)排除在障碍外")
    d_side = [1000]*64; d_side[2*8+1] = 150
    m_side = tof_metrics(_mk(d_side, [5]*64), 2_100_000_000)
    ck("metrics_outside_center_ignored", m_side and m_side["center_min_m"] == 1.0,
       "中心四列外不算刹车")
    m_badst = tof_metrics(_mk(d_near, [0]*64), 2_100_000_000)
    ck("metrics_status0_invalid", m_badst and m_badst["center_min_m"] is None
       and m_badst["valid_count"] == 0, "status=0 不产生有效距离")
    d_range = [100]*64
    m_range = tof_metrics(_mk(d_range, [5]*64), 2_100_000_000)
    ck("metrics_min_range_guard", m_range and m_range["center_min_m"] is None,
       "<0.12m 超量程下限判无效")
    d_far = [4500]*64
    m_far = tof_metrics(_mk(d_far, [5]*64), 2_100_000_000)
    ck("metrics_max_range_guard", m_far and m_far["center_min_m"] is None,
       ">4.0m 超量程上限判无效")
    ck("metrics_reject_non8x8", tof_metrics(None) is None, "缺帧返回None不造默认")
    # OpenLoong DataLogger::finishLine 逐帧完整性闸门（半帧/陈旧帧拒收）
    _good = {"seq": 9, "freshness": "fresh", "zones": {}, "decision": "IDLE",
             "age_s": 0.10, "ranges_mm": [1000]*64, "valid": [1]*64,
             "valid_count": 64, "center_min_m": 1.0, "status_hist": {"5": 64}}
    def _rejects_frame(fr):
        try:
            validate_frame(fr, TOF_FRAME_SCHEMA)
            return False
        except FrameIncompleteError:
            return True
    ck("frame_complete_pass", validate_frame(_good, TOF_FRAME_SCHEMA)["valid_count"] == 64,
       "声明字段齐全通过")
    ck("frame_complete_reject_stale", _rejects_frame(dict(_good, age_s=0.30)),
       "age_s=0.30 半帧/陈旧帧拒收")
    ck("frame_complete_reject_missing", _rejects_frame({k: v for k, v in _good.items() if k != "valid"}),
       "缺 valid 字段拒收")
    ok_mag = lambda m: 0.5 < m < 1.5
    ck("imu_gravity_sanity", ok_mag(0.99) and not ok_mag(0.0), "|g|≈1 合理,0 不合理")
    # 麦克风 SoundSentry 判据（不连板，合成信号）
    s = SoundSentry()
    ck("mic_silence_no_event", not any(s.push_rms(0.0005) for _ in range(200)), "静默不出事件")
    s2 = SoundSentry()
    evs = []
    # 短促响 6 帧再静 4 帧 → Noise
    for _ in range(6):
        evs += s2.push_rms(0.05)
    for _ in range(4):
        evs += s2.push_rms(0.0001)
    ck("mic_transient_noise", "Noise" in evs, "短瞬态=Noise")
    s3 = SoundSentry()
    evs3 = []
    for _ in range(20):
        evs3 += s3.push_rms(0.05)
    for _ in range(4):
        evs3 += s3.push_rms(0.0001)
    ck("mic_utterance_voice", "Voice" in evs3, "持续话语=Voice")
    s4 = SoundSentry()
    ck("mic_continuous_absorbed", not any(s4.push_rms(0.02) for _ in range(120)), "连续噪声吸收不出事件")
    # _rms 解码 sanity
    import struct
    ck("mic_rms_decode", abs(_rms(struct.pack("<8h", *([10000]*8))) - (10000/32768.0)) < 1e-4,
       "int16 raw→RMS 正确")
    return {"checks": checks, "total": len(checks),
            "passed": sum(c["ok"] for c in checks), "ok": all(c["ok"] for c in checks)}

def run(cam_n, tof_n, imu_n, quack_on_avoid, mic, mic_ms):
    R = {"ts_ns": time.time_ns(), "camera": [], "tof": [], "imu": [], "mic": None,
         "audio": None, "errors": []}
    for i in range(cam_n):
        fr = camera_frame()
        R["camera"].append(fr)
        if not fr.get("ok") and "error" in fr:
            R["errors"].append("camera: %s" % fr["error"].get("message"))
    for i in range(imu_n):
        fr = imu_snapshot()
        R["imu"].append(fr)
        if not fr.get("ok") and "error" in fr:
            R["errors"].append("imu: %s" % fr["error"].get("message"))
    if mic:
        mf = mic_snapshot(mic_ms)
        R["mic"] = mf
        if not mf.get("ok") and "error" in mf:
            R["errors"].append("mic: %s" % mf["error"].get("message"))
    s = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(3.0)
        s.connect(TOF_SOCK)
        _rpc_line(s, "tof.stream", {}, 3.0)
        f = s.makefile("rb")
        s.settimeout(2.0)
        deadline = time.time() + 8
        while time.time() < deadline and len(R["tof"]) < tof_n:
            try:
                raw = f.readline()
            except socket.timeout:
                continue
            if not raw:
                break
            recv_ns = time.time_ns()
            fr = tof_frame(raw, recv_ns)
            if fr is None:
                continue
            z = tof_zones(fr)
            near = [v for k, v in z.items() if k.startswith("near") and v is not None]
            decision = "AVOID" if any(v <= NEAR_MM for v in near) else "IDLE"
            m = tof_metrics(fr, time.time_ns())
            rec = {"seq": fr["seq"], "freshness": fresh(recv_ns, time.time_ns()),
                   "zones": z, "decision": decision,
                   "age_s": m["age_s"] if m else None,
                   "ranges_mm": m["ranges_mm"] if m else None,
                   "valid": m["valid"] if m else None,
                   "valid_count": m["valid_count"] if m else None,
                   "center_min_m": m["center_min_m"] if m else None,
                   "status_hist": {str(k): fr["status"].count(k) for k in sorted(set(fr["status"]))}}
            try:
                validate_frame(rec, TOF_FRAME_SCHEMA)
            except FrameIncompleteError as e:
                R["errors"].append("tof_frame: %s" % str(e)[:200])
                continue
            R["tof"].append(rec)
    except Exception as e:
        R["errors"].append("tof: %s: %s" % (type(e).__name__, str(e)[:200]))
    finally:
        if s:
            try:
                s.close()
            except Exception:
                pass
    if quack_on_avoid and any(t["decision"] == "AVOID" for t in R["tof"]):
        R["audio"] = audio_quack()
    R["n_camera"] = len(R["camera"]); R["n_imu"] = len(R["imu"]); R["n_tof"] = len(R["tof"])
    R["camera_ok"] = sum(1 for f in R["camera"] if f.get("ok"))
    R["imu_ok"] = sum(1 for f in R["imu"] if f.get("ok"))
    R["mic_ok"] = bool(mic and R["mic"] and R["mic"].get("ok"))
    R["ok"] = (R["camera_ok"] == cam_n and R["imu_ok"] == imu_n and R["n_tof"] == tof_n
               and not R["errors"] and (not mic or R["mic_ok"]))
    return R

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--camera", type=int, default=1)
    ap.add_argument("--tof", type=int, default=5)
    ap.add_argument("--imu", type=int, default=2)
    ap.add_argument("--mic", action="store_true", help="开启第4路麦克风输入(dsnoop第二路)")
    ap.add_argument("--mic-ms", type=int, default=1500, help="麦克风采集时长ms")
    ap.add_argument("--quack-on-avoid", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = selftest() if a.selftest else run(a.camera, a.tof, a.imu, a.quack_on_avoid, a.mic, a.mic_ms)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, separators=(",", ":")))
    else:
        if "checks" in r:
            for c in r["checks"]:
                print("[%s] %s" % ("PASS" if c["ok"] else "FAIL", c["name"]))
            print("SELFTEST %d/%d %s" % (r["passed"], r["total"], "ALL_PASS" if r["ok"] else "FAIL"))
        else:
            for f in r["camera"]:
                print("[camera] ok=%s %sx%s sha=%s" % (f.get("ok"), f.get("width"), f.get("height"), f.get("sha256_16")))
            for f in r["imu"]:
                print("[head-imu] ok=%s who=%s acc=%s gyro=%s |g|=%.3f tilt=%.1fdeg" % (
                    f.get("ok"), f.get("who_am_i"), f.get("accel_g"), f.get("gyro_dps"),
                    f.get("gravity_mag_g", 0), f.get("tilt_from_vertical_deg", 0)))
            for t in r["tof"]:
                print("[tof] seq=%s %s zones=%s decision=%s center_min_m=%s age_s=%s" % (
                    t["seq"], t["freshness"], t["zones"], t["decision"],
                    t.get("center_min_m"), t.get("age_s")))
            if r["mic"]:
                m = r["mic"]
                print("[mic] ok=%s frames=%d peak_rms=%.5f floor=%.5f events=%s%s" % (
                    m.get("ok"), m.get("frames", 0), m.get("peak_rms", 0), m.get("floor_final", 0),
                    [e["event"] for e in m.get("events", [])],
                    (" err="+m["error"]) if m.get("error") else ""))
            print("[audio] %s" % r["audio"])
            print("RING %s cam=%d/%d imu=%d/%d tof=%d/%d mic=%s errors=%s" % (
                "OK" if r["ok"] else "FAIL", r["camera_ok"], r["n_camera"], r["imu_ok"],
                r["n_imu"], r["n_tof"], r["n_tof"], "ON" if r.get("mic_ok") else "OFF", r["errors"]))
    sys.exit(0 if r["ok"] else 1)

if __name__ == "__main__":
    main()
