#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Low-battery sit-then-relax guard for the HD-1910 board.

Why: `[safety] battery_empty_shutdown = false` on this board, so a draining pack
ends in a sudden brownout while standing. Official control.69 has a 6.6 V
`battery_empty_shutdown` -> `begin_shutdown_sit`, but (a) it is disabled here,
(b) `can_sit` refuses when `enabled=false` (HOME hold) and cuts torque from a
standing pose (error 129, tilt 85.39 deg), and (c) 6.6 V leaves no headroom for
the ~3.5 s sit-down current draw.

Reference (first-hand): `jlckfb/easyduck` `runtime/robotd/src/low_battery.rs`
+ `main.rs:1437,2300-2340,2407` + `docs/zh-CN/low-battery.md`: one-shot latch,
preempt controls, sit with feedback, torque off, never auto-power-off, unlock
only after stable voltage recovery, never auto-enable.

Board facts (first-hand):
  - real bus voltage = `robot.health` -> `result.battery.volts` (10 s EMA,
    refreshed ~1 s, mean of servo bus voltages); `busStatus.nominal_voltage`
    is a *config constant* (8.0 V) and MUST NOT be used for battery detection.
  - `BATTERY_EMPTY_V = 6.6`, `BATTERY_FULL_V = 8.2` (model.rs:276-282).
  - crouch-capable 65D/HD-1910 sitstand sha and crouch knee gate come from
    `md_safe_relax.py` (S4c `43e1d3ea...`, knees >= 0.60 rad).

Thresholds are engineering inferences from this board's measured rail
(fanhao: PSU 8.0 V, idle 7.7 V, under load 6.98-7.0 V; old low-battery
warning 7.00/7.16 V) and must be confirmed by a controlled bench discharge.

stdlib-only, runs on the board (Python 3.13). No board writes under --selftest
or --dry-run.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import md_safe_relax as sr  # noqa: E402

TRIGGER_V = 7.20       # ~37.5% by linear 6.6..8.2 V map; 0.60 V headroom for sit
RECOVER_V = 7.40       # 0.20 V hysteresis above trigger
DEBOUNCE_S = 3.0       # ignore load-sag transients
SIT_TIMEOUT_S = 6.0    # easyduck low_battery.rs:29
SETTLE_S = 0.5         # easyduck low_battery.rs:36, seated must hold
EMPTY_V = 6.6
FULL_V = 8.2
PERIOD_S = 1.0
OUT = "/tmp/md_low_battery_sit.json"


def battery_percent(volts: float) -> float:
    return max(0.0, min(1.0, (volts - EMPTY_V) / (FULL_V - EMPTY_V))) * 100.0


class LowBatteryGuard:
    """Port of easyduck `LowBattery` with a 3 s low-voltage debounce."""

    def __init__(self, trigger: float = TRIGGER_V, recover_v: float = RECOVER_V,
                 debounce: float = DEBOUNCE_S, settle: float = SETTLE_S,
                 timeout: float = SIT_TIMEOUT_S):
        self.trigger, self.recover_v = trigger, recover_v
        self.debounce, self.settle, self.timeout = debounce, settle, timeout
        self.active = False
        self.locked = False
        self.released = False
        self.reason = ""
        self.low_since: float | None = None
        self.high_since: float | None = None
        self.started: float | None = None
        self.seated_since: float | None = None

    def observe(self, now: float, powered: bool, volts: float | None) -> bool:
        """Return True on the single transition into active low-battery protection."""
        valid = volts is not None and volts > 0.0 and volts == volts and volts != float("inf")
        if not self.active and powered and valid and volts <= self.trigger:
            if self.low_since is None or now - self.low_since > self.debounce + 1.0:
                self.low_since = now
            if now - self.low_since >= self.debounce:
                self.active = True
                self.reason = "low battery debounced"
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

    def recover(self, now: float, volts: float | None) -> bool:
        """Unlock only after a stable, valid reading above trigger+hysteresis."""
        valid = volts is not None and volts > 0.0 and volts == volts and volts != float("inf")
        if not (self.active and self.locked and self.released and valid and volts > self.recover_v):
            self.high_since = None
            return False
        if self.high_since is None or now - self.high_since > 4.0:
            self.high_since = now
        if now - self.high_since >= 3.0:
            self.__init__(self.trigger, self.recover_v, self.debounce, self.settle, self.timeout)
            return True
        return False

    def as_dict(self) -> dict:
        return {"active": self.active, "locked": self.locked, "released": self.released,
                "reason": self.reason}


