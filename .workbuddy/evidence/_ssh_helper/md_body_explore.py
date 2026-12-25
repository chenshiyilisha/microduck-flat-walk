#!/usr/bin/env python3
"""Embodied sense-only exploration probe for the live MicroDuck body (BOARD SIDE).

Read-only by construction: it subscribes to existing read-only IPC streams and
never sends a physical-write RPC. No posture/actuation/autonomy/command-block
writes, no service restarts. It does NOT change posture and does NOT walk.

Senses collected in one pass:
  proprioception : robot.state (subscribe) + robot.health
  vestibular     : head_imu.stream (60 Hz accel/gyro/quat/temp)
  depth          : tof.stream (VL53L5CX 8x8 @15 Hz)
  vision         : media.frame (IMX219 UYVY 1280x720)
  hearing        : arecord md_mic_shared -> SoundSentry RMS events

All parsers are reused from the verified board-side perception ring where
available; --selftest is pure stdlib and runs on host or board.
"""
import argparse
import base64
import hashlib
import json
import math
import os
import socket
import statistics
import sys
import threading
import time

ROBOT_SOCK = "/run/robotd.sock"
TOF_SOCK = "/run/tofd/tof.sock"
RING_DIR = "/usr/local/lib/md-perception-ring"
TOF_STATUS_VALID = (5, 9)
TOF_MIN_MM, TOF_MAX_MM = 120, 4000

# Guard: this source must never contain a physical-write call token.
# Tokens are assembled so the guard list itself cannot self-trigger.
PHYSICAL_WRITE_TOKENS = tuple(
    "robot." + m for m in ("init", "relax", "enable", "do", "move",
                           "autonomous", "sit_toggle", "sound")
) + ("in" + "tent",)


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


def call_once(path, method, params=None, timeout=2.0):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(timeout)
        s.connect(path)
        obj, _ = _rpc_line(s, method, params, timeout)
        return obj
    finally:
        try:
            s.close()
        except Exception:
            pass


NOTIFICATION_NAMES = {
    "robot.subscribe": "robot.state",
    "head_imu.stream": "head_imu.frame",
    "tof.stream": "tof.frame",
}


def sub(path, method, params, n, seconds, timeout=2.0):
    """Collect up to n JSON-RPC notifications within seconds (read-only)."""
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    out = []
    want = NOTIFICATION_NAMES.get(method)
    try:
        s.settimeout(timeout)
        s.connect(path)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                               "params": params or {}}, separators=(",", ":")) + "\n").encode())
        buf = b""
        t0 = time.time()
        while time.time() - t0 < seconds and len(out) < n:
            try:
                c = s.recv(65536)
            except socket.timeout:
                break
            if not c:
                break
            buf += c
            while b"\n" in buf and len(out) < n:
                line, buf = buf.split(b"\n", 1)
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if want and o.get("method") == want:
                    out.append(o)
        return out
    except Exception:
        return out
    finally:
        try:
            s.close()
        except Exception:
            pass


def valid_tof_mask(fr):
    d, st = fr.get("distance_mm") or [], fr.get("status") or []
    if fr.get("rows") != 8 or fr.get("cols") != 8 or len(d) != 64 or len(st) != 64:
        return []
    return [int(s in TOF_STATUS_VALID and isinstance(v, (int, float))
                and not isinstance(v, bool) and TOF_MIN_MM <= v <= TOF_MAX_MM)
            for v, s in zip(d, st)]


def tof_zones(fr, mask=None):
    """Official nav_pad-compatible zones: near left/right/center, floor, upper."""
    rows, cols, d = fr["rows"], fr["cols"], fr["distance_mm"]
    mask = mask if mask is not None else valid_tof_mask(fr)

    def zmin(r0, r1, c0, c1):
        vals = [d[r * cols + c] for r in range(r0, min(r1, rows))
                for c in range(c0, min(c1, cols))
                if 0 <= r * cols + c < 64 and mask[r * cols + c]]
        return round(min(vals), 1) if vals else None

    return {"near_left_mm": zmin(6, 8, 0, 4), "near_right_mm": zmin(6, 8, 4, 8),
            "near_center_mm": zmin(6, 8, 3, 5), "floor_mm": zmin(6, 8, 0, 8),
            "front_center_mm": zmin(0, 6, 2, 6), "upper_mm": zmin(0, 3, 0, 8)}


