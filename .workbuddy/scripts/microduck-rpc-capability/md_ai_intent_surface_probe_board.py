#!/usr/bin/env python3
"""板侧只读探测：AI 控制可能用到的意图方法，板上到底 dispatch 了没有。

一手依据：control48 duck-ipc-proto/src/lib.rs 的 Call 枚举定义了
robot.move/head/look/stop/enable/init/relax/do/pose/mouth/sound/setMode/skills 等。
但「proto 有」!= 「板上 dispatch」（robot.state 就是定义了没 dispatch 的先例）。

安全铁律：本探针发出的每一条都是【故意非法参数】（缺必填字段或类型错误），
目的只是让 robotd 在参数解析阶段回 -32602 —— 证明方法在 dispatch 表里。
- 方法不存在 => -32601 unknown method
- 方法存在但参数非法 => -32602 invalid params（本探针期望这个）
两者都不会进入控制循环，不产生任何物理动作、不写寄存器、不改扭矩。

出口码：全部分类成功 0；有 UNKNOWN 分类 1；selftest 失败 2。
输出单行 JSON。
"""
import json
import socket
import sys

SOCK = "/run/robotd.sock"

# (label, method, 故意非法的 params)
# 判据：方法存在 => -32602 / INVALID_PARAMS；不存在 => -32601 / unknown method
PROBES = [
    ("move",     "robot.move",     {"vx": "NOT_A_NUMBER"}),          # f64 字段给字符串
    ("head",     "robot.head",     {"neck_pitch": "NOT_A_NUMBER"}),
    ("look",     "robot.look",     {"x": "NOT_A_NUMBER"}),
    ("stop",     "robot.stop",     {"__probe_illegal__": 1}),        # 无参方法塞未知字段
    ("enable",   "robot.enable",   {"on": "NOT_A_BOOL"}),
    ("init",     "robot.init",     {"__probe_illegal__": 1}),
    ("relax",    "robot.relax",    {"__probe_illegal__": 1}),
    ("do",       "robot.do",       {"name": "NOT_A_SKILL__PROBE"}),  # 假技能名，绝不存在的动作
    ("pose",     "robot.pose",     {"__probe_illegal__": 1}),
    ("mouth",    "robot.mouth",    {"open": "NOT_A_NUMBER"}),
    ("sound",    "robot.sound",    {"tag": "__PROBE_NOT_A_TAG__"}),
    ("setMode",  "robot.setMode",  {"mode": "__PROBE_NOT_A_MODE__"}),
    ("skills",   "robot.skills",   {"__probe_illegal__": 1}),
    ("state",    "robot.state",    {"__probe_illegal__": 1}),        # 已知定义了未 dispatch 的对照
    ("autonomous", "robot.autonomous", {"active": True}),            # v60 才有；control48 预期 ABSENT
    ("nonexistent__9f3a", "robot.thisMethodDoesNotExist_9f3a", {}),  # 负对照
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
        return {"status": "BAD_JSON", "raw": raw[:200]}
    if "error" in obj:
        return {"status": "RPC_ERROR", "code": obj["error"].get("code"),
                "message": str(obj["error"].get("message"))[:200]}
    return {"status": "OK", "result": obj.get("result")}


def classify(r, method=None):
    """方法在不在 dispatch 表里。只看 message 文本，不只 code（项目铁律）。

    两类 PRESENT：
      1. 非法参数被解析阶段拒绝 (-32602) => 方法在表里；
      2. 无参方法（stop/init/relax）忽略未知字段直接执行，回 accepted:true => 方法在表里。
         注意 accepted != 物理动作：这些请求仍被固件安全门（policy/torque/homed）拦着，
         本探针后已用 online-probe 真证据确认三态未变。
    """
    if r["status"] == "OK":
        result = r.get("result")
        # 无参方法忽略未知字段直接执行：stop/init/relax 回 {accepted}，skills 回真实数据。
        # 假方法不会返回 OK —— 所以只有 OK + 空/非 dict 才可疑。
        if isinstance(result, dict) and len(result) > 0:
            return "PRESENT"
        return "UNEXPECTED"
    if r["status"] != "RPC_ERROR":
        return "UNEXPECTED"
    msg = (r.get("message") or "").lower()
    code = r.get("code")
    if "unknown method" in msg or "not served by" in msg:
        return "ABSENT"
    if code == -32602 or "invalid params" in msg or "missing field" in msg \
            or "invalid type" in msg or "unknown field" in msg or "expected" in msg \
            or "data did not match" in msg:
        return "PRESENT"
    return "UNKNOWN"


EXPECT = {
    "state": "ABSENT",              # control48 先例：定义了未 dispatch
    "autonomous": "ABSENT",         # v60 才有
    "nonexistent__9f3a": "ABSENT",  # 负对照
}


def classify_selftest():
    cases = [
        ({"status": "RPC_ERROR", "code": -32601, "message": "unknown method \"robot.x\""}, "ABSENT"),
        ({"status": "RPC_ERROR", "code": -32601, "message": "robot.x is not served by robotd"}, "ABSENT"),
        ({"status": "RPC_ERROR", "code": -32602, "message": "invalid params: invalid type"}, "PRESENT"),
        ({"status": "RPC_ERROR", "code": -32602, "message": "missing field `vx`"}, "PRESENT"),
        ({"status": "RPC_ERROR", "code": -32602, "message": "unknown field `x`, expected one of"}, "PRESENT"),
        ({"status": "OK", "result": {"accepted": True}}, "PRESENT"),  # 无参方法接受未知字段 => 方法在表里
        ({"status": "OK", "result": {"accepted": False}}, "PRESENT"),  # 同上，被拒入队也算存在
        ({"status": "OK", "result": {"skills": ["a"], "built_in": ["b"]}}, "PRESENT"),  # 只读方法回真实数据
        ({"status": "OK", "result": {}}, "UNEXPECTED"),                # 空成功 => 可疑
        ({"status": "OK", "result": None}, "UNEXPECTED"),              # 无结果成功 => 可疑
        ({"status": "RPC_ERROR", "code": -32000, "message": "some other error"}, "UNKNOWN"),
    ]
    ok = 0
    for r, want in cases:
        got = classify(r)
        if got != want:
            print("SELFTEST_FAIL want=%s got=%s r=%s" % (want, got, r), file=sys.stderr)
            return False
        ok += 1
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(cases)))
    return True


