#!/usr/bin/env python3
"""配对 PIN 变更证据判定器（离线可测 + CLI 真跑）。

额外硬守卫：证据里 PIN 字段必须是 <redacted:...>，出现明文直接 PIN_EVIDENCE_LEAK，
不能因为「写成功了」就放过凭据落盘。

CLI: --selftest | --run EVIDENCE.json
"""
import argparse
import json
import sys


def _redacted(v):
    return isinstance(v, str) and v.startswith("<redacted:")


def judge_pin(facts):
    if not isinstance(facts, dict):
        return {"verdict": "EVIDENCE_INVALID", "reason": "facts not dict"}

    # 凭据不落盘守卫：主 pin 字段与写响应里的 pin 都必须脱敏
    if "pin" in facts and not _redacted(facts["pin"]):
        return {"verdict": "PIN_EVIDENCE_LEAK", "reason": "top-level PIN is plaintext"}
    wr = (facts.get("write_as_btd") or {}).get("rpc", {}).get("result") or {}
    if "pin" in wr and not _redacted(wr["pin"]):
        return {"verdict": "PIN_EVIDENCE_LEAK", "reason": "write response PIN is plaintext"}

    before = facts.get("before") or {}
    w = (facts.get("write_as_btd") or {}).get("rpc") or {}
    v = facts.get("verify_as_btd") or {}
    vr = v.get("rpc") or {}
    neg = (facts.get("negative_control") or {}).get("rpc") or {}

    if before.get("is_default") is not True:
        return {"verdict": "PIN_CHANGE_ABORTED_INVALID",
                "reason": "baseline was not factory default; evidence cannot prove a safe change"}
    if neg.get("status") == "OK":
        return {"verdict": "EVIDENCE_INVALID", "reason": "nobody negative control could write PIN"}
    if (w.get("status") != "OK" or vr.get("status") != "OK"
            or v.get("is_default") is not False
            or v.get("matches_expected") is not True
            or v.get("pin_length") != 6
            or facts.get("verdict") != "PIN_CHANGED"):
        return {"verdict": "PIN_CHANGE_NOT_VERIFIED",
                "write": w.get("status"), "verify": vr.get("status"),
                "matches": v.get("matches_expected"), "default": v.get("is_default")}
    return {"verdict": "PIN_CHANGE_VERIFIED",
            "reason": "btd wrote PIN, btd verified is_default=false and value match, nobody refused",
            "negative_control": "PASS", "pin_redacted": True}


def _good():
    return {
        "before": {"status": "OK", "is_default": True, "pin_length": 6},
        "write_as_btd": {"user": "btd", "uid": 987,
                         "rpc": {"status": "OK",
                                 "result": {"is_default": False, "pin": "<redacted:6>"}}},
        "verify_as_btd": {"user": "btd", "uid": 987, "rpc": {"status": "OK"},
                          "is_default": False, "matches_expected": True, "pin_length": 6},
        "negative_control": {"user": "nobody", "uid": 65534,
                             "rpc": {"status": "TRANSPORT_ERROR"}},
        "verdict": "PIN_CHANGED", "pin": "<redacted:6>",
    }


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    ck("verified", judge_pin(_good())["verdict"], "PIN_CHANGE_VERIFIED")
    bad = _good()
    bad["pin"] = "123456"  # 通用假值，绝不写真实 PIN
    ck("plaintext_top", judge_pin(bad)["verdict"], "PIN_EVIDENCE_LEAK")
    bad = _good()
    bad["write_as_btd"]["rpc"]["result"]["pin"] = "123456"
    ck("plaintext_write", judge_pin(bad)["verdict"], "PIN_EVIDENCE_LEAK")
    bad = _good()
    bad["negative_control"]["rpc"]["status"] = "OK"
    ck("nobody_wrote", judge_pin(bad)["verdict"], "EVIDENCE_INVALID")
    bad = _good()
    bad["before"]["is_default"] = False
    ck("not_default_baseline", judge_pin(bad)["verdict"], "PIN_CHANGE_ABORTED_INVALID")
    bad = _good()
    bad["verify_as_btd"]["matches_expected"] = False
    ck("verify_mismatch", judge_pin(bad)["verdict"], "PIN_CHANGE_NOT_VERIFIED")
    bad = _good()
    bad["verify_as_btd"]["is_default"] = True
    ck("still_default", judge_pin(bad)["verdict"], "PIN_CHANGE_NOT_VERIFIED")
    bad = _good()
    bad["write_as_btd"]["rpc"]["status"] = "RPC_ERROR"
    ck("write_failed", judge_pin(bad)["verdict"], "PIN_CHANGE_NOT_VERIFIED")

    passed = sum(1 for _, ok, _, _ in checks if ok)
    for name, ok, got, want in checks:
        print("[%s] %s got=%s want=%s" % ("PASS" if ok else "FAIL", name, got, want))
    print("SELFTEST %d/%d" % (passed, len(checks)))
    return 0 if passed == len(checks) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.run:
        with open(args.run, encoding="utf-8") as f:
            print(json.dumps(judge_pin(json.load(f)), ensure_ascii=False, sort_keys=True))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
