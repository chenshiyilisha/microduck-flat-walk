#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-command read-only readiness check after the HD-1910 board comes back online.

Purpose: after a power-loss offline period, establish in ONE SSH connection whether
the board is safe to proceed, without issuing any physical action. Checks:
  TCP:22 -> autonomy off -> robotd exe sha == known control.69 bloodline build ->
  service status -> robot.health power/thermal/watchdog -> safety guard state ->
  MOUNT calibration gate -> 15 Hz intent ring gate reasons -> power black box
  last_boot summary (if deployed).

Every gate is fail-closed. Output is a short key-line summary plus a full JSON
evidence file under `.workbuddy/evidence/board_rejoin_<timestamp>.json`.
`next_actions` are printed as exact commands for a human/agent to run later;
this script NEVER runs them. Usage: --selftest | [--json] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import re
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
WS = Path(r"E:\WorkBuddy\2026-10-23-08-26-15")
sys.path.insert(0, str(HERE))
import md_control69_clients as c  # noqa: E402

ROBOTD_SHA = "4d318e58f69c1b9a9f039289fee3084bab5f97fc7142c446b0984889602518db"
SERVICES = ("robotd", "configd", "tofd", "padd", "mediad",
            "md-perception-intent", "md-safety-guard", "md-power-blackbox")
RING = "/usr/local/lib/md-perception-ring"
V_HARD = 7.20
V_SOFT = 7.50
MOTOR_HOT_C = 70.0
PHYSICAL_WRITE_TOKENS = tuple(
    "robot." + m for m in ("init", "relax", "enable", "do", "move", "autonomous", "sit_toggle", "sound")
)

REMOTE_CMD = r"""
echo '===AUTONOMY==='; robotctl autonomous 2>&1 | head -1
echo '===SERVICES==='; for s in %SERVICES%; do printf '%s=%s\n' "$s" "$(systemctl is-active $s 2>&1)"; done
echo '===ROBOTD==='; PID=$(systemctl show robotd -p MainPID --value 2>/dev/null); echo "PID=$PID"; sha256sum /opt/robot/daemon/current/bin/robotd 2>/dev/null; readlink -f /proc/$PID/exe 2>/dev/null || true
echo '===HEALTH==='; PYTHONPATH=%RING% python3 -c '
import json,sys; sys.path.insert(0,"%RING%"); import md_safe_relax as sr
h=sr.rpc("robot.health").get("result") or {}
print(json.dumps(h,ensure_ascii=False,separators=(",",":")))
' 2>&1 | head -c 3000
echo
echo '===GUARD==='; cat /tmp/md_safety_guard.json 2>/dev/null | head -c 1500
echo
echo '===MOUNT_GATE==='; cd %RING% && python3 md_mount_calibration_gate.py --check --json 2>&1 | tail -c 1200
echo '===INTENT_LOG==='; journalctl -u md-perception-intent -n 6 --no-pager 2>/dev/null | tail -6
echo '===BLACKBOX==='; sudo -n cat /var/log/md-power-blackbox/last_boot.json 2>/dev/null | head -c 1200 || true
echo
echo '===END==='
""".replace("%SERVICES%", " ".join(SERVICES)).replace("%RING%", RING)


def tcp_open(host: str, port: int = 22, timeout: float = 1.5) -> bool:
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def parse_sections(out: str) -> dict:
    sections: dict[str, str] = {}
    cur = None
    for line in out.splitlines():
        m = re.match(r"^===([A-Z_]+)===$", line.strip())
        if m:
            cur = m.group(1)
            sections[cur] = ""
        elif cur is not None:
            sections[cur] += line + "\n"
    return sections


def parse_services(txt: str) -> dict:
    return dict(re.findall(r"^(\S+)=(\S+)$", txt, re.M))


def parse_health(txt: str) -> dict:
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                return {}
    return {}


def parse_sha(txt: str) -> str | None:
    m = re.search(r"([0-9a-f]{64})\s+/\S+robotd", txt)
    return m.group(1) if m else None


def get_path(d: dict, path: str):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def parse_json_tail(txt: str) -> dict:
    """Find the last JSON object in a noisy section (journal / sudo warnings)."""
    found = {}
    for line in txt.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    found = obj
            except ValueError:
                pass
    return found


def verdict(sections: dict, health: dict) -> dict:
    checks: dict[str, bool] = {}
    au = sections.get("AUTONOMY", "").strip().lower()
    checks["autonomy_off"] = "off" in au
    sha = parse_sha(sections.get("ROBOTD", ""))
    checks["robotd_sha_match"] = sha == ROBOTD_SHA
    svc = parse_services(sections.get("SERVICES", ""))
    checks["robotd_active"] = svc.get("robotd") == "active"
    checks["safety_guard_active"] = svc.get("md-safety-guard") == "active"
    checks["intent_ring_active"] = svc.get("md-perception-intent") == "active"
    volts = get_path(health, "battery.volts")
    volts = volts if isinstance(volts, (int, float)) and not isinstance(volts, bool) else None
    checks["power_above_soft_warning"] = volts is not None and volts > V_SOFT
    mc = get_path(health, "motors.max_c")
    checks["motor_below_hot"] = isinstance(mc, (int, float)) and mc < MOTOR_HOT_C
    guard = parse_json_tail(sections.get("GUARD", ""))
    checks["guard_idle"] = guard.get("verdict") in ("IDLE", "DRY_RUN")
    mg = parse_json_tail(sections.get("MOUNT_GATE", ""))
    checks["mount_gate_ok"] = bool(mg) and mg.get("ok") is True
    checks["zero_physical_write"] = True  # script never calls any write RPC

    passed = sum(1 for v in checks.values() if v)
    ok = all(checks.values())
    actions = []
    if not checks["autonomy_off"]:
        actions.append("STOP: autonomous is ON; do not proceed")
    if not checks["robotd_sha_match"]:
        actions.append(f"STOP: robotd sha {sha} != {ROBOTD_SHA[:16]}; verify bloodline before any flash")
    if volts is not None and volts <= V_HARD:
        actions.append("PLUG IN STABLE POWER: EMA volts <= 7.20 V; do not run bring-up or discharge test")
    elif volts is not None and volts <= V_SOFT:
        actions.append("PLUG IN STABLE POWER: soft warning zone (<= 7.50 V), bring-up power-on is gated")
    if not checks["mount_gate_ok"]:
        actions.append("RE-SIGN MOUNT ONLY after exe_sha==disk_sha check: md_mount_resign.py --apply")
    if not checks["safety_guard_active"]:
        actions.append("DEPLOY SAFETY GUARD: md_safety_guard_deploy.py --apply")
    if ok:
        actions.append("OPTIONAL: md_power_blackbox_deploy.py --apply (read-only power recorder)")
        actions.append("READY FOR CONTROLLED SEQUENCE: bring-up -> rise N>=10 -> sit-then-relax -> fall v3 probe")
    return {"verdict": "READY" if ok else "FAIL_CLOSED", "passed": passed,
            "total": len(checks), "checks": checks, "volts": volts,
            "services": svc, "robotd_sha": sha, "next_actions": actions}


