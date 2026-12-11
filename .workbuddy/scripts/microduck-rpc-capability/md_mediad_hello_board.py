#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读：直连 media.sock 发 hello，读回 api_version/daemon_version/revision 真值。

不取帧、不写任何东西。用于定位扫码模块 media.frame 的 api_version_mismatch 根因。
输出一行 JSON。
"""
from __future__ import annotations

import json
import socket


def main():
    out = {"provenance": "MEDIAD_HELLO_BOARD_READONLY"}
    sock_path = "/run/mediad/media.sock"
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        s.connect(sock_path)
        f = s.makefile("rwb")
        # hello 不需要 params（frame.rs: 只要 method==hello 就回 HelloResult）
        f.write(b'{"jsonrpc":"2.0","id":1,"method":"hello"}\n')
        f.flush()
        raw = f.readline()
        s.close()
        out["raw"] = raw.decode("utf-8", "replace")[:500]
        obj = json.loads(raw)
        res = obj.get("result", {})
        out["status"] = "OK"
        out["api_version"] = res.get("api_version")
        out["daemon_version"] = res.get("daemon_version")
        out["revision"] = res.get("revision")
        out["all_result_keys"] = sorted(res.keys()) if isinstance(res, dict) else None
    except Exception as e:
        out["status"] = "ERROR"
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:250])
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
