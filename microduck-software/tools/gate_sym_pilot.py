"""预注册判决：对称数据增强是否「降低 seed 方差且不退化性能」——可定论版 (v2)。

不是提增益门。ICRA 2024 双侧对称增强的收益是**样本效率 / 跨 seed 稳健**，
不是执行器天花板。所以判据是两轴：

  S1 方差下降   CV(augmented) < CV(control)   —— 目标轴
  S2 性能不退化 aug.vx >= 0.95×ctl.vx 且 aug.err_xy <= 1.05×ctl.err_xy
  S3 完整性     每臂恰好 N 个不同 train seed；plant 一致；两臂 eval 数据不可同一份

v2 相对 v1 的改动（**阈值一个都不动**，只加样本与可定论性）：
  * seed 集合可配置（--seeds）；默认 5 seed = (7,11,22,42,101)，是 2026-12-19
    补训前就固定下来的，不看结果。3 seed 的旧证据可用 --seeds 11,22,42 复判。
  * **可定论 = leave-one-out 稳定**：完整集合的 verdict 必须与「逐臂剔除任一
    seed 后重判」的 verdict 一致。任一 LOO 翻转 => UNDETERMINED（不硬判）。
    seed < 5 时直接 UNDETERMINED（样本不足以做 LOO）——这正是「单点离群必须
    加 seed 到 ≥5 才能定论」的统计学理由。
  * 诊断量（median / MAD / per-seed values）只输出、不参与判决。看到 err_yaw
    红就把门从 METRICS 里删掉 = 事后改判据，本脚本明确拒绝这么做。

为什么方差用 CV 而不是绝对 range：项目记忆「读数方差」一节给出 err_xy CV 0.69%、
vx CV 1.75%（低 CV、可判），而位移类 CV 31%（不可判）。本门只用 vx/err_xy/err_yaw
三个低 CV 量，绝不拿 started/dy 这类高 CV 量当判据。

为什么 CONTROL 臂必须来自本试点的 from-zero run：上轮的 p8ctl_030 是带 heading
历史的 checkpoint，与「同配方只切对称开关」不等价，拿它当对照会混淆变量。
本脚本只接受成对的 aug/ctl 目录（各自 N seed）。

机械护栏（不许自证）：
  * 每臂 seed 集合必须 == 给定集合，否则 INCOMPLETE（退出 2/3）
  * 两臂文件 sha 集合不得重合（同一份 eval 当两臂 = 自证，INTEGRITY 红）
  * plant 指纹必须全量一致

用法：
  python tools/gate_sym_pilot.py EVID_DIR                       # 默认 5 seed
  python tools/gate_sym_pilot.py EVID_DIR --seeds 11,22,42      # 复判旧 3 seed
  python tools/gate_sym_pilot.py EVID_DIR --json-out verdict.json
  python tools/gate_sym_pilot.py --selftest

退出码：0=PASS / 1=FAIL / 3=INTEGRITY_RED / 4=UNDETERMINED
  * 3 与 4 是不同失败类：3=数据本身坏了（修数据管线），4=数据完好但结论不稳
    （加 seed / 重设计判据）。按 BSD sysexits 与 agent-first CLI 约定，调用方
    必须能不解析输出就按码分支，故不把 3 吞进 4。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics as st
import sys
import tempfile
from pathlib import Path

DEFAULT_SEEDS = (7, 11, 22, 42, 101)   # 补训前固定，不看结果
MIN_SEEDS_FOR_CONCLUSIVE = 5
METRICS = ("vx", "err_xy", "err_yaw")
# 预注册倍数（只含"要求"，不含测量值）—— 与 v1 逐字相同，一个都没改
TH = {
    "cv_ratio_max": 0.95,   # aug CV <= 0.95 × ctl CV 才算方差下降
    "vx_floor": 0.95,       # aug vx >= 0.95 × ctl vx
    "err_xy_ceil": 1.05,    # aug err_xy <= 1.05 × ctl err_xy
    "cv_min_pct": 0.3,      # 低于此 CV 视为数值噪声，方差门不适用
}


def sha16(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def _view(a: dict) -> dict:
    # plant 是 set of fingerprints -> list，便于 JSON 序列化
    return {k: (sorted(v) if isinstance(v, set) else v) for k, v in a.items()}


def load_arm(evid: Path, arm: str, seeds: tuple[int, ...]) -> dict:
    """Load one arm's N eval JSONs; return per-metric values + CV + integrity.

    Median/MAD/IQR are DIAGNOSTICS ONLY — never read by any gate below.
    """
    out: dict = {"arm": arm, "files": {}, "plant": set(), "seeds": []}
    for seed in seeds:
        p = evid / f"{arm}_s{seed}" / "eval.json"
        if not p.is_file():
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        out["seeds"].append(seed)
        out["files"][seed] = sha16(p)
        if "plant" in d:
            out["plant"].add(hashlib.sha256(
                json.dumps(d["plant"], sort_keys=True).encode()).hexdigest()[:12])
        sp = d.get("speed", {})
        om = d.get("official_metrics", {})
        out.setdefault("vx", []).append(float(sp["vx_mean"]))
        out.setdefault("err_xy", []).append(float(om["error_vel_xy"]))
        out.setdefault("err_yaw", []).append(float(om["error_vel_yaw"]))
    for m in METRICS:
        vals = out.get(m, [])
        mean = st.mean(vals) if vals else float("nan")
        cv = (st.pstdev(vals) / mean * 100.0) if (vals and mean != 0) else float("nan")
        out[f"{m}_mean"] = mean
        out[f"{m}_cv_pct"] = cv
        # ---- diagnostics (view only, no gate reads these) ----
        out[f"{m}_median"] = st.median(vals) if vals else float("nan")
        out[f"{m}_mad"] = (st.median([abs(v - st.median(vals)) for v in vals])
                           if vals else float("nan"))
        out[f"{m}_per_seed"] = {str(s): out[m][i] for i, s in enumerate(out["seeds"])}
    return out


def judge(evid: Path, seeds: tuple[int, ...] = DEFAULT_SEEDS) -> dict:
    """Core verdict for a given seed set. No LOO, no conclusiveness here."""
    aug = load_arm(evid, "aug", seeds)
    ctl = load_arm(evid, "ctl", seeds)
    gates: dict[str, bool] = {}

    # S3 integrity
    complete = (set(aug["seeds"]) == set(seeds) and set(ctl["seeds"]) == set(seeds))
    disjoint = not (set(aug["files"].values()) & set(ctl["files"].values()))
    plants = aug["plant"] | ctl["plant"]
    plant_ok = len(plants) == 1
    gates["S3_complete"] = complete
    gates["S3_disjoint"] = disjoint
    gates["S3_plant"] = plant_ok
    if not all((complete, disjoint, plant_ok)):
        return {"verdict": "INTEGRITY_RED", "gates": gates,
                "aug": _view(aug), "ctl": _view(ctl),
                "reason": "incomplete/disjoint/plant mismatch"}

    # S1 variance reduction (only on metrics with meaningful baseline CV)
    s1_detail = {}
    for m in METRICS:
        a_cv, c_cv = aug[f"{m}_cv_pct"], ctl[f"{m}_cv_pct"]
        applicable = c_cv >= TH["cv_min_pct"]
        passed = (a_cv <= TH["cv_ratio_max"] * c_cv) if applicable else None
        s1_detail[m] = {
            "aug_cv_pct": round(a_cv, 3), "ctl_cv_pct": round(c_cv, 3),
            "applicable": applicable, "passed": passed,
            "aug_median": round(aug[f"{m}_median"], 4),
            "ctl_median": round(ctl[f"{m}_median"], 4),
            "aug_mad": round(aug[f"{m}_mad"], 4),
            "ctl_mad": round(ctl[f"{m}_mad"], 4),
        }
    gates["S1_variance"] = all(
        d["passed"] is not False for d in s1_detail.values())
    gates["S1_at_least_one"] = any(
        d["passed"] is True for d in s1_detail.values())

    # S2 no-regression
    gates["S2_vx"] = aug["vx_mean"] >= TH["vx_floor"] * ctl["vx_mean"]
    gates["S2_err_xy"] = aug["err_xy_mean"] <= TH["err_xy_ceil"] * ctl["err_xy_mean"]

    passed = all(gates.values())
    return {
        "verdict": "PASS" if passed else "FAIL",
        "gates": gates, "S1_detail": s1_detail,
        "aug": _view(aug), "ctl": _view(ctl),
        "means": {m: {"aug": aug[f"{m}_mean"], "ctl": ctl[f"{m}_mean"]}
                  for m in METRICS},
        "thresholds": TH,
    }


def judge_conclusive(evid: Path, seeds: tuple[int, ...] = DEFAULT_SEEDS) -> dict:
    """v2: full verdict + leave-one-out stability => conclusive or UNDETERMINED.

    LOO removes the SAME seed from BOTH arms (paired), keeps thresholds fixed,
    and re-runs judge() on the remaining seed set. If any LOO verdict differs
    from the full verdict, one checkpoint is effectively deciding the outcome
    => UNDETERMINED (do not hard-judge).
    """
    full = judge(evid, seeds)
    out: dict = {
        "seeds": list(seeds), "n_seeds": len(seeds),
        "full": full, "loo": {}, "conclusive": False,
        "final": "UNDETERMINED",
    }
    if full["verdict"] == "INTEGRITY_RED":
        # Data itself is broken (missing seed / sha overlap / plant mismatch).
        # This is a DIFFERENT failure class from "data fine but verdict unstable":
        # the remediation is fix the data pipeline, not add seeds. Keep it as a
        # distinct machine-readable exit code (3), do NOT swallow into UNDETERMINED.
        out["final"] = "INTEGRITY_RED"
        out["reason"] = "integrity red before LOO: data pipeline must be fixed"
        return out
    if len(seeds) < MIN_SEEDS_FOR_CONCLUSIVE:
        out["reason"] = (f"need >= {MIN_SEEDS_FOR_CONCLUSIVE} seeds for LOO "
                         "conclusiveness; single checkpoint can decide verdict")
        return out
    for s in seeds:
        subset = tuple(x for x in seeds if x != s)
        v = judge(evid, subset)
        out["loo"][str(s)] = {
            "verdict": v["verdict"], "gates": v["gates"],
            "S1_detail": v.get("S1_detail"),
        }
    verdicts = [full["verdict"]] + [v["verdict"] for v in out["loo"].values()]
    out["conclusive"] = len(set(verdicts)) == 1
    out["final"] = full["verdict"] if out["conclusive"] else "UNDETERMINED"
    if not out["conclusive"]:
        out["reason"] = "LOO verdict flip: single seed decides outcome"
    return out


def make_fixture(root: Path, cv_aug: float, cv_ctl: float,
                 seeds: tuple[int, ...] = DEFAULT_SEEDS) -> None:
    """Build 2N synthetic eval.json with controlled CV for selftest."""
    n = len(seeds)
    # N evenly spaced points -> pstdev = d_amp*sqrt((n^2-1)/12)
    spread = ((n * n - 1) / 12.0) ** 0.5
    # S2 needs headroom under LOO: dropping an endpoint shifts each arm's mean
    # by -0.5*d_amp, and ctl has a LARGER d_amp, so equal bases can flip the
    # mean-ratio gate. Give err_xy a lower aug base / higher ctl base (mirrors
    # real data: aug 0.277 < ctl 0.289). vx bases are equal (S2_vx floor 0.95).
    bases = {
        ("aug", "vx"): 0.23, ("ctl", "vx"): 0.23,
        ("aug", "err_xy"): 0.21, ("ctl", "err_xy"): 0.25,
        ("aug", "err_yaw"): 0.23, ("ctl", "err_yaw"): 0.23,
    }
    for arm, cv in (("aug", cv_aug), ("ctl", cv_ctl)):
        cvs = {"vx": cv, "err_xy": cv, "err_yaw": cv}
        for i, seed in enumerate(seeds):
            d = root / f"{arm}_s{seed}"
            d.mkdir(parents=True, exist_ok=True)
            offset = i - (n - 1) / 2.0
            mk = lambda m: bases[(arm, m)] * (
                1.0 + offset * cvs[m] / 100.0 / spread)
            (d / "eval.json").write_text(json.dumps({
                "checkpoint": f"fixture_{arm}_s{seed}",  # distinct sha across arms
                "plant": {"kp_fw": 8.0},
                "speed": {"vx_mean": mk("vx")},
                "official_metrics": {"error_vel_xy": mk("err_xy"),
                                     "error_vel_yaw": mk("err_yaw")},
            }), encoding="utf-8")


def selftest() -> int:
    five = DEFAULT_SEEDS
    three = (11, 22, 42)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # ---- v1 controls (3-seed, core judge unchanged thresholds) ----
        make_fixture(root, 5.0, 20.0, three)
        assert judge(root, three)["verdict"] == "PASS"
        make_fixture(root, 30.0, 10.0, three)
        r = judge(root, three)
        assert r["verdict"] == "FAIL" and not r["gates"]["S1_variance"], r
        make_fixture(root, 5.0, 20.0, three)
        d = root / "aug_s11" / "eval.json"
        obj = json.loads(d.read_text(encoding="utf-8"))
        obj["speed"]["vx_mean"] = 0.10
        d.write_text(json.dumps(obj), encoding="utf-8")
        r = judge(root, three)
        assert r["verdict"] == "FAIL" and not r["gates"]["S2_vx"], r
        make_fixture(root, 5.0, 20.0, three)
        src = (root / "aug_s11" / "eval.json").read_bytes()
        (root / "ctl_s11" / "eval.json").write_bytes(src)
        assert judge(root, three)["verdict"] == "INTEGRITY_RED"
        make_fixture(root, 5.0, 20.0, three)
        (root / "aug_s42" / "eval.json").unlink()
        assert judge(root, three)["verdict"] == "INTEGRITY_RED"

        # ---- v2 #1: 3-seed EARLY-RETURN path, despite GREEN core.
        # Must be UNDETERMINED via the seed<5 gate, NOT via LOO flip:
        # loo must stay EMPTY and reason must name the seed-count gate.
        make_fixture(root, 5.0, 20.0, three)
        r = judge_conclusive(root, three)
        assert r["full"]["verdict"] == "PASS", r          # core itself is green
        assert r["loo"] == {}, r                          # LOO never executed
        assert "need >= 5 seeds" in r["reason"], r        # early-return reason
        assert r["final"] == "UNDETERMINED" and not r["conclusive"], r

        # ---- v2 #2: 3-seed early-return with RED core (err_yaw outlier).
        # Still UNDETERMINED via seed count; the gate must not pretend to
        # hard-judge FAIL just because the core verdict is red.
        make_fixture(root, 5.0, 20.0, three)
        d = root / "aug_s22" / "eval.json"
        obj = json.loads(d.read_text(encoding="utf-8"))
        obj["official_metrics"]["error_vel_yaw"] = 3.0
        d.write_text(json.dumps(obj), encoding="utf-8")
        r = judge_conclusive(root, three)
        assert r["full"]["verdict"] == "FAIL", r
        assert r["loo"] == {}, r
        assert "need >= 5 seeds" in r["reason"], r
        assert r["final"] == "UNDETERMINED" and not r["conclusive"], r

        # ---- v2 #3: 5 seeds, all LOO agree => PASS conclusive ----
        make_fixture(root, 5.0, 20.0, five)
        r = judge_conclusive(root, five)
        assert r["final"] == "PASS" and r["conclusive"], r
        assert len(r["loo"]) == 5, r

        # ---- v2 #4: 5 seeds, all LOO agree on FAIL => FAIL conclusive.
        # Conclusiveness must apply to negative verdicts too: a stable FAIL
        # is a decision, not an UNDETERMINED.
        make_fixture(root, 30.0, 10.0, five)
        r = judge_conclusive(root, five)
        assert r["full"]["verdict"] == "FAIL", r
        assert len(r["loo"]) == 5, r
        assert all(v["verdict"] == "FAIL" for v in r["loo"].values()), r
        assert r["final"] == "FAIL" and r["conclusive"], r

        # ---- v2 #5: LOO-FLIP path. 5 seeds but ONE aug seed is a yaw outlier.
        # Full FAILs S1(err_yaw); dropping that seed PASSES => real flip.
        # Must be UNDETERMINED via LOO flip (loo populated + flip reason),
        # which is a DIFFERENT reason from the seed<5 early-return above.
        make_fixture(root, 5.0, 20.0, five)
        d = root / "aug_s7" / "eval.json"
        obj = json.loads(d.read_text(encoding="utf-8"))
        obj["official_metrics"]["error_vel_yaw"] = 3.0   # 13x outlier
        d.write_text(json.dumps(obj), encoding="utf-8")
        r = judge_conclusive(root, five)
        assert r["full"]["verdict"] == "FAIL", r
        assert len(r["loo"]) == 5, r                     # LOO DID execute
        assert r["loo"]["7"]["verdict"] == "PASS", r
        assert any(v["verdict"] != r["full"]["verdict"]
                   for v in r["loo"].values()), r        # at least one real flip
        assert "LOO verdict flip" in r["reason"], r      # flip reason, not seed gate
        assert r["final"] == "UNDETERMINED" and not r["conclusive"], r

        # ---- v2 #6: integrity red must stay code 3, NOT swallowed into 4.
        make_fixture(root, 5.0, 20.0, five)
        (root / "aug_s7" / "eval.json").unlink()   # missing seed
        r = judge_conclusive(root, five)
        assert r["final"] == "INTEGRITY_RED" and not r["conclusive"], r
        assert r["loo"] == {}, r

    print("gate_sym_pilot selftest: 5 v1 controls + 6 v2 controls -> PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("evid_dir", nargs="?")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json-out", default=None)
    ap.add_argument("--seeds", default=None,
                    help="comma-separated train seeds, default 7,11,22,42,101")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.evid_dir:
        ap.error("need EVID_DIR")
    seeds = (tuple(int(x) for x in a.seeds.split(","))
             if a.seeds else DEFAULT_SEEDS)
    r = judge_conclusive(Path(a.evid_dir), seeds)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    return {"PASS": 0, "FAIL": 1, "INTEGRITY_RED": 3,
            "UNDETERMINED": 4}.get(r["final"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
