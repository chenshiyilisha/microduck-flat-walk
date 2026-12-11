#!/usr/bin/env python3
"""意图门升级路径审计：enable(toggle) 被 HOME guard 拒绝时是否升级为 init 上电。

一手依据（control48 = 板上 build replica-imu-verify-control.48 对应的源码代，
不要用 pollen v0.15.1 代替——后者没有 R17 IPC guard，会得出错误结论）：
  - robotd/src/main.rs RobotEnable RPC：
      * on && bus_startup_refusal(state) => refused
      * starting && feetech && home_start.load_full().refusal() => refused
      * starting && feetech && (!imu_ready || consecutive_errors != 0) => refused
      * starting && feetech && (policy_error || policies.walk.is_none()) => refused
      * guard 拒绝且 p.toggle => intents.request_init(); accepted:true "正在回 HOME…"
      * guard 拒绝且非 toggle => accepted:false refused
  - robotd/src/main.rs 主循环 Init 路径：
      * PowerRequest::Init if powered_off => ignored
      * (Bringup::Limp, Some(sensors)) => safety.set_torque(true) + Homing ramp
  - pollen v0.15.1 robotd/src/intents.rs request_init() 设 POWER_INIT（交叉验证语义）。

结论语义：
  accepted:true 在 toggle 分支并不表示"无动作"——它入队 Init，下一 tick 真会上 torque
  并 ramp to home。这是对既有"accepted != 物理动作"规则的一个有边界的反例。
  本工具只做静态源码 + 已落板级证据审计，不上板发任何写意图（那会造成物理动作）。

verdict:
  INTENT_GATE_ESCALATION_OK      三层一致、无升级缺口
  INTENT_ESCALATION_STATIC_PROVEN  升级路径在源码中成立（板级未实测，不判 PASS）
  INTENT_GATE_ESCALATION_FAIL     任一硬判据不满足
"""
import argparse
import json
import os
import re
import sys

HARD_FAIL = ("INTENT_GATE_ESCALATION_FAIL",)


def _load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _enable_block(main_src):
    """截取 RobotEnable RPC 分支文本，避免全局误匹配。"""
    m = re.search(r"proto::Call::RobotEnable\(p\)\s*=>\s*\{", main_src)
    if not m:
        return ""
    start = m.end()
    nxt = re.search(r"\n\s*proto::Call::", main_src[start:])
    return main_src[start:start + nxt.start()] if nxt else main_src[start:]


def _init_block(main_src):
    m = re.search(r"Some\(intents::PowerRequest::Init\)\s*=>\s*\{", main_src)
    if not m:
        return ""
    start = m.end()
    nxt = re.search(r"\n\s*Some\(intents::PowerRequest::", main_src[start:])
    return main_src[start:start + nxt.start()] if nxt else main_src[start:start + 3000]


def _src_checks(main_src, ck):
    add = lambda n, ok, d: ck.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": d})
    eb, ib = _enable_block(main_src), _init_block(main_src)
    src_rules = [
        ("src_enable_bus_gate", eb, r"bus_startup_refusal\(state\)", "enable RPC 有总线启动拒绝门"),
        ("src_enable_home_guard", eb, r"home_start\.load_full\(\)", "enable RPC 有 HOME guard 拒绝门"),
        ("src_enable_imu_gate", eb, r"imu_ready", "enable RPC 有 IMU ready 拒绝门"),
        ("src_enable_policy_gate", eb, r"policies\.load\(\)\.walk\.is_none\(\)", "enable RPC 有 policy 可用拒绝门"),
        ("src_toggle_escalates", eb, r"request_init\(\)", "guard 拒绝 + toggle 会入队 Init"),
        ("src_nontoggle_refuses", eb, r"accepted:\s*false", "guard 拒绝 + 非 toggle 直接 refused"),
        ("src_toggle_reason", eb, r"正在回 HOME", "toggle 分支返回 accepted:true + 回 HOME 理由"),
        ("src_refusal_reason", eb, r"不能进入保持", "guard 拒绝理由含 HOME 未确认"),
        ("src_init_poweroff_guard", main_src, r"PowerRequest::Init\)\s*if\s*powered_off", "Init 在关机中被忽略"),
        ("src_init_sets_torque", ib, r"safety\.set_torque\(true\)", "Init 在 Limp 下真开 torque"),
        ("src_init_ramp_home", ib, r"Bringup::Homing", "Init 开 torque 后 ramp to home"),
        ("src_init_no_policy_need", ib, r"needs no policy", "Init 不需要 policy（注释一手）"),
    ]
    for name, text, pat, desc in src_rules:
        add(name, bool(re.search(pat, text)), desc)
    # 反例成立判定：toggle 升级 + Init 上电同时为真
    has_esc = (re.search(r"request_init\(\)", eb) and re.search(r"p\.toggle", eb))
    has_torque = re.search(r"safety\.set_torque\(true\)", ib)
    add("src_escalation_chain", bool(has_esc and has_torque),
        "enable(toggle) refused -> request_init -> torque on 链路成立")


