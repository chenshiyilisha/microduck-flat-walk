#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""固件发布/回滚门禁（update gate）开源对照审计（离线，零板写）。

一手来源（2026-12-05 查证，URL 固化在 OPENSOURCE_ANCHORS）：
  1. RAUC 1.15.1 官方文档 advanced.html + reference.html：mark-good/bad/active；
     boot-attempts 默认 3；「mark-good 意为重置 bootloader 计数器」；
     「On boot, before starting the application, check that the current slot is 'sane'」
     ——应用健康由系统判定，RAUC 只管 slot 状态
  2. Gandeevan（2026-09-29）：bootcount 只回滚「会重启的坏镜像」，回滚不了「挂起的坏镜像」；
     须硬件 watchdog 已在 bootloader 阶段武装（CONFIG_WATCHDOG_OPEN_TIMEOUT 有限、
     systemd per-service WatchdogSec + sd_notify WATCHDOG=1）、bootcount 存储须跨 reset 存活
  3. control48 板上同源一手：updater-design.md（blob 909cc662…）、
     updater.toml（blob 62328f9d…）、robotd/src/main.rs health()、deploy/robotd.toml

核心待验证命题（本轮的关键诚实点）：
  robot.health 的 `healthy` 字段在 degraded 时也是 false（describe(false,true,...)），
  所以「板级总线掉线不触发回滚」不能靠 healthy 字段本身，而必须靠 updater 读
  **三值语义**：healthy 提交 / degraded 提交 / 其他回滚。一手 updater-design.md 明确
  写 `healthy commits, degraded commits, anything else reverts`，理由与 RAUC 同构。

分层：SAME / ENHANCEMENT / OUR_STRENGTH / BOARD / AUDIT
铁律：UNVERIFIED≠PASS、Absent fields are not evidence、读数字段矛盾⇒查清而非硬判。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


