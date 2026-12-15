#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""直立非 limp 行走录帧判定：从 duck_rec NDJSON 判「真的站着走」而非 held/limp。

为什么需要（本轮真实发现，不是重复造轮子）：
  - 已有 duck-rec-50hz-20261211.ndjson 真录 751 帧，但 policy 全程 `held`、
    move.limited_by 含 `deadman` ⇒ 那是被 deadman 零 twist 的静止 held 帧，
    不是上力直立行走。之前判据 UNVERIFIED_NO_UPRIGHT_WALK 是对的。
  - 一手 RobotState（duck-ipc-proto/src/lib.rs:2651-2680）明确有
    safety.limp / safety.fallen / safety.gravity / odom.position / gyro，
    但采集器 duck_rec.py 的 keep 列表漏了 odom 与 gyro ⇒ 即使真录了走路帧，
    也没有位移与角速度旁证。本工具把「缺 odom/gyro」判为 UNVERIFIED，
    绝不补零造绿。

一手字段锚（duck-ipc-proto/src/lib.rs，2026-12-12 核）：
  - :2659 policy「walk / stand / held when none did」
  - :2748 SafetyState{fallen, limp, gravity, gain}，upright 约 [0,0,-1]
  - :2729 OdomState{position:[f64;3], yaw}「Trunk position, metres」
  - MoveState{requested, applied, limited_by}（:2737）

判据分级（纯函数 upright_walk_verdict）：
  UPRIGHT_WALK_OK  ：walk 帧达标 + limp/fallen 全 false + upright 达标 +
                     关节有运动 + odom 位移达标 + gyro 存在 + 帧数足够
  NOT_UPRIGHT_WALK ：有明确反证（policy 非 walk / limp 或 fallen 为真 / gravity 不 upright）
  UNVERIFIED       ：关键字段缺失（无 odom 或 gyro）、帧数不足、文件不可读

铁律：
  - policy=held 是明确反证 ⇒ NOT_UPRIGHT_WALK，不是「没证据」。
  - odom/gyro 缺失 ⇒ 位移与角速度无法判 ⇒ UNVERIFIED，不判 OK。
  - 本工具只判「录到的这段是不是直立走」，不证明运动稳定/不会摔。
  - ship_verdict 恒 NOT_SHIPPABLE；can_claim_motion_stable 恒 False。

用法：
  python md_upright_walk_judge.py --selftest
  python md_upright_walk_judge.py --segment NAME=PATH [--segment ...] [--out FILE] [--json]
退出码：0=判定正常输出；2=自检失败/参数错。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

# 判据阈值（项目判据，非一手源码常量）
MIN_FRAMES = 100              # 少于 100 帧不足以判一段行走
MIN_WALK_RATIO = 0.50         # walk 帧占比门槛
MAX_LIMP_RATIO = 0.02         # limp 帧超过 2% 即不算上力行走
MAX_FALLEN_RATIO = 0.02       # fallen 帧超过 2% 即不算直立
UPRIGHT_COS = 0.80            # gravity 与 [0,0,-1] 夹角 cos 下限（约 37°）
MIN_DISPLACEMENT_M = 0.05     # odom 位移跨度下限 5 cm
MIN_JOINT_MOTION_RAD = 0.02   # 关节帧间运动幅度下限


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_frames(path: Path):
    """逐行解析 NDJSON；返回 (frames, n_bad)。不因坏行崩溃。"""
    frames, n_bad = [], 0
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                n_bad += 1
                continue
            if isinstance(d, dict) and "rec_error" not in d:
                frames.append(d)
    return frames, n_bad


def _gravity_upright(g):
    """gravity 与 [0,0,-1] 的 cos；缺/非有限返回 None。"""
    if not isinstance(g, list) or len(g) != 3:
        return None
    v = [_num(x) for x in g]
    if any(x is None for x in v):
        return None
    norm = math.sqrt(sum(x * x for x in v))
    if norm < 1e-9:
        return None
    return (-v[2]) / norm  # dot(g, [0,0,-1]) / |g|


