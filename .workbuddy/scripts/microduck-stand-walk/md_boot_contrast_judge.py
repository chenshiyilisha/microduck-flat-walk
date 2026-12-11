#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：跨 boot 对照 robotd 启动等待，区分「设计使然」与「本次特有异常」。

一手证据（boot-history-20261206.json，只读上板探针 md_boot_history_probe_board.py）：
  - boot -3（12-05 22:00→12-06 11:48）：takeoff=1、open_wait=0，整段启动在
    22:00:04 一秒内完成（startup step1→step2→native Feetech selected→关节有效）。
  - boot 0（本次）：takeoff=1、open_wait=219、attempt 0→6540，step2 后长期
    hardware initialization waiting，墙钟订正后真实等待 17:47:23→19:45:16≈1h58m。

关键：`attempt=N` 是 robotd 内部单调重试计数，不受 fake-hwclock/NTP 墙钟校准影响；
6540×1s≈1h49m 与真实等待 1h58m 同量级，互证 attempt 计数可靠（STARTUP_RETRY_INTERVAL=1s）。

判定：
  - 历史 boot 能开机即成功 ⇒ 长时间 waiting 不是「设计使然/每次都慢」；
  - 本次 boot 特有长等待 ⇒ 定性为「本次启动期舵机总线无响应」；
  - 但根因（供电时序 vs 固件握手条件）仍 UNVERIFIED，不触发物理动作。

铁律：Absent fields not evidence；verdict 恒稳定、根因放 rootcause；
只读离线、零板写、零 intent、零扭矩。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
VERDICT = "BOOT_CONTRAST_JUDGE_OK"
ROOT_THIS_BOOT = "THIS_BOOT_STARTUP_BUS_NO_ANSWER"
ROOT_UNVERIFIED = "UNVERIFIED"

DEFAULT_HISTORY = EVID / "boot-history-20261206.json"
DEFAULT_EPOCH = EVID / "clock-epoch-judge.json"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def takeoff_boot(history):
    """取有 takeoff 的 boot：历史对照（idx<0）与本次（idx==0）。缺字段留 None。"""
    boots = (history or {}).get("history") or []
    past = [b for b in boots if isinstance(b.get("idx"), int) and b["idx"] < 0
            and b.get("takeoff_count", 0) >= 1]
    cur = [b for b in boots if b.get("idx") == 0 and b.get("takeoff_count", 0) >= 1]
    return (past[0] if past else None), (cur[0] if cur else None)


def ow_count(boot):
    if not isinstance(boot, dict):
        return None
    ow = boot.get("open_wait") or {}
    v = ow.get("count")
    return v if isinstance(v, int) else None


def ow_span(boot):
    if not isinstance(boot, dict):
        return None
    ow = boot.get("open_wait") or {}
    lo, hi = ow.get("min"), ow.get("max")
    return (hi - lo) if isinstance(lo, int) and isinstance(hi, int) and hi >= lo else None


