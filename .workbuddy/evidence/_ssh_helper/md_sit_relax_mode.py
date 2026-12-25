#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Arm/restore the board's sitstand slot for safe "sit -> torque off" standby.

First-hand 2026-12-25 evidence:
  * The previous sitstand slot `65d-8303fc` (XL330 weights in a 65D shell) cycles
    `policy="sit"` with knees 0.0015/0.0844 rad ~ HOME — it never crouches, so
    md_safe_relax.py correctly refuses to cut torque (FAIL_CLOSED_NOT_CROUCHED).
  * The board's own 65D/HD-1910 SitStand S4c export `43e1d3ea...` (sim sit 100%)
    crouches on the real HD-1910: knees 1.2793/1.0815 rad, tilt 26.87 deg,
    then md_safe_relax.py cuts torque and the robot stays seated at tilt 10.17 deg
    for 4.8 s with torque=false, fallen=false.
  * `robot.loadPolicy` persists the slot and hot-reloads it with contract checks;
    `robot.policies` + `busStatus.loaded_models.sitstand` report what is actually
    loaded, so this script verifies the sha after switching (no silent no-op).

Usage on the board:
  python3 md_sit_relax_mode.py --status
  python3 md_sit_relax_mode.py --arm        # enable safe sit-then-relax standby
  python3 md_sit_relax_mode.py --restore    # back to pre-experiment 65d-8303fc
  python3 md_sit_relax_mode.py --selftest
"""
import argparse
import json
import socket
import sys
import time

SOCK = "/run/robotd.sock"
MODELS = "/opt/robot/feetech-ft5-r5/models/"
ARM_SHA = "43e1d3ea2418189e0e8b462544c3be4a7a5fd4ce6d0885900c9b9bebc82e2f97"
ARM_PATH = MODELS + "65d-43e1d3ea2418189e/policy.onnx"
RESTORE_SHA = "8303fc8635d0a025f0dc9fe85a733d54c0637c28d09370f5c5a2220a94aeaa39"
RESTORE_PATH = MODELS + "65d-8303fc8635d0a025/policy.onnx"
CROUCH_CAPABLE_SHA = frozenset({ARM_SHA})
SETTLE_S = 3.0


def rpc(method, params=None, to=8):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(to)
    s.connect(SOCK)
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    s.sendall((json.dumps(req) + "\n").encode())
    buf = b""
    while b"\n" not in buf:
        c = s.recv(65536)
        if not c:
            break
        buf += c
    s.close()
    return json.loads(buf.decode("utf-8", "replace"))


def status():
    pol = rpc("robot.policies").get("result") or {}
    slot = next((x for x in (pol.get("slots") or []) if x.get("slot") == "sitstand"), {})
    loaded = (rpc("robot.busStatus").get("result") or {}).get("loaded_models") or {}
    live = loaded.get("sitstand") or {}
    return {
        "slot_path": slot.get("path"),
        "slot_error": slot.get("error"),
        "loaded_path": live.get("path"),
        "loaded_sha256": live.get("sha256"),
        "crouch_capable": live.get("sha256") in CROUCH_CAPABLE_SHA,
    }


def plan(target, expected_sha, expected_path):
    """Pure policy check: (ok, reason)."""
    if not expected_path.startswith(MODELS):
        return False, "path outside models root"
    if len(expected_sha) != 64 or any(c not in "0123456789abcdef" for c in expected_sha):
        return False, "bad sha"
    if target not in ("arm", "restore"):
        return False, "unknown target"
    return True, "ok"


def switch(target, expected_sha, expected_path, dry_run=False):
    ok, why = plan(target, expected_sha, expected_path)
    rec = {"target": target, "expected_sha": expected_sha, "expected_path": expected_path,
           "pre": status(), "dry_run": dry_run}
    if not ok:
        rec["verdict"] = "FAIL_CLOSED_PLAN:" + why
        return rec
    if dry_run:
        rec["verdict"] = "DRY_RUN_OK"
        return rec
    ack = rpc("robot.loadPolicy", {"slot": "sitstand", "path": expected_path})
    rec["ack"] = ack
    if not (ack.get("result") or {}).get("accepted"):
        rec["verdict"] = "LOAD_REFUSED"
        return rec
    time.sleep(SETTLE_S)
    post = status()
    rec["post"] = post
    if post.get("slot_error") or post.get("loaded_sha256") != expected_sha:
        rec["verdict"] = "SHA_READBACK_MISMATCH"
    else:
        rec["verdict"] = "ARM_OK" if target == "arm" else "RESTORE_OK"
    return rec


def selftest():
    checks = [
        ("arm_plan_ok", plan("arm", ARM_SHA, ARM_PATH)[0]),
        ("restore_plan_ok", plan("restore", RESTORE_SHA, RESTORE_PATH)[0]),
        ("reject_path_escape", not plan("arm", ARM_SHA, "/tmp/evil.onnx")[0]),
        ("reject_bad_sha", not plan("arm", "xyz", ARM_PATH)[0]),
        ("reject_unknown_target", not plan("bogus", ARM_SHA, ARM_PATH)[0]),
        ("arm_sha_distinct_from_restore", ARM_SHA != RESTORE_SHA),
        ("arm_is_crouch_capable", ARM_SHA in CROUCH_CAPABLE_SHA),
        ("restore_not_crouch_capable", RESTORE_SHA not in CROUCH_CAPABLE_SHA),
    ]
    for name, ok in checks:
        print(("[PASS] " if ok else "[FAIL] ") + name)
    print("SELFTEST %d/%d %s" % (sum(x[1] for x in checks), len(checks),
                                 "ALL_PASS" if all(x[1] for x in checks) else "FAIL"))
    return 0 if all(x[1] for x in checks) else 1


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--status", action="store_true")
    g.add_argument("--arm", action="store_true", help="switch sitstand to crouch-capable S4c")
    g.add_argument("--restore", action="store_true", help="switch back to 65d-8303fc")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.status:
        rec = {"verdict": "STATUS", **status()}
    elif args.arm:
        rec = switch("arm", ARM_SHA, ARM_PATH, args.dry_run)
    else:
        rec = switch("restore", RESTORE_SHA, RESTORE_PATH, args.dry_run)
    if args.json or not args.status:
        print(json.dumps(rec, ensure_ascii=False))
    else:
        print(json.dumps(rec, ensure_ascii=False, indent=2))
    return 0 if rec["verdict"] in ("STATUS", "DRY_RUN_OK", "ARM_OK", "RESTORE_OK") else 4


if __name__ == "__main__":
    sys.exit(main())
