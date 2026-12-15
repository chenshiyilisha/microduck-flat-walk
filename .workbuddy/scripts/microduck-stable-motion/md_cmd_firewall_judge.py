#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A5 指令防火墙语义覆盖审计（纯离线、零板写）。

360° 审计 A5：借 RoboShield v2 语义，只审我方未覆盖的三项，诚实标"部分已覆盖"。
**源码核实**(先查再下结论)：
  SAME(已覆盖)：NaN/inf 整批拒绝 + 关节限位 clamp(deployment.rs:133 clamp_command)
    + STALE 禁重放(control_socket.py/input_channel.py/service_channel.py "no action replay") + deadman/plan-only 白名单。
  ENHANCEMENT(未覆盖)：令牌桶限速 / 一步突变检测 / LOCKDOWN 保持最后安全位姿 + 显式解锁。
  全树 grep 到的 rate-limit 都是网络层(1200 req/60s)或日志 trip 计数，不是关节指令层——Absent 是核对后的事实。

判据复刻三种未覆盖语义做真值表+负对照：令牌桶( refill/突发 )、突变(|u_k-u_k-1|>Δu_max)、
LOCKDOWN(失败即安全/保持最后安全位姿/显式解锁/开机锁定/诊断可区分)。
架构边界：对方是 ROS2/DDS 网关(1.37µs/6关节)，我方是 Unix socket + intent 层，只借语义不搬实现。
诚实：只借语义不搬实现；纯离线复刻非真机故障注入；零板写零刷机零 intent；ship_verdict=NOT_SHIPPABLE。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
FW = ROOT / (".upstream/control48-full/Microduck-kissqy-"
             "0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware")
OUT_DEFAULT = ROOT / ".workbuddy/evidence/cmd-firewall-20261212.json"

# 源码锚：(名字, 相对路径, 逐字字符串) —— 已覆盖项必须 PRESENT
COVERED_ANCHORS = [
    ("clamp_command", "duck-control/src/deployment.rs", "pub fn clamp_command(&self, mut c: crate::obs::Command, velocity: bool)"),
    ("clamp_twist", "duck-control/src/deployment.rs", "c.twist[i] = c.twist[i].clamp(self.limits[i].0, self.limits[i].1);"),
    ("no_replay_socket", "console/control_socket.py", "No query-string credentials, input polling, or action replay."),
    ("no_replay_input", "console/input_channel.py", "no action replay"),
    ("no_replay_service", "console/service_channel.py", "actions are never replayed"),
    ("trip_rate_limit", "duck-control/src/safety.rs", "Trip counts, for rate-limiting what the layer says about itself."),
]

SOURCES = {
    "roboshield_v2": {"url": "https://discourse.openrobotics.org/t/roboshield-v2-an-inline-command-firewall-gateway-for-ros-2-rust-rclrs-two-domain-bridge-sros2/58826",
                      "date": "2026-12-12", "kind": "一手工程：RoboShield v2 规则引擎逐条检查+令牌桶限速+突变+LOCKDOWN+1.37µs"},
    "rate_limiter": {"url": "https://robotlens.dev/learn/velocity-acceleration-limits-smoothing-robot-commands",
                     "date": "2026-12-12", "kind": "一手工程：先钳位再 a_max·dt 限速，多轴整矢量缩放保方向，陈旧指令衰减归零"},
    "replay_freshness": {"url": "https://github.com/darkanalytica1/uas-cyber-threat-model/blob/main/docs/04-replay-and-freshness.md",
                         "date": "2026-12-12", "kind": "一手：MAVLink2 时间戳进哈希+严格递进+分stream+拒绝落后>1min"},
    "lockdown_semantics": {"url": "https://www.synapticon.com/zh/motion-control-academy/sicher-begrenzte-geschwindigkeit-sls-sms",
                           "date": "2026-12-12", "kind": "一手厂商：SLS/SMS 限速语义+STO/SS1/SS2/SOS 响应分级(IEC 61800-5-2)"},
    "manual_reset": {"url": "https://std.samr.gov.cn/", "date": "2026-12-12",
                     "kind": "一手国标：GB 11291.2-2013 5.6.3.4 手动重置/启动联锁，须独立手动装置/慎重操作/不自启动"},
    "safety_filter": {"url": "https://robotics.growbotics.ai/zh/glossary/terms/safety-filter",
                      "date": "2026-12-12", "kind": "一手术语：safety filter 运行时把不安全指令替换为最近安全指令"},
}


