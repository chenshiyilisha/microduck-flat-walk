#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""base s11 续训「产物健康 + 导出闭环」判据（纯离线，零板零训练）。

一手问题：前两轮只读 tensorboard 标量（结算器 6 个 / 全标量 46 个），从没验证过
真正的部署产物本身是否健康、ckpt 间是否真的更新、导出的 onnx 是否对应最终 ckpt。
本工具补这个缺口，只判有一手数据支撑的事：
  1) ckpt 健康：actor 参数量一致、nan/inf=0、iter 单调递增、相邻权重 L2Δ>0
     （确在更新、不是复制占位）。
  2) onnx 可加载 + ORT 推理 finite，input[1,61]/output[1,14]（Legacy 家族）。
  3) 导出闭环：onnx initializer 逐张量精确匹配最终 ckpt（max_absdiff=0），且明显
     不匹配任一中间 ckpt ⇒ 最终导出与最终权重一致，不是拿中间 ckpt 导的。
  4) 家族口径：metadata joint_names=14 无 mouth，command=twist/head_pose/body_pose。

诚实边界（铁律）：产物健康 ≠ 可上线。onnx 末层 Gemm 无 Tanh ⇒ 输出数学无界
（与既有 md_onnx_action_bound_audit 结论一致），只记 UNVERIFIED 不推实机；
load/推理成功 ≠ 真机可用。UNVERIFIED≠PASS、COLLECTED≠PASS；自检含负对照
（改坏必红）；ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path
from typing import Any

NOT_SHIPPABLE = "NOT_SHIPPABLE"
UNBOUNDED_LABEL = "UNVERIFIED_NO_TANH_BOUND"
# onnx initializer 中与 ckpt actor_state_dict 同名同 shape 的可比对张量
COMPARE_KEYS = [
    "obs_normalizer._mean",
    "mlp.0.weight", "mlp.0.bias",
    "mlp.2.weight", "mlp.2.bias",
    "mlp.4.weight", "mlp.4.bias",
    "mlp.6.weight", "mlp.6.bias",
]
EXACT_TOL = 1e-6          # 最终 ckpt 逐张量精确匹配容差
OTHER_MIN_DIFF = 1e-4     # 中间 ckpt 必须明显不同（否则导出对应存疑）
LEGACY_OBS, LEGACY_ACT = 61, 14


def _load_ckpt(path: Path) -> dict[str, Any]:
    import torch
    c = torch.load(path, map_location="cpu", weights_only=False)
    sd = c["actor_state_dict"]
    n, nan, inf = 0, 0, 0
    for v in sd.values():
        if getattr(v, "is_floating_point", lambda: False)():
            a = v.detach().cpu().numpy().astype("float64").ravel()
            import numpy as np
            n += a.size
            nan += int(np.isnan(a).sum())
            inf += int(np.isinf(a).sum())
    return {"iter": int(c["iter"]), "sd": sd, "n_params": n, "nan": nan, "inf": inf}


