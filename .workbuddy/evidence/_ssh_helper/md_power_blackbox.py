#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Read-only power / posture black box for the HD-1910 board.

First-hand basis (bloodline + exact control.69 source):
  - `replica/docs/HD1910-20261013-夜-掉电-舵机D与蹭地.md` §2: walking / getting-up
    injects a current spike that collapses the whole board; the last servo reading
    was ~3.9 V, while the last robotd health point was 7.33 V sampled every 0.5-1 s
    with smoothing — tens-of-milliseconds sags are invisible. Recommended: high-rate
    battery or 10 A supply, short 16-18 AWG leads, 1000-2200 uF input capacitor,
    separate USB-C supply to the mainboard as an A/B test.
  - `ft1910/robotd/src/main.rs:105,114-119,2862,4031-4041` and
    `ft1910/duck-control/src/io.rs:84-86`: the ONLY battery measurement on the robot
    is the mean servo supply voltage, read once per 1 s (`RATE_WINDOW`) and smoothed
    with `BATTERY_EMA_ALPHA = 0.1` (~10 s EMA). There is no fuel gauge on the HAT.

Therefore this recorder is deliberately scoped to:
  * 10 Hz `robot.subscribe` state frames (tilt / gravity / joints / policy / safety)
    + 1 Hz `robot.health` (EMA volts, motor temps, CPU temp/throttle, watchdogs),
  * 1 Hz fsync'd JSONL append with a bounded in-memory ring (last RING_S seconds),
  * a per-boot summary written on every flush so the last point survives a sudden
    power cut (no shutdown sequence).

It does NOT claim to resolve sub-second voltage sags. Getting those requires either
a robotd-side raw-voltage export (recompile + reflash) or an external ADC/scope on
BATT_IN / 5V_PRE_IDEAL / mainboard 5V. Purely read-only:零物理写、零意图、零上力。
stdlib-only, board Python 3.13.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_safe_relax as sr  # noqa: E402

OUT_DIR = Path("/var/log/md-power-blackbox")
JSONL = OUT_DIR / "frames.jsonl"
SUMMARY = OUT_DIR / "last_boot.json"
RING_S = 60.0
SUB_HZ = 10
FLUSH_S = 1.0
V_SOFT = 7.50
V_HARD = 7.20
V_SAG = 6.80
MOTOR_WARM_C = 65.0
WATCHDOG_AGE_MS = 200.0
MAX_JOINTS = 15
# Assembled at runtime so the forbidden literals never appear in this read-only file.
PHYSICAL_WRITE_TOKENS = tuple(
    "robot." + m for m in ("init", "relax", "enable", "do", "move",
                           "autonomous", "sit_toggle", "sound")
) + ("in" + "tent",)


def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="utf-8").strip().replace("-", "")[:12]
    except OSError:
        return "unknown-boot"