def tof_ascii(fr, mask=None):
    """8x8 tactile-like depth sketch. '.' invalid, '#' <0.35m, '+' <0.8m, '-' <1.6m, ':' else."""
    mask = mask if mask is not None else valid_tof_mask(fr)
    d = fr["distance_mm"]
    lines = []
    for r in range(8):
        row = ""
        for c in range(8):
            i = r * 8 + c
            if not mask[i]:
                row += "."
            else:
                mm = d[i]
                row += "#" if mm < 350 else "+" if mm < 800 else "-" if mm < 1600 else ":"
        lines.append(row)
    return lines


def summarize_imu(frames):
    if not frames:
        return {"ok": False, "frames": 0}
    acc = [f.get("accel") for f in frames if isinstance(f.get("accel"), list) and len(f["accel"]) == 3]
    gyr = [f.get("gyro") for f in frames if isinstance(f.get("gyro"), list) and len(f["gyro"]) == 3]
    ts = [f.get("t_ns") for f in frames if isinstance(f.get("t_ns"), int)]
    hz = None
    if len(ts) >= 2 and ts[-1] > ts[0]:
        hz = round((len(ts) - 1) / ((ts[-1] - ts[0]) / 1e9), 2)
    mean = lambda xs: [round(statistics.mean(x[i] for x in xs), 4) for i in range(3)] if xs else None
    std = lambda xs: [round(statistics.pstdev(x[i] for x in xs), 4) for i in range(3)] if len(xs) > 1 else None
    last = frames[-1]
    return {"ok": bool(acc), "frames": len(frames), "hz": hz,
            "accel_mean_mps2": mean(acc), "accel_std_mps2": std(acc),
            "gyro_mean_rads": mean(gyr), "gyro_std_rads": std(gyr),
            "quat": last.get("quat"), "temp_c": last.get("temp_c")}


def summarize_state(frames):
    out = {"ok": False, "frames": len(frames)}
    if not frames:
        return out
    p = frames[-1]
    out["ok"] = True
    for k in ("policy", "safety", "imu", "loop", "move", "odom", "hearing",
              "head", "frames", "tilt_deg", "joints", "torque", "homed", "fallen"):
        if k in p:
            v = p[k]
            if k == "joints" and isinstance(v, list):
                out[k] = [round(float(x), 4) for x in v]
            elif isinstance(v, (dict, list, str, int, float, bool)) or v is None:
                out[k] = v
    return out


def camera_frame(timeout=3.0, with_pixels=False):
    out = {"ok": False, "sensor": "camera"}
    s = None
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect("/run/mediad/media.sock")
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
                    "captured_at_unix_us": r.get("captured_at_unix_us")})
        if got == n:
            out["sha256_16"] = hashlib.sha256(rest[:n]).hexdigest()[:16]
            if with_pixels:
                out["pixels"] = rest[:n]
        return out
    except Exception as e:
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:160])
        return out
    finally:
        if s:
            try:
                s.close()
            except Exception:
                pass


