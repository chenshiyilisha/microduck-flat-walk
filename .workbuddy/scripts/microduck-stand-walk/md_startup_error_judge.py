#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：启动等待期 open_bus() 失败归因（reg40 扭矩回读 vs 其他分支）。

一手证据（startup-error-20261206.json / recovery-window-20261206.json，只读上板探针）：
  - 218 条 hardware initialization waiting 全部 error=bus transaction failed: torque
    readback at register 40: Feetech Sync Read timeout; missing IDs [全15舵机]；
    request_sent=true, rx_bytes=0, bad_checksums=0, port=/dev/ttyS2。
  - 恢复窗口（19:44:30–19:45:50，墙钟已校准可信）无供电/硬件/内核伴随事件，
    robotd 19:45:16 自发 takeoff，恢复后 post_takeoff_wait=0。

源码锚（control48-source-20261202 main.rs open_bus()）：error 来自 Feetech open() 闭包，
可能为标定文件/校验失败、串口打不开、confirm_startup_limp 扭矩回读超时。
本判定器据 error 原文区分这些分支。

边界铁律：
  - rx_bytes=0 是 robotd 应用层 10ms 窗口 read 到的字节数（SyncTrace 语义），
    不是内核 UART 层，不能当「物理零信号」；内核 rx 是否进内核仍 UNVERIFIED。
  - 恢复窗口 journal 无硬件事件 ≠ 硬件没事件（板无硬件事件记录能力），
    根因（供电时序/DE/物理层/固件握手）仍 UNVERIFIED。
  - Absent fields not evidence；verdict 恒稳定、根因放 rootcause；零板写/零 intent/零扭矩。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
VERDICT = "STARTUP_ERROR_JUDGE_OK"
ROOT_REG40_ALL_SERVOS = "STARTUP_REG40_SYNC_READ_ALL_SERVOS_NO_REPLY"
ROOT_UNVERIFIED = "UNVERIFIED"

DEFAULT_STARTUP = EVID / "startup-error-20261206.json"
DEFAULT_RECOVERY = EVID / "recovery-window-20261206.json"