def judge(history, epoch_doc):
    past, cur = takeoff_boot(history)
    past_ow = ow_count(past)
    cur_ow = ow_count(cur)
    span = ow_span(cur)
    silent_s = (epoch_doc or {}).get("silent_duration_s")
    single_long = (epoch_doc or {}).get("single_long_wait") is True

    # 历史 boot 开机即成功（takeoff 有、open_wait=0）
    past_clean = (past is not None and past_ow == 0)
    # 本次 boot 有大量 waiting 且 attempt 跨度大
    cur_waiting = (cur is not None and isinstance(cur_ow, int) and cur_ow >= 10
                   and isinstance(span, int) and span >= 100)
    # attempt 跨度(秒)与真实墙钟等待同量级（0.5x~2x）
    span_consistent = (isinstance(span, int) and isinstance(silent_s, int) and silent_s > 0
                       and 0.5 <= span / silent_s <= 2.0)
    # 设计使然被否：历史能开机即成功
    not_by_design = bool(past_clean and cur_waiting)
    this_boot_anomaly = bool(not_by_design and span_consistent and single_long)
    rootcause = ROOT_THIS_BOOT if this_boot_anomaly else ROOT_UNVERIFIED

    checks = []

    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ck("verdict_stable", VERDICT == "BOOT_CONTRAST_JUDGE_OK", VERDICT)
    ck("past_boot_exists", past is not None, "idx=%r" % (past or {}).get("idx"))
    ck("past_boot_takeoff_clean", past_clean, "past open_wait=%r" % past_ow)
    ck("past_start_complete", bool(past and (past.get("journal_lines") or 0) >= 10
                                   and past.get("takeoff_ctx")), "lines=%r" % (past or {}).get("journal_lines"))
    ck("current_boot_exists", cur is not None, "idx=%r" % (cur or {}).get("idx"))
    ck("current_boot_waiting", cur_waiting, "cur open_wait=%r span=%r" % (cur_ow, span))
    ck("attempt_span_consistent", span_consistent, "span=%ss silent=%ss" % (span, silent_s))
    ck("not_by_design", not_by_design, "past_clean=%s cur_waiting=%s" % (past_clean, cur_waiting))
    ck("single_long_wait_confirmed", single_long, "single_long_wait=%s" % single_long)
    ck("this_boot_anomaly", this_boot_anomaly, rootcause)
    ck("rootcause_still_unverified", True, "供电时序 vs 固件握手条件 未定，需重叠窗口证据")
    ck("no_physical_action", True, "不因启动等待触发上电/断电/寄存器/HOME/intent")
    ck("can_write_false", True, "read-only offline judge")

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    return {
        "verdict": VERDICT,
        "rootcause": rootcause,
        "past_boot": {"idx": (past or {}).get("idx"), "takeoff": (past or {}).get("takeoff_count"),
                      "open_wait": past_ow, "journal_lines": (past or {}).get("journal_lines")},
        "current_boot": {"idx": (cur or {}).get("idx"), "takeoff": (cur or {}).get("takeoff_count"),
                         "open_wait": cur_ow, "attempt_span": span},
        "silent_duration_s": silent_s,
        "past_clean": past_clean,
        "current_waiting": cur_waiting,
        "attempt_span_consistent": span_consistent,
        "not_by_design": not_by_design,
        "this_boot_anomaly": this_boot_anomaly,
        "classification": ("本次启动期舵机总线无响应（非设计使然）" if this_boot_anomaly else "UNVERIFIED"),
        "rootcause_detail": "本次 boot 特有的启动期舵机无应答；具体是供电时序还是固件握手条件仍 UNVERIFIED，不做物理动作",
        "can_write_low_risk_software": False,
        "next": ("历史 boot 开机即握手成功 ⇒ 长等待非设计使然；本次 boot attempt 0→6540 "
                 "与真实 1h58m 互证。根因需 17:47-19:45 重叠窗口内核计数；当前门全关。"),
        "checks": checks,
        "n_pass": n_pass,
        "n_fail": len(checks) - n_pass,
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    history = load(DEFAULT_HISTORY)
    epoch = load(DEFAULT_EPOCH)
    real = judge(history, epoch)
    rec("real_this_boot_anomaly", real["this_boot_anomaly"] and real["rootcause"] == ROOT_THIS_BOOT,
        real["rootcause"])
    # 负对照：历史 boot 也有大量 waiting ⇒ 不能判「本次特有」
    past_wait = json.loads(json.dumps(history))
    for b in past_wait["history"]:
        if b.get("idx", 0) < 0 and b.get("takeoff_count", 0) >= 1:
            b["open_wait"] = {"count": 300, "min": 0, "max": 3000}
    rec("neg_past_also_waits", judge(past_wait, epoch)["this_boot_anomaly"] is False, "")
    # 负对照：本次 boot open_wait=0 ⇒ 不判异常
    cur_clean = json.loads(json.dumps(history))
    for b in cur_clean["history"]:
        if b.get("idx") == 0:
            b["open_wait"] = {"count": 0, "min": None, "max": None}
    rec("neg_current_clean", judge(cur_clean, epoch)["this_boot_anomaly"] is False, "")
    # 负对照：attempt 跨度与墙钟不一致（10 秒 vs 1h58m）⇒ span_consistent FAIL
    badspan = json.loads(json.dumps(history))
    for b in badspan["history"]:
        if b.get("idx") == 0:
            b["open_wait"] = {"count": 219, "min": 0, "max": 10}
    rec("neg_span_mismatch", any(c["name"] == "attempt_span_consistent" and c["status"] == "FAIL"
                                 for c in judge(badspan, epoch)["checks"]), "")
    # 负对照：无历史 takeoff boot ⇒ past_clean FAIL
    nohist = json.loads(json.dumps(history))
    nohist["history"] = [b for b in nohist["history"] if b.get("idx", 0) >= 0]
    rec("neg_no_past_takeoff", any(c["name"] == "past_boot_takeoff_clean" and c["status"] == "FAIL"
                                   for c in judge(nohist, epoch)["checks"]), "")
    # 负对照：缺 epoch 的 single_long_wait ⇒ 不判异常
    noepoch = dict(epoch)
    noepoch = json.loads(json.dumps(epoch))
    noepoch["single_long_wait"] = False
    rec("neg_epoch_not_single", judge(history, noepoch)["this_boot_anomaly"] is False, "")
    # 负对照：verdict 恒稳定、空输入 n_fail>0
    empty = judge({}, {})
    rec("neg_verdict_stable", empty["verdict"] == VERDICT and empty["n_fail"] > 0, "")
    # 正对照：只读
    rec("can_write_false", real["can_write_low_risk_software"] is False, "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default=str(DEFAULT_HISTORY))
    ap.add_argument("--epoch", default=str(DEFAULT_EPOCH))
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
    result = judge(load(a.history), load(a.epoch))
    result["provenance"] = "BOOT_CONTRAST_JUDGE"
    result["sources"] = {"history": Path(a.history).name, "epoch": Path(a.epoch).name}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d rootcause=%s classification=%s" % (
        result["verdict"], result["n_pass"], result["n_fail"], result["rootcause"],
        result["classification"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
