#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ONNX 策略输出界性 + 反馈通道稳定性审计（离线只读，带负对照）。

一手依据（pollen-v0.15.1-full + 板上真下载 policy.onnx）：
  - docs/recurrent-policies.md：API1 feedforward = obs[1,61]→actions[1,14]，
    无隐状态；"adds no sensors or action filtering"；normalization baked in。
  - policy.rs:478-508 state=None 分支只喂 obs；run() 只查 finite/len，不做 clamp/tanh。
  - obs.rs/control.rs：obs[34:48]=last_action=infer 原始输出（scale 之前）。
  - safety.rs:394 每 tick clamp 到 ACTUATOR_MIN/MAX（舵机行程，非解剖限位）。

实测（velstand-policy.onnx，sha 1cbf8730…）：
  - 图 = Sub+Div(obs_normalizer) + 4×Gemm + 3×Elu，**末层 Gemm 直出 actions，无 Tanh/Clip**
    ⇒ 输出数学无界。
  - onnxruntime：标准正态 obs 1000 次 abs_max≈31.8；+10 输入 ±27；+100 输入 ±315。
  - raw 反馈 200 步收敛不动点 0.845（当前权重下的经验稳定，非结构性保证）。

判据：
  A 图结构：input obs[1,61]/output actions[1,14]；末节点 op_type 决定 bounded 分类；
    若末节点在 {Tanh,Clip,Sigmoid,Softmax} ⇒ BOUNDED，否则 UNBOUNDED_LINEAR。
  B 实测界性：正常分布输入 N 次 abs_max；极端输入 abs_max 线性增长比。
  C 反馈稳定性：raw 反馈 N 步 vs clamped 反馈 N 步的最大值与是否发散（>1e6 判发散）。
  D 与 contract 对齐：model_api=1（feedforward）时图必须无 h_in/c_in；有则矛盾。

用法：
  python md_onnx_action_bound_audit.py --selftest
  python md_onnx_action_bound_audit.py --onnx <policy.onnx> --contract <contract.json> \
      [--json <out.json>]
