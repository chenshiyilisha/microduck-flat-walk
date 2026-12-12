#!/usr/bin/env python3
"""刷后只读核验：二进制指纹、补丁字符串、低电误报、当前控制状态。

判据必须形状正确：robot.health 的返回值是 JSON-RPC 对象 {id,jsonrpc,result}，
status 在外层 runner wrapper 里，旧版 health.get("status") == "OK" 永远为假。
"""
import argparse
import hashlib
import json
import socket
import subprocess
import sys
import time

TARGET = "/opt/robot/fanhao/robotd"
SOCK = "/run/robotd.sock"
EXPECTED_SHA = "aeeb9abd53709cf6869dfbdbad5cfd10a1c488ac2a89316d90b84e1e7233de55"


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
    """JSON-RPC result 形状判定；TRANSPORT_ERROR / 空回复 / 非 healthy 一律失败。"""
    if not isinstance(reply, dict) or reply.get("status") not in (None, "OK"):
        return False
    h = reply.get("result")
    if not isinstance(h, dict):
        return False
    bus = h.get("bus") or {}
    loop = h.get("control_loop") or {}
    return bool(h.get("healthy") and loop.get("ticks", 0) > 0
                and bus.get("consecutive_errors", 1) == 0)


def postflash_verdict(facts):
    """所有判据显式列出：任何 UNVERIFIED 输入都不得翻绿。"""
    ok = (facts.get("sha_match") is True
          and facts.get("strings_rc") == 0
          and facts.get("low_battery_emit_marker") is True
          and facts.get("low_battery_clear_marker") is True
          and facts.get("gate_marker") is True
          and facts.get("journal_rc") == 0
          and facts.get("recent_low_battery_log_hits") == 0
          and facts.get("systemctl_active") is True
          and facts.get("health_ok") is True)
    return "POSTFLASH_OK" if ok else "POSTFLASH_UNVERIFIED"


def selftest():
    """离线负对照：坏形状、错误 sha、日志读取失败、误报都必须不翻绿。"""
    checks = []
    good_health = {"id": 1, "jsonrpc": "2.0", "result": {
        "healthy": True, "bus": {"consecutive_errors": 0},
        "control_loop": {"ticks": 991}}}
    base = {"sha_match": True, "strings_rc": 0,
            "low_battery_emit_marker": True, "low_battery_clear_marker": True,
            "gate_marker": True, "journal_rc": 0, "recent_low_battery_log_hits": 0,
            "systemctl_active": True, "health_ok": True}

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    ck("health_jsonrpc_shape", health_ok(good_health), True)
    ck("health_old_status_shape", health_ok({"status": "OK"}), False)
    ck("health_transport_error", health_ok({"status": "TRANSPORT_ERROR"}), False)
    ck("health_not_healthy", health_ok({"result": {"healthy": False,
        "bus": {"consecutive_errors": 0}, "control_loop": {"ticks": 10}}}), False)
    ck("health_bus_errors", health_ok({"result": {"healthy": True,
        "bus": {"consecutive_errors": 2}, "control_loop": {"ticks": 10}}}), False)
    ck("health_zero_ticks", health_ok({"result": {"healthy": True,
        "bus": {"consecutive_errors": 0}, "control_loop": {"ticks": 0}}}), False)
    ck("verdict_good", postflash_verdict(base), "POSTFLASH_OK")
    for field, bad in (("sha_match", False), ("strings_rc", -1),
                       ("low_battery_emit_marker", False), ("gate_marker", False),
                       ("journal_rc", 1), ("recent_low_battery_log_hits", 1),
                       ("systemctl_active", False), ("health_ok", False)):
        mutated = dict(base)
        mutated[field] = bad
        ck("verdict_neg_" + field, postflash_verdict(mutated), "POSTFLASH_UNVERIFIED")
    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--expected-sha", default=EXPECTED_SHA)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    s = run(["strings", TARGET])
    blob = s.get("out") or ""
    log = run(["journalctl", "-u", "robotd", "--since", "10 minutes ago", "--no-pager"])
    text = log.get("out") or ""
    health = rpc("robot.health")
    policies = rpc("robot.policies")
    sysctl = run(["systemctl", "show", "robotd", "-p", "ExecStart", "-p", "ActiveState"])
    installed_sha = sha(TARGET)
    result = {
        "provenance": "LOW_BATTERY_FIRMWARE_POSTFLASH_VERIFY",
        "captured_at_epoch": time.time(),
        "target": TARGET,
        "expected_sha256": args.expected_sha,
        "sha256": installed_sha,
        "sha_match": installed_sha == args.expected_sha,
        "strings_rc": s["rc"],
        "low_battery_emit_marker": "low battery warning: queued one alarm" in blob,
        "low_battery_clear_marker": "low battery warning cleared" in blob,
        "gate_marker": "policy change replaces the network driving" in blob,
        "recent_low_battery_log_hits": text.count("low battery warning"),
        "journal_rc": log["rc"],
        "health": health,
        "health_ok": health_ok(health),
        "policies": policies,
        "systemctl_rc": sysctl["rc"],
        "systemctl": sysctl.get("out", "").strip(),
        "systemctl_active": "ActiveState=active" in (sysctl.get("out") or ""),
    }
    result["verdict"] = postflash_verdict(result)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["verdict"] == "POSTFLASH_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
