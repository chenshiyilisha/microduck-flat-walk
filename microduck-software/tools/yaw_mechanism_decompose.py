#!/usr/bin/env python3
"""err_yaw 机制分解：摆动幅度(oscillation) vs 净转向(net drift)。

背景（一手，velocity_command.py:70 / gate_p3_yaw.py:53-66）:
  error_vel_yaw = mean_t |cmd_wz - w_z| ; cmd_wz=0 -> E|w_z|  （瞬时摆动幅度）
  wz_mean       = E_t[w_z]                                   （带符号净转向）
  yaw_drift     = (yaw_end - yaw_start)/T                    （净漂移, 正负抵消）
  Jensen: E|w| >= |E[w]|  =>  分解 osc_abs = err_yaw - |wz_mean| >= 0

分解出的两个量:
  drift_share = |wz_mean| / err_yaw   净转向占 err_yaw 的比例 [0,1]
  osc_share   = 1 - drift_share        摆动占 err_yaw 的比例

关键问题（本 Tool 要回答的）:
  gate_sym_pilot 的 S1 用 err_yaw 的跨 seed CV 判"对称性改善"。
  但 err_yaw 混了摆动+转向两种物理机制。若 aug 与 ctl 的机制构成不同，
  CV 比就是在拿苹果比橘子。本 Tool 做敏感性:把 S1 输入从 err_yaw 换成
  osc_abs，看 verdict 是否翻转——翻则证明 S1 判据存在指标混淆。

严格边界:
  - 只读 eval.json + 复用 gate_sym_pilot.judge，不改冻结的 v2 判据任何阈值
  - 敏感性替换只写在临时目录，绝不写回真实证据
  - 不占 GPU、不读 robotd 部署档、不作整机签收
  - ship_verdict=NOT_SHIPPABLE
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from statistics import mean, pstdev

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate_sym_pilot as G  # noqa: E402

SEEDS = (7, 11, 22, 42, 101)
METRIC_KEYS = ("err_yaw", "abs_wz_mean", "osc_abs", "drift_share",
               "osc_share", "drift_deg_s", "signed_deg_s", "frac_same_sign")


def decompose(j: dict) -> dict:
    """从一份 eval.json 分解出摆动/转向两类成分。"""
    om = j.get("official_metrics", {})
    sp = j.get("speed", {})
    hd = j.get("heading", {})
    ey = float(om.get("error_vel_yaw", 0.0))          # E|w|  rad/s
    wz = float(sp.get("wz_mean", 0.0))                # E[w]  rad/s
    abs_wz = abs(wz)
    # Jensen 保证 ey >= abs_wz；浮点/口径微差 clamp 到 >=0
    osc = max(0.0, ey - abs_wz)
    if ey > 1e-9:
        drift_share = min(1.0, abs_wz / ey)
        osc_share = max(0.0, 1.0 - drift_share)
    else:
        drift_share = osc_share = 0.0
    return {
        "err_yaw": ey,
        "wz_mean": wz,
        "abs_wz_mean": abs_wz,
        "osc_abs": osc,
        "drift_share": drift_share,
        "osc_share": osc_share,
        "drift_deg_s": float(hd.get("yaw_drift_deg_s", 0.0)),
        "signed_deg_s": float(hd.get("yaw_drift_signed_deg_s_mean", 0.0)),
        "sem_deg_s": float(hd.get("yaw_drift_signed_deg_s_sem", 0.0)),
        "frac_same_sign": float(hd.get("frac_same_sign", 0.0)),
    }


def _stats(vals: list[float]) -> dict:
    m = mean(vals) if vals else 0.0
    return {
        "mean": round(m, 6),
        "pstdev": round(pstdev(vals), 6) if len(vals) > 1 else 0.0,
        "cv_pct": round(pstdev(vals) / m * 100.0, 4) if m > 1e-12 and len(vals) > 1 else None,
    }


def analyze(root: Path, seeds: tuple[int, ...] = SEEDS) -> dict:
    """按臂汇总分解量；每臂逐 seed 的分解 + 跨 seed mean/CV。"""
    out: dict = {"seeds": list(seeds), "arms": {}, "note":
                 "README: err_yaw=E|w| (oscillation); osc_abs=err_yaw-|wz_mean|; "
                 "drift_share=|wz_mean|/err_yaw. ONLY diagnosis, v2 gate unchanged."}
    for arm in ("aug", "ctl"):
        per: dict[str, dict] = {}
        for s in seeds:
            p = root / f"{arm}_s{s}" / "eval.json"
            if p.is_file():
                per[str(s)] = decompose(json.loads(p.read_text(encoding="utf-8")))
        agg = {"n": len(per), "per_seed": per, "stats": {}}
        for k in METRIC_KEYS:
            vals = [d[k] for d in per.values()]
            if vals:
                agg["stats"][k] = _stats(vals)
        out["arms"][arm] = agg
    return out


def substitute_judge(root: Path, seeds: tuple[int, ...], tmp: Path,
                     transform) -> dict:
    """把每份 eval 的 error_vel_yaw 换成 transform(decompose) 后跑冻结 v2 judge。

    只写 tmp，不碰 root。用于敏感性:若换 osc_abs 后 verdict 翻转,
    证明 S1 的 err_yaw CV 判据对"摆动 vs 转向"的指标选择敏感。
    """
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for arm in ("aug", "ctl"):
        for s in seeds:
            src = root / f"{arm}_s{s}" / "eval.json"
            if not src.is_file():
                continue
            j = json.loads(src.read_text(encoding="utf-8"))
            j["official_metrics"]["error_vel_yaw"] = transform(decompose(j))
            d = tmp / f"{arm}_s{s}"
            d.mkdir(parents=True)
            (d / "eval.json").write_text(json.dumps(j), encoding="utf-8")
    return G.judge(tmp, seeds)


def sensitivity(root: Path, seeds: tuple[int, ...]) -> dict:
    """三种 err_yaw 输入下的 verdict: 原值 / 摆动幅度 / 净转向。"""
    out: dict = {"seeds": list(seeds), "note":
                 "SENSITIVITY ONLY — substitute written to temp, v2 gate unchanged."}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td) / "sub"
        out["original_err_yaw"] = G.judge(root, seeds)["verdict"]
        out["osc_abs"] = substitute_judge(
            root, seeds, tmp, lambda d: d["osc_abs"])["verdict"]
        out["abs_wz_mean"] = substitute_judge(
            root, seeds, tmp, lambda d: d["abs_wz_mean"])["verdict"]
    out["flips"] = {
        "osc_abs_vs_original": out["osc_abs"] != out["original_err_yaw"],
        "abs_wz_vs_original": out["abs_wz_mean"] != out["original_err_yaw"],
    }
    return out


def _v(j: dict) -> dict:
    return {"official_metrics": {"error_vel_yaw": float(j["err_yaw"])},
            "speed": {"wz_mean": float(j["wz_mean"])},
            "heading": {"yaw_drift_deg_s": float(j["drift_deg_s"]),
                        "yaw_drift_signed_deg_s_mean": float(j["signed_deg_s"]),
                        "yaw_drift_signed_deg_s_sem": float(j["sem_deg_s"]),
                        "frac_same_sign": float(j["frac_same_sign"])}}


def selftest() -> int:
    """用正式 gate 的 make_fixture 补 yaw 字段；验证分解恒等式与负对照。"""
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "scn"
        G.make_fixture(root, 5.0, 20.0, (11, 22, 42))
        # 给每份 fixture eval 加可控 yaw 字段(逐字段更新,保留 speed.vx_mean 等 gate 需要的键)
        for arm in ("aug", "ctl"):
            for s in (11, 22, 42):
                p = root / f"{arm}_s{s}" / "eval.json"
                j = json.loads(p.read_text(encoding="utf-8"))
                j.setdefault("speed", {})["wz_mean"] = 0.1
                j.setdefault("heading", {}).update({
                    "yaw_drift_deg_s": 6.0, "yaw_drift_signed_deg_s_mean": 2.0,
                    "yaw_drift_signed_deg_s_sem": 1.0, "frac_same_sign": 0.6})
                j.setdefault("official_metrics", {})["error_vel_yaw"] = 0.5
                p.write_text(json.dumps(j), encoding="utf-8")

        # 1) Jensen 恒等式: err_yaw=0.5 wz=0.1 -> osc=0.4 drift_share=0.2
        d = decompose(_v({"err_yaw": 0.5, "wz_mean": 0.1, "drift_deg_s": 6.0,
                          "signed_deg_s": 2.0, "sem_deg_s": 1.0, "frac_same_sign": 0.6}))
        assert abs(d["osc_abs"] - 0.4) < 1e-9, d
        assert abs(d["drift_share"] - 0.2) < 1e-9, d
        assert abs(d["osc_share"] - 0.8) < 1e-9, d

        # 2) 纯摆动: wz=0 -> osc_share=1 (摆动占全部)
        d0 = decompose(_v({"err_yaw": 0.5, "wz_mean": 0.0, "drift_deg_s": 0.0,
                           "signed_deg_s": 0.0, "sem_deg_s": 0.0, "frac_same_sign": 0.5}))
        assert d0["osc_share"] == 1.0 and d0["drift_share"] == 0.0, d0

        # 3) 纯转向: |wz|=err_yaw -> osc_share=0 (无摆动)
        d1 = decompose(_v({"err_yaw": 0.5, "wz_mean": 0.5, "drift_deg_s": 30.0,
                           "signed_deg_s": 28.0, "sem_deg_s": 1.0, "frac_same_sign": 1.0}))
        assert d1["osc_share"] == 0.0 and d1["drift_share"] == 1.0, d1

        # 4) 负对照(恒真缺陷): 若把 drift_share 写死恒 0, 分解必须被抓红。
        #    做法:构造 wz=0.4 但 drift_share 硬编码 0 的假分解,与 decompose 结果不等。
        fake = 0.0
        real = decompose(_v({"err_yaw": 0.5, "wz_mean": 0.4, "drift_deg_s": 20.0,
                             "signed_deg_s": 18.0, "sem_deg_s": 1.0, "frac_same_sign": 0.9}))
        assert abs(real["drift_share"] - fake) > 0.5, real

        # 5) 敏感性替换必须只写 temp、不改 root:替换后原 eval err_yaw 不变
        before = json.loads((root / "aug_s11" / "eval.json").read_text())["official_metrics"]["error_vel_yaw"]
        with tempfile.TemporaryDirectory() as td2:
            substitute_judge(root, (11, 22, 42), Path(td2) / "s", lambda d: d["osc_abs"])
        after = json.loads((root / "aug_s11" / "eval.json").read_text())["official_metrics"]["error_vel_yaw"]
        assert before == after == 0.5, (before, after)

    print("yaw_mechanism_decompose selftest: 5 controls -> PASS")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", help="证据目录(含 aug_s*/eval.json 与 ctl_s*/eval.json)")
    ap.add_argument("--seeds", default=",".join(map(str, SEEDS)))
    ap.add_argument("--out", help="JSON 输出路径")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.root or not a.out:
        ap.error("need --root and --out (or --selftest)")
    seeds = tuple(int(x) for x in a.seeds.split(","))
    root = Path(a.root)
    result = {
        "analysis": analyze(root, seeds),
        "sensitivity": sensitivity(root, seeds),
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(f"wrote {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
