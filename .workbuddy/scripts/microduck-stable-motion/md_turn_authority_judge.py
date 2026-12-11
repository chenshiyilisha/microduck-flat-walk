#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""转向权威离线判据：指令转速 vs odom 实测转速、关节目标 vs 实际幅度（零写板）。

一手来源（2026-12-11 查证，原文见 docs/HD1910-20261015-IMU乱跳根因与陀螺融合上机.md §6.1）：
  - 原地右转指令 58°/s，实测 15°/s；左转 84 -> 19°/s；
    边走边转 61~79 -> -4~11°/s（含一次转反）；后退带转 -79 -> -43°/s（样本小）。
  - 关节角标准差之比（摇杆非零直立帧）：髋偏航 57~95%、髋横滚 31~56%、
    膝 48~55%、髋俯仰 45~67%；腿只摆一半、脚抬不起来，推断与 IMU 融合无关，
    上游标"还没解决"。
  - duck_rec.py 落盘字段含 move/targets/odom/t，本工具只离线复算，不发意图。

判据：
  1) 字段缺/分辨率不足/无转向直立帧 => UNVERIFIED_*（Absent fields not evidence）；
  2) |实测 yaw rate| 中位 / |指令 yaw rate| 中位 < 0.5 => TURN_AUTHORITY_WEAK；
  3) 目标/实际关节标准差比 < 0.5 的关节过半 => JOINT_UNDER_TRACKING；
  4) 实测与指令反号且幅度不为零 => TURN_DIRECTION_ANOMALY（FAIL）。
负对照改坏必红；历史帧没有摇杆输入时必须 UNVERIFIED_NO_TURN，不假绿也不假红。
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[2] / ".workbuddy" / "evidence"

TURN_CMD_MIN = 0.05        # 视作"有转向指令"的最小 |requested[2]|
WEAK_RATIO = 0.5           # 上游 §6.1：实际只有指令的一半左右
CAPTURE_P95_LIMIT_MS = 20.0
DT_MIN_S, DT_MAX_S = 0.015, 0.030
STD_FLOOR = 1e-4           # 目标几乎不动的关节不纳入幅度比


def _load(path):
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
    p = d.get("params") if isinstance(d, dict) else None
    if isinstance(p, dict):
        inner = p.get("frames")
        if isinstance(inner, dict) and any(k in inner for k in ("joints", "move", "odom")):
            return inner
        if any(k in p for k in ("joints", "move", "odom")):
            return p
    return d if isinstance(d, dict) else {}


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _vec(v, n=None):
    if not isinstance(v, (list, tuple)):
        return None
    if n is not None and len(v) < n:
        return None
    vals = v[:n] if n is not None else v
    if not all(_num(x) for x in vals):
        return None
    return [float(x) for x in vals]


def _ts(f):
    for k in ("wall", "t"):
        if _num(f.get(k)):
            return float(f[k])
    return None


def _upright_walk(f):
    s = f.get("safety") or {}
    return (f.get("policy") == "walk" and isinstance(s, dict)
            and not s.get("limp") and not s.get("fallen"))


def _yaw_diff(a, b):
    d = a - b
    return math.atan2(math.sin(d), math.cos(d))


def _median(xs):
    return statistics.median(xs) if xs else None


