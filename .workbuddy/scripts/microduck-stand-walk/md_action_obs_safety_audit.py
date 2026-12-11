#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""动作观测闭环 + 安全门审计（离线、只读、带负对照）。

一手依据（pollen-v0.15.1-full，固件代 control48 同源源码）：
  - duck-control/src/obs.rs:17-20  obs[34:48]=previous action（policy 自己的输出）；
    注意 obs[48:51] 是 command 的 vx/vy/vyaw，不是 actions（旧记忆写错，此处订正）。
  - duck-control/src/obs.rs:205   *previous_action = *last_action，直接拷贝，无 clamp。
  - robotd/src/control.rs:551-553 last_action = policy.infer() 的原始输出（scale/filter 之前）。
  - duck-control/src/policy.rs:478-508 run() 只查 finite/len/shape，不做 tanh/clamp；
    即 raw action 是否有界完全取决于 ONNX 图本身。
  - robotd/src/control.rs:597-622 scale/gain/lowpass 只作用于写舵机 targets，
    不回写 last_action ⇒ 观测与训练一致（contract 声明 raw_policy_output）。
  - duck-control/src/safety.rs:358-415 NaN 拒写 + 每 tick clamp 到 ACTUATOR_MIN/MAX；
    safety.rs:300-328 deadman 只把 twist 归零、500ms、stand 不是 limp。
  - robotd-design.md:531 deadman 语义；deploy/robotd.toml:215 deadman_ms=500 默认。
  - 训练侧 mjlab（venv-mjlab）：observations.py:80-83 last_action 默认返回
    env.action_manager.action；action_manager.py:169 self._action[:]=action（raw，
    未 scale/clip）；actions.py:156 process_actions 里 _processed_actions 才 scale/clip。
    contract last_action params={} ⇒ 走默认分支 ⇒ 训练观测 raw，与部署 last_action
    =infer 原始输出严格同源（mozi 跑飞事故要求的「同源」在这里成立）。

判据（对真实证据 JSON）：
  A. contract 侧：previous_action_observation 必须 raw（否则观测与 infer 输出不同源，
     诱发 mozi_rl 2026-11-11 那种 raw 反馈正反馈跑飞）；actions/observations.actions 的
     clip 必须 null（入口不钳制才与 raw 观测一致）；required_policy_settings 三个
     scale/lowpass 必须为 1.0。
  B. 板级 toml 侧：policy.walk 指向带 contract 的策略、custom_only=true、stand=none；
    配置 action_scale=0.7 被 contract runtime_execution_profile 覆盖是已知订正，标注
    不判 FAIL（一手 selftrained_profile.rs::configure）。
  C. deadman 语义（源码常量层，非板级可配）：只归零 twist/500ms/stand-not-limp/
    NaN 拒写/每 tick clamp 五项都必须在源码正文出现；这是源码不变量审计，
    板上 fanhao control48 无 deadman 配置接口，标 ABSENT 不算 FAIL。

用法：
  python md_action_obs_safety_audit.py --selftest
  python md_action_obs_safety_audit.py --contract <velstand-contract-full.json> \
      --toml-snapshot <robotd-toml-files.json> [--source-root <pollen-v0.15.1-full>] \
      [--mjlab-root <venv-mjlab/.../mjlab>] [--json <out.json>]
