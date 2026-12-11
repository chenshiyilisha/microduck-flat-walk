#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""官方 daemon ONNX load-gate 元数据契约判据（纯离线，零写板、零 intent）。

一手来源（2026-12-11 逐字查证，非转述）：
  - pollen-robotics/microduck@main  duck-control/src/policy.rs
        family_of() / check_matrix / metadata("layout") / MouthOwner(MouthOwner::METADATA_KEY)
  - pollen-robotics/microduck@main  duck-control/src/obs.rs
        Family::{Legacy,Mouth} / Family::layout() / Family::from_shape() / MouthOwner::parse()
  - pollen-robotics/microduck@main  duck-control/src/model.rs
        NUM_JOINTS=15 / MOUTH_INDEX=9 / DEFAULT_POSITION / MOUTH_CLOSED=-5deg / MOUTH_OPEN=30deg
  - pollen-robotics/microduck_rl@develop  src/mjlab_microduck/layout.py
        LAYOUT_NAME="mouth-v1" / OBS_LEN=65 / LEGACY_OBS_LEN=61 / MOUTH_OWNERS
  - pollen-robotics/microduck_rl@develop  src/mjlab_microduck/publish/manifest.py
        SHAPES=((65,15),(61,14)) / MODEL_API=3 / LEGACY_MODEL_API=1 / check_onnx()

要回答的问题：我方手上的 ONNX 策略，拿到 2026-12 新 daemon（读元数据版）上，
哪些会被 load-gate 接受、哪些会 fail loud？是否被"官方不读 metadata"的旧结论骗过？

关键事实（旧结论订正）：
  2026-11 的旧快照里 `policy.rs::open` 完全不读 metadata_props（本仓
  `verify_official_loader.py` 30/30 就是那条口径）；develop/main 新 daemon 已改成
  在 load 时读两类元数据并在不一致时 REFUSE：
    layout  : 非空且 != family.layout()  -> Shape error
    mouth   : 值无法 parse，或 policy 但 family 无 mouth 输出 -> Shape error
  缺失/空仍按宽度判（Absence is not evidence 的镜像：缺标签一律放行），
  所以 61->14 且无标签的 legacy 策略仍被新 daemon 接受。

判定分级（每条 check 一项）：
  FAMILY       形状属于 Legacy(61->14) / Mouth(65->15)；混合形状 REFUSE
  LAYOUT       layout 元数据与 family 期望一致或缺失；非空错配 REFUSE
  MOUTH        mouth 元数据可解析且与 family 能力相容
  SHAPE        rank=2 / batch in {1,-1} / float32（沿用 verify_official_loader 的静态口径）
  MANIFEST     model_api 与 obs 宽度一致（65->15 需 >=3；>3 REFUSE）

负对照（改坏必红）：混合形状 65->14、61->15；layout 非空错配；mouth 非法值；
policy owner 配 legacy 家族；model_api 越界/缺配。全部内置自检。

边界：纯静态（onnx 图 + metadata_props），不跑 ORT、不证明 open_warm 零观测推理成功；
不证明真机物理动作。load-gate 放行 != 可上线（ship_verdict 永远 NOT_SHIPPABLE）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PASS, FAIL, WARN, INFO = "PASS", "FAIL", "WARN", "INFO"

# 一手常量（见文件头来源；不是猜的）
FAMILIES = {
    "Legacy": {"obs": 61, "act": 14, "layout": "legacy", "has_mouth": False},
    "Mouth":  {"obs": 65, "act": 15, "layout": "mouth-v1", "has_mouth": True},
}
SHAPES = {(61, 14): "Legacy", (65, 15): "Mouth"}
MOUTH_OWNERS = ("robot", "policy")
MODEL_API_MAX = 3
MODEL_API_MOUTH = 3
MODEL_API_LEGACY = 1
FLOAT32 = 1


def parse_mouth(value):
    """MouthOwner::parse：''/'robot'->robot, 'policy'->policy, else None(REFUSE)."""
    v = (value or "").strip()
    if v in ("", "robot"):
        return "robot"
    if v == "policy":
        return "policy"
    return None


