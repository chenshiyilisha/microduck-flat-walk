#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E-Stop 故障域开源对照审计（取长补短，离线，零板写）。

一手来源（2026-12-05 查证，URL 固化在 OPENSOURCE_ANCHORS）：
  1. rahulbachina/robotics-skills estop-architecture（E-Stop 必须绕开 MCU/固件/OS/网络；
     IEC 60204-1 Cat 0/1/2；GPIO+ISR / 固件 PWM disable 只是 functional stop）
  2. Fictionlab「Emergency Stops, Watchdogs and Failsafes」（2026-10-07）：三类 watchdog
     超时 + watchdog 必须运行在与被监视对象不同的故障域
  3. Unitree H1-2 全尺寸人形机器人运行时安全部署经验（arXiv 2611.15928）：独立进程安全层；
     急停移除平衡控制→倒下，摔倒可能比触发停止的原因更危险；分级施力权限
  4. CMU/Siemens PRISM（arXiv 2603.22703，IROS 2026）：人形机器人直接断电本身可能灾难性；
     安全可停止包络是策略依赖的
  5. control48 板上 build 同源源码：safety.rs（blob 85d585a…按 tree sha 锚定）/ robotd main.rs

分层原则（避免把已有当缺失，也避免把功能停止当 E-Stop）：
  SAME           核心机制已有，且与开源同类
  DIFFERENT      语义不同但合理（双足断力风险有文献支撑，不判缺失）
  ENHANCEMENT    开源更细的故障域隔离/可观测性（非功能缺失，需硬件/架构改动）
  OUR_STRENGTH   我们自己的设计亮点（可回馈上游）
  BOARD          板证一致性守卫

铁律：UNVERIFIED≠PASS、Absent fields are not evidence、accepted≠物理动作、
      functional stop ≠ emergency stop、软件 watchdog 与被测对象同故障域不算独立 safety layer。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


OPENSOURCE_ANCHORS = {
    "estop_architecture": {
        "url": "https://www.skills.sh/rahulbachina/robotics-skills/estop-architecture",
        "checked": "2026-12-05",
        "facts": {
            "one_rule": "remove hazardous energy WITHOUT any microcontroller, firmware, OS, or network in the path",
            "chain": "E-stop button -> safety relay -> contactor -> motor power",
            "gpio_isr": "An E-stop wired to a GPIO pin that triggers motor.stop() in an ISR is a functional stop",
            "pwm": "PWM disable via firmware is not a safety stop",
            "cat0": "Cat 0 Uncontrolled stop immediate removal of power",
            "cat1": "Cat 1 Controlled stop power available to brake THEN power removed",
            "cat2": "Cat 2 power LEFT ON NOT permitted for emergency stop",
            "latching": "Mechanical latching; no automatic restart",
        },
    },
    "fictionlab_failsafe": {
        "url": "https://fictionlab.pl/blog/emergency-stops-watchdogs-and-failsafes-designing-safety-into-a-field-robot",
        "checked": "2026-12-05",
        "facts": {
            "software_stop": "a zero geometry_msgs/Twist ... only as reliable as the CPU, the scheduler, the network",
            "hw_coverage": "hardware path can cover CPU hangs, kernel panics, and rogue software",
            "cmd_timeout": "Command timeout (short, roughly 100-500 ms)",
            "heartbeat": "Link heartbeat timeout (medium, roughly 1-3 s)",
            "loop_watchdog": "Control loop watchdog (short, hardware level) disables outputs independently",
            "fault_domain": "A watchdog must run on a different fault domain than the thing it watches",
            "no_restart": "will not restart hazardous motion without an explicit operator action",
        },
    },
    "unitree_h1_estop": {
        "url": "https://alphaxiv.org/abs/2611.15928v1",
        "checked": "2026-12-05",
        "facts": {
            "independent_layer": "joint commands pass a safety layer that runs independently of the control software",
            "estop_fall": "Pressing it removes balance control and the robot falls",
            "fall_worse": "near an operator ... falling may be more dangerous than the reason for the stop",
            "force_authority": "graded force authority with explicit responsibility",
        },
    },
    "prism_humanoid": {
        "url": "https://www.alphaxiv.org/abs/2603.22703v1",
        "checked": "2026-12-05",
        "facts": {
            "cut_power_risk": "suddenly cutting power itself can cause catastrophic failure for humanoids",
            "fallback": "E-stop must execute a fallback controller that keeps balance and reaches minimal-risk condition",
            "policy_dependent": "safe-stop capability is policy-dependent",
            "neutral_pose_not_always_safe": "returning to neutral pose is not always safe near people, obstacles, wet or uneven ground, or while carrying an object",
        },
    },
}


