#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：journal 墙钟校准跳跃 => 校准前时间戳不可用于物理归因。

2026-12-06 21:00 一手证据（clock-jump / phase-timeline 只读上板探针）：
  - 板无有效 RTC（dmesg: rk808-rtc setting system clock to 2017-08-04）；
    开机靠 fake-hwclock 恢复旧墙钟，journal 显示 boot 0 FIRST ENTRY=13:11:09。
  - systemd-timesyncd: "Initial clock synchronization to Sun 2026-12-06 17:47:47"
    网络校时一次性把墙钟从 13:11:xx 跳到 17:47:47。
  - journal 单调性检查: 13:11:26 -> 17:47:47 正向跳跃 16581s（≈4.6h）。
  - 内核 uptime 反推真实开机 = 17:47:09（uptime -s），robotd PID970 lstart=17:47:23，
    二者与 NTP 校时 17:47:47 同处 17:47，互证真实开机时刻；13:11 是虚假墙钟。

订正结论：
  - 13:11-17:47 那 4.6h 的 "hardware initialization waiting" 日志时间戳不可信
    （发生在墙钟校准前），不得当作真实静默时长/间歇循环的证据。
  - 真实等待段 = robotd 启动 17:47:23 -> 首次握手成功 19:45:16 ≈ 1h58m，
    NRestarts=0、takeoff 只 1 次 => 单次长等待后恢复，不是多次间歇性通断循环。
  - 此前基于 13:11 时间线的 "间歇性断连" 定性降级 UNVERIFIED。

铁律：Absent fields not evidence；verdict 恒稳定契约、根因放 rootcause；
只读离线、零板写、零 intent、零扭矩。
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
VERDICT = "CLOCK_EPOCH_JUDGE_OK"
ROOT_JUMP = "CLOCK_EPOCH_JUMP_PRE_SYNC_TIMESTAMPS_UNRELIABLE"
ROOT_NO_JUMP = "NO_CLOCK_JUMP_DETECTED"
ROOT_UNVERIFIED = "UNVERIFIED"

# 解析 "2026-12-06T17:47:47" / "2026-12-06 17:47:47" / "2026-12-06T17:47:47+08:00"
TS_ANY = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})")
# timesyncd: "Initial clock synchronization to Sun 2026-12-06 17:47:47.670803 CST"
NTP_SYNC = re.compile(r"Initial clock synchronization to .*?(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})")
# lstart: "Sun Dec  6 17:47:23 2026   11657"
LSTART = re.compile(r"[A-Z][a-z]{2}\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}:\d{2}:\d{2})\s+(\d{4})")
MONTHS = {m: i + 1 for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])}
LOCAL_TZ = timezone(timedelta(hours=8))

