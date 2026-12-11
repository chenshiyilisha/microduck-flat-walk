#!/usr/bin/env python3
"""五项判据一键判定 + 证据落盘 —— 吃 robotctl monitor --json 的 NDJSON 文件。

五项（顺序固定，来自 12-01 站立报告）：
  F1 fallen=false        F2 gz≈−1        F3 policy 脱离 held
  F4 gain 非空           F5 关节跟随 target

🔴 字段口径全部按一手源码，不靠猜（2026-12-02 用户纠偏后重核；12-03 修正错误引用）：
  control48-source-20261202/.../duck-ipc-proto/src/lib.rs:3728 RobotState
    policy: String（"walk"/"stand"/"held"）
    joints: Vec<f64>  —— 弧度数组，按 JOINT_NAMES 索引（不是 {id,pos} 对象！）
    targets: Vec<f64> —— 弧度数组，同序（不是 {id,target} 对象！）
  control48-source-20261202/.../duck-ipc-proto/src/lib.rs:3993 SafetyState
    fallen: bool, limp: bool, gravity: [f64;3], gain: Option<u16>
    gain=None 表示「首次写入前」；这是 F4 的唯一口径。
  🔴 0.07 rad（F5）是**项目既定判据**（2026-12-01 站立报告、恢复执行单），
    **不是一手源码常量**。2026-12-03 核查：旧注释曾引用一个 examples 下的
    feetech RL bench 文件（具体名字见总门禁静态守卫），该文件在三份 .upstream
    源码树中均不存在，「pose_not_reached」字符串亦无命中 ⇒ 该引用已作废，不得再引用。
    一手源码中唯一相关的关节误差门槛是 `robotd/src/home_start.rs:9`
    `MAX_JOINT_ERROR_DEG = 5.0`（≈0.0873 rad），但它是**启动门禁**，不是运行中
    跟随判据，故不拿它替换 0.07——数值保留项目判据原样，来源如实标注。
  ⚠️ robotctl/src/monitor.rs:43 的 BAR_FULL_SCALE=0.20 rad 源码明写
    "a display scale, not a limit"，**不能**当判据阈值。

纪律：
  - 缺字段 -> UNVERIFIED，绝不假判 PASS；证据文件 sha256 与报告一起落盘。
  - 阈值独立传入/固定，不取自被测帧；每项都有负对照自检（改坏必须变红）。
  - 只判数据，不连板、不写寄存器、不翻 ship_verdict。

用法：
  python md_verify_five.py frames.ndjson --out E:/tmp/md-five-<ts>.json
  python md_verify_five.py --selfcheck
"""
import hashlib
import json
import os
import sys
import time

GZ_TOL = 0.05           # gz 允许偏离 −1 的量（一手：upright≈[0,0,-1]）
# 0.07 rad = 项目既定判据（12-01 站立报告）；非一手源码常量，旧 examples 引用已作废。
TRACK_TOL_RAD = 0.07
NEED_JOINTS = 15        # 一手：JOINT_NAMES [&str; 15]
NEED_FRAMES = 3         # 与 robotd 连续 3 帧门槛一致


def state(line):
    """一行 NDJSON -> RobotState dict；非 state 行返回 None。"""
    if not isinstance(line, str) or not line.strip().startswith("{"):
        return None
    try:
        d = json.loads(line)
    except Exception:
        return None
    st = d
    for key in ("state", "result", "params"):
        if isinstance(st, dict) and isinstance(st.get(key), dict):
            st = st[key]
            break
    return st if isinstance(st, dict) and "safety" in st else None


def policy_name(st):
    p = st.get("policy")
    if isinstance(p, dict):
        for k in ("name", "mode", "state", "kind"):
            if isinstance(p.get(k), str):
                return p[k]
        return json.dumps(p, ensure_ascii=False, sort_keys=True)
    return p if isinstance(p, str) else None


def _num(v):
    try:
        f = float(v)
        return f if f == f and abs(f) != float("inf") else None
    except Exception:
        return None


def _vec15(value):
    """一手 joints/targets 都是 Vec<f64> 弧度数组，按 JOINT_NAMES 索引。
    长度不足或含非有限值 -> None（UNVERIFIED），绝不补零造假绿。"""
    if not isinstance(value, list) or len(value) != NEED_JOINTS:
        return None
    out = []
    for x in value:
        f = _num(x)
        if f is None:
            return None
        out.append(f)
    return out


