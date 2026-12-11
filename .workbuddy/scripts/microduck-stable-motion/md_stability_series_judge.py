#!/usr/bin/env python3
"""时序稳定性判定器 —— 吃 N 帧 robotctl monitor NDJSON，判「稳不稳」。

与 md_verify_five 的分工（不重复造）：
  - md_verify_five 判「站立瞬间五项过没过」（3 帧最小门槛，F1..F5）。
  - 本工具判「一段时间序列上的稳定」：gz 漂移、关节跟踪误差、odom 位移/yaw 漂移、
    关节速度抖动、控制循环 hz/missed —— 这才是「稳稳」的量化核心。

一手字段语义（duck-ipc-proto/src/lib.rs，control48 对齐板上 build）：
  - SafetyState: fallen / limp / gravity[3]（upright≈[0,0,-1]，逐字 3997-4004）
    / gain: Option<u16>（3999-4010）；gravity 是 fallen 的判定输入。
  - LoopState: hz「Achieved rate over the last window. Zero until first window」、
    missed「Ticks whose work overran the period, cumulative」（4014-4018）。
  - odom: 「Empty means not reported, not same as rest — 客户端不得渲染成零」（3752-3756）。
  - t_ns: CLOCK_MONOTONIC 同钟（3799-3803）；t 是 loop 自身 elapsed。
  - move: applied / limited_by（3982-3987）—— 判「是否真在动」的一手依据。

铁律：
  - ABSENT 字段（odom 空、gz 缺、joints 非 15）→ UNVERIFIED，绝不补零造假绿。
  - HELD_STATIC 态（policy 含 held / move.applied 全零 / odom 无位移）只能判
    「静态稳不稳」，绝不能冒充「运动中稳」——后者标 NOT_ASSESSABLE_HELD。
  - 只有确认在运动（policy 非 held + applied 非零 + odom 有位移）才判运动稳定性。
  - 改坏任一指标必红（负对照 selftest 实测）。

用法：
  python md_stability_series_judge.py frames.ndjson [--out E:/tmp/series.json]
  python md_stability_series_judge.py --selftest
退出码：0=判定正常输出；2=selftest 失败/参数错；3=判为不稳/不可判（供门禁）。
"""
import argparse
import json
import math
import os
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
NEED_JOINTS = 15
GZ_TARGET = -1.0
GZ_TOL = 0.05           # 与 md_verify_five 一致（upright 偏离上限）
TRACK_TOL_RAD = 0.07    # 项目既定判据（非一手源码常量，12-01 站立报告）
DRIFT_POS_M = 0.15      # 静态位置漂移上限（米），判据阈值，非一手源码常量
DRIFT_YAW_RAD = 0.10    # 静态 yaw 漂移上限（弧度）
JITTER_VEL_RAD_S = 3.0  # 关节速度抖动上限（rad/s），判据阈值
MIN_FRAMES = 10         # 时序判定最少帧数（>md_verify_five 的 3 帧）
MIN_HZ = 45.0           # 控制循环下限（一手 50Hz，留 10% 容差）


def _num(v):
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except Exception:
        return None


def _vec(value, n=NEED_JOINTS):
    if not isinstance(value, list) or len(value) != n:
        return None
    out = []
    for x in value:
        f = _num(x)
        if f is None:
            return None
        out.append(f)
    return out


def state(line):
    """一行 NDJSON -> params dict；非 monitor 帧返回 None。"""
    if not isinstance(line, str) or not line.strip().startswith("{"):
        return None
    try:
        d = json.loads(line)
    except Exception:
        return None
    st = d
    for key in ("params", "result", "state"):
        if isinstance(st, dict) and isinstance(st.get(key), dict):
            st = st[key]
            break
    return st if isinstance(st, dict) and "safety" in st else None


def load_frames(path):
    frames, bad = [], 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            st = state(line)
            if st is None:
                bad += 1
            else:
                frames.append(st)
    return frames, bad


def policy_name(st):
    p = st.get("policy")
    if isinstance(p, dict):
        for k in ("name", "mode", "state", "kind"):
            if isinstance(p.get(k), str):
                return p[k]
        return ""
    return p if isinstance(p, str) else ""