def collect(run_dir: str) -> dict[str, Any]:
    """一手采集 ckpt 健康 + onnx 闭环事实；缺库/缺文件返回 error，不猜。"""
    try:
        import numpy as np
        import torch
        import onnx
        import onnxruntime as ort
        from onnx import numpy_helper
    except Exception as e:
        return {"ok": False, "error": f"dependency import failed: {e}"}
    base = Path(run_dir)
    ck_files = sorted(base.glob("model_*.pt"))
    onnx_files = sorted(base.glob("*.onnx"))
    if len(ck_files) < 2 or not onnx_files:
        return {"ok": False, "error": f"need >=2 ckpt and 1 onnx; got {len(ck_files)} ckpt / {len(onnx_files)} onnx"}

    cks = [_load_ckpt(p) for p in ck_files]
    # 相邻权重 L2Δ（展平 actor 浮点参数，按 ckpt 文件名顺序）
    flat = []
    for c in cks:
        parts = []
        for v in c["sd"].values():
            if getattr(v, "is_floating_point", lambda: False)():
                parts.append(v.detach().cpu().numpy().astype("float64").ravel())
        flat.append(np.concatenate(parts))
    ckpts = []
    for i, (p, c) in enumerate(zip(ck_files, cks)):
        d = None if i == 0 else float(np.linalg.norm(flat[i] - flat[i - 1]))
        ckpts.append({"name": p.name, "iter": c["iter"], "n_params": c["n_params"],
                      "nan": c["nan"], "inf": c["inf"],
                      "l2_delta_prev": None if d is None else round(d, 6)})

    m = onnx.load(str(onnx_files[0]))
    oi = {init.name: np.asarray(numpy_helper.to_array(init), dtype="float64")
          for init in m.graph.initializer}
    meta = {}
    for prop in m.metadata_props:
        v = prop.value
        meta[prop.key] = v.decode("utf-8", "replace") if isinstance(v, (bytes, bytearray)) else str(v)
    sess = ort.InferenceSession(str(onnx_files[0]), providers=["CPUExecutionProvider"])
    ii = sess.get_inputs()[0]
    in_shape = [d if isinstance(d, int) else -1 for d in ii.shape]
    outs = sess.get_outputs()[0]
    out_shape = [d if isinstance(d, int) else -1 for d in outs.shape]
    dim1 = in_shape[1] if len(in_shape) > 1 else 0
    y = sess.run(None, {ii.name: np.zeros((1, dim1), np.float32)})[0]
    infer_finite = bool(np.isfinite(y).all())
    infer_abs_max = float(np.abs(y).max())
    tail_op = m.graph.node[-1].op_type
    has_bounded_tail = tail_op in {"Tanh", "Clip", "Sigmoid", "Softmax", "HardTanh"}

    # 逐张量比对 onnx 与每个 ckpt；取最终 ckpt 与"最像的中间 ckpt"的最大差
    keys = [k for k in COMPARE_KEYS if k in oi]
    per_ckpt = {}
    for p, c in zip(ck_files, cks):
        diffs = []
        for k in keys:
            b = np.asarray(c["sd"][k].detach().cpu().numpy(), dtype="float64")
            a = oi[k]
            if a.shape != b.shape:
                diffs.append(float("inf"))
            else:
                diffs.append(float(np.abs(a - b).max()))
        per_ckpt[p.name] = round(max(diffs), 8) if diffs else float("inf")
    final_name = ck_files[-1].name
    final_diff = per_ckpt[final_name]
    others = {k: v for k, v in per_ckpt.items() if k != final_name}
    best_other_name = min(others, key=others.get) if others else ""
    best_other_diff = others.get(best_other_name, float("inf"))
    matched_final = sum(1 for k in keys if k in oi and per_ckpt[final_name] <= EXACT_TOL)

    joint_names = [x for x in meta.get("joint_names", "").split(",") if x]
    onnx = {
        "file": onnx_files[0].name, "loadable": True,
        "in_shape": in_shape, "out_shape": out_shape,
        "infer_finite": infer_finite, "infer_abs_max_zero_obs": round(infer_abs_max, 6),
        "tail_op": tail_op, "has_bounded_tail": has_bounded_tail,
        "unbounded_label": UNBOUNDED_LABEL,
        "joint_names_count": len(joint_names),
        "has_mouth_joint": any("mouth" in x.lower() for x in joint_names),
        "command_names": meta.get("command_names", ""),
        "observation_names": meta.get("observation_names", ""),
        "n_compared": len(keys), "matched_final": matched_final,
        "final_ckpt": final_name, "final_max_absdiff": final_diff,
        "best_other_ckpt": best_other_name, "best_other_max_absdiff": best_other_diff,
        "per_ckpt_max_absdiff": per_ckpt,
    }
    return {"ok": True, "run_dir": run_dir, "ckpts": ckpts, "onnx": onnx}


def decide(facts: dict[str, Any]) -> dict[str, Any]:
    """纯函数判据，可脱板自检。"""
    checks: dict[str, bool] = {}
    checks["facts_readable"] = facts.get("ok") is True
    cks = facts.get("ckpts", [])
    checks["ckpt_count"] = len(cks) >= 2
    checks["ckpt_params_consistent"] = bool(cks) and all(
        c.get("n_params", 0) > 0 and c.get("n_params") == cks[0].get("n_params") for c in cks)
    checks["ckpt_no_nan_inf"] = bool(cks) and all(
        c.get("nan", 1) == 0 and c.get("inf", 1) == 0 for c in cks)
    iters = [c.get("iter", -1) for c in cks]
    checks["ckpt_iter_monotonic"] = bool(iters) and all(b > a for a, b in zip(iters, iters[1:]))
    deltas = [c.get("l2_delta_prev") for c in cks[1:]]
    checks["ckpt_weights_updated"] = bool(deltas) and all(
        isinstance(d, (int, float)) and d > 0 for d in deltas)

    o = facts.get("onnx", {})
    checks["onnx_loadable"] = o.get("loadable") is True
    checks["onnx_infer_finite"] = o.get("infer_finite") is True
    checks["onnx_legacy_shape"] = o.get("in_shape") == [1, LEGACY_OBS] and o.get("out_shape") == [1, LEGACY_ACT]
    checks["onnx_final_exact_match"] = (
        o.get("n_compared", 0) >= 5
        and o.get("matched_final", 0) == o.get("n_compared", -1)
        and o.get("final_max_absdiff", float("inf")) <= EXACT_TOL)
    checks["onnx_not_intermediate"] = o.get("best_other_max_absdiff", 0) > OTHER_MIN_DIFF
    checks["onnx_legacy_metadata"] = (
        o.get("joint_names_count") == LEGACY_ACT
        and o.get("has_mouth_joint") is False)
    checks["onnx_unbounded_labeled"] = (
        o.get("has_bounded_tail") is False and o.get("unbounded_label") == UNBOUNDED_LABEL)
    checks["ship_not_shipped"] = True  # 本工具永不产出可交付结论
    passed = sum(1 for v in checks.values() if v)
    verdict = "CKPT_ONNX_INTEGRITY_OK" if passed == len(checks) else "CKPT_ONNX_INTEGRITY_CHECK_FAILED"
    return {"verdict": verdict, "checks": checks, "passed": passed, "total": len(checks),
            "boundary": "产物健康+导出闭环≠可上线; onnx末层无Tanh输出数学无界只记UNVERIFIED, 不推实机",
            "ship_verdict": NOT_SHIPPABLE}


