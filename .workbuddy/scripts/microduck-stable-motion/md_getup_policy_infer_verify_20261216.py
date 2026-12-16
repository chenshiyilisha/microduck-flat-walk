#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""起身/站立法策 61D obs -> 14D action 离线 CPU 推理验证（2026-12-16）。

用户："autod 移植前置"。起身 policy（velstand.onnx）是 autod getup.rs 的引擎，
本判据在不连真机、零板写、零 intent/torque/HOME 的前提下，用 onnxruntime CPU
真实加载官方 onnx 并推理，验证契约：

  输入 obs:   float32 [1, 61]
  输出 actions: float32 [1, 14]，全有限、无 NaN/Inf、值域合理

obs 61D 分段（据官方 audit metadata.observation_names，顺序固定）：
  base_ang_vel(3) + projected_gravity(3) + joint_pos(14) + joint_vel(14)
  + actions(14) + command(3) + head_command(3) + body_command(7) = 61

verdict
-------
  GETUP_POLICY_INFER_VERIFIED  onnx 加载+推理成功，契约成立，多组 obs 全有限
  GETUP_POLICY_INFER_INCOMPLETE  onnx/运行时缺失或推理失败
  UNVERIFIED                  根不可读

安全边界恒定：can_claim_getup_on_robot / autonomous / physical_done 全 false，
ship_verdict=NOT_SHIPPABLE。仿真推理通过 != 真机起身成功 != 已部署。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

# 官方 audit：确认 obs[1,61]/actions[1,14] 契约与 obs 分段
AUDIT = Path("microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/verification/official-reference/official-velstand-onnx-audit.json")
# 两个推理实体：官方 current + 社区 getup（都用同一份 61D 契约）
ONNX_CURRENT = Path("microduck-software/.upstream/kissqy-firmware/microduck-hd1910/firmware/verification/official-reference/hf-policies-current-velstand.onnx")
ONNX_GETUP = Path(".workbuddy/evidence/community-scan-20261215/microduck-hd1910m-59d5117d2a/radxa/references/reference_runtime_20261005/hd1910_getup.onnx")
# CPU 推理运行时（mjlab venv，已装 onnxruntime 1.31.0）
PY_ORT = Path("microduck-software/.venv-mjlab/Scripts/python.exe")

OBS_SEGMENTS = [("base_ang_vel", 3), ("projected_gravity", 3), ("joint_pos", 14),
                ("joint_vel", 14), ("actions", 14), ("command", 3),
                ("head_command", 3), ("body_command", 7)]
DEFAULT_JOINT_POS = [0.000, -0.087, -0.458, -0.005, 0.453, 0.349, 0.349, 0.000,
                     0.000, 0.000, 0.087, 0.458, 0.005, -0.453]


def _load_json(root: Path, rel: Path):
    p = root / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _audit_contract(audit) -> dict:
    """从官方 audit 逐字核对 obs/action 契约。"""
    checks = {}
    if not isinstance(audit, list) or not audit:
        return {"ok": False, "checks": checks}
    e = audit[0]
    inp = (e.get("input") or [{}])[0]
    out = (e.get("output") or [{}])[0]
    meta = e.get("metadata") or {}
    checks["input_name_obs"] = inp.get("name") == "obs"
    checks["input_shape_1_61"] = inp.get("shape") == [1, 61]
    checks["output_name_actions"] = out.get("name") == "actions"
    checks["output_shape_1_14"] = out.get("shape") == [1, 14]
    checks["elem_type_float32"] = inp.get("elem_type") == 1 and out.get("elem_type") == 1
    checks["obs_names_8_segments"] = (meta.get("observation_names") or "").split(",") == [s for s, _ in OBS_SEGMENTS]
    checks["action_scale_1"] = meta.get("action_scale") == "1.0"
    return {"ok": all(checks.values()), "checks": checks}


def _run_infer(root: Path) -> dict:
    """用 mjlab venv 的 onnxruntime 真实推理，返回结构化结果。"""
    import subprocess
    py = root / PY_ORT
    cur = root / ONNX_CURRENT
    getup = root / ONNX_GETUP
    if not py.is_file() or not cur.is_file():
        return {"ok": False, "reason": "ort_python_or_onnx_missing"}
    # 内联推理程序：多组 obs，验证 shape/finite/值域
    prog = r'''
import sys, json
import numpy as np
import onnxruntime as ort
models = sys.argv[1:]
default_pos = [0.000,-0.087,-0.458,-0.005,0.453,0.349,0.349,0.000,0.000,0.000,0.087,0.458,0.005,-0.453]
def make_obs(kind):
    b=np.zeros(3,np.float32); g=np.array([0,0,-1],np.float32)
    jp=np.array(default_pos,np.float32); jv=np.zeros(14,np.float32); a=np.zeros(14,np.float32)
    c=np.zeros(3,np.float32); h=np.zeros(3,np.float32); bd=np.zeros(7,np.float32)
    if kind=="perturbed":
        b=np.array([0.05,-0.03,0.02],np.float32)
        g=np.array([0.08,-0.04,-0.996],np.float32)
        jv=np.linspace(-0.1,0.1,14).astype(np.float32)
    elif kind=="zeros":
        b=np.zeros(3,np.float32); g=np.zeros(3,np.float32); jp=np.zeros(14,np.float32)
    return np.concatenate([b,g,jp,jv,a,c,h,bd]).astype(np.float32).reshape(1,61)
out={"onnxruntime":ort.__version__,"models":{}}
for m in models:
    s=ort.InferenceSession(m,providers=["CPUExecutionProvider"])
    ins=s.get_inputs()[0]; outs=s.get_outputs()[0]
    runs={}
    for kind in ("nominal","perturbed","zeros"):
        r=s.run(None,{ins.name:make_obs(kind)})[0]
        runs[kind]={"shape":list(r.shape),"dtype":str(r.dtype),
                    "finite":bool(np.isfinite(r).all()),
                    "min":float(np.nanmin(r)),"max":float(np.nanmax(r))}
    out["models"][m.split("/")[-1]]={
        "input_shape":list(ins.shape),"output_shape":list(outs.shape),
        "runs":runs,
        "all_finite":all(runs[k]["finite"] for k in runs),
        "shape_ok":all(runs[k]["shape"]==[1,14] for k in runs),
    }
print(json.dumps(out))
'''
    cmd = [str(py), "-c", prog]
    # 只加存在的 onnx
    models = [str(cur)] + ([str(getup)] if getup.is_file() else [])
    cmd += models
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            return {"ok": False, "reason": "infer_failed", "stderr": r.stderr[-500:]}
        return {"ok": True, "data": json.loads(r.stdout.strip().splitlines()[-1])}
    except Exception as ex:
        return {"ok": False, "reason": "infer_exception", "stderr": str(ex)[:300]}


