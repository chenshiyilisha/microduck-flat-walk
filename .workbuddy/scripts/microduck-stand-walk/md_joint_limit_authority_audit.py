#!/usr/bin/env python3
"""关节限位权威表审计：订正"无上位机权威表"结论 + 标注 HOME ramp 无路径规划。

一手依据（control48 = 板上 build replica-imu-verify-control.48 对应源码代）：
  - duck-control/src/feetech.rs:1228 target_raw()：每次写目标 clamp 到 [min_rad,max_rad]，
    NaN 拒写，clamp 计数进 command_clamps_total；注释明确 "Clamp to measured
    mechanical limits, never wrap a single-turn joint across its hard stop"。
  - duck-control/src/feetech.rs:1319 validate()：15 关节齐全、min<max finite、
    HOME 必须落在 [min,max] 内、两端 raw 不得跨单圈编码器 0..4095。
  - robotd/src/feetech_commissioning.rs:425/970：标定时验证两端点、移动命令拒绝
    "exceeds this joint's saved physical limits"。
  - robotd/src/main.rs:127/1730 HOME_RAMP=2s、homing_target() 逐关节线性插值，
    无路径/碰撞规划；目标经 safety.apply -> target_raw 只钳端点不钳中间构型。

重要订正：上一轮 B20 基于 pollen v0.15.1 的 safety.rs 得出"源码只有舵机行程 clamp、
无上位机零位/限位表、坐实零位掉电丢风险"——这是源码代误判。control48 在 feetech 层
有完整每关节物理限位权威表（存于 calibration.toml）。零位掉电丢风险仍未解除
（12-02 0x0B applied 15/15 offset_changed 但当前仍样机指纹），但机制要按本源码代重述。

判定：JOINT_LIMIT_AUTHORITY_PRESENT_HOMEPATH_UNPLANNED
  硬判据全过 + 1 WARN（HOME ramp 无路径规划）=> authority present, path unplanned。
  任一硬判据失败 => FAIL。不判 PASS：物理重校窗口未开、ramp 未实跑。
"""
import argparse
import json
import re
import sys

HARD_FAIL = ("JOINT_LIMIT_AUTHORITY_AUDIT_FAIL",)


