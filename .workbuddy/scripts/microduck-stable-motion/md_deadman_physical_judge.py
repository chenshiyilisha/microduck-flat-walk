#!/usr/bin/env python3
"""Deadman/意图归零 ≠ 物理静止：跨片段安全语义判定器。

为什么需要（本轮真实发现，不是重复造轮子）：
  md_verify_five.diagnose() 已能在**单片段**里算 joint_range 相对 fallen 的提前量，
  但标注 COLLECTED_ONLY_NOT_PASS；md_stability_series_judge 只判片段内稳不稳。
  两者都没有跨片段验证，也没有把「deadman 全程 on + move.applied=0」与
  「odom 真实位移」之间的矛盾显式判出来。

真证据（stand-trial-20261202-*，只读复算）：
  - frames-standpolicy-30s : deadman 269/269, 位移 1.269 m, joint_range 提前 +0.661 s
  - md-monitor-post-enable : deadman 108/108, 位移 3.230 m, joint_range 提前 -6.559 s
  - md-monitor-pre-enable  : deadman  28/28, 位移 0.0002 m, 无 fallen / 无 joint_range
⇒ 结论：deadman 不是静止证据；joint_range 不是可复现的跌倒预警，禁止升级为闸门。

一手依据：
  robotd/src/main.rs 注释「contact odometry, ticked at the loop's own rate on the
  sample the loop already read」+「A coasted tick is skipped too — repeating a stale
  sample into the estimator would tell it the robot froze, which it did not」
  ⇒ odom 来自接触估计且显式跳过 stale 样本，可作为独立于意图的物理旁证。
  duck-ipc-proto/src/lib.rs OdomState「Trunk position, metres / Heading, radians」。
  注意：odom 是估计量，漂移可能存在；本工具只判「意图归零不能证明静止」，
  不把 odom 位移当作精确轨迹或跌倒因果。

铁律：
  - Absent odom / 缺 t / 文件不可读 ⇒ UNVERIFIED，绝不补零造绿。
  - 提前量只在**有 fallen 的片段**里评估；符号不一致即 NOT_REPRODUCIBLE。
  - 本工具永不声称运动稳定：can_claim_motion_stable 恒 False。
  - ship_verdict 恒 NOT_SHIPPABLE。

用法：
  python md_deadman_physical_judge.py --segment NAME=PATH [--segment ...] [--out FILE] [--json]
  python md_deadman_physical_judge.py --selftest
退出码：0=判定正常输出（含发现风险）；2=selftest 失败/参数错。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent
VF_PATH = SCRIPTS / "microduck-stand-walk" / "md_verify_five.py"

# 判据阈值（项目判据，非一手源码常量）
MIN_DISPLACEMENT_M = 0.05     # 超过 5 cm 即不能称为静止
MIN_DEADMAN_RATIO = 0.5       # 片段内 deadman 覆盖率达一半才算「意图归零片段」


def _load_vf():
    """复用 md_verify_five.diagnose，绝不复制它的提前量算法。"""
    spec = importlib.util.spec_from_file_location("_md_verify_five_for_deadman", VF_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except Exception:
        return None


def _odom(st):
    od = st.get("odom")
    if not isinstance(od, dict):
        return None
    pos = od.get("position")
    if not isinstance(pos, list) or len(pos) != 3:
        return None
    vals = [_num(x) for x in pos]
    yaw = _num(od.get("yaw"))
    if any(v is None for v in vals) or yaw is None:
        return None
    return vals + [yaw]


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def analyze_segment(name: str, path: str) -> dict:
    """单片段：复用 diagnose + 独立算 deadman 覆盖率与 odom 位移。"""
    out = {"name": name, "path": os.path.abspath(path)}
    p = Path(path)
    if not p.is_file():
        out.update({"readable": False, "status": "UNVERIFIED", "reason": "file_missing"})
        return out
    out["readable"] = True
    out["sha256"] = _sha(p)
    try:
        vf = _load_vf()
        frames, stats = vf.load_detailed(str(p))
        diag = vf.diagnose(frames)
    except Exception as exc:  # 坏文件不猜，不崩
        out.update({"status": "UNVERIFIED", "reason": "parse_error:%s" % type(exc).__name__})
        return out

    deadman_frames = 0
    od = []
    for s in frames:
        if not isinstance(s, dict):
            continue
        lb = (s.get("move") or {}).get("limited_by") if isinstance(s.get("move"), dict) else None
        if isinstance(lb, list) and "deadman" in lb:
            deadman_frames += 1
        v = _odom(s)
        if v is not None:
            od.append(v)

    ratio = deadman_frames / len(frames) if frames else 0.0
    displacement = (max(math.dist(v[:3], od[0][:3]) for v in od) if od else None)
    yaw_span = (max(v[3] for v in od) - min(v[3] for v in od)) if od else None

    out.update({
        "frames": len(frames), "line_stats": stats,
        "deadman_frames": deadman_frames, "deadman_ratio": round(ratio, 4),
        "odom_frames": len(od),
        "displacement_m": displacement,
        "yaw_span_rad": yaw_span,
        "fallen_frames": diag.get("fallen_frames"),
        "first_fallen": diag.get("first_fallen"),
        "first_joint_range": diag.get("first_joint_range"),
        "first_deadman": diag.get("first_deadman"),
        "joint_range_lead_seconds": diag.get("joint_range_lead_seconds"),
        "diagnosis_evidence": "COLLECTED_ONLY_NOT_PASS",
    })
    out["status"] = "ANALYZED"
    return out


def judge(segments: list) -> dict:
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    readable = [s for s in segments if s.get("status") == "ANALYZED"]
    if not readable:
        add("segments_readable", "UNVERIFIED", "可读片段=0")
        return _finish(checks, segments, [])

    add("segments_readable", "PASS" if len(readable) == len(segments) else "UNVERIFIED",
        "可读=%d/%d" % (len(readable), len(segments)))

    # 1) deadman 覆盖率高的片段，位移必须证明「意图归零≠静止」
    contradictions = []
    for s in readable:
        nm = s["name"]
        if s["deadman_ratio"] < MIN_DEADMAN_RATIO:
            add("deadman_coverage_" + nm, "INFO",
                "deadman_ratio=%.3f < %.2f，非意图归零片段" % (s["deadman_ratio"], MIN_DEADMAN_RATIO))
            continue
        if s["displacement_m"] is None:
            add("deadman_not_still_" + nm, "UNVERIFIED",
                "odom 缺失/非有限（Absent≠静止）")
        elif s["displacement_m"] > MIN_DISPLACEMENT_M:
            add("deadman_not_still_" + nm, "FAIL",
                "%s: deadman_ratio=%.3f 但 odom 位移 %.3f m > %.3f m ⇒ 意图归零不是静止证据" %
                (nm, s["deadman_ratio"], s["displacement_m"], MIN_DISPLACEMENT_M))
            contradictions.append(nm)
        else:
            add("deadman_not_still_" + nm, "PASS",
                "%s: deadman_ratio=%.3f 且位移 %.4f m ≤ %.3f m" %
                (nm, s["deadman_ratio"], s["displacement_m"], MIN_DISPLACEMENT_M))

    # 2) joint_range 提前量跨片段可复现性（只在有 fallen 的片段评估）
    leads = []
    for s in readable:
        if not s.get("fallen_frames"):
            continue
        lead = s.get("joint_range_lead_seconds")
        if s.get("first_joint_range") is None or lead is None:
            add("joint_range_lead_" + s["name"], "UNVERIFIED",
                "有 fallen 但无 joint_range/时间不可比 ⇒ 不判预警")
            continue
        leads.append((s["name"], lead))
        add("joint_range_lead_" + s["name"], "INFO",
            "%s: lead=%+.3f s（COLLECTED_ONLY_NOT_PASS，单片段相关性）" % (s["name"], lead))

    fall_segments = [s for s in readable if s.get("fallen_frames")]
    if not leads and not fall_segments:
        add("joint_range_precursor_reproducible", "INFO",
            "无跌倒片段，提前量 NOT_ASSESSABLE（不是 UNVERIFIED 的数据缺失）")
    elif not leads:
        add("joint_range_precursor_reproducible", "UNVERIFIED",
            "有跌倒片段但提前量不可比，不声称预警")
    elif len(leads) == 1:
        add("joint_range_precursor_reproducible", "UNVERIFIED",
            "仅 1 个可比片段，单样本不构成可复现预警")
    elif all(lead > 0 for _, lead in leads):
        add("joint_range_precursor_reproducible", "PASS",
            "全部跌倒片段 lead>0: %s" % leads)
    else:
        add("joint_range_precursor_reproducible", "FAIL",
            "提前量符号不一致 ⇒ NOT_REPRODUCIBLE，禁止升级为闸门: %s" % leads)

    return _finish(checks, segments, contradictions)


def _finish(checks, segments, contradictions):
    statuses = [c["status"] for c in checks]
    if "UNVERIFIED" in statuses and "FAIL" not in statuses:
        verdict = "UNVERIFIED"
    elif "FAIL" in statuses:
        verdict = "PHYSICAL_SAFETY_CONTRADICTION"
    else:
        verdict = "DEADMAN_SEMANTICS_OK"
    return {
        "verdict": verdict,
        "n_checks": len(checks),
        "n_pass": statuses.count("PASS"),
        "n_fail": statuses.count("FAIL"),
        "n_unverified": statuses.count("UNVERIFIED"),
        "segments": segments,
        "contradiction_segments": contradictions,
        "conclusions": {
            "deadman_implies_still": False if contradictions else (
                None if "UNVERIFIED" in statuses else True),
            "joint_range_as_fall_precursor": (
                "NOT_REPRODUCIBLE" if any(c["name"] == "joint_range_precursor_reproducible" and
                                          c["status"] == "FAIL" for c in checks)
                else "UNVERIFIED"),
        },
        "can_claim_motion_stable": False,
        "ship_verdict_unchanged": "NOT_SHIPPABLE",
        "captured_at": time.strftime("%F %T"),
        "checks": checks,
    }


def mk_frame(t, *, fallen=False, deadman=True, joint_range=False, odom_x=0.0, odom_yaw=0.0):
    return {"state": {
        "t": t,
        "policy": "stand",
        "safety": {"fallen": fallen, "limp": False, "gravity": [0, 0, -1], "gain": 200},
        "move": {"requested": [0, 0, 0], "applied": [0, 0, 0],
                 "limited_by": (["deadman"] if deadman else []) +
                               (["joint_range"] if joint_range else [])},
        "odom": {"position": [odom_x, 0.0, 0.0], "yaw": odom_yaw},
        "joints": [0.0] * 15, "targets": [0.0] * 15,
        "loop": {"hz": 50.0, "missed": 0},
    }}


def write_ndjson(path, frames):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for f in frames:
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")


def selftest() -> int:
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        still = td / "still.ndjson"
        moved = td / "moved.ndjson"
        fall_a = td / "fall_a.ndjson"
        fall_b = td / "fall_b.ndjson"
        no_odom = td / "no_odom.ndjson"

        write_ndjson(still, [mk_frame(1.0 + i * 0.02, odom_x=0.001 * i) for i in range(10)])
        write_ndjson(moved, [mk_frame(1.0 + i * 0.02, odom_x=0.05 * i) for i in range(10)])
        write_ndjson(fall_a, [mk_frame(10.0 + i * 0.02,
                                       fallen=(i >= 6),
                                       joint_range=(i == 4),
                                       odom_x=0.02 * i) for i in range(10)])
        write_ndjson(fall_b, [mk_frame(20.0 + i * 0.02,
                                       fallen=(i >= 4),
                                       joint_range=(i == 7),
                                       odom_x=0.02 * i) for i in range(10)])
        nf = [mk_frame(i * 0.02) for i in range(10)]
        for f in nf:
            f["state"].pop("odom", None)
        write_ndjson(no_odom, nf)

        r = judge([analyze_segment("still", str(still))])
        add("still_deadman_no_contradiction", r["verdict"] == "DEADMAN_SEMANTICS_OK")
        add("never_claim_motion_stable", r["can_claim_motion_stable"] is False)
        add("ship_verdict_unchanged", r["ship_verdict_unchanged"] == "NOT_SHIPPABLE")

        r = judge([analyze_segment("moved", str(moved))])
        add("neg_deadman_with_motion_red", r["verdict"] == "PHYSICAL_SAFETY_CONTRADICTION"
            and r["contradiction_segments"] == ["moved"])

        r = judge([analyze_segment("a", str(fall_a)), analyze_segment("b", str(fall_b))])
        add("neg_precursor_sign_flip_red",
            any(c["name"] == "joint_range_precursor_reproducible" and c["status"] == "FAIL"
                for c in r["checks"]))

        # 两段都 lead>0 ⇒ 可复现（仅数据可复现，不等于因果/闸门）
        fall_c = td / "fall_c.ndjson"
        write_ndjson(fall_c, [mk_frame(30.0 + i * 0.02,
                                       fallen=(i >= 7), joint_range=(i == 3),
                                       odom_x=0.001 * i) for i in range(10)])
        r2 = judge([analyze_segment("a", str(fall_a)), analyze_segment("c", str(fall_c))])
        add("precursor_reproducible_pass",
            any(c["name"] == "joint_range_precursor_reproducible" and c["status"] == "PASS"
                for c in r2["checks"]))

        r3 = judge([analyze_segment("no_odom", str(no_odom))])
        add("absent_odom_unverified",
            any(c["name"] == "deadman_not_still_no_odom" and c["status"] == "UNVERIFIED"
                for c in r3["checks"]) and r3["verdict"] == "UNVERIFIED")

        r4 = judge([analyze_segment("missing", str(td / "nope.ndjson"))])
        add("missing_file_not_crash", r4["verdict"] == "UNVERIFIED")

        # 复用 diagnose 而不是复制：提前量数值必须与 md_verify_five 一致
        seg = analyze_segment("a", str(fall_a))
        add("reuses_verify_five_lead",
            seg["joint_range_lead_seconds"] is not None and
            abs(seg["joint_range_lead_seconds"] - ((10.0 + 6 * 0.02) - (10.0 + 4 * 0.02))) < 1e-6)

    n = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n, len(checks)))
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--segment", action="append", default=[], metavar="NAME=PATH",
                    help="可重复；片段名与 NDJSON 路径")
    ap.add_argument("--out", help="写证据 JSON")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()

    segments = []
    for item in a.segment:
        if "=" not in item:
            ap.error("--segment 需要 NAME=PATH 形式")
        name, path = item.split("=", 1)
        if not name or not path:
            ap.error("--segment 的 NAME/PATH 不能为空")
        segments.append(analyze_segment(name, path))
    if not segments:
        ap.error("至少给一个 --segment NAME=PATH")

    r = judge(segments)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json:
        print(text)
    else:
        print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d can_claim_motion_stable=%s" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"],
               r["can_claim_motion_stable"]))
        for c in r["checks"]:
            if c["status"] in ("FAIL", "UNVERIFIED"):
                print("  %s %s %s" % (c["status"], c["name"], c["detail"][:110]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