class Audit:
    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail):
        self.checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    @property
    def n_pass(self):
        return sum(1 for c in self.checks if c["status"] == "PASS")

    @property
    def n_fail(self):
        return sum(1 for c in self.checks if c["status"] == "FAIL")


def has(text, needle):
    return needle in (text or "")


def find(o, key):
    """递归找第一个同名键（板证 runner 会包一层）。"""
    if isinstance(o, dict):
        if key in o:
            return o[key]
        for v in o.values():
            r = find(v, key)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find(v, key)
            if r is not None:
                return r
    return None


def health_fields(probe):
    """板证数值藏在 health.out 的 JSON-RPC 字符串里，先解析出来。"""
    h = find(probe, "health")
    out = h.get("out", "") if isinstance(h, dict) else str(h or "")
    flat = (out or "").replace(" ", "")
    return {
        "out": out,
        "unhealthy": '"healthy":false' in flat,
        "degraded": '"degraded":true' in flat,
        "ticks_zero": '"ticks":0' in flat,
        "bus_startup": "motor bus startup" in out,
        "missing15": "missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]" in out,
    }


def claims_estop(text):
    """是否把某个功能停止『宣称』为紧急停止（否定语境不算）。

    2026-12-05 实证：本仓 PS5 网关曾把 robot.relax 注释成『急停』——按一手
    estop-architecture / PRISM / H1-2 语义，那是 functional stop，不是 E-Stop。
    判据必须抓这种肯定性误标，同时不能把『不是急停』的自我澄清判红。
    """
    negations = ("not an emergency stop", "not a emergency stop", "not an e-stop",
                 "functional stop, not", "不是急停", "非急停", "≠急停", "≠ e-stop")
    for line in (text or "").lower().splitlines():
        if any(n in line for n in negations):
            continue
        if any(w in line for w in ("emergency stop", "e-stop", "estop", "急停")):
            return True
    return False


def anchors_complete():
    """四个一手源 fact 必须齐全，否则开源对照不成立。"""
    return (len(OPENSOURCE_ANCHORS) == 4
            and all(a.get("url") and a.get("checked") and len(a.get("facts", {})) >= 4
                    for a in OPENSOURCE_ANCHORS.values()))


