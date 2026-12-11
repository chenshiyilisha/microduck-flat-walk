#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""依赖固定化判定器（离线可测 + CLI 真跑）。

对 persist-verify.json 判定：模拟重启清空 /tmp 后，链条仍从固定路径跑通才算 PASS。
  PASS 条件：
    1. tmp_hidden=true（确实模拟了 /tmp 丢失）+ tmp_restored=true（可回滚）
    2. all_from_base=true 且 8 个模块/依赖 __file__ 全在 /opt/robot/wifi-qr
    3. has_supported_set=true（修复版模块，非 bug 旧版）
    4. net.status=OK + media.frame OK & header_ok + 假 socket REJECTED
  任一失败 ⇒ UNVERIFIED；负对照假成功 ⇒ EVIDENCE_INVALID。

CLI: --selftest | --run F
"""
import argparse
import json
import sys

BASE = "/opt/robot/wifi-qr"
EXPECT = {"numpy", "PIL", "zxingcpp", "parse", "decode", "ipc", "state", "run"}


def judge(facts):
    checks = {}
    checks["tmp_hidden"] = facts.get("tmp_hidden") is True
    checks["tmp_restored"] = facts.get("tmp_restored") is True
    checks["all_from_base"] = facts.get("all_from_base") is True
    checks["has_supported_set"] = facts.get("has_supported_set") is True

    imps = facts.get("imports") or {}
    checks["all_8_imported"] = EXPECT.issubset({k for k, v in imps.items()
                                                if isinstance(v, dict) and v.get("ok")})
    checks["all_8_from_base"] = all(
        isinstance(imps.get(k), dict) and imps[k].get("from_base") is True for k in EXPECT)

    neg = facts.get("negative_control") or {}
    neg_ok = neg.get("status") == "REJECTED" and "IpcError" in (neg.get("error") or "")
    if not neg_ok:
        return {"verdict": "EVIDENCE_INVALID", "reason": "negative control not REJECTED",
                "negative_control": neg, "checks": checks}
    checks["negative_control"] = True

    ns = facts.get("net_status") or {}
    checks["net_status_live"] = ns.get("status") == "OK" and bool(ns.get("ip4"))
    mf = facts.get("media_frame") or {}
    checks["media_frame_ok"] = (mf.get("status") == "OK" and mf.get("header_ok") is True
                                and mf.get("bytes") == 1843200)

    failed = [k for k, v in checks.items() if not v]
    if not failed:
        return {"verdict": "PERSIST_CHAIN_PASS", "base": BASE,
                "frame": {"w": mf.get("width"), "h": mf.get("height"), "bytes": mf.get("bytes")},
                "checks": checks, "negative_control": "PASS"}
    return {"verdict": "UNVERIFIED", "checks": checks, "failed": failed,
            "negative_control": "PASS"}


def _selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    def base():
        imps = {k: {"ok": True, "from_base": True} for k in EXPECT}
        return {"tmp_hidden": True, "tmp_restored": True, "all_from_base": True,
                "has_supported_set": True, "imports": imps,
                "negative_control": {"status": "REJECTED", "error": "IpcError"},
                "net_status": {"status": "OK", "ip4": "192.168.50.216"},
                "media_frame": {"status": "OK", "header_ok": True, "bytes": 1843200,
                                "width": 1280, "height": 720}}

    j = judge(base())
    ck("baseline", j["verdict"], "PERSIST_CHAIN_PASS")
    # 负对照：tmp 没隐藏 ⇒ UNVERIFIED
    b = base(); b["tmp_hidden"] = False
    ck("tmp_not_hidden", judge(b)["verdict"], "UNVERIFIED")
    # 没恢复 ⇒ UNVERIFIED（破坏可回滚性）
    b = base(); b["tmp_restored"] = False
    ck("tmp_not_restored", judge(b)["verdict"], "UNVERIFIED")
    # 某模块不是从固定路径加载 ⇒ UNVERIFIED
    b = base(); b["imports"]["ipc"] = {"ok": True, "from_base": False}
    ck("module_not_from_base", judge(b)["verdict"], "UNVERIFIED")
    # bug 旧版模块 ⇒ UNVERIFIED
    b = base(); b["has_supported_set"] = False
    ck("bug_old_module", judge(b)["verdict"], "UNVERIFIED")
    # 负对照假成功 ⇒ EVIDENCE_INVALID
    b = base(); b["negative_control"] = {"status": "INVALID_PASS"}
    ck("fake_neg_invalid", judge(b)["verdict"], "EVIDENCE_INVALID")
    # 帧 header 不自洽 ⇒ UNVERIFIED
    b = base(); b["media_frame"] = {"status": "OK", "header_ok": False, "bytes": 999}
    ck("bad_frame", judge(b)["verdict"], "UNVERIFIED")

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