def judge(frames, gz_tol=GZ_TOL, track_tol=TRACK_TOL_RAD, need=NEED_FRAMES,
          feetech_gain=False, strict_frames=False):
    """frames: state dict 列表 -> {f1..f5, verdict, detail}。

    12-03 加固：一手线格式保证 safety 非 Option（lib.rs:3737），但工具不假设——
    safety 非 dict / 缺失的帧一律不计入可比帧，并在报告里回数；可比帧不足 need
    时各项 UNVERIFIED，绝不 AttributeError 崩溃、也不假判 PASS。
    """
    # 防御性过滤：只保留 safety 是 dict 的帧。坏帧不猜、不补、不参与判定。
    bad_safety = sum(1 for s in frames
                     if not isinstance(s, dict) or not isinstance(s.get("safety"), dict))
    frames = [s for s in frames
              if isinstance(s, dict) and isinstance(s.get("safety"), dict)]
    n = len(frames)
    res = {}
    if bad_safety:
        res["_bad_safety_frames"] = ("DROPPED", "safety 非 dict 帧=%d（一手线格式不应出现）" %
                                     bad_safety)
    # F1 fallen：每帧都必须明确 false
    vals = [s["safety"].get("fallen") for s in frames]
    if n < need or any(v is None for v in vals):
        res["F1_fallen"] = ("UNVERIFIED", "帧数=%d fallen 缺失=%d" %
                            (n, sum(1 for v in vals if v is None)))
    else:
        bad = sum(1 for v in vals if bool(v))
        res["F1_fallen"] = ("PASS" if bad == 0 else "FAIL", "fallen_true_frames=%d/%d" % (bad, n))
    # F2 gz≈−1
    gzs = []
    for s in frames:
        g = s["safety"].get("gravity")
        gzs.append(_num(g[2]) if isinstance(g, (list, tuple)) and len(g) >= 3 else None)
    if n < need or any(v is None for v in gzs):
        res["F2_gz"] = ("UNVERIFIED", "帧数=%d gz 缺失=%d" %
                        (n, sum(1 for v in gzs if v is None)))
    else:
        worst = max(abs(v + 1.0) for v in gzs)
        res["F2_gz"] = ("PASS" if worst <= gz_tol else "FAIL",
                        "gz_min=%.4f gz_max=%.4f worst|gz+1|=%.4f" %
                        (min(gzs), max(gzs), worst))
    # F3 policy 脱离 held
    names = [policy_name(s) for s in frames]
    if n < need or any(x is None for x in names):
        res["F3_policy"] = ("UNVERIFIED", "帧数=%d policy 缺失=%d" %
                            (n, sum(1 for x in names if x is None)))
    else:
        held = [x for x in names if "held" in x.lower()]
        res["F3_policy"] = ("PASS" if not held else "FAIL",
                            "policy=%s held_frames=%d" % (sorted(set(names)), len(held)))
    # F4 gain 非空：SafetyState.gain 是 Option<u16>，None=首次写入前（一手 lib.rs:3340-3345）
    gains = [s["safety"].get("gain") for s in frames]
    none_n = sum(1 for g in gains if g is None)
    limp_n = sum(1 for s in frames if bool(s["safety"].get("limp")))
    if n < need:
        res["F4_gain"] = ("UNVERIFIED", "帧数=%d" % n)
    elif none_n and feetech_gain:
        # main.rs:4077: gain: if feetech { None } else { safety.gain() }
        # 仅当调用方显式声明 feetech 后端时才按设计值通过，默认判据保持严格。
        res["F4_gain"] = ("PASS", "gain=None 帧=%d/%d；feetech 后端设计值 PASS_BY_DESIGN (main.rs:4077)" %
                          (none_n, n))
    elif none_n:
        res["F4_gain"] = ("FAIL", "gain=None 帧=%d/%d（首次写入前）" % (none_n, n))
    else:
        res["F4_gain"] = ("PASS", "gain 非空=%d/%d, limp帧=%d, gain值=%s" %
                          (n, n, limp_n, sorted(set(str(g) for g in gains))))
    # F5 关节跟随 target：Vec<f64> 弧度、按索引，阈值 0.07 rad（一手 pose_not_reached）
    diffs = []
    missing = 0
    for s in frames:
        jv, tv = _vec15(s.get("joints")), _vec15(s.get("targets"))
        if jv is None or tv is None:
            missing += 1; continue
        diffs.append(max(abs(a - b) for a, b in zip(jv, tv)))
    if n < need or not diffs or missing:
        res["F5_follow"] = ("UNVERIFIED", "帧数=%d joints/targets 非15弧度数组帧=%d 可比帧=%d" %
                            (n, missing, len(diffs)))
    else:
        worst = max(diffs)
        res["F5_follow"] = ("PASS" if worst <= track_tol else "FAIL",
                            "max|joints-targets|=%.4f rad (tol=%.2f, 项目判据 12-01；非一手源码常量)" %
                            (worst, track_tol))
    verdicts = [v for k, (v, _) in res.items() if not k.startswith("_")]
    verdict = ("UNVERIFIED" if any(v == "UNVERIFIED" for v in verdicts)
               else "PASS" if all(v == "PASS" for v in verdicts) else "FAIL")
    # 2026-12-03：默认保留历史口径（坏帧丢弃后可判），但把完整性单列；
    # --strict-frames 时坏帧直接把总判定压为 UNVERIFIED，绝不假绿。
    if strict_frames and bad_safety:
        verdict = "UNVERIFIED"
    return {"verdict": verdict, "frames": n, "checks": res,
            "bad_safety_frames": bad_safety,
            "frame_integrity": ("UNVERIFIED" if bad_safety else "PASS"),
            "frame_integrity_policy": "strict" if strict_frames else "historical_drop_and_report"}


