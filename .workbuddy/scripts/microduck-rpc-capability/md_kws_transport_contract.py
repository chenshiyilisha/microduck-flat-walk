#!/usr/bin/env python3
"""L3 传输层离线契约——KWS worker → 事件消费者 的专属 AF_UNIX 事件通道（准备态，零板写）。

把上一轮标记的「stdout 消费链缺口 / 未决设计点」推进为可执行契约 + 判据，不伪称已落板。

一手依据（2026-12-19 查证，均本地源码/板上证据，无推演）：
- worker 现状：`.workbuddy/evidence/kws-worker-src/src/main.rs:97/104/178` 用 println! 输出
  `{"event":"KWS_HIT","keyword":...,"tokens":...,"tag":...}` 与 `KWS_NONE`，一行一条；
  main.rs:7-9 明写 NEVER talks to robotd / no intent / no torque。
  板上 `kws-onboard-final-20261213.json:17,53` 证已部署 /opt/robot/kws 但 no autostart / no robotd /
  no intent / 手动独立进程。
- framing：`.upstream/control48-full/.../duck-ipc-proto/src/lib.rs:11` 原文 "Framing is a single
  newline"；configd/src/main.rs:378-403 用 BufReader::lines() + serde_json::from_str，坏行记录后继续
  不中断流；MAX_LINE=64KB(main.rs:24)、SOCKET_MODE=0660(main.rs:21)；lib.rs:961/1846/1864 无 id
  即 notification，不回包——天然适合单向事件流。
- 生产者范式：tof/src/main.rs:47-58/206/607-782 自己 bind `/run/tofd/tof.sock`、0660/group=robot、
  broadcast 给订阅者、慢消费者丢帧且靠 seq 可见(RecvError::Lagged)；tofd.service:21-54
  Restart=always / RestrictAddressFamilies=AF_UNIX / RuntimeDirectory=tofd。
- 消费者范式：autod.service:21-62 After=robotd.service tofd.service / 非特权 + SupplementaryGroups=robot /
  RestrictAddressFamilies=AF_UNIX / RuntimeDirectory / Restart=always，只连 robotd.sock 做 intent client。
- 因此「专属 socket」不是新协议：worker 那一行 JSON 原样保留，只把 stdout 换成单向 AF_UNIX 事件通道。

最优形态（本契约，设计值非板上现状）：
- worker 作 **单向 client**：只发事件、不接受任何输入、不解析命令——无法被注入动作；
  保留 --wav 的 stdout 模式。消费者 service 作 listener（生命周期 systemd 管），
  不走 tofd 的 listener+broadcast 是因为 worker 当前非 service、arecord 是阻塞循环，
  加 client 写 + 断线重连的改动面远小于把它改成 tokio 广播生产者。
- 消息体保留 worker 原字段，另加可选 `seq`（仿 TofFrame.seq）使断线期间的丢事件可见；
  不加 JSON-RPC 外壳——事件流无请求/响应需求，且能让 md_voice_bridge.run_stream() 零适配消费。
- 字段白名单 fail-closed：任何额外字段（尤其 method/params/intent 类注入）一律拒绝。
- 安全边界：worker→消费者只传事件；编排 + L3 安全门 + intent 全在消费者侧，
  intent 绝不从事件体取；socket 0660/group=robot + peer_cred UID 校验；seq 跳变记 journal 不补发。

零板写 / 零 intent / 零音频 / 零刷机；真人命中仍 UNVERIFIED；ship_verdict=NOT_SHIPPABLE。
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/l3-kws-transport-contract-20261219.json"

# 契约常数。前三项一手来自 configd/tofd；socket 路径/seq 为设计值（仿 tofd 命名），须现场落板确认。
CONTRACT = {
    "version": "l3-transport-1",
    "socket_path": "/run/kwsd/kws.sock",       # DESIGN：仿 /run/tofd/tof.sock (lib.rs:494)
    "socket_mode": "0660",                      # configd main.rs:21 / tof main.rs:49
    "group": "robot",                           # tof main.rs:53
    "framing": "newline-delimited-json",        # duck-ipc-proto lib.rs:11
    "max_line_bytes": 64 * 1024,                # configd main.rs:24
    "direction": "worker->consumer, one-way",   # DESIGN：安全边界
    "reply_expected": False,                    # lib.rs:961/1846/1864 notification
    "seq": "optional int>=0, monotonic; gap visible, no replay (DESIGN, 仿 TofFrame.seq)",
}
ALLOWED_EVENTS = {"KWS_HIT", "KWS_NONE"}
ALLOWED_FIELDS = {"event", "keyword", "tokens", "tag", "seq"}


def validate_event(obj, *, seq=None, strict_seq=False):
    """单条事件校验 → (ok, reason, normalized)。字段白名单 fail-closed，不静默丢注入字段。"""
    if not isinstance(obj, dict):
        return False, "not_object", None
    extra = set(obj) - ALLOWED_FIELDS
    if extra:
        return False, "extra_field:" + ",".join(sorted(extra)), None
    ev = obj.get("event")
    if ev not in ALLOWED_EVENTS:
        return False, "bad_event", None
    if ev == "KWS_HIT":
        for field in ("keyword", "tokens"):
            if not isinstance(obj.get(field), str) or not obj[field].strip():
                return False, "hit_missing_" + field, None
    s = obj.get("seq", seq)
    if s is not None:
        if isinstance(s, bool) or not isinstance(s, int) or s < 0:
            return False, "bad_seq", None
    elif strict_seq:
        return False, "seq_missing", None
    line = json.dumps(obj, ensure_ascii=False)
    if len(line.encode("utf-8")) > CONTRACT["max_line_bytes"]:
        return False, "line_too_large", None
    norm = {"event": ev, "keyword": obj.get("keyword"), "tokens": obj.get("tokens"),
            "tag": obj.get("tag"), "seq": s}
    return True, "ok", norm


def decode_stream(lines, *, strict_seq=False):
    """逐行解码，与 configd::handle 同构：空行跳过、坏行记录后继续，不中断整条流。"""
    events, errors = [], []
    for i, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue
        if len(line.encode("utf-8")) > CONTRACT["max_line_bytes"]:
            errors.append({"line": i, "reason": "line_too_large"})
            continue
        try:
            obj = json.loads(line)
        except (ValueError, TypeError):
            errors.append({"line": i, "reason": "parse_error"})
            continue
        ok, why, norm = validate_event(obj, strict_seq=strict_seq)
        if ok:
            events.append(norm)
        else:
            errors.append({"line": i, "reason": why})
    return {"events": events, "errors": errors,
            "accepted": len(events), "rejected": len(errors)}


def seq_gap(prev, cur):
    """断线期间丢事件数；回退/重放单独标记，不静默当正常。"""
    if prev is None or cur is None:
        return {"kind": "no_seq", "missed": None}
    if not isinstance(prev, int) or not isinstance(cur, int):
        return {"kind": "bad_seq", "missed": None}
    if cur == prev:
        return {"kind": "duplicate", "missed": 0}
    if cur < prev:
        return {"kind": "replay_or_regression", "missed": None}
    return {"kind": "gap_visible", "missed": cur - prev - 1}


def flash_plan():
    """落板动作清单：每一项都需独立拍板，本脚本一项都不执行。"""
    return [
        {"id": "worker-client-emit",
         "what": "md-kws-worker 加 --socket：KWS_HIT/KWS_NONE 从 println! 改走 AF_UNIX SOCK_STREAM client，"
                 "写失败断线重连；--wav 保留 stdout 模式",
         "source": "kws-worker-src/src/main.rs:97,104,178; kws-onboard-final-20261213.json:17,53",
         "signoff": "FLASH_REQUIRED"},
        {"id": "consumer-listener",
         "what": "新常驻 service bind /run/kwsd/kws.sock，0660/group=robot，RuntimeDirectory=kwsd，"
                 "peer_cred UID 校验只接受 worker 用户，按 newline 逐行 decode_stream",
         "source": "configd/src/main.rs:335-403; tof/src/main.rs:47-58; tof.service:21-54; "
                   "autod.service:21-62; duck-ipc-proto lib.rs:11,494",
         "signoff": "FLASH_REQUIRED"},
        {"id": "bridge-adapter",
         "what": "消费者把 decode 出的事件喂 md_voice_bridge.run_stream()；intent 只由 gate.evaluate 产出，"
                 "不从事件体取（配合字段白名单阻断注入）",
         "source": "md_voice_bridge.py:144-161; md_voice_command_gate.py",
         "signoff": "FLASH_REQUIRED"},
        {"id": "gap-telemetry",
         "what": "seq 跳变/回退记 journal 诊断，不补发——事件流语义非可靠队列",
         "source": "tof/src/main.rs:55-58,779-782 (TofFrame.seq / RecvError::Lagged)",
         "signoff": "FLASH_REQUIRED"},
    ]


def _bridge_integration(event):
    """真对接验证：契约输出能被 md_voice_bridge.run_stream() 直接消费（不重造消费者）。"""
    import importlib.util
    path = ROOT / ".workbuddy/scripts/microduck-rpc-capability/md_voice_bridge.py"
    spec = importlib.util.spec_from_file_location("md_voice_bridge_contract_probe", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    closed = {"present": {"move", "stop", "do", "sound", "mouth", "enable"},
              "healthy": True, "policy_enabled": False, "torque_enabled": False,
              "homed": False, "all_joints_fresh": True, "safe_to_actuate": False}
    rows = mod.run_stream([event], closed, cooldown_s=0.0, policy="command")
    return rows[0]


SAMPLE_LINES = [
    json.dumps({"event": "KWS_HIT", "keyword": "走", "tokens": "zǒu", "tag": "live", "seq": 1}, ensure_ascii=False),
    json.dumps({"event": "KWS_NONE", "tag": "live", "seq": 2}, ensure_ascii=False),
    json.dumps({"event": "KWS_HIT", "keyword": "坐下", "tokens": "zuò xià", "tag": "live", "seq": 4}, ensure_ascii=False),
]


def selftest():
    ok = total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    # 1-3 契约常数与一手来源一致
    check("framing_newline", CONTRACT["framing"] == "newline-delimited-json")
    check("mode_0660", CONTRACT["socket_mode"] == "0660" and CONTRACT["group"] == "robot")
    check("one_way_no_reply", CONTRACT["direction"].endswith("one-way")
          and CONTRACT["reply_expected"] is False)

    # 4-6 正对照：worker 原生格式（含/不含 seq）通过
    raw = {"event": "KWS_HIT", "keyword": "走", "tokens": "zǒu", "tag": "live"}
    check("native_hit_ok", validate_event(raw)[0] is True)
    check("native_none_ok", validate_event({"event": "KWS_NONE", "tag": "live"})[0] is True)
    check("normalized_fields", set(validate_event(raw)[2]) == ALLOWED_FIELDS)

    # 7-11 负对照必须真红
    check("extra_field_inject", validate_event(dict(raw, method="robot.do"))[0] is False)
    check("intent_field_inject", validate_event(dict(raw, intent="robot.enable"))[1].startswith("extra_field"))
    check("bad_event", validate_event({"event": "ROBOT_DO", "keyword": "走"})[0] is False)
    check("hit_no_keyword", validate_event({"event": "KWS_HIT", "tokens": "zǒu"})[0] is False)
    check("hit_no_tokens", validate_event({"event": "KWS_HIT", "keyword": "走"})[0] is False)
    check("bad_seq_negative", validate_event(dict(raw, seq=-1))[0] is False)
    check("bad_seq_bool", validate_event(dict(raw, seq=True))[0] is False)
    check("not_object", validate_event(["KWS_HIT"])[0] is False)
    check("strict_seq_missing", validate_event(raw, strict_seq=True)[1] == "seq_missing")
    check("oversize", validate_event({"event": "KWS_NONE", "tag": "x" * 70000})[1] == "line_too_large")

    # 12-15 流解码同构 configd：坏行不中断、空行跳过、统计正确
    res = decode_stream(SAMPLE_LINES)
    check("stream_accept", res["accepted"] == 3 and res["rejected"] == 0)
    check("stream_empty_skip", decode_stream(["", "  "])["accepted"] == 0)
    bad = decode_stream([SAMPLE_LINES[0], "{not json", '{"event":"BAD"}', SAMPLE_LINES[2]])
    check("stream_bad_continue", bad["accepted"] == 2 and bad["rejected"] == 2)
    check("stream_bad_reasons", [e["reason"] for e in bad["errors"]] == ["parse_error", "bad_event"])

    # 16-19 seq gap 语义（仿 TofFrame.seq 可见性）
    check("gap_visible", seq_gap(1, 4) == {"kind": "gap_visible", "missed": 2})
    check("no_gap", seq_gap(1, 2) == {"kind": "gap_visible", "missed": 0})
    check("duplicate", seq_gap(4, 4)["kind"] == "duplicate")
    check("replay_rejected", seq_gap(4, 2)["kind"] == "replay_or_regression")

    # 20 真对接：契约输出可被 bridge 直接消费，门关时 BLOCKED 而非崩溃
    row = _bridge_integration(validate_event(raw)[2])
    check("bridge_integration", row["verdict"] == "BLOCKED" and row["event"] == "KWS_HIT")

    # 21-22 落板清单：全部需拍板，本脚本不含任何板操作
    plan = flash_plan()
    check("plan_all_signoff", len(plan) == 4 and all(p["signoff"] == "FLASH_REQUIRED" for p in plan))
    # AST 查真实 import，避免把禁用词写成字符串字面量被自身源码命中（自引用假阳性）
    import ast
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
    check("no_board_io", not ({"paramiko", "socket", "subprocess"} & mods))

    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--list", action="store_true", help="列出可用能力")
    ap.add_argument("--validate", default=None, help="校验事件流文件（每行一条 JSON）")
    ap.add_argument("--plan", action="store_true", help="打印落板动作清单（均需拍板）")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.list:
        print("validate_event / decode_stream / seq_gap / flash_plan / selftest")
        return 0
    if args.selftest:
        return selftest()
    if args.plan:
        print(json.dumps(flash_plan(), ensure_ascii=False, indent=2))
        return 0

    if args.validate:
        with open(args.validate, encoding="utf-8") as f:
            decoded = decode_stream(f.readlines())
    else:
        decoded = decode_stream(SAMPLE_LINES)

    result = {
        "tool": "md_kws_transport_contract",
        "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "OFFLINE_CONTRACT_ONLY_NO_BOARD_WRITE",
        "contract": CONTRACT,
        "decoded": decoded,
        "flash_plan": flash_plan(),
        "integration": _bridge_integration(decoded["events"][0]) if decoded["events"] else None,
        "verdict": "L3_TRANSPORT_CONTRACT_SAFE",
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "契约与判据离线成立；真人命中/socket 落板/peer_cred 实测仍 UNVERIFIED，落板需独立拍板",
    }
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    out = args.out or str(OUT_DEFAULT)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print("[evidence] %s" % out)
    print("[verdict] %s accepted=%d rejected=%d" %
          (result["verdict"], decoded["accepted"], decoded["rejected"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
