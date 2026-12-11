#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧写类：把出厂配对 PIN 换成一个随机 6 位 PIN（唯一一次写）。

一手依据：
- configd/src/store.rs:set_pairing_pin —— 必须 6 位 ASCII 数字，前导零保留；
- configd/src/main.rs:521 —— system.setPairingPin 写路径，PIN 不写日志；
- btd/src/pairing.rs —— agent 每次配对通过 unix socket 实时取 PIN，改完无需重启 btd；
- duck-ipc-proto —— PIN 方法不可经 BLE 读写，只能本地 configd.sock。

权限：configd 实跑 --allow-user btd 且 may_mutate 只认 uid/主组 ⇒ 必须用 btd 用户写；
root/nobody 写应被拒（负对照）。PIN 只经 stdin 传给降权子进程，不进 argv。

输出一行 JSON（PIN 明文只在主进程最终输出里出现一次，临时证据读后即删）。
"""
from __future__ import annotations

import grp
import json
import os
import pwd
import secrets
import socket
import subprocess
import sys

SOCK = "/run/configd.sock"


def rpc(method, params=None):
    req = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        req["params"] = params
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(5)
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
        err = data.get("error")
        return {"status": "OK" if err is None else "RPC_ERROR",
                "result": data.get("result"), "error": err}
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "error": "%s: %s" % (type(e).__name__, str(e)[:150])}


def child(user):
    pin = sys.stdin.readline().strip()
    u = pwd.getpwnam(user)
    os.initgroups(user, u.pw_gid)
    os.setgid(u.pw_gid)
    os.setuid(u.pw_uid)
    out = {"user": user, "uid": os.getuid()}
    if "--verify-only" in sys.argv:
        # 只回读，不写
        r = rpc("system.pairingPin")
        res = r.get("result") or {}
        out["rpc"] = {"status": r["status"], "error": r.get("error")}
        out["is_default"] = res.get("is_default")
        out["matches_expected"] = (res.get("pin") == pin)
        out["pin_length"] = len(str(res.get("pin", "")))
    else:
        out["rpc"] = rpc("system.setPairingPin", {"pin": pin})
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))


def spawn(user, pin, verify_only=False):
    argv = [sys.executable, os.path.abspath(__file__), "--as-user", user]
    if verify_only:
        argv.append("--verify-only")
    p = subprocess.run(argv, input=pin + "\n", capture_output=True, text=True, timeout=30)
    last = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    try:
        out = json.loads(last)
        out["subprocess_rc"] = p.returncode
        return out
    except Exception:
        return {"parse_error": last[:200], "stderr": p.stderr[-200:], "subprocess_rc": p.returncode}


def main():
    args = sys.argv[1:]
    if "--as-user" in args:
        child(args[args.index("--as-user") + 1])
        return

    facts = {"provenance": "PAIRING_PIN_CHANGE"}
    before = rpc("system.pairingPin")
    res = before.get("result") or {}
    facts["before"] = {"status": before["status"], "is_default": res.get("is_default"),
                       "pin_length": len(str(res.get("pin", "")))}
    if before["status"] != "OK" or res.get("is_default") is not True:
        facts["verdict"] = "PIN_CHANGE_ABORTED"
        facts["reason"] = "baseline not the factory default; refuse to overwrite an existing PIN"
        print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
        return

    pin = "%06d" % secrets.randbelow(1000000)
    facts["write_as_btd"] = spawn("btd", pin)
    facts["verify_as_btd"] = spawn("btd", pin, verify_only=True)
    # 负对照：nobody 不能连 configd.sock，更不能写 PIN
    facts["negative_control"] = spawn("nobody", pin)

    w = facts["write_as_btd"]
    v = facts["verify_as_btd"]
    n = facts["negative_control"]
    ok = (w.get("rpc", {}).get("status") == "OK"
          and v.get("rpc", {}).get("status") == "OK"
          and v.get("is_default") is False
          and v.get("matches_expected") is True
          and v.get("pin_length") == 6
          and n.get("rpc", {}).get("status") != "OK")
    facts["verdict"] = "PIN_CHANGED" if ok else "PIN_CHANGE_FAILED"
    if ok:
        facts["pin"] = pin  # 仅此一次：临时证据读完后立刻删除
        facts["rollback"] = "以 btd 用户调 system.setPairingPin {\"pin\":\"000000\"}"
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
