#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：真实 import wifi-qr 5 模块 + 真连 configd.sock 的 net.status。

由 md_board_runner.py --push-dir 上传整个 microduck-wifi-qr 目录后执行。
本脚本只做只读动作：net.status（configd）、media.frame 取一帧（best-effort，不回传图像）。
负对照：假 socket 路径必须 IpcError。不写任何配置/寄存器/舵机/固件。

输出一行 JSON 到 stdout。
"""
from __future__ import annotations

import json
import socket
import sys

# B3 实测依赖装在 /tmp/md-qr/libs（见 pip-pyz-try2.json），/tmp/md-deps 是正式工具默认另一路径。
DEP_CANDIDATES = ["/tmp/md-qr/libs", "/tmp/md-deps/libs"]


def probe():
    facts = {"provenance": "BOARD_REAL_IPC_READONLY", "module_imports": {}, "impl": {}}

    # 1) 依赖路径注入（找到第一个含 zxingcpp 的）
    dep_used = None
    for d in DEP_CANDIDATES:
        try:
            sys.path.insert(0, d)
            import zxingcpp  # noqa: F401
            import numpy  # noqa: F401
            import PIL  # noqa: F401
            dep_used = d
            break
        except ImportError:
            if d in sys.path:
                sys.path.remove(d)
    facts["dep_path"] = dep_used
    if dep_used is None:
        facts["dep_status"] = "DEPENDENCY_MISSING"
        return facts
    facts["dep_status"] = "OK"

    # 2) 真实 import 5 个模块（同目录，python3 执行脚本时脚本目录在 sys.path[0]）
    try:
        import md_wifi_qr_parse as par
        import md_wifi_qr_decode as dec
        import md_wifi_qr_ipc as ipc
        import md_wifi_qr_state as state
        import md_wifi_qr_run as run
        for name, mod in (("parse", par), ("decode", dec), ("ipc", ipc),
                          ("state", state), ("run", run)):
            facts["module_imports"][name] = "OK"
        facts["API_VERSION"] = getattr(ipc, "API_VERSION", None)
        facts["CONFIG_SOCKET"] = ipc.CONFIG_SOCKET
        facts["MEDIA_SOCKET"] = ipc.MEDIA_SOCKET
    except Exception as e:
        facts["module_imports"]["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        return facts

    # 3) 真连 configd.sock 的 net.status（只读）
    try:
        st = ipc.net_status(timeout=5)
        facts["net_status"] = {"status": "OK", "result": st}
        if isinstance(st, dict):
            facts["impl"]["state"] = st.get("state")
            facts["impl"]["ssid"] = st.get("ssid")
            facts["impl"]["ip4"] = st.get("ip4")
    except Exception as e:
        facts["net_status"] = {"status": "IPC_ERROR",
                               "error": "%s: %s" % (type(e).__name__, str(e)[:200])}

    # 4) 负对照：假 socket 必须失败（否则探测无效）
    try:
        bogus = "/tmp/md-no-such-socket-%d.sock" % (sys.argv[1] if len(sys.argv) > 1 else 999)
        ipc.net_status(path=bogus, timeout=2)
        facts["negative_control"] = {"status": "INVALID_PASS", "bogus": bogus}
    except Exception as e:
        facts["negative_control"] = {"status": "REJECTED", "bogus": bogus,
                                     "error": "%s: %s" % (type(e).__name__, str(e)[:120])}

    # 5) 独立读一次 mediad hello，记录板上 api_version 真值（版本协商实证）
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
        s.connect(ipc.MEDIA_SOCKET)
        f = s.makefile("rwb")
        f.write(b'{"jsonrpc":"2.0","id":1,"method":"hello"}\n')
        f.flush()
        hello = json.loads(f.readline())
        s.close()
        facts["hello_api_version"] = (hello.get("result") or {}).get("api_version")
    except Exception as e:
        facts["hello_api_version"] = "ERROR: %s" % (type(e).__name__,)

    # 6) best-effort 探 media.sock 取一帧（只读；不回传图像，只报 header）
    try:
        frame = ipc.fetch_frame(timeout=5)
        facts["media_frame"] = {"status": "OK", "width": frame.width, "height": frame.height,
                                "format_bytes": len(frame.data),
                                "rotate": frame.rotate, "captured_at_unix_us": frame.captured_at_us,
                                "uyvy_header_ok": len(frame.data) == frame.width * frame.height * 2}
    except Exception as e:
        facts["media_frame"] = {"status": "IPC_ERROR",
                                "error": "%s: %s" % (type(e).__name__, str(e)[:200])}

    return facts


if __name__ == "__main__":
    print(json.dumps(probe(), ensure_ascii=False, sort_keys=True))