def is_moving(frames):
    """一手 move.applied/limited_by + policy + odom 判是否真在运动。
    三条件全满足才算 MOVING；否则 HELD_STATIC。Absent 一律不算运动。"""
    applied_nonzero = 0
    for st in frames:
        mv = st.get("move") or {}
        ap = _vec(mv.get("applied"), 3)
        if ap and any(abs(x) > 1e-6 for x in ap):
            applied_nonzero += 1
    held = sum(1 for st in frames if "held" in policy_name(st).lower())
    od = odom_series(frames)
    moved = False
    if od and len(od) >= 2:
        p0, p1 = od[0], od[-1]
        moved = math.dist(p0[:3], p1[:3]) > 1e-4 or abs(p1[3] - p0[3]) > 1e-4
    moving = applied_nonzero > 0 and held == 0 and moved
    return moving, {"applied_nonzero_frames": applied_nonzero,
                    "held_frames": held, "odom_moved": moved}


def odom_series(frames):
    """-> list of [x,y,z,yaw]；任一帧 odom 缺失/非有限 -> 返回 None（Absent≠静止）。"""
    out = []
    for st in frames:
        od = st.get("odom")
        if not isinstance(od, dict):
            return None
        pos = _vec(od.get("position"), 3)
        yaw = _num(od.get("yaw"))
        if pos is None or yaw is None:
            return None
        out.append(pos + [yaw])
    return out


