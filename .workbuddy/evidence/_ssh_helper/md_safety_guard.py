#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unified safety guard for the HD-1910 board (single owner of `robot.relax`).

Replaces `md_low_battery_sit.py` so multiple daemons never contend for the
sit-then-relax sequence. Four independent OR triggers, all read from
`robot.health` (no firmware change, no config change):

  1. low_battery      : battery.volts <= 7.20 V for 3 s (recover > 7.40 V for 3 s)
  2. motor_overheat   : motors.max_c >= 70 C for 3 s (recover < 60 C for 3 s)
  3. control_watchdog : control_loop.last_tick_age_ms > 200 OR
                        bus.consecutive_errors >= 3 OR
                        imu.consecutive_stale_blocks >= 3, for 2 s
                        (recover all < half thresholds for 3 s)
  4. cpu_overheat     : cpu_temp_c >= 95 C for 3 s (recover < 85 C for 3 s)

Soft level (no torque cut, warning + sound + power-on gate + load shedding):
  - battery.volts <= 7.30 V (soft low-battery warning; calibrated 2026-12-25 from
    256 board frames whose static EMA spans 7.3871-7.4482 V — 7.50 V was above
    the entire observed resting range and latched EMA_VOLTS_SOFT on every frame,
    permanently blocking md_auto_bringup.py torque. 7.30 V leaves 0.10 V above
    the 7.20 V hard trigger; hard thresholds unchanged)
  - motors.max_c >= 65 C
  - cpu_temp_c >= 85 C OR cpu_throttle.level >= 3 -> `degrade=true`, consumed
    by `md_realtime_intent_consumer.py` to drop 15 Hz -> 5 Hz
  - `soft_warning=true` blocks `md_auto_bringup.py` from applying torque

First-hand basis:
  - `jlckfb/easyduck` `runtime/robotd/src/low_battery.rs` + `main.rs:1437,2300-2340`
    + `docs/zh-CN/low-battery.md`: one-shot latch, preempt controls, sit with
    feedback, torque off, never power off, unlock on stable recovery, never
    auto-enable. `SIT_TIMEOUT_S=6.0`, `SETTLE_S=0.5`.
  - `ft1910` `robotd/src/main.rs:4045-4055`: `motors.max_c` is deliberately
    unsmoothed to catch the one servo climbing toward the reg13=80 C hardware
    latch (SSOT:370); `duck-control/src/io.rs:91` average would hide it.
  - `ft1910/docs/design/robotd-design.md:362`: Radxa Zero 3 governor locks at
    95 C; `robot.health.cpu_throttle.level` reports thermal throttling.
  - `ft1910/duck-ipc-proto/src/lib.rs:2211-2255`: `robot.sound` with
    `SoundParams{tag}`; board answered `accepted:true` for `alarm`. Using the
    official IPC avoids fighting `robotd` for the PCM (`robotd/src/sound.rs:256`).
  - `md_safe_relax.py` / `md_sit_relax_mode.py`: crouch-capable S4c sha, knee
    gate >= 0.60 rad, `sit_toggle` feedback, `robot.relax`.

Charge-state detection is deliberately NOT implemented: this board has no
`/sys/class/power_supply`, no labelled charging ADC channel, and no charging
field in `robot.health`/`busStatus`. The guard never powers on torque anyway,
so voltage hysteresis gives the same safety property without guessing pins.

Thresholds other than the hardware latch are engineering inferences and need
a controlled thermal / bench-discharge run to confirm.

stdlib-only, runs on the board (Python 3.13). No board writes under --selftest
or --dry-run.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import md_safe_relax as sr  # noqa: E402