def _odom_span(frames):
    """返回 odom 位移跨度（m）；无 odom 返回 None。"""
    pts = []
    for s in frames:
        od = s.get("odom")
        if not isinstance(od, dict):
            continue
        pos = od.get("position")
        if not isinstance(pos, list) or len(pos) != 3:
            continue
        p = [_num(x) for x in pos]
        if all(x is not None for x in p):
            pts.append(p)
    if len(pts) < 2:
        return None
    return max(math.dist(a, b) for a in pts for b in pts)


def _gyro_present(frames):
    """gyro 字段存在且为 3 元数值的帧数。"""
    n = 0
    for s in frames:
        imu = s.get("imu")
        g = None
        if isinstance(imu, dict):
            g = imu.get("gyro", s.get("gyro"))
        elif "gyro" in s:
            g = s.get("gyro")
        if isinstance(g, list) and len(g) == 3 and all(_num(x) is not None for x in g):
            n += 1
    return n


def _joint_motion(frames):
    """关节相邻帧最大绝对变化（rad）；不足两帧返回 None。"""
    mx = 0.0
    prev = None
    for s in frames:
        j = s.get("joints")
        if not isinstance(j, list) or not j:
            continue
        vals = [_num(x) for x in j]
        if any(x is None for x in vals):
            continue
        if prev is not None and len(prev) == len(vals):
            mx = max(mx, max(abs(a - b) for a, b in zip(prev, vals)))
        prev = vals
    return mx if prev is not None else None


def judge_segment(name: str, path: str) -> dict:
    p = Path(path)
    out = {"name": name, "path": str(p.resolve()), "readable": p.is_file()}
    if not p.is_file():
        out.update({"verdict": "UNVERIFIED", "reason": "file_missing"})
        return out
    out["sha256"] = _sha(p)
    try:
        frames, n_bad = load_frames(p)
    except OSError as e:
        out.update({"verdict": "UNVERIFIED", "reason": "read_error:%s" % type(e).__name__})
        return out
    out["n_frames"] = len(frames)
    out["n_bad_lines"] = n_bad
    if len(frames) < MIN_FRAMES:
        out.update({"verdict": "UNVERIFIED", "reason": "too_few_frames",
                    "need": MIN_FRAMES})
        return out

    n_walk = sum(1 for s in frames if s.get("policy") == "walk")
    n_limp = 0
    n_fallen = 0
    n_upright = 0
    n_safety = 0
    for s in frames:
        sf = s.get("safety")
        if not isinstance(sf, dict):
            continue
        n_safety += 1
        if sf.get("limp") is True:
            n_limp += 1
        if sf.get("fallen") is True:
            n_fallen += 1
        cos = _gravity_upright(sf.get("gravity"))
        if cos is not None and cos >= UPRIGHT_COS:
            n_upright += 1

    walk_ratio = n_walk / len(frames)
    limp_ratio = n_limp / len(frames)
    fallen_ratio = n_fallen / len(frames)
    upright_ratio = n_upright / len(frames)
    gyro_n = _gyro_present(frames)
    odom_span = _odom_span(frames)
    joint_motion = _joint_motion(frames)
    out.update({
        "walk_frames": n_walk, "walk_ratio": round(walk_ratio, 4),
        "limp_frames": n_limp, "limp_ratio": round(limp_ratio, 4),
        "fallen_frames": n_fallen, "fallen_ratio": round(fallen_ratio, 4),
        "upright_frames": n_upright, "upright_ratio": round(upright_ratio, 4),
        "safety_frames": n_safety, "gyro_frames": gyro_n,
        "odom_span_m": odom_span, "joint_motion_rad": joint_motion,
    })

    # 明确反证优先（policy 非 walk 是硬反证，不是「没证据」）
    reasons = []
    if walk_ratio < MIN_WALK_RATIO:
        reasons.append("policy_not_walk")
    if limp_ratio > MAX_LIMP_RATIO:
        reasons.append("limp_detected")
    if fallen_ratio > MAX_FALLEN_RATIO:
        reasons.append("fallen_detected")
    if n_safety == 0 or upright_ratio < UPRIGHT_COS:
        reasons.append("not_upright")
    if reasons:
        out.update({"verdict": "NOT_UPRIGHT_WALK", "reasons": reasons})
        return out

    # 反证都过了但缺关键字段 ⇒ UNVERIFIED，绝不补零造绿
    missing = []
    if odom_span is None:
        missing.append("odom_absent")
    if gyro_n == 0:
        missing.append("gyro_absent")
    if joint_motion is None:
        missing.append("joints_absent")
    if missing:
        out.update({"verdict": "UNVERIFIED", "missing_fields": missing})
        return out

    if odom_span < MIN_DISPLACEMENT_M:
        out.update({"verdict": "NOT_UPRIGHT_WALK", "reasons": ["no_displacement"]})
        return out
    if joint_motion < MIN_JOINT_MOTION_RAD:
        out.update({"verdict": "NOT_UPRIGHT_WALK", "reasons": ["joints_not_moving"]})
        return out

    out.update({"verdict": "UPRIGHT_WALK_OK", "reasons": []})
    return out


