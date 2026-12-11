#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WebRTC 只读视频 consumer 安全门禁（stdlib-only）。

一手依据（本地快照，不编造）：
 · pollen-v0.15.1-full/docs/design/remote-webrtc.md:232/241
   信令零鉴权、ws:// 明文，"Not fine in a home"；
 · pollen-main/docs/design/remote-webrtc.md:3-8
   新固件把信令/控制台绑 127.0.0.1，LAN 直连不再工作；
 · 同文档 :425-438 gst-plugins-rs 0.15.3 协议族（type 标签 + camelCase）。

锁死的边界（每条都有真负对照，改坏必红）：
 ① 只做 consumer：数据通道不发任何 RPC，DATA_CHANNEL_RPC_ALLOWED 恒 false；
 ② 协议方向：consumer 发 startSession 不带 offer（机器人发 offer，我们回 answer）；
 ③ 风险如实标注：UI 与安全常量必须含"零鉴权"提示，不能伪装成安全通道；
 ④ 生产网络配置全禁明文；仅 debug 显式列出板子 IP；
 ⑤ 无真实视频轨时占位不隐藏，不画假画面。

verdict: OK / NOT_PASS / UNVERIFIED_ARTIFACTS_ABSENT；末尾 RESULT: N errors。
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
FILES = {
    "wire": BASE / "core/src/main/kotlin/io/microduck/app/core/WebRtcSignalling.kt",
    "client": BASE / "app/src/main/kotlin/io/microduck/app/webrtc/WebRtcVideoClient.kt",
    "drive": BASE / "app/src/main/kotlin/io/microduck/app/DriveActivity.kt",
    "placeholder": BASE / "app/src/main/kotlin/io/microduck/app/PreviewPlaceholderView.kt",
    "gradle": BASE / "app/build.gradle.kts",
    "ns_main": BASE / "app/src/main/res/xml/network_security_config.xml",
    "ns_debug": BASE / "app/src/debug/res/xml/network_security_config.xml",
    "policy": BASE / "core/src/main/kotlin/io/microduck/app/core/AiDebugPolicy.kt",
}


def load_all() -> dict[str, str]:
    return {k: p.read_text(encoding="utf-8") if p.is_file() else "" for k, p in FILES.items()}


def code_only(src: str) -> str:
    """去 Kotlin/XML 注释，但**保护字符串字面量**（ws:// 里的 // 曾被误当注释删掉）。

    守卫字面量不得被注释自匹配（项目铁律）；同时字符串里的内容必须保留，
    否则 SECURITY_NOTICE 的「零鉴权」会被整行吞掉 ⇒ 假红。
    """
    strings = re.findall(r'"(?:\\.|[^"\\])*"', src)
    for i, s in enumerate(strings):
        src = src.replace(s, f"__WEBRTC_STR_{i}__", 1)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"//[^\n]*", "", src)
    src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
    for i, s in enumerate(strings):
        src = src.replace(f"__WEBRTC_STR_{i}__", s)
    return src


def body_of(src: str, signature: str) -> str:
    i = src.find(signature)
    if i < 0:
        return ""
    j = src.find("{", i)
    if j < 0:
        return ""
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[j:k + 1]
    return src[j:]


