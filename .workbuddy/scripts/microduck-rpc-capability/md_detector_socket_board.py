#!/usr/bin/env python3
"""板侧只读：列出 /run 下的 unix socket，逐 socket 问 detector.check。

判据锚点（一手）：
- duck-ipc-proto/src/lib.rs:758 DETECTOR_CHECK="detector.check"，只读 ungated，归 updaterd。
- btd/src/route.rs:795 把它归 Upstream::Updater（btd 只转发网络类方法）。
- 板上 system.services 之前报 updaterd=inactive ⇒ 预期所有 socket 都不会路由它。

输出：一行 JSON。不写任何文件/寄存器/配置。
"""
import json
import os
import socket
import stat

SOCKETS = []
try:
    for name in os.listdir("/run"):
        if name.endswith(".sock"):
            p = "/run/" + name
            try:
                st = os.stat(p)
                SOCKETS.append({
                    "path": p,
                    "mode": oct(stat.S_IMODE(st.st_mode)),
                    "uid": st.st_uid,
                    "gid": st.st_gid,
                })
            except OSError:
                pass
except OSError:
    pass


def call(sock_path, method, timeout=2.5):
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(sock_path)
        s.sendall((json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                               "params": {}}) + "\n").encode())
        raw = s.makefile("rb").readline()
        s.close()
        obj = json.loads(raw)
        if "error" in obj:
            e = obj["error"]
            return {"status": "RPC_ERROR", "code": e.get("code"),
                    "message": (e.get("message") or "")[:180]}
        return {"status": "OK", "result_len": len(json.dumps(obj.get("result")))}
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "detail": "%s:%s" % (type(e).__name__, str(e)[:120])}


def main():
    probes = []
    for sk in SOCKETS:
        r = call(sk["path"], "detector.check")
        r["socket"] = sk["path"]
        probes.append(r)
    # 负对照：假方法必须被拒（否则探测无效）
    neg = call("/run/robotd.sock", "system.noSuchDetectorMethod_7b2c") if any(
        x["path"] == "/run/robotd.sock" for x in SOCKETS) else {"status": "NO_ROBOTD_SOCKET"}
    facts = {
        "provenance": "DETECTOR_SOCKET_READONLY",
        "sockets": SOCKETS,
        "detector_check_probes": probes,
        "negative_control": neg,
        "note": "只读探测 /run 下 socket 的 detector.check 路由；不写任何东西",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