def health_volts() -> tuple[float | None, dict]:
    d = sr.rpc("robot.health").get("result") or {}
    b = d.get("battery") or {}
    v = b.get("volts")
    try:
        v = float(v) if v is not None and float(v) > 0 else None
    except (TypeError, ValueError):
        v = None
    return v, {"volts": v, "percent": b.get("percent"), "healthy": d.get("healthy")}


def ensure_armed() -> dict:
    """Make sure the loaded sitstand weight is the verified crouch-capable one."""
    s = sr.snap()
    if s.get("sitstand_sha") in sr.CROUCH_CAPABLE_SHA:
        return {"armed": True, "already": True, "sha": s.get("sitstand_sha")}
    mode = os.path.join(os.path.dirname(os.path.abspath(__file__)), "md_sit_relax_mode.py")
    r = subprocess.run([sys.executable, mode, "--arm"], capture_output=True, text=True, timeout=20)
    s2 = sr.snap()
    return {"armed": s2.get("sitstand_sha") in sr.CROUCH_CAPABLE_SHA, "already": False,
            "rc": r.returncode, "sha": s2.get("sitstand_sha"),
            "out": (r.stdout + r.stderr)[-400:]}


def do_sit_down(guard: LowBatteryGuard, deadline: float, rec: dict) -> None:
    """Sit with feedback, then cut torque; 6 s deadline cuts torque even if not seated."""
    try:
        rec["arm"] = ensure_armed()
    except Exception as exc:
        rec["arm"] = {"armed": False, "error": str(exc)}
    if not rec["arm"].get("armed"):
        rec["verdict"] = "LOW_BATTERY_FALLBACK_TORQUE_OFF_NO_WEIGHT"
        rec["steps"].append({"op": "robot.relax", "ack": sr.rpc("robot.relax")})
        guard.mark_released()
        return

    rec["steps"].append({"op": "robot.enable", "ack": sr.rpc("robot.enable", {"on": True, "toggle": False})})
    time.sleep(sr.SETTLE_S)
    rec["steps"].append({"op": "robot.do sit_toggle", "ack": sr.rpc("robot.do", {"skill": "sit_toggle"})})
    while time.time() < deadline:
        time.sleep(0.2)
        s = sr.snap()
        seated = bool(s.get("sitting") and s.get("crouched"))
        guard.advance(time.time(), available=True, seated=seated)
        if guard.locked:
            rec["at_seat"] = s
            break
    if not guard.locked:
        guard.advance(time.time(), available=True, seated=False)
        rec["verdict"] = "LOW_BATTERY_SIT_TIMEOUT"
    else:
        rec["verdict"] = "LOW_BATTERY_" + guard.reason.upper().replace(" ", "_")
    rec["steps"].append({"op": "robot.relax", "ack": sr.rpc("robot.relax")})
    time.sleep(sr.SETTLE_S)
    rec["post"] = sr.snap()
    guard.mark_released()


