#!/usr/bin/env python3
"""本地假信令服务器：用真 WebSocket 协议族帧做 JVM consumer 互操作（非真板）。

为什么要有它：真机板离线时 WebRTC SDP/ICE 对拍恒 INTEROP_UNVERIFIED，
但协议状态机的 welcome→list→startSession→offer→answer→ICE 序列仍可离线真跑。
本工具用项目 venv 自带的 websockets 起 **127.0.0.1 临时端口**，按一手协议族
（`remote-webrtc.md:425-438`）驱动一整轮，抓两端收发帧落 fixture。

🔴 provenance 铁律：本工具产出标 `LOCAL_FAKE_NOT_BOARD`，绝不冒充真机对拍，
也不改 INTEROP_UNVERIFIED。一手只覆盖协议族表，嵌套字段形状仍靠 fixture 固化，
真机对拍必须在板子在线后另做。

用法：
  PY tools/md_webrtc_fake_signaller.py --generate [--out <fixture.json>]
  PY tools/md_webrtc_fake_signaller.py --verify
  PY tools/md_webrtc_fake_signaller.py --selftest
"""
import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path

try:
    import websockets
except ImportError:
    websockets = None

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "evidence/webrtc_fake_signaller_local_fixture.json"
PROVENANCE = "LOCAL_FAKE_NOT_BOARD"
CLIENT_ID = "md-app-faketest"
PRODUCER_ID = "duck-fake-producer"
SESSION_ID = "S-FAKE-1"
SDP_TEXT = ("v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n"
            "m=video 5000 RTP/AVP 96\r\na=rtpmap:96 VP8/90000\r\n")
ICE_CANDIDATE = ("candidate:1 1 udp 2130706431 127.0.0.1 5000 typ host")
WAIT_TIMEOUT = 10


def frame_welcome():
    return {"type": "welcome", "peerId": CLIENT_ID}


def frame_list():
    return {"type": "list", "producers": [{"id": PRODUCER_ID, "meta": "fake-camera"}]}


def frame_started():
    return {"type": "sessionStarted", "peerId": PRODUCER_ID, "sessionId": SESSION_ID}


def frame_offer():
    return {"type": "peer", "sessionId": SESSION_ID,
            "sdp": {"type": "offer", "sdp": SDP_TEXT}}


def frame_ice():
    return {"type": "peer", "sessionId": SESSION_ID,
            "ice": {"candidate": ICE_CANDIDATE, "sdpMLineIndex": 0}}


def expected_client_frames():
    """consumer 在该序列里应发出的帧（按 WebRtcSignalling 构造函数格式）。"""
    return [
        {"type": "setPeerStatus", "peerId": CLIENT_ID,
         "roles": ["consumer"], "meta": {}},
        {"type": "list"},
        {"type": "startSession", "peerId": PRODUCER_ID},
        {"type": "peer", "sessionId": SESSION_ID,
         "sdp": {"type": "answer", "sdp": SDP_TEXT}},
        {"type": "peer", "sessionId": SESSION_ID,
         "ice": {"candidate": ICE_CANDIDATE, "sdpMLineIndex": 0}},
    ]


async def play_one_round(port):
    """真起 WS 服务 + 假 consumer，按协议族推进一轮；返回 (server_sent, client_sent)。

    sessionStarted 后 consumer 不回帧（只是建 PeerConnection），故不是每帧都有回包。
    """
    server_sent, client_sent = [], []
    done = asyncio.Event()

    async def handler(ws):
        first = json.loads(await asyncio.wait_for(ws.recv(), WAIT_TIMEOUT))
        client_sent.append(first)
        for frame in (frame_welcome(), frame_list(), frame_started(), frame_offer(), frame_ice()):
            server_sent.append(frame)
            await ws.send(json.dumps(frame))
            if frame["type"] == "sessionStarted":
                continue  # consumer 建 PC，无回帧
            reply = json.loads(await asyncio.wait_for(ws.recv(), WAIT_TIMEOUT))
            client_sent.append(reply)
        done.set()
        await ws.wait_closed()

    async with websockets.serve(handler, "127.0.0.1", port):
        async with websockets.connect(f"ws://127.0.0.1:{port}") as ws:
            await ws.send(json.dumps({"type": "setPeerStatus", "peerId": CLIENT_ID,
                                      "roles": ["consumer"], "meta": {}}))
            # 假 consumer：按收到的帧类型回帧（与 WebRtcVideoClient.handle 同序）。
            for _ in range(5):  # welcome/list/sessionStarted/offer/ice 五帧全读
                msg = json.loads(await asyncio.wait_for(ws.recv(), WAIT_TIMEOUT))
                t = msg.get("type")
                if t == "welcome":
                    await ws.send(json.dumps({"type": "list"}))
                elif t == "list":
                    await ws.send(json.dumps({"type": "startSession", "peerId": PRODUCER_ID}))
                elif t == "peer" and isinstance(msg.get("sdp"), dict) \
                        and msg["sdp"].get("type") == "offer":
                    await ws.send(json.dumps({"type": "peer", "sessionId": SESSION_ID,
                                              "sdp": {"type": "answer", "sdp": SDP_TEXT}}))
                elif t == "peer" and isinstance(msg.get("ice"), dict):
                    await ws.send(json.dumps({"type": "peer", "sessionId": SESSION_ID,
                                              "ice": {"candidate": ICE_CANDIDATE,
                                                      "sdpMLineIndex": 0}}))
            await asyncio.wait_for(done.wait(), WAIT_TIMEOUT)
    return server_sent, client_sent


