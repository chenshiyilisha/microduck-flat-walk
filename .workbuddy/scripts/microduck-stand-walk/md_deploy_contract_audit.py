#!/usr/bin/env python3
"""部署契约静态审计器：把一手核过的判据固化成可执行、带负对照的离线工具。

一手依据（全部本地一手，2026-12-05 核）：
  1) pollen-v0.15.1-full/docs/recurrent-policies.md:
     "obs[34:48] 是上一次 raw 策略输出，不是缩放/滤波后的舵机位置；
      把后者反馈进去宽度仍是 14，含义却变了，ONNX 形状检查发现不了。"
     -> contract 的 action_filter.previous_action_observation 必须为 raw_policy_output。
  2) pollen-v0.15.1-full/docs/policy-manifest.md:
     "Absent fields are not evidence: a robot refuses a policy only on a claim
      that is present and wrong."
     -> 语义字段缺失记 ABSENT（不判错）；存在且错误判 SEMANTIC_BAD。
     robot.servos/hw_rev 是 display 字段、不是 fetch 闸门；不可假装它拦 HD1910 错配。
  3) control48 .../deployment.rs:147-159 + md_make_policy_bundle.py:
     sha256(onnx) == manifest.onnx_sha256 且 manifest.task == contract.task。
  4) mozi_rl/sts3215.py + plant_id.py:
     kp_fw / model / json_path 必须与 plant spec 同源，kp_fw_matches_spec 防静默合并。
  5) mozi_rl/walk/robot.py + joint_limits.py:
     软限位严格在硬止挡内、左右 roll 镜像取反（check() 导入即跑）。

用法：
  python md_deploy_contract_audit.py --selftest
  python md_deploy_contract_audit.py --contract <deployment-contract.json> \
      [--manifest <manifest.json>] [--onnx <policy.onnx>] \
      [--joint-table <joints.json>] [--plant-fingerprint <fp.json>] \
      [--json <out.json>]
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile

SCHEMA = "microduck-deployment-contract/v1"
OBS_DIM, ACT_DIM = 61, 14
PREV_ACTION_KEY = "previous_action_observation"
RAW_POLICY_OUTPUT = "raw_policy_output"
BAD_PREV_VALUES = ("filtered", "scaled", "servo_target", "filtered_target", "joint_position_target")
FETCH_GATE_FIELDS = ("obs_len", "action_len", "model_api", "robot.model")


def _load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit_contract(contract, manifest=None, onnx=None, joint_table=None, plant_fp=None):
    """返回 {verdict, checks:[{name,status,detail}], ...}。纯只读。"""
    checks = []

    def ck(name, status, detail=""):
        checks.append({"name": name, "status": status, "detail": detail})

    c = contract if isinstance(contract, dict) else _load(contract)

    # --- 必填闸门（存在且必须对；缺失即错）---
    ck("schema", "PASS" if c.get("schema") == SCHEMA else "FAIL",
       "expect %r, got %r" % (SCHEMA, c.get("schema")))
    dim_ok = c.get("input_dim") == OBS_DIM and c.get("output_dim") == ACT_DIM
    ck("obs_action_dim", "PASS" if dim_ok else "FAIL",
       "expect %d/%d, got %s/%s" % (OBS_DIM, ACT_DIM, c.get("input_dim"), c.get("output_dim")))
    task = c.get("task")
    ck("task", "PASS" if isinstance(task, str) and task else "FAIL", repr(task))

    # --- raw action 语义闸门（一手 recurrent-policies.md）---
    af = c.get("action_filter")
    prev = (af or {}).get(PREV_ACTION_KEY) if isinstance(af, dict) else None
    if prev is None:
        ck("prev_action_semantics", "ABSENT", "字段缺失：按一手文档不作错判，但无担保")
    elif prev == RAW_POLICY_OUTPUT:
        ck("prev_action_semantics", "PASS", prev)
    else:
        ck("prev_action_semantics", "SEMANTIC_BAD",
           "expect %r, got %r; 反馈 filtering/scaled target 会改变语义且形状检查抓不到"
           % (RAW_POLICY_OUTPUT, prev))

    # obs_normalizer 必须 baked_in_onnx（一手 recurrent-policies.md:5）
    norm = c.get("obs_normalizer")
    if norm is None:
        ck("obs_normalizer", "ABSENT", "字段缺失")
    elif norm == "baked_in_onnx":
        ck("obs_normalizer", "PASS", norm)
    else:
        ck("obs_normalizer", "SEMANTIC_BAD", "expect baked_in_onnx, got %r" % norm)

    # --- sha + task 绑定（daemon 真判据）---
    if manifest is not None:
        m = manifest if isinstance(manifest, dict) else _load(manifest)
        mdim_ok = (m.get("obs_len") in (None, OBS_DIM) and
                   m.get("action_len") in (None, ACT_DIM) and
                   m.get("model_api") in (None, 1, 2) and
                   m.get("robot", {}).get("model") in (None, "microduck"))
        ck("manifest_fetch_gates", "PASS" if mdim_ok else "FAIL",
           "fetch 闸门 obs_len/action_len/model_api/robot.model 必对")
        if onnx is not None:
            ck("onnx_sha256", "PASS" if m.get("onnx_sha256") == _sha256(onnx) else "FAIL",
               "manifest.onnx_sha256 vs sha256(policy.onnx)")
        ck("manifest_task_binding", "PASS" if m.get("task") == task else "FAIL",
           "manifest.task vs contract.task")
        # display 字段诚实标注：不是闸门
        servos = m.get("robot", {}).get("servos")
        ck("servos_display_only", "INFO",
           "robot.servos=%r 是 display 字段，不是 fetch 闸门；不可当作 HD1910 错配保护" % servos)
    else:
        ck("manifest_fetch_gates", "SKIP", "未提供 --manifest")
        ck("onnx_sha256", "SKIP", "未提供 --onnx/--manifest")
        ck("manifest_task_binding", "SKIP", "未提供 --manifest")

    # --- plant 身份绑定（mozi + MicroDuck plant_id）---
    if plant_fp is not None:
        fp = plant_fp if isinstance(plant_fp, dict) else _load(plant_fp)
        kp = fp.get("kp_fw")
        matches = fp.get("kp_fw_matches_spec")
        if matches is False:
            ck("plant_identity", "FAIL", "kp_fw=%r 与该 plant 记录的 spec 不符" % kp)
        elif kp is None:
            ck("plant_identity", "ABSENT", "fingerprint 无 kp_fw")
        else:
            ck("plant_identity", "PASS" if matches is True else "INDETERMINATE",
               "kp_fw=%r matches_spec=%r" % (kp, matches))
    else:
        ck("plant_identity", "SKIP", "未提供 --plant-fingerprint（当前 bundle 未绑定 plant）")

    # --- 关节契约表自检（mozi 范本）---
    if joint_table is not None:
        jt = joint_table if isinstance(joint_table, dict) else _load(joint_table)
        soft = jt.get("soft_deg") or {}
        hard = jt.get("hard_deg") or {}
        bad = []
        for name, (lo, hi) in soft.items():
            hlo, hhi = hard.get(name, (None, None))
            if hlo is None or not (hlo < lo < hi < hhi):
                bad.append(name)
        ck("joint_soft_inside_hard", "PASS" if not bad and soft else "FAIL",
           "软限位越界: %s" % bad)
        # 一手 mozi_rl joint_limits.check()：只对 roll 关节要求左侧 = 右侧取反。
        # 其余关节（pitch/knee/yaw）左右同值，不能套镜像规则。
        mirror_bad = []
        roll_checked = []
        for name in soft:
            if not name.startswith("right_") or "roll" not in name:
                continue
            lo, hi = soft[name]
            other = soft.get("left_" + name[6:])
            roll_checked.append(name)
            if other != (-hi, -lo):
                mirror_bad.append(name)
        ck("joint_roll_mirror", "PASS" if not mirror_bad and roll_checked else "FAIL",
           "roll 左右镜像不符: %s (checked=%s)" % (mirror_bad, roll_checked))
    else:
        ck("joint_soft_inside_hard", "SKIP", "未提供 --joint-table")
        ck("joint_roll_mirror", "SKIP", "未提供 --joint-table")

    hard_fail = {"FAIL", "SEMANTIC_BAD"}
    verdict = "CONTRACT_AUDIT_FAIL" if any(x["status"] in hard_fail for x in checks) else "CONTRACT_AUDIT_OK"
    return {"verdict": verdict,
            "n_pass": sum(1 for x in checks if x["status"] == "PASS"),
            "n_hard_fail": sum(1 for x in checks if x["status"] in hard_fail),
            "checks": checks}


def _write_json(path, obj):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")


def selftest():
    checks = []

    def ck(name, cond):
        checks.append((name, bool(cond)))

    good = {"schema": SCHEMA, "task": "T", "input_dim": 61, "output_dim": 14,
            "obs_normalizer": "baked_in_onnx",
            "action_filter": {PREV_ACTION_KEY: RAW_POLICY_OUTPUT, "enabled": False}}
    ck("good_ok", audit_contract(good)["verdict"] == "CONTRACT_AUDIT_OK")

    # 负对照 1：prev_action 改成 filtered target -> SEMANTIC_BAD
    bad = dict(good)
    bad["action_filter"] = {PREV_ACTION_KEY: "filtered_target"}
    r = audit_contract(bad)
    ck("neg_filtered_prev_red", r["verdict"] == "CONTRACT_AUDIT_FAIL" and
       any(x["status"] == "SEMANTIC_BAD" for x in r["checks"]))

    # 负对照 2：prev_action 缺失 -> ABSENT，不误判为 FAIL（一手 absent 语义）
    absent = dict(good)
    absent["action_filter"] = {}
    r = audit_contract(absent)
    ck("absent_not_false_red", r["verdict"] == "CONTRACT_AUDIT_OK" and
       any(x["status"] == "ABSENT" for x in r["checks"]))

    # 负对照 3：dim 错 -> FAIL
    dimbad = dict(good, output_dim=18)
    ck("neg_dim_red", audit_contract(dimbad)["verdict"] == "CONTRACT_AUDIT_FAIL")

    # 负对照 4：manifest fetch 闸门错 -> FAIL
    mf = {"obs_len": 63, "action_len": 14, "model_api": 1,
          "robot": {"model": "microduck", "servos": "xl330"}, "task": "T",
          "onnx_sha256": "0" * 64}
    with tempfile.TemporaryDirectory() as td:
        onnx = os.path.join(td, "p.onnx")
        with open(onnx, "wb") as fh:
            fh.write(b"x")
        r = audit_contract(good, manifest=mf, onnx=onnx)
        ck("neg_fetch_gate_red", any(x["name"] == "manifest_fetch_gates" and
                                     x["status"] == "FAIL" for x in r["checks"]))

    # 负对照 5：plant kp_fw 与 spec 不符 -> FAIL
    r = audit_contract(good, plant_fp={"kp_fw": 32.0, "kp_fw_matches_spec": False})
    ck("neg_plant_mismatch_red", r["verdict"] == "CONTRACT_AUDIT_FAIL")

    # 负对照 6：关节表软限位越界 -> FAIL
    jt = {"soft_deg": {"right_hip_pitch": (-85, 85),
                       "right_hip_roll": (-95, 25), "left_hip_roll": (-25, 95)},
          "hard_deg": {"right_hip_pitch": (-95, 95),
                       "right_hip_roll": (-100, 30), "left_hip_roll": (-30, 100)}}
    jt_ok = audit_contract(good, joint_table=jt)
    ck("joint_soft_ok", all(x["status"] != "FAIL" for x in jt_ok["checks"]) and
       any(x["name"] == "joint_roll_mirror" and x["status"] == "PASS" for x in jt_ok["checks"]))
    jt_bad = {"soft_deg": {"right_hip_pitch": (-100, 100)},
              "hard_deg": {"right_hip_pitch": (-95, 95)}}
    ck("neg_joint_soft_red", any(x["name"] == "joint_soft_inside_hard" and
                                 x["status"] == "FAIL" for x in audit_contract(good, joint_table=jt_bad)["checks"]))

    # 负对照 7：roll 镜像错 -> FAIL
    jt_mirror_bad = {"soft_deg": {"right_hip_roll": (-95, 25), "left_hip_roll": (-95, 25)},
                     "hard_deg": {"right_hip_roll": (-100, 30), "left_hip_roll": (-100, 30)}}
    ck("neg_roll_mirror_red", any(x["name"] == "joint_roll_mirror" and
                                  x["status"] == "FAIL" for x in audit_contract(good, joint_table=jt_mirror_bad)["checks"]))

    ok = all(p for _, p in checks)
    for name, passed in checks:
        print("  [%s] %s" % ("PASS" if passed else "FAIL", name))
    print("SELFTEST %d/%d %s" % (sum(1 for _, p in checks if p), len(checks),
                                  "ALL_PASS" if ok else "FAILED"))
    return 0 if ok else 2


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description="部署契约静态审计（raw action 语义 / 闸门 / 限位 / plant）")
    ap.add_argument("--contract", required=True)
    ap.add_argument("--manifest")
    ap.add_argument("--onnx")
    ap.add_argument("--joint-table")
    ap.add_argument("--plant-fingerprint")
    ap.add_argument("--json")
    a = ap.parse_args(argv)

    rep = audit_contract(_load(a.contract),
                         manifest=_load(a.manifest) if a.manifest else None,
                         onnx=a.onnx,
                         joint_table=_load(a.joint_table) if a.joint_table else None,
                         plant_fp=_load(a.plant_fingerprint) if a.plant_fingerprint else None)
    if a.json:
        _write_json(a.json, rep)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep["verdict"] == "CONTRACT_AUDIT_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