def selftest() -> int:
    g = LowBatteryGuard(debounce=3.0, settle=0.5, timeout=6.0)
    checks = []
    # no trigger when voltage is invalid or robot is unpowered
    checks.append(("invalid_voltage_no_trigger", not g.observe(0.0, True, None)
                   and not g.observe(3.0, True, 0.0) and not g.observe(6.0, True, float("nan"))
                   and not g.observe(9.0, False, 7.0) and not g.active))
    # transient load sag shorter than debounce is ignored
    checks.append(("transient_sag_ignored", not g.observe(10.0, True, 7.10)
                   and g.low_since == 10.0 and not g.active
                   and not g.observe(11.0, True, 7.80) and g.low_since is None))
    # 3 s continuous low reading triggers exactly once
    fired = [g.observe(t, True, 7.20 if i < 4 else 6.90)
             for i, t in enumerate((12.0, 13.0, 14.0, 15.0, 16.0, 17.0))]
    checks.append(("debounced_one_shot", fired == [False, False, False, True, False, False]
                   and g.active and g.low_since is None))
    # seated must hold for 0.5 s, transient stability does not finish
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
                   and not g.recover(20.0, 7.4) and not g.recover(21.0, 7.5)
                   and not g.recover(23.0, 7.5) and g.recover(24.0, 7.5)))
    # timeout path
    t = LowBatteryGuard(debounce=0.0)
    t.observe(0.0, True, 7.0)
    t.advance(0.0, True, False)
    t.advance(6.0, True, False)
    checks.append(("six_second_timeout_cuts_torque", t.locked and t.reason == "sit timed out"))
    # unavailable path
    u = LowBatteryGuard(debounce=0.0)
    u.observe(0.0, True, 7.0)
    u.advance(0.0, False, False)
    checks.append(("unavailable_cuts_torque", u.locked and "unavailable" in u.reason))
    checks.append(("percent_map", abs(battery_percent(7.20) - 37.5) < 1e-9
                   and battery_percent(6.6) == 0.0 and battery_percent(8.2) == 100.0))
    checks.append(("voltage_source_is_health", '"robot.health"' in open(__file__, encoding="utf-8").read()
                   and "nominal_voltage" not in health_volts.__code__.co_names))
    # persistent daemon: the 3 s debounce and one-shot latch MUST survive across cycles
    c = LowBatteryGuard(debounce=3.0, settle=0.5, timeout=6.0)
    acts = []

    def fake_act(gd, deadline, rec):
        acts.append(rec["ts"])
        gd.locked = True
        gd.reason = "sit settled"
        gd.mark_released()

    for i, vv in enumerate((7.20, 7.20, 7.20, 7.20, 7.20)):
        cycle(c, out=None, now=100.0 + i,
              read=lambda vv=vv: ((vv, {"percent": 37.5, "healthy": True}), {"torque": True}),
              act=fake_act)
    checks.append(("cycle_keeps_latch_across_periods", acts == [103.0] and c.locked and c.released))
    for i in range(4):
        cycle(c, out=None, now=105.0 + i,
              read=lambda: ((7.60, {"percent": 50.0, "healthy": True}), {"torque": False}),
              act=fake_act)
    checks.append(("cycle_recovery_unlocks_after_hysteresis", not c.active and acts == [103.0]))
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(x[1] for x in checks), len(checks),
                                 "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    return 0 if all(x[1] for x in checks) else 1


def cycle(g: LowBatteryGuard, out: str | None = OUT, dry_run: bool = False,
          now: float | None = None, read=None, act=None) -> dict:
    """One guard period. `read`/`act`/`now` are injectable for offline selftest."""
    now = time.time() if now is None else now
    rec = {"ts": now, "trigger_v": TRIGGER_V, "recover_v": RECOVER_V,
           "debounce_s": DEBOUNCE_S, "verdict": "IDLE", "steps": [], "guard": g.as_dict()}
    try:
        (v, hb), s = read() if read is not None else (health_volts(), sr.snap())
        rec["health"] = hb
        rec["percent"] = round(battery_percent(v), 1) if v is not None else None
        rec["snap"] = s
        powered = s.get("torque") is True
        if dry_run:
            rec["verdict"] = "DRY_RUN"
            rec["would_trigger"] = bool(powered and v is not None and v <= TRIGGER_V)
        else:
            fired = g.observe(now, powered, v)
            if fired:
                rec["triggered_at"] = now
                rec["steps"].append({"op": "LOW_BATTERY_PREEMPT", "volts": v,
                                     "percent": rec["percent"], "powered": powered})
                (act or do_sit_down)(g, now + SIT_TIMEOUT_S, rec)
            else:
                rec["verdict"] = "LOW_BATTERY_LOCKED" if g.locked else "IDLE"
            if g.recover(now, v):
                rec["verdict"] = "LOW_BATTERY_RECOVERED_TORQUE_STAYS_OFF"
        rec["guard"] = g.as_dict()
    except Exception as exc:
        rec["verdict"] = "GUARD_ERROR"
        rec["error"] = str(exc)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False, indent=2)
    return rec


def main() -> int:
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="read voltage + state only")
    ap.add_argument("--once", action="store_true", help="one guard cycle (systemd timer)")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    g = LowBatteryGuard()
    while True:
        rec = cycle(g, out=a.out, dry_run=a.dry_run)
        print(json.dumps(rec, ensure_ascii=False), flush=True)
        if a.dry_run or a.once:
            return 0 if rec["verdict"] == "DRY_RUN" else (0 if rec["verdict"] != "GUARD_ERROR" else 2)
        time.sleep(PERIOD_S)


if __name__ == "__main__":
    sys.exit(main())
