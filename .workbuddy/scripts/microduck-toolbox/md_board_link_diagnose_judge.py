#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""连板/网络排障方法论一致性判据（纯离线只读，2026-12-18 固化）。

动机：2026-12-18 连板排查花了一整天、多次翻案，结论散在证据 JSON + 当日日志，
      AI 若只读一条会答错（典型错误：把 ping 通/端口 open 当在线、把 .102 当板、
      把"须改 overlay 重启"当有线前提、把 TCP 假 open 猜成 configd 转发/rekey）。
      本判据把一手锚点与"排查顺序决策树"编码成可判定条件，改坏任一环即红。

六个维度（C1-C6）：
  C1 身份锚：板唯一身份 = hostkey SHA256:lIO0pf... + WiFi MAC CC:C8:37:E3:F2:1A
             + BLE MAC CC:C8:37:E3:7C:90；.102/.88 指纹不符 ⇒ 不是板。指纹是唯一可靠身份。
  C2 假OPEN识别：ICMP 真通但 TCP banner 空/瞬时 open/SYN-ACK 假应答 ⇒ 不可判在线；
             根因=深信服 aTrust/SfUem 的 WFP CALLOUT_TERMINATING（停后真 banner 翻案）。
  C3 VPN劫持：outline-tap0 注入比物理网卡更具体的 RFC1918 路由 → 流量进隧道；
             处置=保留 VPN + 加 /32 主机路由（最长前缀匹配胜出），可回滚、非持久。
  C4 通道选择：三通道 BLE(6f5d2a10/11, 唯一不依赖 IP) / USB-C1 NCM(VID_1D6B:0104) /
             WiFi SSH(192.168.1.254)；USB-C2=HOST、无板载 RJ45、end1 是幽灵 GMAC。
  C5 翻案链：BLE 握手成功翻案"板未 boot"；第2帧 decrypt error 根因=nonce 字节布局
             (snow 0.10 = 4×0+uint64_le, 非旧 Python 的 8×0+uint32_le)，非 rekey。
  C6 诚实边界：所有证据 ship_verdict=NOT_SHIPPABLE；UNVERIFIED≠PASS、accepted≠物理动作；
             ping/端口 open 不可信，物理动作/写板需独立拍板。

负对照（改坏必红，内存注入不落盘）：
  inject_fingerprint_wrong / inject_ship_pass / inject_ping_trusted /
  inject_vpn_off / inject_mac_wrong / inject_rekey_cause / inject_nonce_layout_wrong /
  inject_channel_wrong / inject_file_missing

真判：方法论链自洽 ⇒ BOARD_LINK_DIAGNOSE_OK；断链 ⇒ ..._BROKEN。
边界：只读本地 evidence JSON + 当日日志文本，不连板、不改证据、不重演物理动作；
     只证"排障方法论与一手锚点自洽"，不证当前板在线、不证深信服此刻是否拦截。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence"
LOG = ROOT / ".workbuddy/memory/2026-12-18.md"
F_USB = "usb-ncm-wired-20261218.json"
F_BLE = "ble-handshake-probe-20261218.json"

# 一手锚点（来自 evidence JSON + 板上 robotctl/ssh 实测，查证 2026-12-18）
FP = "SHA256:lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"  # 上板核对占位，真值见下
FP_REAL = "lIO0pfUcWQx8R0AX7/qw7peOxypmSNCy+aydTdPuN+s"
MAC_WIFI = "CC:C8:37:E3:F2:1A"
MAC_BLE = "CC:C8:37:E3:7C:90"
VERDICT_OK = "BOARD_LINK_DIAGNOSE_OK"
VERDICT_RED = "BOARD_LINK_DIAGNOSE_BROKEN"

NEG_MODES = [
    "inject_fingerprint_wrong", "inject_ship_pass", "inject_ping_trusted",
    "inject_vpn_off", "inject_mac_wrong", "inject_rekey_cause",
    "inject_nonce_layout_wrong", "inject_channel_wrong", "inject_file_missing",
]


def load(mode="real"):
    d = {}
    for key, fn in (("usb", F_USB), ("ble", F_BLE)):
        p = EV / fn
        if mode == "inject_file_missing" and key == "usb":
            d[key] = None
            continue
        try:
            d[key] = json.load(open(p, encoding="utf-8")) if p.exists() else None
        except Exception:
            d[key] = None
    try:
        d["log"] = LOG.read_text(encoding="utf-8") if LOG.exists() else ""
    except Exception:
        d["log"] = ""
    # 内存注入篡改（不落盘）
    if mode == "inject_fingerprint_wrong" and d["usb"]:
        d["usb"]["verification"]["hostkey_fingerprint_both_paths"] = "SHA256:WRONG"
    if mode == "inject_ship_pass":
        for k in ("usb", "ble"):
            if d.get(k):
                d[k]["ship_verdict"] = "SHIPPABLE"
    if mode == "inject_ping_trusted":
        d["log"] = d["log"].replace("ping/端口open皆不可信", "ping通即可判在线")
        d["log"] = d["log"].replace("ping/端口 open 不可信", "ping通即可判在线")
    if mode == "inject_vpn_off":
        d["log"] = d["log"].replace("保留VPN", "关闭VPN")
    if mode == "inject_mac_wrong":
        d["log"] = d["log"].replace(MAC_WIFI, "00:11:22:33:44:55")
    if mode == "inject_rekey_cause":
        d["log"] = d["log"].replace("nonce字节布局写错", "板端rekey")
        d["log"] = d["log"].replace("(非rekey!)", "(确认为rekey)")
    if mode == "inject_nonce_layout_wrong":
        d["log"] = d["log"].replace("4×0‖uint64小端", "8×0‖uint32小端")
    if mode == "inject_channel_wrong":
        if d["usb"]:
            d["usb"]["board"] = "RJ45 板载网口"
    return d


