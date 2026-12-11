#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""IMU 姿态-陀螺物理一致性判定（离线，零板写）。

一手来源（2026-12-11 深挖补充）：
  - fanhao375/microduck-replica `tools/radxa/onboard-analysis/judge_block.py` 原文：
      * 发布路 `safety.gravity` + **本帧** `imu.gyro`（两路都过三点中值，延迟对齐）；
      - 影子路 `imu.fusion.fused` 没过中值，要配**下一帧**陀螺（录像陀螺过中值晚一帧）；
      - 只数直立走路帧 `policy==walk && !safety.limp && !safety.fallen`，且 0.015<dt<0.030 s；
      - θ>5° 台阶按 ±2 帧融合判定分硬/软/豁免（硬=realign_long/realign_gap/fallback/follow）。
  - `tools/radxa/onboard-analysis/duck_rec.py`：50Hz 订阅保留 t/policy/move/joints/targets/
    velocities/imu/safety/loop，并另加 wall；**没有 imu.gravity**，重力在 safety.gravity。
  - kissqy HD1910-20261015 §2.2/§5.5：dg/dt = -ω×g；判据自身也会被滤波器延迟骗
    （陀螺三点中值晚一帧，拿它外推没延迟的姿态，快转时假红）。

本工具做两件事：
  1) 50Hz 原始帧（含 gravity + gyro）：按上游对齐口径重算 ω×g 一致性，
     统计 >5° 的物理不可能帧比例，判 IMU_POSE_UNPHYSICAL / OK；
  2) monitor 快照 / 缺字段 / 低分辨率 / 无直立走路帧：判 UNVERIFIED_*，
     绝不假绿——「证据没有字段」≠「IMU 正常」也≠「IMU 故障」。

铁律：Absent fields not evidence；证据分辨率不足不得下 tick 级结论；判据与数据延迟对齐；
负对照改坏必红且错对齐必红；verdict 恒稳定；ship_verdict 不变。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[2] / ".workbuddy" / "evidence"

TILT_TOL_DEG = 5.0           # 一手 §2.2 / judge_block.py STEP_DEG
# 分辨率口径对齐上游 judge_block.py：只逐帧按 0.015<dt<0.030 取舍，
# 从未要求 p95≤20ms。50Hz 名义周期本身就是 20ms，jiffy 抖动使 p95 必然略超
# （真机实测 p95=20.66ms），自加 p95≤20ms 门限会把合格真帧误判为分辨率不足。
# p95 仅保留作诊断输出，不再作为通过门槛。
CAPTURE_IN_RANGE_RATIO = 0.95  # 相邻帧对 dt 落在 15~30ms 的最小比例才算真 50Hz 落盘
DT_MIN_S, DT_MAX_S = 0.015, 0.030  # judge_block.py 只认 50Hz ±区间


def _load_frames(path):
    out = []
    with Path(path).open(encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict):
                out.append(d)
    return out


def _unwrap(d):
    """兼容 RPC 外层与 duck_rec 平铺帧。注意 params.frames 在本项目里是摄像头子帧字典，
       不是状态本体；只有它自带 imu/safety/joints 时才是状态本体。"""
    p = d.get("params")
    if isinstance(p, dict):
        inner = p.get("frames")
        if isinstance(inner, dict) and any(k in inner for k in ("imu", "safety", "joints")):
            return inner
        if any(k in p for k in ("imu", "safety", "joints")):
            return p
    return d


def _vec3(v):
    if not isinstance(v, (list, tuple)) or len(v) < 3:
        return None
    if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v[:3]):
        return None
    return [float(v[0]), float(v[1]), float(v[2])]


def _norm(v):
    return math.sqrt(sum(x * x for x in v)) or 1.0


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0]]


