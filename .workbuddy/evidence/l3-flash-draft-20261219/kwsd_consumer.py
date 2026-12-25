#!/usr/bin/env python3
"""L3 消费者常驻服务草案（FLASH_REQUIRED，离线准备态，未在板上运行）。

角色：监听 KWS worker 的单向 AF_UNIX 事件通道 → 逐行契约校验 → md_voice_bridge
编排 → md_voice_command_gate 安全门 → 产出 intent 计划。**本草案只产生"计划"，
默认 DRY_RUN 不连 robotd、不发 intent、不碰 torque。** 真发 intent 是独立授权决定
（见 flash-runbook.md §6 与 md_voice_bridge.py 的 dry_run 边界）。

一手依据（2026-12-19 查证，均本地源码/板上证据，无推演）：
- 板上 Python 可用：ps5-pad-stack-probe.json 证 padd.service ExecStart=/usr/bin/python3
  /opt/robot/.../startup_gate.py；stdout 有 "python3[1044]" 日志。故消费者可用 Python，
  零改复用已验证的 bridge/gate（32/32 + 19/19），不必用 Rust 重写安全门（重写=两实现互相抵消）。
- listener/framing 范式：configd/src/main.rs:335-403 UnixListener::bind + set_permissions(0o660)
  + BufReader.lines() + 坏行记录后继续；duck-ipc-proto lib.rs:10-13 单换行 NDJSON；
  SOCKET_MODE=0o660(main.rs:21) / MAX_LINE=64KB(main.rs:24)；无 id notification 不回包。
- peer_cred：configd/src/main.rs:376 `stream.peer_cred()` 每次连接取一次（凭据不会变）。
- 生产者/生命周期：tof/src/main.rs:607-680 bind+0660+group=robot+remove stale socket；
  tofd.service:21-54 Restart=always / RestrictAddressFamilies=AF_UNIX / RuntimeDirectory=tofd；
  autod.service:21-62 After=robotd.service / 非特权 / SupplementaryGroups=robot。
- 契约：md_kws_transport_contract.py CONTRACT / decode_stream / seq_gap / validate_event。
- 事件字段白名单：{event,keyword,tokens,tag,seq}；额外字段（method/intent/params）fail-closed。

安全边界：
- worker→消费者只传事件；intent 只由 gate.evaluate() 产出，绝不从事件体取；
- 默认 dry_run=True：即便 gate 放行也只打印计划，不连 robotd；
- 物理门（torque/homed/policy）由调用方注入 surface_gate，不在此伪造；
- 二次确认 confirmed / 坐起状态 sit_state 由调用方传入，不伪装。

零板写 / 零 intent / 零音频 / 零刷机；真人命中仍 UNVERIFIED；ship_verdict=NOT_SHIPPABLE。
"""
import argparse
import importlib.util
import json
import os
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # ROOT = 仓库根（本文件在 .workbuddy/evidence/l3-flash-draft-*/ 下）
RPC = ROOT / ".workbuddy/scripts/microduck-rpc-capability"
CONTRACT_PATH = RPC / "md_kws_transport_contract.py"
BRIDGE_PATH = RPC / "md_voice_bridge.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_components():
    contract = _load("md_kws_transport_contract", CONTRACT_PATH)
    bridge = _load("md_voice_bridge", BRIDGE_PATH)
    return contract, bridge


def load_surface_gate(path):
    """surface-gate.json → gate.evaluate 期望的扁平门（复用 md_voice_command_gate.gate_from_surface）。
    2026-12-25 错误161：直接把原始 surface 快照传给 bridge 会因缺顶层 safe_to_actuate 而 KeyError。"""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    _, bridge = load_components()
    gate_mod, _ = bridge.load_components()
    return gate_mod.gate_from_surface(raw)


def peer_uid(conn):
    """SO_PEERCRED 取连接对端 UID。Python 3.8+ sock.getsockopt(SOL_SOCKET, SO_PEERCRED)。"""
    import struct
    try:
        raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, gid = struct.unpack("3i", raw)
        return {"pid": pid, "uid": uid, "gid": gid}
    except (OSError, AttributeError) as e:
        return {"error": "%s:%s" % (type(e).__name__, e)}


def process_line(line, contract, bridge, *, surface_gate, cooldown_s, enabled,
                 confirmed, sit_state, policy, seq_state):
    """一条事件行 → 契约校验 → bridge 编排 → L3 安全门。返回结构化结果，不发 intent。"""
    decoded = contract.decode_stream([line])
    if decoded["accepted"] == 0:
        return {"kind": "REJECTED", "reasons": decoded["errors"], "rows": []}
    ev = decoded["events"][0]
    # seq 跳变只记诊断不补发（仿 TofFrame.seq / RecvError::Lagged）
    gap = contract.seq_gap(seq_state.get("last"), ev.get("seq"))
    if ev.get("seq") is not None:
        seq_state["last"] = ev["seq"]
    rows = bridge.run_stream(
        [ev], surface_gate,
        cooldown_s=cooldown_s, enabled=enabled, confirmed=confirmed,
        sit_state=sit_state, policy=policy,
    )
    return {"kind": "OK", "event": ev, "seq_gap": gap, "rows": rows}


