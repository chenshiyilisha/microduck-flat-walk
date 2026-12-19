"""预注册判决：对称数据增强是否「降低 seed 方差且不退化性能」。

不是提增益门。ICRA 2024 双侧对称增强的收益是**样本效率 / 跨 seed 稳健**，
不是执行器天花板。所以判据是两轴：

  S1 方差下降   CV(augmented) < CV(control)   —— 目标轴
  S2 性能不退化 aug.vx >= 0.95×ctl.vx 且 aug.err_xy <= 1.05×ctl.err_xy
  S3 完整性     每臂恰好 3 个不同 train seed；plant 一致；两臂 eval 数据不可同一份

为什么方差用 CV 而不是绝对 range：项目记忆「读数方差」一节给出 err_xy CV 0.69%、
vx CV 1.75%（低 CV、可判），而位移类 CV 31%（不可判）。本门只用 vx/err_xy/err_yaw
三个低 CV 量，绝不拿 started/dy 这类高 CV 量当判据。

为什么 CONTROL 臂必须来自本试点的 from-zero run：上轮的 p8ctl_030 是带 heading
历史的 checkpoint，与「同配方只切对称开关」不等价，拿它当对照会混淆变量。
本脚本只接受成对的 aug/ctl 目录（各自 3 seed）。

机械护栏（不许自证）：
  * 每臂 seed 集合必须 == {11,22,42} 否则 INCOMPLETE（退出 2）
  * 两臂文件 sha 集合不得重合（同一份 eval 当两臂 = 自证，INTEGRITY 红，退出 3）
  * plant 指纹必须全 6 份一致

用法：
  python tools/gate_sym_pilot.py EVID_DIR              # EVID_DIR 含 aug_s*/ctl_s*/
  python tools/gate_sym_pilot.py --selftest

退出码：0 = 全过 / 1 = 有门红 / 2 = 不完整 / 3 = 完整性红
"""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics as st
import sys
import tempfile
from pathlib import Path

SEEDS = (11, 22, 42)
METRICS = ("vx", "err_xy", "err_yaw")
# 预注册倍数（只含"要求"，不含测量值）
TH = {
    "cv_ratio_max": 0.95,   # aug CV <= 0.95 × ctl CV 才算方差下降
    "vx_floor": 0.95,       # aug vx >= 0.95 × ctl vx
    "err_xy_ceil": 1.05,    # aug err_xy <= 1.05 × ctl err_xy
    "cv_min_pct": 0.3,      # 低于此 CV 视为数值噪声，方差门不适用
}


def sha16(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16]


def load_arm(evid: Path, arm: str) -> dict:
    """Load one arm's 3 eval JSONs; return per-metric values + CV + integrity."""
    out: dict = {"arm": arm, "files": {}, "plant": set(), "seeds": []}
    for seed in SEEDS:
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
    return out


def judge(evid: Path) -> dict:
    aug = load_arm(evid, "aug")
    ctl = load_arm(evid, "ctl")
    gates: dict[str, bool] = {}

    # S3 integrity
    complete = (set(aug["seeds"]) == set(SEEDS) and set(ctl["seeds"]) == set(SEEDS))
    disjoint = not (set(aug["files"].values()) & set(ctl["files"].values()))
    plants = aug["plant"] | ctl["plant"]
    plant_ok = len(plants) == 1
    gates["S3_complete"] = complete
    gates["S3_disjoint"] = disjoint
    gates["S3_plant"] = plant_ok
    if not all((complete, disjoint, plant_ok)):
        def _view(a: dict) -> dict:
            return {k: (sorted(v) if isinstance(v, set) else v) for k, v in a.items()}
        return {"verdict": "INTEGRITY_RED", "gates": gates,
                "aug": _view(aug), "ctl": _view(ctl),
                "reason": "incomplete/disjoint/plant mismatch"}

    # S1 variance reduction (only on metrics with meaningful baseline CV)
    s1_detail = {}
    for m in METRICS:
        a_cv, c_cv = aug[f"{m}_cv_pct"], ctl[f"{m}_cv_pct"]
        applicable = c_cv >= TH["cv_min_pct"]
        passed = (a_cv <= TH["cv_ratio_max"] * c_cv) if applicable else None
        s1_detail[m] = {"aug_cv_pct": round(a_cv, 3), "ctl_cv_pct": round(c_cv, 3),
                        "applicable": applicable, "passed": passed}
    gates["S1_variance"] = all(
        d["passed"] is not False for d in s1_detail.values())
    # require at least one applicable metric to actually reduce variance
    gates["S1_at_least_one"] = any(
        d["passed"] is True for d in s1_detail.values())

    # S2 no-regression
    gates["S2_vx"] = aug["vx_mean"] >= TH["vx_floor"] * ctl["vx_mean"]
    gates["S2_err_xy"] = aug["err_xy_mean"] <= TH["err_xy_ceil"] * ctl["err_xy_mean"]

    passed = all(gates.values())

    def arm_view(a: dict) -> dict:
        # plant is a set of fingerprints -> list for JSON serialization.
        return {k: (sorted(v) if isinstance(v, set) else v) for k, v in a.items()}

    return {
        "verdict": "PASS" if passed else "FAIL",
        "gates": gates, "S1_detail": s1_detail,
        "aug": arm_view(aug), "ctl": arm_view(ctl),
        "means": {m: {"aug": aug[f"{m}_mean"], "ctl": ctl[f"{m}_mean"]} for m in METRICS},
        "thresholds": TH,
    }