def _angle_deg(a, b):
    c = sum(x * y for x, y in zip(a, b)) / (_norm(a) * _norm(b))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def _gravity(f):
    """上游权威路径 safety.gravity；兼容 imu.gravity；再兼容 imu.quat 直接反推。"""
    s = f.get("safety") or {}
    if isinstance(s, dict) and "gravity" in s:
        g = _vec3(s.get("gravity"))
        return (g, "safety.gravity") if g is not None else (None, "invalid:safety.gravity")
    imu = f.get("imu") or {}
    if not isinstance(imu, dict):
        return None, None
    if "gravity" in imu:
        g2 = _vec3(imu.get("gravity"))
        return (g2, "imu.gravity") if g2 is not None else (None, "invalid:imu.gravity")
    q = imu.get("quat")
    qv = _vec3(q) if isinstance(q, (list, tuple)) and len(q) >= 4 else None
    if isinstance(q, (list, tuple)) and len(q) >= 4 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in q[:4]):
        w, x, y, z = map(float, q[:4])
        # judge_block.py::grav(q)
        return [-2 * (x * z - w * y), -2 * (y * z + w * x), -(1 - 2 * (x * x + y * y))], "imu.quat->g"
    return None, None


def _ts(f):
    for k in ("wall", "t", "t_ns"):
        v = f.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v) / 1e9 if k == "t_ns" else float(v)
    return None


def _gyro(f):
    imu = f.get("imu") or {}
    return _vec3(imu.get("gyro")) if isinstance(imu, dict) else None


def _upright_walk(f):
    s = f.get("safety") or {}
    return (f.get("policy") == "walk" and isinstance(s, dict)
            and not s.get("limp") and not s.get("fallen"))


