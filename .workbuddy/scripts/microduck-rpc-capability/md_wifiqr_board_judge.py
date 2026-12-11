#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wifi-qr 真机验证判定器（离线可测 + CLI 真跑）。

对 md_wifi_qr_board_probe.py 的板侧证据判定：
  PASS 需同时满足：
    1. dep_status=OK（隔离依赖已装）
    2. 5 个模块全 import OK
    3. net.status 真连（status=OK 且 result 有 ip4/state）
    4. 负对照：假 socket 必须 REJECTED（connect_failed），假成功 ⇒ EVIDENCE_INVALID
    5. media.frame OK 且 uyvy_header_ok=true（1280×720 等 header 自洽）
  任一关键项失败 ⇒ UNVERIFIED（不误判 PASS）。
  另外把 api_version=40 单列记录（版本协商修复的板上实证），不作为阻断项。

CLI: --selftest | --run F
"""
import argparse
import json
import sys

CORE5 = {"parse", "decode", "ipc", "state", "run"}


def judge(facts):
    checks = {}
    # 1) 依赖
    checks["deps_ok"] = facts.get("dep_status") == "OK"
    # 2) 5 模块 import
    mods = facts.get("module_imports") or {}
    checks["core5_import"] = CORE5.issubset({k for k, v in mods.items() if v == "OK"})
    # 3) net.status 真连
    ns = facts.get("net_status") or {}
    nsres = ns.get("result") or {}
    checks["net_status_live"] = (ns.get("status") == "OK"
                                 and bool(nsres.get("ip4")) and bool(nsres.get("state")))
    # 4) 负对照（必须先验）
    neg = facts.get("negative_control") or {}
    neg_ok = neg.get("status") == "REJECTED" and "connect_failed" in (neg.get("error") or "")
    if not neg_ok:
        return {"verdict": "EVIDENCE_INVALID", "reason": "negative control not REJECTED",
                "negative_control": neg, "checks": checks}
    checks["negative_control"] = True
    # 5) media.frame
    mf = facts.get("media_frame") or {}
    checks["media_frame_ok"] = (mf.get("status") == "OK" and mf.get("uyvy_header_ok") is True)

    if all(checks.values()):
        return {"verdict": "WIFI_QR_BOARD_PASS",
                "api_version_on_board": facts.get("hello_api_version"),
                "net": {"ip4": nsres.get("ip4"), "ssid": nsres.get("ssid")},
                "frame": {"w": mf.get("width"), "h": mf.get("height"),
                          "rotate": mf.get("rotate"), "bytes": mf.get("format_bytes")},
                "checks": checks, "negative_control": "PASS"}
    return {"verdict": "UNVERIFIED", "checks": checks, "negative_control": "PASS",
            "failed": [k for k, v in checks.items() if not v]}


def _selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    def base():
        return {"dep_status": "OK",
                "module_imports": {"parse": "OK", "decode": "OK", "ipc": "OK", "state": "OK", "run": "OK"},
                "net_status": {"status": "OK", "result": {"ip4": "192.168.50.216", "state": "connected", "ssid": "WiFi"}},
                "negative_control": {"status": "REJECTED", "error": "IpcError: connect_failed"},
                "media_frame": {"status": "OK", "uyvy_header_ok": True, "width": 1280, "height": 720,
                                "rotate": 90, "format_bytes": 1843200},
                "hello_api_version": 40}

    j = judge(base())
    ck("baseline_verdict", j["verdict"], "WIFI_QR_BOARD_PASS")
    ck("baseline_frame_bytes", j["frame"]["bytes"], 1843200)

    # 负对照：假 socket 假成功 ⇒ EVIDENCE_INVALID
    bad_neg = base(); bad_neg["negative_control"] = {"status": "INVALID_PASS"}
    ck("fake_neg_invalid", judge(bad_neg)["verdict"], "EVIDENCE_INVALID")
    # 依赖缺失 ⇒ UNVERIFIED
    bad_dep = base(); bad_dep["dep_status"] = "DEPENDENCY_MISSING"
    ck("dep_missing_unverified", judge(bad_dep)["verdict"], "UNVERIFIED")
    # 模块缺一个 ⇒ UNVERIFIED
    bad_mod = base(); bad_mod["module_imports"] = {k: v for k, v in base()["module_imports"].items() if k != "ipc"}
    ck("module_missing_unverified", judge(bad_mod)["verdict"], "UNVERIFIED")
    # net.status 未连 ⇒ UNVERIFIED
    bad_net = base(); bad_net["net_status"] = {"status": "OK", "result": {"state": "disconnected", "ip4": ""}}
    ck("net_down_unverified", judge(bad_net)["verdict"], "UNVERIFIED")
    # media.frame header 不自洽 ⇒ UNVERIFIED
    bad_frame = base(); bad_frame["media_frame"] = {"status": "OK", "uyvy_header_ok": False}
    ck("bad_frame_unverified", judge(bad_frame)["verdict"], "UNVERIFIED")

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    if args.run:
        with open(args.run, encoding="utf-8") as f:
            facts = json.load(f)
        print(json.dumps(judge(facts), ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
