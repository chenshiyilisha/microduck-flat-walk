#!/usr/bin/env python3
"""One-command board-online flash readiness / execution entry (2026-12-23).

Phases (strictly ordered, read-state-before-write):
  --selftest     offline full-chain verification: all selftests + final ARM ELF sha/size
  --preflight    board read-only probe (runbook + flash guard), never writes
  --flash        preflight -> backup + atomic ELF install (does NOT restart robot)
  --restart      requires --physical-gate-ok -> restart + /proc/<pid>/exe sha verify/rollback
  --online-ready = --preflight + --flash (the single command to run once the board is online)

Iron rules: no stand_test/init/enable proxy, no autonomous on, no 65D obs change,
compile/sha mismatch aborts, and rollback is owned by md_control69_flash.py.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WS = "E:/WorkBuddy/2026-10-23-08-26-15"
LOCAL_ELF = WS + "/.workbuddy/evidence/b-control69-65d-20261223/target/aarch64-unknown-linux-gnu/release/robotd"
EXPECTED_SHA = "aec7eb716a56b64453e150c425477fb86b4ca0db2757fdc7c2368da51309434d"
EXPECTED_SIZE = 9000960
MJLAB_PY = WS + "/microduck-software/.venv-mjlab/Scripts/python.exe"
EVIDENCE = WS + "/.workbuddy/evidence/flash-ready-20261223.json"

CHECKS = [
    ("control69_flash", [sys.executable, HERE + "/md_control69_flash.py", "--selftest"]),
    ("control69_clients", [sys.executable, HERE + "/md_control69_clients.py", "--selftest"]),
    ("board_online_runbook", [sys.executable, HERE + "/md_board_online_runbook.py", "--selftest"]),
    ("manifest_65d", [sys.executable, HERE + "/md_65d_manifest.py", "--selftest"]),
    ("perception_ring_v3", [sys.executable, HERE + "/md_perception_ring_v3.py", "--selftest"]),
    ("frame_completeness", [sys.executable, HERE + "/md_frame_completeness.py", "--selftest"]),
    ("active_perception_l1", [MJLAB_PY, HERE + "/md_active_perception_l1.py", "--selftest"]),
    ("active_perception_stack_l2_l3", [MJLAB_PY, HERE + "/md_active_perception_stack.py", "--selftest"]),
    ("decision_bridge", [MJLAB_PY, HERE + "/md_perception_decision_bridge.py", "--selftest"]),
    ("tof_nav_onnx", [MJLAB_PY, HERE + "/md_tof_nav_onnx.py", "--selftest"]),
    ("workbuddy_gateway", [sys.executable, HERE + "/md_workbuddy_gateway.py", "--selftest"]),
    ("imu_mount_calib", [sys.executable, HERE + "/md_imu_mount_calib.py", "--selftest"]),
    ("hd1910_training_extras", [sys.executable, WS + "/.workbuddy/evidence/b-65d-hd1910-rough-20261223/extras/md_training_extras.py", "--selftest"]),
    ("head_exit_guard", [sys.executable, HERE + "/md_head_exit_guard.py", "--selftest"]),
    ("tof_floor_model", [sys.executable, HERE + "/md_tof_floor_model.py", "--selftest"]),
    ("hd1910_static_hold_scan", [MJLAB_PY, HERE + "/md_static_hold_scan.py", "--selftest"]),
    ("reward_prereqs", [MJLAB_PY, HERE + "/md_reward_prereqs.py", "--selftest"]),
    ("policy_swap_guard", [sys.executable, HERE + "/md_policy_swap_guard.py", "--selftest"]),
    ("perception_board_deploy", [sys.executable, HERE + "/md_perception_board_deploy.py", "--selftest"]),
    ("realtime_consumer_service", [MJLAB_PY, HERE + "/md_realtime_consumer_service.py", "--selftest"]),
    ("mount_calibration_gate", [sys.executable, HERE + "/md_mount_calibration_gate.py", "--selftest"]),
]


def run(cmd, timeout=180):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def elf_guard():
    if not os.path.isfile(LOCAL_ELF):
        return {"ok": False, "reason": "MISSING_LOCAL_ELF", "path": LOCAL_ELF}
    h = hashlib.sha256()
    with open(LOCAL_ELF, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sha, size = h.hexdigest(), os.path.getsize(LOCAL_ELF)
    ok = sha == EXPECTED_SHA and size == EXPECTED_SIZE
    return {"ok": ok, "sha": sha, "size": size,
            "expected_sha": EXPECTED_SHA, "expected_size": EXPECTED_SIZE}


def selftest():
    rows = []
    for name, cmd in CHECKS:
        rc, out, err = run(cmd)
        tail = (out or err).splitlines()[-1:] or [""]
        tail = tail[0]
        try:
            parsed = json.loads(out)
            ok = rc == 0 and (parsed.get("all_pass") is True
                              or parsed.get("verdict") == "ALL_PASS"
                              or parsed.get("ok") is True)
            if parsed.get("selftest"):
                tail = "SELFTEST %s" % parsed["selftest"]
            elif parsed.get("passed") is not None and parsed.get("total") is not None:
                tail = "%s %d/%d" % (parsed.get("verdict", ""), parsed["passed"], parsed["total"])
        except Exception:
            ok = rc == 0 and "ALL_PASS" in out
        rows.append({"name": name, "ok": ok, "rc": rc, "tail": tail})
    elf = elf_guard()
    rows.append({"name": "final_arm_elf_sha", "ok": elf["ok"], "detail": elf})
    passed = sum(1 for r in rows if r["ok"])
    verdict = "ALL_PASS" if passed == len(rows) else "FAIL"
    out = {"verdict": verdict, "passed": passed, "total": len(rows),
           "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "checks": rows,
           "next_command": "python %s/md_board_online_flash_all.py --online-ready" % HERE}
    with open(EVIDENCE, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def preflight():
    rb_rc, rb_out, rb_err = run([sys.executable, HERE + "/md_board_online_runbook.py", "--preflight"])
    fl_rc, fl_out, fl_err = run([MJLAB_PY, HERE + "/md_control69_flash.py", "--preflight"])
    try:
        rb = json.loads(rb_out)
    except Exception:
        rb = {"verdict": "PARSE_ERROR", "raw": rb_out[-500:], "stderr": rb_err[-500:]}
    try:
        fl = json.loads(fl_out)
    except Exception:
        fl = {"verdict": "PARSE_ERROR", "raw": fl_out[-500:], "stderr": fl_err[-500:]}
    online = rb.get("verdict") == "BOARD_ONLINE_READONLY" and bool(fl.get("online"))
    guard_ok = online and bool((fl.get("guard") or {}).get("ok", False))
    return {"verdict": "BOARD_READY" if guard_ok else "BOARD_NOT_READY",
            "online": online, "guard_ok": guard_ok, "runbook": rb, "flash": fl}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--selftest", action="store_true")
    p.add_argument("--preflight", action="store_true")
    p.add_argument("--flash", action="store_true", help="backup + atomic install, no restart")
    p.add_argument("--restart", action="store_true", help="restart + /proc/<pid>/exe sha verify")
    p.add_argument("--physical-gate-ok", action="store_true",
                   help="operator confirms board upright / physical gate open")
    p.add_argument("--online-ready", action="store_true", help="preflight + flash (no restart)")
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    if not any((a.selftest, a.preflight, a.flash, a.restart, a.online_ready)):
        p.print_help()
        return 2

    if a.selftest:
        out = selftest()
        print(json.dumps(out, ensure_ascii=False, indent=2) if a.json else
              "\n".join("[%s] %s %s" % ("PASS" if c["ok"] else "FAIL", c["name"],
                                        c.get("tail", "") or c.get("detail", ""))
                        for c in out["checks"]) + "\n" + out["verdict"]
              + " %d/%d" % (out["passed"], out["total"]))
        return 0 if out["verdict"] == "ALL_PASS" else 3

    st = selftest()
    if st["verdict"] != "ALL_PASS":
        print("OFFLINE_CHAIN_NOT_GREEN: abort", file=sys.stderr)
        return 3

    pre = preflight()
    if a.preflight or a.online_ready or a.flash:
        if a.json or a.preflight:
            print(json.dumps(pre, ensure_ascii=False, indent=2))
        else:
            print("PREFLIGHT", pre["verdict"], "online=", pre["online"], "guard=", pre["guard_ok"])
    if not pre["guard_ok"]:
        print("BOARD_NOT_READY: no write performed", file=sys.stderr)
        return 2

    if a.flash or a.online_ready:
        # md_control69_flash.py 的 live 通道依赖 paramiko，仅 .venv-mjlab 有
        rc, out, err = run([MJLAB_PY, HERE + "/md_control69_flash.py", "--apply"], timeout=300)
        print(out or err)
        if rc != 0:
            print("FLASH_APPLY_FAILED rc=%d" % rc, file=sys.stderr)
            return rc
        print("NEXT (only after physical gate open): "
              "python %s/md_board_online_flash_all.py --restart --physical-gate-ok" % HERE)
        return 0

    if a.restart:
        if not a.physical_gate_ok:
            print("PHYSICAL_GATE_NOT_CONFIRMED: add --physical-gate-ok", file=sys.stderr)
            return 2
        rc, out, err = run([MJLAB_PY, HERE + "/md_control69_flash.py", "--restart",
                            "--physical-gate-ok"], timeout=300)
        print(out or err)
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