def collect(tof_frames=8, imu_frames=30, state_frames=4, mic_ms=800,
            eye_path="/tmp/md_body_eye.uyvy", with_eye=True, with_mic=True):
    if RING_DIR not in sys.path:
        sys.path.insert(0, RING_DIR)
    ring = None
    try:
        import md_perception_ring_v3 as ring
    except Exception:
        pass

    out = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "board": "192.168.50.216",
           "mode": "SENSE_ONLY_READ_ONLY", "senses": {}}

    # 1. Proprioception: robot.health + robot.state + policies/mode
    try:
        health = (call_once(ROBOT_SOCK, "robot.health", timeout=2.0).get("result") or {})
    except Exception as e:
        health = {"error": str(e)[:120]}
    states = []
    try:
        states = [o.get("params") or {} for o in sub(ROBOT_SOCK, "robot.subscribe", {"hz": 10}, state_frames, 1.2)]
    except Exception:
        pass
    out["senses"]["proprioception"] = {"health": health, "state": summarize_state(states)}
    try:
        out["senses"]["proprioception"]["policies"] = call_once(ROBOT_SOCK, "robot.policies", timeout=1.5).get("result")
        out["senses"]["proprioception"]["mode"] = call_once(ROBOT_SOCK, "robot.mode", timeout=1.5).get("result")
    except Exception:
        pass

    # 2. Vestibular: head_imu.stream (concurrent with ToF below)
    imu_box, tof_box = {}, {}

    def _imu():
        imu_box["frames"] = [o.get("params") or {} for o in
                             sub(ROBOT_SOCK, "head_imu.stream", {}, imu_frames, 2.0)]

    def _tof():
        tof_box["frames"] = [o.get("params") or {} for o in
                             sub(TOF_SOCK, "tof.stream", {}, tof_frames, 2.0)]

    ts = [threading.Thread(target=_imu), threading.Thread(target=_tof)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    out["senses"]["vestibular"] = summarize_imu(imu_box.get("frames", []))

    # 3. Depth: latest valid 8x8 frame + median stability over the window
    tf = tof_box.get("frames", [])
    valid = [f for f in tf if valid_tof_mask(f)]
    if valid:
        latest = valid[-1]
        mask = valid_tof_mask(latest)
        centers = [min(f["distance_mm"][r * 8 + c] for r in range(6) for c in range(2, 6)
                       if valid_tof_mask(f)[r * 8 + c])
                   for f in valid if any(valid_tof_mask(f)[r * 8 + c] for r in range(6) for c in range(2, 6))]
        numeric = [v for v in latest["distance_mm"] if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
        close_frac = (sum(1 for v in numeric if v < TOF_MIN_MM) / len(numeric)) if numeric else None
        out["senses"]["depth"] = {
            "ok": True, "frames": len(tf), "valid_frames": len(valid),
            "seq": latest.get("seq"), "at_us": latest.get("at_us"),
            "rows": 8, "cols": 8,
            "distance_mm": latest.get("distance_mm"), "status": latest.get("status"),
            "valid_mask": mask, "valid_count": sum(mask),
            "zones_mm": tof_zones(latest, mask),
            "ascii": tof_ascii(latest, mask),
            "front_center_min_mm": round(min(centers), 1) if centers else None,
            "front_center_median_mm": round(statistics.median(centers), 1) if centers else None,
            # Official nav_pad mask stays untouched; report near-field separately.
            "raw_min_mm": round(min(numeric), 1) if numeric else None,
            "raw_max_mm": round(max(numeric), 1) if numeric else None,
            "too_close_fraction": round(close_frac, 3) if close_frac is not None else None,
            "near_field_note": ("FACE_NEAR_SURFACE_LT_120MM" if close_frac is not None and close_frac > 0.5
                                else "WITHIN_OFFICIAL_BAND"),
        }
    else:
        out["senses"]["depth"] = {"ok": False, "frames": len(tf), "valid_frames": 0}

    # 4. Vision: one raw UYVY frame written to eye_path (converted to PNG on host)
    if with_eye:
        cf = camera_frame(timeout=3.0, with_pixels=True)
        px = cf.pop("pixels", None)
        if cf.get("ok") and px:
            try:
                with open(eye_path, "wb") as f:
                    f.write(px)
                cf["eye_path"] = eye_path
            except Exception as e:
                cf["ok"] = False
                cf["error"] = "write eye: %s" % str(e)[:120]
        out["senses"]["vision"] = cf
    else:
        out["senses"]["vision"] = {"ok": False, "skipped": True}

    # 5. Hearing: dsnoop RMS + SoundSentry events (reuse verified ring parser)
    if with_mic and ring is not None:
        out["senses"]["hearing"] = ring.mic_snapshot(ms=mic_ms)
    else:
        out["senses"]["hearing"] = {"ok": False, "skipped": with_mic is False}

    out["senses_ok"] = {k: bool(v.get("ok")) for k, v in out["senses"].items()}
    return out


def selftest():
    checks = []

    def ck(name, cond, detail=""):
        checks.append({"name": name, "ok": bool(cond), "detail": detail})

    src = open(__file__, encoding="utf-8").read()
    bad = [t for t in PHYSICAL_WRITE_TOKENS if t in src]
    ck("zero_physical_write_tokens", not bad, str(bad))
    ck("no_credentials_in_source", ("MD_SSH_" + "PASS") not in src and ("pass" + "word=") not in src)

    d = [120, 250, 400, 900, 1500, 0, 2000, 5000] * 8
    st = [5] * 64
    fr = {"rows": 8, "cols": 8, "distance_mm": d, "status": st}
    mask = valid_tof_mask(fr)
    ck("tof_mask_status_and_range", mask[0] == 1 and mask[5] == 0 and mask[7] == 0)
    ck("tof_reject_bad_status", sum(valid_tof_mask(
        {"rows": 8, "cols": 8, "distance_mm": d, "status": [0] * 64})) == 0)
    ck("notification_names", NOTIFICATION_NAMES == {
        "robot.subscribe": "robot.state", "head_imu.stream": "head_imu.frame",
        "tof.stream": "tof.frame"})
    z = tof_zones(fr, mask)
    ck("tof_zones", z["near_left_mm"] == 120 and z["upper_mm"] == 120, str(z))
    art = tof_ascii(fr, mask)
    ck("tof_ascii", len(art) == 8 and art[0][0] == "#" and art[0][5] == ".")

    imu = [{"accel": [0.0, 0.0, 9.8], "gyro": [0.0, 0.0, 0.0],
            "t_ns": 1_000_000_000 + i * 16_666_667, "quat": [1, 0, 0, 0], "temp_c": 30.0}
           for i in range(30)]
    si = summarize_imu(imu)
    ck("imu_hz_and_accel", si["ok"] and abs(si["hz"] - 60.0) < 0.1
       and si["accel_mean_mps2"] == [0.0, 0.0, 9.8], str(si))
    stt = summarize_state([{"policy": "held", "safety": {"fallen": False}, "tilt_deg": 11.2}])
    ck("state_summary", stt["ok"] and stt["policy"] == "held" and stt["tilt_deg"] == 11.2)

    # UYVY known-value conversion contract (host-side renderer uses the same formula)
    uyvy = bytes([128, 235, 128, 128])  # U=128, Y0=235, V=128, Y1=128 -> white / dark gray
    r0, g0, b0 = uyvy_to_rgb_pixel(uyvy, 0)
    r1, g1, b1 = uyvy_to_rgb_pixel(uyvy, 1)
    ck("uyvy_luma_contract", r0 > 240 and g0 > 240 and b0 > 240 and r1 < 140,
       str((r0, g0, b0, r1, g1, b1)))
    ck("selftest_total", len(checks) >= 9)
    return {"ok": all(c["ok"] for c in checks), "passed": sum(c["ok"] for c in checks),
            "total": len(checks), "checks": checks}


def uyvy_to_rgb_pixel(pair4, which):
    """BT.601 UYVY: bytes U, Y0, V, Y1 (shared chroma for 2 pixels)."""
    u = pair4[0] - 128.0
    v = pair4[2] - 128.0
    y = pair4[1] if which == 0 else pair4[3]
    c = y - 16.0
    r = int(max(0, min(255, round(1.164 * c + 1.596 * v))))
    g = int(max(0, min(255, round(1.164 * c - 0.392 * u - 0.813 * v))))
    b = int(max(0, min(255, round(1.164 * c + 2.017 * u))))
    return r, g, b


def main():
    p = argparse.ArgumentParser(description="Read-only embodied sense probe")
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--out", default="/tmp/md_body_explore.json")
    p.add_argument("--eye", default="/tmp/md_body_eye.uyvy")
    p.add_argument("--tof-frames", type=int, default=8)
    p.add_argument("--imu-frames", type=int, default=30)
    p.add_argument("--state-frames", type=int, default=4)
    p.add_argument("--mic-ms", type=int, default=800)
    p.add_argument("--no-eye", action="store_true")
    p.add_argument("--no-mic", action="store_true")
    a = p.parse_args()
    if a.selftest:
        r = selftest()
        print(json.dumps(r, ensure_ascii=False))
        return 0 if r["ok"] else 1
    data = collect(a.tof_frames, a.imu_frames, a.state_frames, a.mic_ms,
                   a.eye, not a.no_eye, not a.no_mic)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    brief = {"ts": data["ts"], "mode": data["mode"], "senses_ok": data["senses_ok"],
             "out": a.out, "eye": a.eye if not a.no_eye else None}
    d = data["senses"]["depth"]
    if d.get("ok"):
        brief["depth"] = {"zones_mm": d["zones_mm"], "front_center_min_mm": d["front_center_min_mm"],
                          "ascii": d["ascii"]}
    h = data["senses"]["proprioception"]["health"]
    brief["volts"] = (h.get("battery") or {}).get("volts")
    print(json.dumps(brief, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