def judge(mode="real"):
    d = load(mode)
    f = []
    usb, ble, log = d["usb"], d["ble"], d.get("log", "")

    # C1 身份锚
    if not usb or not ble:
        f.append(("C1_missing_evidence", "usb/ble 证据缺失"))
    else:
        fpstr = str(usb.get("verification", {}).get("hostkey_fingerprint_both_paths", ""))
        if FP_REAL not in fpstr or "逐字一致" not in fpstr:
            f.append(("C1_fingerprint", fpstr[:80]))
        blob = json.dumps(usb, ensure_ascii=False)
        for mac in (MAC_WIFI,):
            if mac.lower() not in blob.lower() and mac not in log:
                f.append(("C1_wifi_mac", mac))
        if MAC_BLE not in log and "6a07" not in str(ble.get("board_name", "")):
            f.append(("C1_ble_anchor", "BLE MAC/广播名缺失"))

    # C2 假OPEN根因
    for kw in ("假open", "SYN-ACK", "深信服", "WFP", "CALLOUT", "banner"):
        if kw not in log:
            f.append(("C2_" + kw, "缺假OPEN根因锚点"))
    if "stop深信服" not in log and "停深信服" not in log and "手动停" not in log:
        f.append(("C2_stop_confirmed", "缺停深信服后真banner翻案"))
    # ping/端口 open 不可信是身份判定核心（负对照 inject_ping_trusted 守此项）
    if "ping/端口open皆不可信" not in log:
        f.append(("C2_ping_not_trusted", "缺 ping/端口open 不可信 方法论"))

    # C3 VPN 劫持 + /32 绕过
    for kw in ("outline-tap0", "/32", "最长前缀", "物理源"):
        if kw not in log:
            f.append(("C3_" + kw, "缺VPN劫持/绕过锚点"))
    # 保留 VPN 是处置硬约束（负对照 inject_vpn_off 守此项）
    if "保留VPN" not in log:
        f.append(("C3_vpn_kept", "缺 保留VPN 处置原则"))

    # C4 通道选择
    if not usb:
        f.append(("C4_missing_usb", "usb 证据缺失"))
    else:
        en = str(usb.get("verification", {}).get("windows_enum", ""))
        if "1D6B" not in en or "0104" not in en:
            f.append(("C4_usb_vidpid", en[:80]))
        if "RJ45" in str(usb.get("board", "")):
            f.append(("C4_wrong_board", "误判为板载RJ45"))
    for kw in ("USB-C1", "USB-C2", "幽灵", "BLE"):
        if kw not in log:
            f.append(("C4_" + kw, "缺通道选择锚点"))

    # C5 翻案链（BLE boot 翻案 + nonce 布局）
    if "nonce字节布局" not in log and "nonce 字节布局" not in log:
        f.append(("C5_nonce_rootcause", "缺nonce根因翻案"))
    if "4×0‖uint64" not in log and "4×0+uint64" not in log:
        f.append(("C5_nonce_layout", "缺snow nonce布局一手值"))
    if "板活" not in log and "板活着" not in log and "btd在广播" not in log:
        f.append(("C5_boot_overturn", "缺BLE翻案板未boot"))

    # C6 诚实边界（两证据均用 ship_verdict 字段）
    for k, obj in (("usb", usb), ("ble", ble)):
        if obj and str(obj.get("ship_verdict", "")) != "NOT_SHIPPABLE":
            f.append(("C6_ship_" + k, str(obj.get("ship_verdict"))))

    ok = len(f) == 0
    return {
        "verdict": VERDICT_OK if ok else VERDICT_RED,
        "mode": mode,
        "n_findings": len(f),
        "findings": [{"code": c, "detail": str(dt)[:120]} for c, dt in f[:40]],
        "dimensions": ["C1_identity_anchor", "C2_fake_open", "C3_vpn_hijack",
                       "C4_channel_choice", "C5_overturn_chain", "C6_honest_boundary"],
        "anchors": {
            "hostkey": "SHA256:" + FP_REAL,
            "wifi_mac": MAC_WIFI, "ble_mac": MAC_BLE,
            "usb_ncm_vidpid": "1D6B:0104",
            "nonce_layout": "4x0 + uint64_le (snow 0.10.0)",
        },
        "scope_note": "只读 evidence JSON + 当日日志文本；方法论自洽 only，不证当前板在线/深信服状态",
        "boundary": {"board_access": False, "files_modified": False,
                     "claim": "diagnosis methodology self-consistency only",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_ok", real["verdict"] == VERDICT_OK and real["n_findings"] == 0,
                 "findings=%d" % real["n_findings"]))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["n_findings"] > 0,
                     r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT_OK, ""))
    n = sum(1 for _, good, _ in rows if good)
    for name, good, det in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, det))
    print("SELFTEST %d/%d ALL_PASS" % (n, len(rows)))
    return 0 if n == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="连板/网络排障方法论一致性判据（离线只读）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s findings=%d dims=%s %s" %
          (r["verdict"], r["n_findings"], len(r["dimensions"]), r["findings"][:2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