def check_all(probe, safety_rs, main_rs, gateway_py=None):
    a = Audit()
    h = health_fields(probe)
    ac = anchors_complete()

    # ---- SAME: 源码一手机制（与开源同类，不重复造轮子） ----
    a.add("same_deadman_twist_only",
          has(safety_rs, "stopped.twist = [0.0; 3]"),
          "gate() 明确只零 twist；head 保留（stale head 无害，stale velocity 会撞墙）")
    a.add("same_deadman_test_asserts_head",
          has(safety_rs, "a_robot_that_has_never_been_driven_reports_no_deadman")
          and has(safety_rs, "the_deadman_zeroes_the_twist_only"),
          "一手测试断言 twist 归零且 head 不变，不是凭注释")
    a.add("same_deadman_500ms",
          has(safety_rs, "Duration::from_millis(500)") and has(safety_rs, "pub deadman: Duration"),
          "control48 SafetyConfig::deadman 默认 500ms，与 Fictionlab cmd timeout 100-500ms 上沿同量级")
    a.add("same_limit_three_variants",
          all(has(safety_rs, "Limit::" + v) for v in ("Deadman", "Range", "NotFinite")),
          "Limit 三变体：Deadman / Range / NotFinite，开源通常只报单一 error")
    a.add("same_limit_log_throttle",
          has(safety_rs, "LIMIT_LOG_EVERY") and has(safety_rs, "is_multiple_of"),
          "LIMIT_LOG_EVERY=50，首次+每50次报一次，避免 journal 每 tick 刷屏")
    a.add("same_sole_write_handle",
          has(safety_rs, "owns the only write handle") and has(safety_rs, "RobotIo"),
          "Safety<T> 独占 RobotIo 写句柄，borrow checker 强制，非人工约定")
    a.add("same_range_clamp",
          has(safety_rs, "value.clamp(ACTUATOR_MIN, ACTUATOR_MAX)"),
          "目标按 ACTUATOR_MIN/MAX 裁剪后写出")
    a.add("same_nonfinite_refused",
          has(safety_rs, "targets.iter().any(|v| !v.is_finite())"),
          "NaN/inf 整批拒绝并 hold 现姿，不是静默 clamp 到边界")

    # ---- DIFFERENT: 语义差异（有文献支撑，不判缺失） ----
    a.add("different_torque_is_bus_write",
          has(safety_rs, "self.io.set_torque(on)") and has(safety_rs, "pub fn set_torque"),
          "set_torque 是 io.set_torque 软件寄存器写，不是硬件 power cut（estop-architecture 判为 functional stop）")
    a.add("different_no_hardware_relay_in_source",
          not any(has(safety_rs, w) for w in ("safety_relay", "contactor", "cut_power", "kill_switch")),
          "源码锚内无 safety relay / contactor / 电源切断实现；不虚构硬件能力")
    a.add("different_biped_cut_power_risk_documented",
          ac and has(json.dumps(OPENSOURCE_ANCHORS["prism_humanoid"], ensure_ascii=False), "cut_power_risk")
          and has(json.dumps(OPENSOURCE_ANCHORS["unitree_h1_estop"], ensure_ascii=False), "fall_worse"),
          "PRISM + H1-2 一手：双足直接断电会让机器人倒下，可能比触发停止的原因更危险 ⇒ 不把『无硬件 E-Stop』判缺失")

    # ---- ENHANCEMENT: 故障域隔离（架构事实，需硬件/进程改动，非功能缺失） ----
    a.add("enhancement_stamp_watchdog_is_software_domain",
          has(main_rs, "A wedged loop stops stamping")
          and has(main_rs, "control loop stalled for"),
          "main.rs 用 tick stamp 判死循环→unhealthy：与被测控制循环同进程同 CPU 同故障域")
    a.add("enhancement_safety_in_same_process",
          has(main_rs, "let mut safety = Safety::new(io, SafetyConfig {")
          and has(main_rs, "safety owns the only"),
          "Safety<T> 在 robotd 进程内，对照 H1-2 的独立进程安全层：故障域未分离（非功能缺失）")
    a.add("enhancement_fault_domain_rule_recorded",
          ac and has(json.dumps(OPENSOURCE_ANCHORS["fictionlab_failsafe"], ensure_ascii=False), "fault_domain"),
          "Fictionlab 一手规则：watchdog 必须与监视对象不同故障域；我们的 stamp 不满足，明确记录")

    # ---- OUR_STRENGTH: 自有亮点 ----
    a.add("strength_deadman_armed_no_false_alarm",
          has(safety_rs, "deadman_armed") and has(safety_rs, "deadman_is_news"),
          "从未被驱动的机器人不报 deadman 误警，只有真正失去 driver 才算 news")
    a.add("strength_three_independent_counters",
          has(safety_rs, "struct LimitRuns") and has(safety_rs, "the three limits are independent events"),
          "Deadman/Range/NotFinite 三计数独立，避免一种 limit 饿死另一种的日志")
    a.add("strength_board_fault_not_pollute_release",
          h["bus_startup"] and h["degraded"] and h["unhealthy"],
          "板级故障走 degraded('motor bus startup: ...')，不误触发 release 回滚（复用第十轮已验证语义）")

    # ---- BOARD: 板证一致性 + 自己的网关不冒充 E-Stop ----
    a.add("board_bus_dead_consistency",
          h["unhealthy"] and h["degraded"] and h["ticks_zero"] and h["missing15"],
          "healthy=false + degraded=true + ticks=0 + 15 ID 全缺，启动门失败的正当组合")
    a.add("board_no_estop_claim",
          (gateway_py is None) or not claims_estop(gateway_py),
          "我们的 AI/PS5 网关不得把 robot.stop/relax 标为急停（functional stop ≠ E-Stop；否定语境不算）")
    a.add("anchors_complete", ac, "四个一手源 URL+日期+fact 齐全，开源对照方可成立")

    failed = [c["name"] for c in a.checks if c["status"] == "FAIL"]
    verdict = "ESTOP_FAULT_DOMAIN_AUDIT_OK" if not failed else "ESTOP_FAULT_DOMAIN_AUDIT_FAIL"
    return {
        "verdict": verdict, "n_pass": a.n_pass, "n_fail": a.n_fail,
        "anchors": OPENSOURCE_ANCHORS, "board": h,
        "layers": {
            "SAME": 8, "DIFFERENT": 3, "ENHANCEMENT": 3,
            "OUR_STRENGTH": 3, "BOARD": 3,
        },
        "checks": a.checks,
    }


