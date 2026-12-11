#!/usr/bin/env python3
"""WebRTC SDP/ICE 离线对拍探针（不是板子、不是真机对拍）。

用户要求：「真机对拍先做 ICE 和 SDP，板子在线了再跑」。本工具把两件事分开：

1) `--generate`（需要 aiortc，临时 venv 即可）在本机起两个本地 PeerConnection，
   真实走一遍 offer → answer → host ICE 候选交换 → ICE connected，把真实
   SDP 文本与候选行固化成 fixture。**只证明本地 WebRTC 栈的 SDP/ICE 自洽**，
   绝不代表已与 mediad / 板上固件互通。
2) `--verify`（纯标准库）离线校验 fixture 的 SDP/ICE 结构与协议消息形状，
   并跑负对照（改坏必红）。板子在线后另做真机 SDP/ICE 对拍，结果单独记录。

一手依据（本地快照，未编造）：
- `.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/design/remote-webrtc.md:418-432`
  gst-plugins-rs 0.15.3 信令 JSON 带 type 标签、camelCase；peer 消息承载 SDP/ICE。
- 同文档 :20-21 `a=group:BUNDLE video0 application1`、`a=sctp-port:5000`、
  `control` datachannel —— 这是**机器人侧**的形状，本 fixture 是 aiortc 本地栈，
  不冒充该形状。
- 同文档 :232/241 信令零鉴权、"Not fine in a home"；本工具不发任何 RPC。

用法：
  <aiortc-python> tools/md_webrtc_sdp_ice_probe.py --generate
  python tools/md_webrtc_sdp_ice_probe.py --verify
  python tools/md_webrtc_sdp_ice_probe.py --selftest
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / "evidence" / "webrtc_sdp_ice_local_fixture.json"

CAND_RE = re.compile(
    r"^candidate:(\S+)\s+(\d+)\s+(\S+)\s+(\d+)\s+(\S+)\s+(\d+)\s+typ\s+(host|srflx|prflx|relay)(?:\s+.*)?$"
)
SDP_REQUIRED = ("v=0", "o=", "s=", "t=", "m=")


def _candidate_lines(sdp: str) -> list[str]:
    return [ln.strip() for ln in sdp.splitlines() if ln.strip().startswith("a=candidate:")]


def _candidate_fields(line: str) -> dict | None:
    body = line[len("a="):] if line.startswith("a=") else line
    m = CAND_RE.match(body)
    if not m:
        return None
    return {
        "foundation": m.group(1), "component": int(m.group(2)), "transport": m.group(3),
        "priority": int(m.group(4)), "address": m.group(5), "port": int(m.group(6)),
        "typ": m.group(7), "candidate": body,
    }


def _sdp_ok(sdp: str) -> bool:
    lines = sdp.splitlines()
    if not any(ln.startswith("v=0") for ln in lines):
        return False
    for prefix in SDP_REQUIRED[1:]:
        if not any(ln.startswith(prefix) for ln in lines):
            return False
    if not any(ln.startswith("m=video") for ln in lines):
        return False
    return True


def _local_lan_candidates(sdp: str) -> list[str]:
    """只保留本机 LAN IPv4 候选，避免 IPv6/VPN 候选把本地 ICE 带偏。

    本机实测 candidate 含 fd0a:... / 2.0.1.1 / 公网 srflx；本地对拍只需要
    192.168.1.x 一条。这里是**测试夹具筛选**，不是对机器人 SDP 的假设。
    """
    out = []
    for ln in _candidate_lines(sdp):
        f = _candidate_fields(ln)
        if f and f["typ"] == "host" and f["address"].startswith("192.168.1."):
            out.append(ln)
    return out


def _candidates_from_sdp(sdp: str) -> list[dict]:
    mid = next((ln.split(":", 1)[1] for ln in sdp.splitlines() if ln.startswith("a=mid:")), "0")
    return [{
        "candidate": _candidate_fields(ln)["candidate"],
        "sdpMid": mid, "sdpMLineIndex": 0,
    } for ln in _local_lan_candidates(sdp)]


def _signalling_messages(fixture: dict) -> list[dict]:
    """按一手协议族回放一条 consumer 会话，Sdp/ICE 值全部来自 fixture。"""
    offer = fixture["offer_sdp"]
    answer = fixture["answer_sdp"]
    cands = fixture["ice_candidates"]["answerer"]
    if not cands:
        return []
    return [
        {"type": "welcome", "peerId": "local-answerer"},
        {"type": "list", "producers": [{"id": "local-offerer", "meta": {"name": "local"}}]},
        {"type": "startSession", "peerId": "local-offerer"},
        {"type": "sessionStarted", "peerId": "local-offerer", "sessionId": "S-LOCAL"},
        {"type": "peer", "sessionId": "S-LOCAL", "sdp": {"type": "offer", "sdp": offer}},
        {"type": "peer", "sessionId": "S-LOCAL", "sdp": {"type": "answer", "sdp": answer}},
        {"type": "peer", "sessionId": "S-LOCAL", "ice": {
            "candidate": cands[0]["candidate"], "sdpMLineIndex": cands[0]["sdpMLineIndex"],
        }},
    ]


def verify(fixture: dict) -> list[str]:
    """返回错误列表；空列表=通过。纯标准库，不依赖 aiortc。"""
    errs: list[str] = []
    if fixture.get("provenance") != "LOCAL_AIORTC_NOT_BOARD":
        errs.append("fixture provenance 必须是 LOCAL_AIORTC_NOT_BOARD（禁止冒充真机）")
    for key in ("offer_sdp", "answer_sdp"):
        sdp = fixture.get(key)
        if not isinstance(sdp, str) or not _sdp_ok(sdp):
            errs.append(f"{key} SDP 结构不合法（v/o/s/t/m=video 缺项）")
    groups = fixture.get("ice_candidates", {})
    for side in ("offerer", "answerer"):
        cs = groups.get(side)
        if not isinstance(cs, list) or not cs:
            errs.append(f"{side} 没有 ICE 候选")
            continue
        for c in cs:
            if _candidate_fields(c.get("candidate", "")) is None:
                errs.append(f"{side} ICE 候选格式非法：{c.get('candidate', '')[:60]}")
            if c.get("sdpMLineIndex") is None:
                errs.append(f"{side} ICE 候选缺 sdpMLineIndex")
    if not fixture.get("ice_connected", False):
        errs.append("本地 ICE 未 connected：不能宣称 SDP/ICE 离线对拍通过")
    msgs = _signalling_messages(fixture)
    if len(msgs) != 7 or not all(isinstance(m.get("type"), str) for m in msgs):
        errs.append("信令回放序列不完整")
    if msgs[4]["sdp"]["type"] != "offer" or msgs[5]["sdp"]["type"] != "answer":
        errs.append("offer/answer 方向错误（producer offer、consumer answer）")
    if any("robot.move" in json.dumps(m) for m in msgs):
        errs.append("回放序列含写类 RPC（只读 consumer 不得发）")
    return errs


async def _wait_for(predicate, timeout: float = 12.0) -> bool:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return predicate()


async def generate() -> dict:
    try:
        from aiortc import RTCPeerConnection, RTCSessionDescription
        from aiortc.sdp import candidate_from_sdp
    except ImportError as e:
        raise SystemExit("需要 aiortc：用临时 venv 安装后以该解释器运行 --generate") from e

    def as_rtc(c: dict):
        rtc = candidate_from_sdp(c["candidate"])
        rtc.sdpMid = c["sdpMid"]
        rtc.sdpMLineIndex = c["sdpMLineIndex"]
        return rtc

    offerer, answerer = RTCPeerConnection(), RTCPeerConnection()

    offerer.addTransceiver("video", direction="sendonly")
    offer = await offerer.createOffer()
    await offerer.setLocalDescription(offer)
    if not await _wait_for(lambda: offerer.iceGatheringState == "complete"):
        raise SystemExit("offerer ICE gathering 超时")
    offer_full = offerer.localDescription.sdp
    offer_cands = _candidates_from_sdp(offer_full)
    if not offer_cands:
        raise SystemExit("offerer SDP 无 192.168.1.x host 候选，本地对拍无法进行")

    # aiortc 在 remote description 无候选时不会给 answer 收齐 host 候选（实测只有
    # a=end-of-candidates）⇒ 这里用完整 offer SDP 驱动 answer 收集；候选交换仍单独做。
    await answerer.setRemoteDescription(RTCSessionDescription(sdp=offer_full, type="offer"))
    answer = await answerer.createAnswer()
    await answerer.setLocalDescription(answer)
    if not await _wait_for(lambda: answerer.iceGatheringState == "complete"):
        raise SystemExit("answerer ICE gathering 超时")
    answer_full = answerer.localDescription.sdp
    await offerer.setRemoteDescription(RTCSessionDescription(sdp=answer_full, type="answer"))
    answer_cands = _candidates_from_sdp(answer_full)
    if not answer_cands:
        raise SystemExit("answerer SDP 无 192.168.1.x host 候选，本地对拍无法进行")

    # 真交换 ICE：双方各自把对方候选 addIceCandidate（不是只做字符串比对）。
    for c in answer_cands:
        await offerer.addIceCandidate(as_rtc(c))
    for c in offer_cands:
        await answerer.addIceCandidate(as_rtc(c))
    icec = {"offerer": offer_cands, "answerer": answer_cands}
    connected = await _wait_for(
        lambda: offerer.iceConnectionState in ("connected", "completed")
        and answerer.iceConnectionState in ("connected", "completed")
    )
    fixture = {
        "provenance": "LOCAL_AIORTC_NOT_BOARD",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "note": "本机两个 WebRTC peer 的真实 SDP/ICE；不是 mediad、不是板子、不是真机对拍。",
        "offer_sdp": offer_full,
        "answer_sdp": answer_full,
        "ice_candidates": icec,
        "ice_connected": connected,
        "ice_states": {"offerer": offerer.iceConnectionState, "answerer": answerer.iceConnectionState},
    }
    await offerer.close()
    await answerer.close()
    return fixture


def selftest() -> int:
    """负对照：改坏必须变红，否则守卫自己就是假绿。"""
    from copy import deepcopy
    base = {
        "provenance": "LOCAL_AIORTC_NOT_BOARD",
        "offer_sdp": "v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n",
        "answer_sdp": "v=0\r\no=- 3 4 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n",
        "ice_candidates": {
            "offerer": [{"candidate": "candidate:1 1 udp 2122260223 127.0.0.1 5000 typ host", "sdpMLineIndex": 0}],
            "answerer": [{"candidate": "candidate:2 1 udp 2122260223 127.0.0.1 5001 typ host", "sdpMLineIndex": 0}],
        },
        "ice_connected": True,
    }
    cases: list[tuple[str, dict, bool]] = [
        ("正常 fixture 通过", base, True),
        ("改 provenance 必红", {**base, "provenance": "BOARD_CAPTURED"}, False),
        ("删 m=video 必红", {**base, "offer_sdp": base["offer_sdp"].replace("m=video", "m=audio")}, False),
        ("坏 ICE 行必红", {**deepcopy(base), "ice_candidates": {
            "offerer": [{"candidate": "candidate:bad", "sdpMLineIndex": 0}],
            "answerer": base["ice_candidates"]["answerer"]}}, False),
        ("ICE 未连必红", {**base, "ice_connected": False}, False),
    ]
    # 真 fixture 也纳入自检：守卫必须校验实际落盘的本地 SDP/ICE，而不只是合成夹具。
    if FIXTURE.exists():
        try:
            real = json.loads(FIXTURE.read_text(encoding="utf-8"))
            cases.append(("真实落盘 fixture 校验", real, True))
        except (OSError, ValueError) as e:
            cases.append((f"真实落盘 fixture 读取失败 {type(e).__name__}", {}, False))
    failed = 0
    for name, data, want_pass in cases:
        got = not verify(data)
        ok = got == want_pass
        print(("PASS" if ok else "FAIL") + " " + name)
        if not ok:
            failed += 1
    print(f"SELFTEST {len(cases) - failed}/{len(cases)} passed")
    return 0 if failed == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--generate", action="store_true", help="用 aiortc 生成真实本地 SDP/ICE fixture")
    ap.add_argument("--verify", action="store_true", help="纯标准库校验 fixture（默认）")
    ap.add_argument("--selftest", action="store_true", help="负对照自检")
    ap.add_argument("--out", default=str(FIXTURE))
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.generate:
        f = asyncio.run(generate())
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(f, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"GENERATED {out} ice_connected={f['ice_connected']} states={f['ice_states']}")
        return 0 if f["ice_connected"] else 2
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    errs = verify(data)
    if errs:
        for e in errs:
            print("FAIL " + e)
        return 1
    print(f"VERIFY_OK {FIXTURE_NAME} (LOCAL_AIORTC_NOT_BOARD, 非真机对拍)")
    return 0


FIXTURE_NAME = "webrtc_sdp_ice_local_fixture.json"

if __name__ == "__main__":
    sys.exit(main())
