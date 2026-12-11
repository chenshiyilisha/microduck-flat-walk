#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""显式触发一次扫码（物理在场 + 一次性授权入口）。

只发 {"cmd":"scan"} 给常驻守护，不自己取帧、不自己连 WiFi。
是否接受由守护侧状态机裁决（已连/自愈中/退避中一律拒绝）。
用 filesystem 权限控制谁能触发：socket 0600 owner btd。

用法： python md_wifi_qr_trigger.py [--socket PATH]
"""
from __future__ import annotations

import argparse
import json
import socket
import sys

DEFAULT_SOCK = "/run/wifi-qr/scan.sock"


def trigger(path, timeout=8):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(path)
        s.sendall((json.dumps({"cmd": "scan"}) + "\n").encode())
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.split(b"\n", 1)[0])
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--socket", default=DEFAULT_SOCK)
    args = ap.parse_args()
    print(json.dumps(trigger(args.socket), ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