def _load(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _src_checks(feetech_src, commission_src, main_src, ck):
    add = lambda n, ok, d: ck.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": d})
    fr = feetech_src
    # target_raw 函数体（局部截取防全局误匹配）
    m = re.search(r"pub fn target_raw\(&self, radians: f64\).*?\n    \}", fr, re.S)
    tr = m.group(0) if m else ""
    # validate 函数体
    m2 = re.search(r"pub fn validate\(&self\) -> Result<\(\)>.*?\n    \}", fr, re.S)
    va = m2.group(0) if m2 else ""
    # homing_target 函数体
    m3 = re.search(r"fn homing_target\(&self, now: Instant\).*?\n    \}", main_src, re.S)
    ht = m3.group(0) if m3 else ""
    rules = [
        ("src_target_raw_exists", tr, r"radians\.clamp\(min,\s*max\)", "写目标钳到实测机械限位"),
        ("src_target_raw_nan", tr, r"!radians\.is_finite\(\)", "非有限角度拒写"),
        ("src_target_raw_encoder", tr, r"0\.0\.\.=4095\.0", "单圈编码器边界校验"),
        ("src_target_raw_clamp_flag", tr, r"bounded != radians", "返回是否发生 clamp"),
        ("src_validate_15", va, r"joints\.len\(\) != NUM_JOINTS", "validate 要求 15 关节"),
        ("src_validate_limits", va, r"min\.is_finite\(\) && max\.is_finite\(\) && min < max", "validate 要求有限且 min<max"),
        ("src_validate_home", va, r"contains\(&crate::deployment::home\(\)\[i\]\)", "validate 要求 HOME 落在限位内"),
        ("src_validate_encoder", va, r"calibrated limits cross the single-turn encoder boundary", "validate 拒绝跨编码器边界"),
        ("src_apply_clamp_counter", fr, r"command_clamps_total", "apply 累计 clamp 次数"),
        ("src_commission_limits", commission_src, r"saved physical limits", "commissioning 拒绝超限 raw 目标"),
        ("src_ramp_linear", ht, r"from\[i\] \+ \(.*?home\(\)\[i\] - from\[i\]\) \* t", "HOME ramp 逐关节线性插值"),
        ("src_ramp_2s", main_src, r"HOME_RAMP:\s*Duration = Duration::from_secs\(2\)", "ramp 固定 2 秒"),
    ]
    for name, text, pat, desc in rules:
        add(name, bool(re.search(pat, text)), desc)
    # 路径规划缺失：homing_target 函数体内不得出现碰撞/规划相关符号，出现则订正结论失效
    planner = bool(re.search(r"collision|obstacle|trajectory|path_plan|self_collision", ht, re.I))
    add("src_ramp_no_path_planning", not planner,
        "ramp 函数体无碰撞/路径规划（端点钳制≠中间构型安全）")


def _toml_checks(toml_text, ck):
    add = lambda n, ok, d: ck.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": d})
    rows = re.findall(r"\[\[joints\]\](.*?)(?=\n\[\[joints\]\]|\Z)", toml_text, re.S)
    add("toml_15_joints", len(rows) == 15, "joints=%d" % len(rows))
    def field(row, k):
        m = re.search(r"^%s\s*=\s*(.+)$" % re.escape(k), row, re.M)
        return m.group(1).strip() if m else None
    ok_cal = ok_lim = ok_raw = ok_dir = 0
    lints = []
    for row in rows:
        try:
            lo, hi = float(field(row, "min_rad")), float(field(row, "max_rad"))
            raw, direc = int(field(row, "zero_raw")), int(field(row, "direction"))
            ok_lim += int(lo < hi and all(map(lambda x: x == x, (lo, hi))))
            ok_raw += int(0 <= raw <= 4095)
            ok_dir += int(direc in (-1, 1))
            ok_cal += int(field(row, "calibrated") == "true")
            lints.append((field(row, "name"), lo, hi))
        except (TypeError, ValueError):
            pass
    add("toml_all_calibrated", ok_cal == 15, "calibrated=%d/15" % ok_cal)
    add("toml_finite_minmax", ok_lim == 15, "finite min<max=%d/15" % ok_lim)
    add("toml_zero_raw_range", ok_raw == 15, "zero_raw in 0..4095=%d/15" % ok_raw)
    add("toml_direction_pm1", ok_dir == 15, "direction in {-1,1}=%d/15" % ok_dir)
    q = re.search(r"imu_mount_quat\s*=\s*\[([^\]]+)\]", toml_text)
    norm = sum(float(x) ** 2 for x in q.group(1).split(",")) if q else 0.0
    add("toml_imu_quat_unit", abs(norm - 1.0) < 1e-6, "quat norm=%.6f" % norm)
    add("toml_motion_disabled", bool(re.search(r"^motion_enabled\s*=\s*false", toml_text, re.M)),
        "motion_enabled=false（安全默认）")


def _board_checks(pre, ck, health=None):
    add = lambda n, ok, d: ck.append({"name": n, "status": "PASS" if ok else "FAIL", "detail": d})
    r = (pre.get("rpc", {}).get("robot.busStatus", {}) or {}).get("result", {}) or {}
    native = r.get("native", {}) or {}
    guard = r.get("home_start_guard", {}) or {}
    add("board_build_control48", r.get("build") == "replica-imu-verify-control.48", "build=%s" % r.get("build"))
    clamps = native.get("command_clamps_total")
    add("board_clamps_exposed", isinstance(clamps, int), "command_clamps_total=%s" % clamps)
    add("board_clamps_zero_idle", clamps == 0,
        "clamps=0（policy/ ramp 未启，限位从未触发；非'限位无效'）")
    add("board_15_fresh", native.get("all_joints_fresh") is True and len(native.get("joints") or []) == 15,
        "fresh=%s joints=%d" % (native.get("all_joints_fresh"), len(native.get("joints") or [])))
    add("board_torque_off", r.get("torque_enabled") is not True, "torque=%s" % r.get("torque_enabled"))
    add("board_guard_not_ready", guard.get("ready") is False,
        "guard.ready=%s max_err=%s" % (guard.get("ready"), guard.get("max_joint_error_deg")))
    # healthy=true 蕴含固件 validate() 已通过（含 HOME 落在限位内）
    h = (health or {}).get("health_parsed") or pre.get("health") or \
        pre.get("rpc", {}).get("robot.health", {}) or {}
    healthy = h.get("healthy") if isinstance(h, dict) else None
    if healthy is None:
        ck.append({"name": "board_healthy_implies_validate", "status": "WARN",
                   "detail": "证据无 health.healthy；不能由此断言 validate() 已过"})
    else:
        add("board_healthy_implies_validate", healthy is True,
            "healthy=%s ⇒ 固件 validate() 已接受限位表与 HOME" % healthy)
    # WARN：订正历史结论
    ck.append({"name": "prior_no_authority_obsolete", "status": "WARN",
               "detail": "B20 基于 pollen v0.15.1 的'无上位机权威表'结论已由 control48 feetech.rs 推翻"})


def audit(feetech_src, commission_src, main_src, toml_text, pre, health=None):
    ck = []
    _src_checks(feetech_src, commission_src, main_src, ck)
    _toml_checks(toml_text, ck)
    _board_checks(pre, ck, health)
    n_pass = sum(1 for x in ck if x["status"] == "PASS")
    n_fail = sum(1 for x in ck if x["status"] == "FAIL")
    n_warn = sum(1 for x in ck if x["status"] == "WARN")
    verdict = ("JOINT_LIMIT_AUTHORITY_AUDIT_FAIL" if n_fail else
               "JOINT_LIMIT_AUTHORITY_PRESENT_HOMEPATH_UNPLANNED")
    return {"verdict": verdict, "checks": ck, "n_pass": n_pass,
            "n_fail": n_fail, "n_warn": n_warn,
            "note": "权威表存在且写路径钳制；HOME ramp 无中间构型规划；未实跑，物理门仍关"}


_MIN_FEETECH = r"""
    pub fn target_raw(&self, radians: f64) -> Result<(u16, bool)> {
      if !self.calibrated || !radians.is_finite() { return Err(error("bad")); }
      let (Some(min), Some(max)) = (self.min_rad, self.max_rad) else { return Err(error("missing")); };
      let bounded = radians.clamp(min, max);
      let raw = self.raw_position(bounded).round();
      if !raw.is_finite() || !(0.0..=4095.0).contains(&raw) { return Err(error("range")); }
      Ok((raw as u16, bounded != radians))
    }
    pub fn validate(&self) -> Result<()> {
      if self.joints.len() != NUM_JOINTS { return Err(error("count")); }
      if min.is_finite() && max.is_finite() && min < max {
        if [min,max].iter().any(|q| !(0.0..=4095.0).contains(&self.raw_position(*q).round())) {
          return Err(error("calibrated limits cross the single-turn encoder boundary"));
        }
        if !(min..=max).contains(&crate::deployment::home()[i]) { return Err(error("home")); }
      }
      Ok(())
    }
    fn apply(&mut self) { self.command_clamps_total += 1; }
"""
_MIN_COMM = 'let _ = "requested raw position exceeds this joint\'s saved physical limits";'
_MIN_MAIN = r"""
const HOME_RAMP: Duration = Duration::from_secs(2);
    fn homing_target(&self, now: Instant) -> Option<[f64; NUM_JOINTS]> {
      let t = now.duration_since(*since).as_secs_f64() / HOME_RAMP.as_secs_f64();
      for (i, slot) in target.iter_mut().enumerate() {
        *slot = from[i] + (duck_control::deployment::home()[i] - from[i]) * t;
      }
      Some(target)
    }
"""
_MIN_TOML = """
motion_enabled = false
imu_mount_quat = [0.617113308, -0.595202723, 0.331710076, -0.393539463]
""" + "\n".join(
    '[[joints]]\nname="j%d"\nid=%d\nzero_raw=2048\ndirection=-1\ncalibrated=true\nmin_rad=-1.0\nmax_rad=1.0' % (i, 20 + i)
    for i in range(15))


def _good_pre():
    return {"rpc": {"robot.busStatus": {"result": {
        "build": "replica-imu-verify-control.48", "torque_enabled": False,
        "home_start_guard": {"ready": False, "max_joint_error_deg": 133.54},
        "native": {"all_joints_fresh": True, "command_clamps_total": 0,
                   "joints": [{}] * 15}}}},
        "health": {"healthy": True}}


def _pre_with(**kw):
    d = _good_pre()
    d["rpc"]["robot.busStatus"]["result"].update(kw)
    return d


def selftest():
    base = audit(_MIN_FEETECH, _MIN_COMM, _MIN_MAIN, _MIN_TOML, _good_pre())
    cases = [
        ("src_clamp_removed", (_MIN_FEETECH.replace("radians.clamp(min, max)", "radians"), _MIN_COMM, _MIN_MAIN, _MIN_TOML, _good_pre())),
        ("src_nan_guard_removed", (_MIN_FEETECH.replace("!radians.is_finite()", "false"), _MIN_COMM, _MIN_MAIN, _MIN_TOML, _good_pre())),
        ("src_validate_home_removed", (_MIN_FEETECH.replace("contains(&crate::deployment::home()[i])", "contains(&0.0)"), _MIN_COMM, _MIN_MAIN, _MIN_TOML, _good_pre())),
        ("src_clamp_counter_removed", (_MIN_FEETECH.replace("self.command_clamps_total += 1", "let _ = 0"), _MIN_COMM, _MIN_MAIN, _MIN_TOML, _good_pre())),
        ("src_ramp_planner_added", (_MIN_FEETECH, _MIN_COMM, _MIN_MAIN.replace("*slot = from[i]", "collision_check(i); *slot = from[i]"), _MIN_TOML, _good_pre())),
        ("toml_joints_14", (_MIN_FEETECH, _MIN_COMM, _MIN_MAIN, _MIN_TOML.replace('\n[[joints]]\nname="j14"', ""), _good_pre())),
        ("toml_limits_crossed", (_MIN_FEETECH, _MIN_COMM, _MIN_MAIN, _MIN_TOML.replace("min_rad=-1.0\nmax_rad=1.0", "min_rad=2.0\nmax_rad=1.0"), _good_pre())),
        ("toml_direction_bad", (_MIN_FEETECH, _MIN_COMM, _MIN_MAIN, _MIN_TOML.replace("direction=-1", "direction=0"), _good_pre())),
        ("board_wrong_build", (_MIN_FEETECH, _MIN_COMM, _MIN_MAIN, _MIN_TOML, _pre_with(build="v0.15.1"))),
        ("board_clamps_hidden", (_MIN_FEETECH, _MIN_COMM, _MIN_MAIN, _MIN_TOML,
                                  {"rpc": {"robot.busStatus": {"result": dict(_good_pre()["rpc"]["robot.busStatus"]["result"], native={"joints": [{}] * 15})}}, "health": {"healthy": True}})),
    ]
    muts = [(n, audit(*a)["verdict"] == "JOINT_LIMIT_AUTHORITY_AUDIT_FAIL") for n, a in cases]
    ok = base["verdict"] == "JOINT_LIMIT_AUTHORITY_PRESENT_HOMEPATH_UNPLANNED" and all(v for _, v in muts)
    print(json.dumps({"selftest": ok, "base": base["verdict"], "negative_controls": muts,
                      "n_pass": base["n_pass"], "n_warn": base["n_warn"]}, ensure_ascii=False))
    return 0 if ok else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--feetech-rs")
    ap.add_argument("--commission-rs")
    ap.add_argument("--main-rs")
    ap.add_argument("--calibration-toml")
    ap.add_argument("--preflight")
    ap.add_argument("--health-json", help="CLI health 证据，含 health_parsed.healthy")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    for k in ("feetech-rs", "commission-rs", "main-rs", "calibration-toml", "preflight"):
        if not getattr(a, k.replace("-", "_")):
            print("missing " + k, file=sys.stderr)
            return 2
    rd = lambda p: open(p, encoding="utf-8").read()
    r = audit(rd(a.feetech_rs), rd(a.commission_rs), rd(a.main_rs),
              rd(a.calibration_toml), _load(a.preflight),
              _load(a.health_json) if a.health_json else None)
    out = json.dumps(r, ensure_ascii=False, indent=1)
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            f.write(out + "\n")
    print(out)
    return 3 if r["verdict"] in HARD_FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
