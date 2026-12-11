#!/usr/bin/env python3
"""板侧只读探针：开源对照审计所需的三项现状（低电量/手柄重连/IMU 型号）。

零板写。抓：
1. /etc/robot/feetech-ft5/robotd.toml 的 [safety] 段原文 + voltage_adapt 相关行
2. systemd 里是否有 gamepad/pad 自动重连 timer/service
3. robot.health 的 battery EMA（v>0 = 曾读到）
4. [imu] 段配置（model/address/source）
"""
import json, os, re, subprocess

OUT = {}


def run(cmd):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return {"rc": p.returncode, "out": p.stdout[:4000], "err": p.stderr[:1000]}
    except Exception as e:
        return {"rc": -1, "out": "", "err": str(e)[:300]}


CFG = "/etc/robot/feetech-ft5/robotd.toml"
r = run(["cat", CFG])
OUT["robotd_toml_read"] = {"rc": r["rc"], "bytes": len(r["out"])}
txt = r["out"]
OUT["toml_head"] = txt[:600]              # 诊断：回传开头确认结构
OUT["toml_has_safety_word"] = "safety" in txt.lower()
OUT["toml_has_battery_word"] = "battery" in txt.lower()
# safety 段原文（到下一个 [section]）；板上 toml 用 ["safety"] 带引号键
m = re.search(r'\["?safety"?\](.*?)(?=\n\[|\Z)', txt, re.S)
OUT["safety_section"] = m.group(1).strip()[:2000] if m else None
OUT["battery_keys"] = {
    k: (re.search(r'^\s*"?#?\s*"?%s"?\s*=\s*(.+)$' % k, txt, re.M).group(1).strip()
        if re.search(r'^\s*"?#?\s*"?%s"?\s*=\s*(.+)$' % k, txt, re.M) else None)
    for k in ("battery_empty_shutdown", "voltage_adapt", "nominal_voltage", "action_scale")
}
# IMU 段
mi = re.search(r'\["?imu"?\](.*?)(?=\n\[|\Z)', txt, re.S)
OUT["imu_section"] = mi.group(1).strip()[:1000] if mi else None

# systemd timer/service 名里含 gamepad / pad / reconnect
OUT["gamepad_timers"] = run(["bash", "-lc",
    "systemctl list-units --all --no-pager --plain 2>/dev/null | grep -iE 'gamepad|pad.*reconnect|reconnect.*pad' || true"])
OUT["bluez_service"] = run(["bash", "-lc", "systemctl is-active bluetooth 2>/dev/null || true"])

# robot.health battery（只读 JSON-RPC via unix socket）
def rpc(sock_path, method):
    py = (
        "import socket,json;"
        "s=socket.socket(socket.AF_UNIX);s.settimeout(3);s.connect(%r);"
        "s.sendall((json.dumps({'jsonrpc':'2.0','id':1,'method':%r,'params':{}})+'\\n').encode());"
        "print(s.recv(65536).decode(errors='replace')[:4000])" % (sock_path, method)
    )
    return run(["python3", "-c", py])

OUT["health"] = rpc("/run/robotd.sock", "robot.health")
OUT["selftest"] = True
OUT["checks"] = 3

print(json.dumps(OUT, ensure_ascii=False))