def evaluate(src: dict[str, str], quiet: bool = False) -> tuple[str, list[str]]:
    errs: list[str] = []

    def need(cond: bool, msg: str) -> None:
        if not cond:
            errs.append(msg)

    for k, p in FILES.items():
        need(bool(src.get(k)), f"{k} 缺失或为空：{p}")
    if any(not src.get(k) for k in FILES):
        if not quiet:
            print("VERDICT = UNVERIFIED_ARTIFACTS_ABSENT")
        return "UNVERIFIED_ARTIFACTS_ABSENT", errs

    wire = code_only(src["wire"])
    client = code_only(src["client"])
    drive = code_only(src["drive"])
    placeholder = code_only(src["placeholder"])
    gradle = code_only(src["gradle"])
    ns_main = code_only(src["ns_main"])
    ns_debug = code_only(src["ns_debug"])
    policy = code_only(src["policy"])

    # ① 只读 consumer 安全闸门
    need("const val SIGNALLING_PORT = 8443" in wire, "信令端口不是一手 8443")
    need("DATA_CHANNEL_RPC_ALLOWED = false" in wire, "数据通道 RPC 开关不是恒 false（可发写命令）")
    need("零鉴权" in wire and "LAN" in wire, "安全常量未写明零鉴权/LAN 风险")
    dc_body = body_of(client, "onDataChannel(")
    need(bool(dc_body), "WebRtcVideoClient 未实现 onDataChannel 忽略闸门")
    if dc_body:
        # 控制通道只记录：不得 send / 不得调用任何 RPC 构造
        need("send(" not in dc_body, "onDataChannel 内出现 send(（视频通道可发 RPC，越权）")
        need("robot.move" not in dc_body and "robot.do" not in dc_body,
             "onDataChannel 内出现写类方法名")
        need("忽略" in client, "控制通道未在代码中标明被忽略")

    # ② 协议方向：consumer 不主动发 offer
    start_body = body_of(wire, "fun startSession(")
    need(bool(start_body) and "offer" not in start_body.lower(),
         "startSession 附带 offer（一手：机器人 producer 发 offer）")
    need("answer" in wire and "Type.OFFER" in client,
         "缺 answer 构造/offer 应答（无法回应 producer offer）")
    need("sessionId" in wire and "candidate" in wire, "缺 session/ICE 处理")

    # ③ 生产明文闸门
    need('cleartextTrafficPermitted="false"' in ns_main,
         "生产 network_security_config 未全禁明文")
    need('192.168.1.102' in ns_debug, "debug 未显式放行板子地址（真机连不上）")
    need('cleartextTrafficPermitted="true"' in ns_debug, "debug 未放行 ws:// 明文")

    # ④ UI：风险提示 + 占位降级 + 销毁断开
    need("SECURITY_NOTICE" in drive, "DriveActivity 未展示零鉴权风险")
    need("showVideoConnectDialog" in drive, "DriveActivity 无视频接入入口")
    need("videoPlaceholder?.visibility" in drive, "UI 未在视频状态时切换占位")
    need("webRtc?.disconnect()" in drive, "onDestroy 未断开 WebRTC（泄漏）")
    need("取景框占位：视频通道未接入" in placeholder,
         "占位视图失去「非实时视频」语义（会误导用户以为已有画面）")

    # ⑤ 依赖坐标经一手核验（Maven metadata / 镜像 POM 均 200）
    need("io.github.webrtc-sdk:android:150.7871.09" in gradle, "WebRTC 依赖坐标不符一手核验值")
    need("com.squareup.okhttp3:okhttp:4.12.0" in gradle, "WebSocket 信令依赖缺失")

    # ⑥ 写类 RPC 仍被 AI 禁止（不得因接入 WebRTC 放宽）
    # FORBIDDEN_METHODS 是 linkedSetOf(...) 表达式体，不是函数体，用圆括号提取。
    fm = re.search(r"FORBIDDEN_METHODS[^=]*=\s*linkedSetOf\(([^)]*)\)", policy, re.S)
    forbidden = fm.group(1) if fm else ""
    need("Method.ROBOT_MOVE" in forbidden and "Method.ROBOT_DO" in forbidden,
         "AiDebugPolicy 写类禁止集合被削弱")

    verdict = "NOT_PASS" if errs else "OK"
    if not quiet:
        print(f"VERDICT = {verdict}")
        print(f"RESULT: {len(errs)} errors")
    return verdict, errs


def selftest(src: dict[str, str]) -> list[tuple[str, bool]]:
    """注入式负对照：每个安全边界改坏，判据必须变红。"""
    def variant(**kw: str) -> dict[str, str]:
        return {**src, **kw}

    wire = src.get("wire", "")
    client = src.get("client", "")
    drive = src.get("drive", "")
    ns_main = src.get("ns_main", "")
    cases = [
        ("负对照:数据通道开关改 true 必红",
         variant(wire=wire.replace("DATA_CHANNEL_RPC_ALLOWED = false", "DATA_CHANNEL_RPC_ALLOWED = true"))),
        ("负对照:startSession 带 offer 必红",
         variant(wire=wire.replace(
             'fun startSession(peerId: String): String =\n        "{\\"type\\":\\"startSession\\",\\"peerId\\":\\"${escape(peerId)}\\"}"',
             'fun startSession(peerId: String): String =\n        "{\\"type\\":\\"startSession\\",\\"offer\\":\\"fake\\"}"'))),
        ("负对照:onDataChannel 内 send 必红",
         variant(client=client.replace(
             "publish(State.SESSION, \"已忽略", "socket?.send(\"robot.move\"); publish(State.SESSION, \"已忽略"))),
        ("负对照:删零鉴权提示必红",
         variant(wire=wire.replace('"WebRTC 信令零鉴权', '"WebRTC 信令安全'))),
        ("负对照:生产放行明文必红",
         variant(ns_main=ns_main.replace('cleartextTrafficPermitted="false"',
                                         'cleartextTrafficPermitted="true"'))),
        ("负对照:删 UI 风险提示必红",
         variant(drive=drive.replace("SECURITY_NOTICE", "NOTICE"))),
        ("负对照:删 onDestroy 断开必红",
         variant(drive=drive.replace("webRtc?.disconnect()", "webRtc?.noop()"))),
    ]
    out: list[tuple[str, bool]] = []
    for label, evidence in cases:
        verdict, errs = evaluate(evidence, quiet=True)
        out.append((label, verdict != "OK" and len(errs) > 0))
    base_v, base_e = evaluate(src, quiet=True)
    out.append(("正对照:未改动源码零错误", base_v == "OK" and not base_e))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    src = load_all()
    verdict, errs = evaluate(src)
    for e in errs:
        print("  ERROR  " + e)
    rc = 1 if errs or verdict != "OK" else 0
    if args.selftest:
        print("\n=== 注入式负对照 ===")
        checks = selftest(src)
        for label, ok in checks:
            print(("  PASS  " if ok else "  FAIL  ") + label)
            if not ok:
                rc = 1
        n = sum(1 for _, ok in checks if ok)
        print(f"SELFTEST: {n}/{len(checks)} passed")
    return rc


if __name__ == "__main__":
    sys.exit(main())
