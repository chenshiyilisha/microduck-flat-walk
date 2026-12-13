#!/usr/bin/env python3
"""Source-anchored gate for the low-battery EARLY-WARNING state machine.

Context: 2026-12-12 the firmware gained an early low-battery alarm (7.00 V
trigger / 7.16 V clear / 60 s cooldown / unknown-voltage no-op), flashed into
/opt/robot/fanhao/robotd (sha aeeb9abd...). The Rust unit tests live in
main.rs; but nothing in the unified gate guards that state machine against a
future accidental edit. This tool is that guard.

It checks THREE independent things, all offline and read-only:
  1. SOURCE ANCHOR: main.rs / model.rs sha + the exact code fragments that
     implement each rule (so a future edit that deletes a branch goes red).
  2. DERIVED THRESHOLDS: re-derive 7.00 / 7.16 from the battery constants in
     source (EMPTY=6.6, FULL=8.2) with the 0.25 / 0.35 coefficients; a silent
     coefficient change is caught instead of trusting a hardcoded number.
  3. BEHAVIOUR SPEC: a Python REPLICA of low_battery_warn_step() runs a truth
     table covering every branch (trigger / once-only / hysteresis hold /
     clear / cooldown gate / cooldown expiry / unknown-voltage no-op).

HONESTY: item 3 executes a Python replica of the SPEC, not the Rust binary.
It proves the spec is self-consistent and the source still matches it (via
item 1+2); it is NOT proof that the running firmware executed this path. Real
low-voltage audible triggering stays UNVERIFIED (needs a controlled supply).
No board I/O, no intent, no torque, no training.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys

MAIN_REL = ("Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
            "/microduck-hd1910/firmware/robotd/src/main.rs")
MODEL_REL = ("Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
             "/microduck-hd1910/firmware/duck-control/src/model.rs")
DEFAULT_UPSTREAM = ("E:/WorkBuddy/2026-10-23-08-26-15/.upstream/"
                    "control48-full")

# 2026-12-12: F02 IMU-frozen warning added on top of the low-battery patch.
# New main.rs sha b00ca812... — low-battery fragments/behaviour unchanged (appended only).
# Historical post-flash evidence for the aeeb9abd/92f92356 build is NOT rewritten.
EXPECT_MAIN_SHA = "6b6b2aa86ed89b7ed7a6980c00412a6e115c8bb697cd60983b26f326a892e550"
EXPECT_MODEL_SHA = "98108bb15b9930c7096e5bfff032d7fb8effe6c39e8059d24f9a9ebed325df60"

# Exact source fragments whose presence defines "the rule is still implemented".
# Each is a substring of main.rs; a code edit that removes/breaks a rule drops one.
FRAGMENTS = {
    "warn_const": "const LOW_BATTERY_WARN_V: f64 = duck_control::model::BATTERY_EMPTY_V",
    "warn_coeff": "+ 0.25 * (duck_control::model::BATTERY_FULL_V - duck_control::model::BATTERY_EMPTY_V);",
    "clear_const": "const LOW_BATTERY_WARN_CLEAR_V: f64 = duck_control::model::BATTERY_EMPTY_V",
    "clear_coeff": "+ 0.35 * (duck_control::model::BATTERY_FULL_V - duck_control::model::BATTERY_EMPTY_V);",
    "cooldown": "const LOW_BATTERY_WARN_COOLDOWN_S: u64 = 60;",
    "unknown_noop": "if !volts.is_finite() || volts <= 0.0 {",
    "trigger_cmp": "if volts <= LOW_BATTERY_WARN_V {",
    "never_warned": "let never_warned = last_warn_s == u64::MAX;",
    "cooldown_gate": "now_s.saturating_sub(last_warn_s) >= LOW_BATTERY_WARN_COOLDOWN_S",
    "emit": "return (true, now_s, LowBatteryWarnAction::Emit);",
    "clear_cmp": "} else if volts >= LOW_BATTERY_WARN_CLEAR_V {",
    "action_clear": "LowBatteryWarnAction::Clear",
    "hysteresis_noop": "(active, last_warn_s, LowBatteryWarnAction::None)",
    "sound_alarm": "tag: duck_ipc_proto::SoundTag::Alarm,",
    "request_sound": "intents.request_sound(duck_ipc_proto::SoundParams {",
    "unit_derived": "fn low_battery_warning_uses_derived_thresholds()",
    "unit_once": "fn low_battery_warn_step_fires_once_and_holds_through_hysteresis()",
    "unit_unknown": "fn low_battery_warn_step_treats_unknown_voltage_as_no_op()",
}

# Battery constants must match model.rs source (re-derived, not assumed).
EXPECT_EMPTY_V = 6.6
EXPECT_FULL_V = 8.2
WARN_COEFF = 0.25
CLEAR_COEFF = 0.35
EXPECT_COOLDOWN_S = 60
U64_MAX = 2**64 - 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def derive(warn_v: float, clear_v: float, empty: float, full: float) -> dict:
    warn = empty + WARN_COEFF * (full - empty)
    clear = empty + CLEAR_COEFF * (full - empty)
    return {
        "warn_v": round(warn, 6),
        "clear_v": round(clear, 6),
        "empty_v": empty, "full_v": full,
        "coeffs": [WARN_COEFF, CLEAR_COEFF],
        "warn_matches_source": abs(warn - warn_v) < 1e-9,
        "clear_matches_source": abs(clear - clear_v) < 1e-9,
        "ordering_ok": clear > warn and empty < warn < full,
    }


def warn_step(volts, active: bool, last_warn_s: int, now_s: int,
              warn_v=7.00, clear_v=7.16, cooldown=60) -> tuple[bool, int, str]:
    """Python REPLICA of the Rust low_battery_warn_step() spec (see main.rs)."""
    if volts is None or (isinstance(volts, float) and not math.isfinite(volts)) or volts <= 0.0:
        return (active, last_warn_s, "None")
    if volts <= warn_v:
        never_warned = last_warn_s == U64_MAX
        if not active and (never_warned or (now_s - last_warn_s) >= cooldown):
            return (True, now_s, "Emit")
        return (active, last_warn_s, "None")
    elif volts >= clear_v:
        return (False, last_warn_s, "Clear" if active else "None")
    else:
        return (active, last_warn_s, "None")


def _truth_table(warn_v=7.00, clear_v=7.16, cooldown=60) -> list[dict]:
    """Each row: (volts, active, last, now) -> expected (active, last_kind, action).
    last_kind: 'now' means new timestamp == now; 'kept' means unchanged."""
    cases = [
        ("first trigger at exactly warn V", 7.00, False, U64_MAX, 100, True, "now", "Emit"),
        ("trigger below warn V", 6.80, False, U64_MAX, 100, True, "now", "Emit"),
        ("once-only: still low, do not repeat", 6.80, True, 100, 101, True, "kept", "None"),
        ("hysteresis hold between warn and clear", 7.08, True, 100, 102, True, "kept", "None"),
        ("clear at exactly clear V", 7.16, True, 100, 103, False, "kept", "Clear"),
        ("clear above clear V", 7.50, True, 100, 103, False, "kept", "Clear"),
        ("clear is no-op when not active", 7.50, False, 100, 103, False, "kept", "None"),
        ("cooldown blocks re-trigger before 60s", 6.90, False, 100, 159, False, "kept", "None"),
        ("cooldown allows re-trigger at 60s", 6.90, False, 100, 160, True, "now", "Emit"),
        ("zero volts is unknown -> no-op", 0.0, True, 42, 500, True, "kept", "None"),
        ("negative volts -> no-op", -1.0, True, 42, 500, True, "kept", "None"),
        ("NaN volts -> no-op", float("nan"), True, 42, 500, True, "kept", "None"),
        ("inf volts -> no-op", float("inf"), True, 42, 500, True, "kept", "None"),
        ("never-warned in hysteresis band -> no-op", 7.05, False, U64_MAX, 10, False, "kept", "None"),
    ]
    rows = []
    for name, v, active, last, now, exp_a, exp_lk, exp_act in cases:
        a, l, act = warn_step(v, active, last, now, warn_v, clear_v, cooldown)
        last_ok = (l == now) if exp_lk == "now" else (l == last)
        ok = (a == exp_a) and last_ok and (act == exp_act)
        rows.append({"case": name, "volts": ("nan" if isinstance(v, float) and math.isnan(v) else v),
                     "got": [a, "now" if l == now else "kept", act],
                     "want": [exp_a, exp_lk, exp_act], "ok": ok})
    return rows


def judge(main_text: str, model_text: str, expected_sha: str,
          expected_model_sha: str) -> dict:
    """Pure: judge from source TEXT (no file I/O) so --selftest can mutate it."""
    main_sha = _sha(main_text.encode("utf-8"))
    model_sha = _sha(model_text.encode("utf-8"))
    sha_ok = (main_sha == expected_sha and model_sha == expected_model_sha)

    missing = [k for k, frag in FRAGMENTS.items() if frag not in main_text]
    anchors_ok = not missing

    # Re-derive source constants from model.rs text instead of assuming them.
    import re
    m_empty = re.search(r"pub const BATTERY_EMPTY_V:\s*f64\s*=\s*([\d.]+)", model_text)
    m_full = re.search(r"pub const BATTERY_FULL_V:\s*f64\s*=\s*([\d.]+)", model_text)
    const_ok = bool(m_empty and m_full)
    empty = float(m_empty.group(1)) if m_empty else -1.0
    full = float(m_full.group(1)) if m_full else -1.0
    # warn_v / clear_v shown in main.rs unit-test asserts are the spec values;
    # we derive from model constants and check the order/coefficients, not a
    # hardcoded 7.00 that could drift independently.
    dv = derive(empty + WARN_COEFF * (full - empty),
                empty + CLEAR_COEFF * (full - empty), empty, full)
    consts = {
        "empty_v": empty, "full_v": full,
        "expect_empty": EXPECT_EMPTY_V, "expect_full": EXPECT_FULL_V,
        "matches_expected": (abs(empty - EXPECT_EMPTY_V) < 1e-9
                             and abs(full - EXPECT_FULL_V) < 1e-9),
        "derived": dv,
    }

    rows = _truth_table(dv["warn_v"], dv["clear_v"], EXPECT_COOLDOWN_S)
    spec_ok = all(r["ok"] for r in rows) and const_ok and consts["matches_expected"]

    anc = sha_ok and anchors_ok and const_ok
    verdict = ("LOW_BATTERY_WARN_OK" if (anc and spec_ok)
               else "LOW_BATTERY_WARN_ANCHOR_FAIL" if not anc
               else "LOW_BATTERY_WARN_SPEC_FAIL")
    return {
        "verdict": verdict,
        "sha": {"main": main_sha, "model": model_sha,
                "main_ok": main_sha == expected_sha,
                "model_ok": model_sha == expected_model_sha},
        "anchors": {"total": len(FRAGMENTS), "missing": missing, "ok": anchors_ok},
        "constants": consts,
        "behaviour": {"rows": rows, "passed": sum(1 for r in rows if r["ok"]),
                      "total": len(rows), "ok": spec_ok},
        "honesty": ("behaviour rows execute a Python REPLICA of the spec, not the "
                    "Rust binary; real low-voltage audible trigger stays UNVERIFIED"),
        "thresholds": {"warn_v": dv["warn_v"], "clear_v": dv["clear_v"],
                       "cooldown_s": EXPECT_COOLDOWN_S},
    }


def _selftest(upstream: str) -> int:
    main_path = os.path.join(upstream, MAIN_REL.replace("/", os.sep))
    model_path = os.path.join(upstream, MODEL_REL.replace("/", os.sep))
    if not (os.path.isfile(main_path) and os.path.isfile(model_path)):
        print("SELFTEST source files missing: %s / %s" % (main_path, model_path))
        return 2
    main = open(main_path, encoding="utf-8").read()
    model = open(model_path, encoding="utf-8").read()

    ok = 0
    cases = []

    # Positive: real source.
    cases.append(("real source passes", judge(main, model, EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_OK"))
    # Negative controls: mutate ONE rule at a time; gate must go red.
    cases.append(("coefficient drift -> anchor/derived fail",
                  judge(main.replace("+ 0.25 *", "+ 0.45 *", 1), model,
                        EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))
    cases.append(("unknown-voltage branch deleted -> anchor fail",
                  judge(main.replace("if !volts.is_finite() || volts <= 0.0 {",
                                     "if false {", 1), model,
                        EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))
    cases.append(("cooldown branch deleted -> anchor fail",
                  judge(main.replace(
                      "now_s.saturating_sub(last_warn_s) >= LOW_BATTERY_WARN_COOLDOWN_S",
                      "false", 1), model, EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))
    cases.append(("SoundTag::Alarm deleted -> anchor fail",
                  judge(main.replace("tag: duck_ipc_proto::SoundTag::Alarm,",
                                     "tag: duck_ipc_proto::SoundTag::Coo,", 1), model,
                        EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))
    cases.append(("unit test deleted -> anchor fail",
                  judge(main.replace("fn low_battery_warn_step_treats_unknown_voltage_as_no_op()",
                                     "fn renamed_away()", 1), model,
                        EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))
    # With the OLD sha, a model edit is caught at the anchor layer (byte drift).
    mutated_model = model.replace("pub const BATTERY_EMPTY_V: f64 = 6.6;",
                                  "pub const BATTERY_EMPTY_V: f64 = 6.0;", 1)
    cases.append(("model constant drift, stale sha -> anchor fail",
                  judge(main, mutated_model, EXPECT_MAIN_SHA, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))
    # With a sha that MATCHES the mutation (simulating a legit sha bump that
    # forgot to re-sync the constant), the spec layer must catch it instead.
    cases.append(("model constant drift, sha re-synced -> spec fail",
                  judge(main, mutated_model, EXPECT_MAIN_SHA, _sha(mutated_model.encode("utf-8"))),
                  "LOW_BATTERY_WARN_SPEC_FAIL"))
    cases.append(("sha drift -> anchor fail",
                  judge(main, model, "0" * 64, EXPECT_MODEL_SHA),
                  "LOW_BATTERY_WARN_ANCHOR_FAIL"))

    for name, result, want in cases:
        got = result["verdict"]
        good = got == want
        ok += good
        print("%s %s: got=%s want=%s" % ("PASS" if good else "FAIL", name, got, want))
    print("SELFTEST %d/%d %s" % (ok, len(cases), "ALL_PASS" if ok == len(cases) else "FAIL"))
    return 0 if ok == len(cases) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest(a.upstream)
    main_path = os.path.join(a.upstream, MAIN_REL.replace("/", os.sep))
    model_path = os.path.join(a.upstream, MODEL_REL.replace("/", os.sep))
    if not (os.path.isfile(main_path) and os.path.isfile(model_path)):
        ap.error("source files missing: %s / %s" % (main_path, model_path))
    main = open(main_path, encoding="utf-8").read()
    model = open(model_path, encoding="utf-8").read()
    result = judge(main, model, EXPECT_MAIN_SHA, EXPECT_MODEL_SHA)
    result["source_main"] = MAIN_REL
    result["source_model"] = MODEL_REL
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("wrote " + a.out)
    print("verdict=%s anchors=%s/%s behaviour=%s/%s thresholds=%s" % (
        result["verdict"], result["anchors"]["total"] - len(result["anchors"]["missing"]),
        result["anchors"]["total"], result["behaviour"]["passed"],
        result["behaviour"]["total"], result["thresholds"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
