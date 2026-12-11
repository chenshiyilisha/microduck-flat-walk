#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫码配网常驻守护：维持状态机 + 受权限保护的显式触发入口。

安全边界（一手 md_wifi_qr_state.py:148 arm()）：
- 不自动扫码；只有收到 {"cmd":"scan"} 才调用 scan_once()（内部 arm() 再判门控）。
- 已连上 / 自愈中 / 窗口未过期 / 退避中一律被状态机拒绝，不取帧不连接。
- 触发 socket 走文件系统权限（/run/wifi-qr/scan.sock 0600 owner btd），nobody 连不上。
- 回包绝不携带密码字段。

用法：
  python md_wifi_qr_daemon.py                 # 常驻（由 systemd 以 btd 用户启动）
  python md_wifi_qr_daemon.py --selftest      # 离线判据（含负对照）
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import sys

SOCK = "/run/wifi-qr/scan.sock"


def handle_request(req, runner):
    """纯函数：一条触发请求 → 响应 dict。不接触 socket，便于离线负对照。"""
    # 精确字段集：多余字段一律拒（对齐固件 deny_unknown_fields 纪律，防注入）
    if not isinstance(req, dict) or req.get("cmd") != "scan" or set(req) != {"cmd"}:
        return {"accepted": False, "reason": "bad_command"}
    report = runner.scan_once()
    # 白名单回包：ssid/auth/state/action 可回显，password 等凭据一律不回
    return {
        "accepted": True,
        "action": report.get("action"),
        "reason": report.get("reason"),
        "ssid": report.get("ssid"),
        "phase": (report.get("state") or {}).get("phase"),
        "password": None,
    }


def serve(sock_path=SOCK):
    import md_wifi_qr_run as run_mod
    runner = run_mod.Runner()
    snap = runner.start()
    print(json.dumps({"event": "daemon_start", "phase": snap.get("phase")}), flush=True)

    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        parent = os.path.dirname(sock_path)
        os.makedirs(parent, exist_ok=True)
        if os.path.exists(sock_path):
            os.unlink(sock_path)
        listener.bind(sock_path)
        os.chmod(sock_path, 0o600)
        listener.listen(4)
        listener.settimeout(runner.cfg.status_poll_seconds)
        while True:
            runner.tick()
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(5)
                try:
                    line = conn.makefile("r").readline()
                    req = json.loads(line) if line else {}
                    resp = handle_request(req, runner)
                except Exception as e:
                    resp = {"accepted": False, "reason": "request_error:%s" % type(e).__name__}
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode())
    finally:
        listener.close()
        try:
            os.unlink(sock_path)
        except OSError:
            pass


def _selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    class FakeRunner:
        def __init__(self, report):
            self.report = report
            self.calls = 0

        def scan_once(self):
            self.calls += 1
            return self.report

    good = FakeRunner({"action": "submitted", "ssid": "Home-5G",
                       "state": {"phase": "CONNECTING"}, "password": "s3cret"})
    r = handle_request({"cmd": "scan"}, good)
    ck("scan_called", good.calls == 1)
    ck("accepted", r["accepted"] is True)
    ck("phase", r["phase"] == "CONNECTING")
    ck("no_password", "s3cret" not in json.dumps(r) and r["password"] is None)

    bad = FakeRunner({"action": "submitted", "ssid": "Home-5G"})
    rb = handle_request({"cmd": "scan", "extra": 1}, bad)
    ck("bad_command", rb["accepted"] is False and bad.calls == 0)
    rb = handle_request({"cmd": "reboot"}, bad)
    ck("wrong_command", rb["accepted"] is False and bad.calls == 0)
    rb = handle_request(None, bad)
    ck("non_dict", rb["accepted"] is False and bad.calls == 0)

    # 已连上被状态机拒绝时，回包只反映拒绝，不把状态里的任何凭据带出来
    denied = FakeRunner({"action": "rejected", "reason": "already_connected",
                         "state": {"phase": "CONNECTED", "password": "leak"}})
    rd = handle_request({"cmd": "scan"}, denied)
    ck("denied_reason", rd["reason"] == "already_connected")
    ck("denied_no_leak", "leak" not in json.dumps(rd))

    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d" % (passed, len(checks)))
    return 0 if passed == len(checks) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--socket", default=SOCK)
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    serve(args.socket)
    return 0


if __name__ == "__main__":
    sys.exit(main())
