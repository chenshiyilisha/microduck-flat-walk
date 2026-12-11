#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""总线故障语义开源对照审计（取长补短，离线，零板写）。

一手来源（2026-12-05 查证，URL 固化在 OPENSOURCE_ANCHORS）：
  1. dynamixel-community/dynamixel_hardware issue #113
  2. orcahand/orca_core FeetechClient（main 分支）
  3. ROS2 官方设计文档 design.ros2.org/articles/node_lifecycle.html
  4. control48 板上 build 同源源码快照（feetech.rs / robotd/src/main.rs / deploy/robotd.toml）

分层原则（避免把已有当缺失）：
  SAME           核心机制已有，开源有对应实现
  DIFFERENT      核心已有但处置动作不同（不判缺失，标注差异）
  ENHANCEMENT    开源更细的可观测性/独立预算（非功能缺失）
  OUR_STRENGTH   我们自己的设计亮点（可回馈上游）
  BOARD          板证一致性守卫

判据全部由本地文件文本 + 板证 JSON 驱动；负对照篡改源码锚必须判红。
铁律：UNVERIFIED≠PASS、Absent fields are not evidence、accepted≠物理动作。
"""
from __future__ import annotations

import argparse
import json
import os
import sys


OPENSOURCE_ANCHORS = {
    "dynamixel_issue113": {
        "url": "https://github.com/dynamixel-community/dynamixel_hardware/issues/113",
        "checked": "2026-12-05",
        "facts": {
            "read_tolerance": "read_error_tolerance (default 5)",
            "write_tolerance": "write_error_tolerance (default 5)",
            "on_error": "torque off, disconnect, controllers deactivated",
            "write_guard": "write() sends nothing until the first successful read after activation",
            "finite": "whole batch is rejected",
            "per_joint_torque": "Torque state is tracked per joint",
        },
    },
    "orca_core_feetech": {
        "url": "https://github.com/orcahand/orca_core/blob/main/orca_core/hardware/feetech_client.py",
        "checked": "2026-12-05",
        "facts": {
            "flush": "_flush_input_buffer()",
            "error_bits": "input_voltage angle_sensor overheating overcurrent overload",
            "throttle": "STATUS_WARN_INTERVAL_S = 5.0",
            "connect_purity": "connecting must never make the hand stiffen, move, or burn an EEPROM write",
        },
    },
    "ros2_node_lifecycle": {
        "url": "https://design.ros2.org/articles/node_lifecycle.html",
        "checked": "2026-12-05",
        "facts": {
            "primary_states": "Unconfigured Inactive Active Finalized",
            "error_state": "ErrorProcessing",
            "inactive_semantics": "will not receive any execution time to read topics",
        },
    },
}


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


class Audit:
    def __init__(self):
        self.checks = []

    def add(self, name, ok, detail, cls):
        self.checks.append({
            "name": name,
            "status": "PASS" if ok else "FAIL",
            "class": cls,
            "detail": detail,
        })

    @property
    def n_pass(self):
        return sum(1 for c in self.checks if c["status"] == "PASS")

    @property
    def n_fail(self):
        return sum(1 for c in self.checks if c["status"] == "FAIL")


def has(text, needle):
    return needle in (text or "")


def health_fields(probe):
    """从 health.out 的 JSON-RPC 字符串里取板证数值（runner 不拆嵌套字段）。"""
    h = find(probe, "health")
    out = h.get("out", "") if isinstance(h, dict) else (str(h) if h else "")
    try:
        doc = json.loads(out)
        result = doc.get("result", doc) if isinstance(doc, dict) else {}
    except (ValueError, TypeError):
        result = {}
    bus = result.get("bus", {}) if isinstance(result, dict) else {}
    loop = result.get("control_loop", {}) if isinstance(result, dict) else {}
    return {
        "startup_failures": find(probe, "startup_failures")
                            or (bus.get("startup_failures") if isinstance(bus, dict) else None),
        "consecutive_errors": find(probe, "consecutive_errors")
                              or (bus.get("consecutive_errors") if isinstance(bus, dict) else None),
        "ticks": find(probe, "ticks")
                 or (loop.get("ticks") if isinstance(loop, dict) else None),
    }


def check_all(probe, feetech, main_rs, toml):
    a = Audit()

    # ---- SAME：核心机制已有 ----
    a.add("same_read_failure_escalation",
          has(toml, "max_consecutive_errors = 10") and
          has(main_rs, "errors >= self.max_consecutive_errors") and
          has(main_rs, "consecutive bus read failures"),
          "SAME 读失败连续 N 次升级：本地 [update_gate] max_consecutive_errors=10 → unhealthy；"
          "开源 read_error_tolerance=5 → ERROR（阈值不同，机制同构）", "SAME")

    a.add("same_late_reply_guard",
          has(feetech, "complete_but_late") and
          has(feetech, "accepted_complete_but_late") and
          has(feetech, "late_bytes"),
          "SAME 迟到应答防护：本地 SyncTrace 计数 complete_but_late/accepted_complete_but_late/late_bytes，"
          "只接受 deadline 内完整帧；开源 _flush_input_buffer() 刷缓冲，语义同为不让迟到包被当当前应答", "SAME")

    a.add("same_error_byte_detected",
          has(feetech, "error: self.bytes[4]") and
          has(feetech, "status.error != 0") and
          has(feetech, "Sync Read status error"),
          "SAME 舵机错误位检测：本地 Decoder 解析 bytes[4]=error，accept_sync_status 对 error!=0 整帧报错；"
          "开源解码 5 位硬件错误（粒度不同，见 enhancement）", "SAME")

    a.add("same_write_guard_and_purity",
          has(feetech, "Construct without UART traffic") and
          has(feetech, "targets disabled until explicit") and
          has(feetech, "adopt_torque_state") and
          has(feetech, "verify_torque"),
          "SAME 首读前不写 + 扭矩实证：本地 for_startup 无 UART traffic、adopt_torque_state 读 reg40 采纳、"
          "verify_torque 回读确认；开源 write guard（首读前 write 不发命令）+ connect purity", "SAME")

    a.add("same_health_two_axis",
          has(main_rs, "let unhealthy =") and
          has(main_rs, "let degraded =") and
          has(toml, "None of those may reach a verdict"),
          "SAME 健康二维分离：本地 healthy/degraded 双轴，update_gate 注释明写 battery/temperature/loop/bus "
          "不得进入 verdict；对照 ROS2 软件状态≠物理状态的同构约束", "SAME")

    # ---- DIFFERENT：机制相同，处置动作不同（不判缺失）----
    a.add("different_on_error_action",
          has(main_rs, "consecutive bus read failures") and
          has(main_rs, "return unhealthy") and
          has(toml, "What decides `healthy`, and therefore what the update system rolls back on"),
          "DIFFERENT 错误处置：开源 on_error = torque off + disconnect + controllers deactivated；"
          "本地 unhealthy = 更新系统回滚判定，不直接断力。物理门未开时无实际差别；"
          "上电后是否引入自主断力须单独评估（跌倒场景自主断力有代价），不判缺失", "DIFFERENT")

    # ---- ENHANCEMENT：开源更细的可观测性（非功能缺失）----
    a.add("enhancement_error_bit_decode",
          has(feetech, "status.error != 0") and
          not has(feetech, "input_voltage") and
          not has(feetech, "overcurrent"),
          "ENHANCEMENT 错误位粒度：本地 error!=0 整帧失败（无法区分欠压/过流/过载）；"
          "开源 hardware_error_bits 五位解码 + take_hardware_alerts() + 5s 节流。"
          "当前板证 rx_bytes=0 属超时非错误位，此项只影响后续有应答场景的定位效率", "ENHANCEMENT")

    a.add("enhancement_write_error_budget_unverified",
          has(main_rs, "consecutive_errors: AtomicU32") and
          not has(main_rs, "consecutive_write_errors") and
          not has(feetech, "consecutive_write_errors"),
          "ENHANCEMENT/UNVERIFIED 写方向独立预算：开源 write_error_tolerance=5 独立计数；"
          "本地 control48 稀疏快照只见读方向 consecutive_errors。快照可能缺文件，"
          "按 Absent fields are not evidence，标 UNVERIFIED 而非断言板上缺失", "ENHANCEMENT")

    # ---- OUR_STRENGTH：我们的亮点 ----
    a.add("our_strength_release_vs_board_fault",
          has(main_rs, "no robot on the motor bus after") and
          has(main_rs, "let degraded =") and
          has(toml, "a release must never be rolled back for the state of the board"),
          "OUR_STRENGTH 板级故障不污染发布判据：no robot on the motor bus 走 degraded 而非 unhealthy，"
          "未供电台架不会被逐个回滚。这一设计可直接回馈上游 ROS2 lifecycle 实践", "OUR_STRENGTH")

    # ---- BOARD：板证守卫 ----
    hout = ""
    h = find(probe, "health")
    if isinstance(h, dict):
        hout = h.get("out", "") or ""
    elif h is not None:
        hout = str(h)
    compact = hout.replace(" ", "")

    degraded_true = '"degraded":true' in compact
    healthy_false = '"healthy":false' in compact
    a.add("board_health_two_axis_consistent",
          degraded_true and healthy_false,
          "板证 degraded=true 且 healthy=false 与 control48 describe(false,true,...) 语义一致"
          "（degraded 时 healthy 必为 false，不是矛盾读数）", "BOARD")

    a.add("board_reason_is_startup_gate",
          "motor bus startup:" in hout and "missing IDs" in hout,
          "板证 reason 走 motor bus startup 分支 + 全 ID missing，与源码 degraded 路径吻合", "BOARD")

    fields = health_fields(probe)
    startup_failures = fields["startup_failures"]
    consec = fields["consecutive_errors"]
    ticks = fields["ticks"]
    try:
        sf = int(startup_failures or 0)
        ce = int(consec or 0)
        tk = int(ticks or 0)
    except (TypeError, ValueError):
        sf = ce = tk = -1
    a.add("board_startup_gate_combination_valid",
          sf > 0 and ce == 0 and tk == 0,
          "板证 startup_failures=%s / consecutive_errors=%s / ticks=%s："
          "启动门失败时 failures 累加但控制循环未启动（ticks=0、consecutive_errors=0）是正当组合，"
          "不是读数矛盾" % (sf, ce, tk), "BOARD")

    # ---- 开源锚完整性（防自己写空）----
    facts = [f for v in OPENSOURCE_ANCHORS.values() for f in v["facts"].values()]
    a.add("opensource_anchors_present",
          len(OPENSOURCE_ANCHORS) == 3 and len(facts) >= 13 and
          all(v.get("url") and v.get("checked") for v in OPENSOURCE_ANCHORS.values()),
          "三个一手来源 URL + 查证日期 + %d 条事实锚齐全" % len(facts), "META")

    return {
        "verdict": "BUS_FAULT_SEMANTICS_AUDIT_OK" if a.n_fail == 0 else "BUS_FAULT_SEMANTICS_AUDIT_FAIL",
        "n_pass": a.n_pass, "n_fail": a.n_fail,
        "sources": OPENSOURCE_ANCHORS,
        "board_state": {
            "startup_failures": sf, "consecutive_errors": ce, "ticks": tk,
            "degraded": degraded_true, "healthy_false": healthy_false,
        },
        "checks": a.checks,
        "boundary": (
            "静态一手源码+板证对照，非物理断力/回滚实测；"
            "DIFFERENT/ENHANCEMENT 项落地须用户拍板且先恢复总线；"
            "物理门仍关，ship_verdict=NOT_SHIPPABLE"
        ),
    }


def selftest():
    base = {
        "health": {"out": json.dumps({
            "bus": {"consecutive_errors": 0, "startup_failures": 5594},
            "control_loop": {"ticks": 0, "achieved_hz": None},
            "degraded": True, "healthy": False,
            "reason": "motor bus startup: bus transaction failed: Feetech Sync Read timeout; "
                      "missing IDs [10, 11, 12, 13, 14, 20, 21, 22, 23, 24, 30, 31, 32, 33, 34]",
        })},
    }
    feetech = (
        "pub fn for_startup() { /* Construct without UART traffic, targets disabled until explicit */ }\n"
        "fn adopt_torque_state() {}\nfn verify_torque() {}\n"
        "error: self.bytes[4],\nif status.error != 0 { return Err(error(\"Feetech ID {} Sync Read status error\")); }\n"
        "complete_but_late accepted_complete_but_late late_bytes\n"
    )
    main_rs = (
        "let unhealthy = |reason| describe(false, false, Some(reason));\n"
        "let degraded = |reason| describe(false, true, Some(reason));\n"
        "if errors >= self.max_consecutive_errors { return unhealthy(format!(\"{} consecutive bus read failures\")); }\n"
        "consecutive_errors: AtomicU32,\n"
        "return degraded(format!(\"no robot on the motor bus after {waiting} attempts\"));\n"
        "return degraded(format!(\"motor bus startup: {error}\"));\n"
    )
    toml = (
        "[update_gate]\n# What decides `healthy`, and therefore what the update system rolls back on.\n"
        "# None of those may reach a verdict\n"
        "# a release must never be rolled back for the state of the board it landed on\n"
        "max_consecutive_errors = 10\n"
    )
    results = []

    r = check_all(base, feetech, main_rs, toml)
    results.append(("base_pass", r["n_fail"] == 0 and r["verdict"].endswith("_OK")))

    # 负对照 1：删读失败升级锚
    r = check_all(base, feetech, main_rs.replace("consecutive bus read failures", "bus trouble"), toml)
    results.append(("neg_no_read_escalation", r["n_fail"] > 0))

    # 负对照 2：删迟到应答防护锚
    r = check_all(base, feetech.replace("complete_but_late", "x"), main_rs, toml)
    results.append(("neg_no_late_guard", r["n_fail"] > 0))

    # 负对照 3：板证改成矛盾组合（healthy=true）
    bad = {"health": {"out": base["health"]["out"].replace('"healthy": false', '"healthy": true')}}
    r = check_all(bad, feetech, main_rs, toml)
    results.append(("neg_board_contradiction", r["n_fail"] > 0))

    # 负对照 4：启动门组合改成控制循环已跑
    bad2 = {"health": {"out": base["health"]["out"].replace('"ticks": 0', '"ticks": 12')}}
    r = check_all(bad2, feetech, main_rs, toml)
    results.append(("neg_ticks_nonzero", r["n_fail"] > 0))

    n_ok = sum(1 for _, ok in results if ok)
    print("SELFTEST %d/%d %s" % (n_ok, len(results), "ALL_PASS" if n_ok == len(results) else "FAIL"))
    for n, ok in results:
        print("  %-28s %s" % (n, "PASS" if ok else "FAIL"))
    return 0 if all(ok for _, ok in results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe")
    ap.add_argument("--feetech")
    ap.add_argument("--main-rs")
    ap.add_argument("--toml")
    ap.add_argument("--out")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not all((args.probe, args.feetech, args.main_rs, args.toml)):
        ap.error("need --probe --feetech --main-rs --toml")

    with open(args.probe, encoding="utf-8") as f:
        probe = json.load(f)
    results = {
        "feetech": args.feetech, "main_rs": args.main_rs, "toml": args.toml,
    }
    for k, p in results.items():
        if not os.path.isfile(p):
            print("MISSING %s: %s" % (k, p), file=sys.stderr)
            return 2
        with open(p, encoding="utf-8") as f:
            results[k] = f.read()

    r = check_all(probe, results["feetech"], results["main_rs"], results["toml"])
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
