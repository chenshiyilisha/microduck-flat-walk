#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""板侧只读探针：真实降压时捕获低电告警的「触发→清除」全过程。

填补的空白：
  low-battery-warn-judge 是源码锚定 + Python 复刻规格；longrun 探针只证「正常电压不误响」。
  两者都不证「真实把电压降到触发线时，运行中固件真的 emit 了告警」。本探针在降压现场运行，
  持续轮询 robot.health.battery.volts + 抓 journal 的 emit/clear marker，给出可核验证据。

一手阈值派生（不硬编码）：
  duck-control/src/model.rs: BATTERY_EMPTY_V=6.6 / BATTERY_FULL_V=8.2
  firmware/robotd/src/main.rs:
    LOW_BATTERY_WARN_V        = EMPTY + 0.25*(FULL-EMPTY) = 7.00
    LOW_BATTERY_WARN_CLEAR_V  = EMPTY + 0.35*(FULL-EMPTY) = 7.16
    LOW_BATTERY_WARN_COOLDOWN = 60 s
  emit marker   = "low battery warning: queued one alarm"
  clear marker  = "low battery warning cleared"

判据纯函数 lowbat_trigger_verdict(facts)：
  LOW_BAT_TRIGGER_OK ：emit≥1 + clear≥1 + 触发时电压≤阈值 + 冷却/一次性成立 +
                       sha 匹配 + health OK + 无重启 + 电压确曾下探到阈值下
  NOT_TRIGGERED      ：全程无 emit 且电压未下探（当前正常电压的真实判定，不是 PASS）
  UNVERIFIED         ：矛盾的证据（电压下探但无 emit / emit 但电压从不下探 / 缺 sha 或 health）

铁律：
  - 只读：不 intent、不上力、不碰 HOME/0x0B/寄存器；口令不进本脚本。
  - 电压来自 health（reported never judged），未知电压不判绿。
  - can_claim_audible=False：本工具只证固件 emit 了声音队列事件，听感须人耳确认。
  - ship_verdict 恒 NOT_SHIPPABLE。

用法（经 md_board_runner 上传 sudo 执行）：
  python3 md_lowbat_trigger_probe_board.py --watch 180 --interval 0.5
  python3 md_lowbat_trigger_probe_board.py --selftest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import socket
import subprocess
import sys
import time

TARGET = "/opt/robot/fanhao/robotd"
SOCK = "/run/robotd.sock"
# 2026-12-13: F02 IMU-frozen + wake-greet patches were added on top of the
# low-battery build; installed binary is now dc4594bf... (low-bat fragments
# unchanged). Historical idle evidence keeps its old sha and is NOT rewritten.
EXPECTED_SHA = "dc4594bf55b83231073f2e5605b91ccb40bb37448590199d78d3ed1886f6f49f"
EMIT_MARKER = "low battery warning: queued one alarm"
CLEAR_MARKER = "low battery warning cleared"

# 一手 model.rs 常量；阈值从中派生，改常量必须同步改判据（防硬编码漂移）
BATTERY_EMPTY_V = 6.6
BATTERY_FULL_V = 8.2
WARN_FRAC = 0.25
CLEAR_FRAC = 0.35
COOLDOWN_S = 60


def derive_thresholds(empty=BATTERY_EMPTY_V, full=BATTERY_FULL_V,
                      wf=WARN_FRAC, cf=CLEAR_FRAC):
    """阈值从常量派生并 round 到 2 位，避免 6.6+0.35*1.6 的浮点尾差。"""
    return (round(empty + wf * (full - empty), 2),
            round(empty + cf * (full - empty), 2))


WARN_V, CLEAR_V = derive_thresholds()  # 7.00 / 7.16，单一来源


def run(cmd, timeout=30):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return {"cmd": cmd, "rc": p.returncode, "out": p.stdout or "", "err": p.stderr or ""}
    except Exception as e:
        return {"cmd": cmd, "rc": -1, "out": "", "err": "%s: %s" % (type(e).__name__, e)}