# Hard trigger thresholds
TRIGGER_V = 7.20
RECOVER_V = 7.40
WARN_V = 7.30
MOTOR_HOT_C = 70.0
MOTOR_COOL_C = 60.0
MOTOR_WARM_C = 65.0
CPU_HOT_C = 95.0
CPU_COOL_C = 85.0
CPU_DEGRADE_C = 85.0
CPU_DEGRADE_LEVEL = 3
WATCHDOG_AGE_MS = 200.0
WATCHDOG_ERRORS = 3
WATCHDOG_STALE = 3
DEBOUNCE_S = 3.0
WATCHDOG_DEBOUNCE_S = 2.0
SIT_TIMEOUT_S = 6.0
SETTLE_S = 0.5
EMPTY_V = 6.6
FULL_V = 8.2
PERIOD_S = 1.0
SOUND_COOLDOWN_S = 30.0
OUT = "/tmp/md_safety_guard.json"


def valid_num(x, positive: bool = True) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and (
        math.isfinite(float(x)) and (float(x) > 0.0 if positive else float(x) >= 0.0))


def battery_percent(volts: float | None) -> float | None:
    if not valid_num(volts):
        return None
    return max(0.0, min(1.0, (float(volts) - EMPTY_V) / (FULL_V - EMPTY_V))) * 100.0


class ThresholdGuard:
    """One-shot debounced latch with hysteresis; `below=True` for low-side trips."""

    def __init__(self, name: str, trigger: float, recover: float,
                 debounce: float = DEBOUNCE_S, below: bool = False,
                 settle: float = SETTLE_S, timeout: float = SIT_TIMEOUT_S):
        self.name, self.trigger, self.recover_at = name, trigger, recover
        self.debounce, self.below, self.settle, self.timeout = debounce, below, settle, timeout
        self.reset()

    def reset(self) -> None:
        self.active = False
        self.locked = False
        self.released = False
        self.reason = ""
        self.low_since: float | None = None
        self.high_since: float | None = None
        self.started: float | None = None
        self.seated_since: float | None = None
        self.triggered_at: float | None = None

    def _trips(self, value: float | None) -> bool:
        if not valid_num(value):
            return False
        v = float(value)
        return v <= self.trigger if self.below else v >= self.trigger

    def _clears(self, value: float | None) -> bool:
        if not valid_num(value):
            return False
        v = float(value)
        return v > self.recover_at if self.below else v < self.recover_at

    def observe(self, now: float, powered: bool, value: float | None) -> bool:
        """Return True on the single transition into active protection."""
        if not self.active and powered and self._trips(value):
            if self.low_since is None or now - self.low_since > self.debounce + 1.0:
                self.low_since = now
            if now - self.low_since >= self.debounce:
                self.active = True
                self.triggered_at = now
                self.reason = self.name + " debounced"
                self.low_since = None
                return True
        else:
            self.low_since = None
        return False

    def advance(self, now: float, available: bool, seated: bool) -> None:
        if not self.active or self.locked:
            return
        start = self.started if self.started is not None else now
        self.started = start
        if not available or now - start >= self.timeout:
            self.locked = True
            self.reason = "sit timed out" if available else "sit feedback or weight unavailable"
            return
        if seated:
            since = self.seated_since if self.seated_since is not None else now
            self.seated_since = since
            if now - since >= self.settle:
                self.locked = True
                self.reason = "sit settled"
        else:
            self.seated_since = None

    def mark_released(self) -> None:
        if self.locked:
            self.released = True

    def recover(self, now: float, value: float | None) -> bool:
        # Separate timer from `observe`'s low_since: sharing one timer makes the
        # two phases clear each other every cycle (error 134).
        if not (self.active and self.locked and self.released):
            self.high_since = None
            return False
        if not self._clears(value):
            self.high_since = None
            return False
        if self.high_since is None or now - self.high_since > 4.0:
            self.high_since = now
        if now - self.high_since >= 3.0:
            self.reset()
            return True
        return False

    def as_dict(self) -> dict:
        return {"active": self.active, "locked": self.locked, "released": self.released,
                "reason": self.reason, "triggered_at": self.triggered_at}


def default_guards() -> dict[str, ThresholdGuard]:
    return {
        "low_battery": ThresholdGuard("low battery", TRIGGER_V, RECOVER_V, below=True),
        "motor_overheat": ThresholdGuard("motor overheat", MOTOR_HOT_C, MOTOR_COOL_C),
        "control_watchdog": ThresholdGuard("control watchdog", 1.0, 0.5,
                                           debounce=WATCHDOG_DEBOUNCE_S),
        "cpu_overheat": ThresholdGuard("cpu overheat", CPU_HOT_C, CPU_COOL_C),
    }


