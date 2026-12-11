#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一门禁 CLI 层「改坏必红」审计器。

背景：各证据判定器都带 --selftest 负对照，但那些只测**内部纯函数**；
门禁对每套判定器的 `--run` CLI 路径只跑正对照。铁律「只测内部不测 CLI=假绿」——
若 CLI 读文件→判定→输出这段写错（如恒打印 PASS），selftest 发现不了。

本工具补上这一层：对每套判定器
  1) 用真证据走 CLI，断言基线 verdict == PASS（基线不绿则审计无效）；
  2) 深拷贝真证据、篡改一个关键字段，走 CLI，断言 verdict != PASS（必须变红）；
  3) 任一篡改后仍 PASS ⇒ 恒真假绿，审计 FAIL。

全程用临时副本，不改真证据、不碰板子。工具自身 --selftest 用「恒真判定器」
负对照证明：如果判定器恒吐 PASS，本审计器会判 AUDIT_FAIL，不是摆设。

CLI: --selftest | --run [--json OUT]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_ROOT = os.path.dirname(HERE)
WIFIQR_DIR = os.path.join(SCRIPTS_ROOT, "microduck-wifi-qr")
EVID = os.path.join(os.path.dirname(SCRIPTS_ROOT), "evidence", "rpc-capability-20261204")


def _script(name):
    """允许判定器来自 rpc-capability 或 microduck-wifi-qr 两个目录。"""
    for d in (HERE, WIFIQR_DIR):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return os.path.join(HERE, name)  # 触发 PARSE_ERROR，审计会显形


def _set(d, path, value):
    """按点路径改字段：_set(d,'a.b.c',v)。"""
    parts = path.split(".")
    cur = d
    for p in parts[:-1]:
        cur = cur[p]
    cur[parts[-1]] = value


