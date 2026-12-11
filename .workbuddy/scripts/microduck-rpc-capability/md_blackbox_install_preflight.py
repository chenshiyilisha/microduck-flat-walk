#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""黑匣子安装前置只读核查：robotctl/python3 路径、目录可建性、现有 unit 冲突、当前健康。
安装脚本本文件不装任何东西；只收集。"""
import json, socket, subprocess, time

def run(argv, timeout=15):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        return {"rc": p.returncode, "out": p.stdout.strip()[:1200], "err": p.stderr.strip()[:400]}
    except Exception as exc:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(exc).__name__, exc)}

def main():
    r = {"provenance": "BLACKBOX_INSTALL_PREFLIGHT_READONLY", "captured_at_epoch": time.time(),
         "note": "read-only; no install/enable/config change"}
    r["which_robotctl"] = run(["bash", "-lc", "which robotctl 2>&1; ls -l $(which robotctl 2>/dev/null) 2>&1 | head -2"])
    r["radxa_robotctl"] = run(["runuser", "-u", "radxa", "--", "bash", "-lc",
                               "which robotctl 2>&1; command -v python3 2>&1"])
    r["robotctl_health"] = run(["robotctl", "health", "--json"], 20)
    r["dirs"] = run(["bash", "-lc",
        "ls -ld /home/radxa /home/radxa/tools /home/radxa/r17 /home/radxa/r17/rec 2>&1"])
    r["unit_conflict"] = run(["bash", "-lc",
        "ls -l /etc/systemd/system/duck-*.service 2>&1 | head"])
    # 健康
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(6)
        s.connect("/run/robotd.sock")
        s.sendall(b'{"jsonrpc":"2.0","id":1,"method":"robot.health","params":{}}\n')
        h = json.loads(s.makefile("rb").readline().decode("utf-8", "replace"))["result"]
        s.close()
        r["health"] = {"healthy": h.get("healthy"), "volts": (h.get("battery") or {}).get("volts"),
                       "ticks": (h.get("control_loop") or {}).get("ticks")}
    except Exception as exc:
        r["health"] = {"error": "%s: %s" % (type(exc).__name__, exc)}
    print(json.dumps(r, ensure_ascii=False, sort_keys=True))

if __name__ == "__main__":
    main()