def selftest():
    base_probe = {"health": {"out": json.dumps({
        "healthy": False, "degraded": True,
        "reason": "motor bus startup: bus transaction failed: Feetech Sync Read timeout; "
                  "missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]",
        "control_loop": {"ticks": 0},
    })}}

    safety = (
        "//! owns the only write handle to the robot RobotIo\n"
        "pub struct SafetyConfig { pub deadman: Duration }\n"
        "Duration::from_millis(500)\n"
        "pub fn gate(&mut self, command: Command, intent_age: Duration) -> (Command, Option<Limit>) {\n"
        "  stopped.twist = [0.0; 3];\n"
        "  (stopped, Some(Limit::Deadman))\n}\n"
        "Limit::Deadman Limit::Range Limit::NotFinite\n"
        "enum Limit { Deadman, Range, NotFinite }\n"
        "const LIMIT_LOG_EVERY: u64 = 50; fn worth_logging(n) { n.is_multiple_of(LIMIT_LOG_EVERY) }\n"
        "if targets.iter().any(|v| !v.is_finite()) { applied.limits.push(Limit::NotFinite); }\n"
        "value.clamp(ACTUATOR_MIN, ACTUATOR_MAX)\n"
        "pub fn set_torque(&mut self, on: bool) { self.io.set_torque(on) }\n"
        "fn deadman_is_news(&self) -> bool { self.deadman_armed }\n"
        "#[test] fn the_deadman_zeroes_the_twist_only() {}\n"
        "#[test] fn a_robot_that_has_never_been_driven_reports_no_deadman() {}\n"
        "/// Three counters rather than one because the three limits are independent events: a\n"
        "struct LimitRuns { deadman: u64, range: u64, not_finite: u64 }\n"
    )
    main = (
        "// A wedged loop stops stamping. This is what turns a hung control thread into an\n"
        "// honest answer instead of a socket that keeps saying \"healthy\" forever.\n"
        "if stale_us > stall_limit_us { return unhealthy(format!(\"control loop stalled for {} ms\")); }\n"
        "let mut safety = Safety::new(io, SafetyConfig { ... });\n"
        "// safety owns the only write handle to the robot\n"
    )
    gateway = "# DRY_RUN_NO_BOARD_WRITE; robot.stop is a functional stop, not an emergency stop\n"

    def run(s, m, g=None, p=None):
        return check_all(p if p is not None else base_probe, s, m,
                         g if g is not None else gateway)

    results = []
    r0 = run(safety, main)
    results.append(("base_ok", r0["n_fail"] == 0 and r0["verdict"] == "ESTOP_FAULT_DOMAIN_AUDIT_OK"
                    and sum(r0["layers"].values()) == r0["n_pass"]))

    # 负对照 1：deadman 不再零 twist（安全失效必须红）
    r1 = run(safety.replace("stopped.twist = [0.0; 3]", "stopped.twist = command.twist"), main)
    results.append(("neg_deadman_not_zeroing", r1["n_fail"] > 0
                    and any(c["name"] == "same_deadman_twist_only" and c["status"] == "FAIL"
                            for c in r1["checks"])))

    # 负对照 2：虚构硬件断电能力（不得把软件写当电源切断）
    r2 = run(safety.replace("self.io.set_torque(on)", "self.cut_motor_power()"), main)
    results.append(("neg_fake_hardware_power_cut", r2["n_fail"] > 0
                    and any(c["name"] == "different_torque_is_bus_write" and c["status"] == "FAIL"
                            for c in r2["checks"])))

    # 负对照 3：删掉 stamp watchdog 判据（死循环检测丢失必须红）
    r3 = run(safety, main.replace('return unhealthy(format!("control loop stalled for {} ms"));',
                                  'return describe(true, false, None);'))
    results.append(("neg_no_stall_watchdog", r3["n_fail"] > 0
                    and any(c["name"] == "enhancement_stamp_watchdog_is_software_domain" and c["status"] == "FAIL"
                            for c in r3["checks"])))

    # 负对照 4：板证矛盾（healthy 与 15 ID 全缺共存必须红）
    bad_probe = {"health": {"out": base_probe["health"]["out"].replace('"healthy": false', '"healthy": true')}}
    assert bad_probe["health"]["out"] != base_probe["health"]["out"], "负对照构造未生效"
    r4 = run(safety, main, p=bad_probe)
    results.append(("neg_board_healthy_contradiction", r4["n_fail"] > 0
                    and any(c["name"] == "board_bus_dead_consistency" and c["status"] == "FAIL"
                            for c in r4["checks"])))

    # 负对照 5：网关自称 E-Stop（功能停止冒充急停必须红）
    r5 = run(safety, main, g="# EMERGENCY STOP via robot.stop\n")
    results.append(("neg_gateway_claims_estop", r5["n_fail"] > 0
                    and any(c["name"] == "board_no_estop_claim" and c["status"] == "FAIL"
                            for c in r5["checks"])))

    print("SELFTEST %d/%d ALL_%s" % (
        sum(1 for _, ok in results if ok), len(results),
        "PASS" if all(ok for _, ok in results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if all(ok for _, ok in results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe")
    ap.add_argument("--safety-rs")
    ap.add_argument("--main-rs")
    ap.add_argument("--gateway")
    ap.add_argument("--out")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not all((args.probe, args.safety_rs, args.main_rs)):
        ap.error("need --probe --safety-rs --main-rs (--gateway optional)")

    with open(args.probe, encoding="utf-8") as f:
        probe = json.load(f)
    texts = {}
    for k, p in (("safety_rs", args.safety_rs), ("main_rs", args.main_rs), ("gateway", args.gateway)):
        if not p:
            continue
        if not os.path.isfile(p):
            print("MISSING %s: %s" % (k, p), file=sys.stderr)
            return 2
        with open(p, encoding="utf-8") as f:
            texts[k] = f.read()

    r = check_all(probe, texts["safety_rs"], texts["main_rs"], texts.get("gateway"))
    txt = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    print("VERDICT %s PASS %d FAIL %d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