def diagnose(frames):
    """跌倒前预警的**只读观测**——2026-12-03 从 30 秒跌倒证据反推。

    证据 frames-standpolicy-30s.ndjson（269 帧）实测：
      move.limited_by 含 joint_range 的首帧 idx=31 / t=312.511
      safety.fallen 首帧 idx=37 / t=313.172
      ⇒ joint_range 比 fallen 早 0.661 s 出现，可作预警信号。

    🔴 本函数**不参与五项 verdict、不产出 PASS/FAIL**：
       字段缺失一律 None 并如实标注，标 COLLECTED_ONLY_NOT_PASS。
       提前量只是观测相关性，不是因果、不是判据、不改 ship_verdict。
    """
    out = {"evidence": "COLLECTED_ONLY_NOT_PASS",
           "note": "只读观测；joint_range 提前于 fallen 是相关性，非判据/因果",
           "frames": len(frames)}
    first_fallen = None
    first_joint_range = None
    first_deadman = None
    limited_counts = {}
    maxerr = []
    missed = []
    for i, s in enumerate(frames):
        if not isinstance(s, dict) or not isinstance(s.get("safety"), dict):
            continue
        t = _num(s.get("t"))
        if (s["safety"].get("fallen") is True) and first_fallen is None:
            first_fallen = {"idx": i, "t": t}
        lb = (s.get("move") or {}).get("limited_by") if isinstance(s.get("move"), dict) else None
        if isinstance(lb, list):
            for tag in lb:
                if not isinstance(tag, str):
                    continue
                limited_counts[tag] = limited_counts.get(tag, 0) + 1
                if tag == "joint_range" and first_joint_range is None:
                    first_joint_range = {"idx": i, "t": t}
                if tag == "deadman" and first_deadman is None:
                    first_deadman = {"idx": i, "t": t}
        jv, tv = _vec15(s.get("joints")), _vec15(s.get("targets"))
        if jv is not None and tv is not None:
            maxerr.append(max(abs(a - b) for a, b in zip(jv, tv)))
        m = _num((s.get("loop") or {}).get("missed")) if isinstance(s.get("loop"), dict) else None
        if m is not None:
            missed.append(m)
    out.update({"first_fallen": first_fallen,
                "first_joint_range": first_joint_range,
                "first_deadman": first_deadman,
                "limited_by_counts": limited_counts,
                "fallen_frames": sum(1 for s in frames
                                     if isinstance(s, dict) and isinstance(s.get("safety"), dict)
                                     and s["safety"].get("fallen") is True),
                "maxerr_min": min(maxerr) if maxerr else None,
                "maxerr_max": max(maxerr) if maxerr else None,
                "loop_missed_min": min(missed) if missed else None,
                "loop_missed_max": max(missed) if missed else None})
    lead = None
    if (first_joint_range is not None and first_fallen is not None and
            first_joint_range["t"] is not None and first_fallen["t"] is not None):
        lead = round(first_fallen["t"] - first_joint_range["t"], 3)
    out["joint_range_lead_seconds"] = lead
    return out