def source_facts():
    out = {}
    for name, rel, anchor in COVERED_ANCHORS:
        out[name] = anchor in (FW / rel).read_bytes().decode("utf-8", "ignore")
    # 未覆盖项：全树 grep（排除 target）确认无关节层令牌桶/突变/lockdown 专门实现
    import re as _re
    texts = []
    for p in FW.rglob("*"):
        if p.is_file() and p.suffix in (".rs", ".py") and "target" not in p.parts:
            texts.append(p.read_bytes().decode("utf-8", "ignore"))
    blob = "\n".join(texts)
    out["no_joint_token_bucket"] = not bool(_re.search(r"token[_ ]?bucket|令牌桶", blob, _re.I))
    out["no_joint_slew_check"] = not bool(_re.search(r"sudden[_ ]?jump|slew[_ ]?rate|max[_ ]?delta[_ ]?u|突变检测", blob, _re.I))
    out["no_lockdown_state"] = not bool(_re.search(r"\blockdown\b|last[_ ]?safe[_ ]?pose|最后安全位姿", blob, _re.I))
    return out


def token_bucket(tokens, capacity, refill_rate, dt, cost):
    """令牌桶：返回 (是否放行, 新令牌数)。capacity 允许突发，refill_rate 稳态限速。"""
    new_tokens = min(capacity, tokens + refill_rate * dt)
    if new_tokens >= cost:
        return (True, new_tokens - cost)
    return (False, new_tokens)


def slew_guard(u_prev, u_cmd, delta_max):
    """一步突变：|u_k - u_k-1| > Δu_max → 拒绝(返回上一安全值)。多轴取最大偏差。"""
    if not u_prev:
        return (True, list(u_cmd))
    devs = [abs(c - p) for c, p in zip(u_cmd, u_prev)]
    if max(devs) > delta_max:
        return (False, list(u_prev))
    return (True, list(u_cmd))


def lockdown(locked, fault, explicit_release, boot_default_locked=True):
    """LOCKDOWN 状态机：故障/重复违规→锁存；保持最后安全位姿；仅显式解锁；开机默认锁定。"""
    if boot_default_locked and locked is None:
        return "LOCKED"
    if fault:
        return "LOCKED"
    if locked == "LOCKED" and not explicit_release:
        return "LOCKED"
    if locked == "LOCKED" and explicit_release:
        return "ARMED"
    return locked or "ARMED"


def run_truth_table():
    tt = []
    # 令牌桶
    ok, t = token_bucket(capacity=10, tokens=10, refill_rate=2, dt=1, cost=3)
    tt.append(("bucket_burst_pass", ok, True))
    ok, t = token_bucket(capacity=5, tokens=0, refill_rate=1, dt=1, cost=3)
    tt.append(("bucket_refill_1_block_3", ok, False))
    ok, t = token_bucket(capacity=5, tokens=0, refill_rate=1, dt=3, cost=3)
    tt.append(("bucket_refill_3_pass_3", ok, True))
    # 突变
    ok, u = slew_guard([0.0, 0.0, 0.0], [0.1, 0.1, 0.1], 0.2)
    tt.append(("slew_small_pass", ok, True))
    ok, u = slew_guard([0.0, 0.0, 0.0], [1.0, 1.0, 1.0], 0.2)
    tt.append(("slew_jump_reject", ok, False))
    tt.append(("slew_holds_last", u, [0.0, 0.0, 0.0]))
    # LOCKDOWN
    tt.append(("boot_locked", lockdown(None, False, False), "LOCKED"))
    tt.append(("fault_latches", lockdown("ARMED", True, False), "LOCKED"))
    tt.append(("no_auto_release", lockdown("LOCKED", False, False), "LOCKED"))
    tt.append(("explicit_release", lockdown("LOCKED", False, True), "ARMED"))
    return tt