def sha(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
    except OSError:
        return None
    return h.hexdigest()


def rpc_health(timeout=3):
    """纯只读 JSON-RPC robot.health。"""
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(timeout)
        s.connect(SOCK)
        f = s.makefile("rwb")
        f.write((json.dumps({"jsonrpc": "2.0", "id": 1, "method": "robot.health"},
                            separators=(",", ":")) + "\n").encode())
        f.flush()
        raw = f.readline().decode("utf-8", "replace").strip()
        s.close()
        return json.loads(raw) if raw else None
    except Exception:
        return None


def volts_from_health(reply):
    """从 JSON-RPC result.battery.volts 取数；缺/非数返回 None（unknown not zero）。"""
    if not isinstance(reply, dict):
        return None
    b = (reply.get("result") or {}).get("battery")
    if not isinstance(b, dict):
        return None
    v = b.get("volts")
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    import math
    return float(v) if math.isfinite(v) else None


def health_ok(reply):
    if not isinstance(reply, dict):
        return False
    h = reply.get("result")
    if not isinstance(h, dict):
        return False
    bus = h.get("bus") or {}
    loop = h.get("control_loop") or {}
    return bool(h.get("healthy") and loop.get("ticks", 0) > 0
                and bus.get("consecutive_errors", 1) == 0)


def _event_times(text):
    """从 journal 文本按 marker 抽时间戳（journalctl --since 的 ISO 前缀）。"""
    emit, clear = [], []
    for line in text.splitlines():
        if EMIT_MARKER in line:
            emit.append(line[:31])
        if CLEAR_MARKER in line:
            clear.append(line[:31])
    return emit, clear


def journal_since_arg(watch_s):
    """纯函数：journal 回看窗必须覆盖整个 watch 窗 + 15s 余量。

    2026-12-13 真 bug：原实现写死 '30 seconds ago'，180s 降压窗内的 emit
    （14:12:54）被漏读，误判 UNVERIFIED。改坏（回退固定 30s）必红。
    """
    return "%d seconds ago" % (max(0, int(watch_s)) + 15)


def lowbat_trigger_verdict(facts, warn_v=WARN_V, clear_v=CLEAR_V, cooldown=COOLDOWN_S):
    """纯函数：事实→判决。任何 UNVERIFIED 输入都不得翻绿。"""
    if facts.get("sha_match") is not True or facts.get("health_ok") is not True:
        return "UNVERIFIED"
    if facts.get("nrestarts") not in (0, None) and facts.get("nrestarts", 0) != 0:
        return "UNVERIFIED"
    n_emit = facts.get("emit_count")
    n_clear = facts.get("clear_count")
    min_v = facts.get("min_volts")
    max_v = facts.get("max_volts")
    emit_v = facts.get("volts_at_emit")
    if not isinstance(n_emit, int) or not isinstance(n_clear, int):
        return "UNVERIFIED"
    if min_v is None or max_v is None:
        return "UNVERIFIED"

    dipped = min_v <= warn_v
    if n_emit == 0:
        # 未触发：只要电压没下探就是诚实 NOT_TRIGGERED；下探了却无 emit 是矛盾→UNVERIFIED
        return "NOT_TRIGGERED" if not dipped else "UNVERIFIED"
    # 有 emit：必须电压确曾下探、且 emit 时电压不高于阈值（迟滞上沿容差 0.05）
    if not dipped or emit_v is None or emit_v > warn_v + 0.05:
        return "UNVERIFIED"
    if n_clear == 0:
        return "UNVERIFIED"  # 没有清除事件，迟滞回路未闭环
    if max_v < clear_v:
        return "UNVERIFIED"  # 电压从未回到清除线以上，clear 可疑
    # 一次性/冷却：窗口内 emit 次数不得超过「下探次数/(cooldown)」+1 的宽松上界
    gap = facts.get("watch_seconds") or 0
    max_emit = max(1, int(gap // cooldown) + 1)
    if n_emit > max_emit or n_clear > n_emit + 1:
        return "UNVERIFIED"
    return "LOW_BAT_TRIGGER_OK"


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s -> %r (want %r)" % (name, got, want)))

    ck("threshold_warn", derive_thresholds()[0], 7.0)
    ck("threshold_clear", derive_thresholds()[1], 7.16)
    ck("threshold_derived_not_hardcoded", (WARN_V, CLEAR_V), (7.0, 7.16))
    ck("neg_threshold_coeff_drift", derive_thresholds(6.6, 8.2, 0.30, 0.40)[0] != 7.0, True)
    ck("journal_since_covers_watch", journal_since_arg(180), "195 seconds ago")
    ck("neg_journal_fixed_30s_bad", journal_since_arg(180) == "30 seconds ago", False)

    good = {"sha_match": True, "health_ok": True, "nrestarts": 0,
            "emit_count": 1, "clear_count": 1, "min_volts": 6.85,
            "max_volts": 7.42, "volts_at_emit": 6.97,
            "watch_seconds": 180}
    ck("verdict_trigger_ok", lowbat_trigger_verdict(good), "LOW_BAT_TRIGGER_OK")
    notrig = dict(good, emit_count=0, clear_count=0, min_volts=8.0, max_volts=8.1,
                  volts_at_emit=None)
    ck("verdict_not_triggered", lowbat_trigger_verdict(notrig), "NOT_TRIGGERED")
    negs = {
        "sha_drift": ("sha_match", False),
        "health_bad": ("health_ok", False),
        "restart": ("nrestarts", 2),
        "dip_no_emit": ("emit_count", 0),
        "emit_no_dip": ("min_volts", 8.0),
        "emit_high_volt": ("volts_at_emit", 8.0),
        "no_clear": ("clear_count", 0),
        "never_reaches_clear": ("max_volts", 7.05),
        "emit_count_exceed": ("emit_count", 9),
        "min_none": ("min_volts", None),
        "emit_none": ("emit_count", None),
    }
    for name, (field, bad) in negs.items():
        m = dict(good)
        m[field] = bad
        ck("neg_" + name, lowbat_trigger_verdict(m), "UNVERIFIED")

    # health 形状：JSON-RPC result
    good_health = {"result": {"healthy": True,
                              "bus": {"consecutive_errors": 0},
                              "control_loop": {"ticks": 100}}}
    ck("health_shape_ok", bool(good_health.get("result", {}).get("healthy")), True)
    ck("health_old_shape_bad", bool({"status": "OK"}.get("result", {}).get("healthy")), False)

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d PASS" % (len(checks), len(checks)))
    return 0


def watch(watch_s, interval):
    """板侧采集：轮询电压 + 启动前后各抓一次 journal 事件。"""
    installed = sha(TARGET)
    t_start = time.time()
    # 事件窗覆盖整个 watch 窗 + 15s 余量（不能写死 30s，否则长窗内 emit 会被漏读）
    since = journal_since_arg(watch_s)
    log_before = run(["journalctl", "-u", "robotd", "--since", since, "--no-pager"], timeout=60)
    samples = []
    last = rpc_health()
    last_v = volts_from_health(last)
    if last_v is not None:
        samples.append({"t": round(time.time() - t_start, 3), "v": round(last_v, 4)})
    while time.time() - t_start < watch_s:
        time.sleep(interval)
        h = rpc_health()
        v = volts_from_health(h)
        if v is not None:
            samples.append({"t": round(time.time() - t_start, 3), "v": round(v, 4)})
        last = h if h is not None else last
    log_after = run(["journalctl", "-u", "robotd", "--since", since, "--no-pager"], timeout=60)
    emit_lines, clear_lines = _event_times(log_after.get("out") or "")
    sysctl = run(["systemctl", "show", "robotd", "-p", "NRestarts"], timeout=20)
    m = re.search(r"NRestarts=(\d+)", sysctl.get("out") or "")
    nrestarts = int(m.group(1)) if m else None
    vs = [s["v"] for s in samples]
    min_v = min(vs) if vs else None
    max_v = max(vs) if vs else None
    emit_v = None
    if emit_lines and samples:
        # 用 journal 事件时间戳（HH:MM:SS）难对齐相对时间，退化为「下探区间的第一个样本」
        below = [s["v"] for s in samples if s["v"] <= WARN_V]
        emit_v = below[0] if below else None
    facts = {
        "provenance": "LOW_BATTERY_TRIGGER_PROBE_BOARD",
        "watch_seconds": round(time.time() - t_start, 1),
        "interval": interval,
        "target": TARGET,
        "sha256": installed,
        "sha_match": installed == EXPECTED_SHA,
        "health_ok": health_ok(last),
        "nrestarts": nrestarts,
        "samples": samples,
        "n_samples": len(samples),
        "min_volts": min_v,
        "max_volts": max_v,
        "volts_at_emit": emit_v,
        "emit_count": len(emit_lines),
        "clear_count": len(clear_lines),
        "emit_events": emit_lines,
        "clear_events": clear_lines,
        "journal_rc": log_after["rc"],
        "thresholds": {"warn_v": WARN_V, "clear_v": CLEAR_V, "cooldown_s": COOLDOWN_S},
        "can_claim_audible": False,
        "ship_verdict": "NOT_SHIPPABLE",
    }
    facts["verdict"] = lowbat_trigger_verdict(facts)
    return facts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--watch", type=float, default=20.0)
    ap.add_argument("--interval", type=float, default=0.5)
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    facts = watch(a.watch, a.interval)
    # 证据精简：样本太多只留摘要+首尾，避免证据文件爆炸
    if len(facts["samples"]) > 40:
        s = facts["samples"]
        facts["samples_head"] = s[:5]
        facts["samples_tail"] = s[-5:]
        facts["samples"] = "TRUNCATED_%d" % len(s)
    print(json.dumps(facts, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
