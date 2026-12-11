#!/usr/bin/env python3
"""btd 运行时组态 + 目标用户扫码链条判定器（离线可测 + CLI 真跑）。

判定两件事：
  1. btd.service 主进程是否真的持有 robot gid（PROCESS_GROUP_LIVE / STALE）；
  2. 用系统真实补充组降权到 btd 后，扫码链条是否从固定路径跑通
     （import + net.status + media.frame + 假 socket 负对照）。

铁律：nobody 负对照若也能跑通，整份证据判 EVIDENCE_INVALID；
      证据缺 proc_groups / 主进程查询失败，同样 EVIDENCE_INVALID（COLLECTED≠PASS）。

CLI: --selftest | --run EVIDENCE.json
"""
import argparse
import json
import sys


def chain_ok(chain):
    """目标用户链条闭环判据：全部条件都必须来自真跑字段。"""
    if not isinstance(chain, dict):
        return False
    imports = chain.get("imports") or {}
    # 字段自洽：汇总布尔与逐项 __file__ 都要对，防止「一项来自 /tmp 却仍写 all_from_base=true」假绿
    if ("_error" in imports or chain.get("all_from_base") is not True
            or not imports or not all(v.get("ok") and v.get("from_base")
                                      for v in imports.values())):
        return False
    if chain.get("robot_group_present") is not True:
        return False
    if chain.get("negative_control", {}).get("status") != "REJECTED":
        return False
    net = chain.get("net_status") or {}
    frame = chain.get("media_frame") or {}
    return (net.get("status") == "OK" and frame.get("status") == "OK"
            and frame.get("header_ok") is True)


def judge_runtime(facts):
    if not isinstance(facts, dict):
        return {"verdict": "EVIDENCE_INVALID", "reason": "facts not dict"}
    btd = facts.get("btd_chain") or {}
    nobody = facts.get("nobody_chain") or {}
    show = facts.get("main_pid_query") or {}

    # 证据完整性：主进程查询结果必须真拿到，且 Groups 必须是采到的整数列表。
    if show.get("rc") != 0 or not isinstance(facts.get("proc_groups"), list):
        return {"verdict": "EVIDENCE_INVALID", "reason": "main pid/proc groups not collected",
                "main_pid_query": show}
    if not isinstance(btd.get("imports"), dict) or not isinstance(nobody.get("imports"), dict):
        return {"verdict": "EVIDENCE_INVALID", "reason": "chain imports not collected"}

    # 负对照必须失败：nobody 若也能跑通，说明权限校验没生效，证据作废。
    if chain_ok(nobody):
        return {"verdict": "EVIDENCE_INVALID", "reason": "negative control nobody chain passed",
                "nobody_chain": nobody}

    live = bool(facts.get("process_has_robot_group"))
    good = chain_ok(btd)
    result = {
        "process_group": "PROCESS_GROUP_LIVE" if live else "PROCESS_GROUP_STALE",
        "btd_chain": "CHAIN_PASS" if good else "CHAIN_FAIL",
        "negative_control": "PASS",
    }
    if good and live:
        result["verdict"] = "BTD_RUNTIME_FULL_PASS"
    elif good:
        result["verdict"] = "BTD_RUNTIME_CHAIN_PASS_PROCESS_STALE"
        result["reason"] = ("independent btd process can get robot group via initgroups; "
                            "running btd.service process still lacks it")
    else:
        result["verdict"] = "BTD_RUNTIME_CHAIN_FAIL"
        result["btd_detail"] = btd
    return result


def _good_chain(live=True):
    return {
        "imports": {k: {"ok": True, "from_base": True, "file": "/opt/robot/wifi-qr/" + k}
                    for k in ("numpy", "PIL", "zxingcpp", "parse", "decode", "ipc", "state", "run")},
        "all_from_base": True,
        "robot_group_present": live,
        "net_status": {"status": "OK", "state": "connected", "ip4": "192.168.50.216"},
        "negative_control": {"status": "REJECTED", "error": "FileNotFoundError"},
        "media_frame": {"status": "OK", "width": 1280, "height": 720, "bytes": 1843200,
                        "rotate": 90, "header_ok": True},
    }


def _good_facts(live=True):
    return {"main_pid_query": {"rc": 0, "out": "1234"}, "main_pid": 1234,
            "proc_groups": [987, 989] if live else [987],
            "process_has_robot_group": live,
            "btd_chain": _good_chain(True), "nobody_chain": _good_chain(False)}


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, got, want))

    base = _good_facts(True)
    ck("full_pass", judge_runtime(base)["verdict"], "BTD_RUNTIME_FULL_PASS")
    stale = _good_facts(False)
    ck("process_stale", judge_runtime(stale)["verdict"], "BTD_RUNTIME_CHAIN_PASS_PROCESS_STALE")
    ck("stale_flag", judge_runtime(stale)["process_group"], "PROCESS_GROUP_STALE")

    bad_media = _good_facts(True)
    bad_media["btd_chain"] = dict(_good_chain(True), media_frame={"status": "ERROR", "error": "x"})
    ck("btd_chain_fail", judge_runtime(bad_media)["verdict"], "BTD_RUNTIME_CHAIN_FAIL")

    bad_neg = _good_facts(True)
    bad_neg["nobody_chain"] = _good_chain(True)  # 负对照假绿 ⇒ 整份证据作废
    ck("neg_fake_pass", judge_runtime(bad_neg)["verdict"], "EVIDENCE_INVALID")

    no_groups = _good_facts(True)
    del no_groups["proc_groups"]
    ck("no_proc_groups", judge_runtime(no_groups)["verdict"], "EVIDENCE_INVALID")
    bad_rc = _good_facts(True)
    bad_rc["main_pid_query"] = {"rc": 1, "out": ""}
    ck("pid_query_failed", judge_runtime(bad_rc)["verdict"], "EVIDENCE_INVALID")

    not_base = _good_facts(True)
    c = _good_chain(True)
    c["imports"] = dict(c["imports"])
    c["imports"]["ipc"] = {"ok": True, "from_base": False, "file": "/tmp/md-qr/md_wifi_qr_ipc.py"}
    not_base["btd_chain"] = c
    ck("import_from_tmp", judge_runtime(not_base)["verdict"], "BTD_RUNTIME_CHAIN_FAIL")

    fake_sock = _good_facts(True)
    fake_sock["btd_chain"] = dict(_good_chain(True),
                                  negative_control={"status": "INVALID_PASS"})
    ck("fake_socket_accepted", judge_runtime(fake_sock)["verdict"], "BTD_RUNTIME_CHAIN_FAIL")

    no_robot = _good_facts(True)
    no_robot["btd_chain"] = dict(_good_chain(True), robot_group_present=False)
    ck("btd_without_robot_group", judge_runtime(no_robot)["verdict"], "BTD_RUNTIME_CHAIN_FAIL")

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
            print(json.dumps(judge_runtime(json.load(f)), ensure_ascii=False, sort_keys=True))
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
