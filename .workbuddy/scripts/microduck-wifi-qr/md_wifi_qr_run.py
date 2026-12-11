#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主流程编排：取帧 → 解码 → 解析 → 状态机门控 → net.connect。

物理在场 + 显式授权：只有 arm() 成功 opened 一次性窗口后，扫到的二维码才会提交；
已连上 / NM 正在自愈 / 窗口过期 / 退避中 一律不提交（见 md_wifi_qr_state.py）。

本文件只编排，不自己实现协议/解码/解析（分别在其三个模块）。

用法：
  python md_wifi_qr_run.py --selftest          # 全链路真跑对拍（含负对照）
  python md_wifi_qr_run.py --once              # 板子上跑一次：先查状态，已连则退出
  python md_wifi_qr_run.py --scan-once         # 板子上：arm 后取一帧扫一次并提交
  python md_wifi_qr_run.py --status            # 只读 net.status
"""
from __future__ import annotations

import argparse
import json
import sys

import md_wifi_qr_decode as dec
import md_wifi_qr_ipc as ipc
import md_wifi_qr_parse as par
import md_wifi_qr_state as state


class Runner:
    def __init__(self, *, media_socket: str = ipc.MEDIA_SOCKET,
                 config_socket: str = ipc.CONFIG_SOCKET,
                 cfg: state.Config | None = None,
                 clock=None):
        self.media_socket = media_socket
        self.config_socket = config_socket
        self.cfg = cfg or state.Config()
        self.net = state.Provisioner(
            self.cfg,
            lambda: ipc.net_status(config_socket),
            lambda ssid, psk: ipc.net_connect(ssid, psk, path=config_socket),
            clock=clock or state.time.monotonic,
        )

    def status(self) -> dict:
        return ipc.net_status(self.config_socket)

    def start(self) -> dict:
        self.net.start()
        return self.net.snapshot()

    def tick(self) -> dict:
        self.net.tick()
        return self.net.snapshot()

    def scan_once(self) -> dict:
        """arm → 取一帧 → 解码 → 解析 → 提交。返回报告（不含口令）。"""
        now = self.net.clock()
        if not self.net.arm(now):
            return {"action": "rejected", "reason": self.net.st.last_error or "not_armed",
                    "state": self.net.snapshot()}
        try:
            frame = ipc.fetch_frame(self.media_socket)
            payload = dec.decode_uyvy(frame.data, frame.width, frame.height, frame.rotate)
        except (ipc.IpcError, ValueError) as e:
            self.net.st.last_error = f"capture_error:{e}"
            return {"action": "capture_failed", "reason": str(e), "state": self.net.snapshot()}
        if payload is None:
            return {"action": "no_qr", "state": self.net.snapshot()}
        try:
            creds = par.parse_wifi_qr(payload)
        except par.ParseError as e:
            # 非 WIFI 载荷：忽略，不进任何执行路径（不泄漏载荷内容）
            return {"action": "ignored_payload", "reason": e.reason, "state": self.net.snapshot()}
        self.net.submit_qr(creds, self.net.clock())
        snap = self.net.snapshot()
        return {
            "action": "submitted",
            "ssid": creds["ssid"],        # SSID 可回显，口令绝不回显
            "auth": creds["auth"],
            "state": snap,
        }

    def once(self) -> dict:
        """板子上一次性入口：先看是否连上/自愈中，不做扫码。"""
        return self.start()


# ---------------------------------------------------------------- selftest
def _selftest() -> int:
    import os
    import tempfile

    checks: list[tuple[str, bool]] = []

    def ok(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    # 用假 IPC server 起真 TCP 字节流；生成真 QR → UYVY 帧喂给 media server
    WIFI_PAYLOAD = "WIFI:T:WPA;S:Office-5G;P:s3cret;;"
    gray = dec.encode_payload_to_gray(WIFI_PAYLOAD, size=480)
    uyvy, w, h = dec.gray_to_uyvy(gray)  # 可能奇数宽裁剪，实际以 w*h 为准

    status_holder = {"state": "disconnected", "ssid": None, "ip4": None}
    connected = {"ssid": None, "psk": None, "calls": 0}

    def make_media_handler(payload_bytes: bytes, width: int, height: int, rotate: int):
        def h(f, w_):
            f.readline()
            w_.write(b'{"jsonrpc":"2.0","id":1,"result":{"api_version":37}}\n')
            w_.flush()
            f.readline()
            hdr = {"width": width, "height": height, "format": "UYVY",
                   "bytes": len(payload_bytes), "captured_at_unix_us": 1, "rotate": rotate}
            w_.write((json.dumps({"jsonrpc": "2.0", "id": 2, "result": hdr}) + "\n").encode())
            w_.write(payload_bytes)
            w_.flush()
        return h

    def status_handler(f, w_):
        f.readline()
        w_.write((json.dumps({"jsonrpc": "2.0", "id": 1, "result": status_holder}) + "\n").encode())
        w_.flush()

    def connect_handler(f, w_):
        req = json.loads(f.readline())
        p = req["params"]
        connected["ssid"] = p["ssid"]
        connected["psk"] = p.get("psk")
        connected["calls"] += 1
        if connected["psk"] == "s3cret":
            status_holder.update(state="connected", ssid=p["ssid"], ip4="192.168.1.50")
            res = {"outcome": "connected", "ssid": p["ssid"], "ip4": "192.168.1.50"}
        else:
            res = {"outcome": "failed", "reason": "bad_key"}
        w_.write((json.dumps({"jsonrpc": "2.0", "id": 1, "result": res}) + "\n").encode())
        w_.flush()

    srv_media = ipc._FakeServer(make_media_handler(uyvy, w, h, 90))
    srv_status = ipc._FakeServer(status_handler)
    srv_connect = ipc._FakeServer(connect_handler)
    servers = [srv_media, srv_status, srv_connect]
    try:
        fake = {"t": 0.0}
        clock = lambda: fake["t"]

        def run_until_blocked(r, deadline):
            for t in range(0, deadline + 2):
                fake["t"] = float(t)
                r.net.tick()

        cfg = state.Config(wait_saved_seconds=4, status_poll_seconds=1)
        r = Runner(media_socket=srv_media.path, config_socket=srv_status.path,
                   cfg=cfg, clock=clock)
        # 状态机用 srv_status 做 net_status；net_connect 需要指向 srv_connect。
        # Runner 默认把两者都用 config_socket，这里手工替换 connect 目标。
        r.net.net_connect = lambda s, k: ipc.net_connect(s, k, path=srv_connect.path, timeout=3)

        # A. 正常流程：start → WAIT_SAVED → 超时 → arm → scan_once → CONNECTED
        fake["t"] = 0.0
        snap = r.start()
        ok("runner_start_wait", snap["phase"] == state.WAIT_SAVED)
        run_until_blocked(r, 6)
        ok("runner_timeout_blocked", r.net.st.phase == state.BLOCKED)
        fake["t"] = 6.0
        rep = r.scan_once()
        ok("runner_scan_submitted", rep["action"] == "submitted")
        ok("runner_ssid", rep.get("ssid") == "Office-5G")
        ok("runner_connected", r.net.st.phase == state.CONNECTED)
        ok("runner_connect_once", connected["calls"] == 1 and connected["psk"] == "s3cret")
        ok("runner_no_psk_in_report", "s3cret" not in json.dumps(rep))

        # B. 已连上：arm 被拒，不取帧不连接
        calls_before = connected["calls"]
        rep2 = r.scan_once()
        ok("runner_already_connected_reject", rep2["action"] == "rejected")
        ok("runner_no_extra_connect", connected["calls"] == calls_before)

        # C. 非 WIFI 载荷（URL）→ ignored，不提交、不连
        url_gray = dec.encode_payload_to_gray("https://example.com", size=480)
        url_uyvy, uw, uh = dec.gray_to_uyvy(url_gray)
        srv_url = ipc._FakeServer(make_media_handler(url_uyvy, uw, uh, 0))
        servers.append(srv_url)
        status_holder.update(state="disconnected", ssid=None, ip4=None)
        cfg2 = state.Config(wait_saved_seconds=2, status_poll_seconds=1)
        fake["t"] = 0.0
        r2 = Runner(media_socket=srv_url.path, config_socket=srv_status.path,
                    cfg=cfg2, clock=clock)
        r2.net.net_connect = lambda s, k: ipc.net_connect(s, k, path=srv_connect.path, timeout=3)
        r2.start()
        run_until_blocked(r2, 4)
        fake["t"] = 4.0
        rep3 = r2.scan_once()
        ok("runner_url_ignored", rep3["action"] == "ignored_payload")
        ok("runner_url_no_connect", connected["calls"] == calls_before)

        # D. 坏密码 → failed，不假装连上
        status_holder.update(state="disconnected", ssid=None, ip4=None)
        cfg3 = state.Config(wait_saved_seconds=2, status_poll_seconds=1,
                            max_qr_attempts=5, backoff_seconds=0)
        fake["t"] = 0.0
        r3 = Runner(media_socket=srv_media.path, config_socket=srv_status.path,
                    cfg=cfg3, clock=clock)
        r3.net.net_connect = lambda s, k: {"outcome": "failed", "reason": "bad_key"}
        r3.start()
        run_until_blocked(r3, 4)
        fake["t"] = 4.0
        r3.scan_once()
        ok("runner_bad_key_failed", r3.net.st.phase == state.FAILED
           and r3.net.st.last_error == "bad_key")

        # E. 无 QR 帧 → no_qr，不连接
        blank = b"\x10\x80" * (16 * 8)
        srv_blank = ipc._FakeServer(make_media_handler(blank, 16, 8, 0))
        servers.append(srv_blank)
        status_holder.update(state="disconnected", ssid=None, ip4=None)
        fake["t"] = 0.0
        r4 = Runner(media_socket=srv_blank.path, config_socket=srv_status.path,
                    cfg=state.Config(wait_saved_seconds=2, status_poll_seconds=1),
                    clock=clock)
        r4.net.net_connect = lambda s, k: {"outcome": "connected", "ssid": s}
        r4.start()
        run_until_blocked(r4, 4)
        fake["t"] = 4.0
        rep5 = r4.scan_once()
        ok("runner_no_qr", rep5["action"] == "no_qr")
    finally:
        for s in servers:
            s.close()

    failed = [n for n, c in checks if not c]
    for name, cond in checks:
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
    print(f"selftest: {len(checks) - len(failed)}/{len(checks)} passed")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--once", action="store_true", help="查状态：已连则退出，不扫码")
    ap.add_argument("--scan-once", action="store_true", help="授权窗口内取一帧扫一次")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    r = Runner()
    if args.status:
        print(json.dumps(r.status(), ensure_ascii=False))
        return 0
    if args.once:
        print(json.dumps(r.once(), ensure_ascii=False))
        return 0
    if args.scan_once:
        print(json.dumps(r.scan_once(), ensure_ascii=False))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
