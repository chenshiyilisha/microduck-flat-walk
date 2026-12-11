#!/usr/bin/env python3
"""跌倒 onset 样本基线洁净度判定：先证明录帧起点干净，才配谈预警提前量。

为什么需要（本轮真实发现，补 deadman-physical 的更深一层根因）：
  md_deadman_physical_judge 已证明 joint_range 提前量 +0.661s vs -6.559s 符号相反、
  不可复现。继续追根因发现：**那两段录制起点本身就不在干净基线**——
    frames-standpolicy-30s 首帧 gz=-0.642 (偏离 0.358)、track_err=0.204 rad
    md-monitor-post-enable 首帧 gz=-0.941 (偏离 0.059)、track_err=2.884 rad
  即样本从「已经在跌倒过程中」开始录，之后算出的任何「提前量」都不是跌倒前预警，
  而是「跌了之后另一个信号才出现」的时间差。这类片段必须标 NOT_ASSESSABLE，
  禁止据此设安全触发或宣称提前量。

分工（不重复造）：
  - md_verify_five.diagnose()：单片段提前量算法，本工具**复用**不复制
  - md_deadman_physical_judge：跨片段提前量可复现性 + 意图归零≠静止
  - 本工具：前置门禁——样本基线是否干净到能进入上述分析；并给出多信号 onset 排序

一手字段语义（control48-source-20261202 / duck-ipc-proto/src/lib.rs）：
  - SafetyState: fallen / limp / gravity[3]（upright≈[0,0,-1]）
  - RobotState: policy(String) / joints/targets(Vec<f64> 弧度) / velocities(Vec<f64>)
  - move.limited_by: Vec<String>，joint_range / deadman 等限幅来源
  阈值 0.05(gz)/0.07rad(track)/3.0rad/s(vel) 均为项目既定判据，非一手源码常量。

铁律：
  - 缺字段 → UNVERIFIED，绝不补零造绿
  - held 态 policy 未执行，target 本就 diverge ⇒ track_err 标 INFO 豁免（与
    md_stability_series_judge 的 held 态处理一致）
  - 基线不脏也不代表运动稳定：can_claim_motion_stable 恒 False
  - ship_verdict 恒 NOT_SHIPPABLE

用法：
  python md_fall_onset_baseline_judge.py --segment NAME=PATH.ndjson [--segment ...] [--out FILE] [--json]
  python md_fall_onset_baseline_judge.py --selftest
退出码：0=判定正常输出（含发现风险）；2=selftest 失败/参数错。
"""
from __future__ import annotations

import argparse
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

BASELINE_FRAMES = 5          # 起始窗口帧数；落盘实测 ~8.4Hz ⇒ 5 帧约 600ms（非 100ms）
GZ_TOL = 0.05                # 与 md_verify_five / md_stability_series_judge 一致
TRACK_TOL_RAD = 0.07         # 项目既定判据
VEL_MAX_RAD_S = 3.0          # 与 md_stability_series_judge  jitter 上限一致