"""
import argparse
import json
import os
import re
import sys

RAW_PREFIX = "raw_policy_output"
# 一手源码不变量：正则 -> 说明（全部来自 pollen-v0.15.1-full 已抓源码）
SRC_INVARIANTS = {
    "obs_prev_action_copy": (r"\*previous_action\s*=\s*\*last_action", "obs.rs 上一动作直接拷贝"),
    "infer_raw_last_action": (r"last_action\s*=\s*action", "control.rs last_action=infer 原始输出"),
    "run_no_clamp": (r"expected 14 finite actions", "policy.rs run 只查 finite/len"),
    "deadman_twist_only": (r"stopped\.twist\s*=\s*\[0\.0;\s*3\]", "deadman 只归零 twist"),
    "deadman_500ms": (r"deadman:\s*Duration::from_millis\(500\)", "deadman 默认 500ms"),
    "nan_refused": (r"targets\.iter\(\)\.any\(\|v\| !v\.is_finite\(\)\)", "NaN 拒写"),
    "range_clamp": (r"value\.clamp\(ACTUATOR_MIN,\s*ACTUATOR_MAX\)", "每 tick clamp 到舵机行程"),
}

# 训练侧 mjlab 一手不变量（venv-mjlab），证明 last_action 观测与部署 raw 同源：
#   mjlab/envs/mdp/observations.py:80-83 last_action 默认返回 env.action_manager.action
#   mjlab/managers/action_manager.py:169 self._action[:] = action（raw policy 输出，未 scale/clip）
#   mjlab/envs/mdp/actions/actions.py:156 process_actions 里 _processed_actions 才 scale/clip（执行器用）
MJLAB_INVARIANTS = {
    "last_action_returns_raw": (r"return env\.action_manager\.action", "mjlab last_action 返回 manager.action"),
    "manager_action_is_raw": (r"self\._action\[:\]\s*=\s*action", "manager._action=raw policy 输出"),
    "clip_only_in_processed": (r"self\._processed_actions\s*=\s*self\._raw_actions", "clip 只在 processed 分支"),
}


def _load(p):
    with open(p, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _contract_data(obj):
    """兼容已抓证据的包装层 {data:{...}} 与裸契约。"""
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict) and "schema" in obj["data"]:
        return obj["data"]
    return obj if isinstance(obj, dict) else {}


def audit(contract_obj, toml_obj, source_root=None, mjlab_root=None):
    ck = []
    add = lambda n, st, d="": ck.append({"name": n, "status": st, "detail": str(d)[:240]})
    c = _contract_data(contract_obj)

    # --- A. contract 动作观测闭环 ---
    prev = c.get("previous_action_observation")
    if isinstance(prev, str) and prev.startswith(RAW_PREFIX):
        add("prev_action_raw", "PASS", prev)
    else:
        add("prev_action_raw", "FAIL", "expect raw_policy_output..., got %r" % prev)

    af = c.get("action_filter") or {}
    af_prev = af.get("previous_action_observation")
    add("action_filter_prev_raw", "PASS" if isinstance(af_prev, str) and af_prev.startswith(RAW_PREFIX)
        else "FAIL", af_prev)
    for key, obj, label in [
        ("actions_clip_null", (c.get("actions") or {}).get("joint_pos"), "actions.joint_pos"),
        ("obs_actions_clip_null", ((c.get("observations") or {}).get("terms") or {}).get("actions"),
         "observations.terms.actions"),
    ]:
        if obj is None:
            add(key, "FAIL", label + " absent")
        else:
            add(key, "PASS" if obj.get("clip") is None else "FAIL",
                "%s.clip=%r" % (label, obj.get("clip")))

    req = c.get("required_policy_settings") or {}
    for k in ("action_scale", "head_lowpass", "legs_lowpass"):
        add("req_" + k, "PASS" if req.get(k) == 1.0 else "FAIL", "%s=%r" % (k, req.get(k)))

    # obs 布局锚点：OBS_LEN=61 / ACTION_LEN=14，防把 command 当 actions
    add("input_dim_61", "PASS" if c.get("input_dim") == 61 else "FAIL", c.get("input_dim"))
    add("output_dim_14", "PASS" if c.get("output_dim") == 14 else "FAIL", c.get("output_dim"))

    # --- B. 板级 toml 快照 ---
    toml = toml_obj if isinstance(toml_obj, dict) else {}
    files = toml.get("files") if isinstance(toml.get("files"), list) else []
    active = [f for f in files if isinstance(f, dict) and f.get("path", "").endswith("/feetech-ft5/robotd.toml")]
    saved = [f for f in files if isinstance(f, dict) and f.get("path", "").endswith("/feetech-ft5/robotd.saved.toml")]
    add("toml_active_present", "PASS" if active else "FAIL", len(active))
    add("toml_saved_present", "PASS" if saved else "FAIL", len(saved))
    if active and saved:
        add("toml_sha_match", "PASS" if active[0].get("sha256") == saved[0].get("sha256") else "FAIL",
            "%s vs %s" % (str(active[0].get("sha256"))[:12], str(saved[0].get("sha256"))[:12]))
    a0 = active[0] if active else {}
    pol = a0.get("policy") or {}
    add("policy_custom_only", "PASS" if pol.get("custom_only") is True else "FAIL", pol.get("custom_only"))
    add("policy_stand_none", "PASS" if pol.get("stand") == "none" else "FAIL", pol.get("stand"))
    walk = pol.get("walk")
    add("policy_walk_set", "PASS" if isinstance(walk, str) and walk.endswith("/policy.onnx") else "FAIL", walk)
    # 配置 action_scale=0.7 但 contract runtime_execution_profile 覆盖为 1.0 —— 标注不判 FAIL
    add("action_scale_override_note", "PASS" if pol.get("action_scale") not in (None, False) else "SKIP",
        "toml action_scale=%r 由 contract runtime_execution_profile 覆盖（一手 selftrained_profile.rs::configure）"
        % pol.get("action_scale"))

    # --- C. 源码不变量（离线源码副本）---
    if source_root and os.path.isdir(source_root):
        blobs = []
        for root, _dirs, names in os.walk(source_root):
            for n in names:
                if n.endswith(".rs") or n.endswith(".md"):
                    try:
                        with open(os.path.join(root, n), "r", encoding="utf-8", errors="replace") as fh:
                            blobs.append(fh.read())
                    except Exception:
                        pass
        text = "\n".join(blobs)
        for name, (pat, desc) in SRC_INVARIANTS.items():
            add("src_" + name, "PASS" if re.search(pat, text) else "FAIL", desc)
    else:
        for name in SRC_INVARIANTS:
            add("src_" + name, "SKIP", "no --source-root (源码不变量未核)")

    # --- D. 训练侧 mjlab：last_action 观测是否 raw（与部署 last_action 同源）---
    terms = ((c.get("observations") or {}).get("terms") or {})
    la_func = ((terms.get("actions") or {}).get("func") or {})
    add("obs_last_action_callable", "PASS" if la_func.get("callable", "").endswith("last_action") else "FAIL",
        la_func.get("callable"))
    la_params = (terms.get("actions") or {}).get("params") or {}
    add("obs_last_action_no_action_name", "PASS" if "action_name" not in la_params else "SKIP",
        "params=%r (默认无 action_name ⇒ 返回 manager.action=raw)" % la_params)
    if mjlab_root and os.path.isdir(mjlab_root):
        mblobs = []
        for root, _dirs, names in os.walk(mjlab_root):
            for n in names:
                if n.endswith(".py"):
                    try:
                        with open(os.path.join(root, n), "r", encoding="utf-8", errors="replace") as fh:
                            mblobs.append(fh.read())
                    except Exception:
                        pass
        mtext = "\n".join(mblobs)
        for name, (pat, desc) in MJLAB_INVARIANTS.items():
            add("mjlab_" + name, "PASS" if re.search(pat, mtext) else "FAIL", desc)
    else:
        for name in MJLAB_INVARIANTS:
            add("mjlab_" + name, "SKIP", "no --mjlab-root (训练侧 raw 同源未核)")

    hard = ("FAIL",)
    verdict = "ACTION_OBS_SAFETY_AUDIT_FAIL" if any(x["status"] in hard for x in ck) else "ACTION_OBS_SAFETY_AUDIT_OK"
    return {"verdict": verdict, "checks": ck,
            "n_pass": sum(1 for x in ck if x["status"] == "PASS"),
            "n_fail": sum(1 for x in ck if x["status"] == "FAIL"),
            "n_skip": sum(1 for x in ck if x["status"] == "SKIP")}


def _good_contract():
    return {
        "schema": "test", "input_dim": 61, "output_dim": 14,
        "previous_action_observation": "raw_policy_output_before_scaling_and_filtering",
        "action_filter": {"previous_action_observation": "raw_policy_output"},
        "actions": {"joint_pos": {"clip": None}},
        "observations": {"terms": {"actions": {
            "clip": None, "params": {},
            "func": {"callable": "mjlab.envs.mdp.observations.last_action"}}}},
        "required_policy_settings": {"action_scale": 1.0, "head_lowpass": 1.0, "legs_lowpass": 1.0},
    }


def _good_toml():
    h = "a" * 64
    return {"files": [
        {"path": "/etc/robot/feetech-ft5/robotd.toml",
         "sha256": h, "policy": {"custom_only": True, "stand": "none",
                                  "walk": "/opt/robot/policies/x/policy.onnx", "action_scale": 0.7}},
        {"path": "/etc/robot/feetech-ft5/robotd.saved.toml", "sha256": h, "policy": {}},
    ]}


# 最小源码文本：只需命中全部 7 个一手不变量正则，用于 selftest 的源码层负对照
_MIN_SRC = "\n".join([
    "*previous_action = *last_action;",
    "self.last_action = action;",
    'return Err(fail("expected 14 finite actions".into()));',
    "stopped.twist = [0.0; 3];",
    "deadman: Duration::from_millis(500),",
    "targets.iter().any(|v| !v.is_finite())",
    "value.clamp(ACTUATOR_MIN, ACTUATOR_MAX)",
])


def selftest():
    base = audit(_good_contract(), _good_toml(), source_root=None)
    muts = []
    cases = [
        ("prev_action_filtered", lambda c, t: c.__setitem__("previous_action_observation", "filtered_target")),
        ("actions_clip_set", lambda c, t: c["actions"]["joint_pos"].__setitem__("clip", [-1, 1])),
        ("obs_actions_clip_set", lambda c, t: c["observations"]["terms"]["actions"].__setitem__("clip", [-1, 1])),
        ("action_scale_changed", lambda c, t: c["required_policy_settings"].__setitem__("action_scale", 0.5)),
        ("obs_dim_wrong", lambda c, t: c.__setitem__("input_dim", 51)),
        ("toml_sha_mismatch", lambda c, t: t["files"][1].__setitem__("sha256", "b" * 64)),
        ("toml_stand_set", lambda c, t: t["files"][0]["policy"].__setitem__("stand", "alpha_stand.onnx")),
        ("toml_custom_only_off", lambda c, t: t["files"][0]["policy"].__setitem__("custom_only", False)),
    ]
    for name, mut in cases:
        c, t = _good_contract(), _good_toml()
        mut(c, t)
        muts.append((name, audit(c, t, source_root=None)["verdict"] == "ACTION_OBS_SAFETY_AUDIT_FAIL"))
    # 源码层：好源码全命中→OK；改坏 deadman 一行→FAIL（防源码不变量审计恒真）
    import tempfile
    src_ok = src_bad = mj_bad = None
    _MIN_MJLAB = "\n".join([
        "def last_action(env, action_name=None):",
        "  return env.action_manager.action",
        "self._action[:] = action.to(self.device)",
        "self._processed_actions = self._raw_actions * self._scale + self._offset",
    ])
    with tempfile.TemporaryDirectory() as td:
        sf = os.path.join(td, "safety.rs")
        with open(sf, "w", encoding="utf-8") as fh:
            fh.write(_MIN_SRC)
        src_ok = audit(_good_contract(), _good_toml(), source_root=td)["verdict"]
        with open(sf, "w", encoding="utf-8") as fh:
            fh.write(_MIN_SRC.replace("stopped.twist = [0.0; 3];", "stopped.twist = command.twist;"))
        bad = audit(_good_contract(), _good_toml(), source_root=td)
        src_bad = bad["verdict"] == "ACTION_OBS_SAFETY_AUDIT_FAIL" and \
            any(x["name"] == "src_deadman_twist_only" and x["status"] == "FAIL" for x in bad["checks"])
        # mjlab raw 同源：改坏 last_action 返回 processed → FAIL
        mf = os.path.join(td, "observations.py")
        with open(mf, "w", encoding="utf-8") as fh:
            fh.write(_MIN_MJLAB.replace("return env.action_manager.action",
                                       "return env.action_manager.processed_action"))
        mbad = audit(_good_contract(), _good_toml(), mjlab_root=td)
        mj_bad = mbad["verdict"] == "ACTION_OBS_SAFETY_AUDIT_FAIL" and \
            any(x["name"] == "mjlab_last_action_returns_raw" and x["status"] == "FAIL" for x in mbad["checks"])
    muts.append(("src_deadman_tampered", bool(src_bad)))
    muts.append(("mjlab_last_action_tampered", bool(mj_bad)))
    ok = (base["verdict"] == "ACTION_OBS_SAFETY_AUDIT_OK" and
          src_ok == "ACTION_OBS_SAFETY_AUDIT_OK" and all(v for _, v in muts))
    print(json.dumps({"selftest": ok, "base": base["verdict"], "source_base": src_ok,
                      "negative_controls": muts,
                      "n_pass": base["n_pass"], "n_skip": base["n_skip"]}))
    return 0 if ok else 2


def main(argv):
    if "--selftest" in argv:
        return selftest()
    ap = argparse.ArgumentParser(description="动作观测闭环 + 安全门审计（离线只读）")
    ap.add_argument("--contract", required=True)
    ap.add_argument("--toml-snapshot", required=True)
    ap.add_argument("--source-root")
    ap.add_argument("--mjlab-root")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    r = audit(_load(a.contract), _load(a.toml_snapshot), a.source_root, a.mjlab_root)
    if a.json:
        json.dump(r, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["verdict"] == "ACTION_OBS_SAFETY_AUDIT_OK" else 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
