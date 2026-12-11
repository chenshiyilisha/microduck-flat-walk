#!/usr/bin/env python3
"""真机 WebRTC 信令只读握手探针：证明 LAN 可达 + 协议族 + producer 在线。

只发 setPeerStatus(consumer) + list，读 welcome/list 两帧后主动断开。
**不 startSession、不建 PeerConnection、不收视频、不驱动机器人**——纯只读发现。

一手依据：
  pollen-v0.15.1-full/docs/design/remote-webrtc.md:233
    "webrtcsink's own signaller defaults to ws://127.0.0.1:8443";
    :240 "LAN client connects to the same server directly"
    ⇒ **明文 ws://，不是 wss://**。板上 TLS 握手被 RST 是预期行为，
      用 wss:// 探测失败不能反推「信令不可用」。
  :247-253 第一段固件无鉴权（any peer can start a session）；
    pollen-main 改成 loopback-only，故**板上固件版本必须先核**。
  remote-webrtc.md:425-438 协议族帧（type 标签、camelCase）。

用法：
  PY md_webrtc_live_hello.py --host 192.168.50.216 [--port 8443]
  PY md_webrtc_live_hello.py --selftest       # 假服务真跑 + 负对照，不需要板
  PY md_webrtc_live_hello.py --out <json>     # 落盘证据

证据等级：真机握手成功 = LAN_SIGNALLING_REACHABLE，不等于 INTEROP_PASS；
SDP/ICE/DTLS-SRTP 媒体面另行对拍，未做前 INTEROP 保持 UNVERIFIED。
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import websockets
except ImportError:
    websockets = None

HERE = Path(__file__).resolve().parent
PROVENANCE_HINT = "BOARD_WS_HANDSHAKE"
PEER_ID = "md-live-probe"
HELLO_TIMEOUT = 8
WELCOME_TYPES = ("welcome", "list")


class ProbeError(RuntimeError):
    pass


def hello_frame(peer_id=PEER_ID):
    return {"type": "setPeerStatus", "peerId": peer_id,
            "roles": ["consumer"], "meta": {}}


def list_frame():
    return {"type": "list"}


async def probe(host, port=8443, peer_id=PEER_ID, timeout=HELLO_TIMEOUT):
    """返回 {frames, producer_ids, verified}。只读，不发 startSession。"""
    if websockets is None:
        raise ProbeError("websockets_missing")
    uri = "ws://%s:%d" % (host, port)
    frames = []
    try:
        async with websockets.connect(uri, open_timeout=timeout) as ws:
            await ws.send(json.dumps(hello_frame(peer_id)))
            for _ in WELCOME_TYPES:
                raw = await asyncio.wait_for(ws.recv(), timeout=timeout)
                msg = json.loads(raw)
                frames.append(msg)
                if msg.get("type") == "welcome":
                    await ws.send(json.dumps(list_frame()))
            # 不 startSession：主动关连接，机器人侧无新会话。
    except Exception as e:
        raise ProbeError("ws_%s: %s" % (type(e).__name__, str(e)[:160])) from e
    welcome = next((f for f in frames if f.get("type") == "welcome"), {})
    listing = next((f for f in frames if f.get("type") == "list"), {})
    producers = listing.get("producers")
    if not isinstance(producers, list):
        raise ProbeError("missing_producers_list")
    ids = [p.get("id") for p in producers if isinstance(p, dict) and p.get("id")]
    verified = bool(welcome.get("peerId") and ids)
    return {
        "uri": uri,
        "frames": frames,
        "producer_ids": ids,
        "producer_meta": [p.get("meta") for p in producers if isinstance(p, dict)],
        "verified": verified,
    }


def judge(res):
    """verdict 只到 LAN_SIGNALLING_REACHABLE，绝不升级成 INTEROP_PASS。"""
    if not res.get("verified"):
        return "SIGNALLING_INCOMPLETE"
    return "LAN_SIGNALLING_REACHABLE"


# ---------- 自检：假服务真跑 + 负对照 ----------

async def _fake_server_ok(port):
    got = []

    async def handler(ws):
        first = json.loads(await ws.recv())
        got.append(first)
        await ws.send(json.dumps({"type": "welcome", "peerId": "fake-peer"}))
        got.append(json.loads(await ws.recv()))
        await ws.send(json.dumps({"type": "list", "producers": [
            {"id": "fake-producer", "meta": {"api_version": "40"}}]}))
        await ws.wait_closed()

    async with websockets.serve(handler, "127.0.0.1", port):
        res = await probe("127.0.0.1", port=port)
    return got, res


async def _fake_server_bad(port):
    async def handler(ws):
        await ws.recv()
        await ws.send(json.dumps({"type": "welcome", "peerId": "fake-peer"}))
        await ws.recv()
        await ws.send(json.dumps({"type": "list", "producers": []}))
        await ws.wait_closed()

    async with websockets.serve(handler, "127.0.0.1", port):
        return await probe("127.0.0.1", port=port)


def selftest():
    if websockets is None:
        print("SELFTEST_FAIL websockets_missing")
        return 2
    results = []

    def ok(name, cond):
        results.append((name, bool(cond)))
        print(("  OK  " if cond else "  FAIL") + " " + name)

    got, res = asyncio.run(_fake_server_ok(18443))
    ok("hello_frame_shape", got and got[0] == hello_frame(PEER_ID))
    ok("list_frame_sent", len(got) > 1 and got[1] == list_frame())
    ok("verified_with_producer", res["verified"] and res["producer_ids"] == ["fake-producer"])
    ok("verdict_capped", judge(res) == "LAN_SIGNALLING_REACHABLE")
    ok("cap_not_interop_pass", "INTEROP_PASS" not in str(judge(res)))

    bad = asyncio.run(_fake_server_bad(18444))
    ok("negative_empty_producers", not bad["verified"] and judge(bad) == "SIGNALLING_INCOMPLETE")

    try:
        asyncio.run(probe("127.0.0.1", port=1, timeout=2))
        ok("negative_bad_port_rejected", False)
    except ProbeError:
        ok("negative_bad_port_rejected", True)

    passed = sum(1 for _, c in results if c)
    print("SELFTEST %d/%d" % (passed, len(results)))
    return 0 if passed == len(results) else 1


def main():
    ap = argparse.ArgumentParser(description="真机 WebRTC 信令只读握手探针")
    ap.add_argument("--host", default="192.168.50.216")
    ap.add_argument("--port", type=int, default=8443)
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    try:
        res = asyncio.run(probe(args.host, args.port))
    except ProbeError as e:
        print("PROBE_FAIL", e)
        return 2
    verdict = judge(res)
    print("URI", res["uri"])
    for f in res["frames"]:
        print("FRAME", json.dumps(f, ensure_ascii=False)[:400])
    print("PRODUCERS", json.dumps(res["producer_ids"], ensure_ascii=False))
    print("VERDICT", verdict, "(NOT INTEROP_PASS)")
    if args.out:
        payload = {
            "provenance": PROVENAGE_SAFE(),
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "host": args.host, "port": args.port,
            "verdict": verdict, "result": res,
            "boundary": "LAN 信令可达；SDP/ICE/DTLS-SRTP 媒体面未验证，INTEROP 仍 UNVERIFIED。",
        }
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print("EVIDENCE", out)
    return 0


def PROVENAGE_SAFE():
    return PROVENANCE_HINT


if __name__ == "__main__":
    sys.exit(main())