def _load_vf():
    """复用 md_verify_five 的字段解析与 diagnose，绝不复制其算法。"""
    spec = importlib.util.spec_from_file_location("_md_vf_for_onset", VF_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _held(st, vf):
    p = vf.policy_name(st)
    return isinstance(p, str) and "held" in p.lower()


def _sha(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def onset_markers(frames, vf):
    """多信号首次越界点。joint_range/fallen 直接取 vf.diagnose()，不重算。"""
    diag = vf.diagnose(frames)
    marks = {
        "fallen": diag.get("first_fallen"),
        "joint_range": diag.get("first_joint_range"),
        "deadman": diag.get("first_deadman"),
        "gz_depart": None, "track_err": None, "vel_spike": None,
    }
    for i, st in enumerate(frames):
        if not isinstance(st, dict) or not isinstance(st.get("safety"), dict):
            continue
        t = vf._num(st.get("t"))
        sa = st["safety"]
        g = sa.get("gravity")
        gz = vf._num(g[2]) if isinstance(g, (list, tuple)) and len(g) >= 3 else None
        if (gz is not None and marks["gz_depart"] is None and abs(gz + 1.0) > GZ_TOL):
            marks["gz_depart"] = {"idx": i, "t": t, "gz": gz}
        jv, tv = vf._vec15(st.get("joints")), vf._vec15(st.get("targets"))
        if jv is not None and tv is not None:
            err = max(abs(a - b) for a, b in zip(jv, tv))
            if err > TRACK_TOL_RAD and marks["track_err"] is None:
                marks["track_err"] = {"idx": i, "t": t, "err_rad": round(err, 4)}
        vv = vf._vec15(st.get("velocities"))
        if vv is not None:
            vmax = max(abs(x) for x in vv)
            if vmax > VEL_MAX_RAD_S and marks["vel_spike"] is None:
                marks["vel_spike"] = {"idx": i, "t": t, "vmax_rad_s": round(vmax, 4)}
    return marks, diag


def baseline_clean(frames, vf):
    """起始窗口是否处于干净基线。返回 (status, reasons)：
    status ∈ CLEAN / DIRTY / UNVERIFIED。"""
    win = frames[:BASELINE_FRAMES]
    if not win:
        return "UNVERIFIED", ["空片段"]
    reasons = []
    unverified = []
    for i, st in enumerate(win):
        if not isinstance(st, dict) or not isinstance(st.get("safety"), dict):
            unverified.append("frame%d safety缺失" % i)
            continue
        sa = st["safety"]
        if sa.get("fallen") is True:
            reasons.append("frame%d fallen=true" % i)
        g = sa.get("gravity")
        gz = vf._num(g[2]) if isinstance(g, (list, tuple)) and len(g) >= 3 else None
        if gz is None:
            unverified.append("frame%d gz缺失" % i)
        elif abs(gz + 1.0) > GZ_TOL:
            reasons.append("frame%d gz=%.4f 偏离%.4f" % (i, gz, abs(gz + 1.0)))
        # held 态 policy 未执行，target 本就 diverge，track_err 不作基线判据
        if not _held(st, vf):
            jv, tv = vf._vec15(st.get("joints")), vf._vec15(st.get("targets"))
            if jv is None or tv is None:
                unverified.append("frame%d joints/targets缺失" % i)
            else:
                err = max(abs(a - b) for a, b in zip(jv, tv))
                if err > TRACK_TOL_RAD:
                    reasons.append("frame%d track_err=%.4f rad" % (i, err))
        vv = vf._vec15(st.get("velocities"))
        if vv is not None:
            vmax = max(abs(x) for x in vv)
            if vmax > VEL_MAX_RAD_S:
                reasons.append("frame%d vmax=%.3f rad/s" % (i, vmax))
    if unverified:
        return "UNVERIFIED", unverified
    return ("DIRTY" if reasons else "CLEAN"), reasons


def analyze_segment(name: str, path: str) -> dict:
    out = {"name": name, "path": os.path.abspath(path)}
    p = Path(path)
    if not p.is_file():
        out.update({"status": "UNVERIFIED", "reason": "file_missing"})
        return out
    out["sha256"] = _sha(p)
    try:
        vf = _load_vf()
        frames, stats = vf.load_detailed(str(p))
        bstatus, reasons = baseline_clean(frames, vf)
        marks, diag = onset_markers(frames, vf)
    except Exception as exc:
        out.update({"status": "UNVERIFIED", "reason": "parse_error:%s" % type(exc).__name__})
        return out

    out.update({
        "status": "ANALYZED", "frames": len(frames), "line_stats": stats,
        "baseline_window_frames": min(BASELINE_FRAMES, len(frames)),
        "baseline_status": bstatus, "baseline_reasons": reasons,
        "onset_markers": marks,
        "fallen_frames": diag.get("fallen_frames"),
        "joint_range_lead_seconds": diag.get("joint_range_lead_seconds"),
        "diagnosis_evidence": "COLLECTED_ONLY_NOT_PASS",
    })
    if bstatus == "CLEAN":
        out["precursor_claim"] = ("NOT_ASSESSABLE_NO_FALL" if not diag.get("fallen_frames")
                                  else "ASSESSABLE")
    elif bstatus == "DIRTY":
        out["precursor_claim"] = "NOT_ASSESSABLE_BASELINE_NOT_CLEAN"
    else:
        out["precursor_claim"] = "UNVERIFIED"
    return out


def judge(segments: list) -> dict:
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    analyzed = [s for s in segments if s.get("status") == "ANALYZED"]
    if not analyzed:
        add("segments_readable", "UNVERIFIED", "可读片段=0")
        return _finish(checks, segments)

    add("segments_readable", "PASS" if len(analyzed) == len(segments) else "UNVERIFIED",
        "可读=%d/%d" % (len(analyzed), len(segments)))

    dirty = []
    for s in analyzed:
        nm, bs = s["name"], s["baseline_status"]
        if bs == "DIRTY":
            dirty.append(nm)
            add("baseline_" + nm, "FAIL",
                "%s: 起始%d帧不在干净基线 ⇒ 提前量 NOT_ASSESSABLE: %s" %
                (nm, s["baseline_window_frames"], "; ".join(s["baseline_reasons"][:3])))
        elif bs == "UNVERIFIED":
            add("baseline_" + nm, "UNVERIFIED", "%s: 基线字段缺失" % nm)
        else:
            add("baseline_" + nm, "PASS",
                "%s: 起始%d帧基线干净，fall=%s" %
                (nm, s["baseline_window_frames"], s["precursor_claim"]))

    # 只有基线干净的片段才允许进入提前量可复现性判定
    clean_fall = [s for s in analyzed
                  if s["baseline_status"] == "CLEAN" and s.get("fallen_frames")]
    leads = [(s["name"], s["joint_range_lead_seconds"]) for s in clean_fall
             if s.get("joint_range_lead_seconds") is not None and
             s.get("onset_markers", {}).get("joint_range") is not None]
    if dirty:
        add("precursor_eligibility", "FAIL",
            "含基线不洁片段 %s ⇒ 其提前量不得用于预警/触发" % dirty)
    elif not leads and not clean_fall:
        add("precursor_eligibility", "INFO",
            "无跌倒片段，提前量 NOT_ASSESSABLE_NO_FALL（不是数据缺失）")
    elif not leads:
        add("precursor_eligibility", "UNVERIFIED",
            "有跌倒片段但 joint_range/时间不可比，提前量 NOT_ASSESSABLE")
    elif len(leads) == 1:
        add("precursor_eligibility", "UNVERIFIED", "仅 1 个可比片段，不构成可复现证据")
    elif all(v > 0 for _, v in leads):
        add("precursor_eligibility", "PASS", "基线洁净片段 lead>0: %s" % leads)
    else:
        add("precursor_eligibility", "FAIL", "提前量符号不一致: %s" % leads)

    # onset 排序观测（只报不判因果）
    for s in analyzed:
        m = s.get("onset_markers", {})
        order = sorted([(v["idx"], k) for k, v in m.items()
                        if isinstance(v, dict) and v.get("idx") is not None])
        s["onset_order"] = [k for _, k in order]
        add("onset_order_" + s["name"], "INFO", "%s: %s" % (s["name"], s["onset_order"]))

    return _finish(checks, segments)


def _finish(checks, segments):
    statuses = [c["status"] for c in checks]
    if "FAIL" in statuses:
        verdict = "ONSET_BASELINE_NOT_CLEAN"
    elif "UNVERIFIED" in statuses:
        verdict = "UNVERIFIED"
    else:
        verdict = "ONSET_BASELINE_OK"
    return {
        "verdict": verdict,
        "n_checks": len(checks), "n_pass": statuses.count("PASS"),
        "n_fail": statuses.count("FAIL"), "n_unverified": statuses.count("UNVERIFIED"),
        "segments": segments,
        "conclusions": {
            "precursor_assessable": any(
                s.get("precursor_claim") == "ASSESSABLE" for s in segments),
            "note": "基线不洁片段的提前量是跌倒后信号时间差，不是跌倒前预警",
        },
        "can_claim_motion_stable": False,
        "ship_verdict_unchanged": "NOT_SHIPPABLE",
        "captured_at": time.strftime("%F %T"),
        "checks": checks,
    }


def mk_frame(t, *, gz=-1.0, fallen=False, policy="stand", err=0.0, vmax=0.0,
             joint_range=False, include_odom=True):
    st = {
        "t": t, "policy": policy,
        "safety": {"fallen": fallen, "limp": False, "gravity": [0.0, 0.0, gz], "gain": 200},
        "move": {"requested": [0, 0, 0], "applied": [0, 0, 0],
                 "limited_by": (["joint_range"] if joint_range else [])},
        "joints": [err] * 15, "targets": [0.0] * 15,
        "velocities": [vmax] * 15,
        "loop": {"hz": 50.0, "missed": 0},
    }
    if include_odom:
        st["odom"] = {"position": [0.0, 0.0, 0.0], "yaw": 0.0}
    return {"state": st}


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
        clean = td / "clean.ndjson"
        dirty_gz = td / "dirty_gz.ndjson"
        dirty_err = td / "dirty_err.ndjson"
        held = td / "held.ndjson"
        fall_a = td / "fall_a.ndjson"
        fall_b = td / "fall_b.ndjson"
        missing_field = td / "missing.ndjson"

        write_ndjson(clean, [mk_frame(1.0 + i * 0.02) for i in range(12)])
        write_ndjson(dirty_gz, [mk_frame(1.0 + i * 0.02, gz=-0.64) for i in range(12)])
        write_ndjson(dirty_err, [mk_frame(1.0 + i * 0.02, err=0.20) for i in range(12)])
        write_ndjson(held, [mk_frame(1.0 + i * 0.02, policy="held", err=0.68) for i in range(12)])
        write_ndjson(fall_a, [mk_frame(10.0 + i * 0.02,
                                       fallen=(i >= 8), joint_range=(i == 6)) for i in range(12)])
        write_ndjson(fall_b, [mk_frame(20.0 + i * 0.02,
                                       fallen=(i >= 6), joint_range=(i == 9)) for i in range(12)])
        nf = [mk_frame(i * 0.02) for i in range(12)]
        for f in nf:
            f["state"]["safety"].pop("gravity", None)
        write_ndjson(missing_field, nf)

        r = judge([analyze_segment("clean", str(clean))])
        add("clean_baseline_ok", r["verdict"] == "ONSET_BASELINE_OK")
        add("never_claim_motion_stable", r["can_claim_motion_stable"] is False)
        add("ship_verdict_unchanged", r["ship_verdict_unchanged"] == "NOT_SHIPPABLE")

        r = judge([analyze_segment("dirty_gz", str(dirty_gz))])
        add("neg_dirty_gz_red", r["verdict"] == "ONSET_BASELINE_NOT_CLEAN" and
            r["segments"][0]["precursor_claim"] == "NOT_ASSESSABLE_BASELINE_NOT_CLEAN")

        r = judge([analyze_segment("dirty_err", str(dirty_err))])
        add("neg_dirty_track_red", r["verdict"] == "ONSET_BASELINE_NOT_CLEAN")

        r = judge([analyze_segment("held", str(held))])
        add("held_track_exempt", r["verdict"] == "ONSET_BASELINE_OK" and
            r["segments"][0]["baseline_status"] == "CLEAN")

        r = judge([analyze_segment("a", str(fall_a)), analyze_segment("b", str(fall_b))])
        add("neg_precursor_sign_flip_red",
            any(c["name"] == "precursor_eligibility" and c["status"] == "FAIL"
                for c in r["checks"]))

        r = judge([analyze_segment("missing", str(missing_field))])
        add("missing_field_unverified", r["verdict"] == "UNVERIFIED")

        r = judge([analyze_segment("nope", str(td / "nope.ndjson"))])
        add("missing_file_not_crash", r["verdict"] == "UNVERIFIED")

        # 复用而非复制：joint_range onset 必须与 md_verify_five.diagnose 一致
        seg = analyze_segment("a", str(fall_a))
        add("reuses_verify_five_onset",
            seg["onset_markers"]["joint_range"]["idx"] == 6 and
            seg["joint_range_lead_seconds"] is not None and
            abs(seg["joint_range_lead_seconds"] - 0.04) < 1e-6)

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