def family_of(obs, act):
    return SHAPES.get((obs, act))


def judge_graph(graph, layout=None, mouth=None, model_api=None, manifest_check=False):
    """按官方 load-gate 逐条判定一个 (shape, metadata) 组合。graph: dict with
    obs_shape tuple / act_shape tuple / rank / dtype / in_count / out_count / input_name."""
    checks = []

    def add(name, level, detail):
        checks.append({"name": name, "level": level, "detail": detail})

    obs_shape = graph.get("obs_shape", ())
    act_shape = graph.get("act_shape", ())
    obs = obs_shape[-1] if obs_shape else None
    act = act_shape[-1] if act_shape else None
    fam = family_of(obs, act) if obs is not None and act is not None else None

    # SHAPE: rank / batch / dtype / tensor count / input name（静态口径）
    if graph.get("rank") is None:
        add("shape_rank", WARN, "rank 未给（合成用例不计），真图必须 rank=2")
    elif graph["rank"] != 2:
        add("shape_rank", FAIL, "rank=%s，官方 check_matrix 要求 rank=2" % graph["rank"])
    else:
        add("shape_rank", PASS, "rank=2")
    batch = obs_shape[0] if obs_shape else None
    if batch is not None and batch not in (1, -1):
        add("shape_batch", FAIL, "batch=%s，须 1 或 -1" % batch)
    else:
        add("shape_batch", PASS, "batch=%s" % batch)
    if graph.get("dtype") is not None and graph["dtype"] != FLOAT32:
        add("shape_dtype", FAIL, "dtype=%s，须 float32(1)" % graph["dtype"])
    elif graph.get("dtype") is not None:
        add("shape_dtype", PASS, "float32")
    if graph.get("in_count") is not None and (graph["in_count"], graph.get("out_count")) != (1, 1):
        add("shape_io_count", FAIL, "io=(%s,%s)，须 (1,1)" % (graph["in_count"], graph.get("out_count")))
    elif graph.get("in_count") is not None:
        add("shape_io_count", PASS, "(1,1)")

    # FAMILY: 两宽度联合判，混合形状 REFUSE
    if fam is None:
        add("family", FAIL, "obs=%s act=%s 不属任何 family（合法: 61->14 / 65->15）" % (obs, act))
    else:
        add("family", PASS, "%s (obs=%d act=%d)" % (fam, obs, act))

    # LAYOUT: 非空且 != fam.layout() -> REFUSE；缺失/空按宽度判（放行）
    if fam is None:
        add("layout", WARN, "family 未定，layout 无法对照")
    else:
        expected = FAMILIES[fam]["layout"]
        if layout is None or layout == "":
            add("layout", PASS, "无 layout 标签，按宽度判为 %s（官方放行）" % expected)
        elif layout == expected:
            add("layout", PASS, "layout=%r 与 family %s 一致" % (layout, fam))
        else:
            add("layout", FAIL, "layout=%r，family %s 期望 %r -> daemon REFUSE" % (layout, fam, expected))

    # MOUTH: parse + 能力相容
    owner = parse_mouth(mouth)
    if owner is None:
        add("mouth", FAIL, "mouth=%r 无法解析（仅 ''/'robot'/'policy'）-> daemon REFUSE" % mouth)
    elif fam is None:
        add("mouth", WARN, "family 未定，mouth 能力无法对照（parse=%s）" % owner)
    elif owner == "policy" and not FAMILIES[fam]["has_mouth"]:
        add("mouth", FAIL, "mouth='policy' 但 %s 家族无 mouth 输出 -> daemon REFUSE" % fam)
    else:
        add("mouth", PASS, "mouth=%s 与 %s 家族相容" % (owner, fam))

    # MANIFEST: model_api 与宽度一致（可选，manifest 层非 ONNX 层）
    if manifest_check:
        if fam is None:
            add("model_api", WARN, "family 未定，model_api 无法对照")
        elif model_api is None:
            add("model_api", PASS, "无 model_api 声明（Absence is not evidence，按宽度判）")
        elif not isinstance(model_api, int) or model_api > MODEL_API_MAX:
            add("model_api", FAIL, "model_api=%s > %d -> manifest 校验 REFUSE" % (model_api, MODEL_API_MAX))
        elif fam == "Mouth" and model_api < MODEL_API_MOUTH:
            add("model_api", FAIL, "65->15 mouths 家族需 model_api>=%d，实为 %s" % (MODEL_API_MOUTH, model_api))
        else:
            add("model_api", PASS, "model_api=%s 与 %s 一致" % (model_api, fam))

    n_fail = sum(1 for c in checks if c["level"] == FAIL)
    verdict = "LOADGATE_ACCEPT" if n_fail == 0 else "LOADGATE_REFUSE"
    return {
        "verdict": verdict,
        "family": fam,
        "obs": obs,
        "act": act,
        "layout": layout,
        "mouth_raw": mouth,
        "mouth_parsed": parse_mouth(mouth),
        "model_api": model_api,
        "checks": checks,
        "n_checks": len(checks),
        "n_fail": n_fail,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "静态 load-gate 契约；不跑 ORT/open_warm，不证真机物理动作",
    }


