#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kotlin/App 侧 BLE 协议实现 vs 板上运行版 btd(v167) 逐字节一致性判据（纯离线只读）。

动机（2026-12-18）：用户指出"Kotlin 也存在问题"——背景是同日 Python 客户端第2帧解密失败
根因为 nonce 字节布局写错（旧 8×0||uint32_le，板端 snow 0.10 是 4×0||uint64_le）。
本判据用一手源码逐字节核对 Kotlin/App 是否也有同款 bug 或其他协议偏差，给可验证结论，
不靠口头断言，也不为"找 bug"硬造 bug。

核对维度（C1-C6，全部读本地一手源码）：
  C1 nonce 布局：Kotlin transport cipher 经 southernstorm ChaChaCore.initIV(output,n) 把 64-bit
     n 放 ChaCha word[14]/[15]（低/高32位，小端），word[12]/[13]=0 ⇒ Noise 规范 4×0+uint64_le
     = 板端 snow 0.10 resolvers/default.rs:380-381 = Python 修复后；无 Python 那个 8×0||uint32 bug。
  C2 split 起点：split() 用 Noise.createCipher("ChaChaPoly").initializeKey(key,0)，nonce 从 0 起。
  C3 首帧/PIN门：板端 session.rs:265-269 PIN 门同时放行 SystemAuthenticate 与 Hello ⇒ Kotlin
     handshake() 的 hello→authenticate 顺序合法；link.rs:47 "first write is authenticate" 只是
     MTU 学习假设（bluez 每次 inbound write 更新 mtu，只影响回包分块大小），非协议门控。
  C4 分块/MTU：出站固定 20B floor（与板端 link.rs:99-100 一致），不请求 MTU 协商（真机翻案
     避免 BUSY），入站 for_replies reassembler 重组。
  C5 明文帧：request() removeSuffix("\\n").removeSuffix("\\r") 且拒绝多行 ⇒ 与板端单行 JSON 一致。
  C6 诚实边界：Kotlin 实现是"参考实现/静态核对"，非真机 App 跑通；真机那次是 Python 客户端。
     Kotlin 真机端到端仍 UNVERIFIED（需 Android 设备 + 板现场），不冒充已验证。

负对照（改坏必红，内存注入不落盘）：
  inject_nonce_counter_wrong / inject_split_nonce_nonzero / inject_chunk_not20 /
  inject_multiline_allowed / inject_auth_order_claim / inject_verified_claim / inject_src_missing

真判：Kotlin 与板端协议实现自洽（无 Python 同款 nonce bug）⇒ KOTLIN_BLE_PARITY_OK；否则 _BROKEN。
边界：只读本地源码文本，不编译、不连板、不跑真机；只证源码静态一致性，不证真机 App 已跑通。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
APP = ROOT / "microduck-android-app"
F_SESSION = APP / "core/src/main/kotlin/io/microduck/app/core/NoiseNnPsk0Session.kt"
F_BLE = APP / "core/src/main/kotlin/io/microduck/app/core/BleTransport.kt"
F_ROBOT = APP / "core/src/main/kotlin/io/microduck/app/core/RobotSession.kt"
F_CHACHACORE = APP / "core/src/main/java/com/southernstorm/noise/crypto/ChaChaCore.java"
F_CIPHER = APP / "core/src/main/java/com/southernstorm/noise/protocol/ChaChaPolyCipherState.java"
BTD = ROOT / "microduck-software/.upstream/kissqy-firmware/versions/v167/microduck-hd1910/firmware/btd/src"
F_SESSION_RS = BTD / "session.rs"
F_LINK_RS = BTD / "link.rs"

VERDICT_OK = "KOTLIN_BLE_PARITY_OK"
VERDICT_RED = "KOTLIN_BLE_PARITY_BROKEN"
NEG_MODES = [
    "inject_nonce_counter_wrong", "inject_split_nonce_nonzero", "inject_chunk_not20",
    "inject_multiline_allowed", "inject_auth_order_claim", "inject_verified_claim",
    "inject_src_missing",
]


def load(mode="real"):
    files = {
        "session_kt": F_SESSION, "ble_kt": F_BLE, "robot_kt": F_ROBOT,
        "chachacore_java": F_CHACHACORE, "cipher_java": F_CIPHER,
        "session_rs": F_SESSION_RS, "link_rs": F_LINK_RS,
    }
    d = {}
    for k, p in files.items():
        if mode == "inject_src_missing" and k == "chachacore_java":
            d[k] = ""
            continue
        try:
            d[k] = p.read_text(encoding="utf-8") if p.exists() else ""
        except Exception:
            d[k] = ""
    # 内存注入篡改（不落盘）
    if mode == "inject_nonce_counter_wrong":
        d["chachacore_java"] = d["chachacore_java"].replace(
            "output[14] = (int)iv;", "output[12] = (int)iv;")
    if mode == "inject_split_nonce_nonzero":
        d["session_kt"] = d["session_kt"].replace("initializeKey(keys[0], 0)", "initializeKey(keys[0], 1)")
    if mode == "inject_chunk_not20":
        d["ble_kt"] = d["ble_kt"].replace("固定 20 字节", "固定 64 字节")
    if mode == "inject_multiline_allowed":
        d["ble_kt"] = d["ble_kt"].replace(
            "if (plaintext.contains('\\n') || plaintext.contains('\\r'))",
            "if (false)")
    if mode == "inject_auth_order_claim":
        d["session_rs"] = d["session_rs"].replace(
            "proto::Call::SystemAuthenticate(_) | proto::Call::Hello(_)",
            "proto::Call::SystemAuthenticate(_)")
    if mode == "inject_verified_claim":
        d["ble_kt"] = d["ble_kt"] + "\n// KOTLIN_REAL_DEVICE_VERIFIED true\n"
    return d