def judge(frames):
    n = len(frames)
    checks = []
    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    if n < MIN_FRAMES:
        return {"verdict": "UNVERIFIED", "mode": "TOO_FEW_FRAMES",
                "n_frames": n, "reason": "frames=%d < %d" % (n, MIN_FRAMES),
                "checks": checks, "can_claim_motion_stable": False}

    # 运动态判定（先判，决定后面能声称什么）
    moving, motion_info = is_moving(frames)
    mode = "MOVING" if moving else "HELD_STATIC"

    # C1 fallen 全程 false
    fall_vals = [(st.get("safety") or {}).get("fallen") for st in frames]
    if any(v is None for v in fall_vals):
        add("fallen_absent", "UNVERIFIED", "fallen 缺失帧=%d" % sum(1 for v in fall_vals if v is None))
    else:
        bad = sum(1 for v in fall_vals if v)
        add("fallen_all_false", "PASS" if bad == 0 else "FAIL", "fallen_true=%d/%d" % (bad, n))

    # C2 gz 稳定性：偏离 -1 的最差值 + 时序标准差
    gzs = []
    for st in frames:
        g = _vec((st.get("safety") or {}).get("gravity"), 3)
        gzs.append(g[2] if g else None)
    if any(v is None for v in gzs):
        add("gravity_absent", "UNVERIFIED", "gz 缺失帧=%d" % sum(1 for v in gzs if v is None))
    else:
        worst = max(abs(v - GZ_TARGET) for v in gzs)
        sd = statistics.pstdev(gzs)
        add("gz_upright", "PASS" if worst <= GZ_TOL else "FAIL",
            "gz_min=%.4f gz_max=%.4f worst|gz+1|=%.4f tol=%.3f" % (min(gzs), max(gzs), worst, GZ_TOL))
        add("gz_steady", "PASS" if sd <= GZ_TOL else "FAIL", "gz_pstdev=%.4f tol=%.3f" % (sd, GZ_TOL))

    # C3 关节跟踪误差：joints vs targets，逐帧最大 |误差| 取时序最大值
    errs = []
    for st in frames:
        j = _vec(st.get("joints"))
        t = _vec(st.get("targets"))
        if j is None or t is None:
            errs.append(None)
        else:
            errs.append(max(abs(a - b) for a, b in zip(j, t)))
    if any(v is None for v in errs):
        add("joints_targets_absent", "UNVERIFIED", "跟踪误差缺帧=%d" % sum(1 for v in errs if v is None))
    else:
        worst = max(errs)
        # held 态 policy 输出未执行（deadman/limited_by），targets 与 joints 本就 diverge；
        # 与 md_verify_five 的 F5 一致：F3（脱 held）不过时跟踪误差不构成 FAIL。
        if not moving:
            add("tracking_error", "INFO",
                "HELD 态 policy 未执行，跟踪误差不作稳定判据 max=%.4f rad" % worst)
        else:
            add("tracking_error", "PASS" if worst <= TRACK_TOL_RAD else "FAIL",
                "max|joints-targets|=%.4f rad tol=%.3f" % (worst, TRACK_TOL_RAD))

    # C4 关节速度抖动（时序 pstdev，逐帧取 15 关节最大 |v|）
    vmax = []
    for st in frames:
        v = _vec(st.get("velocities"))
        vmax.append(max(abs(x) for x in v) if v else None)
    if any(v is None for v in vmax):
        add("velocities_absent", "UNVERIFIED", "速度缺帧=%d" % sum(1 for v in vmax if v is None))
    else:
        sd = statistics.pstdev(vmax)
        add("velocity_jitter", "PASS" if sd <= JITTER_VEL_RAD_S else "FAIL",
            "per_frame_max|v| pstdev=%.4f rad/s tol=%.1f" % (sd, JITTER_VEL_RAD_S))

    # C5 控制循环 hz / missed（missed 是累计，判单调不减）
    hzs = [_num((st.get("loop") or {}).get("hz")) for st in frames]
    miss = [_num((st.get("loop") or {}).get("missed")) for st in frames]
    if any(v is None for v in hzs) or any(v is None for v in miss):
        add("loop_absent", "UNVERIFIED", "hz/missed 缺失")
    else:
        mean_hz = statistics.fmean(hzs)
        add("control_rate", "PASS" if mean_hz >= MIN_HZ else "FAIL",
            "mean_hz=%.2f min=%s floor=%.1f" % (mean_hz, min(hzs), MIN_HZ))
        nonmono = sum(1 for a, b in zip(miss, miss[1:]) if b < a)
        add("loop_missed_monotonic", "PASS" if nonmono == 0 else "FAIL",
            "missed 回退次数=%d（累计量应单调不减）" % nonmono)

    # C6 odom 漂移：absent → UNVERIFIED（绝不渲染成零）
    od = odom_series(frames)
    if od is None:
        add("odom_absent", "UNVERIFIED", "odom 缺失/非有限 → 不判位移（Absent≠静止）")
        pos_drift = yaw_drift = None
    else:
        pos_drift = max(math.dist(p[:3], od[0][:3]) for p in od)
        yaw_drift = max(abs(p[3] - od[0][3]) for p in od)
        if not moving:
            add("position_drift", "PASS" if pos_drift <= DRIFT_POS_M else "FAIL",
                "max|Δpos|=%.4f m tol=%.3f" % (pos_drift, DRIFT_POS_M))
            add("yaw_drift", "PASS" if yaw_drift <= DRIFT_YAW_RAD else "FAIL",
                "max|Δyaw|=%.4f rad tol=%.3f" % (yaw_drift, DRIFT_YAW_RAD))
        else:
            add("position_drift", "INFO", "运动态，跳过静态漂移阈值 max|Δpos|=%.4f m" % pos_drift)
            add("yaw_drift", "INFO", "运动态，跳过静态 yaw 阈值 max|Δyaw|=%.4f rad" % yaw_drift)

    # 汇总：UNVERIFIED 优先（Absent 不臆造），其次 FAIL
    statuses = [c["status"] for c in checks]
    if "UNVERIFIED" in statuses:
        verdict = "UNVERIFIED"
    elif "FAIL" in statuses:
        verdict = "UNSTABLE"
    else:
        verdict = "STABLE" if moving else "HELD_STATIC_STABLE"

    n_pass = sum(1 for s in statuses if s == "PASS")
    n_fail = sum(1 for s in statuses if s == "FAIL")
    n_unv = sum(1 for s in statuses if s == "UNVERIFIED")
    return {
        "verdict": verdict, "mode": mode, "n_frames": n,
        "n_pass": n_pass, "n_fail": n_fail, "n_unverified": n_unv,
        "motion_info": motion_info,
        "metrics": {"pos_drift_m": pos_drift, "yaw_drift_rad": yaw_drift},
        "can_claim_motion_stable": bool(moving and verdict == "STABLE"),
        "motion_stable_note": ("已确认运动且时序稳定" if moving and verdict == "STABLE"
                               else "HELD 态或 Absent 字段：运动中稳定性 NOT_ASSESSABLE"),
        "checks": checks,
    }