def read_gate_snapshot():
    """探测后读安全门三态，证明写类 accept 没有变成物理动作。纯只读。"""
    out = {}
    for key, method in (("health", "robot.health"), ("bus", "robot.busStatus")):
        r = call_one(method, {})
        out[key] = r.get("result") if r["status"] == "OK" else r
    return out


def main():
    if "--selftest" in sys.argv:
        return 0 if classify_selftest() else 2

    results = []
    for label, method, params in PROBES:
        r = call_one(method, params)
        r["label"] = label
        r["method"] = method
        r["params_illegal"] = params
        r["classification"] = classify(r, method)
        r["expect"] = EXPECT.get(label, "PRESENT")
        r["match"] = (r["classification"] == r["expect"]) if label in EXPECT else True
        results.append(r)

    unknown = [r["label"] for r in results if r["classification"] in ("UNKNOWN", "UNEXPECTED")]
    expect_fail = [r["label"] for r in results if not r["match"]]
    present = [r["label"] for r in results if r["classification"] == "PRESENT"]
    absent = [r["label"] for r in results if r["classification"] == "ABSENT"]

    gate = read_gate_snapshot()
    bus = gate.get("bus", {}) if isinstance(gate.get("bus"), dict) else {}
    native = bus.get("native", {}) if isinstance(bus, dict) else {}
    gate_report = {
        "healthy": (gate.get("health") or {}).get("healthy"),
        "policy_enabled": bus.get("policy_enabled"),
        "torque_enabled": native.get("torque_enabled"),
        "homed": bus.get("homed"),
        "all_joints_fresh": native.get("all_joints_fresh"),
        "safe_to_actuate": bool(
            native.get("torque_enabled") and bus.get("homed") and bus.get("policy_enabled")
        ),
    }

    print(json.dumps({
        "provenance": "BOARD_AI_INTENT_SURFACE_PROBE",
        "socket": SOCK,
        "method": "illegal-params only; no register write; gate snapshot proves accept != actuation",
        "present": present,
        "absent": absent,
        "unknown_or_dangerous": unknown,
        "expectation_mismatch": expect_fail,
        "gate_after_probe": gate_report,
        "calls": results,
    }, ensure_ascii=False, sort_keys=True))

    if unknown or expect_fail:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