def load_detailed(path):
    """读 NDJSON 并如实回数：非 state 行/JSON 坏行不能悄悄消失。

    2026-12-03：报告以前只写 frames=N，无法从报告判断原文件有多少行被丢。
    """
    frames = []
    stats = {"lines": 0, "state_frames": 0, "nonstate_lines": 0}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            stats["lines"] += 1
            st = state(line)
            if st is not None:
                frames.append(st)
                stats["state_frames"] += 1
            else:
                stats["nonstate_lines"] += 1
    return frames, stats


def load(path):
    return load_detailed(path)[0]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def line(g=(0, 0, -1), fallen=False, policy="walk", gain=200,
         joints=None, targets=None, limp=False):
    """按一手 RobotState/SafetyState 造帧：joints/targets 为 15 个弧度，gain 为 u16 或 None。"""
    safety = {"fallen": fallen, "limp": limp, "gravity": list(g), "gain": gain}
    d = {"t": 1.0, "move": {}, "head": [0.0] * 4, "policy": policy, "safety": safety,
         "loop": {"hz": 50.0, "missed": 0}, "odom": {"position": [0.0, 0.0, 0.0]}}
    if joints is not None:
        d["joints"] = joints
    if targets is not None:
        d["targets"] = targets
    return d


def pair(err=0.0):
    return [0.0] * NEED_JOINTS, [err] * NEED_JOINTS