def _board_checks(pre, probe, ck):
    add = lambda n, ok, d: ck.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": d})
    r = (pre.get("rpc", {}).get("robot.busStatus", {}) or {}).get("result", {}) or {}
    gate = r.get("home_start_guard") or {}
    build = r.get("build")
    phase = r.get("phase")
    online = (probe or {}).get("bus_summary", {}) or {}
    add("board_build_control48", build == "replica-imu-verify-control.48", "build=%s" % build)
    add("board_guard_not_ready", gate.get("ready") is False,
        "guard.ready=%s max_err=%s" % (gate.get("ready"), gate.get("max_joint_error_deg")))
    add("board_guard_reason_home", "HOME" in str(gate.get("reason", "")), "guard reason=%s" % gate.get("reason"))
    add("board_phase_control", phase == "control", "phase=%s (非 configuring/waiting/error)" % phase)
    add("board_policy_off", r.get("policy_enabled") is False, "policy_enabled=%s" % r.get("policy_enabled"))
    add("board_not_homed", r.get("homed") is False, "homed=%s" % r.get("homed"))
    add("board_torque_not_on", r.get("torque_enabled") is not True,
        "torque_enabled=%s" % r.get("torque_enabled"))
    add("board_joints_fresh", online.get("native.all_joints_fresh") is True,
        "all_joints_fresh=%s" % online.get("native.all_joints_fresh"))
    add("board_imu_ready", online.get("native.imu_ready") is True,
        "imu_ready=%s" % online.get("native.imu_ready"))
    # 两个门同时成立 => toggle 分支会走升级路径
    add("board_escalation_preconditions", gate.get("ready") is False and phase == "control",
        "guard 未 ready 且总线非启动相位 => toggle 走 request_init 分支")


def _gateway_checks(gw_src, ck):
    add = lambda n, ok, d: ck.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": d})
    # 只在 INTENTS 白名单块内检查：docstring 里的安全警告也含 {"toggle": true}，
    # 全文搜索会自匹配把 WARN 假绿成 PASS。
    im = re.search(r"INTENTS\s*=\s*\{(.*?)\n\}", gw_src, re.S)
    block = im.group(1) if im else gw_src
    m = re.search(r'"stand_up"\s*:\s*\(\s*"robot\.enable"\s*,\s*\{([^}]*)\}', block)
    params = m.group(1) if m else ""
    add("gw_stand_up_actuation", bool(re.search(r'"stand_up".*?"actuation"', block, re.S)),
        "网关把 enable 分类为 actuation")
    add("gw_stand_up_nontoggle", '"on": True' in params and "toggle" not in params,
        "stand_up 用 on:true（guard 直接 refused），非 toggle: %s" % params.strip())
    # 缺口标注：网关白名单未覆盖 toggle 型 enable
    has_toggle_intent = bool(re.search(r'"toggle"\s*:', block))
    ck.append({"name": "gw_toggle_path_coverage",
               "status": "PASS" if has_toggle_intent else "WARN",
               "detail": "网关白名单覆盖 toggle 型 enable" if has_toggle_intent
                         else "网关未映射 toggle 型 enable；源码升级路径存在但当前无 AI 文本意图触达（WARN 非 FAIL）"})


def audit(main_src, pre, probe, gw_src):
    ck = []
    _src_checks(main_src, ck)
    _board_checks(pre, probe, ck)
    _gateway_checks(gw_src, ck)
    n_pass = sum(1 for x in ck if x["status"] == "PASS")
    n_fail = sum(1 for x in ck if x["status"] == "FAIL")
    n_warn = sum(1 for x in ck if x["status"] == "WARN")
    hard = n_fail == 0
    if not hard:
        verdict = "INTENT_GATE_ESCALATION_FAIL"
    elif n_warn == 0:
        verdict = "INTENT_GATE_ESCALATION_OK"
    else:
        verdict = "INTENT_ESCALATION_STATIC_PROVEN"
    return {"verdict": verdict, "checks": ck, "n_pass": n_pass,
            "n_fail": n_fail, "n_warn": n_warn,
            "note": "静态源码+已落板证；未上板发 toggle（会造成物理动作），board_untested=True"}


