#!/usr/bin/env python3
"""真机 WebRTC consumer 完整对拍：对 192.168.50.216:8443 走 welcome/list/startSession/offer/answer/ICE。

只读视频消费：建 PeerConnection 收 video track，**不创建 datachannel、不发任何 RPC**。
一手协议族：remote-webrtc.md:425-438；明文 ws://:233。
provenance = BOARD_LIVE_CONSUMER（真机信令+媒体探测，非本地 fixture）。
"""
import asyncio, base64, hashlib, json, os, sys, time
from datetime import datetime, timezone

import websockets
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.sdp import candidate_from_sdp

HOST = "192.168.50.216"
PORT = 8443
PEER = "md-live-consumer"
TIMEOUT = 20


def frame(obj):
    return json.dumps(obj, ensure_ascii=False)


def rtc_cand(c):
    r = candidate_from_sdp(c["candidate"])
    r.sdpMid = c.get("sdpMid")
    r.sdpMLineIndex = c.get("sdpMLineIndex", 0)
    return r


async def main():
    uri = "ws://%s:%d" % (HOST, PORT)
    log = {"provenance": "BOARD_LIVE_CONSUMER", "uri": uri,
           "started_at": datetime.now(timezone.utc).isoformat(),
           "frames_in": [], "frames_out": [], "errors": []}
    pc = RTCPeerConnection()
    video_frames = [0]
    ice_states = []

    @pc.on("iceconnectionstatechange")
    def on_ice():
        ice_states.append(pc.iceConnectionState)
        print("[ice]", pc.iceConnectionState, flush=True)

    @pc.on("track")
    def on_track(track):
        print("[track]", track.kind, flush=True)
        log["track_kind"] = track.kind

        async def consume():
            try:
                while True:
                    f = await track.recv()
                    video_frames[0] += 1
                    if video_frames[0] <= 3:
                        print("[video frame]", video_frames[0], f.width, "x", f.height, flush=True)
            except Exception as e:
                print("[track end]", type(e).__name__, flush=True)
        asyncio.ensure_future(consume())

    async with websockets.connect(uri, open_timeout=TIMEOUT) as ws:
        hello = {"type": "setPeerStatus", "peerId": PEER, "roles": ["consumer"], "meta": {}}
        await ws.send(frame(hello)); log["frames_out"].append(hello)
        print("[out] setPeerStatus", flush=True)

        # 1) welcome
        welcome = json.loads(await asyncio.wait_for(ws.recv(), TIMEOUT)); log["frames_in"].append(welcome)
        print("[in]", welcome.get("type"), flush=True)
        # 2) list → 发 list
        await ws.send(frame({"type": "list"})); log["frames_out"].append({"type": "list"})
        listing = json.loads(await asyncio.wait_for(ws.recv(), TIMEOUT)); log["frames_in"].append(listing)
        producers = listing.get("producers") or []
        print("[in] list producers=", [p.get("id") for p in producers], flush=True)
        if not producers:
            log["errors"].append("no_producer"); return dump(log, ice_states, video_frames, pc)
        pid = producers[0]["id"]
        log["producer"] = producers[0]

        # 3) startSession
        start = {"type": "startSession", "peerId": pid}
        await ws.send(frame(start)); log["frames_out"].append(start)
        print("[out] startSession", pid, flush=True)

        answer_sent = False
        deadline = time.time() + TIMEOUT
        while time.time() < deadline:
            # 媒体已通（ICE completed + 收到视频帧）即收尾，不再无限等帧。
            if pc.iceConnectionState in ("connected", "completed") and video_frames[0] >= 3:
                break
            raw = await asyncio.wait_for(ws.recv(), timeout=max(1, deadline - time.time()))
            msg = json.loads(raw); log["frames_in"].append(msg)
            t = msg.get("type")
            if t == "sessionStarted":
                print("[in] sessionStarted", msg.get("sessionId"), flush=True)
            elif t == "peer":
                if isinstance(msg.get("sdp"), dict):
                    sdp = msg["sdp"]
                    print("[in] SDP", sdp.get("type"), "len", len(sdp.get("sdp", "")), flush=True)
                    if sdp.get("type") == "offer" and not answer_sent:
                        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp["sdp"], type="offer"))
                        # 收窄 answer：只 recvonly 视频，不建 datachannel
                        m = [x for x in pc.getTransceivers()]
                        for tr in m:
                            if tr.receiver.track.kind == "video":
                                tr.direction = "recvonly"
                        answer = await pc.createAnswer()
                        await pc.setLocalDescription(answer)
                        ans = {"type": "peer", "sessionId": msg.get("sessionId"),
                               "sdp": {"type": "answer", "sdp": pc.localDescription.sdp}}
                        await ws.send(frame(ans)); log["frames_out"].append(
                            {"type": "peer", "sessionId": msg.get("sessionId"),
                             "sdp": {"type": "answer", "sdp_len": len(pc.localDescription.sdp)}})
                        log["answer_sdp_len"] = len(pc.localDescription.sdp)
                        answer_sent = True
                        print("[out] answer len", len(pc.localDescription.sdp), flush=True)
                        # 本地 ICE 候选回发（从完整 SDP 抽 host 候选）
                        for line in pc.localDescription.sdp.splitlines():
                            if line.startswith("a=candidate:"):
                                cand = {"type": "peer", "sessionId": msg.get("sessionId"),
                                        "ice": {"candidate": line[len("a="):],
                                                "sdpMLineIndex": 0}}
                                await ws.send(frame(cand)); log["frames_out"].append(
                                    {"type": "peer", "ice": {"candidate_len": len(line)}})
                    elif sdp.get("type") == "answer":
                        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp["sdp"], type="answer"))
                elif isinstance(msg.get("ice"), dict):
                    ice = msg["ice"]
                    try:
                        await pc.addIceCandidate(rtc_cand(ice))
                        log.setdefault("remote_ice_added", 0)
                        log["remote_ice_added"] += 1
                    except Exception as e:
                        log["errors"].append("ice_add:" + type(e).__name__ + ":" + str(e)[:80])
            elif t == "error":
                log["errors"].append("peer_error:" + str(msg)[:200]); print("[peer error]", str(msg)[:200], flush=True)

        # 留 8 秒收视频
        print("[wait] 8s for video...", flush=True)
        await asyncio.sleep(8)

    return dump(log, ice_states, video_frames, pc)


def dump(log, ice_states, video_frames, pc):
    log["finished_at"] = datetime.now(timezone.utc).isoformat()
    log["ice_states"] = ice_states
    log["pc_ice_state"] = pc.iceConnectionState
    log["pc_connection_state"] = pc.connectionState
    log["video_frames"] = video_frames[0]
    log["verdict"] = ("MEDIA_CONNECTED" if video_frames[0] > 0 and
                      pc.iceConnectionState in ("connected", "completed")
                      else "SIGNALLING_ONLY" if log.get("answer_sdp_len")
                      else "INCOMPLETE")
    out = os.environ.get("MD_WEBRTC_LIVE_OUT", "/tmp/md_webrtc_live_consumer_result.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=2)
    print("[VERDICT]", log["verdict"], "frames=", video_frames[0],
          "ice=", pc.iceConnectionState, "out=", out, flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except Exception as e:
        print("FATAL", type(e).__name__, str(e)[:300], flush=True)
        sys.exit(2)