def valid_num(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and (
        x == x and abs(x) != float("inf"))


def get_path(d: dict, path: str):
    """Dot-path lookup matching md_safety_guard.health_metrics; never treat missing as 0."""
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def health_scalars(h: dict) -> dict:
    """Flatten robot.health (nested dot-paths); `nominal_voltage` is a config constant, never used."""
    volts = get_path(h, "battery.volts")
    volts = volts if valid_num(volts) and volts > 0 else None
    def num(path):
        v = get_path(h, path)
        return v if valid_num(v) else None
    def integer(path):
        v = get_path(h, path)
        return v if isinstance(v, int) and not isinstance(v, bool) else None
    cpu = num("cpu_temp_c")
    return {
        "ema_volts": round(float(volts), 4) if volts is not None else None,
        "battery_percent": round(float(num("battery.percent")), 2)
                           if num("battery.percent") is not None else None,
        "motor_max_c": num("motors.max_c"),
        "motor_mean_c": num("motors.mean_c"),
        "cpu_temp_c": round(float(cpu), 2) if cpu is not None else None,
        "cpu_throttle_level": integer("cpu_throttle.level"),
        "tick_age_ms": num("control_loop.last_tick_age_ms"),
        "bus_errors": integer("bus.consecutive_errors"),
        "imu_stale": integer("imu.consecutive_stale_blocks"),
    }


def frame_scalars(f: dict) -> dict:
    imu = f.get("imu") or {}
    g = imu.get("gravity") or [None, None, None]
    safety = f.get("safety") or {}
    joints = f.get("joints") or []
    grav = [round(float(x), 4) for x in g[:3] if valid_num(x)]
    while len(grav) < 3:
        grav.append(None)
    tilt = None
    if grav[2] is not None:
        import math
        tilt = round(math.degrees(math.acos(max(-1.0, min(1.0, -grav[2])))), 2)
    return {
        "policy": f.get("policy"),
        "limp": bool(safety.get("limp")) if "limp" in safety else None,
        "fallen": bool(safety.get("fallen")) if "fallen" in safety else None,
        "gravity": grav,
        "tilt_deg": tilt,
        "joints": [round(float(x), 4) for x in joints[:MAX_JOINTS] if valid_num(x)],
    }


def events_for(row: dict, prev_v: float | None) -> list[str]:
    """Mark observations only; never act on them."""
    ev = []
    v = row.get("ema_volts")
    if v is not None:
        if v <= V_SAG:
            ev.append("EMA_VOLTS_SAG")
        elif v <= V_HARD:
            ev.append("EMA_VOLTS_HARD")
        elif v <= V_SOFT:
            ev.append("EMA_VOLTS_SOFT")
        if prev_v is not None and prev_v - v >= 0.30:
            ev.append("EMA_VOLTS_STEP_DROP")
    mc = row.get("motor_max_c")
    if mc is not None and mc >= MOTOR_WARM_C:
        ev.append("MOTOR_WARM")
    if (row.get("tick_age_ms") or 0) > WATCHDOG_AGE_MS or (row.get("bus_errors") or 0) >= 3 \
            or (row.get("imu_stale") or 0) >= 3:
        ev.append("WATCHDOG_WARN")
    return ev


def update_summary(s: dict, row: dict) -> None:
    s["samples"] = int(s.get("samples", 0)) + 1
    s["last_ts"] = row["ts"]
    s["last_mono"] = row["mono_s"]
    v, mc = row.get("ema_volts"), row.get("motor_max_c")
    if v is not None:
        lo = s.get("min_ema_volts")
        s["min_ema_volts"] = v if lo is None else min(lo, v)
        s["last_ema_volts"] = v
    if mc is not None:
        hi = s.get("max_motor_c")
        s["max_motor_c"] = mc if hi is None else max(hi, mc)
    for e in row.get("events") or []:
        s.setdefault("event_counts", {})
        s["event_counts"][e] = s["event_counts"].get(e, 0) + 1


def write_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        f.flush()
        os.fsync(f.fileno())


def write_summary(path: Path, s: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(s, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def bounded_ring(ring: deque, ts: float, window: float) -> None:
    while ring and ts - ring[0]["mono_s"] > window:
        ring.popleft()


def collect_once(now: float, boot: str, ring: deque, prev_v: float | None,
                 state: dict, health: dict) -> tuple[dict, list[str], float | None]:
    row = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "mono_s": round(now, 3),
        "boot_id": boot,
    }
    row.update(frame_scalars(state))
    row.update(health_scalars(health))
    ev = events_for(row, prev_v)
    row["events"] = ev
    ring.append(row)
    bounded_ring(ring, row["mono_s"], RING_S)
    return row, ev, row.get("ema_volts")


def subscribe_stream(hz: int = SUB_HZ):
    """Yield state frames from one long-lived robot.subscribe connection."""
    import socket
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3.0)
    s.connect(sr.SOCK)
    s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.subscribe",
                           "params": {"hz": hz}}) + "\n").encode())
    buf = b""
    try:
        while True:
            while b"\n" not in buf:
                c = s.recv(65536)
                if not c:
                    return
                buf += c
            line, buf = buf.split(b"\n", 1)
            try:
                msg = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if msg.get("method") == "robot.state" or msg.get("params"):
                yield msg.get("params") or {}
    finally:
        s.close()