def judge(frames):
    frames = [_unwrap(f) for f in frames]
    n = len(frames)
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    cmds, yaws, joints, targets, ts = [], [], [], [], []
    for f in frames:
        mv = f.get("move") or {}
        od = f.get("odom") or {}
        req = _vec((mv.get("requested") if isinstance(mv, dict) else None), 3)
        cmds.append(req[2] if req else None)
        yaws.append(float(od["yaw"]) if isinstance(od, dict) and _num(od.get("yaw")) else None)
        joints.append(_vec(f.get("joints"), 15))
        targets.append(_vec(f.get("targets"), 15))
        ts.append(_ts(f))

    have = sum(1 for a, b, c, d, e in zip(cmds, yaws, joints, targets, ts)
               if a is not None and b is not None and c is not None and d is not None and e is not None)
    add("fields_present", "PASS" if (have == n and n > 0) else "UNVERIFIED",
        "move.requested[2]+odom.yaw+joints[15]+targets[15]+t 齐全 %d/%d%s" %
        (have, n, "" if (have == n and n > 0) else "（Absent fields not evidence）"))
    if have != n:
        add("capture_resolution", "UNVERIFIED", "无完整字段，无法校验帧间隔")
        add("turn_frames", "UNVERIFIED", "字段缺失，无法识别转向帧")
        add("yaw_authority", "UNVERIFIED", "字段缺失，不判转向强弱")
        add("joint_amplitude", "UNVERIFIED", "字段缺失，不判关节幅度")
        add("reverse_turn", "INFO", "字段缺失")
        return _pack(checks, "UNVERIFIED_FIELD_MISSING", n, have, None, None, None, None)

    dts = [(b - a) for a, b in zip(ts, ts[1:]) if b > a]
    dts.sort()
    p95ms = dts[max(0, int(len(dts) * 0.95) - 1)] * 1000.0 if dts else None
    in_range = sum(1 for d in dts if DT_MIN_S - 1e-9 <= d <= DT_MAX_S + 1e-9)
    res_ok = p95ms is not None and p95ms <= CAPTURE_P95_LIMIT_MS + 1e-6 and in_range > 0
    add("capture_resolution", "PASS" if res_ok else "UNVERIFIED",
        "帧间隔 p95=%s ms，15~30ms 有效对 %d/%d" %
        (round(p95ms, 2) if p95ms is not None else "n/a", in_range, len(dts)))
    if not res_ok:
        for key in ("turn_frames", "yaw_authority", "joint_amplitude"):
            add(key, "UNVERIFIED", "落盘分辨率不足，不做 tick 级转向结论")
        add("reverse_turn", "INFO", "落盘分辨率不足")
        return _pack(checks, "UNVERIFIED_RESOLUTION", n, have, p95ms, None, None, None)

    turn_idx = [i for i, f in enumerate(frames)
                if _upright_walk(f) and cmds[i] is not None and abs(cmds[i]) > TURN_CMD_MIN]
    add("turn_frames", "PASS" if len(turn_idx) >= 3 else "UNVERIFIED",
        "直立 walking 且 |yaw_cmd|>%.3f 的帧 %d（需≥3）" % (TURN_CMD_MIN, len(turn_idx)))
    if len(turn_idx) < 3:
        for key in ("yaw_authority", "joint_amplitude"):
            add(key, "UNVERIFIED", "无足够转向帧；历史 held/零摇杆帧不冒充转向证据")
        add("reverse_turn", "INFO", "无足够转向帧")
        return _pack(checks, "UNVERIFIED_NO_TURN", n, have, p95ms, len(turn_idx), None, None)

    pairs = []
    for a, b in zip(turn_idx, turn_idx[1:]):
        dt = ts[b] - ts[a]
        if not (DT_MIN_S - 1e-9 <= dt <= DT_MAX_S + 1e-9):
            continue
        cmd = (cmds[a] + cmds[b]) / 2.0
        measured = _yaw_diff(yaws[b], yaws[a]) / dt
        pairs.append((cmd, measured))
    cmd_med = _median([abs(c) for c, _ in pairs]) if pairs else None
    meas_med = _median([abs(m) for _, m in pairs]) if pairs else None
    yaw_ratio = (meas_med / cmd_med) if (cmd_med and cmd_med > 1e-9 and meas_med is not None) else None
    rev = sum(1 for c, m in pairs if c * m < 0 and abs(m) > 0.2 * abs(c))
    add("yaw_authority", "PASS" if (yaw_ratio is not None and yaw_ratio >= WEAK_RATIO) else "FAIL",
        "yaw 实测/指令中位比 %s（%d 对），<%.2f 判弱" %
        (round(yaw_ratio, 3) if yaw_ratio is not None else "n/a", len(pairs), WEAK_RATIO))

    ratios = []
    for j in range(15):
        tv = [targets[i][j] for i in turn_idx]
        jv = [joints[i][j] for i in turn_idx]
        if statistics.pstdev(tv) < STD_FLOOR:
            continue
        aj = statistics.pstdev(jv)
        ratios.append(aj / statistics.pstdev(tv))
    under = sum(1 for r in ratios if r < WEAK_RATIO)
    add("joint_amplitude", "PASS" if ratios and under <= len(ratios) // 2 else "FAIL",
        "关节实际/目标 std 比中位 %s，<%.2f 的关节 %d/%d" %
        (round(_median(ratios), 3) if ratios else "n/a", WEAK_RATIO, under, len(ratios)))
    reverse_bad = rev > 0 and len(pairs) >= 3
    add("reverse_turn", "FAIL" if reverse_bad else "INFO",
        "反号帧对 %d/%d（指令与实测反向即异常）" % (rev, len(pairs)))

    weak = (yaw_ratio is None or yaw_ratio < WEAK_RATIO) or (ratios and under > len(ratios) // 2)
    verdict = ("TURN_DIRECTION_ANOMALY" if reverse_bad else
               "TURN_AUTHORITY_WEAK" if weak else "TURN_AUTHORITY_OK")
    return _pack(checks, verdict, n, have, p95ms, len(turn_idx),
                 {"yaw_ratio": yaw_ratio, "rev": rev, "joint_pairs": len(pairs)},
                 {"joint_ratio_median": _median(ratios), "under": under, "joints": len(ratios)})


def _pack(checks, verdict, n, have, p95, turn_n, yaw, joint):
    failed = [c["name"] for c in checks if c["status"] == "FAIL"]
    return {
        "verdict": verdict, "n_pass": sum(1 for c in checks if c["status"] == "PASS"),
        "n_fail": len(failed), "n_unverified": sum(1 for c in checks if c["status"] == "UNVERIFIED"),
        "frames": n, "frames_with_fields": have, "capture_p95_ms": p95,
        "turn_frames": turn_n, "yaw": yaw, "joint": joint, "checks": checks,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "上游 §6.1 的转向弱在其板上未解决；本工具只离线复算，不证明我方转向已修好",
    }


def _synth(n=40, dt_ms=20.0, weak=False, reverse=False, cmd=1.0, missing=False, bad_type=False):
    fr = []
    for i in range(n):
        speed = (-1 if reverse else 1) * (0.25 if weak else 1.0) * cmd
        y = i * speed * dt_ms / 1000.0
        amp = 0.1
        tv = [amp * math.sin(i / 5.0 + j / 3.0) for j in range(15)]
        jv = [x * (0.4 if weak else 1.0) for x in tv]
        req = [0.0, 0.0, cmd] if not bad_type or i != 3 else [0.0, 0.0, True]
        f = {"t": i * dt_ms / 1000.0, "policy": "walk",
             "safety": {"limp": False, "fallen": False},
             "move": {"requested": req}, "odom": {"yaw": y},
             "joints": jv, "targets": tv}
        if missing:
            f.pop("targets")
        fr.append(f)
    return fr


def selftest():
    res = []

    def run(ok, name):
        res.append((name, ok))

    base = judge(_synth())
    run(base["verdict"] == "TURN_AUTHORITY_OK" and base["n_fail"] == 0, "base_turn_ok")
    run(judge(_synth(weak=True))["verdict"] == "TURN_AUTHORITY_WEAK", "neg_weak_turn_red")
    rr = judge(_synth(reverse=True))
    run(rr["verdict"] == "TURN_DIRECTION_ANOMALY" and (rr["yaw"] or {}).get("rev", 0) > 0,
        "neg_reverse_red")
    run(judge(_synth(missing=True))["verdict"] == "UNVERIFIED_FIELD_MISSING", "neg_missing_unverified")
    run(judge(_synth(dt_ms=120.0))["verdict"] == "UNVERIFIED_RESOLUTION", "neg_low_resolution_unverified")
    run(judge(_synth(cmd=0.0))["verdict"] == "UNVERIFIED_NO_TURN", "neg_no_turn_unverified")
    run(judge(_synth(bad_type=True))["verdict"] == "UNVERIFIED_FIELD_MISSING", "neg_bool_field_unverified")
    run(judge([{"params": {"frames": _synth()[0]}}])["verdict"] == "UNVERIFIED_RESOLUTION",
        "rpc_wrapper_unwrapped")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(res) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--frames", help="NDJSON：duck_rec 50Hz 帧或 monitor RPC 帧")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if not args.frames:
        ap.error("need --frames")
    r = judge(_load(args.frames))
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