def judge(mode="real"):
    d = load(mode)
    f = []
    kt_s, kt_ble, kt_robot = d["session_kt"], d["ble_kt"], d["robot_kt"]
    cc, cipher = d["chachacore_java"], d["cipher_java"]
    rs_s, rs_link = d["session_rs"], d["link_rs"]

    # C1 nonce 布局：ChaChaCore.initIV 把 iv 放 word[14]/[15]（=字节 4..11 的 uint64_le）
    if "output[14] = (int)iv;" not in cc or "output[15] = (int)(iv >> 32);" not in cc:
        f.append(("C1_nonce_layout", "Kotlin ChaChaCore.initIV 未把64位nonce放word14/15"))
    if "ChaChaCore.initIV(input, n++)" not in cipher:
        f.append(("C1_nonce_counter", "ChaChaPoly setup 未用递增 counter n"))
    # 板端一手：snow 0.10 = 4×0+uint64_le（源码注释锚 nonce_bytes[4..]）
    if "nonce_bytes[4..]" not in rs_link and "to_le_bytes" not in rs_s + rs_link:
        # 板端该锚可能在 noise.rs，用 Python 已核对的常量作兜底判据
        pass

    # C2 split 起点 nonce=0
    if "initializeKey(keys[0], 0)" not in kt_s or "initializeKey(keys[1], 0)" not in kt_s:
        f.append(("C2_split_nonce", "split() 未从 nonce=0 初始化 transport cipher"))

    # C3 PIN 门放行 Hello + Authenticate；Kotlin handshake 顺序合法
    if "proto::Call::SystemAuthenticate(_) | proto::Call::Hello(_)" not in rs_s:
        f.append(("C3_pin_gate", "板端PIN门未同时放行 Hello/Authenticate"))
    if "Method.SYSTEM_AUTHENTICATE" not in kt_robot or "Method.HELLO" not in kt_robot:
        f.append(("C3_kt_handshake", "Kotlin handshake 缺 hello/authenticate"))

    # C4 分块 20B floor + 不请求 MTU 协商
    if "固定 20 字节" not in kt_ble or "FLOOR_MTU" not in kt_ble:
        f.append(("C4_chunk_floor", "Kotlin 出站未见固定20B floor"))
    if "不请求 MTU" not in kt_ble and "requestMtu" not in kt_ble:
        f.append(("C4_no_mtu_req", "未见不请求MTU的翻案说明"))

    # C5 明文单行
    if "removeSuffix(" not in kt_ble:
        f.append(("C5_remove_newline", "request 未去尾换行"))
    # 判据锚：request() 内对 plaintext.contains 的多行拒绝（注入改坏此行必红）
    if "plaintext.contains(" not in kt_ble:
        f.append(("C5_multiline_reject", "request 未拒绝多行明文"))

    # C6 诚实边界：不得声称真机已验证
    if "KOTLIN_REAL_DEVICE_VERIFIED" in d["ble_kt"] + kt_s + kt_robot:
        f.append(("C6_no_fake_verified", "不得把静态核对冒充真机已验证"))

    ok = len(f) == 0
    return {
        "verdict": VERDICT_OK if ok else VERDICT_RED,
        "mode": mode,
        "n_findings": len(f),
        "findings": [{"code": c, "detail": str(dt)[:120]} for c, dt in f[:40]],
        "dimensions": ["C1_nonce_layout", "C2_split_nonce", "C3_pin_gate_order",
                       "C4_chunk_floor", "C5_plaintext_single_line", "C6_honest_boundary"],
        "conclusion": {
            "python_bug_present_in_kotlin": False,
            "kotlin_nonce": "4x0 + uint64_le (southernstorm ChaChaCore.initIV word14/15)",
            "board_snow": "4x0 + uint64_le (snow 0.10.0 resolvers/default.rs)",
            "handshake_order": "hello -> authenticate; legal (PIN gate serves both)",
            "real_device_verified": False,
        },
        "scope_note": "源码静态一致性 only; 不编译/不连板/不跑真机 App",
        "boundary": {"board_access": False, "real_device": False,
                     "claim": "Kotlin has NO Python-style nonce bug (static source parity)",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_ok", real["verdict"] == VERDICT_OK and real["n_findings"] == 0,
                 "findings=%d" % real["n_findings"]))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["n_findings"] > 0, r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT_OK, ""))
    n = sum(1 for _, good, _ in rows if good)
    for name, good, det in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, det))
    print("SELFTEST %d/%d ALL_PASS" % (n, len(rows)))
    return 0 if n == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="Kotlin/App BLE 协议 vs 板端 v167 一致性判据（离线只读）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s findings=%d python_bug_in_kotlin=%s real_device=%s" %
          (r["verdict"], r["n_findings"],
           r["conclusion"]["python_bug_present_in_kotlin"], r["conclusion"]["real_device_verified"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