REG40 = "register 40"
SYNC_TIMEOUT = "Sync Read timeout"
# 全 15 舵机（5 组 ×3）：10-14,20-24,30-34
ALL_15 = {10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def parse_ids(raw):
    """从 missing IDs 原文解析整数集合；Absent/坏格式返回 None。"""
    if not raw:
        return None
    m = re.search(r"\[([^\]]*)\]", raw)
    if not m:
        return None
    nums = [int(x.strip()) for x in m.group(1).split(",") if x.strip().isdigit()]
    return set(nums) if nums else None


def judge(startup, recovery):
    startup = startup or {}
    recovery = recovery or {}
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:200]})

    errs = startup.get("errors") or []
    all_reg40 = startup.get("all_reg40_timeout") is True
    n_wait = startup.get("wait_count")
    uniq = startup.get("unique_error_count")
    post = startup.get("post_takeoff_wait_count")
    sigs = startup.get("id_signatures") or []

    # 判据1：waiting 存在且 error 全部为 reg40 Sync Read 超时（排除标定/串口分支）
    rec("waiting_present", isinstance(n_wait, int) and n_wait >= 1, n_wait)
    rec("all_errors_reg40_sync_timeout", all_reg40 and len(errs) >= 1,
        "all_reg40=%s n_errors=%d" % (all_reg40, len(errs)))
    # 逐条 error 原文必须含 register 40 + Sync Read timeout，且不含「标定/串口打不开」类
    wrong_branch = [e for e in errs if not (
        e.get("error") and REG40 in e["error"] and SYNC_TIMEOUT in e["error"])]
    rec("no_calibration_or_uart_open_branch", len(wrong_branch) == 0,
        "wrong_branch=%d" % len(wrong_branch))
    # 判据2：missing IDs 稳定为全 15 舵机（单一签名，集合==ALL_15）
    id_sets = [parse_ids(e.get("missing_ids_raw")) for e in errs]
    id_sets = [s for s in id_sets if s]
    all_15_ok = bool(id_sets) and all(s == ALL_15 for s in id_sets)
    rec("missing_ids_all_15_servos", all_15_ok,
        "n_id_sets=%d signatures=%s" % (len(id_sets),
        ",".join(str(s.get("signature", ""))[:40] for s in sigs[:3])))
    # 判据3：SyncTrace 三元组 request_sent=true / rx_bytes=0 / bad_checksums=0
    # 从 error 原文抓（只作应用层语义证据，不当物理零信号）
    trip_ok = 0
    for e in errs:
        t = e.get("error") or ""
        if ("request_sent=true" in t and "rx_bytes=0" in t and "bad_checksums=0" in t):
            trip_ok += 1
    rec("synctrace_request_sent_rx0_badchecksum0", len(errs) > 0 and trip_ok == len(errs),
        "trip_ok=%d/%d" % (trip_ok, len(errs)))
    # 判据4：恢复后无 waiting（相变干净）
    rec("post_takeoff_no_waiting", post == 0, post)
    # 判据5：恢复窗口无伴随硬件/供电/内核事件（只作「journal 无记录」证据，非硬件无事件）
    kern = recovery.get("kernel_hardware_lines") or []
    # 先排除本轮诊断动作自身（sudo/ssh 会话行、探针文件名含 probe），再匹配真硬件关键词
    diag = ("sudo[", "sshd", "command=", "md_", "python3", "/tmp/", "pwd=")
    hw = [ln for ln in kern
          if not any(d in ln.lower() for d in diag)
          and any(k in ln.lower() for k in
                  ["regulator", "power", "vdd", "3v3", "5v", "rk808", "pwm", "reset", "probe"])]
    rec("recovery_window_no_hw_event_in_journal", len(hw) == 0, "hw_lines=%d" % len(hw))
    # 判据6：takeoff 恰好 1 次（单次恢复，非反复通断）
    rec("single_takeoff", startup.get("takeoff_count") == 1, startup.get("takeoff_count"))

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    n_fail = len(checks) - n_pass

    # 分类与根因：所有硬判据成立 ⇒ 定性为全舵机 reg40 无回波；物理根因仍 UNVERIFIED
    hard = ["waiting_present", "all_errors_reg40_sync_timeout",
            "no_calibration_or_uart_open_branch", "missing_ids_all_15_servos",
            "synctrace_request_sent_rx0_badchecksum0", "post_takeoff_no_waiting",
            "single_takeoff"]
    all_hard = all(c["status"] == "PASS" for c in checks if c["name"] in hard)
    if all_hard:
        classification = "ALL_SERVO_REG40_NO_REPLY_AT_APP_LAYER"
        rootcause = ROOT_REG40_ALL_SERVOS
    else:
        classification = "UNVERIFIED_OR_OTHER_BRANCH"
        rootcause = ROOT_UNVERIFIED

    return {
        "verdict": VERDICT,
        "n_pass": n_pass, "n_fail": n_fail,
        "classification": classification,
        "rootcause": rootcause,
        "physical_rootcause": ROOT_UNVERIFIED,
        "checks": checks,
        "next": [
            "物理根因（供电时序/DE/链路/固件握手）仍 UNVERIFIED；journal 无硬件事件≠硬件无事件",
            "rx_bytes=0 是应用层 10ms read 语义，不证明内核 UART 零字节；下次受控重启需抓重叠窗口的 UART 计数器",
            "禁止据此上扭矩/发 intent/做 0x0B/HOME/寄存器写；物理动作全关",
        ],
        "forbid_physical_gate": True,
        "can_write_low_risk_software": False,
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": str(detail)[:160]})

    s = load(DEFAULT_STARTUP)
    r = load(DEFAULT_RECOVERY)
    real = judge(s, r)
    rec("real_all_servo_no_reply",
        real["classification"] == "ALL_SERVO_REG40_NO_REPLY_AT_APP_LAYER" and real["n_fail"] == 0,
        real["classification"])

    # 负对照1：某条 error 换成标定失败分支 ⇒ no_calibration FAIL
    bad = json.loads(json.dumps(s))
    bad["errors"][0]["error"] = "calibration file missing"
    j = judge(bad, r)
    rec("neg_calibration_branch_fail",
        any(c["name"] == "no_calibration_or_uart_open_branch" and c["status"] == "FAIL"
            for c in j["checks"]), "")

    # 负对照2：missing IDs 只 subset ⇒ missing_ids_all_15 FAIL
    sub = json.loads(json.dumps(s))
    for e in sub["errors"]:
        e["missing_ids_raw"] = "[10, 11, 12]"
    j = judge(sub, r)
    rec("neg_subset_ids_fail",
        any(c["name"] == "missing_ids_all_15_servos" and c["status"] == "FAIL"
            for c in j["checks"]), "")

    # 负对照3：bad_checksums 非0 ⇒ 三元组 FAIL
    bc = json.loads(json.dumps(s))
    bc["errors"][0]["error"] = bc["errors"][0]["error"].replace("bad_checksums=0", "bad_checksums=3")
    j = judge(bc, r)
    rec("neg_bad_checksum_fail",
        any(c["name"] == "synctrace_request_sent_rx0_badchecksum0" and c["status"] == "FAIL"
            for c in j["checks"]), "")

    # 负对照4：恢复窗口出现真硬件事件 ⇒ hw_event FAIL
    hw = json.loads(json.dumps(r))
    hw["kernel_hardware_lines"] = ["2026-12-06T19:45:00+08:00 kernel: regulator vdd_servo undervoltage"]
    j = judge(s, hw)
    rec("neg_hw_event_fail",
        any(c["name"] == "recovery_window_no_hw_event_in_journal" and c["status"] == "FAIL"
            for c in j["checks"]), "")

    # 负对照5：恢复后仍有 waiting ⇒ post FAIL
    pw = json.loads(json.dumps(s))
    pw["post_takeoff_wait_count"] = 5
    j = judge(pw, r)
    rec("neg_post_wait_fail",
        any(c["name"] == "post_takeoff_no_waiting" and c["status"] == "FAIL"
            for c in j["checks"]), "")

    # 负对照6：多次 takeoff ⇒ single FAIL，分类不判全舵机
    multi = json.loads(json.dumps(s))
    multi["takeoff_count"] = 3
    j = judge(multi, r)
    rec("neg_multi_takeoff_fail",
        any(c["name"] == "single_takeoff" and c["status"] == "FAIL" for c in j["checks"])
        and j["classification"] != "ALL_SERVO_REG40_NO_REPLY_AT_APP_LAYER", "")

    # 负对照7：verdict 恒稳定、空输入 n_fail>0、零板写
    empty = judge({}, {})
    rec("neg_verdict_stable", empty["verdict"] == VERDICT and empty["n_fail"] > 0, "")
    rec("can_write_false", real["can_write_low_risk_software"] is False
        and real["forbid_physical_gate"] is True, "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--startup", default=str(DEFAULT_STARTUP))
    ap.add_argument("--recovery", default=str(DEFAULT_RECOVERY))
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        checks = build_checks()
        npass = sum(1 for c in checks if c["status"] == "PASS")
        print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if npass == len(checks) else "HAS_FAIL"))
        for c in checks:
            if c["status"] == "FAIL":
                print("FAIL", c["name"], c["detail"])
        return 0 if npass == len(checks) else 2
    result = judge(load(a.startup), load(a.recovery))
    result["provenance"] = "STARTUP_ERROR_JUDGE"
    result["sources"] = {"startup": Path(a.startup).name, "recovery": Path(a.recovery).name}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d rootcause=%s classification=%s" % (
        result["verdict"], result["n_pass"], result["n_fail"], result["rootcause"],
        result["classification"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
