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

# control.69 bloodline builds on this board (fanhao robotd, NOT the legacy
# /opt/robot/daemon/current/bin/robotd). Error 139: never hardcode the old path.
ROBOTD_SHA = "35dea892f8a25604bdbec358e83c18bd59c5156f305e9beb2c6d75b074a11cd3"
KNOWN_ROBOTD_SHAS = frozenset({
    ROBOTD_SHA,
    "4d318e58f69c1b9a9f039289fee3084bab5f97fc7142c446b0984889602518db",
})
EXECSTART_PATH = "/opt/robot/fanhao/robotd"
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
echo '===ROBOTD==='; PID=$(systemctl show robotd -p MainPID --value 2>/dev/null); echo "PID=$PID"; ES=$(systemctl show robotd -p ExecStart --value 2>/dev/null); echo "EXECSTART=$(echo "$ES" | sed -n 's/.*path=\([^ ;}]*\).*/\1/p' | head -1)"; BIN=$(echo "$ES" | sed -n 's/.*path=\([^ ;}]*\).*/\1/p' | head -1); sha256sum "$BIN" 2>/dev/null | sed 's/^/DISK_SHA=/'; echo "EXE_LINK=$(readlink -f /proc/$PID/exe 2>/dev/null || true)"
echo '===HEALTH==='; PYTHONPATH=%RING% python3 -c '
import json,sys; sys.path.insert(0,"%RING%"); import md_safe_relax as sr
h=sr.rpc("robot.health").get("result") or {}
print(json.dumps(h,ensure_ascii=False,separators=(",",":")))
' 2>&1 | head -c 3000
echo
echo '===GUARD==='; python3 -c 'import json;d=json.load(open("/tmp/md_safety_guard.json"));print(json.dumps({"verdict":d.get("verdict"),"soft_warning":d.get("soft_warning"),"degrade":d.get("degrade"),"health":d.get("health")}))' 2>&1 | head -c 1000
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


def parse_sha(txt: str, label: str = "") -> str | None:
    if label:
        m = re.search(rf"^{label}=([0-9a-f]{{64}})\b", txt, re.M)
        return m.group(1).lower() if m else None
    m = re.search(r"([0-9a-f]{64})\s+/\S+robotd", txt)
    return m.group(1).lower() if m else None


def parse_execstart(txt: str) -> str | None:
    m = re.search(r"^EXECSTART=(\S+)", txt, re.M)
    return m.group(1) if m else None


def get_path(d: dict, path: str):
    cur = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def parse_json_tail(txt: str) -> dict:
    """Find the last JSON object in a noisy section (multiline file OR journal lines).

    Error 140: a line-by-line `startswith("{")` parser silently returns {} for
    pretty-printed multi-line JSON (e.g. /tmp/md_safety_guard.json), producing
    false FAIL_CLOSED. Use raw_decode over the whole section instead.
    """
    found = {}
    dec = json.JSONDecoder()
    pos = 0
    while True:
        i = (txt or "").find("{", pos)
        if i < 0:
            break
        try:
            obj, end = dec.raw_decode(txt, i)
            if isinstance(obj, dict):
                found = obj
            pos = end
        except ValueError:
            pos = i + 1
    return found


