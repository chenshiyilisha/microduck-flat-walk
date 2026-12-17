#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视觉+ToF 双避障融合 · 运行时原型（纯离线吃帧、零 intent、零板写、零物理）。

2026-12-17 用户"双避 是指视觉结合传感器避障 / 把没部署的全都部署上"落地。
与 12-13 的 md_visual_sensor_fusion_judge.py（纯离线真值表）不同，这个原型吃**真实帧数据**：
- ToF 一路：8x8 深度帧（distance_mm/status），算前方近障碍置信度 + stale 门控。
- 视觉一路：media.frame 元数据（有帧/时序新鲜度），作为"视觉可用"信号；bbox 本地 IPC 缺失
  时视觉只做存在性/新鲜度门控，不假装能识别障碍（诚实边界）。
- 融合：两路近障碍 → 高置信避让；单路 → 中置信（保守避让/观察）；感官超时 → STOP。
- 仲裁复用 12-13 判据口径：避障(生存) > 跟随(任务)；stale → 独立停。

一手事实（2026-12-17 实测，证据 dualsense-fusion-live-probe-20261217.json）：
- tof.frame 5s 75 帧、8x8=64 格全 nonzero、最远 1481mm ⇒ 深度流 LIVE_VALID（推翻 12-13 "0帧静默"）。
- media.frame 返回 1280x720 UYVY ⇒ 视觉帧可用。
- duck-detector inactive、autod 无视觉消费 ⇒ 融合链未接(本原型是软件判决层,不改 autod 固件)。

用法:
  --selftest                 负对照自检（构造帧，不连板）
  --frames FILE              tof.frame ndjson 或 {frames:[...]}，吃真实帧跑融合
  --vision-fresh BOOL        视觉帧是否新鲜（探针确认 True）
  --out FILE                 落判定 JSON