def selftest():
    results = []
    def add(name, ok):
        results.append((name, bool(ok)))

    # 构造合成帧（逐字遵循一手字段语义）
    def mk(i, *, gz=-1.0, fallen=False, drift=0.0, joff=0.0, hz=50.0, miss=0,
           policy="walk", applied=None, odom=True, jump_vel=False):
        return {
            "policy": policy,
            "safety": {"fallen": fallen, "gravity": [0.0, 0.0, gz], "gain": None, "limp": False},
            "joints": [joff + 0.01 * math.sin(i) for _ in range(NEED_JOINTS)],
            "targets": [0.01 * math.sin(i) for _ in range(NEED_JOINTS)],
            "velocities": [((i % 3) * (5.0 if jump_vel else 0.1)) for _ in range(NEED_JOINTS)],
            "loop": {"hz": hz, "missed": miss},
            "move": {"applied": applied if applied is not None else [0.1, 0.0, 0.0],
                     "limited_by": []},
            "odom": ({"position": [drift * i, 0.0, 0.0], "yaw": 0.0} if odom else None),
        }

    stable = [mk(i, drift=0.01) for i in range(MIN_FRAMES + 4)]
    r = judge(stable)
    add("moving_stable_pass", r["verdict"] == "STABLE" and r["mode"] == "MOVING")
    add("motion_claim_true", r["can_claim_motion_stable"])

    # 静态 held：applied 全零 + policy held + odom 不动 → 只能 HELD_STATIC_STABLE
    held = [mk(i, policy="held", applied=[0.0, 0.0, 0.0]) for i in range(MIN_FRAMES + 4)]
    rh = judge(held)
    add("held_static_mode", rh["mode"] == "HELD_STATIC" and rh["verdict"] == "HELD_STATIC_STABLE")
    add("held_no_motion_claim", not rh["can_claim_motion_stable"])

    # 负对照 1：fallen 出现 → UNSTABLE
    bad_fall = [mk(i) for i in range(MIN_FRAMES + 4)]
    bad_fall[3]["safety"]["fallen"] = True
    add("neg_fallen_red", judge(bad_fall)["verdict"] == "UNSTABLE")

    # 负对照 2：gz 大幅偏离 → UNSTABLE
    add("neg_gz_red", judge([mk(i, gz=-0.7) for i in range(MIN_FRAMES + 4)])["verdict"] == "UNSTABLE")

    # 负对照 3：运动态跟踪误差超限 → UNSTABLE（held 态下 tracking 不构成判据）
    add("neg_tracking_red",
        judge([mk(i, joff=0.2, drift=0.01) for i in range(MIN_FRAMES + 4)])["verdict"] == "UNSTABLE")

    # 负对照 4：速度抖动 → UNSTABLE
    add("neg_jitter_red", judge([mk(i, jump_vel=True) for i in range(MIN_FRAMES + 4)])["verdict"] == "UNSTABLE")

    # 负对照 5：控制循环掉到 30Hz → UNSTABLE
    add("neg_low_hz_red", judge([mk(i, hz=30.0) for i in range(MIN_FRAMES + 4)])["verdict"] == "UNSTABLE")

    # 负对照 6：missed 回退（累计量倒退）→ UNSTABLE
    bm = [mk(i, miss=i) for i in range(MIN_FRAMES + 4)]
    bm[6]["loop"]["missed"] = 0
    add("neg_missed_backward_red", judge(bm)["verdict"] == "UNSTABLE")

    # Absent 不臆造：odom 缺 → UNVERIFIED（不是静止 PASS）
    add("absent_odom_unverified", judge([mk(i, odom=False) for i in range(MIN_FRAMES + 4)])["verdict"] == "UNVERIFIED")

    # 帧数不足 → UNVERIFIED
    add("too_few_unverified", judge([mk(i) for i in range(3)])["verdict"] == "UNVERIFIED")

    # 结构自洽
    add("all_checks_have_status", all(c.get("status") for c in r["checks"]))
    add("can_claim_requires_moving", not (not r["mode"] == "MOVING" and r["can_claim_motion_stable"]))

    n = sum(1 for _, ok in results if ok)
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n, len(results)))
    return 0 if n == len(results) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("frames", nargs="?")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.frames or not os.path.isfile(a.frames):
        ap.error("need an existing frames NDJSON path")
    frames, bad = load_frames(a.frames)
    r = judge(frames)
    r["evidence"] = {"frames_file": os.path.abspath(a.frames), "non_state_lines": bad,
                     "captured_at": time.strftime("%F %T"), "sha256": _sha(a.frames)}
    r["ship_verdict_unchanged"] = "NOT_SHIPPABLE"
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print("VERDICT %s MODE %s PASS %d FAIL %d UNVERIFIED %d" %
          (r["verdict"], r["mode"], r["n_pass"], r["n_fail"], r["n_unverified"]))
    for c in r["checks"]:
        if c["status"] in ("FAIL", "UNVERIFIED"):
            print("  %s %s %s" % (c["status"], c["name"], c["detail"][:100]))
    return 0 if r["verdict"] not in ("UNSTABLE", "UNVERIFIED") else 3


def _sha(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


if __name__ == "__main__":
    sys.exit(main())
