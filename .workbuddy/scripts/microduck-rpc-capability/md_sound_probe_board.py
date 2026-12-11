#!/usr/bin/env python3
"""板侧：对 robot.sound / robot.mouth 做最小写类调用，带负对照。

用户已授权「试发声和表情」。范围严格限定：
  - robot.sound：合法 tag（greet/chirp/coo）+ 两个负对照（假 tag / 多字段）
  - robot.mouth：open=0.5 + 一个负对照（类型错）
  - 不碰 robot.move / enable / net.connect / 任何配置写

每个调用发一行 JSON-RPC，收一行回包，逐条记录。合法发声之间留 0.8s 让播放开始。
输出单行 JSON。
"""
import json
import socket
import time

SOCK = "/run/robotd.sock"

CALLS = [
    # (label, method, params, expect)
    ("sound_greet_ok", "robot.sound", {"tag": "greet"}, "ACCEPT"),
    ("sound_bogus_tag", "robot.sound", {"tag": "definitely_not_a_tag"}, "REJECT"),
    ("sound_extra_field", "robot.sound", {"tag": "chirp", "bogus": 1}, "REJECT"),
    ("sound_chirp_ok", "robot.sound", {"tag": "chirp"}, "ACCEPT"),
    ("sound_coo_ok", "robot.sound", {"tag": "coo"}, "ACCEPT"),
    ("mouth_half_ok", "robot.mouth", {"open": 0.5}, "ACCEPT"),
    ("mouth_bad_type", "robot.mouth", {"open": "not_a_number"}, "REJECT"),
]


def call_one(method, params, timeout=3.0):
    line = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                      separators=(",", ":"))
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((line + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
    except Exception as e:
        return {"status": "TRANSPORT_ERROR", "detail": "%s: %s" % (type(e).__name__, str(e)[:160])}
    if not raw:
        return {"status": "EMPTY_REPLY"}
    try:
        obj = json.loads(raw)
    except ValueError:
        return {"status": "BAD_JSON", "raw": raw[:300]}
    if "error" in obj:
        return {"status": "RPC_ERROR", "code": obj["error"].get("code"),
                "message": str(obj["error"].get("message"))[:200]}
    return {"status": "OK", "result": obj.get("result")}


def main():
    results = []
    for label, method, params, expect in CALLS:
        r = call_one(method, params)
        r["label"] = label
        r["method"] = method
        r["params"] = params
        r["expect"] = expect
        results.append(r)
        # 判定：REJECT 期望 RPC_ERROR 或 result 里 accepted=false；ACCEPT 期望 OK 且 accepted!=false
        st = r["status"]
        result = r.get("result")
        accepted = result.get("accepted") if isinstance(result, dict) else None
        if expect == "REJECT":
            r["match"] = (st == "RPC_ERROR") or (accepted is False)
        else:
            r["match"] = (st == "OK") and (accepted is not False)
        time.sleep(0.8 if expect == "ACCEPT" else 0.2)

    print(json.dumps({
        "provenance": "BOARD_SOUND_MOUTH_WRITE_PROBE",
        "socket": SOCK,
        "calls": results,
        "note": "用户授权的最小写类调用；未碰 move/enable/net/config；听感需用户确认",
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