def selfcheck():
    checks = []
    js, ts = pair()
    good = [line(joints=js, targets=ts) for _ in range(3)]
    r = judge(good)
    checks.append(("all_five_pass", r["verdict"] == "PASS" and len(r["checks"]) == 5))
    # 每项负对照：改坏一个字段必须让 verdict 变红
    f = [dict(x) for x in good]
    f[0] = line(fallen=True, joints=js, targets=ts)
    checks.append(("neg_fallen", judge(f)["checks"]["F1_fallen"][0] == "FAIL"))
    f = [line(g=(0, 0, 1.0), joints=js, targets=ts) for _ in range(3)]
    checks.append(("neg_gz", judge(f)["checks"]["F2_gz"][0] == "FAIL"))
    f = [line(policy="held", joints=js, targets=ts) for _ in range(3)]
    checks.append(("neg_policy_held", judge(f)["checks"]["F3_policy"][0] == "FAIL"))
    f = [line(gain=None, joints=js, targets=ts) for _ in range(3)]
    checks.append(("neg_gain_none", judge(f)["checks"]["F4_gain"][0] == "FAIL"))
    # feetech 显式模式：gain=None 按设计值判 PASS，但默认模式必须仍红
    checks.append(("feetech_gain_none_pass",
                   judge(f, feetech_gain=True)["checks"]["F4_gain"][0] == "PASS"))
    checks.append(("feetech_mode_not_silent",
                   "PASS_BY_DESIGN" in judge(f, feetech_gain=True)["checks"]["F4_gain"][1]))
    all_feetech = [line(gain=None, joints=js, targets=ts) for _ in range(3)]
    checks.append(("all_five_pass_feetech",
                   judge(all_feetech, feetech_gain=True)["verdict"] == "PASS"))
    # 跟踪误差阈值必须用一手 0.07：0.08 FAIL、0.06 PASS
    jb, tb = pair(0.08)
    f = [line(joints=jb, targets=tb) for _ in range(3)]
    checks.append(("neg_follow_0.08rad", judge(f)["checks"]["F5_follow"][0] == "FAIL"))
    jb, tb = pair(0.06)
    f = [line(joints=jb, targets=tb) for _ in range(3)]
    checks.append(("follow_0.06rad_pass", judge(f)["checks"]["F5_follow"][0] == "PASS"))
    # 负对照：对象数组口径（此前我猜错的版本）必须 UNVERIFIED，不能假绿
    obj_j = [{"id": i, "pos": 2048.0} for i in range(15)]
    f = [line(joints=obj_j, targets=obj_j) for _ in range(3)]
    checks.append(("neg_object_joints_unverified",
                   judge(f)["checks"]["F5_follow"][0] == "UNVERIFIED"))
    # 负对照：短数组不许补零
    f = [line(joints=[0.0, 1.0], targets=[0.0, 1.0]) for _ in range(3)]
    checks.append(("neg_short_joints_unverified",
                   judge(f)["checks"]["F5_follow"][0] == "UNVERIFIED"))
    # 12-03 加固负对照：safety=null / 非 dict 不得崩溃，且必须 UNVERIFIED（可比帧不足）
    bad = [dict(good[0], safety=None) for _ in range(3)]
    try:
        rbad = judge(bad)
        checks.append(("neg_safety_null_no_crash", rbad["verdict"] == "UNVERIFIED" and
                       rbad["bad_safety_frames"] == 3))
    except Exception:
        checks.append(("neg_safety_null_no_crash", False))
    # 混合帧：3 好 + 3 坏，可比帧仍足 3 ⇒ 可判，但必须如实回数坏帧
    mixed = good + [dict(good[0], safety="not-a-dict") for _ in range(3)]
    try:
        rmix = judge(mixed)
        checks.append(("mixed_safety_dropped_reported",
                       rmix["verdict"] == "PASS" and rmix["bad_safety_frames"] == 3))
    except Exception:
        checks.append(("mixed_safety_dropped_reported", False))
    # 2026-12-03：同一混合帧在 --strict-frames 下必须给 UNVERIFIED，不能假绿。
    checks.append(("mixed_safety_strict_unverified",
                   judge(mixed, strict_frames=True)["verdict"] == "UNVERIFIED" and
                   judge(mixed, strict_frames=True)["frame_integrity"] == "UNVERIFIED"))
    # 解析层：非 state 行必须回数，不能在报告里无声消失。
    import tempfile
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False,
                                     suffix=".ndjson") as fh:
        fh.write(json.dumps(good[0]) + "\nnot-json\n" + json.dumps(good[1]) + "\n")
        tmp_frames = fh.name
    try:
        got_frames, got_stats = load_detailed(tmp_frames)
        checks.append(("parse_stats_count_nonstate",
                       len(got_frames) == 2 and got_stats["lines"] == 3 and
                       got_stats["nonstate_lines"] == 1))
    finally:
        os.remove(tmp_frames)
    # 数据缺失必须 UNVERIFIED，不假判 PASS
    f = [line() for _ in range(3)]
    checks.append(("missing_struct_unverified", judge(f)["verdict"] == "UNVERIFIED"))
    f = [line(joints=js, targets=ts) for _ in range(2)]
    checks.append(("too_few_frames_unverified", judge(f)["verdict"] == "UNVERIFIED"))
    # 12-03 新增 diagnose：joint_range 提前量计算 + 不参与 verdict 的负对照
    js, ts = pair()
    def diag_frame(t, fallen=False, limited=None):
        d = line(fallen=fallen, joints=js, targets=ts)
        d["t"] = t
        d["move"] = {"limited_by": limited or [], "requested": [0, 0, 0], "applied": [0, 0, 0]}
        d["loop"] = {"hz": 50.0, "missed": 0}
        return d
    df = [diag_frame(100.0, limited=["deadman"]),
          diag_frame(101.0, limited=["joint_range"]),
          diag_frame(101.661, fallen=True)]
    dg = diagnose(df)
    checks.append(("diag_lead_seconds", dg["joint_range_lead_seconds"] == 0.661))
    checks.append(("diag_fallen_frames", dg["fallen_frames"] == 1))
    checks.append(("diag_limited_counts", dg["limited_by_counts"].get("joint_range") == 1 and
                   dg["limited_by_counts"].get("deadman") == 1))
    checks.append(("diag_collected_only", dg["evidence"] == "COLLECTED_ONLY_NOT_PASS"))
    # 诊断不得改变五项 verdict：调用 diagnose 前后 judge 结果一致
    before = judge(df)["verdict"]
    _ = diagnose(df)
    after = judge(df)["verdict"]
    checks.append(("diag_not_in_verdict", before == after and
                   "diagnose" not in judge(df)["checks"]))
    # 负对照：全无 limited_by/fallen 时提前量为 None，不猜不报
    dg_empty = diagnose([diag_frame(100.0) for _ in range(3)])
    checks.append(("diag_empty_no_false_lead", dg_empty["joint_range_lead_seconds"] is None and
                   dg_empty["first_fallen"] is None))
    # 负对照：safety=null 帧不得让 diagnose 崩溃
    try:
        dg_bad = diagnose([dict(df[0], safety=None)] + df)
        checks.append(("diag_bad_safety_no_crash", dg_bad["first_fallen"] is not None))
    except Exception:
        checks.append(("diag_bad_safety_no_crash", False))
    # 解析层：非 state 行不入帧
    checks.append(("nonstate_ignored", state("not json") is None and
                   state('{"policy":"walk"}') is None))
    checks.append(("state_parsed", state(json.dumps(good[0])) is not None))
    ok = True
    for name, passed in checks:
        print("  %-34s %s" % (name, "PASS" if passed else "FAIL"))
        ok = ok and passed
    print("SELFCHECK", "ALL_PASS" if ok else "FAILED", "(%d/%d)" %
          (sum(1 for _, p in checks if p), len(checks)))
    return 0 if ok else 2