def _get(d: dict, path: str):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def health_metrics(health: dict) -> tuple[dict, list[str]]:
    """Flatten `robot.health` into the four trigger scalars + soft-warning flags.

    Missing/invalid fields are reported as None and never treated as 0 or a trip.
    """
    volts = _get(health, "battery.volts")
    max_c = _get(health, "motors.max_c")
    cpu_c = _get(health, "cpu_temp_c")
    throttle = _get(health, "cpu_throttle.level")
    age_ms = _get(health, "control_loop.last_tick_age_ms")
    errors = _get(health, "bus.consecutive_errors")
    stale = _get(health, "imu.consecutive_stale_blocks")

    w_parts = []
    for name, v, thr, pos in (("age", age_ms, WATCHDOG_AGE_MS, True),
                              ("errors", errors, WATCHDOG_ERRORS, False),
                              ("stale", stale, WATCHDOG_STALE, False)):
        if valid_num(v, positive=pos):
            w_parts.append(float(v) / thr)
    watchdog = max(w_parts) if len(w_parts) == 3 else None
    invalid = [k for k, v, pos in (("battery.volts", volts, True), ("motors.max_c", max_c, True),
                                   ("cpu_temp_c", cpu_c, True), ("cpu_throttle.level", throttle, False),
                                   ("control_loop.last_tick_age_ms", age_ms, True),
                                   ("bus.consecutive_errors", errors, False),
                                   ("imu.consecutive_stale_blocks", stale, False))
               if not valid_num(v, positive=pos)]
    metrics = {
        "volts": float(volts) if valid_num(volts) else None,
        "max_c": float(max_c) if valid_num(max_c) else None,
        "cpu_c": float(cpu_c) if valid_num(cpu_c) else None,
        "throttle_level": float(throttle) if valid_num(throttle, positive=False) else None,
        "watchdog_ratio": watchdog,
        "percent": round(battery_percent(volts), 1) if valid_num(volts) else None,
        "hottest": _get(health, "motors.hottest"),
    }
    return metrics, invalid


def soft_warnings(m: dict) -> tuple[list[str], bool]:
    """Return (warning tags, degrade flag). Degrade is consumed by the 15 Hz ring."""
    warns = []
    degrade = False
    if m.get("volts") is not None and m["volts"] <= WARN_V:
        warns.append("low_battery_warn")
    if m.get("max_c") is not None and m["max_c"] >= MOTOR_WARM_C:
        warns.append("motor_warm")
    if (m.get("cpu_c") is not None and m["cpu_c"] >= CPU_DEGRADE_C) or (
            m.get("throttle_level") is not None and m["throttle_level"] >= CPU_DEGRADE_LEVEL):
        warns.append("cpu_hot")
        degrade = True
    if m.get("watchdog_ratio") is not None and 0.5 <= m["watchdog_ratio"] < 1.0:
        warns.append("watchdog_marginal")
    return warns, degrade


def read_health() -> dict:
    return sr.rpc("robot.health").get("result") or {}


def notify(tag: str, last_sound: dict, now: float, force: bool = False) -> bool:
    """Best-effort warning through the official `robot.sound` IPC (never aplay).

    `alarm` / `chirp` are state edges and bypass the cooldown that throttles the
    repeated soft `peck`, otherwise a recent peck would swallow a hard alarm.
    """
    if not force and now - last_sound.get("t", -1e9) < SOUND_COOLDOWN_S:
        return False
    try:
        ack = sr.rpc("robot.sound", {"tag": tag}, to=2)
        ok = bool((ack.get("result") or {}).get("accepted"))
    except Exception:
        ok = False
    if ok:
        last_sound["t"] = now
        last_sound["tag"] = tag
    return ok