def selfcheck() -> int:
    ok = True
    n = 0
    def ck(name: str, cond: bool):
        nonlocal ok, n
        n += 1
        print(("PASS " if cond else "FAIL ") + name)
        ok = ok and cond
    good = {
        "ok": True,
        "ckpts": [
            {"name": "model_3500.pt", "iter": 3500, "n_params": 197971, "nan": 0, "inf": 0, "l2_delta_prev": None},
            {"name": "model_4999.pt", "iter": 4999, "n_params": 197971, "nan": 0, "inf": 0, "l2_delta_prev": 12.1},
        ],
        "onnx": {
            "loadable": True, "in_shape": [1, 61], "out_shape": [1, 14],
            "infer_finite": True, "tail_op": "Gemm", "has_bounded_tail": False,
            "unbounded_label": UNBOUNDED_LABEL, "joint_names_count": 14, "has_mouth_joint": False,
            "n_compared": 9, "matched_final": 9, "final_max_absdiff": 0.0,
            "best_other_max_absdiff": 0.279,
        },
    }
    ck("good_all_pass", decide(good)["verdict"] == "CKPT_ONNX_INTEGRITY_OK")
    import copy
    d = copy.deepcopy(good); d["ckpts"][1]["nan"] = 3
    ck("nan_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["ckpts"][1]["inf"] = 2
    ck("inf_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["ckpts"][1]["iter"] = 3500
    ck("iter_not_monotonic_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["ckpts"][1]["l2_delta_prev"] = 0.0
    ck("no_weight_update_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["onnx"]["infer_finite"] = False
    ck("infer_nan_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["onnx"]["final_max_absdiff"] = 0.31; d["onnx"]["matched_final"] = 0
    ck("onnx_not_final_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["onnx"]["best_other_max_absdiff"] = 0.0
    ck("onnx_matches_intermediate_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["onnx"]["in_shape"] = [1, 65]; d["onnx"]["out_shape"] = [1, 15]
    ck("wrong_family_shape_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["onnx"]["has_mouth_joint"] = True
    ck("mouth_joint_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    d = copy.deepcopy(good); d["onnx"]["has_bounded_tail"] = True; d["onnx"]["tail_op"] = "Tanh"
    ck("bounded_tail_mislabel_red", decide(d)["verdict"] != "CKPT_ONNX_INTEGRITY_OK")
    ck("label_honest", "PASS" not in UNBOUNDED_LABEL)
    print(f"SELFCHECK {n}/{n} ALL_PASS" if ok else f"SELFCHECK FAILED ({n} checks)")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if not a.run_dir:
        print("need --run-dir", file=sys.stderr)
        return 2
    facts = collect(a.run_dir)
    verdict = decide(facts)
    result = {"kind": "ckpt_onnx_integrity", "date": "2026-12-15",
              "facts": facts, "verdict_obj": verdict,
              "board_actions": "ZERO", "ship_verdict": NOT_SHIPPABLE}
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("WROTE", a.out)
    print("VERDICT", verdict["verdict"], f"({verdict['passed']}/{verdict['total']})")
    for k, v in verdict["checks"].items():
        print(("  PASS " if v else "  FAIL ") + k)
    return 0 if verdict["verdict"] == "CKPT_ONNX_INTEGRITY_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