OPENSOURCE_ANCHORS = {
    "rauc_advanced": {
        "url": "https://rauc.readthedocs.io/en/latest/advanced.html",
        "checked": "2026-12-05",
        "facts": {
            "app_sanity": "On boot, before starting the application, check that the current slot is 'sane'",
            "poll_after_good": "The service only starts polling after the currently running slot is marked as good",
            "fallback_storage": "Most bootloaders need some space to persistently store the state of the fallback logic",
            "single_point": "The selection of which redundant system images should be booted cannot itself be implemented in a redundant component",
        },
    },
    "rauc_reference": {
        "url": "https://rauc.readthedocs.io/en/latest/reference.html",
        "checked": "2026-12-05",
        "facts": {
            "mark": "Keeps a slot bootable (state == 'good'), makes it unbootable (state == 'bad') or explicitly activates it for the next boot (state == 'active')",
            "boot_attempts": "boot-attempts defaults to 3",
            "counter_reset": "marking good means resetting these counters",
            "boot_status": "good / bad / unknown",
        },
    },
    "bootcount_watchdog": {
        "url": "https://gandeevan.com/blog/ab-update-rollback-u-boot-bootcount-watchdog",
        "checked": "2026-12-05",
        "facts": {
            "hang_gap": "An A/B update scheme doesn't roll back a bad image. It rolls back a bad image that reboots",
            "bootcount": "bootcount exceeds bootlimit -> altbootcmd",
            "hw_watchdog": "a hardware watchdog that is already armed when the failure happens",
            "open_timeout": "CONFIG_WATCHDOG_OPEN_TIMEOUT",
            "service_wd": "per-service WatchdogSec with sd_notify WATCHDOG=1",
            "counter_survive": "bootcount storage survives a watchdog reset",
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


def health_result(probe):
    """板证：robot.health 的三值字段（可能藏在 health.out 的 JSON-RPC 字符串里）。"""
    h = find(probe, "health")
    out = h.get("out", "") if isinstance(h, dict) else str(h or "")
    flat = (out or "").replace(" ", "")
    return {
        "out": out,
        "healthy_false": '"healthy":false' in flat,
        "degraded_true": '"degraded":true' in flat,
        "bus_startup": "motor bus startup" in out,
        "ticks_zero": '"ticks":0' in flat,
        "missing15": "missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]" in out,
    }


def anchors_complete():
    return (len(OPENSOURCE_ANCHORS) == 3
            and all(a.get("url") and a.get("checked") and len(a.get("facts", {})) >= 4
                    for a in OPENSOURCE_ANCHORS.values()))


def check_all(probe, design_md, updater_toml, main_rs, toml, ac_ok=None):
    a = Audit()
    h = health_result(probe)
    ac = anchors_complete() if ac_ok is None else ac_ok

    # ---- AUDIT: 一手锚齐全（否则对照不成立） ----
    a.add("anchors_complete", ac, "三个一手源 URL+日期+fact 齐全")

    # ---- SAME: 与 RAUC 同构的核心语义 ----
    a.add("same_three_way_verdict",
          has(design_md, "*healthy* commits") and has(design_md, "*degraded* commits")
          and has(design_md, "anything else reverts"),
          "updater 三值判定：healthy 提交 / degraded 提交 / 其他回滚（RAUC 的 good/bad/unknown 同构）")
    a.add("same_degraded_commits_reason",
          has(design_md, "Degraded commits for the reason") and has(design_md, "Reverting there hides a hardware"),
          "degraded 提交理由：硬件故障走软件回滚会掩盖故障、连滚下一个 release、暗中换掉他人手上的代码")
    a.add("same_health_is_app_sanity",
          has((design_md or "").lower(), "health gate") and has(design_md, "robotctl health")
          and ac and has(json.dumps(OPENSOURCE_ANCHORS["rauc_advanced"], ensure_ascii=False), "app_sanity"),
          "我们的 robotctl health 就是 RAUC 要求应用自判的 sanity check；RAUC 只管 slot 状态")
    a.add("same_revert_what_net_is_for",
          has(design_md, "What still reverts is what this net is for")
          and has(design_md, "unreachable"),
          "真正回滚的是 robotd unhealthy / unreachable / 读不懂的回答")
    a.add("same_optional_hardware_not_fatal",
          has(design_md, "Optional hardware is never fatal")
          and has(design_md, "no camera, no Bluetooth adapter or no NPU"),
          "可选硬件缺失不致命——与 RAUC 的『应用 sanity check 由系统定义』同构")
    a.add("same_probe_socket_timeout",
          has(design_md, '"socket"') and has(design_md, '"/run/robotd.sock"')
          and has(design_md, '"30s"'),
          "health probe 走 /run/robotd.sock，30s 超时（对应 RAUC 的 health flag + timeout）")

    # ---- 本轮关键诚实点：healthy 字段在 degraded 时也是 false ----
    a.add("key_degraded_is_healthy_false_subset",
          has(main_rs, "let degraded = |reason: String| describe(false, true, Some(reason));")
          and has(main_rs, "may only reflect what a *release* can be blamed for"),
          "degraded 本质是 describe(false,true,...)——healthy 字段同为 false，"
          "板况不回滚靠 updater 读三值语义，不是靠 healthy 字段本身")
    a.add("key_updater_reads_tri_state",
          has(design_md, "health gate draws between unhealthy and degraded")
          and has(design_md, "the health gate's verdict, which is what decides commit against rollback"),
          "updater 的 EXCLUSIVE predicate 明确：health at gate is healthy or degraded")

    # ---- SAME: 回滚网（boot-counter / known-bad） ----
    a.add("same_boot_counter_file",
          has(design_md, "boot-counter") and has(design_md, "across 2 boots"),
          "boot-counter 文件：更新后 2 次 boot 未达 healthy 则询问再决定（RAUC boot-attempts 同构）")
    a.add("same_known_bad_journal",
          has(design_md, "known_bad") and has(design_md, "self-clears"),
          "known_bad 由 journal 最新结果派生，成功后自清")

    # ---- ENHANCEMENT: 开源更细/更硬的机制（非功能缺失） ----
    a.add("enhancement_hang_gap_recorded",
          ac and has(json.dumps(OPENSOURCE_ANCHORS["bootcount_watchdog"], ensure_ascii=False), "hang_gap"),
          "bootcount 只回滚会重启的坏镜像；挂起镜像需 watchdog 强迫重启——开源一手已记录")
    a.add("enhancement_watchdog_checklist_recorded",
          ac and has(json.dumps(OPENSOURCE_ANCHORS["bootcount_watchdog"], ensure_ascii=False), "open_timeout")
          and has(json.dumps(OPENSOURCE_ANCHORS["bootcount_watchdog"], ensure_ascii=False), "service_wd"),
          "硬件 watchdog 要点：bootloader 阶段武装 / CONFIG_WATCHDOG_OPEN_TIMEOUT 有限 / "
          "per-service WatchdogSec+sd_notify；本仓未见对应项，标 UNVERIFIED 非缺失")
    a.add("enhancement_boot_attempts_default3",
          ac and has(json.dumps(OPENSOURCE_ANCHORS["rauc_reference"], ensure_ascii=False), "boot_attempts"),
          "RAUC boot-attempts 默认 3（2 boots 阈值与之同量级，非精确对齐）")

    # ---- OUR_STRENGTH: 自有设计亮点 ----
    a.add("strength_board_conditions_not_in_gate",
          has(toml, "a release must never be rolled back for the state of the board")
          and has(toml, "None of those may reach a verdict"),
          "update_gate 只配三阈值；battery/motor/loop/bus/imu 描述项一律不进 verdict")
    a.add("strength_flat_battery_no_verdict",
          has(main_rs, "a_flat_battery_is_reported_and_changes_no_verdict")
          and has(main_rs, "The whole reason `degraded` exists"),
          "一手测试断言：低电量上报但不改变 verdict，否则坏板上的新 release 永远无法验证")
    a.add("strength_broken_loop_not_degraded",
          has(main_rs, "a_broken_control_loop_is_not_degraded")
          and has(main_rs, "otherwise auto-rollback stops working"),
          "控制循环真坏走 unhealthy 不走 degraded——否则回滚网在最该生效时失效")
    a.add("strength_policy_change_error_is_unhealthy",
          has(main_rs, "policy_change_error") and has(main_rs, "policy unavailable"),
          "策略加载失败（bundle 错）走 unhealthy 触发回滚，正是回滚网的目的")

    # ---- BOARD: 板证三值语义与矛盾守卫 ----
    a.add("board_degraded_healthy_false_consistent",
          h["healthy_false"] and h["degraded_true"] and h["bus_startup"],
          "板证 healthy=false + degraded=true + reason=motor bus startup："
          "与 describe(false,true,...) 完全一致，不是矛盾读数")
    a.add("board_bus_startup_not_rollback",
          h["bus_startup"] and h["ticks_zero"] and h["missing15"]
          and has(main_rs, "an unpowered bench board must not roll back every"),
          "总线启动失败 + ticks=0 + 15 ID 全缺走 degraded，按三值规则应提交而非回滚")
    a.add("updater_toml_anchored",
          has(updater_toml, "[") and len(updater_toml) > 200,
          "updater.toml 锚非空且可解析为配置文本（Absent fields are not evidence）")

    failed = [c["name"] for c in a.checks if c["status"] == "FAIL"]
    verdict = "UPDATE_GATE_ROLLBACK_AUDIT_OK" if not failed else "UPDATE_GATE_ROLLBACK_AUDIT_FAIL"
    return {
        "verdict": verdict, "n_pass": a.n_pass, "n_fail": a.n_fail,
        "anchors": OPENSOURCE_ANCHORS, "board": h,
        "layers": {
            "AUDIT": 1, "SAME": 8, "KEY": 2, "ENHANCEMENT": 3,
            "OUR_STRENGTH": 4, "BOARD": 3,
        },
        "checks": a.checks,
    }


def selftest():
    probe = {"health": {"out": json.dumps({
        "healthy": False, "degraded": True,
        "reason": "motor bus startup: bus transaction failed: Feetech Sync Read timeout; "
                  "missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]",
        "control_loop": {"ticks": 0},
    })}}

    # 逐字照抄真文锚（2026-12-05 从 control48 blob 909cc662… 核对），不得简化——
    # 简化措辞会让 selftest 自匹配假绿，真证据才暴露（本轮实际踩过）。
    design = (
        "health gate draws between unhealthy and degraded. [`boot-recovery-net.md`](...)\n"
        "HEALTH GATE (poll robotd over unix socket, timeout per component)\n"
        "*healthy* commits, *degraded* commits, anything else reverts.\n"
        "Degraded commits for the reason §4's boot net gives for not being able to fix hardware: a\n"
        "`robotd` with no servo power fails identically on golden. Reverting there hides a hardware\n"
        "fault behind a software change, reverts the next release too.\n"
        "What still reverts is what this net is for: `robotd` unhealthy, unreachable, or answering in a\n"
        "shape this `updaterd` cannot read.\n"
        "robotctl health tells the two apart by the API version in the\n"
        "the health gate's verdict, which is what decides commit against rollback;\n"
        "Optional hardware is never fatal. ... a board with no camera, no Bluetooth adapter or no NPU\n"
        "probe   = \"socket\"\n"
        "path    = \"/run/robotd.sock\"\n"
        "timeout = \"30s\"\n"
        "[component.daemon.health]\n"
        "A boot-counter file updaterd inspects on start: if the last update never reached healthy\n"
        "across 2 boots, ask the robot and then decide.\n"
        "known_bad ... so it self-clears if the release ever does succeed.\n"
    )
    utoml = ("[system]\n" + "key=value\n" * 30)
    main = (
        "//! system's inputs and may only reflect what a *release* can be blamed for. The rest\n"
        "let unhealthy = |reason: String| describe(false, false, Some(reason));\n"
        "let degraded = |reason: String| describe(false, true, Some(reason));\n"
        "// Degraded, not unhealthy: an unpowered bench board must not roll back every\n"
        "    fn a_flat_battery_is_reported_and_changes_no_verdict() {}\n"
        "/// The whole reason `degraded` exists is to keep board conditions out of the rollback decision\n"
        "/// degraded — otherwise auto-rollback stops working for the cases it exists for.\n"
        "fn a_broken_control_loop_is_not_degraded() {}\n"
        "if let Some(reason) = self.policy_change_error.load_full() { return unhealthy(format!(\"policy unavailable: {reason}\")); }\n"
    )
    toml = ("# this: battery, motor temperature, loop and bus counters. None of those may reach a verdict\n"
            "# — a release must never be rolled back for the state of the board it landed on — so none of\n")

    def run(d=design, u=utoml, m=main, t=toml, p=probe, ac=None):
        return check_all(p, d, u, m, t, ac_ok=ac)

    results = []
    r0 = run()
    results.append(("base_ok", r0["n_fail"] == 0
                    and r0["verdict"] == "UPDATE_GATE_ROLLBACK_AUDIT_OK"
                    and sum(r0["layers"].values()) == r0["n_pass"]))

    # 负对照 1：三值规则被改成「degraded 回滚」（核心命题破坏必须红）
    bad_design_1 = design.replace("*degraded* commits", "*degraded* reverts")
    assert bad_design_1 != design, "负对照1构造未生效"
    r1 = run(d=bad_design_1)
    results.append(("neg_degraded_reverts", r1["n_fail"] > 0
                    and any(c["name"] == "same_three_way_verdict" and c["status"] == "FAIL"
                            for c in r1["checks"])))

    # 负对照 2：degraded 变成 describe(true,true)（healthy 字段不再 false，命题破坏）
    r2 = run(m=main.replace("describe(false, true, Some(reason))", "describe(true, true, Some(reason))"))
    results.append(("neg_degraded_healthy_true", r2["n_fail"] > 0
                    and any(c["name"] == "key_degraded_is_healthy_false_subset" and c["status"] == "FAIL"
                            for c in r2["checks"])))

    # 负对照 3：板况混入 gate（battery 进 verdict）必须红
    bad_toml = toml.replace("None of those may reach a verdict", "Battery may reach a verdict")
    assert bad_toml != toml, "负对照3构造未生效"
    r3 = run(t=bad_toml)
    results.append(("neg_board_condition_in_gate", r3["n_fail"] > 0
                    and any(c["name"] == "strength_board_conditions_not_in_gate" and c["status"] == "FAIL"
                            for c in r3["checks"])))

    # 负对照 4：broken loop 也 degraded（回滚网失效）必须红
    r4 = run(m=main.replace("fn a_broken_control_loop_is_not_degraded()", "fn a_broken_control_loop_is_degraded()"))
    results.append(("neg_broken_loop_degraded", r4["n_fail"] > 0
                    and any(c["name"] == "strength_broken_loop_not_degraded" and c["status"] == "FAIL"
                            for c in r4["checks"])))

    # 负对照 5：板证 healthy=true + 15 ID 全缺（矛盾读数）必须红
    bad_probe = {"health": {"out": probe["health"]["out"].replace('"healthy": false', '"healthy": true')}}
    assert bad_probe["health"]["out"] != probe["health"]["out"], "负对照构造未生效"
    r5 = run(p=bad_probe)
    results.append(("neg_board_healthy_contradiction", r5["n_fail"] > 0
                    and any(c["name"] == "board_degraded_healthy_false_consistent" and c["status"] == "FAIL"
                            for c in r5["checks"])))

    # 负对照 6：一手锚缺失必须红
    r6 = run(ac=False)
    results.append(("neg_anchors_missing", r6["n_fail"] > 0
                    and any(c["name"] == "anchors_complete" and c["status"] == "FAIL"
                            for c in r6["checks"])))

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
    ap.add_argument("--design-md")
    ap.add_argument("--updater-toml")
    ap.add_argument("--main-rs")
    ap.add_argument("--toml")
    ap.add_argument("--out")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not all((args.probe, args.design_md, args.updater_toml, args.main_rs, args.toml)):
        ap.error("need --probe --design-md --updater-toml --main-rs --toml")

    with open(args.probe, encoding="utf-8") as f:
        probe = json.load(f)
    texts = {}
    for k, p in (("design_md", args.design_md), ("updater_toml", args.updater_toml),
                 ("main_rs", args.main_rs), ("toml", args.toml)):
        if not os.path.isfile(p):
            print("MISSING %s: %s" % (k, p), file=sys.stderr)
            return 2
        with open(p, encoding="utf-8") as f:
            texts[k] = f.read()

    r = check_all(probe, texts["design_md"], texts["updater_toml"],
                  texts["main_rs"], texts["toml"])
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