def upright_walk_verdict(segments: list) -> dict:
    """聚合：全段 OK 才 OK；任一段明确反证即 NOT；否则 UNVERIFIED。"""
    if not segments:
        return {"verdict": "UNVERIFIED", "reason": "no_segments"}
    verdicts = [s.get("verdict") for s in segments]
    if all(v == "UPRIGHT_WALK_OK" for v in verdicts):
        verdict = "UPRIGHT_WALK_OK"
    elif any(v == "NOT_UPRIGHT_WALK" for v in verdicts):
        verdict = "NOT_UPRIGHT_WALK"
    else:
        verdict = "UNVERIFIED"
    return {
        "verdict": verdict,
        "segments": segments,
        "n_ok": verdicts.count("UPRIGHT_WALK_OK"),
        "n_not": verdicts.count("NOT_UPRIGHT_WALK"),
        "n_unverified": verdicts.count("UNVERIFIED"),
        "can_claim_motion_stable": False,
        "ship_verdict": "NOT_SHIPPABLE",
    }


def _synth_frames(*, policy="walk", limp=False, fallen=False, gravity=None,
                  with_odom=True, with_gyro=True, move=True, n=200):
    """合成 NDJSON 行；每个负对照只改一个变量。"""
    g = gravity if gravity is not None else [0.0, 0.0, -1.0]
    rows = []
    for i in range(n):
        d = {
            "t": i * 0.02,
            "policy": policy,
            "move": {"requested": [0.2, 0, 0] if move else [0, 0, 0],
                     "applied": [0.2, 0, 0] if move else [0, 0, 0]},
            "safety": {"fallen": fallen, "limp": limp, "gravity": g},
            "joints": [0.1 * (i % 20), -0.1 * (i % 20)] + [0.0] * 13,
            "loop": {"hz": 50.0},
        }
        if with_odom:
            d["odom"] = {"position": [0.01 * i, 0, 0], "yaw": 0.0}
        if with_gyro:
            d["imu"] = {"gyro": [0.01, 0, 0]}
        rows.append(json.dumps(d, separators=(",", ":")))
    return rows