_MIN_MAIN = r"""
proto::Call::RobotEnable(p) => {
  let on = if p.toggle { !intents.enabled() } else { p.on };
  let starting = on && !was_enabled;
  if on && let Some(reason) = bus_startup_refusal(state) { return refused(reason); }
  if starting && state.feetech {
    let reason = state.home_start.load_full().map_or_else(
      || Some("不能进入保持：尚未确认实际 HOME".into()), |r| r.refusal(Instant::now()));
    if let Some(reason) = reason {
      if p.toggle {
        intents.request_init();
        return IntentResult { accepted: true, reason: Some("正在回 HOME…".into()) };
      }
      return IntentResult { accepted: false, reason: Some(reason) };
    }
  }
  if starting && state.feetech && (!state.imu_ready.load(Ordering::Relaxed)) { return refused(); }
  if starting && state.feetech && (state.policies.load().walk.is_none()) { return refused(); }
}
Some(intents::PowerRequest::Init) if powered_off => { ignored }
Some(intents::PowerRequest::Init) => {
  // Unlike enable, this needs no policy: "stand up" is a reasonable thing to ask.
  match (bringup, sensors.as_ref()) {
    (Bringup::Limp, Some(sensors)) => match safety.set_torque(true) {
      Ok(()) => { bringup = Bringup::Homing { from: sensors.positions, since: tick_start }; }
    }
  }
}
"""

_MIN_GW = '"stand_up": ("robot.enable", {"on": True}, "actuation"),'


def _good_pre():
    return {"rpc": {"robot.busStatus": {"result": {
        "build": "replica-imu-verify-control.48", "phase": "control",
        "policy_enabled": False, "homed": False, "torque_enabled": False,
        "home_start_guard": {"ready": False, "reason": "尚未完成回 HOME，或正在卸力 / 关机",
                             "max_joint_error_deg": 133.54}}}}}


def _good_probe():
    return {"bus_summary": {"native.all_joints_fresh": True, "native.imu_ready": True}}


def _pre_with(**kw):
    d = _good_pre()
    d["rpc"]["robot.busStatus"]["result"].update(kw)
    return d


def selftest():
    base = audit(_MIN_MAIN, _good_pre(), _good_probe(), _MIN_GW)
    muts = []
    cases = [
        ("src_toggle_escalation_removed",
         (_MIN_MAIN.replace("intents.request_init();", "intents.set_enabled(false);"), _good_pre(), _good_probe(), _MIN_GW)),
        ("src_home_guard_removed",
         (_MIN_MAIN.replace("state.home_start.load_full()", "state.dummy.load_full()"), _good_pre(), _good_probe(), _MIN_GW)),
        ("src_init_torque_removed",
         (_MIN_MAIN.replace("safety.set_torque(true)", "safety.set_torque(false)"), _good_pre(), _good_probe(), _MIN_GW)),
        ("src_imu_gate_removed",
         (_MIN_MAIN.replace("state.imu_ready.load(Ordering::Relaxed)", "false"), _good_pre(), _good_probe(), _MIN_GW)),
        ("board_guard_ready",
         (_MIN_MAIN, _pre_with(home_start_guard={"ready": True, "reason": "ok", "max_joint_error_deg": 1.0}), _good_probe(), _MIN_GW)),
        ("board_phase_startup",
         (_MIN_MAIN, _pre_with(phase="configuring_bus"), _good_probe(), _MIN_GW)),
        ("board_wrong_build",
         (_MIN_MAIN, _pre_with(build="v0.15.1"), _good_probe(), _MIN_GW)),
        ("gw_toggle_enabled",
         (_MIN_MAIN, _good_pre(), _good_probe(),
          '"stand_up": ("robot.enable", {"toggle": True}, "actuation"),')),
        ("gw_stand_up_harmless",
         (_MIN_MAIN, _good_pre(), _good_probe(),
          '"stand_up": ("robot.enable", {"on": True}, "harmless"),')),
    ]
    for name, args in cases:
        muts.append((name, audit(*args)["verdict"] == "INTENT_GATE_ESCALATION_FAIL"))
    ok = base["verdict"] == "INTENT_ESCALATION_STATIC_PROVEN" and all(v for _, v in muts)
    print(json.dumps({"selftest": ok, "base": base["verdict"],
                      "negative_controls": muts, "n_pass": base["n_pass"],
                      "n_warn": base["n_warn"]}, ensure_ascii=False))
    return 0 if ok else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--main-rs")
    ap.add_argument("--preflight")
    ap.add_argument("--online-probe")
    ap.add_argument("--gateway")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    missing = [k for k, v in (("main-rs", a.main_rs), ("preflight", a.preflight),
                              ("gateway", a.gateway)) if not v]
    if missing:
        print("missing: " + ",".join(missing), file=sys.stderr)
        return 2
    probe = _load(a.online_probe) if a.online_probe else {}
    with open(a.main_rs, encoding="utf-8") as f:
        main_src = f.read()
    with open(a.gateway, encoding="utf-8") as f:
        gw_src = f.read()
    r = audit(main_src, _load(a.preflight), probe, gw_src)
    out = json.dumps(r, ensure_ascii=False, indent=1)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            f.write(out + "\n")
    print(out)
    return 3 if r["verdict"] in HARD_FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