def run_judge(script, flag, facts):
    """把一个 facts 写成临时 json，走判定器 CLI，返回输出 dict 的 verdict。"""
    fd, path = tempfile.mkstemp(suffix=".json", prefix="cli_audit_", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(facts, f, ensure_ascii=False)
        target = script if os.path.isabs(script) else _script(script)
        p = subprocess.run([sys.executable, target, flag, path],
                           capture_output=True, text=True, timeout=30)
        # 判定器有的输出单行、有的输出 indent 多行 JSON；对整段 stdout raw_decode 抓首个 JSON 对象
        obj = None
        try:
            obj, _ = json.JSONDecoder().raw_decode(p.stdout.lstrip())
        except Exception:
            pass
        if obj is None:
            obj = {"verdict": "PARSE_ERROR", "raw": p.stdout[:160], "stderr": p.stderr[-160:],
                   "rc": p.returncode}
        return obj
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def audit_case(case):
    """审计单个判定器。返回 dict，含 baseline 与每个篡改的 verdict。"""
    with open(os.path.join(EVID, case["evidence"]), encoding="utf-8") as f:
        base = json.load(f)
    res = {"name": case["name"], "script": case["script"], "flag": case["flag"],
           "baseline": None, "mutations": [], "pass_verdict": case["pass_verdict"],
           "ok": False}
    bo = run_judge(case["script"], case["flag"], base)
    res["baseline"] = bo.get("verdict")
    if bo.get("verdict") != case["pass_verdict"]:
        res["reason"] = "baseline not green (got %s, want %s)" % (
            bo.get("verdict"), case["pass_verdict"])
        return res
    all_red = True
    for mname, mut in case["mutators"]:
        bad = copy.deepcopy(base)
        mut(bad)
        vo = run_judge(case["script"], case["flag"], bad)
        v = vo.get("verdict")
        red = (v != case["pass_verdict"])
        res["mutations"].append({"name": mname, "verdict": v, "red": red})
        if not red:
            all_red = False
    res["ok"] = all_red
    if not all_red:
        res["reason"] = "FALSE GREEN: mutation still PASS"
    return res


CASES = [
    {"name": "pin", "script": "md_pin_judge.py", "flag": "--run",
     "evidence": "pin-change.json", "pass_verdict": "PIN_CHANGE_VERIFIED",
     "mutators": [
         ("plaintext_pin", lambda d: _set(d, "pin", "123456")),
         ("nobody_wrote", lambda d: _set(d, "negative_control.rpc.status", "OK")),
         ("verify_mismatch", lambda d: _set(d, "verify_as_btd.matches_expected", False)),
         ("baseline_not_default", lambda d: _set(d, "before.is_default", False)),
     ]},
    {"name": "qr_daemon_deploy", "script": "md_qr_daemon_judge.py", "flag": "--run-deploy",
     "evidence": "qr-daemon-deploy.json", "pass_verdict": "QR_DAEMON_DEPLOY_VERIFIED",
     "mutators": [
         ("loose_socket", lambda d: _set(d, "socket.out", "/run/wifi-qr/scan.sock 666 btd:btd")),
         ("no_robot_group", lambda d: _set(d, "proc_groups", "Groups:\t987 ")),
         ("partial_copy", lambda d: _break_copy(d)),
     ]},
    {"name": "qr_daemon_verify", "script": "md_qr_daemon_judge.py", "flag": "--run-verify",
     "evidence": "qr-daemon-verify.json", "pass_verdict": "QR_DAEMON_VERIFY_VERIFIED",
     "mutators": [
         ("nobody_triggered", lambda d: _set(d, "negative_control.reply", {"accepted": True})),
         ("gate_bypass", lambda d: _set(d, "trigger_as_btd.reply.action", "submitted")),
         ("traceback", lambda d: _set(d, "journal.out", "Traceback (most recent call last)")),
     ]},
    {"name": "btd_runtime", "script": "md_btd_runtime_judge.py", "flag": "--run",
     "evidence": "btd-runtime.json", "pass_verdict": "BTD_RUNTIME_FULL_PASS",
     "mutators": [
         ("proc_groups_not_list", lambda d: _set(d, "proc_groups", "987 989")),
         ("main_pid_rc_fail", lambda d: _set(d, "main_pid_query.rc", 1)),
         ("process_group_stale", lambda d: _set(d, "process_has_robot_group", False)),
     ]},
    {"name": "wifiqr_board", "script": "md_wifiqr_board_judge.py", "flag": "--run",
     "evidence": "wifi-qr-board-probe-v4.json", "pass_verdict": "WIFI_QR_BOARD_PASS",
     "mutators": [
         ("neg_control_ok", lambda d: _set(d, "negative_control.status", "OK")),
         ("frame_error", lambda d: _set(d, "media_frame.status", "ERROR")),
     ]},
    {"name": "persist", "script": "md_persist_judge.py", "flag": "--run",
     "evidence": "persist-verify.json", "pass_verdict": "PERSIST_CHAIN_PASS",
     "mutators": [
         ("neg_control_ok", lambda d: _set(d, "negative_control.status", "OK")),
         ("frame_bytes_wrong", lambda d: _set(d, "media_frame.bytes", 1)),
         ("not_from_base", lambda d: _set(d, "all_from_base", False)),
     ]},
    {"name": "sound_probe", "script": "md_sound_probe.py", "flag": "--run",
     "evidence": "sound-mouth-probe.json", "pass_verdict": "SOUND_MOUTH_PROBE_PASS",
     "mutators": [
         ("neg_call_broken", lambda d: _break_call(d, "REJECT")),
         ("accept_call_broken", lambda d: _break_call(d, "ACCEPT")),
     ]},
    {"name": "detector", "script": "md_deepdive_judge.py", "flag": "--detector",
     "evidence": "detector-socket-probe.json", "pass_verdict": "DETECTOR_DAEMON_INACTIVE",
     "mutators": [
         ("neg_not_method_not_found",
          lambda d: _set(d, "negative_control.message", "some other error")),
     ]},
]


def _break_copy(d):
    """把 copied 里任一条 status 改 ERROR（字段名含 .py，不能用点路径）。"""
    copied = d.get("copied") or {}
    if not copied:
        raise KeyError("no copied entries")
    next(iter(copied.values()))["status"] = "ERROR"


def _break_call(d, expect):
    """把第一条指定 expect 的 call 的 match 改 False（模拟该调用未达判据）。"""
    for c in d.get("calls") or []:
        if c.get("expect") == expect:
            c["match"] = False
            return
    raise KeyError("no call with expect=%s" % expect)


# ---- 自证：审计器能识别「恒真假绿」-------------------------------------------

def _selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    # 造一个内存临时目录，写两个假判定器：恒真 vs 诚实
    td = tempfile.mkdtemp(prefix="cli_audit_selftest_")
    honest = os.path.join(td, "honest_judge.py")
    constant = os.path.join(td, "constant_judge.py")
    with open(honest, "w", encoding="utf-8") as f:
        f.write(
            "import json,sys\np=[a for a in sys.argv if a.endswith('.json')][-1]\n"
            "d=json.load(open(p,encoding='utf-8'))\n"
            "ok=d.get('neg',{}).get('status')=='REJECTED'\n"
            "print(json.dumps({'verdict':'PRESENT' if ok else 'INVALID'}))\n")
    with open(constant, "w", encoding="utf-8") as f:
        f.write(
            "import json,sys\nprint(json.dumps({'verdict':'PRESENT'}))\n")

    honest_case = {"name": "honest", "script": honest, "flag": "--run",
                   "evidence": None, "pass_verdict": "PRESENT",
                   "mutators": [("break", lambda d: _set(d, "neg.status", "OK"))]}
    const_case = dict(honest_case, name="constant", script=constant)

    # 直接调用内部判定逻辑，但注入合成 facts（绕过 EVID 目录读取）
    def audit_with_facts(case, facts):
        bo = run_judge(case["script"], case["flag"], facts)
        if bo.get("verdict") != case["pass_verdict"]:
            return {"ok": False, "reason": "baseline not green"}
        all_red = True
        for mname, mut in case["mutators"]:
            bad = copy.deepcopy(facts)
            mut(bad)
            if run_judge(case["script"], case["flag"], bad).get("verdict") == case["pass_verdict"]:
                all_red = False
        return {"ok": all_red}

    good_facts = {"neg": {"status": "REJECTED"}}
    ck("honest_judge_detects_break", audit_with_facts(honest_case, good_facts)["ok"] is True)
    ck("constant_judge_flagged_false_green",
       audit_with_facts(const_case, good_facts)["ok"] is False)
    ck("baseline_not_green_rejected",
       audit_with_facts(honest_case, {"neg": {"status": "OK"}})["ok"] is False)
    ck("bad_request_cli_returns_parse_error",
       run_judge(os.path.join(td, "missing.py"), "--run", good_facts).get("verdict") in
       ("PARSE_ERROR",))

    passed = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d" % (passed, len(checks)))
    for p in (honest, constant):
        try:
            os.unlink(p)
        except OSError:
            pass
    try:
        os.rmdir(td)
    except OSError:
        pass
    return 0 if passed == len(checks) else 1


def run_all():
    results = [audit_case(c) for c in CASES]
    nmut = sum(len(c["mutators"]) for c in CASES)
    red = sum(1 for r in results for m in r["mutations"] if m["red"])
    ncase_ok = sum(1 for r in results if r["ok"])
    summary = {"cases": results, "case_ok": ncase_ok, "case_total": len(CASES),
               "mutations_red": red, "mutations_total": nmut,
               "verdict": "CLI_AUDIT_ALL_RED" if ncase_ok == len(CASES) else "CLI_AUDIT_FAIL"}
    return summary, 0 if ncase_ok == len(CASES) else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--json", help="把审计结果写入 JSON（--run 时）")
    args = ap.parse_args()
    if args.selftest:
        return _selftest()
    if args.run:
        summary, rc = run_all()
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
        if args.json:
            with open(args.json, "w", encoding="utf-8") as f:
                json.dump(summary, f, ensure_ascii=False, indent=2, sort_keys=True)
        print(summary["verdict"])
        return rc
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