def verdict(sections: dict, health: dict) -> dict:
    checks: dict[str, bool] = {}
    au = sections.get("AUTONOMY", "").strip().lower()
    checks["autonomy_off"] = "off" in au
    rt = sections.get("ROBOTD", "")
    exe_sha = parse_sha(rt, "EXE_SHA")
    disk_sha = parse_sha(rt, "DISK_SHA") or parse_sha(rt)
    sha = exe_sha or disk_sha
    checks["robotd_execstart_ok"] = parse_execstart(rt) == EXECSTART_PATH
    checks["robotd_exe_eq_disk"] = bool(exe_sha and disk_sha and exe_sha == disk_sha)
    checks["robotd_sha_match"] = sha in KNOWN_ROBOTD_SHAS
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
    ilog = sections.get("INTENT_LOG", "")
    checks["intent_mount_uncalibrated_absent"] = bool(ilog) and "head_imu_MOUNT_uncalibrated" not in ilog
    checks["zero_physical_write"] = True  # script never calls any write RPC

    passed = sum(1 for v in checks.values() if v)
    ok = all(checks.values())
    actions = []
    if not checks["autonomy_off"]:
        actions.append("STOP: autonomous is ON; do not proceed")
    if not checks["robotd_execstart_ok"]:
        actions.append(f"STOP: ExecStart != {EXECSTART_PATH}; wrong daemon bloodline (error 139)")
    if not checks["robotd_exe_eq_disk"]:
        actions.append("STOP: /proc/<pid>/exe sha != disk sha (error 73 old-inode risk); no MOUNT resign/flash")
    if not checks["robotd_sha_match"]:
        actions.append(f"STOP: robotd sha {sha} not in known control.69 bloodline set; verify before any flash")
    if volts is not None and volts <= V_HARD:
        actions.append("PLUG IN STABLE POWER: EMA volts <= 7.20 V; do not run bring-up or discharge test")
    elif volts is not None and volts <= V_SOFT:
        actions.append("PLUG IN STABLE POWER: soft warning zone (<= 7.50 V), bring-up power-on is gated")
    if not checks["mount_gate_ok"]:
        actions.append("RE-SIGN MOUNT ONLY after exe_sha==disk_sha check: md_mount_resign.py --apply")
    if not checks["safety_guard_active"]:
        actions.append("DEPLOY SAFETY GUARD: md_safety_guard_deploy.py --apply")
    if not checks["intent_mount_uncalibrated_absent"]:
        actions.append("RESTART INTENT RING WITH SUDO: systemctl restart md-perception-intent.service "
                       "(error 100: gate re-signed but cached MOUNT_uncalibrated remains)")
    if ok:
        if svc.get("md-power-blackbox") != "active":
            actions.append("OPTIONAL: md_power_blackbox_deploy.py --apply (read-only power recorder)")
        actions.append("READY FOR CONTROLLED SEQUENCE: bring-up -> sit-then-relax -> fall v3 probe")
    return {"verdict": "READY" if ok else "FAIL_CLOSED", "passed": passed,
            "total": len(checks), "checks": checks, "volts": volts,
            "services": svc, "robotd_sha": sha, "robotd_exe_sha": exe_sha,
            "robotd_disk_sha": disk_sha, "robotd_execstart": parse_execstart(rt),
            "next_actions": actions}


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
    # /proc/<pid>/exe is root-owned; elevate ONLY this read (error 73/139).
    rc2, o2, _ = c.sudo_sh(
        'P=$(systemctl show robotd -p MainPID --value); '
        'sha256sum /proc/$P/exe 2>/dev/null | sed "s/^/EXE_SHA=/"; '
        'echo "EXE_LINK=$(readlink -f /proc/$P/exe 2>/dev/null)"', timeout=30)
    if rc2 == 0 and "EXE_SHA=" in o2:
        sec["ROBOTD"] += o2.strip() + "\n"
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
    ck("sha_bound_to_control69", ROBOTD_SHA.startswith("35dea892") and len(ROBOTD_SHA) == 64
       and all(len(s) == 64 for s in KNOWN_ROBOTD_SHAS))
    ck("execstart_is_fanhao_robotd", EXECSTART_PATH == "/opt/robot/fanhao/robotd"
       and "/opt/robot/daemon/current/bin/robotd" not in REMOTE_CMD)
    ck("no_credentials_in_source", ("MD_SSH_" + "PASS") not in src and ("pass" + "word=") not in src)
    sample = """===AUTONOMY===\nis off\n===SERVICES===\nrobotd=active\nmd-safety-guard=active\nmd-perception-intent=active\n===ROBOTD===\nPID=1037\nEXECSTART=/opt/robot/fanhao/robotd\nDISK_SHA=%s  /opt/robot/fanhao/robotd\nEXE_SHA=%s  /proc/1037/exe\nEXE_LINK=/opt/robot/fanhao/robotd\n===HEALTH===\n{"battery":{"volts":8.05},"motors":{"max_c":41.0}}\n===GUARD===\n{"verdict": "IDLE"}\n===MOUNT_GATE===\n{"ok": true}\n===INTENT_LOG===\n{"verdict":"GATE_BLOCKED","reasons":["autonomous=false"]}\n===END===\n""" % (ROBOTD_SHA, ROBOTD_SHA)
    sec = parse_sections(sample)
    ck("parse_sections", set(sec) >= {"AUTONOMY", "SERVICES", "ROBOTD", "HEALTH", "GUARD", "MOUNT_GATE"})
    ck("parse_services", parse_services(sec["SERVICES"])["robotd"] == "active")
    ck("parse_sha", parse_sha(sec["ROBOTD"], "EXE_SHA") == ROBOTD_SHA
       and parse_execstart(sec["ROBOTD"]) == EXECSTART_PATH)
    ck("parse_health", parse_health(sec["HEALTH"])["battery"]["volts"] == 8.05)
    v = verdict(sec, parse_health(sec["HEALTH"]))
    ck("verdict_ready_when_all_gates_pass", v["verdict"] == "READY" and v["passed"] == v["total"])
    low = sample.replace('"volts":8.05', '"volts":7.10')
    v2 = verdict(parse_sections(low), parse_health(parse_sections(low)["HEALTH"]))
    ck("fail_closed_on_low_voltage", v2["verdict"] == "FAIL_CLOSED"
       and any("PLUG IN" in a for a in v2["next_actions"]))
    bad = sample.replace("EXE_SHA=" + ROBOTD_SHA, "EXE_SHA=" + "0" * 64)
    ck("fail_closed_on_sha_mismatch", verdict(parse_sections(bad),
       parse_health(parse_sections(bad)["HEALTH"]))["verdict"] == "FAIL_CLOSED")
    wrong_path = sample.replace("EXECSTART=/opt/robot/fanhao/robotd",
                                "EXECSTART=/opt/robot/daemon/current/bin/robotd")
    v3 = verdict(parse_sections(wrong_path), parse_health(parse_sections(wrong_path)["HEALTH"]))
    ck("error139_fail_closed_legacy_execstart", not v3["checks"]["robotd_execstart_ok"]
       and v3["verdict"] == "FAIL_CLOSED")
    stale = sample.replace("EXE_SHA=" + ROBOTD_SHA, "EXE_SHA=" + "1" * 64)
    v4 = verdict(parse_sections(stale), parse_health(parse_sections(stale)["HEALTH"]))
    ck("error73_fail_closed_exe_ne_disk", not v4["checks"]["robotd_exe_eq_disk"]
       and v4["verdict"] == "FAIL_CLOSED")
    ck("error140_parse_multiline_json",
       parse_json_tail('{\n  "verdict": "IDLE",\n  "guards": {}\n}\n')["verdict"] == "IDLE")
    stale_intent = sample.replace('"autonomous=false"', '"head_imu_MOUNT_uncalibrated"')
    v5 = verdict(parse_sections(stale_intent), parse_health(parse_sections(stale_intent)["HEALTH"]))
    ck("error100_fail_closed_stale_intent_log", not v5["checks"]["intent_mount_uncalibrated_absent"]
       and v5["verdict"] == "FAIL_CLOSED"
       and any("RESTART INTENT RING" in a for a in v5["next_actions"]))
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