"""
import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/dual-sensor-fusion-runtime-20261217.json"

ROWS, COLS = 8, 8
FORWARD_COLS = (3, 4, 5)          # 8x8 的中间三列≈正前方扇区
NEAR_MM = 600.0                   # 近障碍阈值（<0.6m 视为近）
STALE_S = 1.0                     # 感知超时（s）——12-13 判据口径
TRUSTED_STATUS = {0, 1}           # tofd 有效测距 status（一手：TRUSTED 集合）


def tof_near_confidence(frame):
    """从一帧 tof.frame 算前方近障碍置信度 [0,1] 与有效格数。"""
    d = frame.get("distance_mm", [])
    st = frame.get("status", [])
    if len(d) != ROWS * COLS:
        return 0.0, 0
    near = 0
    valid = 0
    for r in range(ROWS):
        for c in FORWARD_COLS:
            i = r * COLS + c
            mm = d[i]
            ok_status = (not st) or (i < len(st) and st[i] in TRUSTED_STATUS)
            if ok_status and isinstance(mm, int) and mm > 0:
                valid += 1
                if mm < NEAR_MM:
                    near += 1
    if valid == 0:
        return 0.0, 0
    return near / valid, valid


def fresh_enough(now, last_t, stale_s=STALE_S):
    """感知是否新鲜。last_t=None 视为从未收到 ⇒ stale。"""
    return last_t is not None and (now - last_t) <= stale_s


def fuse(tof_conf, tof_fresh, vision_fresh):
    """双路融合 → (command, confidence, reason)。避障>跟随; 两路都 stale ⇒ STOP。"""
    if not tof_fresh and not vision_fresh:
        return "STOP", 0.0, "all_sensors_stale"
    if tof_fresh:
        if tof_conf >= 0.5:
            conf = 0.9 if vision_fresh else 0.75
            return "AVOID", conf, "tof_near_obstacle_fused" if vision_fresh else "tof_near_obstacle_vision_unavailable"
        if tof_conf > 0.0:
            return "OBSERVE", 0.35 if vision_fresh else 0.2, "tof_partial_near"
        return "CLEAR", 0.1, "tof_clear" + ("_vision_fresh" if vision_fresh else "_vision_stale")
    # tof stale 但视觉新鲜：视觉只做门控，不识别障碍 ⇒ UNVERIFIED（不假绿）
    return "UNVERIFIED", 0.0, "tof_stale_vision_presence_only"


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 构造 8x8 帧：前方全近 / 全远 / 混合
    near = {"distance_mm": [200] * 64, "status": [0] * 64}
    far = {"distance_mm": [2000] * 64, "status": [0] * 64}
    mix = {"distance_mm": [2000] * 64, "status": [0] * 64}
    for r in range(ROWS):
        mix["distance_mm"][r * COLS + 4] = 300  # 中间列放近障碍

    cn, vn = tof_near_confidence(near)
    cf, vf = tof_near_confidence(far)
    cm, vm = tof_near_confidence(mix)
    ck("tof_near_detected", cn >= 0.99 and vn == 24, "前方全近 → 置信度≈1，24 个前方格")
    ck("tof_clear_detected", cf == 0.0 and vf == 24, "前方全远 → 0 置信度")
    ck("tof_mixed_detected", 0.0 < cm < 1.0 and vm == 24, "混合 → 部分置信度")

    cmd, conf, why = fuse(0.8, True, True)
    ck("fused_avoid_high", cmd == "AVOID" and conf == 0.9 and why == "tof_near_obstacle_fused", "两路新鲜+tof近障碍 → 高置信避让")
    cmd, conf, why = fuse(0.8, True, False)
    ck("fused_avoid_mid", cmd == "AVOID" and conf == 0.75 and why == "tof_near_obstacle_vision_unavailable", "视觉不可用 → 中置信避让(不假绿)")
    cmd, conf, why = fuse(0.0, True, True)
    ck("fused_clear", cmd == "CLEAR", "tof 无障碍 → CLEAR")
    cmd, conf, why = fuse(0.4, False, True)
    ck("vision_only_unverified", cmd == "UNVERIFIED", "tof stale 视觉仅存在性 → UNVERIFIED(不假绿)")
    cmd, conf, why = fuse(0.0, False, False)
    ck("all_stale_stop", cmd == "STOP", "两路都 stale → 独立停")

    ck("fresh_none_is_stale", fresh_enough(100.0, None) is False, "从未收到感知 → stale")
    ck("fresh_within_window", fresh_enough(100.5, 100.0) is True, "窗口内 → 新鲜")
    ck("fresh_expired", fresh_enough(102.0, 100.0) is False, "超 1s → stale")

    n = len(checks)
    ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge(args):
    checks, ok, n = selftest()
    live = None
    if args.frames:
        data = json.loads(pathlib.Path(args.frames).read_text(encoding="utf-8"))
        frames = data.get("frames") if isinstance(data, dict) else data
        frames = frames or []
        results = []
        for fr in frames:
            conf, valid = tof_near_confidence(fr)
            results.append({"confidence": round(conf, 3), "valid_cells": valid})
        if results:
            last_conf = results[-1]["confidence"]
            cmd, c, why = fuse(last_conf, True, args.vision_fresh)
            live = {"n_frames": len(frames),
                    "confidence_first": results[0]["confidence"],
                    "confidence_last": last_conf,
                    "mean_confidence": round(sum(r["confidence"] for r in results) / len(results), 3),
                    "vision_fresh": args.vision_fresh,
                    "command": cmd, "fusion_confidence": c, "reason": why}
    out = {
        "schema": "md-dual-sensor-fusion-runtime/1",
        "date": "2026-12-17",
        "kind": "视觉+ToF 双避障融合运行时原型（软件判决层，零物理）",
        "verdict": "FUSION_RUNTIME_SELFTEST_PASS" if ok == n else "FUSION_RUNTIME_SELFTEST_FAIL",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "live_frame_result": live,
        "honest_boundary": [
            "视觉一路只做存在性/新鲜度门控：duck-detector inactive 且 bbox 无本地 IPC，不假装能识别障碍",
            "融合判决不驱动任何 intent/舵机；避障物理执行需现场人+手柄/开关独立拍板",
            "本原型不改 autod 固件；接入 obstacle.rs 需单独拍板重编刷机",
            "torque off/零位未本机校/侧躺态 ⇒ 行走 BLOCKED，融合输出不构成可走路结论",
        ],
        "ship_verdict": "NOT_SHIPPABLE",
    }
    pathlib.Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("SELFTEST %d/%d %s" % (ok, n, "ALL_PASS" if ok == n else "FAIL"))
    if live:
        print("LIVE n=%d mean_conf=%.3f command=%s reason=%s" % (
            live["n_frames"], live["mean_confidence"], live["command"], live["reason"]))
    print("OUT", args.out)
    return 0 if ok == n else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--frames", help="tof.frame ndjson 或 {frames:[...]}")
    ap.add_argument("--vision-fresh", type=lambda x: x.lower() in ("1", "true", "yes"), default=True)
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    args = ap.parse_args()
    if args.selftest:
        checks, ok, n = selftest()
        print("SELFTEST %d/%d %s" % (ok, n, "ALL_PASS" if ok == n else "FAIL"))
        for c in checks:
            print(("[PASS] " if c["ok"] else "[FAIL] ") + c["name"] + ": " + c["desc"])
        return 0 if ok == n else 1
    return judge(args)


if __name__ == "__main__":
    sys.exit(main())