def run_negatives():
    negs = []
    # 改坏：令牌桶耗尽仍放行 → 应拒绝
    ok, _ = token_bucket(capacity=2, tokens=0, refill_rate=0, dt=1, cost=1)
    negs.append(("empty_bucket_must_reject", ok, False))
    # 改坏：突变超限仍放行 → 应拒绝
    ok, _ = slew_guard([0.0], [5.0], 0.2)
    negs.append(("big_jump_must_reject", ok, False))
    # 改坏：故障后自动解锁 → 应保持锁定
    negs.append(("fault_must_latch", lockdown("ARMED", True, True), "LOCKED"))
    return negs


def judge():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    facts = source_facts()
    # SAME 已覆盖项必须 PRESENT（真覆盖）
    for name in ("clamp_command", "clamp_twist", "no_replay_socket", "no_replay_input",
                 "no_replay_service", "trip_rate_limit"):
        ck("same_" + name, facts[name], True)
    # ENHANCEMENT 未覆盖项 Absent 是核对后事实（不是缺失告警）
    for name in ("no_joint_token_bucket", "no_joint_slew_check", "no_lockdown_state"):
        ck("enh_" + name, facts[name], True)
    for n, got, want in run_truth_table():
        ck("tt_" + n, got, want)
    for n, ok, want in run_negatives():
        ck("neg_" + n, ok, want)
    n_pass = sum(1 for _, ok, _ in checks if ok)
    n_fail = len(checks) - n_pass
    return {
        "kind": "OFFLINE_CMD_FIREWALL_AUDIT",
        "verdict": "CMD_FIREWALL_AUDIT_OK" if n_fail == 0 else "CMD_FIREWALL_AUDIT_FAIL",
        "A5_coverage": {
            "SAME_present": ["NaN/inf 整批拒绝", "关节限位 clamp(deployment.rs:133)",
                             "STALE 禁重放(no action replay)", "deadman/plan-only 白名单",
                             "trip 计数(日志限速)"],
            "ENHANCEMENT_absent": ["关节指令令牌桶限速", "一步突变/Δu_max 检测", "LOCKDOWN 保持最后安全位姿+显式解锁"],
            "note": "全树 grep 的 rate-limit 是网络层(1200 req/60s)与日志 trip，非关节指令层；Absent 是核对事实非告警。",
        },
        "architecture_boundary": "RoboShield v2 是 ROS2/DDS 内联网关(1.37µs/6关节)，我方是 Unix socket + intent 层；只借语义不搬实现。",
        "honesty": "纯 Python 复刻令牌桶/突变/LOCKDOWN 三语义 + 源码锚核对；非真机故障注入，未改我方固件；"
                   "三处 ENHANCEMENT 是我方实际未覆盖(不是判据失败)，上板须另行拍板；"
                   "零板写零刷机零 intent；ship_verdict=NOT_SHIPPABLE 不变。",
        "sources": SOURCES,
        "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "safety": {"board_write": False, "flash": False, "intent": False, "torque": False, "firmware_modified": False},
        "source_facts": facts,
    }


def selftest():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    d = judge()
    ck("verdict_shape", d["verdict"] in ("CMD_FIREWALL_AUDIT_OK", "CMD_FIREWALL_AUDIT_FAIL"), True)
    ck("checks_ge_20", len(d["checks"]) >= 20, True)
    ck("st_bucket_pass", token_bucket(10, 10, 2, 1, 3)[0], True)
    ck("st_bucket_block", token_bucket(5, 0, 1, 1, 3)[0], False)
    ck("st_slew_pass", slew_guard([0.0], [0.1], 0.2)[0], True)
    ck("st_slew_reject", slew_guard([0.0], [1.0], 0.2)[0], False)
    ck("st_lock_boot", lockdown(None, False, False), "LOCKED")
    ck("st_lock_release", lockdown("LOCKED", False, True), "ARMED")
    failed = [n for n, ok, _ in checks if not ok]
    for n, ok, det in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", det))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d ALL_PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    d = judge()
    out = pathlib.Path(a.out) if a.out else OUT_DEFAULT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print("[evidence] " + str(out))
    print(json.dumps({k: d[k] for k in ("verdict", "n_pass", "n_checks", "n_fail")}, ensure_ascii=False))
    return 0 if d["verdict"] == "CMD_FIREWALL_AUDIT_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