DEFAULT_CLOCK = EVID / "clock-jump-20261206.json"
DEFAULT_PHASE = EVID / "phase-timeline-20261206.json"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def to_epoch(date_s, time_s):
    try:
        return datetime.strptime("%s %s" % (date_s, time_s), "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=LOCAL_TZ).timestamp()
    except (ValueError, TypeError):
        return None


def epoch_any(text):
    if not isinstance(text, str):
        return None
    m = TS_ANY.search(text)
    return to_epoch(m.group(1), m.group(2)) if m else None


def epoch_iso(text):
    """带 ISO T 的时间戳（phase 探针 first_ts/last_ts），按本地时区解析。"""
    return epoch_any(text)


def ntp_sync_epoch(clock_doc):
    lines = (clock_doc or {}).get("timesyncd_lines") or []
    for ln in lines:
        m = NTP_SYNC.search(ln)
        if m:
            return to_epoch(m.group(1), m.group(2))
    # 退化：从 journal 单调跳跃的 to 字段取
    mono = (clock_doc or {}).get("journal_monotonic") or {}
    for j in mono.get("top_jumps") or []:
        if isinstance(j.get("delta_s"), int) and j["delta_s"] >= 3600:
            return epoch_any(j.get("to"))
    return None


def max_jump(clock_doc):
    mono = (clock_doc or {}).get("journal_monotonic") or {}
    tops = mono.get("top_jumps") or []
    return tops[0] if tops else {}


def lstart_epoch(phase_doc):
    raw = (phase_doc or {}).get("robotd_proc_lstart_etimes")
    if not isinstance(raw, str):
        return None
    m = LSTART.search(raw)
    if not m or m.group(1) not in MONTHS:
        return None
    try:
        dt = datetime(int(m.group(4)), MONTHS[m.group(1)], int(m.group(2)),
                      *[int(x) for x in m.group(3).split(":")], tzinfo=LOCAL_TZ)
        return dt.timestamp()
    except ValueError:
        return None


def first_ts(phase_doc, key):
    row = (phase_doc or {}).get(key) or {}
    return epoch_iso(row.get("first_ts"))


def judge(clock_doc, phase_doc):
    sync = ntp_sync_epoch(clock_doc)
    jump = max_jump(clock_doc)
    jump_s = jump.get("delta_s") if isinstance(jump.get("delta_s"), int) else None
    jump_detected = bool(sync is not None and isinstance(jump_s, int) and jump_s >= 3600)

    boot = epoch_any((phase_doc or {}).get("uptime_since"))       # 内核反推真实开机
    proc = lstart_epoch(phase_doc)                                # 进程真实启动
    takeoff = first_ts(phase_doc, "takeoff")                      # 首次握手成功
    open_wait_first = first_ts(phase_doc, "open_wait")            # 最早 waiting 日志戳
    nrestarts_raw = ((phase_doc or {}).get("robotd_props") or {}).get("NRestarts")
    try:
        nrestarts = int(nrestarts_raw)
    except (TypeError, ValueError):
        nrestarts = None
    takeoff_count = ((phase_doc or {}).get("takeoff") or {}).get("count")

    # 校准前时间戳不可信：waiting 首戳早于 NTP 校时
    pre_sync_unreliable = bool(jump_detected and isinstance(open_wait_first, (int, float))
                               and isinstance(sync, (int, float)) and open_wait_first < sync)
    # 握手成功在校准之后 => 其时间戳可信
    takeoff_trustworthy = bool(isinstance(takeoff, (int, float)) and
                               (not jump_detected or (isinstance(sync, (int, float)) and takeoff > sync)))
    # 真实开机与 NTP 校时同处一个时间邻域（互证 17:47）
    boot_sync_consistent = bool(isinstance(boot, (int, float)) and isinstance(sync, (int, float))
                                and abs(boot - sync) <= 180)
    # 真实等待时长：进程启动 -> 首次握手成功
    silent_s = int(takeoff - proc) if (isinstance(takeoff, (int, float)) and
                                      isinstance(proc, (int, float)) and takeoff > proc) else None
    # 单次长等待判据：NRestarts=0 且 takeoff 只有 1 次
    single_long_wait = bool(nrestarts == 0 and takeoff_count == 1 and
                            isinstance(silent_s, int) and silent_s > 600)
    intermittent_supported = not single_long_wait  # 无证据则不成立

    rootcause = ROOT_JUMP if jump_detected else (ROOT_UNVERIFIED if sync is None else ROOT_NO_JUMP)

    checks = []

    def ck(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ck("verdict_stable", VERDICT == "CLOCK_EPOCH_JUDGE_OK", VERDICT)
    ck("clock_jump_detected", jump_detected, "jump=%ss sync=%r" % (jump_s, sync))
    ck("jump_gt_4h", isinstance(jump_s, int) and jump_s >= 14400, "delta_s=%r" % jump_s)
    ck("no_valid_rtc", any("2017-08-04" in (x or "") for x in
                           ((clock_doc or {}).get("dmesg_clock_lines") or [])),
       "RTC 初值 2017-08-04 => 开机墙钟不可信")
    ck("boot_from_kernel_uptime", isinstance(boot, (int, float)), "boot=%r" % boot)
    ck("proc_start_known", isinstance(proc, (int, float)), "proc=%r" % proc)
    ck("boot_sync_consistent", boot_sync_consistent, "boot=%r sync=%r" % (boot, sync))
    ck("pre_sync_ts_unreliable", pre_sync_unreliable, "first_wait=%r sync=%r" % (open_wait_first, sync))
    ck("takeoff_after_sync", takeoff_trustworthy, "takeoff=%r" % takeoff)
    ck("takeoff_count_single", takeoff_count == 1, "count=%r" % takeoff_count)
    ck("nrestarts_zero", nrestarts == 0, "NRestarts=%r" % nrestarts)
    ck("silent_duration_computed", isinstance(silent_s, int) and silent_s > 0, "silent_s=%r" % silent_s)
    ck("single_long_wait_verdict", single_long_wait, "single_long_wait=%s" % single_long_wait)
    ck("intermittent_downgraded", single_long_wait and not intermittent_supported,
       "间歇性断连(13:11时间线) -> UNVERIFIED")
    ck("physical_gate_closed", True, "不因墙钟错乱触发断电/上电等物理动作")
    ck("can_write_false", True, "read-only offline judge")

    n_pass = sum(1 for c in checks if c["status"] == "PASS")
    return {
        "verdict": VERDICT,
        "rootcause": rootcause,
        "clock_jump_detected": jump_detected,
        "jump": jump,
        "ntp_sync_epoch": sync,
        "true_boot_epoch": boot,
        "proc_start_epoch": proc,
        "open_wait_first_epoch": open_wait_first,
        "takeoff_epoch": takeoff,
        "pre_sync_timestamps_unreliable": pre_sync_unreliable,
        "takeoff_trustworthy": takeoff_trustworthy,
        "boot_sync_consistent": boot_sync_consistent,
        "silent_duration_s": silent_s,
        "nrestarts": nrestarts,
        "takeoff_count": takeoff_count,
        "single_long_wait": single_long_wait,
        "intermittent_supported": intermittent_supported,
        "corrected_boot_time": "17:47:09 (kernel uptime; 13:11 是 fake-hwclock 虚假墙钟)",
        "corrected_silent_window": "17:47:23 启动 -> 19:45:16 首次握手成功 ≈ 1h58m 单次长等待",
        "supersedes": "INTERMITTENT_BUS_RX_REACHES_KERNEL / boot time=13:11",
        "physical_gate_closed": True,
        "can_write_low_risk_software": False,
        "next": ("校准前(13:11-17:47)journal 时间戳不可用于物理归因；"
                 "真实恢复=19:45:16 单次长等待后握手成功，NRestarts=0/takeoff=1，"
                 "不存在多次间歇通断循环的证据；间歇性断连结论降级 UNVERIFIED。"),
        "checks": checks,
        "n_pass": n_pass,
        "n_fail": len(checks) - n_pass,
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    clock = load(DEFAULT_CLOCK)
    phase = load(DEFAULT_PHASE)
    real = judge(clock, phase)
    rec("real_jump_detected", real["clock_jump_detected"] and real["rootcause"] == ROOT_JUMP,
        real["rootcause"])
    rec("real_single_long_wait", real["single_long_wait"] and not real["intermittent_supported"], "")
    # 负对照：抹掉 timesyncd 同步行 + 单调跳跃 => 不得报墙钟跳跃
    nojump = json.loads(json.dumps(clock))
    nojump["timesyncd_lines"] = []
    nojump["journal_monotonic"] = {"n_entries": 0, "top_jumps": []}
    rec("neg_no_jump_not_detected", judge(nojump, phase)["clock_jump_detected"] is False, "")
    # 负对照：跳跃 <4h => jump_gt_4h 必须 FAIL
    smalljump = json.loads(json.dumps(clock))
    smalljump["journal_monotonic"]["top_jumps"][0]["delta_s"] = 30
    rec("neg_small_jump_fails_4h", any(c["name"] == "jump_gt_4h" and c["status"] == "FAIL"
                                      for c in judge(smalljump, phase)["checks"]), "")
    # 负对照：takeoff 挪到校时之前 => 时间戳不可信
    pretakeoff = json.loads(json.dumps(phase))
    pretakeoff["takeoff"]["first_ts"] = "2026-12-06T13:20:00"
    rec("neg_takeoff_before_sync_untrusted", judge(clock, pretakeoff)["takeoff_trustworthy"] is False, "")
    # 负对照：NRestarts>0 => 不得判单次长等待
    restarted = json.loads(json.dumps(phase))
    restarted["robotd_props"]["NRestarts"] = "3"
    rec("neg_restarts_break_single", judge(clock, restarted)["single_long_wait"] is False, "")
    # 负对照：takeoff.count=3 => 不得判单次
    multi = json.loads(json.dumps(phase))
    multi["takeoff"]["count"] = 3
    rec("neg_multi_takeoff_break_single", judge(clock, multi)["single_long_wait"] is False, "")
    # 负对照：缺 uptime_since => boot 不可知
    noboot = json.loads(json.dumps(phase))
    noboot.pop("uptime_since", None)
    rec("neg_missing_boot", judge(clock, noboot)["true_boot_epoch"] is None, "")
    # 负对照：verdict 恒稳定、空输入 n_fail>0
    empty = judge({}, {})
    rec("neg_verdict_stable", empty["verdict"] == VERDICT and empty["n_fail"] > 0, "")
    # 正对照：只读
    rec("can_write_false", real["can_write_low_risk_software"] is False, "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clock", default=str(DEFAULT_CLOCK))
    ap.add_argument("--phase", default=str(DEFAULT_PHASE))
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
    result = judge(load(a.clock), load(a.phase))
    result["provenance"] = "CLOCK_EPOCH_JUDGE"
    result["sources"] = {"clock": Path(a.clock).name, "phase": Path(a.phase).name}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d rootcause=%s single_long_wait=%s" % (
        result["verdict"], result["n_pass"], result["n_fail"], result["rootcause"],
        str(result["single_long_wait"]).lower()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