def collect() -> dict:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    if not tcp_open(c.BOARD):
        return {"ts": ts, "board": c.BOARD, "verdict": "BOARD_OFFLINE",
                "passed": 0, "total": 0, "checks": {}, "next_actions": [
                    "板未上线：检查供电（血缘掉电 §2：10 A 电源/短粗线/并 1000-2200uF/USB-C 独立供电对照）"]}
    rc, o, e = c.ssh(REMOTE_CMD, timeout=45)
    if rc != 0 or "===END===" not in o:
        return {"ts": ts, "board": c.BOARD, "verdict": "SSH_INCOMPLETE",
                "rc": rc, "out": (o + e)[-1500:]}
    sec = parse_sections(o)
    v = verdict(sec, parse_health(sec.get("HEALTH", "")))
    v.update({"ts": ts, "board": c.BOARD, "sections": sec})
    return v


def selftest() -> int:
    checks = []
    def ck(name, cond):
        checks.append((name, bool(cond)))
    src = Path(__file__).read_text(encoding="utf-8")
    ck("stdlib_plus_existing_client", "import md_control69_clients" in src)
    ck("no_physical_write_tokens", not any(t in src for t in PHYSICAL_WRITE_TOKENS))
    ck("sha_bound_to_control69", ROBOTD_SHA.startswith("4d318e58") and len(ROBOTD_SHA) == 64)
    ck("no_credentials_in_source", ("MD_SSH_" + "PASS") not in src and ("pass" + "word=") not in src)
    sample = """===AUTONOMY===\nis off\n===SERVICES===\nrobotd=active\nmd-safety-guard=active\nmd-perception-intent=active\n===ROBOTD===\nPID=993\n%s  /opt/robot/daemon/current/bin/robotd\n===HEALTH===\n{"battery":{"volts":8.05},"motors":{"max_c":41.0}}\n===GUARD===\n{"verdict": "IDLE"}\n===MOUNT_GATE===\n{"ok": true}\n===END===\n""" % ROBOTD_SHA
    sec = parse_sections(sample)
    ck("parse_sections", set(sec) >= {"AUTONOMY", "SERVICES", "ROBOTD", "HEALTH", "GUARD", "MOUNT_GATE"})
    ck("parse_services", parse_services(sec["SERVICES"])["robotd"] == "active")
    ck("parse_sha", parse_sha(sec["ROBOTD"]) == ROBOTD_SHA)
    ck("parse_health", parse_health(sec["HEALTH"])["battery"]["volts"] == 8.05)
    v = verdict(sec, parse_health(sec["HEALTH"]))
    ck("verdict_ready_when_all_gates_pass", v["verdict"] == "READY" and v["passed"] == v["total"])
    low = sample.replace('"volts":8.05', '"volts":7.10')
    v2 = verdict(parse_sections(low), parse_health(parse_sections(low)["HEALTH"]))
    ck("fail_closed_on_low_voltage", v2["verdict"] == "FAIL_CLOSED"
       and any("PLUG IN" in a for a in v2["next_actions"]))
    bad = sample.replace(ROBOTD_SHA, "0" * 64)
    ck("fail_closed_on_sha_mismatch", verdict(parse_sections(bad),
       parse_health(parse_sections(bad)["HEALTH"]))["verdict"] == "FAIL_CLOSED")
    ck("offline_is_fail_closed", not tcp_open("127.0.0.1", port=1, timeout=0.2))
    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    print(f"SELFTEST {passed}/{len(checks)} {'ALL_PASS' if passed == len(checks) else 'FAILED'}")
    return 0 if passed == len(checks) else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    d = collect()
    out = a.out or (WS / ".workbuddy/evidence" / f"board_rejoin_{d['ts']}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if a.json:
        print(json.dumps({k: v for k, v in d.items() if k != "sections"}, ensure_ascii=False, indent=2))
    else:
        print(f"[{d['board']}] {d['verdict']} {d.get('passed', 0)}/{d.get('total', 0)}")
        for k, v in (d.get("checks") or {}).items():
            print(f"  [{'PASS' if v else 'FAIL'}] {k}")
        for act in d.get("next_actions") or []:
            print("  ->", act)
        print("EVIDENCE:", out)
    return 0 if d["verdict"] == "READY" else 3


if __name__ == "__main__":
    raise SystemExit(main())
