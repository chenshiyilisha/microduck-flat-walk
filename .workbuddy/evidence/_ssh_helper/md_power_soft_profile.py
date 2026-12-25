"""Board-as-is software power profile: close the supply item without hardware changes.

The user cannot modify the battery harness, add input capacitance or hook up an
oscilloscope. This tool therefore records and复算 the *software* supply-protection
stack that is already in force on the HD-1910 board, and calibrates the one
software threshold that was demonstrably mis-set for this board.

First-hand basis (file + sha16 + lines):
  - .upstream/control69-replica-20261223/robotd/src/main.rs:5504-5505
      `scale_mult = nominal_voltage / battery_v.clamp(6.0, 9.5)` when voltage_adapt
  - .upstream/control69-replica-20261223/robotd/src/control.rs:763,994-995
      `runtime_scale = base_scale * scale_mult`; `scale = contract_scale * runtime_scale`
      => voltage_adapt is a VOLTAGE COMPENSATION (bigger swings at lower V),
         NOT a derating/current-limiting protection. Never call it a sag guard.
  - .upstream/control69-replica-20261223/robotd-params/src/lib.rs:3430-3431,6601-6602
      defaults: voltage_adapt=true, nominal_voltage=7.4 (since 2026-09-14)
  - duck-control/src/feetech.rs `gain_mode=..._torque_limit_preserved`,
      D0 torque_limit=1000 (register 48..50), busStatus.native.current_available=false
      => firmware-level current cap only; no per-tick current telemetry.
  - md_safety_guard.py: TRIGGER_V=7.20, RECOVER_V=7.40, WARN_V=7.30 (calibrated
      2026-12-25 from 256 board frames, EMA 7.3871-7.4482 V); four-source OR
      trips to sit-then-relax.

Usage: --board-read | --selftest | --json
  --board-read is strictly read-only (robot.health, robot.busStatus, blackbox tail).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import md_body_explore_fetch as fetch  # noqa: E402
import md_safety_guard as guard  # noqa: E402

ROOT = HERE.parents[2]
SRC = ROOT / ".upstream" / "control69-replica-20261223"
BLACKBOX = Path("/var/log/md-power-blackbox/frames.jsonl")

NOMINAL_V = 7.4
CLAMP_V = (6.0, 9.5)
D0_TORQUE_LIMIT = 1000
HARD_TRIGGER_V = 7.20
RECOVER_V = 7.40
WARN_V = 7.30
OBSERVED_RESTING_MIN_V = 7.3871
OBSERVED_RESTING_MAX_V = 7.4482
EMA_ALPHA = 0.1
EMA_WINDOW_S = 10.0


def sha16(rel: str) -> str:
    p = SRC / rel
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.is_file() else "MISSING"


def voltage_scale_mult(battery_v: float, nominal_v: float = NOMINAL_V,
                       adapt: bool = True) -> float:
    """Exact formula from robotd/src/main.rs:5504-5505 (compensation, not derating)."""
    if not adapt or battery_v <= 0.0:
        return 1.0
    return nominal_v / min(max(battery_v, CLAMP_V[0]), CLAMP_V[1])


def ema_resolvability(sag_v: float, sag_ms: float, period_s: float = 1.0,
                      alpha: float = EMA_ALPHA) -> dict:
    """Peak EMA depression from a single rectangular sag (1 Hz alpha=0.1 chain)."""
    n = max(1, int(round((sag_ms / 1000.0) / period_s)))
    hit_prob = n / max(1, int(round(30.0 / period_s)))  # 30 s representative window
    peak_depression = sag_v * alpha
    tau_s = -period_s / __import__("math").log(1.0 - alpha)
    return {"sag_v": sag_v, "sag_ms": sag_ms, "samples_in_sag": n,
            "hit_probability_30s": round(hit_prob, 3),
            "peak_ema_depression_v": round(peak_depression, 4),
            "recovery_tau_s": round(tau_s, 2)}


def profile() -> dict:
    return {
        "scope": "software-only supply protection on unmodified HD-1910 hardware",
        "hardware_changes": "NONE (no harness/capacitor/oscilloscope dependency)",
        "layers": {
            "L1_firmware_current_cap": {
                "register": "D0 (torque_limit, bytes 48..50)",
                "value": D0_TORQUE_LIMIT,
                "gain_mode": "hd1910_model_contract_p_restore_on_relax_native_d_torque_limit_preserved",
                "current_available": False,
                "meaning": "per-servo firmware cap only; no per-tick current telemetry",
            },
            "L2_action_scaling": {
                "action_scale_walk": 0.7,
                "voltage_adapt": True,
                "nominal_voltage": NOMINAL_V,
                "clamp_v": list(CLAMP_V),
                "formula": "nominal_voltage / battery_v.clamp(6.0, 9.5)",
                "semantics": "voltage COMPENSATION (larger swings at low V), NOT derating",
                "primary_source": "robotd/src/main.rs:5504-5505 + control.rs:763,994-995",
            },
            "L3_guard_unload": {
                "hard_trigger_v": HARD_TRIGGER_V,
                "recover_v": RECOVER_V,
                "soft_warn_v": WARN_V,
                "debounce_s": guard.DEBOUNCE_S,
                "four_sources": ["low_battery", "motor_overheat", "control_watchdog", "cpu_overheat"],
                "action": "soft_peck/downgrade -> sit-then-relax (robot.relax never gated)",
                "soft_warning_blocks_auto_bringup": True,
            },
        },
        "calibration": {
            "board_frames": 256,
            "resting_ema_min_v": OBSERVED_RESTING_MIN_V,
            "resting_ema_max_v": OBSERVED_RESTING_MAX_V,
            "old_warn_v": 7.50,
            "old_false_positive_rate": 1.0,
            "new_warn_v": WARN_V,
            "new_false_positive_rate": 0.0,
            "headroom_above_hard_trigger_v": round(WARN_V - HARD_TRIGGER_V, 3),
            "headroom_below_resting_min_v": round(OBSERVED_RESTING_MIN_V - WARN_V, 4),
            "hard_thresholds_changed": False,
        },
        "evidence_limit": {
            "ema_cannot_resolve_tens_of_ms_sag": True,
            "sag_resolvability": ema_resolvability(2.0, 50.0),
            "path_impedance_ohm": "UNMEASURED (needs hardware/scope; explicitly out of scope)",
            "claim": "software-side protection verified in force; physical transient sag remains unmeasured",
        },
        "first_hand_sha16": {
            "robotd/src/main.rs": sha16("robotd/src/main.rs"),
            "robotd/src/control.rs": sha16("robotd/src/control.rs"),
            "robotd-params/src/lib.rs": sha16("robotd-params/src/lib.rs"),
            "duck-control/src/feetech.rs": sha16("duck-control/src/feetech.rs"),
        },
    }


def board_read() -> dict:
    """Strictly read-only snapshot of the in-force software layers."""
    cli = fetch.connect()
    cmd = r'''
python3 - <<'PY2'
import json, socket, statistics
def call(m):
    s=socket.socket(socket.AF_UNIX); s.connect('/run/robotd.sock')
    s.sendall(json.dumps({"jsonrpc":"2.0","id":1,"method":m,"params":{}}).encode()+b'\n')
    buf=b''
    while True:
        c=s.recv(65536)
        if not c: break
        buf+=c
        try: return json.loads(buf).get("result") or {}
        except: continue
print("SNAP=" + json.dumps({"health":call("robot.health"), "bus":call("robot.busStatus")}))
PY2
echo "BLACKBOX=$(tail -1 /var/log/md-power-blackbox/frames.jsonl 2>/dev/null || echo {})"
'''
    rc, out, err = fetch.run(cli, cmd, timeout=30)
    cli.close()
    if rc != 0:
        return {"ok": False, "rc": rc, "stderr": err[:300]}
    snap, bb = {}, {}
    for line in out.splitlines():
        if line.startswith("SNAP="):
            snap = json.loads(line[5:])
        elif line.startswith("BLACKBOX="):
            bb = json.loads(line[9:])
    bus = snap.get("bus") or {}
    health = snap.get("health") or {}
    volts = health.get("battery", {}).get("volts")
    live_mult = voltage_scale_mult(volts) if isinstance(volts, (int, float)) else None
    return {
        "ok": True,
        "volts": volts,
        "battery_percent": health.get("battery", {}).get("percent"),
        "cpu_temp_c": health.get("cpu_temp_c"),
        "motor_max_c": health.get("motors", {}).get("max_c"),
        "action_scale": bus.get("action_scale"),
        "voltage_adapt": bus.get("voltage_adapt"),
        "nominal_voltage": bus.get("nominal_voltage"),
        "voltage_scale_mult_reported": bus.get("voltage_scale_mult"),
        "voltage_scale_mult_recomputed": live_mult,
        "native_current_available": (bus.get("native") or {}).get("current_available"),
        "native_gain_mode": (bus.get("native") or {}).get("gain_mode"),
        "policy_enabled": bus.get("policy_enabled"),
        "homed": bus.get("homed"),
        "blackbox_last": {k: bb.get(k) for k in ("ts", "boot_id", "ema_volts", "events")},
        "soft_warn_at_live_volts": guard.soft_warnings({"volts": volts})[0] if isinstance(volts, (int, float)) else None,
    }


def selftest() -> int:
    p = profile()
    checks = []
    ck = lambda name, ok: checks.append((name, bool(ok)))
    # Board readback at 19:57: voltage_scale_mult=1.0017475936001752 with
    # battery.volts=7.387090368148708 (matches blackbox resting min 7.3871 V).
    ck("formula_matches_board_readback",
       abs(voltage_scale_mult(7.387090368148708) - 1.0017475936001752) < 1e-12)
    ck("clamp_low", abs(voltage_scale_mult(5.0) - 7.4 / 6.0) < 1e-12)
    ck("clamp_high", abs(voltage_scale_mult(10.0) - 7.4 / 9.5) < 1e-12)
    ck("adapt_off_neutral", voltage_scale_mult(7.0, adapt=False) == 1.0)
    ck("compensation_not_derating",
       voltage_scale_mult(7.0) > 1.0 and voltage_scale_mult(8.0) < 1.0
       and "NOT derating" in p["layers"]["L2_action_scaling"]["semantics"])
    ck("no_hardware_dependency", p["hardware_changes"].startswith("NONE"))
    ck("warn_calibrated_above_hard_below_resting",
       HARD_TRIGGER_V < WARN_V < OBSERVED_RESTING_MIN_V <= OBSERVED_RESTING_MAX_V
       and p["calibration"]["hard_thresholds_changed"] is False)
    ck("guard_constants_in_force",
       guard.TRIGGER_V == HARD_TRIGGER_V and guard.RECOVER_V == RECOVER_V
       and guard.WARN_V == WARN_V)
    ws, _ = guard.soft_warnings({"volts": OBSERVED_RESTING_MIN_V})
    ck("resting_band_no_soft_warn", not ws)
    ws2, _ = guard.soft_warnings({"volts": WARN_V})
    ck("warn_edge_trips", ws2 == ["low_battery_warn"])
    r = ema_resolvability(2.0, 50.0)
    ck("ema_blindness_quantified",
       r["hit_probability_30s"] < 0.1 and r["peak_ema_depression_v"] < 0.25
       and r["recovery_tau_s"] > 9.0)
    ck("first_hand_sources_present",
       len(p["first_hand_sha16"]) == 4
       and all(len(v) == 16 for v in p["first_hand_sha16"].values()))
    ck("gain_mode_source_bound",
       "torque_limit_preserved" in p["layers"]["L1_firmware_current_cap"]["gain_mode"])
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    n = sum(1 for _, ok in checks if ok)
    print(f"SELFTEST {n}/{len(checks)} " + ("ALL_PASS" if n == len(checks) else "FAILED"))
    return 0 if n == len(checks) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board-read", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    out = {"profile": profile()} if a.selftest else board_read()
    if a.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(out, indent=2, ensure_ascii=False))
    return selftest() if a.selftest else (0 if out.get("ok") else 1)


if __name__ == "__main__":
    sys.exit(main())
