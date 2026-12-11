#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读侦察：家庭加固的两个写路径前置（防火墙 + PIN）。

只读含义：
- iptables/nft/ss/systemctl cat 全是查询；
- RPC 只发 5 位 PIN 的 INVALID_PARAMS 负对照 + 假方法负对照，
  用来证明 system.setPairingPin 在板上真存在，绝不写 PIN、不输出 PIN 明文。

输出一行 JSON。
"""
from __future__ import annotations

import json
import socket
import subprocess

SOCK = "/run/configd.sock"


def _run(argv, timeout=10):
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
        out = p.stdout.strip()
        return {"rc": p.returncode, "out": out[:2000], "err": p.stderr.strip()[:300]}
    except Exception as e:
        return {"rc": None, "out": "", "err": "%s: %s" % (type(e).__name__, str(e)[:150])}


def rpc(method, params=None):
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(4)
        s.connect(SOCK)
        s.sendall((json.dumps(req) + "\n").encode())
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        s.close()
        data = json.loads(buf.split(b"\n", 1)[0])
        res = data.get("result")
        err = data.get("error")
        # PIN 绝不明文出证据：只留结构与 is_default，值替换为 <redacted>
        if isinstance(res, dict) and "pin" in res:
            pin = res.get("pin")
            res = dict(res, pin="<redacted:%d>" % len(str(pin)))
        return {"status": "OK" if err is None else "RPC_ERROR",
                "result": res, "error": err}
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}


def main():
    facts = {"provenance": "SOFT_HARDEN_RECON_READONLY"}
    facts["iptables_v4"] = _run(["iptables", "-S"])
    facts["iptables_v6"] = _run(["ip6tables", "-S"])
    facts["nft"] = _run(["nft", "list", "ruleset"])
    facts["listening"] = _run(["ss", "-lntp"])
    facts["configd_unit"] = _run(["systemctl", "cat", "configd.service"])
    facts["setpriv_available"] = _run(["which", "setpriv"])
    facts["pairing_pin"] = rpc("system.pairingPin")
    # 写方法存在性负对照：5 位 PIN 必须 INVALID_PARAMS，不能是 unknown method
    facts["set_pin_invalid_params"] = rpc("system.setPairingPin", {"pin": "12345"})
    # 假方法负对照：必须 unknown method，否则整份证据无效
    facts["fake_method"] = rpc("system.noSuchMethodXYZ", {})
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
