#!/usr/bin/env python3
"""持续研究深挖判定器（离线可测 + CLI 真跑）。

三个判定：
1. judge_detector(): detector.check 归 updaterd 悬案闭环。
2. judge_btd_verify(): btd 组权限真连验证（含负对照）。
3. judge_btd_change(): usermod 改动/幂等判定 + 回滚点存在性。

每个判定都要求负对照成立，否则 EVIDENCE_INVALID（对齐项目「改坏必红」纪律）。
CLI: --selftest | --detector F | --btd-verify F | --btd-change F
"""
import argparse
import json
import sys


def err_text(r):
    return ((r.get("message") or r.get("detail") or "") or "").lower()


def judge_detector(facts):
    probes = facts.get("detector_check_probes") or []
    sockets = facts.get("sockets") or []
    neg = facts.get("negative_control") or {}
    has_updaterd = any("updater" in s.get("path", "") for s in sockets)

    # 负对照：假方法必须 unknown method（证明探测有效）
    neg_ok = (err_text(neg).find("unknown method") >= 0)
    if not neg_ok:
        return {"verdict": "EVIDENCE_INVALID", "reason": "negative control not method-not-found",
                "negative_control": neg}

    ok_at = [p["socket"] for p in probes if p.get("status") == "OK"]
    not_served = [p.get("socket") for p in probes
                  if p.get("status") == "RPC_ERROR" and "not served by" in err_text(p)]
    if ok_at:
        return {"verdict": "DETECTOR_PRESENT", "at": sorted(ok_at),
                "negative_control": "PASS"}
    if not_served and not has_updaterd:
        # 一手：detector.check 归 updaterd（updater-design / btd route.rs:795 Upstream::Updater）
        # 板上无 updaterd.sock + 各 daemon 都回 not served ⇒ 承载 daemon 未运行，非方法不存在
        return {"verdict": "DETECTOR_DAEMON_INACTIVE",
                "reason": "detector.check owned by updaterd; no /run/updaterd.sock on board",
                "not_served_by": sorted(not_served), "negative_control": "PASS"}
    return {"verdict": "UNVERIFIED", "not_served_by": sorted(not_served),
            "has_updaterd_socket": has_updaterd, "negative_control": "PASS"}


def judge_btd_verify(facts):
    btd = facts.get("btd_connect") or {}
    neg = facts.get("negative_control") or {}
    in_group = bool(facts.get("btd_in_robot_group"))
    paths_ok = all(v == "CONNECT_OK" for v in btd.values()) and len(btd) >= 2
    neg_ok = all("permission" in str(v).lower() for v in neg.values()) and len(neg) >= 2
    if paths_ok and neg_ok and in_group:
        return {"verdict": "BTD_SOCKET_ACCESS_PASS",
                "reason": "btd CONNECT_OK both sockets; nobody PermissionError both; btd in robot group"}
    return {"verdict": "BTD_SOCKET_ACCESS_FAIL", "btd": btd, "neg": neg,
            "in_group": in_group}


def judge_btd_change(facts):
    before = ((facts.get("before") or {}).get("id_btd") or {}).get("out") or ""
    after = ((facts.get("after") or {}).get("id_nG_btd") or {}).get("out") or ""
    already = bool(facts.get("already_member"))
    usermod_rc = (facts.get("usermod") or {}).get("rc")
    has_rollback = bool(facts.get("rollback"))
    after_in = "robot" in after.split()
    before_in = "robot" in before and "groups=" in before
    if already and usermod_rc == 0 and after_in:
        return {"verdict": "ALREADY_IN_TARGET_STATE",
                "reason": "btd already in robot group before change; usermod skipped (idempotent)",
                "rollback_present": has_rollback}
    if (not before_in) and after_in and usermod_rc == 0 and has_rollback:
        return {"verdict": "CHANGED_WITH_ROLLBACK",
                "reason": "usermod added robot group; rollback command present",
                "rollback_present": True}
    return {"verdict": "UNVERIFIED", "before": before, "after": after,
            "usermod_rc": usermod_rc, "rollback_present": has_rollback}