def main(argv):
    if "--selfcheck" in argv:
        return selfcheck()
    ap = __import__("argparse").ArgumentParser()
    ap.add_argument("frames")
    ap.add_argument("--out", default=None)
    ap.add_argument("--feetech-gain", action="store_true",
                    help="显式声明 feetech 后端：gain=None 按 main.rs:4077 设计值判 PASS")
    ap.add_argument("--diagnose", action="store_true",
                    help="额外输出跌倒前预警只读观测（COLLECTED_ONLY_NOT_PASS，不改五项 verdict）")
    ap.add_argument("--strict-frames", action="store_true",
                    help="坏帧(non-dict safety)不再丢弃：总判定压为 UNVERIFIED（默认保留历史口径）")
    a = ap.parse_args(argv)
    if not os.path.exists(a.frames):
        print("FRAMES_NOT_FOUND", a.frames, file=sys.stderr)
        return 2
    frames, parse_stats = load_detailed(a.frames)
    rep = judge(frames, feetech_gain=a.feetech_gain, strict_frames=a.strict_frames)
    rep["gain_policy"] = "feetech_design_pass_by_declaration" if a.feetech_gain else "strict_original"
    # 2026-12-03：feetech 设计豁免仍可输出 verdict=PASS（历史调用方兼容），
    # 但必须同时给严格口径结果，避免下游把 PASS_BY_DESIGN 当严格五项通过。
    strict = judge(frames, feetech_gain=False, strict_frames=a.strict_frames)
    rep["strict_verdict"] = strict["verdict"]
    rep["verdict_basis"] = ("FEETECH_DESIGN_EXEMPTION" if a.feetech_gain
                            else "STRICT_ORIGINAL")
    rep["evidence"] = {"frames_file": os.path.abspath(a.frames),
                       "sha256": sha256(a.frames),
                       "parse_stats": parse_stats,
                       "captured_at": time.strftime("%F %T")}
    rep["ship_verdict_unchanged"] = "NOT_SHIPPABLE"
    text = json.dumps(rep, ensure_ascii=False, indent=2)
    out = a.out or os.path.join(r"E:\tmp", "md-five-%s.json" % time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    print(text)
    print("REPORT", out, file=sys.stderr)
    if a.diagnose:
        diag = diagnose(frames)
        diag_path = os.path.splitext(out)[0] + ".diagnose.json"
        with open(diag_path, "w", encoding="utf-8") as fh:
            json.dump(diag, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("DIAGNOSE_REPORT", diag_path, file=sys.stderr)
        print("DIAGNOSE " + json.dumps(diag, ensure_ascii=False), file=sys.stderr)
    return 0 if rep["verdict"] == "PASS" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