def read_onnx(path):
    """读真 ONNX 的 shape + metadata_props；返回 (graph, layout, mouth)。"""
    import onnx
    m = onnx.load(str(path), load_external_data=False)
    g = m.graph
    initializers = {i.name for i in g.initializer}
    ins = [i for i in g.input if i.name not in initializers]
    if len(ins) != 1 or len(g.output) != 1:
        raise ValueError("io count (%d,%d) != (1,1)" % (len(ins), len(g.output)))

    def shape(v):
        d = v.type.tensor_type.shape.dim
        if not d:
            return ()
        return tuple(x.dim_value if x.HasField("dim_value") else -1 for x in d)

    md = {p.key: p.value for p in m.metadata_props}
    graph = {
        "obs_shape": shape(ins[0]),
        "act_shape": shape(g.output[0]),
        "rank": len(shape(ins[0])),
        "batch": shape(ins[0])[0] if shape(ins[0]) else None,
        "dtype": ins[0].type.tensor_type.elem_type,
        "in_count": len(ins),
        "out_count": len(g.output),
        "input_name": ins[0].name,
    }
    return graph, md.get("layout"), md.get("mouth")


def _base_graph(obs=61, act=14):
    return {
        "obs_shape": (1, obs), "act_shape": (1, act),
        "rank": 2, "batch": 1, "dtype": FLOAT32,
        "in_count": 1, "out_count": 1, "input_name": "obs",
    }