def ensure_armed() -> dict:
    s = sr.snap()
    if s.get("sitstand_sha") in sr.CROUCH_CAPABLE_SHA:
        return {"armed": True, "already": True, "sha": s.get("sitstand_sha")}
    mode = os.path.join(os.path.dirname(os.path.abspath(__file__)), "md_sit_relax_mode.py")
    r = subprocess.run([sys.executable, mode, "--arm"], capture_output=True, text=True, timeout=20)
    s2 = sr.snap()
    return {"armed": s2.get("sitstand_sha") in sr.CROUCH_CAPABLE_SHA, "already": False,
            "rc": r.returncode, "sha": s2.get("sitstand_sha"),
            "out": (r.stdout + r.stderr)[-400:]}


def do_sit_down(guards: dict[str, ThresholdGuard], deadline: float, rec: dict) -> None:
    """Sit with feedback, then cut torque; 6 s deadline cuts torque even if not seated."""
    try:
        rec["arm"] = ensure_armed()
    except Exception as exc:
        rec["arm"] = {"armed": False, "error": str(exc)}
    if not rec["arm"].get("armed"):
        rec["verdict"] = "SAFETY_FALLBACK_TORQUE_OFF_NO_WEIGHT"
        rec["steps"].append({"op": "robot.relax", "ack": sr.rpc("robot.relax")})
        for g in guards.values():
            g.mark_released()
        return

    rec["steps"].append({"op": "robot.enable", "ack": sr.rpc("robot.enable", {"on": True, "toggle": False})})
    time.sleep(sr.SETTLE_S)
    rec["steps"].append({"op": "robot.do sit_toggle", "ack": sr.rpc("robot.do", {"skill": "sit_toggle"})})
    while time.time() < deadline:
        time.sleep(0.2)
        s = sr.snap()
        seated = bool(s.get("sitting") and s.get("crouched"))
        for g in guards.values():
            g.advance(time.time(), available=True, seated=seated)
        if all(g.locked for g in guards.values() if g.active):
            rec["at_seat"] = s
            break
    active = [g for g in guards.values() if g.active]
    if not all(g.locked for g in active):
        for g in active:
            g.advance(time.time(), available=True, seated=False)
        rec["verdict"] = "SAFETY_SIT_TIMEOUT"
    else:
        rec["verdict"] = "SAFETY_" + ";".join(g.reason.upper().replace(" ", "_") for g in active)
    rec["steps"].append({"op": "robot.relax", "ack": sr.rpc("robot.relax")})
    time.sleep(sr.SETTLE_S)
    rec["post"] = sr.snap()
    for g in guards.values():
        g.mark_released()