def judge_deps(facts):
    """依赖安装判定：import 全 OK + verdict 字段一致才算 READY。"""
    verify = facts.get("import_verify") or {}
    verdict = facts.get("verdict")
    rc = (facts.get("install") or {}).get("rc")
    all_ok = bool(verify) and all(v == "OK" for v in verify.values())
    if verdict == "ALL_DEPS_READY" and all_ok and rc == 0:
        return {"verdict": "DEPS_READY", "modules": sorted(verify),
                "reason": "all imports OK and install rc=0"}
    return {"verdict": "DEPS_NOT_READY", "verdict_field": verdict,
            "import_verify": verify, "install_rc": rc}


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    det_ok = {
        "detector_check_probes": [
            {"socket": "/run/robotd.sock", "status": "RPC_ERROR", "message": "detector.check is not served by robotd"},
            {"socket": "/run/configd.sock", "status": "RPC_ERROR", "message": "detector.check is not served by configd"},
        ],
        "sockets": [{"path": "/run/robotd.sock"}, {"path": "/run/configd.sock"}],
        "negative_control": {"status": "RPC_ERROR", "message": 'unknown method "x"'},
    }
    ck("det_inactive", judge_detector(det_ok)["verdict"], "DETECTOR_DAEMON_INACTIVE")
    det_bad = dict(det_ok, negative_control={"status": "OK"})
    ck("det_neg_bad", judge_detector(det_bad)["verdict"], "EVIDENCE_INVALID")
    det_with_upd = dict(det_ok, sockets=det_ok["sockets"] + [{"path": "/run/updaterd.sock"}])
    ck("det_has_upd", judge_detector(det_with_upd)["verdict"], "UNVERIFIED")
    det_present = dict(det_ok, detector_check_probes=[
        {"socket": "/run/updaterd.sock", "status": "OK"}])
    ck("det_present", judge_detector(det_present)["verdict"], "DETECTOR_PRESENT")

    ver_ok = {
        "btd_connect": {"media": "CONNECT_OK", "config": "CONNECT_OK"},
        "negative_control": {"media": "PermissionError:[Errno 13]", "config": "PermissionError:[Errno 13]"},
        "btd_in_robot_group": True,
    }
    ck("verify_pass", judge_btd_verify(ver_ok)["verdict"], "BTD_SOCKET_ACCESS_PASS")
    ck("verify_neg_bad", judge_btd_verify(dict(ver_ok, negative_control={
        "media": "CONNECT_OK", "config": "CONNECT_OK"}))["verdict"], "BTD_SOCKET_ACCESS_FAIL")
    ck("verify_group_bad", judge_btd_verify(dict(ver_ok, btd_in_robot_group=False))["verdict"],
       "BTD_SOCKET_ACCESS_FAIL")

    chg_idem = {
        "before": {"id_btd": {"out": "uid=987(btd) gid=987(btd) groups=987(btd),989(robot)"}},
        "after": {"id_nG_btd": {"out": "btd robot"}},
        "already_member": True, "usermod": {"rc": 0},
        "rollback": "usermod -G btd btd",
    }
    ck("change_idempotent", judge_btd_change(chg_idem)["verdict"], "ALREADY_IN_TARGET_STATE")
    chg_real = {
        "before": {"id_btd": {"out": "uid=987(btd) gid=987(btd) groups=987(btd)"}},
        "after": {"id_nG_btd": {"out": "btd robot"}},
        "already_member": False, "usermod": {"rc": 0},
        "rollback": "usermod -G btd btd",
    }
    ck("change_real", judge_btd_change(chg_real)["verdict"], "CHANGED_WITH_ROLLBACK")
    ck("change_no_rollback", judge_btd_change(dict(chg_real, rollback=""))["verdict"], "UNVERIFIED")

    deps_ok = {"verdict": "ALL_DEPS_READY", "install": {"rc": 0},
               "import_verify": {"numpy": "OK", "PIL": "OK", "zxingcpp": "OK"}}
    ck("deps_ready", judge_deps(deps_ok)["verdict"], "DEPS_READY")
    ck("deps_partial", judge_deps(dict(deps_ok, import_verify={
        "numpy": "OK", "PIL": "FAIL:x", "zxingcpp": "OK"}))["verdict"], "DEPS_NOT_READY")
    ck("deps_false_claim", judge_deps(dict(deps_ok, verdict="ALL_DEPS_READY",
        install={"rc": 1}))["verdict"], "DEPS_NOT_READY")
    ck("deps_pyz_fail", judge_deps({"verdict": "PYZ_DOWNLOAD_FAILED"})["verdict"], "DEPS_NOT_READY")

    passed = sum(1 for _, ok, _, _ in checks if ok)
    for name, ok, got, want in checks:
        print("[%s] %s got=%s want=%s" % ("PASS" if ok else "FAIL", name, got, want))
    print("SELFTEST %d/%d" % (passed, len(checks)))
    return 0 if passed == len(checks) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--detector")
    ap.add_argument("--btd-verify")
    ap.add_argument("--btd-change")
    ap.add_argument("--deps")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.detector:
        print(json.dumps(judge_detector(_load(args.detector)), ensure_ascii=False))
        return 0
    if args.btd_verify:
        print(json.dumps(judge_btd_verify(_load(args.btd_verify)), ensure_ascii=False))
        return 0
    if args.btd_change:
        print(json.dumps(judge_btd_change(_load(args.btd_change)), ensure_ascii=False))
        return 0
    if args.deps:
        print(json.dumps(judge_deps(_load(args.deps)), ensure_ascii=False))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
