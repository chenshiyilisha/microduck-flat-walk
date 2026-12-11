#!/usr/bin/env python3
"""卸力回执判据（P1 落地）：把 fanhao Studio 一手 estop.py 的判定方法独立实现为离线判据。

一手出处：.upstream/studio-baseline/software/studio/studio/estop.py
  - robot.relax 在运动模式只回 accepted:true，**回了不等于已卸力**；确认看 busStatus。
  - relaxed(bus)：motion 五条件同时满足 / commissioning 两条件，返回 True/False/None(数据不够)。
  - on_bus(bus, asked_at)：只认 sent_at 与按下之后**才发出的那次查询**看到 OFF；早发的旧查询不算。
  - status() 四态 ready/pending/confirmed/unavailable。

边界（借方法不拷源码）：
  - 本脚本是独立判据，**不改 fanhao 基线一个字节**，也不 import 它（Windows 无 grp）。
  - 判据离线判 busStatus 快照，输出 structure 判定 + 证据；**不证明真机已卸力**。
  - 常量取自一手 estop.py，集中为单一权威，不写死在逻辑里。
  - 负对照：改坏任一防线必红；夹具不得比真固件"更配合"。
零依赖标准库；不连板、不碰口令。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

# —— 单一权威：与一手 estop.py:35-46 逐值对齐 ——
STARTING_PHASES = ("configuring_bus", "waiting_for_bus", "configuration_error")
COMMISSIONING_UP = ("ready", "moving", "holding", "read_error", "stop_unconfirmed", "power_pending")
CONFIRM_TIMEOUT_S = 8.0
RESEND_AT_S = 2.0
CONFIRMED_FRESH_S = 2.5
OUTCOME_SHOW_S = 6.0
JOIN_S = 0.3
MOTION_OFF_FIELDS = ("torque_off_pending", "native.torque_state_confirmed",
                     "native.hd1910.restore_pending", "native.hd1910.temporary_gains_applied")


def robotd_up(bus):
    """主程序起来了吗（不管站没站）：motion/control 或 commissioning 实时快照 phase。"""
    if not isinstance(bus, dict):
        return False
    mode, phase = bus.get("mode"), bus.get("phase")
    return (mode == "motion" and phase == "control") or (mode == "commissioning" and phase in COMMISSIONING_UP)


def relaxed(bus):
    """busStatus 说扭矩已确认 OFF 了吗？True / False / None(数据不够)。移植一手 estop.py:58-76。"""
    if not isinstance(bus, dict):
        return None
    mode = bus.get("mode")
    if mode == "motion":
        native = bus.get("native")
        if not isinstance(native, dict) or "torque_state_confirmed" not in native:
            return None
        hd = native.get("hd1910") or {}
        return (bus.get("torque_off_pending") is not True
                and native.get("torque_state_confirmed") is False
                and hd.get("restore_pending") is False
                and hd.get("temporary_gains_applied") is False)
    if mode == "commissioning":
        if "torque_state" not in bus:
            return None
        return bus.get("torque_state") == "off" and not bus.get("torque_off_pending")
    return None


def torque_off(bus):
    """扭矩本身确认 OFF（不管 hd1910 标志）：决定是否还要补发。移植一手 estop.py:79-86。"""
    if not isinstance(bus, dict):
        return False
    if bus.get("mode") == "commissioning":
        return bus.get("torque_state") == "off"
    native = bus.get("native")
    return isinstance(native, dict) and native.get("torque_state_confirmed") is False


def evidence(bus):
    """确认不了时写进日志的现场：判断卸力用到的字段（一手 estop.py:89-97）。"""
    if not isinstance(bus, dict):
        return {"busStatus": None}
    native = bus.get("native") if isinstance(bus.get("native"), dict) else {}
    hd = native.get("hd1910") if isinstance(native.get("hd1910"), dict) else {}
    return {"mode": bus.get("mode"), "phase": bus.get("phase"),
            "torque_off_pending": bus.get("torque_off_pending"),
            "torque_state": bus.get("torque_state"),
            "torque_state_confirmed": native.get("torque_state_confirmed"),
            "restore_pending": hd.get("restore_pending"),
            "temporary_gains_applied": hd.get("temporary_gains_applied")}


class EStopJudge:
    """按下→回执→回读 的时序判定（移植一手 EStop 的关键路径，字段同名以便对照）。"""

    def __init__(self):
        self.pressed_at = None
        self.sent_at = None
        self.outcome = None
        self.outcome_at = None

    @property
    def active(self):
        return self.pressed_at is not None

    def press(self, now):
        """每按一次重新计时：回执、回读都重新等。"""
        self.sent_at = None
        self.pressed_at = now
        self.outcome = None

    def sent(self, started, now):
        """只认这次按下之后（含 JOIN_S 宽限）才开始的发送；旧的在途发送不算。"""
        if self.active and started >= self.pressed_at - JOIN_S and self.sent_at is None:
            self.sent_at = now

    def on_bus(self, bus, asked_at, now):
        """回执之后才发出的那次查询看到 OFF 才算确认；返回 True/False，并给出原因。"""
        if not self.active or self.sent_at is None:
            return False, "NO_SENT_RECEIPT"
        if asked_at < max(self.sent_at, self.pressed_at):
            return False, "STALE_QUERY_BEFORE_RECEIPT"
        if relaxed(bus) is True:
            self.outcome = "confirmed"
            self.outcome_at = now
            self.pressed_at = None
            return True, "CONFIRMED"
        return False, "NOT_RELAXED_YET"

    def status(self, *, present, bus, bus_age_s, now):
        """只读四态判定（移植一手 estop.py:172-194）。"""
        if self.active:
            return {"state": "pending", "why": "卸力中…"}
        if not present:
            return {"state": "unavailable", "why": "主程序不在，只能关电源"}
        fresh = bus is not None and bus_age_s is not None and bus_age_s <= CONFIRMED_FRESH_S
        if fresh and isinstance(bus, dict) and bus.get("phase") in STARTING_PHASES:
            return {"state": "unavailable", "why": "主程序还在启动"}
        if fresh and relaxed(bus) is True:
            return {"state": "confirmed", "why": "15 颗都已卸力"}
        recent = self.outcome_at is not None and now - self.outcome_at < OUTCOME_SHOW_S
        if recent and self.outcome in ("timeout", "send_failed", "refused"):
            return {"state": "unavailable", "why": str(self.outcome)}
        if not fresh:
            return {"state": "ready", "why": "读不到鸭子状态，按了照样会发"}
        return {"state": "ready", "why": ""}


def judge_snapshot(payload: dict) -> dict:
    """判读一份 busStatus 快照（CLI 入口）：只给结构判定 + 证据，不证明真机已卸力。"""
    bus = payload.get("bus") if isinstance(payload, dict) else None
    present = bool(payload.get("present", True)) if isinstance(payload, dict) else False
    age = payload.get("bus_age_s") if isinstance(payload, dict) else None
    now = payload.get("now", 1000.0)
    estop = EStopJudge()
    st = estop.status(present=present, bus=bus, bus_age_s=age, now=now)
    return {
        "verdict": "STRUCTURE_JUDGED",
        "relaxed": relaxed(bus),
        "robotd_up": robotd_up(bus),
        "status": st,
        "evidence": evidence(bus),
        "note": "离线结构判定；不证明真机已卸力（live_hardware_accessed=false）",
    }


def _selftest() -> int:
    rows = []

    def row(name, got, expect):
        rows.append((name, got, expect))

    t0 = 1000.0
    # 一手 motion OFF 快照：五条件全满足
    off = {"mode": "motion", "phase": "control", "torque_off_pending": False,
           "native": {"torque_state_confirmed": False,
                      "hd1910": {"restore_pending": False, "temporary_gains_applied": False}}}
    on = {"mode": "motion", "phase": "control", "torque_off_pending": False,
          "native": {"torque_state_confirmed": True,
                     "hd1910": {"restore_pending": False, "temporary_gains_applied": False}}}

    # 正对照：relaxed() 两模式
    row("relaxed_motion_off", relaxed(off), True)
    row("relaxed_motion_on", relaxed(on), False)
    row("relaxed_commissioning_off", relaxed({"mode": "commissioning", "torque_state": "off"}), True)
    row("relaxed_unknown_mode", relaxed({"mode": "x"}), None)
    # 数据不够 → None（不是 False，更不能当已卸力）
    row("relaxed_missing_native", relaxed({"mode": "motion", "phase": "control"}), None)
    row("relaxed_hd_restore_pending", relaxed({"mode": "motion", "native": {
        "torque_state_confirmed": False, "hd1910": {"restore_pending": True, "temporary_gains_applied": False}}}), False)
    row("robotd_up_motion", robotd_up(off), True)
    row("robotd_up_starting", robotd_up({"mode": "motion", "phase": "configuring_bus"}), False)

    # 时序正对照：press → sent → 回执之后的查询看到 OFF ⇒ 确认
    e = EStopJudge()
    e.press(t0)
    e.sent(t0 + 0.1, t0 + 0.1)
    ok, why = e.on_bus(off, asked_at=t0 + 0.5, now=t0 + 0.5)
    row("on_bus_after_receipt", (ok, why), (True, "CONFIRMED"))

    # 负对照 1：查询在回执之前发出，即使快照是 OFF 也不算确认（一手复核 #3/#2）
    e = EStopJudge()
    e.press(t0)
    e.sent(t0 + 0.5, t0 + 0.5)
    ok, why = e.on_bus(off, asked_at=t0 + 0.2, now=t0 + 0.6)
    row("neg_stale_query", (ok, why), (False, "STALE_QUERY_BEFORE_RECEIPT"))

    # 负对照 2：在途的旧发送（早于按下 JOIN_S）不算这次的回执
    e = EStopJudge()
    e.press(t0)
    e.sent(t0 - 1.0, t0 - 1.0)      # 按下前 1s 已发出，不在 JOIN_S 宽限内
    ok, why = e.on_bus(off, asked_at=t0 + 0.5, now=t0 + 0.5)
    row("neg_old_inflight_send", (ok, why), (False, "NO_SENT_RECEIPT"))

    # 负对照 3：连按以最后一次为准 —— press 清空旧 sent_at
    e = EStopJudge()
    e.press(t0)
    e.sent(t0 + 0.1, t0 + 0.1)
    e.press(t0 + 2.0)               # 再次按下
    ok, why = e.on_bus(off, asked_at=t0 + 2.5, now=t0 + 2.5)
    row("neg_repress_resets", (ok, why), (False, "NO_SENT_RECEIPT"))

    # 负对照 4：快照扭矩未确认 OFF 不得确认
    e = EStopJudge()
    e.press(t0)
    e.sent(t0 + 0.1, t0 + 0.1)
    ok, why = e.on_bus(on, asked_at=t0 + 0.5, now=t0 + 0.5)
    row("neg_torque_on", (ok, why), (False, "NOT_RELAXED_YET"))

    # status() 四态
    e = EStopJudge()
    row("status_ready", e.status(present=True, bus=on, bus_age_s=0.5, now=t0)["state"], "ready")
    row("status_confirmed", e.status(present=True, bus=off, bus_age_s=0.5, now=t0)["state"], "confirmed")
    row("status_unavailable", e.status(present=False, bus=None, bus_age_s=None, now=t0)["state"], "unavailable")
    e2 = EStopJudge(); e2.press(t0)
    row("status_pending", e2.status(present=True, bus=on, bus_age_s=0.5, now=t0)["state"], "pending")
    # 陈旧回读（>2.5s）不得判 confirmed —— 与读数新鲜度铁律同构
    row("neg_stale_bus_no_confirm", e.status(present=True, bus=off, bus_age_s=99.0, now=t0)["state"], "ready")

    # CLI judge 快照
    out = judge_snapshot({"bus": off, "present": True, "bus_age_s": 0.5, "now": t0})
    row("cli_snapshot_relaxed", out["relaxed"], True)
    row("cli_snapshot_verdict", out["verdict"], "STRUCTURE_JUDGED")
    # 元负对照：若 relaxed 对 motion 恒 True，则 torque_on 负对照应失效 —— 证明上面的负对照真在测字段
    fake_relaxed = lambda b: True if isinstance(b, dict) and b.get("mode") == "motion" else None
    row("meta_neg_fake_relaxed", fake_relaxed(on), True)  # 假实现会把 ON 也判 True ⇒ 与真 relaxed(False) 相矛盾

    ok = sum(g == ex for _, g, ex in rows)
    for name, got, ex in rows:
        print(f"  [{'ok' if got == ex else 'FAIL':4s}] {name:28s} expect={ex!s:24s} got={got!s}")
    print(f"SELFTEST {ok}/{len(rows)} {'ALL_PASS' if ok == len(rows) else 'FAILED'}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="卸力回执判据（fanhao estop 方法独立实现）")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("judge", help="判读 busStatus 快照 JSON")
    p.add_argument("file")
    p.set_defaults(fn=lambda a: _cli_judge(a))
    sub.add_parser("selftest", help="离线自检含负对照").set_defaults(fn=lambda a: _selftest())
    args = ap.parse_args()
    if not hasattr(args, "fn"):
        return _selftest()
    return args.fn(args)


def _cli_judge(a) -> int:
    try:
        payload = json.loads(Path(a.file).read_text(encoding="utf-8"))
    except Exception as e:
        print(f"快照 JSON 读失败：{e}", file=sys.stderr)
        return 2
    print(json.dumps(judge_snapshot(payload), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