def selftest() -> int:
    checks = []

    def ck(name, ok):
        checks.append((name, bool(ok)))

    import tempfile
    td = Path(tempfile.mkdtemp(prefix="md-upright-walk-judge-"))
    try:
        def seg(rows, tag):
            p = td / (tag + ".ndjson")
            p.write_text("\n".join(rows) + "\n", encoding="utf-8")
            return judge_segment(tag, str(p))

        good = seg(_synth_frames(), "good")
        ck("good_upright_walk_ok", good["verdict"] == "UPRIGHT_WALK_OK")
        held = seg(_synth_frames(policy="held", move=False), "held")
        ck("neg_held_not_upright", held["verdict"] == "NOT_UPRIGHT_WALK"
           and "policy_not_walk" in held["reasons"])
        limp = seg(_synth_frames(limp=True), "limp")
        ck("neg_limp_not_upright", limp["verdict"] == "NOT_UPRIGHT_WALK"
           and "limp_detected" in limp["reasons"])
        fallen = seg(_synth_frames(fallen=True), "fallen")
        ck("neg_fallen_not_upright", fallen["verdict"] == "NOT_UPRIGHT_WALK"
           and "fallen_detected" in fallen["reasons"])
        inv = seg(_synth_frames(gravity=[0, 0, 1]), "inverted")
        ck("neg_inverted_gravity", inv["verdict"] == "NOT_UPRIGHT_WALK"
           and "not_upright" in inv["reasons"])
        no_odom = seg(_synth_frames(with_odom=False), "no_odom")
        ck("neg_no_odom_unverified", no_odom["verdict"] == "UNVERIFIED"
           and "odom_absent" in no_odom["missing_fields"])
        no_gyro = seg(_synth_frames(with_gyro=False), "no_gyro")
        ck("neg_no_gyro_unverified", no_gyro["verdict"] == "UNVERIFIED"
           and "gyro_absent" in no_gyro["missing_fields"])
        frozen = seg(_synth_frames(), "frozen")  # joints 动但改为静止单帧
        p = td / "frozen.ndjson"
        rows = []
        for i in range(200):
            d = {"t": i * 0.02, "policy": "walk",
                 "move": {"applied": [0.2, 0, 0]},
                 "safety": {"fallen": False, "limp": False, "gravity": [0, 0, -1]},
                 "joints": [0.0] * 15,
                 "odom": {"position": [0.01 * i, 0, 0], "yaw": 0},
                 "imu": {"gyro": [0, 0, 0]}}
            rows.append(json.dumps(d, separators=(",", ":")))
        p.write_text("\n".join(rows) + "\n", encoding="utf-8")
        ck("neg_joints_frozen", judge_segment("frozen", str(p))["verdict"]
           == "NOT_UPRIGHT_WALK")
        ck("neg_missing_file", judge_segment("none", str(td / "nope.ndjson"))["verdict"]
           == "UNVERIFIED")
        too_few = seg(_synth_frames(n=10), "few")
        ck("neg_too_few_frames", too_few["verdict"] == "UNVERIFIED")

        agg_ok = upright_walk_verdict([good])
        agg_mix = upright_walk_verdict([good, held])
        agg_unv = upright_walk_verdict([good, no_odom])
        ck("agg_all_ok", agg_ok["verdict"] == "UPRIGHT_WALK_OK")
        ck("agg_any_not", agg_mix["verdict"] == "NOT_UPRIGHT_WALK")
        ck("agg_unverified", agg_unv["verdict"] == "UNVERIFIED")
        ck("agg_never_stable", agg_ok["can_claim_motion_stable"] is False)
        ck("agg_ship_not_shippable", agg_ok["ship_verdict"] == "NOT_SHIPPABLE")

        # 真实 751 帧：policy=held + deadman，必须判 NOT_UPRIGHT_WALK（诚实）
        real = Path(__file__).resolve().parents[2] / "evidence" / "duck-rec-50hz-20261211.ndjson"
        if real.is_file():
            r = judge_segment("real751", str(real))
            ck("real751_not_upright", r["verdict"] == "NOT_UPRIGHT_WALK"
               and "policy_not_walk" in r.get("reasons", []))
    finally:
        import shutil
        shutil.rmtree(td, ignore_errors=True)

    n = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d %s" % (n, len(checks), "ALL_PASS" if n == len(checks) else "FAIL"))
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--segment", action="append", default=[], metavar="NAME=PATH")
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()

    segs = []
    for item in a.segment:
        if "=" not in item:
            print("BAD_SEGMENT %s (want NAME=PATH)" % item, file=sys.stderr)
            return 2
        name, path = item.split("=", 1)
        segs.append(judge_segment(name, path))
    if not segs:
        print("NO_SEGMENT", file=sys.stderr)
        return 2

    result = upright_walk_verdict(segs)
    result["provenance"] = "UPRIGHT_WALK_JUDGE_NDJSON_REPLAY"
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print("[evidence] %s" % out)
    if a.json:
        print(text)
    else:
        print("VERDICT %s OK %d NOT %d UNVERIFIED %d stable_claim=%s ship=%s" %
              (result["verdict"], result["n_ok"], result["n_not"],
               result["n_unverified"], result["can_claim_motion_stable"],
               result["ship_verdict"]))
        for s in segs:
            print("  - %s: %s %s" % (s["name"], s["verdict"],
                                     s.get("reasons") or s.get("missing_fields") or ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