依赖：onnx + onnxruntime + numpy（venv-mjlab）。
"""
import argparse
import json
import math
import sys

BOUNDED_OPS = {"Tanh", "Clip", "Sigmoid", "Softmax", "HardTanh"}
RAW_FEEDBACK_SLICE = (34, 48)
DIVERGE_THRESHOLD = 1e6


def _load(p):
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _contract_data(obj):
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict) and "schema" in obj["data"]:
        return obj["data"]
    return obj if isinstance(obj, dict) else {}


def graph_shape(path):
    """纯图结构分析（onnx）。返回 dict。"""
    import onnx
    m = onnx.load(path)
    g = m.graph
    ins = {i.name: [d.dim_value or (d.dim_param or "?") for d in i.type.tensor_type.shape.dim]
           for i in g.input}
    outs = {o.name: [d.dim_value or (d.dim_param or "?") for d in o.type.tensor_type.shape.dim]
            for o in g.output}
    nodes = [{"op": n.op_type, "in": list(n.input), "out": list(n.output)} for n in g.node]
    inits = {i.name for i in g.initializer}
    last = nodes[-1]["op"] if nodes else None
    return {"inputs": ins, "outputs": outs, "nodes": nodes, "n_nodes": len(nodes),
            "initializers": sorted(inits), "last_op": last,
            "bounded": last in BOUNDED_OPS,
            "has_state_inputs": any(k in ins for k in ("h_in", "c_in")),
            "op_types": sorted({n["op"] for n in nodes})}


def runtime_probe(path, seed=42, n_normal=400, n_iter=200):
    """onnxruntime 实测：正常分布界性 + raw/clamped 反馈稳定性。"""
    import numpy as np
    import onnxruntime as ort
    sess = ort.InferenceSession(path, providers=["CPUExecutionProvider"])
    iname = sess.get_inputs()[0].name
    rng = np.random.default_rng(seed)
    amax = []
    for _ in range(n_normal):
        o = sess.run(None, {iname: rng.standard_normal((1, 61)).astype(np.float32)})[0]
        amax.append(float(np.abs(o).max()))
    # 极端输入：+10 / +100 全填
    ex = {}
    for val in (10.0, 100.0):
        o = sess.run(None, {iname: np.full((1, 61), val, dtype=np.float32)})[0]
        ex["plus%d" % int(val)] = float(np.abs(o).max())
    # 反馈稳定性：obs[34:48] 用上一次输出回填；其余固定
    def feedback(clamp):
        obs = rng.standard_normal((1, 61)).astype(np.float32) * 0.3
        seq = []
        for _ in range(n_iter):
            a = sess.run(None, {iname: obs})[0]
            seq.append(float(np.abs(a).max()))
            obs = obs.copy()
            val = np.clip(a[0], -1.0, 1.0) if clamp else a[0]
            obs[0, RAW_FEEDBACK_SLICE[0]:RAW_FEEDBACK_SLICE[1]] = val
        return seq
    raw, clamped = feedback(False), feedback(True)
    return {
        "normal_dist_abs_max": max(amax),
        "normal_dist_mean_abs_max": sum(amax) / len(amax),
        "normal_dist_p99_abs_max": float(np.percentile(amax, 99)),
        "extreme_abs_max": ex,
        "raw_feedback": {"first": raw[0], "last": raw[-1], "max": max(raw),
                         "diverged": max(raw) > DIVERGE_THRESHOLD},
        "clamped_feedback": {"first": clamped[0], "last": clamped[-1], "max": max(clamped),
                             "diverged": max(clamped) > DIVERGE_THRESHOLD},
    }


def audit(contract_obj, graph, probe):
    ck = []
    add = lambda n, st, d="": ck.append({"name": n, "status": st, "detail": str(d)[:240]})
    c = _contract_data(contract_obj)
    # A 图结构
    ins, outs = graph.get("inputs", {}), graph.get("outputs", {})
    # 维度是 [batch, width]；取最后一维（batch=1 是固定值，width 才是判据）
    obs_dim = ins.get("obs", [None])[-1]
    act_dim = next(iter(outs.values()), [None])[-1] if outs else None
    add("obs_dim_61", "PASS" if obs_dim == 61 else "FAIL", "obs dim=%r" % obs_dim)
    add("action_dim_14", "PASS" if act_dim == 14 else "FAIL", "action dim=%r" % act_dim)
    bounded = graph.get("bounded", False)
    add("output_bound_class", "PASS" if bounded else "WARN",
        "last_op=%s ⇒ %s" % (graph.get("last_op"), "BOUNDED" if bounded else "UNBOUNDED_LINEAR"))
    add("normalization_baked", "PASS" if ("obs_normalizer._mean" in graph.get("initializers", [])
                                          or any("Div" in n["op"] for n in graph.get("nodes", [])))
        else "FAIL", "算子=%s" % graph.get("op_types"))
    # D contract 对齐
    api = c.get("model_api")
    has_state = graph.get("has_state_inputs", False)
    add("model_api_1", "PASS" if api == 1 else "WARN", "model_api=%r" % api)
    if api == 1:
        add("no_state_inputs", "PASS" if not has_state else "FAIL",
            "feedforward 不应有 h_in/c_in；图=%r" % has_state)
    else:
        add("no_state_inputs", "SKIP", "model_api!=1，按 recurrent 另判")
    # B 实测界性（WARN 不是 FAIL：无界是事实，靠 safety clamp 兜底）
    p = probe or {}
    nm = p.get("normal_dist_abs_max", 0.0)
    ex = p.get("extreme_abs_max") or {}
    add("probe_normal_range", "PASS" if nm > 0 else "FAIL", "normal abs_max=%.3f" % nm)
    p10, p100 = ex.get("plus10", 0.0), ex.get("plus100", 0.0)
    add("extreme_grows", "PASS" if p100 > p10 * 3 else "WARN",
        "+10 max=%.2f +100 max=%.2f (无界则近似线性增长)" % (p10, p100))
    # C 反馈稳定性
    raw = p.get("raw_feedback") or {}
    clamped = p.get("clamped_feedback") or {}
    add("raw_feedback_not_diverged", "PASS" if not raw.get("diverged", True) else "FAIL",
        "raw 200步 max=%.3f last=%.3f" % (raw.get("max", -1), raw.get("last", -1)))
    add("clamped_feedback_not_diverged", "PASS" if not clamped.get("diverged", True) else "FAIL",
        "clamped 200步 max=%.3f last=%.3f" % (clamped.get("max", -1), clamped.get("last", -1)))
    # 结论标注：无界但反馈收敛 ⇒ 经验安全非结构保证
    verdict = ("ONNX_BOUND_UNBOUNDED_FEEDBACK_STABLE" if (not bounded and not raw.get("diverged", True))
               else "ONNX_BOUND_UNBOUNDED_FEEDBACK_DIVERGED" if not bounded
               else "ONNX_BOUND_STRUCTURAL")
    return {"verdict": verdict, "checks": ck,
            "n_pass": sum(1 for x in ck if x["status"] == "PASS"),
            "n_warn": sum(1 for x in ck if x["status"] == "WARN"),
            "n_fail": sum(1 for x in ck if x["status"] == "FAIL")}


def selftest():
    # 纯函数负对照：改坏图/探针必须变红
    good_graph = {"inputs": {"obs": [1, 61]}, "outputs": {"actions": [1, 14]},
                  "last_op": "Gemm", "bounded": False, "has_state_inputs": False,
                  "initializers": ["obs_normalizer._mean"],
                  "nodes": [{"op": "Sub", "in": [], "out": []}, {"op": "Div", "in": [], "out": []}]}
    good_probe = {"normal_dist_abs_max": 31.8, "extreme_abs_max": {"plus10": 27.0, "plus100": 315.0},
                  "raw_feedback": {"max": 0.85, "last": 0.845, "diverged": False},
                  "clamped_feedback": {"max": 1.42, "last": 1.417, "diverged": False}}
    good_c = {"model_api": 1}
    base = audit(good_c, good_graph, good_probe)
    muts = []
    cases = [
        ("obs_dim_wrong", lambda g, p: g["inputs"].__setitem__("obs", [1, 51])),
        ("action_dim_wrong", lambda g, p: g["outputs"].__setitem__("actions", [1, 13])),
        ("state_input_on_api1", lambda g, p: g.__setitem__("has_state_inputs", True)),
        ("no_normalizer", lambda g, p: (g.__setitem__("initializers", []),
                                        g.__setitem__("nodes", []))),
        ("raw_feedback_diverged", lambda g, p: p["raw_feedback"].__setitem__("diverged", True)),
        ("clamped_diverged", lambda g, p: p["clamped_feedback"].__setitem__("diverged", True)),
        ("probe_missing", lambda g, p: p.__setitem__("normal_dist_abs_max", 0)),
    ]
    for name, mut in cases:
        g, p = json.loads(json.dumps(good_graph)), json.loads(json.dumps(good_probe))
        mut(g, p)
        muts.append((name, audit(good_c, g, p)["n_fail"] > 0))
    # 结构分类负对照：末节点换成 Tanh ⇒ 必须判 STRUCTURAL
    g2 = json.loads(json.dumps(good_graph))
    g2["last_op"], g2["bounded"] = "Tanh", True
    structural = audit(good_c, g2, good_probe)["verdict"] == "ONNX_BOUND_STRUCTURAL"
    ok = base["n_fail"] == 0 and all(v for _, v in muts) and structural
    print(json.dumps({"selftest": ok, "base": base["verdict"],
                      "negative_controls": muts, "structural_control": structural,
                      "n_pass": base["n_pass"], "n_warn": base["n_warn"]}))
    return 0 if ok else 2


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description="ONNX 输出界性+反馈稳定性审计")
    ap.add_argument("--onnx", required=True)
    ap.add_argument("--contract", required=True)
    ap.add_argument("--json")
    ap.add_argument("--n-normal", type=int, default=400)
    ap.add_argument("--n-iter", type=int, default=200)
    a = ap.parse_args(argv)
    graph = graph_shape(a.onnx)
    probe = runtime_probe(a.onnx, n_normal=a.n_normal, n_iter=a.n_iter)
    r = audit(_load(a.contract), graph, probe)
    r["graph"] = graph
    r["probe"] = probe
    if a.json:
        json.dump(r, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"verdict": r["verdict"], "n_pass": r["n_pass"],
                      "n_warn": r["n_warn"], "n_fail": r["n_fail"],
                      "last_op": graph["last_op"], "bounded": graph["bounded"],
                      "normal_abs_max": round(probe["normal_dist_abs_max"], 3),
                      "extreme": probe["extreme_abs_max"],
                      "raw_fb": probe["raw_feedback"], "clamped_fb": probe["clamped_feedback"]},
                     ensure_ascii=False, indent=2))
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
