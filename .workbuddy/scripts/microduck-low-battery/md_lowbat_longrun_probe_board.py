#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：低电补丁刷入后的长期运行稳定性。

不同于 md_lowbat_verify_board.py（只看 10 分钟窗的瞬时健康），本探针在更长的
journal 时间窗内验证：低电补丁没有误报、robotd 没有重启风暴、二进制没被覆盖、
控制环长期稳定。全部只读：不 intent、不上力、不碰 HOME/0x0B/寄存器。

判据判定为纯函数 longrun_verdict()，离线 selftest 带负对照（改坏任一输入必红）。
取不到的字段一律 None/UNVERIFIED，绝不因采集失败而翻绿。
"""
import hashlib
import json
import socket
import subprocess
import sys
import time

TARGET = "/opt/robot/fanhao/robotd"
SOCK = "/run/robotd.sock"
EXPECTED_SHA = "aeeb9abd53709cf6869dfbdbad5cfd10a1c488ac2a89316d90b84e1e7233de55"
EMIT_MARKER = "low battery warning: queued one alarm"
CLEAR_MARKER = "low battery warning cleared"
GATE_MARKER = "policy change replaces the network driving"
WINDOW = "90 minutes ago"


def run(cmd, timeout=60):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "rc": p.returncode, "out": p.stdout or "", "err": p.stderr or ""}
    except Exception as e:
        return {"cmd": cmd, "rc": -1, "out": "", "err": "%s: %s" % (type(e).__name__, e)}


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rpc(method, timeout=3):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method},
                            separators=(",", ":")) + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
        return json.loads(raw) if raw else {"status": "EMPTY_REPLY"}
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "detail": "%s: %s" % (type(e).__name__, str(e)[:160])}


def health_ok(reply):
    """JSON-RPC result 形状判定；传输错误/空回复/非 healthy 一律失败。"""
    if not isinstance(reply, dict) or reply.get("status") not in (None, "OK"):
        return False
    h = reply.get("result")
    if not isinstance(h, dict):
        return False
    bus = h.get("bus") or {}
    loop = h.get("control_loop") or {}
    return bool(h.get("healthy") and loop.get("ticks", 0) > 0
                and bus.get("consecutive_errors", 1) == 0)


def longrun_verdict(facts):
    """纯函数：全部判据显式列出，任何 UNVERIFIED 输入都不得翻绿。"""
    loop = facts.get("control_loop") or {}
    hz = loop.get("achieved_hz")
    hz_ok = isinstance(hz, (int, float)) and 40.0 <= hz <= 60.0
    ok = (facts.get("sha_match") is True
          and facts.get("strings_rc") == 0
          and facts.get("emit_marker") is True
          and facts.get("clear_marker") is True
          and facts.get("gate_marker") is True
          and facts.get("journal_rc") == 0
          and facts.get("low_battery_warn_hits") == 0
          and facts.get("nrestarts") == 0
          and facts.get("active_state") is True
          and facts.get("health_ok") is True
          and hz_ok)
    return "LONGRUN_OK" if ok else "LONGRUN_UNVERIFIED"


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    good_health = {"id": 1, "jsonrpc": "2.0", "result": {
        "healthy": True, "bus": {"consecutive_errors": 0},
        "control_loop": {"ticks": 991}}}
    ck("health_jsonrpc_shape", health_ok(good_health), True)
    ck("health_old_status_shape", health_ok({"status": "OK"}), False)
    ck("health_transport_error", health_ok({"status": "TRANSPORT_ERROR"}), False)
    ck("health_bus_errors", health_ok({"result": {"healthy": True,
        "bus": {"consecutive_errors": 3}, "control_loop": {"ticks": 10}}}), False)

    base = {"sha_match": True, "strings_rc": 0, "emit_marker": True,
            "clear_marker": True, "gate_marker": True, "journal_rc": 0,
            "low_battery_warn_hits": 0, "nrestarts": 0, "active_state": True,
            "health_ok": True, "control_loop": {"achieved_hz": 49.99}}
    ck("verdict_good", longrun_verdict(base), "LONGRUN_OK")
    negs = {
        "sha_drift": ("sha_match", False),
        "strings_fail": ("strings_rc", -1),
        "emit_missing": ("emit_marker", False),
        "clear_missing": ("clear_marker", False),
        "gate_missing": ("gate_marker", False),
        "journal_fail": ("journal_rc", 1),
        "false_alarm": ("low_battery_warn_hits", 2),
        "restart_storm": ("nrestarts", 3),
        "inactive": ("active_state", False),
        "health_bad": ("health_ok", False),
        "hz_none": ("control_loop", {}),
        "hz_out_of_band": ("control_loop", {"achieved_hz": 5.0}),
    }
    for name, (field, bad) in negs.items():
        mutated = dict(base)
        mutated[field] = bad
        ck("verdict_neg_" + name, longrun_verdict(mutated), "LONGRUN_UNVERIFIED")
    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = __import__("argparse").ArgumentParser(description=__doc__)
    ap.add_argument("--expected-sha", default=EXPECTED_SHA)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    installed_sha = sha(TARGET)
    s = run(["strings", TARGET])
    blob = s.get("out") or ""
    # 长窗 journal：从 WINDOW 到现在，抓低电误报与 error 量（error 仅观测不纳入判据）
    log = run(["journalctl", "-u", "robotd", "--since", WINDOW, "--no-pager"], timeout=90)
    text = log.get("out") or ""
    sysctl = run(["systemctl", "show", "robotd", "-p", "ActiveState", "-p", "NRestarts",
                  "-p", "ExecMainStartTimestamp"], timeout=30)
    sys_text = sysctl.get("out") or ""
    nrestarts = None
    for ln in sys_text.splitlines():
        if ln.startswith("NRestarts="):
            try:
                nrestarts = int(ln.split("=", 1)[1].strip())
            except ValueError:
                pass
    etimes = run(["bash", "-c",
                  "ps -eo comm,etimes | awk '$1==\"robotd\"{print $2; exit}'"], timeout=20)
    uptime_s = None
    try:
        uptime_s = int((etimes.get("out") or "").strip().splitlines()[0])
    except (ValueError, IndexError):
        pass
    health = rpc("robot.health")
    result = health.get("result") if isinstance(health, dict) else None
    loop = (result or {}).get("control_loop") or {}
    volt = (result or {}).get("battery") or {}
    facts = {
        "provenance": "LOW_BATTERY_FIRMWARE_LONGRUN_READONLY_PROBE",
        "captured_at_epoch": time.time(),
        "window": WINDOW,
        "target": TARGET,
        "expected_sha256": args.expected_sha,
        "sha256": installed_sha,
        "sha_match": installed_sha == args.expected_sha,
        "strings_rc": s["rc"],
        "emit_marker": EMIT_MARKER in blob,
        "clear_marker": CLEAR_MARKER in blob,
        "gate_marker": GATE_MARKER in blob,
        "journal_rc": log["rc"],
        "journal_lines": len(text.splitlines()),
        "low_battery_warn_hits": text.count("low battery warning"),
        "bus_error_hits_observed": text.count("no answer from the motor bus"),
        "nrestarts": nrestarts,
        "active_state": "ActiveState=active" in sys_text,
        "exec_main_start": next((ln.split("=", 1)[1] for ln in sys_text.splitlines()
                                 if ln.startswith("ExecMainStartTimestamp=")), None),
        "uptime_s": uptime_s,
        "control_loop": loop,
        "battery": volt,
        "health": health,
        "health_ok": health_ok(health),
        "systemctl_rc": sysctl["rc"],
    }
    facts["verdict"] = longrun_verdict(facts)
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
    return 0 if facts["verdict"] == "LONGRUN_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