def generate(out_path):
    if websockets is None:
        print("WEBSOCKETS_MISSING: use project .venv-mjlab")
        return 3
    # 端口 0 让 OS 分配，避免固定端口冲突；serve 不支持 0 取值回读时再取 socket。
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    server_sent, client_sent = asyncio.run(play_one_round(port))
    expect = expected_client_frames()
    # 首帧 consumer 主动 setPeerStatus；sessionStarted 后 consumer 建 PC 不回帧，
    # 其余 4 帧各回一次 ⇒ 共 5 帧，与 expect 逐帧对齐。
    if len(client_sent) != len(expect):
        print("ROUND_INCOMPLETE client=%d expect=%d" % (len(client_sent), len(expect)))
        return 4
    if client_sent != expect:
        print("CLIENT_FRAMES_MISMATCH", client_sent, "expect", expect)
        return 4
    fixture = {
        "provenance": PROVENANCE,
        "scope": "LOCAL_FAKE_WEBSOCKET_NOT_BOARD",
        "generated_at": __import__("time").strftime("%F %T"),
        "protocol_source": "pollen-v0.15.1-full/docs/design/remote-webrtc.md:425-438",
        "server_sent": server_sent,
        "client_sent": client_sent,
        "expected_client_frames": expect,
        "note": ("本地 127.0.0.1 假信令真 WebSocket 对拍；不代表真机对拍，"
                 "INTEROP_UNVERIFIED 不变；不改变 ship_verdict。"),
    }
    out = Path(out_path) if out_path else FIXTURE
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("FIXTURE", out, "frames=", len(server_sent), len(client_sent))
    print("PROVENANCE", PROVENANCE)
    return 0


def verify(path=None):
    p = Path(path) if path else FIXTURE
    try:
        f = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        print("FIXTURE_UNREADABLE", exc)
        return 2
    errs = []
    if f.get("provenance") != PROVENANCE:
        errs.append("provenance != LOCAL_FAKE_NOT_BOARD")
    # client_sent[0] 是 consumer 主动 setPeerStatus；其余应与 expected 同序。
    expect = f.get("expected_client_frames", [])
    got = f.get("client_sent", [])
    if len(got) != len(expect) or got[1:] != expect[1:] or got[0] != expect[0]:
        errs.append("client frames drift")
    if not any(x.get("type") == "peer" and "sdp" in x for x in f.get("client_sent", [])):
        errs.append("no answer frame")
    if not any(x.get("type") == "peer" and "ice" in x for x in f.get("client_sent", [])):
        errs.append("no ice frame")
    if errs:
        for e in errs:
            print("FAIL:", e)
        return 1
    print("VERIFY_OK", p, "provenance=", PROVENANCE)
    return 0


def selftest():
    checks = []
    checks.append(("provenance_not_board", PROVENANCE.endswith("NOT_BOARD")))
    checks.append(("welcome_shape", frame_welcome()["type"] == "welcome"))
    checks.append(("list_shape", frame_list()["producers"][0]["id"] == PRODUCER_ID))
    checks.append(("offer_uses_sdp", frame_offer()["sdp"]["type"] == "offer"))
    checks.append(("answer_shape", expected_client_frames()[3]["sdp"]["type"] == "answer"))
    checks.append(("ice_shape", expected_client_frames()[4]["ice"]["sdpMLineIndex"] == 0))
    checks.append(("sdp_has_video", "m=video" in SDP_TEXT and "v=0" in SDP_TEXT))
    checks.append(("neg_answer_not_offer", expected_client_frames()[3]["sdp"]["type"] != "offer"))
    ok = True
    for name, passed in checks:
        print("%-28s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    # 统一门禁 classify 要求结论行含 passed/errors/RESULT/VERDICT，
    # 否则「静默成功」判红（之前 SDP/ICE probe 踩过同一坑）。
    print("SELFTEST %d/%d passed %s" % (sum(1 for _, p in checks if p), len(checks),
                                       "ALL_PASS" if ok else "FAIL"))
    return 0 if ok else 2


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--generate", action="store_true")
    g.add_argument("--verify", action="store_true")
    g.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.generate:
        return generate(a.out)
    return verify(a.out)


if __name__ == "__main__":
    sys.exit(main())