def judge(frames, path="published") -> dict:
    """path=published: gravity 与 gyro 同路过中值 -> 本帧 gyro；
       path=shadow: 影子 fused 未过中值而 gyro 晚一帧 -> 下一帧 gyro。"""
    frames = [_unwrap(f) if isinstance(f, dict) else {} for f in frames]
    n = len(frames)
    gs = [_gravity(f) for f in frames]
    g = [x[0] for x in gs]
    w = [_gyro(f) for f in frames]
    t = [_ts(f) for f in frames]
    gpaths = sorted({x[1] for x in gs if x[1]})
    have = sum(1 for a, b, c in zip(g, w, t) if a is not None and b is not None and c is not None)
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    # AUDIT：字段齐全（缺字段=证据不足=UNVERIFIED，绝不假绿也不假红）
    add("fields_present", "PASS" if (have == n and n > 0) else "UNVERIFIED",
        "gravity+gyro+timestamp 齐全 %d/%d 帧，重力源=%s%s" %
        (have, n, ",".join(gpaths) or "none",
         "" if (have == n and n > 0) else "（Absent fields not evidence）"))

    if have != n:
        add("capture_resolution", "UNVERIFIED", "无完整三元组，无法校验帧间隔分辨率")
        add("unphysical_rate", "UNVERIFIED",
            "缺 gravity/gyro/t（monitor 快照无 safety.gravity 或无 imu.gyro），不判正常也不判故障")
        return _pack(checks, "UNVERIFIED_FIELD_MISSING", n, have, None, None, path, gpaths)

    # 分辨率：相邻帧对 dt 落在 15~30ms 的比例（对齐上游逐帧口径，p95 仅诊断）
    dts = [(b - a) for a, b in zip(t, t[1:]) if b > a]
    dts.sort()
    p95ms = dts[max(0, int(len(dts) * 0.95) - 1)] * 1000.0 if dts else None
    in_range = sum(1 for d in dts if DT_MIN_S - 1e-9 <= d <= DT_MAX_S + 1e-9)
    ratio = (in_range / len(dts)) if dts else 0.0
    res_ok = len(dts) > 0 and ratio >= CAPTURE_IN_RANGE_RATIO - 1e-9
    add("capture_resolution", "PASS" if res_ok else "UNVERIFIED",
        "帧间隔 p95=%s ms，15~30ms 有效对 %d/%d=%.1f%%（需≥%.0f%%；对齐 judge_block.py 逐帧口径，p95 仅诊断）" %
        (round(p95ms, 2) if p95ms is not None else "n/a", in_range, len(dts),
         ratio * 100, CAPTURE_IN_RANGE_RATIO * 100))

    if not res_ok:
        add("unphysical_rate", "UNVERIFIED",
            "落盘分辨率不足，ω×g 前向差分不可信；不做 tick 级结论")
        return _pack(checks, "UNVERIFIED_RESOLUTION", n, have, p95ms, None, path, gpaths)

    # 上游只数直立走路帧；静站/倒地/held 帧不作为"姿态撒谎"证据
    pairs = []
    for i in range(1, n):
        if not (_upright_walk(frames[i - 1]) and _upright_walk(frames[i])):
            continue
        dt = t[i] - t[i - 1]
        if not (DT_MIN_S - 1e-9 <= dt <= DT_MAX_S + 1e-9):
            continue
        wi = i if path == "published" else i + 1
        if wi >= n:
            continue
        pairs.append((i, dt, wi))

    if not pairs:
        add("unphysical_rate", "UNVERIFIED",
            "无连续直立走路帧（policy=walk && !limp && !fallen），上游判据口径不适用")
        return _pack(checks, "UNVERIFIED_NO_UPRIGHT_WALK", n, have, p95ms, None, path, gpaths)

    # ω×g 一致性：g_pred = g_prev + dt*(-ω×g_prev)，ω 按对齐口径取本帧/下一帧
    bad, angles = 0, []
    for i, dt, wi in pairs:
        gp = g[i - 1]
        twist = _cross(w[wi], gp)          # ω × g
        pred = [gp[k] - dt * twist[k] for k in range(3)]  # dg/dt = -ω×g
        ang = _angle_deg(pred, g[i])
        angles.append(ang)
        if ang > TILT_TOL_DEG:
            bad += 1
    rate = bad / len(angles)
    angles.sort()
    p50 = angles[len(angles) // 2] if angles else None
    add("unphysical_rate",
        "PASS" if rate <= 0.01 else "FAIL",
        "ω×g 不一致>%.0f° 比例 %.1f%% (%d/%d 直立走路帧对)，夹角中位 %.2f°，gyro 对齐=%s" %
        (TILT_TOL_DEG, rate * 100, bad, len(angles), p50 or 0.0, path))
    verdict = "IMU_POSE_UNPHYSICAL" if rate > 0.01 else "IMU_POSE_CONSISTENT"
    return _pack(checks, verdict, n, have, p95ms,
                 {"bad": bad, "pairs": len(angles), "rate": rate, "p50_deg": p50},
                 path, gpaths)


def _pack(checks, verdict, n, have, p95, stats, path, gpaths):
    failed = [c["name"] for c in checks if c["status"] == "FAIL"]
    return {
        "verdict": verdict, "n_pass": sum(1 for c in checks if c["status"] == "PASS"),
        "n_fail": len(failed), "n_unverified": sum(1 for c in checks if c["status"] == "UNVERIFIED"),
        "frames": n, "frames_with_fields": have, "capture_p95_ms": p95,
        "alignment": path, "gravity_paths": gpaths,
        "stats": stats, "checks": checks,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "字段缺失/分辨率不足/无直立走路帧只能 UNVERIFIED；publish 与本帧 gyro、shadow 与下一帧 gyro 对齐；"
                "上游 gyro 模式成功是其板证据，不是我方结论",
    }


def _synth(n=20, dt_ms=20.0, corrupt=False, with_fields=True, rpc=False, walking=True):
    fr = []
    for i in range(n):
        g = [0.0, 0.0, -1.0]
        w = [0.0, 0.05, 0.0]
        if with_fields:
            if corrupt and i > 0 and i % 2 == 0:
                g = [0.8, 0.0, -0.6]   # 人为制造 >5° 姿态跳变，陀螺却不变
        frame = {
            "t": i * dt_ms / 1000.0,
            "policy": "walk" if walking else "held",
            "safety": {"gravity": g, "limp": False, "fallen": False},
            "imu": {"gyro": w, "quat": [1.0, 0.0, 0.0, 0.0]},
        }
        if not with_fields:
            frame["safety"] = {"limp": False, "fallen": False}
            frame["imu"] = {}
        fr.append({"params": {"frames": frame}} if rpc else frame)
    return fr


def _synth_gyro_delay():
    """真快转 + 陀螺晚一帧（三点中值）：published 会假红，shadow 才对。"""
    ws = [0.0, 8.0, 8.0, 0.0]   # 真实角速度
    gyro = [0.0] + ws[:-1]      # 录像里 gyro[i] 实际是 ws[i-1]
    gs = [[0.0, 0.0, -1.0]]
    for k in range(1, 4):
        gp = gs[-1]
        a = 0.02 * 8.0
        gs.append([gp[0] * math.cos(a) - gp[2] * math.sin(a), gp[1],
                   gp[0] * math.sin(a) + gp[2] * math.cos(a)])
    return [{"t": i * 0.02, "policy": "walk",
             "safety": {"gravity": gs[i], "limp": False, "fallen": False},
             "imu": {"gyro": [0.0, gyro[i], 0.0]}} for i in range(4)]


def selftest():
    results = []

    def run(ok, name):
        results.append((name, ok))

    r0 = judge(_synth())
    run(r0["verdict"] == "IMU_POSE_CONSISTENT" and r0["n_pass"] == 3 and
        r0["gravity_paths"] == ["safety.gravity"], "base_safety_gravity_consistent")
    r1 = judge(_synth(corrupt=True))
    run(r1["verdict"] == "IMU_POSE_UNPHYSICAL" and
        any(c["name"] == "unphysical_rate" and c["status"] == "FAIL" for c in r1["checks"]),
        "neg_corrupt_pose_red")
    r2 = judge(_synth(with_fields=False))
    run(r2["verdict"] == "UNVERIFIED_FIELD_MISSING" and r2["n_unverified"] >= 2,
        "neg_field_missing_unverified")
    r3 = judge(_synth(dt_ms=120.0))
    run(r3["verdict"] == "UNVERIFIED_RESOLUTION", "neg_low_resolution_unverified")
    # 真机 50Hz jitter：dt 在 15~30ms 内抖动、p95 略超 20ms（真机实测 20.66ms）必须仍可 tick 级判，
    # 防后人把自加的 p95≤20ms 门限加回来（对齐 judge_block.py 逐帧口径）。
    fr_jit = _synth(n=25)
    for k in range(len(fr_jit)):
        fr_jit[k]["t"] = k * 0.020 + (0.0007 if k % 2 == 0 else -0.0007)  # 19.3~20.7ms 抖动
    rj = judge(fr_jit)
    run(rj["verdict"] == "IMU_POSE_CONSISTENT" and
        any(c["name"] == "capture_resolution" and c["status"] == "PASS" for c in rj["checks"]) and
        (rj.get("capture_p95_ms") or 0) > 20.0, "jitter_p95_over20_still_tick_grade")
    # 一半帧落在 15~30ms 外（比例<95%）必须仍判分辨率不足
    fr_half = _synth(n=20)
    for k in range(len(fr_half)):
        fr_half[k]["t"] = k * (0.020 if k % 2 == 0 else 0.050)
    rh = judge(fr_half)
    run(rh["verdict"] == "UNVERIFIED_RESOLUTION", "neg_half_out_of_range_unverified")
    r4 = judge(_synth(n=15, dt_ms=20.0))
    run(all(c["status"] != "FAIL" for c in r4["checks"]), "no_false_red_on_clean")
    fb = _synth(); fb[3]["safety"]["gravity"] = [True, 0, -1]
    run(judge(fb)["verdict"].startswith("UNVERIFIED"), "neg_bool_field_unverified")
    r5 = judge(_synth(rpc=True))
    run(r5["verdict"] == "IMU_POSE_CONSISTENT", "rpc_wrapper_unwrapped")
    r6 = judge(_synth(walking=False))
    run(r6["verdict"] == "UNVERIFIED_NO_UPRIGHT_WALK", "neg_held_no_upright_unverified")
    fr = _synth_gyro_delay()
    rp = judge(fr, path="published")
    rs = judge(fr, path="shadow")
    run(rp["verdict"] == "IMU_POSE_UNPHYSICAL", "neg_gyro_delay_published_false_red")
    run(rs["verdict"] == "IMU_POSE_CONSISTENT", "neg_gyro_delay_shadow_ok")

    n_ok = sum(1 for _, ok in results)
    print("SELFTEST %d/%d %s" % (n_ok, len(results), "ALL_PASS" if n_ok == len(results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--frames", help="50Hz NDJSON（duck_rec 平铺帧或 monitor RPC 外层）")
    ap.add_argument("--path", choices=("published", "shadow"), default="published",
                    help="published=gravity 与 gyro 同路过中值用本帧；shadow=fused 未过中值用下一帧")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.frames:
        ap.error("need --frames")
    r = judge(_load_frames(args.frames), path=args.path)
    r["source_frame"] = args.frames
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d" %
          (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"]))
    for c in r["checks"]:
        if c["status"] != "PASS":
            print("  %s %s %s" % (c["status"], c["name"], c["detail"][:140]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