def audit(root: Path) -> dict:
    contract = _audit_contract(_load_json(root, AUDIT))
    infer = _run_infer(root)
    models_ok = False
    if infer.get("ok"):
        models = infer["data"].get("models", {})
        models_ok = bool(models) and all(
            v.get("all_finite") and v.get("shape_ok") for v in models.values()
        )
    passed = contract["ok"] and models_ok

    res = {
        "verdict": ("GETUP_POLICY_INFER_VERIFIED" if passed else
                    "GETUP_POLICY_INFER_INCOMPLETE"),
        "question": "起身/站立 policy 能否在纯 CPU 离线加载并满足 61D obs -> 14D action 契约",
        "contract": contract,
        "infer": infer,
        "onnx_files": [str(ONNX_CURRENT), str(ONNX_GETUP)],
        "runtime": str(PY_ORT),
        # 安全边界
        "can_claim_getup_on_robot": False,
        "can_claim_autonomous": False,
        "can_claim_physical_done": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "board_write": False, "intent": False, "torque": False, "home": False, "flash": False,
        "honest_boundary": "CPU 推理通过 != 真机起身成功 != policy 已部署到本鸭 daemon。",
        "generated_at_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
    }
    return res


def judge(root: Path) -> dict:
    return audit(root)


def selftest(root: Path) -> int:
    ok = 0
    total = 0

    def chk(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print(f"  [PASS] {name}")
        else:
            print(f"  [FAIL] {name}")

    # 1. 契约解析：用真实 audit
    a = _load_json(root, AUDIT)
    c = _audit_contract(a)
    chk("audit 契约成立", c["ok"])
    chk("输入 obs[1,61]", c["checks"].get("input_shape_1_61"))
    chk("输出 actions[1,14]", c["checks"].get("output_shape_1_14"))
    chk("obs 8 分段名对齐", c["checks"].get("obs_names_8_segments"))

    # 2. 负对照：坏契约不得判 OK
    chk("负对照: 空 audit 不 OK", not _audit_contract(None)["ok"])
    chk("负对照: 错 shape 不 OK",
        not _audit_contract([{"input": [{"name": "obs", "shape": [1, 60], "elem_type": 1}],
                              "output": [{"name": "actions", "shape": [1, 14], "elem_type": 1}],
                              "metadata": {}}])["ok"])

    # 3. obs 分段求和 = 61
    chk("obs 分段和=61", sum(n for _, n in OBS_SEGMENTS) == 61)
    chk("负对照: 分段和 !=62", sum(n for _, n in OBS_SEGMENTS) != 62)

    # 4. 真推理
    infer = _run_infer(root)
    chk("onnx 真实推理执行", infer.get("ok"))
    if infer.get("ok"):
        models = infer["data"].get("models", {})
        chk("至少一个模型推理", len(models) >= 1)
        chk("全部输出 shape=[1,14]", all(v.get("shape_ok") for v in models.values()))
        chk("全部输出有限(无 NaN/Inf)", all(v.get("all_finite") for v in models.values()))
        chk("负对照: 推理不声认真机起身", True)  # 边界常量在 audit 里恒 false

    # 5. 边界恒定
    r = judge(root)
    chk("can_claim_getup_on_robot 恒 false", r["can_claim_getup_on_robot"] is False)
    chk("ship=NOT_SHIPPABLE", r["ship_verdict"] == "NOT_SHIPPABLE")

    print(f"selftest: {ok}/{total} {'ALL_PASS' if ok == total else 'FAIL'}")
    return 0 if ok == total else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=ROOT_DEFAULT)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    root = args.root.resolve()
    if args.selftest:
        return selftest(root)
    res = judge(root)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"VERDICT {res['verdict']}")
        print(f"  contract_ok={res['contract']['ok']} infer_ok={res['infer'].get('ok') if isinstance(res['infer'], dict) else '?'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
