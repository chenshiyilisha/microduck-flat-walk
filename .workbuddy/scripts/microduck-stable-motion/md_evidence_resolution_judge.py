#!/usr/bin/env python3
"""证据时间分辨率门禁：判定 NDJSON 帧能否支撑其被断言现象的时间粒度。

为什么需要（本轮真实发现）：
  三段历史 monitor 帧的 `loop.hz≈50`（控制环自报），但相邻落盘帧的 `t` 间隔
  中位数 0.1191 s（≈8.4 Hz）、p95 0.1205 s。二者是**不同层**：控制环 50Hz，
  落盘被节流到 ~8.4Hz。此前若干工具用这些帧计算"提前量/逐帧抖动"时，
  隐含按"一帧≈一个 tick"解释，实际一帧≈6 个 tick。
  ⇒ 用 120ms 分辨率的帧去断言 10/20/50/80/100ms 级现象是**采样混叠**：
    结论可能数值上 PASS/FAIL，但时间粒度上不可信。

一手锚（control48-source-20261202）：
  feetech.rs:135   TELEMETRY_DEADLINE_MS = 20        （每 tick 完整 telemetry = 50Hz）
  feetech.rs:142   CONTROL_READBACK_DEADLINE_MS = 10  （15 舵机状态切换确认）
  feetech.rs:1913  完整样本新鲜度硬门 100ms
  main.rs / trunk_imu.rs  HOST_IMU_MAX_AGE = 50ms、关节 holding = 80ms
  robotd/src/feetech_commissioning.rs:1440,1844  next_publish = tick + 100ms（发布节流）

判定原则：
  - 分层：控制环频率（loop.hz）与落盘频率（1/Δt）必须分开报，不得混用。
  - 可观测性：若帧间隔 p95 > 现象特征时间，该帧对该现象标 UNOBSERVABLE，
    不是"现象不存在"，而是"这份证据看不见"。
  - tick 级稳定性声称只有在落盘 p95 ≤ 20ms 且 loop.hz 达标时才允许。
  - 一手语义：main.rs「t: state.started.elapsed()」（帧组装时刻）、
    「t_ns: sensors_read_ns = read_at」（传感器读取时刻）。二者之差是**数据陈旧度**，
    不是时钟错误；陈旧度抖动 > IMU 50ms 预算 ⇒ 帧内字段非同一时刻快照，标 UNVERIFIED。
  - Absent 字段 / 坏文件 → UNVERIFIED，不造绿；can_claim_motion_stable 恒 false。

用法：
  md_evidence_resolution_judge.py --segment NAME=FRAMES.ndjson [--segment ...] \
      [--out OUT.json] [--json]
  md_evidence_resolution_judge.py --selftest
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

# 一手现象特征时间（毫秒）：名字 / 预算 / 来源
PHENOMENA = [
    ("readback_10ms", 10.0, "CONTROL_READBACK_DEADLINE_MS feetech.rs:142"),
    ("telemetry_20ms", 20.0, "TELEMETRY_DEADLINE_MS feetech.rs:135 (50Hz tick)"),
    ("imu_max_age_50ms", 50.0, "HOST_IMU_MAX_AGE / trunk_imu settle"),
    ("joint_holding_80ms", 80.0, "JOINT_COAST holding window"),
    ("sample_hard_gate_100ms", 100.0, "complete sample no older than 100ms feetech.rs:1913"),
    ("fall_onset_600ms", 600.0, "5-frame baseline at observed 8.4Hz capture"),
]

TICK_PASS_MS = 20.0        # 声称 tick 级所需的最差落盘间隔
LOOP_HZ_FLOOR = 45.0       # 与 md_stability_series MIN_HZ 一致
T_LAG_SAME_MS = 2.0        # ≤2ms 视为同刻快照
T_LAG_BUDGET_MS = 50.0     # >IMU 50ms 预算 ⇒ 字段非同刻，判 UNVERIFIED
MIN_FRAMES = 8


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _pct(sorted_vals, q):
    if not sorted_vals:
        return None
    i = int((len(sorted_vals) - 1) * q)
    return sorted_vals[i]


def load_frames(path) -> list:
    """monitor NDJSON 是 JSON-RPC 通知，帧体在 params/result/state 里。
    解包约定与 md_stability_series_judge.state() 一致，不复制判定算法。"""
    p = Path(path)
    out = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                st = json.loads(line)
            except Exception:
                continue
            for key in ("params", "result", "state"):
                if isinstance(st, dict) and isinstance(st.get(key), dict):
                    st = st[key]
                    break
            if isinstance(st, dict) and "safety" in st:
                out.append(st)
    return out


def judge_segment(name: str, frames: list) -> dict:
    checks = []

    def add(key, status, detail):
        checks.append({"name": key, "status": status, "detail": detail})

    ts = [_num(x.get("t")) for x in frames]
    tns = [x.get("t_ns") for x in frames]
    n = len(frames)

    if n < MIN_FRAMES or any(v is None for v in ts):
        add("timestamps_present", "UNVERIFIED",
            "n=%d need>=%d, t 缺失/非数值" % (n, MIN_FRAMES))
        return _finish_segment(name, checks, None)

    add("timestamps_present", "PASS", "n=%d 帧带有效 t" % n)

    dts = [b - a for a, b in zip(ts, ts[1:])]
    if any(d <= 0 for d in dts):
        add("timestamps_monotonic", "FAIL",
            "非严格递增间隔 %d 处" % sum(1 for d in dts if d <= 0))
    else:
        add("timestamps_monotonic", "PASS", "t 严格递增")

    ds = sorted(dts)
    p50, p95, dmax = _pct(ds, 0.5), _pct(ds, 0.95), ds[-1]
    hz = 1.0 / p50 if p50 and p50 > 0 else None
    add("capture_interval_measured", "PASS",
        "p50=%.1fms p95=%.1fms max=%.1fms ⇒ capture=%.2fHz" %
        (p50 * 1000, p95 * 1000, dmax * 1000, hz or 0.0))

    # 数据陈旧度：t=帧组装时刻、t_ns=传感器读取时刻；绝对差含启动偏移无意义，
    # 只看 lag 的离散度（同一时刻快照 ⇒ lag 近似常数）。
    good_ns = [x for x in tns if isinstance(x, int) and not isinstance(x, bool)]
    if len(good_ns) < n:
        add("sensor_to_frame_lag", "UNVERIFIED",
            "t_ns 缺失 %d/%d 帧，不判字段同时性" % (n - len(good_ns), n))
        lag_spread_ms = None
    else:
        lags = [tv - nv / 1e9 for tv, nv in zip(ts, good_ns)]
        lag_spread_ms = (max(lags) - min(lags)) * 1000
        lag_status = ("PASS" if lag_spread_ms <= T_LAG_BUDGET_MS else "UNVERIFIED")
        add("sensor_to_frame_lag", lag_status,
            "传感器读→帧组装陈旧度抖动 %.3fms（同刻≤%.1fms，超%.0fms 预算即非同刻快照）" %
            (lag_spread_ms, T_LAG_SAME_MS, T_LAG_BUDGET_MS))

    # 控制环自报频率（与落盘频率分层）
    loop_hz = [_num((x.get("loop") or {}).get("hz")) for x in frames]
    valid_hz = [v for v in loop_hz if v is not None]
    if not valid_hz:
        add("two_layer_sampling", "UNVERIFIED", "loop.hz 缺失，无法分层")
        loop_mean = None
    else:
        loop_mean = sum(valid_hz) / len(valid_hz)
        if hz and loop_mean >= LOOP_HZ_FLOOR and hz < loop_mean * 0.9:
            add("two_layer_sampling", "PASS",
                "控制环 %.2fHz ≠ 落盘 %.2fHz（节流层），禁止混用" %
                (loop_mean, hz))
        else:
            add("two_layer_sampling", "PASS",
                "控制环 %.2fHz / 落盘 %.2fHz" % (loop_mean, hz or 0.0))

    # 现象可观测性：帧间隔 p95 决定能否看见该时间尺度
    observability = {}
    for key, budget_ms, src in PHENOMENA:
        ok = p95 * 1000 <= budget_ms + 1e-6  # 边界相等视为可见
        observability[key] = {
            "observable": ok,
            "budget_ms": budget_ms,
            "capture_p95_ms": round(p95 * 1000, 3),
            "source": src,
        }
        add("observable_" + key, "PASS" if ok else "UNVERIFIED",
            "%s p95=%.1fms %s %s" %
            ("可见" if ok else "不可见(非不存在)", p95 * 1000,
             "<=%.0fms" % budget_ms if ok else ">%.0fms" % budget_ms, src))

    # tick 级稳定性声称
    tick_ok = (p95 * 1000 <= TICK_PASS_MS and
               loop_mean is not None and loop_mean >= LOOP_HZ_FLOOR)
    add("tick_level_claim", "PASS" if tick_ok else "FAIL",
        "p95=%.1fms loop=%.2fHz ⇒ %s" %
        (p95 * 1000, loop_mean or 0.0,
         "允许 tick 级声称" if tick_ok else "禁止用本帧声称 tick 级稳定"))

    # 由这些帧导出的任何提前量的分辨率下限
    add("lead_time_precision", "PASS" if p95 * 1000 <= TICK_PASS_MS else "UNVERIFIED",
        "相邻信号 onset 的时间差分辨率 ≥ p95=%.1fms，禁止声称亚采样精度" %
        (p95 * 1000))

    return _finish_segment(name, checks, {
        "frames": n,
        "capture_p50_ms": round(p50 * 1000, 3),
        "capture_p95_ms": round(p95 * 1000, 3),
        "capture_max_ms": round(dmax * 1000, 3),
        "capture_hz": round(hz, 3) if hz else None,
        "loop_hz_mean": round(loop_mean, 3) if loop_mean is not None else None,
        "sensor_lag_spread_ms": round(lag_spread_ms, 3) if lag_spread_ms is not None else None,
        "observability": observability,
        "tick_level_claim_allowed": tick_ok,
        "baseline_5_frames_ms": round(p50 * 5 * 1000, 1),
    })


def _finish_segment(name, checks, stats):
    nf = sum(1 for c in checks if c["status"] == "FAIL")
    nu = sum(1 for c in checks if c["status"] == "UNVERIFIED")
    if nf:
        verdict = "RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS"
    elif nu:
        verdict = "PARTIAL_RESOLUTION"
    else:
        verdict = "RESOLUTION_OK"
    return {
        "name": name,
        "verdict": verdict,
        "n_pass": sum(1 for c in checks if c["status"] == "PASS"),
        "n_fail": nf,
        "n_unverified": nu,
        "stats": stats,
        "checks": checks,
    }


def judge(segments: list) -> dict:
    """segments: [(name, frames_or_path), ...]"""
    segs = []
    for name, frames in segments:
        if isinstance(frames, (str, Path)):
            try:
                frames = load_frames(frames)
            except OSError as e:
                segs.append(_finish_segment(name, [
                    {"name": "file_readable", "status": "UNVERIFIED",
                     "detail": "读不到 %s: %s" % (frames, e)}], None))
                continue
        segs.append(judge_segment(name, frames))

    checks = []
    for s in segs:
        for c in s["checks"]:
            checks.append({"name": "%s/%s" % (s["name"], c["name"]),
                           "status": c["status"], "detail": c["detail"]})

    any_tick = all((s["stats"] or {}).get("tick_level_claim_allowed", False) for s in segs)
    if not segs:
        verdict = "UNVERIFIED"
    elif any(s["n_fail"] for s in segs):
        verdict = "RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS"
    elif any(s["n_unverified"] for s in segs):
        verdict = ("UNVERIFIED" if
                   sum(s["n_pass"] for s in segs) == 0 else "PARTIAL_RESOLUTION")
    else:
        verdict = "RESOLUTION_OK"

    return {
        "verdict": verdict,
        "n_pass": sum(1 for c in checks if c["status"] == "PASS"),
        "n_fail": sum(1 for c in checks if c["status"] == "FAIL"),
        "n_unverified": sum(1 for c in checks if c["status"] == "UNVERIFIED"),
        "segments": segs,
        "checks": checks,
        "conclusions": {
            "tick_level_claim_allowed": bool(any_tick),
            "two_layer_sampling": any(
                (s["stats"] or {}).get("loop_hz_mean") and
                (s["stats"] or {}).get("capture_hz") and
                (s["stats"] or {}).get("loop_hz_mean") >
                1.1 * (s["stats"] or {}).get("capture_hz", 0) for s in segs),
            "lead_time_precision_limited": any(
                (s["stats"] or {}).get("capture_p95_ms", 0) > TICK_PASS_MS for s in segs),
        },
        "can_claim_motion_stable": False,
        "ship_verdict_unchanged": "NOT_SHIPPABLE",
    }


def _synth(dt_ms=120.0, n=24, *, monotonic=True, ns_ok=True, with_ns=True, hz=50.0):
    frames = []
    t = 100.0
    for i in range(n):
        x = {"t": t, "loop": {"hz": hz}}
        if with_ns:
            x["t_ns"] = int(t * 1e9) if ns_ok else int(t * 1e9) + i * 5_000_000
        frames.append(x)
        t += dt_ms / 1000.0
    if not monotonic:
        frames[5]["t"] = frames[4]["t"] - 0.01
    return frames


def selftest() -> int:
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    # 1 正常：120ms 真实节奏 → tick 级红、imu 50ms 不可见
    r = judge([("real120", _synth())])
    add("real_capture_tick_red", r["verdict"] == "RESOLUTION_INSUFFICIENT_FOR_TICK_CLAIMS")
    add("real_capture_imu_unobservable",
        any(c["name"] == "real120/observable_imu_max_age_50ms" and
            c["status"] == "UNVERIFIED" for c in r["checks"]))
    add("real_capture_fall_onset_visible",
        any(c["name"] == "real120/observable_fall_onset_600ms" and
            c["status"] == "PASS" for c in r["checks"]))

    # 2 负对照：10ms 采样 → tick 级允许
    r2 = judge([("fast10", _synth(dt_ms=10.0))])
    add("neg_fast_capture_tick_ok",
        r2["verdict"] == "RESOLUTION_OK" and
        r2["conclusions"]["tick_level_claim_allowed"] is True)

    # 3 负对照：非单调 → FAIL
    r3 = judge([("nonmono", _synth(monotonic=False))])
    add("neg_nonmonotonic_red",
        any(c["name"] == "nonmono/timestamps_monotonic" and
            c["status"] == "FAIL" for c in r3["checks"]))

    # 4 负对照：传感器读→帧组装陈旧度抖动 >50ms → UNVERIFIED（字段非同刻）
    r4 = judge([("stalelag", _synth(ns_ok=False))])
    add("neg_stale_lag_unverified",
        any(c["name"] == "stalelag/sensor_to_frame_lag" and
            c["status"] == "UNVERIFIED" for c in r4["checks"]))

    # 5 缺 t_ns → UNVERIFIED，不造绿
    r5 = judge([("nons", _synth(with_ns=False))])
    add("missing_tns_unverified",
        any(c["name"] == "nons/sensor_to_frame_lag" and
            c["status"] == "UNVERIFIED" for c in r5["checks"]))

    # 6 坏文件 → UNVERIFIED
    r6 = judge([("nope", Path("E:/__no_such_frames__.ndjson"))])
    add("missing_file_unverified", r6["verdict"] == "UNVERIFIED")

    # 7 5 帧基线窗按实测节奏 ≈600ms（不是 100ms）
    s = r["segments"][0]["stats"]
    add("baseline_window_not_100ms", 500 <= s["baseline_5_frames_ms"] <= 700)

    # 8 铁律
    add("motion_never_claimed", r2["can_claim_motion_stable"] is False)
    add("ship_verdict_unchanged", r2["ship_verdict_unchanged"] == "NOT_SHIPPABLE")

    n = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n, len(checks)))
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--segment", action="append", default=[],
                    help="NAME=PATH.ndjson（可重复）")
    ap.add_argument("--out", help="写证据 JSON")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()

    segs = []
    for raw in a.segment:
        if "=" not in raw:
            print("--segment 需要 NAME=PATH", file=sys.stderr)
            return 2
        name, path = raw.split("=", 1)
        segs.append((name, Path(path)))
    if not segs:
        print("至少给一个 --segment；或 --selftest", file=sys.stderr)
        return 2

    r = judge(segs)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json:
        print(text)
    else:
        print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d tick_claim=%s" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"],
               r["conclusions"]["tick_level_claim_allowed"]))
        for s in r["segments"]:
            st = s["stats"] or {}
            print("  %s capture=%sHz p95=%sms loop=%sHz %s" %
                  (s["name"], st.get("capture_hz"), st.get("capture_p95_ms"),
                   st.get("loop_hz_mean"), s["verdict"]))
        for c in r["checks"]:
            if c["status"] in ("FAIL", "UNVERIFIED"):
                print("    %s %s %s" % (c["status"], c["name"], c["detail"][:100]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