def cycle(g: dict[str, ThresholdGuard], out: str | None = OUT, dry_run: bool = False,
          now: float | None = None, read=None, act=None, sound=None,
          last_sound: dict | None = None) -> dict:
    """One guard period. `read`/`act`/`sound`/`now` are injectable for offline selftest."""
    now = time.time() if now is None else now
    last_sound = {} if last_sound is None else last_sound
    rec = {"ts": now, "verdict": "IDLE", "steps": [], "sounds": [],
           "thresholds": {"trigger_v": TRIGGER_V, "recover_v": RECOVER_V, "warn_v": WARN_V,
                          "motor_hot_c": MOTOR_HOT_C, "motor_cool_c": MOTOR_COOL_C,
                          "motor_warm_c": MOTOR_WARM_C, "cpu_hot_c": CPU_HOT_C,
                          "cpu_cool_c": CPU_COOL_C, "cpu_degrade_c": CPU_DEGRADE_C,
                          "cpu_degrade_level": CPU_DEGRADE_LEVEL,
                          "watchdog_age_ms": WATCHDOG_AGE_MS,
                          "watchdog_errors": WATCHDOG_ERRORS,
                          "watchdog_stale": WATCHDOG_STALE,
                          "debounce_s": DEBOUNCE_S, "watchdog_debounce_s": WATCHDOG_DEBOUNCE_S},
           "guards": {k: v.as_dict() for k, v in g.items()},
           "soft_warning": False, "warnings": [], "degrade": False}
    try:
        health, s = read() if read is not None else (read_health(), sr.snap())
        m, invalid = health_metrics(health)
        rec["health"] = {"volts": m["volts"], "max_c": m["max_c"], "cpu_c": m["cpu_c"],
                         "throttle_level": m["throttle_level"],
                         "watchdog_ratio": m["watchdog_ratio"], "hottest": m["hottest"],
                         "invalid_fields": invalid, "healthy": health.get("healthy")}
        rec["percent"] = m["percent"]
        rec["snap"] = s
        warns, degrade = soft_warnings(m)
        rec["warnings"] = warns
        rec["degrade"] = degrade
        rec["soft_warning"] = bool(warns)
        powered = s.get("torque") is True
        values = {"low_battery": m["volts"], "motor_overheat": m["max_c"],
                  "control_watchdog": m["watchdog_ratio"], "cpu_overheat": m["cpu_c"]}
        if dry_run:
            rec["verdict"] = "DRY_RUN"
            rec["would_trigger"] = sorted(k for k, gd in g.items()
                                          if powered and values[k] is not None
                                          and gd._trips(values[k]))
        else:
            fired = [k for k, gd in g.items() if gd.observe(now, powered, values[k])]
            if fired:
                rec["triggered_at"] = now
                rec["triggered_by"] = fired
                rec["steps"].append({"op": "SAFETY_PREEMPT", "sources": fired,
                                     "metrics": {k: values[k] for k in fired},
                                     "powered": powered})
                if (sound or notify)("alarm", last_sound, now, force=True):
                    rec["sounds"].append("alarm")
                (act or do_sit_down)(g, now + SIT_TIMEOUT_S, rec)
            else:
                rec["verdict"] = "SAFETY_LOCKED" if any(x.locked for x in g.values()) else "IDLE"
            recovered = [k for k, gd in g.items() if gd.recover(now, values[k])]
            if recovered:
                rec["recovered"] = recovered
                rec["verdict"] = "SAFETY_RECOVERED_TORQUE_STAYS_OFF"
                if (sound or notify)("chirp", last_sound, now, force=True):
                    rec["sounds"].append("chirp")
            elif rec["soft_warning"] and "alarm" not in rec["sounds"]:
                if (sound or notify)("peck", last_sound, now):
                    rec["sounds"].append("peck")
        rec["guards"] = {k: v.as_dict() for k, v in g.items()}
    except Exception as exc:
        rec["verdict"] = "GUARD_ERROR"
        rec["error"] = str(exc)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
    return rec


