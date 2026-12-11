#!/usr/bin/env python3
"""扫码常驻守护的部署/验证证据判定器（离线可测 + CLI 真跑）。

铁律：nobody 必须被拒、btd 必须被状态机门控拒绝（当前已连）、进程必须持有 robot 组；
任一假绿 → EVIDENCE_INVALID / NOT_VERIFIED。

CLI: --selftest | --run-deploy F | --run-verify F
"""
import argparse
import json
import sys


def judge_deploy(facts):
    if not isinstance(facts, dict):
        return {"verdict": "EVIDENCE_INVALID"}
    copied = facts.get("copied") or {}
    groups = facts.get("proc_groups") or ""
    ok = (facts.get("verdict") == "QR_DAEMON_DEPLOY_OK"
          and copied and all(v.get("status") == "OK" for v in copied.values())
          and facts.get("is_active", {}).get("out") == "active"
          and " 600 " in facts.get("socket", {}).get("out", "")
          and "989" in groups)
    if not ok:
        return {"verdict": "DEPLOY_NOT_VERIFIED", "copied": copied, "socket": facts.get("socket")}
    return {"verdict": "QR_DAEMON_DEPLOY_VERIFIED", "reason": "active + 0600 btd socket + robot group"}


def judge_verify(facts):
    if not isinstance(facts, dict):
        return {"verdict": "EVIDENCE_INVALID"}
    btd = facts.get("trigger_as_btd", {}).get("reply") or {}
    nobody = facts.get("negative_control", {}).get("reply") or {}
    if facts.get("verdict") != "QR_DAEMON_VERIFY_PASS":
        return {"verdict": "VERIFY_NOT_VERIFIED", "stored": facts.get("verdict")}
    if "accepted" in nobody and nobody.get("accepted") is True:
        return {"verdict": "EVIDENCE_INVALID", "reason": "nobody could trigger scan"}
    ok = (btd.get("accepted") is True and btd.get("action") == "rejected"
          and " 600 " in facts.get("socket", {}).get("out", "")
          and "Traceback" not in facts.get("journal", {}).get("out", "")
          and (nobody.get("parse_error") is not None or nobody.get("accepted") is False))
    if not ok:
        return {"verdict": "VERIFY_NOT_VERIFIED", "btd": btd, "nobody": nobody}
    return {"verdict": "QR_DAEMON_VERIFY_VERIFIED",
            "reason": "btd request accepted but gated by CONNECTED state; nobody refused; no traceback",
            "negative_control": "PASS"}


def _good_deploy():
    return {"verdict": "QR_DAEMON_DEPLOY_OK",
            "copied": {"md_wifi_qr_daemon.py": {"status": "OK"},
                       "md_wifi_qr_trigger.py": {"status": "OK"}},
            "is_active": {"out": "active"}, "socket": {"out": "/run/wifi-qr/scan.sock 600 btd:btd"},
            "proc_groups": "Groups:\t987 989 "}


def _good_verify():
    return {"verdict": "QR_DAEMON_VERIFY_PASS",
            "trigger_as_btd": {"reply": {"accepted": True, "action": "rejected",
                                         "phase": "CONNECTED", "password": None}},
            "negative_control": {"reply": {"parse_error": "PermissionError"}},
            "socket": {"out": "/run/wifi-qr/scan.sock 600 btd:btd"},
            "journal": {"out": "Started md-wifi-qr.service"}}


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    ck("deploy_ok", judge_deploy(_good_deploy())["verdict"], "QR_DAEMON_DEPLOY_VERIFIED")
    bad = _good_deploy()
    bad["copied"]["md_wifi_qr_trigger.py"]["status"] = "ERROR"
    ck("deploy_partial", judge_deploy(bad)["verdict"], "DEPLOY_NOT_VERIFIED")
    bad = _good_deploy()
    bad["socket"]["out"] = "/run/wifi-qr/scan.sock 666 btd:btd"
    ck("deploy_loose_socket", judge_deploy(bad)["verdict"], "DEPLOY_NOT_VERIFIED")
    bad = _good_deploy()
    bad["proc_groups"] = "Groups:\t987 "
    ck("deploy_no_robot_group", judge_deploy(bad)["verdict"], "DEPLOY_NOT_VERIFIED")

    ck("verify_ok", judge_verify(_good_verify())["verdict"], "QR_DAEMON_VERIFY_VERIFIED")
    bad = _good_verify()
    bad["negative_control"]["reply"] = {"accepted": True, "action": "submitted"}
    ck("verify_nobody_pass", judge_verify(bad)["verdict"], "EVIDENCE_INVALID")
    bad = _good_verify()
    bad["trigger_as_btd"]["reply"]["action"] = "submitted"
    ck("verify_gate_bypass", judge_verify(bad)["verdict"], "VERIFY_NOT_VERIFIED")
    bad = _good_verify()
    bad["journal"]["out"] = "Traceback (most recent call last)"
    ck("verify_traceback", judge_verify(bad)["verdict"], "VERIFY_NOT_VERIFIED")

    passed = sum(1 for _, ok, _, _ in checks if ok)
    for name, ok, got, want in checks:
        print("[%s] %s got=%s want=%s" % ("PASS" if ok else "FAIL", name, got, want))
    print("SELFTEST %d/%d" % (passed, len(checks)))
    return 0 if passed == len(checks) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run-deploy")
    ap.add_argument("--run-verify")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.run_deploy:
        with open(args.run_deploy, encoding="utf-8") as f:
            print(json.dumps(judge_deploy(json.load(f)), ensure_ascii=False, sort_keys=True))
        return 0
    if args.run_verify:
        with open(args.run_verify, encoding="utf-8") as f:
            print(json.dumps(judge_verify(json.load(f)), ensure_ascii=False, sort_keys=True))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