def make_fixture(root: Path, cv_aug: float, cv_ctl: float) -> None:
    """Build 6 synthetic eval.json with controlled CV for selftest."""
    import math
    for arm, cv, base in (("aug", cv_aug, 0.23), ("ctl", cv_ctl, 0.22)):
        # Three points base-d, base, base+d give pstdev = d*sqrt(2/3), so to
        # hit CV=x% exactly: d = base*(x/100)*sqrt(3/2).
        d_amp = base * (cv / 100.0) * math.sqrt(3.0 / 2.0)
        for i, seed in enumerate(SEEDS):  # SEEDS=(11,22,42) -> -d,0,+d
            d = root / f"{arm}_s{seed}"
            d.mkdir(parents=True, exist_ok=True)
            val = base + (i - 1) * d_amp
            (d / "eval.json").write_text(json.dumps({
                "plant": {"kp_fw": 8.0},
                "speed": {"vx_mean": val},
                "official_metrics": {"error_vel_xy": val,
                                     "error_vel_yaw": val},
            }), encoding="utf-8")


def selftest() -> int:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # Positive: aug CV much lower than ctl, no regression.
        make_fixture(root, cv_aug=5.0, cv_ctl=20.0)
        r = judge(root)
        assert r["verdict"] == "PASS", r
        # Negative 1: aug CV HIGHER than ctl => S1 must fail.
        make_fixture(root, cv_aug=30.0, cv_ctl=10.0)
        r = judge(root)
        assert r["verdict"] == "FAIL" and not r["gates"]["S1_variance"], r
        # Negative 2: variance down but vx regresses below floor.
        make_fixture(root, cv_aug=5.0, cv_ctl=20.0)
        d = root / "aug_s11" / "eval.json"
        obj = json.loads(d.read_text(encoding="utf-8"))
        obj["speed"]["vx_mean"] = 0.10  # << 0.95*ctl
        d.write_text(json.dumps(obj), encoding="utf-8")
        r = judge(root)
        assert r["verdict"] == "FAIL" and not r["gates"]["S2_vx"], r
        # Negative 3: same file used for both arms => integrity red.
        make_fixture(root, cv_aug=5.0, cv_ctl=20.0)
        src = (root / "aug_s11" / "eval.json").read_bytes()
        (root / "ctl_s11" / "eval.json").write_bytes(src)
        r = judge(root)
        assert r["verdict"] == "INTEGRITY_RED", r
        # Negative 4: only 2 seeds in aug => incomplete.
        make_fixture(root, cv_aug=5.0, cv_ctl=20.0)
        (root / "aug_s42" / "eval.json").unlink()
        r = judge(root)
        assert r["verdict"] == "INTEGRITY_RED", r
    print("gate_sym_pilot selftest: 1 positive + 4 negative controls -> PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("evid_dir", nargs="?")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.evid_dir:
        ap.error("need EVID_DIR")
    r = judge(Path(a.evid_dir))
    print(json.dumps(r, ensure_ascii=False, indent=2))
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    return {"PASS": 0, "FAIL": 1, "INTEGRITY_RED": 3}.get(r["verdict"], 1)


if __name__ == "__main__":
    raise SystemExit(main())