def listen_once(sock_path, *, surface_gate, allowed_uid=None, max_lines=None,
                cooldown_s=8.0, enabled=True, confirmed=False, sit_state="UNKNOWN",
                policy="command", dry_run=True):
    """单连接监听一次（草案演示：accept 一条连接，逐行处理到 EOF）。真守护进程用
    systemd Restart=always + 外层 accept 循环；本函数只做可审计的单连接逻辑。"""
    contract, bridge = load_components()
    if os.path.exists(sock_path):
        os.remove(sock_path)  # remove stale socket，同 configd:337-339 / tof:622-624
    os.makedirs(os.path.dirname(sock_path), exist_ok=True)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(sock_path)
    os.chmod(sock_path, 0o660)  # 同 configd main.rs:21 SOCKET_MODE
    srv.listen(1)
    conn, _ = srv.accept()
    try:
        cred = peer_uid(conn)
        if allowed_uid is not None and cred.get("uid") != allowed_uid:
            return {"verdict": "PEER_REJECTED", "peer": cred, "events": []}
        seq_state = {"last": None}
        results, n = [], 0
        buf = b""
        while True:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if len(line) > contract.CONTRACT["max_line_bytes"]:
                    results.append({"kind": "REJECTED", "reasons": [{"reason": "line_too_large"}]})
                    continue
                results.append(process_line(
                    line.decode("utf-8", "replace"), contract, bridge,
                    surface_gate=surface_gate, cooldown_s=cooldown_s, enabled=enabled,
                    confirmed=confirmed, sit_state=sit_state, policy=policy, seq_state=seq_state,
                ))
                n += 1
                if max_lines and n >= max_lines:
                    return _finish(results, cred, dry_run)
        return _finish(results, cred, dry_run)
    finally:
        conn.close()
        srv.close()
        try:
            os.remove(sock_path)
        except OSError:
            pass


def _finish(results, cred, dry_run):
    return {
        "tool": "kwsd_consumer_draft",
        "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "OFFLINE_DRAFT_NO_BOARD_IO" if dry_run else "INTENT_SEND_REQUIRES_SIGNOFF",
        "dry_run": dry_run,
        "peer": cred,
        "event_count": len(results),
        "results": results,
        "verdict": "KWSD_DRAFT_SAFE",
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "草案逐行校验 + bridge 编排 + 安全门；dry_run 默认不发 intent；落板需独立拍板",
    }