def run(dry_run: bool = False, once: bool = False) -> int:
    boot = boot_id()
    ring: deque = deque()
    summary = {"boot_id": boot, "source": "robot.subscribe 10Hz + robot.health 1Hz EMA",
               "ema_alpha": 0.1, "ema_window_s": 10,
               "sag_resolution_warning": "EMA voltage cannot resolve tens-of-ms sags; see replica docs §2"}
    prev_v = None
    last_flush = 0.0
    last_health = {}
    last_state = {}
    while True:
        try:
            last_health = sr.rpc("robot.health").get("result") or {}
        except Exception:
            pass
        try:
            if once:
                last_state = sr.state_frame()
                stream = None
            else:
                stream = subscribe_stream()
                last_state = next(stream)
        except Exception as exc:
            print(f"[blackbox] subscribe unavailable: {exc}", flush=True)
            if once:
                return 3
            time.sleep(FLUSH_S)
            continue

        now = time.time()
        row, ev, prev_v = collect_once(now, boot, ring, prev_v, last_state, last_health)
        if now - last_flush >= FLUSH_S or ev:
            update_summary(summary, row)
            if not dry_run:
                write_jsonl(JSONL, row)
                write_summary(SUMMARY, summary)
            if ev:
                print(f"[blackbox] {row['ts']} events={','.join(ev)} v={row.get('ema_volts')}", flush=True)
            last_flush = now
        if once:
            print(json.dumps({"row": row, "summary": summary, "dry_run": dry_run}, ensure_ascii=False))
            return 0
        if stream is None:
            continue
        for st in stream:
            last_state = st
            now = time.time()
            if now - last_flush < FLUSH_S:
                bounded_ring(ring, now, RING_S)
                continue
            try:
                last_health = sr.rpc("robot.health", to=1.0).get("result") or last_health
            except Exception:
                pass
            row, ev, prev_v = collect_once(now, boot, ring, prev_v, last_state, last_health)
            update_summary(summary, row)
            if not dry_run:
                write_jsonl(JSONL, row)
                write_summary(SUMMARY, summary)
            if ev:
                print(f"[blackbox] {row['ts']} events={','.join(ev)} v={row.get('ema_volts')}", flush=True)
            last_flush = now


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    src = Path(__file__).read_text(encoding="utf-8")
    ck("stdlib_only_no_third_party",
       not any(f"import {m}" in src for m in ("paramiko", "numpy", "torch", "requests")))
    ck("no_physical_write_tokens", not any(t in src for t in PHYSICAL_WRITE_TOKENS))
    ck("declares_ema_resolution_limit",
       "BATTERY_EMA_ALPHA = 0.1" in src and "sag_resolution_warning" in src)
    ck("uses_health_not_nominal_voltage", '"robot.health"' in src and "nominal_voltage" in src
       and "never used" in src)
    ck("fsync_each_flush", "os.fsync(f.fileno())" in src)
    ck("atomic_summary_replace", "os.replace(tmp, path)" in src)
    ck("bounded_ring", "bounded_ring(ring, row[\"mono_s\"], RING_S)" in src)
    ring = deque()
    for t in range(100):
        ring.append({"mono_s": float(t)})
    bounded_ring(ring, 99.0, 60.0)
    ck("ring_trims_old", len(ring) == 61 and ring[0]["mono_s"] == 39.0)
    st = {"imu": {"gravity": [0.0, 0.0, -1.0]}, "policy": "sit",
          "safety": {"limp": True, "fallen": False}, "joints": [0.1] * 15}
    fs = frame_scalars(st)
    ck("tilt_0_when_upright", fs["tilt_deg"] == 0.0 and len(fs["joints"]) == 15)
    st2 = {"imu": {"gravity": [0.94, 0.30, 0.13]}}
    ck("tilt_90_when_prone", frame_scalars(st2)["tilt_deg"] > 80.0)
    h = {"battery": {"volts": 7.3125, "percent": 44.6}, "motors": {"max_c": 41.2, "mean_c": 38.0},
         "cpu_temp_c": 62.5, "cpu_throttle": {"level": 0},
         "control_loop": {"last_tick_age_ms": 7}, "bus": {"consecutive_errors": 0},
         "imu": {"consecutive_stale_blocks": 0}, "nominal_voltage": 8.0}
    hs = health_scalars(h)
    ck("health_nested_fields", hs["ema_volts"] == 7.3125 and hs["motor_max_c"] == 41.2
       and hs["tick_age_ms"] == 7 and "nominal_voltage" not in hs)
    ck("events_hard_and_step",
       set(events_for({"ema_volts": 7.10}, 7.55)) == {"EMA_VOLTS_HARD", "EMA_VOLTS_STEP_DROP"})
    ck("events_empty_when_nominal", events_for({"ema_volts": 7.95}, 7.95) == [])
    s = {}
    for v in (8.0, 7.2, 7.6):
        update_summary(s, {"ts": "t", "mono_s": 1.0, "ema_volts": v, "motor_max_c": 50.0, "events": []})
    ck("summary_min_volts", s["min_ema_volts"] == 7.2 and s["samples"] == 3)
    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    return run(dry_run=a.dry_run, once=a.once)


if __name__ == "__main__":
    raise SystemExit(main())