def selftest():
    res = []

    def run(ok, name):
        res.append((name, bool(ok)))

    # 正对照
    r = judge_graph(_base_graph(61, 14), layout=None, mouth=None)
    run(r["verdict"] == "LOADGATE_ACCEPT" and r["family"] == "Legacy", "pos_legacy_no_tag")
    r = judge_graph(_base_graph(61, 14), layout="legacy", mouth="robot")
    run(r["verdict"] == "LOADGATE_ACCEPT", "pos_legacy_explicit_tag")
    r = judge_graph(_base_graph(65, 15), layout="mouth-v1", mouth="policy")
    run(r["verdict"] == "LOADGATE_ACCEPT" and r["family"] == "Mouth", "pos_mouth_policy")
    r = judge_graph(_base_graph(65, 15), layout=None, mouth="robot")
    run(r["verdict"] == "LOADGATE_ACCEPT", "pos_mouth_no_tag_robot")

    # 负对照：混合形状
    for name, obs, act in [("neg_mixed_65_14", 65, 14), ("neg_mixed_61_15", 61, 15),
                            ("neg_wrong_56_14", 56, 14)]:
        r = judge_graph(_base_graph(obs, act))
        run(r["verdict"] == "LOADGATE_REFUSE" and
            any(c["name"] == "family" and c["level"] == FAIL for c in r["checks"]), name)

    # 负对照：layout 非空错配
    r = judge_graph(_base_graph(61, 14), layout="mouth-v1")
    run(r["verdict"] == "LOADGATE_REFUSE" and
        any(c["name"] == "layout" and c["level"] == FAIL for c in r["checks"]), "neg_layout_mismatch")
    r = judge_graph(_base_graph(65, 15), layout="legacy")
    run(any(c["name"] == "layout" and c["level"] == FAIL for c in r["checks"]), "neg_layout_legacy_on_mouth")

    # 负对照：mouth 非法 / policy 配 legacy
    r = judge_graph(_base_graph(61, 14), mouth="banana")
    run(any(c["name"] == "mouth" and c["level"] == FAIL for c in r["checks"]), "neg_mouth_unparseable")
    r = judge_graph(_base_graph(61, 14), mouth="policy")
    run(any(c["name"] == "mouth" and c["level"] == FAIL for c in r["checks"]), "neg_policy_on_legacy")

    # 负对照：manifest model_api
    r = judge_graph(_base_graph(65, 15), layout="mouth-v1", model_api=1, manifest_check=True)
    run(any(c["name"] == "model_api" and c["level"] == FAIL for c in r["checks"]), "neg_mouth_api_too_low")
    r = judge_graph(_base_graph(61, 14), model_api=9, manifest_check=True)
    run(any(c["name"] == "model_api" and c["level"] == FAIL for c in r["checks"]), "neg_api_overflow")
    r = judge_graph(_base_graph(61, 14), model_api=None, manifest_check=True)
    run(any(c["name"] == "model_api" and c["level"] == PASS for c in r["checks"]), "pos_api_absent_pass")

    # 负对照：shape rank/dtype
    bad = _base_graph(61, 14); bad["rank"] = 3; bad["obs_shape"] = (1, 1, 61)
    r = judge_graph(bad)
    run(any(c["name"] == "shape_rank" and c["level"] == FAIL for c in r["checks"]), "neg_rank3")
    bad = _base_graph(61, 14); bad["dtype"] = 11  # float64
    r = judge_graph(bad)
    run(any(c["name"] == "shape_dtype" and c["level"] == FAIL for c in r["checks"]), "neg_float64")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(res) else 3


def scan(paths, manifest_check=False):
    out = []
    for p in paths:
        try:
            graph, layout, mouth = read_onnx(Path(p))
            r = judge_graph(graph, layout, mouth, manifest_check=manifest_check)
            r["file"] = str(p)
            r["read"] = "OK"
        except Exception as e:
            r = {"file": str(p), "read": "ERROR", "error": str(e)[:200],
                 "verdict": "UNVERIFIED", "ship_verdict": "NOT_SHIPPABLE"}
        out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("onnx", nargs="*", help="一个或多个 ONNX 文件")
    ap.add_argument("--scan", help="批量扫目录下所有 *.onnx（含一层子目录）")
    ap.add_argument("--manifest-check", action="store_true", help="附带 model_api 检查（需外部提供 manifest 时手工传）")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    paths = list(args.onnx)
    if args.scan:
        root = Path(args.scan)
        paths += sorted(str(p) for p in root.rglob("*.onnx"))
    if not paths:
        ap.error("give ONNX file(s), --scan <dir>, or --selftest")

    results = scan(paths, manifest_check=args.manifest_check)
    n_accept = sum(1 for r in results if r["verdict"] == "LOADGATE_ACCEPT")
    n_refuse = sum(1 for r in results if r["verdict"] == "LOADGATE_REFUSE")
    n_unver = sum(1 for r in results if r["verdict"] == "UNVERIFIED")
    payload = {
        "results": results,
        "summary": {"n": len(results), "accept": n_accept, "refuse": n_refuse,
                    "unverified": n_unver},
        "contract_source": "microduck@main policy.rs/obs.rs/model.rs + microduck_rl@develop layout.py/manifest.py (2026-12-11 一手)",
        "ship_verdict": "NOT_SHIPPABLE",
    }
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESULT %d files: accept=%d refuse=%d unverified=%d" % (len(results), n_accept, n_refuse, n_unver))
    for r in results:
        tag = r["verdict"]
        fam = r.get("family") or "-"
        print("  [%s] %-12s %s" % (tag, fam, Path(r["file"]).name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