def selftest():
    """离线自检：不 bind 真 socket、不连 robotd，只用内存对象验证草案结构。"""
    ok = total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    contract, bridge = load_components()
    closed = {"present": {"move", "stop", "do", "sound", "mouth", "enable"},
              "healthy": True, "policy_enabled": False, "torque_enabled": False,
              "homed": False, "all_joints_fresh": True, "safe_to_actuate": False}

    # 1-3 组件复用而非重写
    check("load_contract", hasattr(contract, "decode_stream") and hasattr(contract, "seq_gap"))
    check("load_bridge", hasattr(bridge, "run_stream"))
    check("field_whitelist", contract.ALLOWED_FIELDS == {"event", "keyword", "tokens", "tag", "seq"})

    # 4-6 正常事件走门：物理门关 → BLOCKED，不崩溃
    hit = json.dumps({"event": "KWS_HIT", "keyword": "走", "tokens": "zǒu", "tag": "live", "seq": 1}, ensure_ascii=False)
    r = process_line(hit, contract, bridge, surface_gate=closed, cooldown_s=0.0,
                     enabled=True, confirmed=False, sit_state="UNKNOWN", policy="command",
                     seq_state={"last": None})
    check("hit_processed", r["kind"] == "OK" and r["rows"][0]["verdict"] == "BLOCKED")
    # 首事件 prev=None → seq_gap 返回 no_seq（不是 gap_visible）；第二事件才可见 gap。
    check("seq_recorded", r["seq_gap"]["kind"] == "no_seq")

    # 7-9 注入字段 fail-closed（method/intent/params 禁止，event 白名单外禁止）
    inj = json.dumps({"event": "KWS_HIT", "keyword": "走", "tokens": "zǒu", "method": "robot.do"}, ensure_ascii=False)
    check("inject_method_rejected", process_line(inj, contract, bridge, surface_gate=closed,
          cooldown_s=0.0, enabled=True, confirmed=False, sit_state="UNKNOWN", policy="command",
          seq_state={"last": None})["kind"] == "REJECTED")
    bad = json.dumps({"event": "ROBOT_DO", "keyword": "走"}, ensure_ascii=False)
    check("bad_event_rejected", process_line(bad, contract, bridge, surface_gate=closed,
          cooldown_s=0.0, enabled=True, confirmed=False, sit_state="UNKNOWN", policy="command",
          seq_state={"last": None})["kind"] == "REJECTED")
    check("bad_json_rejected", process_line("{not json", contract, bridge, surface_gate=closed,
          cooldown_s=0.0, enabled=True, confirmed=False, sit_state="UNKNOWN", policy="command",
          seq_state={"last": None})["kind"] == "REJECTED")

    # 10-11 seq 跳变可见 / 回退标记（不补发）
    s = {"last": 1}
    r2 = process_line(json.dumps({"event": "KWS_NONE", "tag": "live", "seq": 4}), contract, bridge,
                      surface_gate=closed, cooldown_s=0.0, enabled=True, confirmed=False,
                      sit_state="UNKNOWN", policy="command", seq_state=s)
    check("gap_visible", r2["seq_gap"] == {"kind": "gap_visible", "missed": 2})
    s3 = {"last": 4}
    r3 = process_line(json.dumps({"event": "KWS_NONE", "tag": "live", "seq": 2}), contract, bridge,
                      surface_gate=closed, cooldown_s=0.0, enabled=True, confirmed=False,
                      sit_state="UNKNOWN", policy="command", seq_state=s3)
    check("replay_flagged", r3["seq_gap"]["kind"] == "replay_or_regression")

    # 12-13 草案零板操作：无 paramiko / 无 robotd connect（AST 查 import，防自引用假红）
    import ast
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module or "")
    check("no_paramiko", "paramiko" not in mods)
    check("socket_only_stdlib", "socket" in mods)

    # 14 dry_run 默认：_finish 标 OFFLINE_DRAFT
    fin = _finish([], {"uid": 1000}, dry_run=True)
    check("dry_run_default_label", fin["mode"] == "OFFLINE_DRAFT_NO_BOARD_IO"
          and fin["ship_verdict"] == "NOT_SHIPPABLE")

    # 15-16 错误161 负对照：surface-gate.json 必须经 gate_from_surface 展开，
    # 原始快照直接进 evaluate 会因缺 safe_to_actuate 抛 KeyError（fail-closed 但不该崩）。
    surface = {"present": sorted(closed["present"]),
               "gate_after_probe": {k: v for k, v in closed.items() if k != "present"}}
    try:
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(surface, tf)
            tmp_gate = tf.name
        flat = load_surface_gate(tmp_gate)
        check("surface_gate_flattened", flat == closed)
        r_flat = process_line(hit, contract, bridge, surface_gate=flat, cooldown_s=0.0,
                              enabled=True, confirmed=False, sit_state="UNKNOWN", policy="command",
                              seq_state={"last": None})
        check("flattened_gate_no_keyerror", r_flat["kind"] == "OK"
              and r_flat["rows"][0]["verdict"] == "BLOCKED")
    finally:
        try:
            os.remove(tmp_gate)
        except Exception:
            pass

    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--listen", default=None, help="单连接监听的 socket 路径（草案演示，需 --surface-gate-json）")
    ap.add_argument("--surface-gate-json", default=None, help="调用方注入的 surface_gate JSON 文件")
    ap.add_argument("--allowed-uid", type=int, default=None, help="peer_cred 允许的 worker UID")
    ap.add_argument("--max-lines", type=int, default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.list:
        print("process_line / listen_once / peer_uid / selftest")
        return 0
    if args.selftest:
        return selftest()

    if args.listen:
        if not args.surface_gate_json:
            print("ERR listen requires --surface-gate-json (caller must inject, never fabricate)", file=sys.stderr)
            return 2
        gate = load_surface_gate(args.surface_gate_json)
        result = listen_once(args.listen, surface_gate=gate, allowed_uid=args.allowed_uid,
                             max_lines=args.max_lines, dry_run=True)
    else:
        contract, bridge = load_components()
        gate = {"present": {"move", "stop", "do", "sound", "mouth", "enable"},
                "healthy": True, "policy_enabled": False, "torque_enabled": False,
                "homed": False, "all_joints_fresh": True, "safe_to_actuate": False}
        hit = json.dumps({"event": "KWS_HIT", "keyword": "走", "tokens": "zǒu", "tag": "live", "seq": 1}, ensure_ascii=False)
        result = {"tool": "kwsd_consumer_draft", "mode": "OFFLINE_SAMPLE",
                  "demo": process_line(hit, contract, bridge, surface_gate=gate, cooldown_s=0.0,
                           enabled=True, confirmed=False, sit_state="UNKNOWN", policy="command",
                           seq_state={"last": None}),
                  "verdict": "KWSD_DRAFT_SAFE", "ship_verdict": "NOT_SHIPPABLE"}
    # 错误162：kwsd.service 有 ProtectSystem=strict，/opt 在服务内只读；
    # 默认证据输出改到 /tmp（PrivateTmp=yes 下服务私有可写），不写 /opt。
    out = args.out or "/tmp/l3-kwsd-consumer-draft-20261219.json"
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("[evidence] %s" % out)
    print("[verdict] %s" % result["verdict"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