def selftest() -> int:
    checks = []
    src = open(__file__, encoding="utf-8").read()
    # 1-4: trigger sources, first-hand health fields
    base = {"battery": {"volts": 7.90}, "motors": {"max_c": 20.0, "hottest": "head_yaw"},
            "cpu_temp_c": 60.0, "cpu_throttle": {"level": 0},
            "control_loop": {"last_tick_age_ms": 7}, "bus": {"consecutive_errors": 0},
            "imu": {"consecutive_stale_blocks": 0}, "healthy": True}
    m, inv = health_metrics(base)
    checks.append(("all_sources_healthy", not inv and m["volts"] == 7.90
                   and m["max_c"] == 20.0 and m["watchdog_ratio"] == 0.035))
    checks.append(("voltage_source_is_health", '"robot.health"' in src
                   and "nominal_voltage" not in read_health.__code__.co_names
                   and "nominal_voltage" not in health_metrics.__code__.co_names))
    fn_consts = [str(f.__code__.co_consts) for f in
                 (health_metrics, soft_warnings, read_health, notify, ensure_armed, do_sit_down, cycle, main)
                 if hasattr(f, "__code__")]
    n_consts = " ".join(str(x) for x in notify.__code__.co_consts[1:])
    checks.append(("sound_uses_official_ipc", "robot.sound" in n_consts
                   and "aplay" not in n_consts))
    checks.append(("no_charge_pin_guess", all("/sys/class/power_supply" not in c
                                              and "in_voltage" not in c for c in fn_consts)))
    # invalid readings never trip
    bad = dict(base, battery={"volts": float("nan")}, motors={"max_c": 0},
               cpu_temp_c=None, control_loop={"last_tick_age_ms": True})
    mb, invb = health_metrics(bad)
    checks.append(("invalid_readings_never_trip",
                   all(mb[k] is None for k in ("volts", "max_c", "cpu_c", "watchdog_ratio"))
                   and len(invb) == 4))
    # soft warnings & degrade
    w0, d0 = soft_warnings(m)
    w1, d1 = soft_warnings(health_metrics(dict(base, battery={"volts": WARN_V}))[0])
    w2, d2 = soft_warnings(health_metrics(dict(base, cpu_temp_c=85.0, cpu_throttle={"level": 3}))[0])
    w3, d3 = soft_warnings(health_metrics(dict(base, motors={"max_c": 65.0}))[0])
    checks.append(("soft_levels", not w0 and not d0 and w1 == ["low_battery_warn"]
                   and w2 == ["cpu_hot"] and d2 and w3 == ["motor_warm"] and not d3))
    # Negative control: the calibrated resting band must not latch a soft warning.
    w_rest, _ = soft_warnings(health_metrics(dict(base, battery={"volts": 7.3871}))[0])
    checks.append(("warn_v_calibrated_to_resting_band",
                   WARN_V == 7.30 and TRIGGER_V == 7.20 and RECOVER_V == 7.40
                   and WARN_V > TRIGGER_V and not w_rest))
    # each hard trigger after debounce
    for name, mutate, key in (
        ("low_battery_trip", lambda d: d.update(battery={"volts": 7.20}), "low_battery"),
        ("motor_overheat_trip", lambda d: d.update(motors={"max_c": 70.0}), "motor_overheat"),
        ("cpu_overheat_trip", lambda d: d.update(cpu_temp_c=95.0), "cpu_overheat"),
        ("watchdog_age_trip", lambda d: d.update(control_loop={"last_tick_age_ms": 201}), "control_watchdog"),
        ("watchdog_errors_trip", lambda d: d.update(bus={"consecutive_errors": 3}), "control_watchdog"),
        ("watchdog_stale_trip", lambda d: d.update(imu={"consecutive_stale_blocks": 3}), "control_watchdog"),
    ):
        h = dict(base)
        mutate(h)
        mm, _ = health_metrics(h)
        g = default_guards()
        vals = {"low_battery": mm["volts"], "motor_overheat": mm["max_c"],
                "control_watchdog": mm["watchdog_ratio"], "cpu_overheat": mm["cpu_c"]}
        times = (0.0, 1.0, 2.0, 3.0, 4.0) if g[key].debounce >= 3.0 else (0.0, 1.0, 2.0, 3.0)
        fires = [g[key].observe(t, True, vals[key]) for t in times]
        checks.append((name, fires == [False] * (len(times) - 2) + [True, False]
                       and g[key].active and sum(bool(x) for x in fires) == 1))
    # one-shot latch, 0.5 s settle, 6 s timeout, hysteresis
    g = ThresholdGuard("low battery", TRIGGER_V, RECOVER_V, below=True)
    checks.append(("invalid_voltage_no_trigger", not g.observe(0.0, True, None)
                   and not g.observe(3.0, True, 0.0) and not g.observe(6.0, True, float("nan"))
                   and not g.observe(9.0, False, 7.0) and not g.active))
    checks.append(("transient_sag_ignored", not g.observe(10.0, True, 7.10)
                   and g.low_since == 10.0 and not g.active
                   and not g.observe(11.0, True, 7.80) and g.low_since is None))
    fired = [g.observe(t, True, 7.20 if i < 4 else 6.90)
             for i, t in enumerate((12.0, 13.0, 14.0, 15.0, 16.0, 17.0))]
    checks.append(("debounced_one_shot", fired == [False, False, False, True, False, False]))
    g.advance(16.0, True, False)
    g.advance(18.0, True, True)
    checks.append(("transient_seat_not_enough", not g.locked))
    g.advance(18.3, True, False)
    checks.append(("seat_must_be_continuous", not g.locked))
    g.advance(18.5, True, True)
    g.advance(19.0, True, True)
    checks.append(("settle_then_lock", g.locked and g.reason == "sit settled"))
    checks.append(("unlock_requires_release_and_recovery",
                   not g.recover(20.0, 7.5) and (g.mark_released() or True)
                   and not g.recover(20.0, 7.4) and not g.recover(22.0, 7.5)
                   and not g.recover(24.0, 7.5) and g.recover(25.0, 7.5)))
    t = ThresholdGuard("low battery", TRIGGER_V, RECOVER_V, debounce=0.0, below=True)
    t.observe(0.0, True, 7.0)
    t.advance(0.0, True, False)
    t.advance(6.0, True, False)
    checks.append(("six_second_timeout_cuts_torque", t.locked and t.reason == "sit timed out"))
    u = ThresholdGuard("low battery", TRIGGER_V, RECOVER_V, debounce=0.0, below=True)
    u.observe(0.0, True, 7.0)
    u.advance(0.0, False, False)
    checks.append(("unavailable_cuts_torque", u.locked and "unavailable" in u.reason))
    checks.append(("percent_map", abs(battery_percent(7.20) - 37.5) < 1e-9
                   and battery_percent(6.6) == 0.0 and battery_percent(8.2) == 100.0
                   and battery_percent(None) is None))
    # OR: simultaneous triggers produce ONE preempt
    gg = default_guards()
    gg["control_watchdog"].debounce = 3.0  # align all three hot sources for a single OR step
    acts = []
    sounds = []

    def fake_act(gd, deadline, rec):
        acts.append(rec["ts"])
        for x in gd.values():
            x.locked = True
            x.reason = "sit settled"
            x.mark_released()

    def fake_sound(tag, last, now, force=False):
        if not force and now - last.get("t", -1e9) < SOUND_COOLDOWN_S:
            return False
        sounds.append(tag)
        last["t"] = now
        last["tag"] = tag
        return True

    hot = dict(base, battery={"volts": 7.10}, motors={"max_c": 72.0}, cpu_temp_c=96.0)
    mhot, _ = health_metrics(hot)
    vals = {"low_battery": mhot["volts"], "motor_overheat": mhot["max_c"],
            "control_watchdog": mhot["watchdog_ratio"], "cpu_overheat": mhot["cpu_c"]}
    ls = {}
    recs = [cycle(gg, out=None, now=100.0 + i,
                  read=lambda: (hot, {"torque": True}),
                  act=fake_act, sound=fake_sound, last_sound=ls) for i in range(5)]
    fired = [r.get("triggered_by") for r in recs if r.get("triggered_by")]
    checks.append(("or_triggers_once_with_alarm", acts == [103.0]
                   and sounds.count("alarm") == 1 and len(fired) == 1
                   and set(fired[0]) == {"low_battery", "motor_overheat", "cpu_overheat"}))
    checks.append(("alarm_not_swallowed_by_soft_peck", sounds[0] == "peck"
                   and sounds[1] == "alarm"))
    for i in range(4):
        cycle(gg, out=None, now=110.0 + i,
              read=lambda: (base, {"torque": False}),
              act=fake_act, sound=fake_sound, last_sound=ls)
    checks.append(("cycle_recovery_unlocks", not any(x.active for x in gg.values())
                   and acts == [103.0] and "chirp" in sounds))
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(x[1] for x in checks), len(checks),
                                 "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    return 0 if all(x[1] for x in checks) else 1


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="read health + state only")
    ap.add_argument("--once", action="store_true", help="one guard cycle")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    g = default_guards()
    last_sound: dict = {}
    while True:
        rec = cycle(g, out=a.out, dry_run=a.dry_run, last_sound=last_sound)
        print(json.dumps({k: rec.get(k) for k in
                          ("verdict", "warnings", "degrade", "soft_warning", "triggered_by",
                           "health", "percent", "sounds", "error") if k in rec},
                         ensure_ascii=False), flush=True)
        if a.dry_run or a.once:
            return 0 if rec["verdict"] != "GUARD_ERROR" else 2
        time.sleep(PERIOD_S)


if __name__ == "__main__":
    sys.exit(main())
