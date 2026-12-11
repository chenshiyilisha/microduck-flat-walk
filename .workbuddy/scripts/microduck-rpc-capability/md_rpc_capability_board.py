#!/usr/bin/env python3
"""板侧只读 RPC 能力面探测：对一串候选方法发只读请求，回一行 JSON。

原则：
  - 只发只读方法（system.info / robot.skills / robot.health / system.services /
    robot.model / robot.policies / robot.state / net.status / pad.status /
    robot.busStatus / detector.check / system.pairingPin）。
  - 对每个方法：发一行 JSON-RPC，收一行回包，分类记录。
  - 包含一个假方法名做负对照，必须被判 method_not_found。
  - 不改任何配置 / 寄存器 / 文件；不 sudo；不写 socket 之外的任何东西。

运行在板子上（由主控 sftp 上传后调用）。
"""
import json
import socket
import sys

SOCK_ROBOTD = "/run/robotd.sock"
SOCK_CONFIGD = "/run/configd.sock"

# 只读方法：名字 + 归属 socket + 一手源码锚点。
# 归属判据（一手）：
#   robotd  main.rs:5926-5956 match 兜底 "X is not served by robotd" ⇒ 非 robot.* 别问 robotd
#   configd main.rs:453/472/495/517 真 dispatch NetStatus/SystemServices/SystemInfo/PairingPin
READONLY_METHODS = [
    ("robot.skills", SOCK_ROBOTD, "ROBOT_SKILLS"),
    ("robot.health", SOCK_ROBOTD, "ROBOT_HEALTH"),
    ("robot.model", SOCK_ROBOTD, "ROBOT_MODEL"),
    ("robot.policies", SOCK_ROBOTD, "ROBOT_POLICIES"),
    ("robot.state", SOCK_ROBOTD, "ROBOT_STATE"),
    ("robot.busStatus", SOCK_ROBOTD, None),  # 特殊 dispatch，非 proto 常量
    ("robot.safeToRestart", SOCK_ROBOTD, "ROBOT_SAFE_TO_RESTART"),
    ("robot.modelApi", SOCK_ROBOTD, "ROBOT_MODEL_API"),
    ("hello", SOCK_ROBOTD, "HELLO"),
    ("system.info", SOCK_CONFIGD, "SYSTEM_INFO"),
    ("system.services", SOCK_CONFIGD, "SYSTEM_SERVICES"),
    ("system.pairingPin", SOCK_CONFIGD, "SYSTEM_PAIRING_PIN"),
    ("net.status", SOCK_CONFIGD, "NET_STATUS"),
    # pad.status 一手 configd/src/main.rs:542 dispatch（service.pads.status）
    ("pad.status", SOCK_CONFIGD, "PAD_STATUS (configd main.rs:542)"),
    # detector.check 一手 btd/src/route.rs:795 走 BLE 路由，非本地 socket 直连；留 robotd 参考
    ("detector.check", SOCK_ROBOTD, "DETECTOR_CHECK (btd BLE route, not local socket)"),
]

# 负对照：这个方法在源码里不存在，板上必须回 method not found
NEG_METHOD = "system.thisMethodDoesNotExist_9f3a"


def call_one(method, sock=SOCK_ROBOTD, timeout=2.5):
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": {}},
                      separators=(",", ":"))
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(sock)
        f = s.makefile("rwb")
        f.write((line + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
    except Exception as e:
        return {"method": method, "socket": sock, "status": "TRANSPORT_ERROR",
                "detail": "%s: %s" % (type(e).__name__, str(e)[:160])}

    if not raw:
        return {"method": method, "socket": sock, "status": "EMPTY_REPLY"}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"method": method, "socket": sock, "status": "BAD_JSON", "raw": raw[:300]}
    if not isinstance(obj, dict) or obj.get("jsonrpc") != "2.0":
        return {"method": method, "socket": sock, "status": "BAD_ENVELOPE", "raw": raw[:300]}
    if "error" in obj:
        err = obj["error"]
        code = err.get("code") if isinstance(err, dict) else None
        msg = err.get("message") if isinstance(err, dict) else str(err)
        msg = (msg or "")[:200]
        low = msg.lower()
        # 三种口径必须分开（一手 main.rs:5950-5955 / :unknown method）：
        #   "X is not served by robotd" ⇒ 问错 daemon，不是方法不存在
        #   "unknown method \"...\""     ⇒ 该 daemon 真没有这个方法
        if "is not served by" in low:
            status = "WRONG_DAEMON"
        elif "unknown method" in low or code == -32601:
            status = "METHOD_NOT_FOUND"
        else:
            status = "RPC_ERROR_PRECONDITION"
        return {"method": method, "socket": sock, "status": status,
                "code": code, "message": msg}
    # 有 result：把结果体截断保存，避免超大帧
    result = obj.get("result")
    blob = json.dumps(result, ensure_ascii=False)
    return {"method": method, "socket": sock, "status": "OK",
            "result": result if len(blob) <= 4000 else {"_truncated": True, "_len": len(blob)},
            "result_bytes": len(blob)}


def main():
    results = []
    for name, sock, anchor in READONLY_METHODS:
        r = call_one(name, sock=sock)
        r["source_anchor"] = anchor
        results.append(r)
    neg = call_one(NEG_METHOD, sock=SOCK_ROBOTD)
    neg["source_anchor"] = "NEGATIVE_CONTROL"
    facts = {
        "provenance": "BOARD_RPC_CAPABILITY_READONLY",
        "sockets": [SOCK_ROBOTD, SOCK_CONFIGD],
        "methods": results,
        "negative_control": neg,
        "note": "只读方法；假方法负对照必须 METHOD_NOT_FOUND；按方法归属 socket 探测；不改配置/寄存器/固件",
    }
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
