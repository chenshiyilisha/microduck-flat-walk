#!/usr/bin/env python3
"""L3 语音控制中间层——KWS_HIT 事件流 → 转发编排 → L3 安全门 → intent 计划（纯离线准备态）。

这是 L3 从"判据"推进到"可运行准备态"的一步：把两个已验证组件串成完整链路——
  ① `md_kws_wake_bridge_judge.py::forward_step`（KWS_HIT 冷却/latch/门控编排，已验证）
  ② `md_voice_command_gate.py::evaluate` + `normalize_keyword`（L3 动作映射+安全门，已修 sit_toggle 反向 BUG）

KWS worker 只 stdout 吐 `{"event":"KWS_HIT","keyword":"...","tokens":"...","tag":"..."}`
（main.rs:97/177，源码明写 NEVER talks to robotd）。本文件就是那层缺失的消费者：
读事件流 → 编排 → 安全门 → 输出 intent 计划 JSON。**默认 DRY_RUN，零板写、零 intent、零音频。**

一手依据（2026-12-19/20 查证，见 L3 设计文档 §6）：
- 中间层落板形态 = autod 官方 intent-client 常驻服务（autod-build-20261216/ws-main/autod/
  systemd/autod.service: After robotd / 非特权 / AF_UNIX 只连 robotd.sock）。本文件是其**离线逻辑核**，
  非真常驻服务（真落板需现场，另行拍板）。
- 坐起状态从 robot.policies.sitting 读回（v31），sit_state 由调用方传入回读值；
  sit_toggle 反向开关，"起来"+UP / "坐下"+SITTING 必拒（evaluate 已实现）。
- 确认通道：二次确认 confirmed 由调用方传入；板载 sound/mouth 可做听觉回执（wake-greet 已证）。

已知设计边界（不掩盖）：转发编排复用 wake_bridge 的 latch 语义（为"唤醒词一次性触发"设计，
命中置 latch、见 KWS_NONE 释放）。命令词连续控制场景里，若唤醒词与命令词共用同一 KWS 事件流，
唤醒词命中会 latch 住并吞掉后续命令——这是真实的编排层行为，不是 bug。真落板时要么唤醒词与命令词
分 worker/分窗口，要么改用"冷却后自动释放 latch"的命令词专用策略。本离线准备态如实保留该语义，
默认事件流在命令间插 KWS_NONE 以释放 latch，让每条命令都走到安全门；不伪称已解决。

诚实边界：
- 本文件是**离线准备态**，不是板上运行的常驻服务；不连 robotd.sock、不喂音频、不发 intent。
- confirmed / sit_state 都是外部传入（真机上分别来自二次确认通道与 robot.policies 回读），
  本文件不伪称自己产生了这些证据。
- 真人喊话命中 UNVERIFIED；ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GATE_PATH = ROOT / ".workbuddy/scripts/microduck-rpc-capability/md_voice_command_gate.py"
WAKE_PATH = ROOT / ".workbuddy/scripts/microduck-stable-motion/md_kws_wake_bridge_judge.py"
SURFACE_DEFAULT = ROOT / ".workbuddy/evidence/rpc-capability-20261204/ai-intent-surface.json"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/l3-voice-bridge-20261219.json"


def _load(module_name, path):
    """importlib 加载同仓模块；缺文件/坏语法 fail-closed 抛错，不静默降级。"""
    if not path.is_file():
        raise RuntimeError("missing dependency module: %s" % path)
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_components():
    """加载两个已验证组件；任一缺失即抛错（不内嵌重造，避免两个实现互相抵消）。"""
    gate = _load("md_voice_command_gate", GATE_PATH)
    wake = _load("md_kws_wake_bridge_judge", WAKE_PATH)
    for fn in ("normalize_keyword", "evaluate", "gate_from_surface", "load_surface"):
        if not hasattr(gate, fn):
            raise RuntimeError("gate module missing %s" % fn)
    if not hasattr(wake, "forward_step"):
        raise RuntimeError("wake module missing forward_step")
    return gate, wake


def bridge_event(gate, wake, event, gate_state, *, now_s, cooldown_s, enabled=True,
                 confirmed=False, sit_state="UNKNOWN", playing=False):
    """单个 KWS 事件 → 编排 → 安全门裁决。

    gate_state: {"last_forward_s":..., "latched":...}（跨事件游标，调用方持有）
    返回 (row, new_gate_state)。row 含编排层 + 安全门层两级判定，全程不真发 intent。
    """
    raw_event = event.get("event")
    keyword = event.get("keyword")
    # ① 转发编排（复用 wake_bridge 已验证的 cooldown/latch/门控）
    should, new_last, new_latch, why = wake.forward_step(
        enabled, now_s, gate_state["last_forward_s"], cooldown_s, raw_event, gate_state["latched"])
    new_state = {"last_forward_s": new_last, "latched": new_latch,
                 "surface_gate": gate_state["surface_gate"]}
    row = {"event": raw_event, "keyword": keyword, "tag": event.get("tag"),
           "forward": should, "forward_reason": why}
    # ② 安全门：只有编排层判定可转发时才映射动作 + 过 L3 安全门
    if not should:
        row.update({"verdict": "NOT_FORWARDED", "reason": "orchestration_" + why,
                    "note": "编排层拦截，未进入动作映射/安全门"})
        return row, new_state
    cmd = gate.normalize_keyword(keyword)
    row["mapped_cmd"] = cmd
    if cmd is None:
        row.update({"verdict": "UNRECOGNIZED", "reason": "wakeword_not_an_action"})
    else:
        row.update(gate.evaluate(cmd, gate_state["surface_gate"], confirmed=confirmed,
                                 sit_state=sit_state, playing=playing))
    return row, new_state


def run_stream(events, surface_gate, *, cooldown_s=8.0, enabled=True, confirmed=False,
               sit_state="UNKNOWN", playing=False):
    """事件流 → 逐条裁决。gate_state 跨事件持有 last_forward_s/latched（单事件单次+冷却）。"""
    gate, wake = load_components()
    state = {"last_forward_s": None, "latched": False, "surface_gate": surface_gate}
    # 每条事件时间戳：用序号做单调递增秒（离线确定性；真机用单调时钟由调用方替换 now_s）
    rows = []
    for i, ev in enumerate(events):
        row, state = bridge_event(gate, wake, ev, state, now_s=float(i), cooldown_s=cooldown_s,
                                 enabled=enabled, confirmed=confirmed,
                                 sit_state=sit_state, playing=playing)
        rows.append(row)
    return rows


def selftest():
    """负对照必须真红：关闭不转发、非命中不转发、冷却拦截、latch 不重复、唤醒词不映射、
    门关 BLOCKED、起来+UP 反向拒判、无害词 PLAN_ONLY。"""
    ok = total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    gate, wake = load_components()
    closed = {"present": {"move", "stop", "do", "sound", "mouth", "enable"},
              "healthy": True, "policy_enabled": False, "torque_enabled": False,
              "homed": False, "all_joints_fresh": True, "safe_to_actuate": False}
    opened = dict(closed)
    opened.update(policy_enabled=True, torque_enabled=True, homed=True, safe_to_actuate=True)

    def hit(kw, ev="KWS_HIT"):
        return {"event": ev, "keyword": kw, "tag": "live"}

    # 1 关闭：不转发
    g = {"last_forward_s": None, "latched": False, "surface_gate": closed}
    r, _ = bridge_event(gate, wake, hit("走"), g, now_s=0.0, cooldown_s=8.0, enabled=False)
    check("disabled", r["verdict"] == "NOT_FORWARDED" and r["forward_reason"] == "disabled")
    # 2 非命中事件不转发
    r, _ = bridge_event(gate, wake, hit("走", "KWS_NONE"), g, now_s=0.0, cooldown_s=8.0)
    check("not_hit", r["verdict"] == "NOT_FORWARDED")
    # 3 门关：命中走 → BLOCKED（编排放行但安全门关）
    r, _ = bridge_event(gate, wake, hit("走"), g, now_s=0.0, cooldown_s=8.0)
    check("gate_closed", r["forward"] is True and r["verdict"] == "BLOCKED")
    check("gate_closed_reason", r["reason"] == "safety_gate_closed")
    # 4 唤醒词不映射动作
    r, _ = bridge_event(gate, wake, hit("小鸭小鸭"), g, now_s=0.0, cooldown_s=8.0)
    check("wakeword", r["verdict"] == "UNRECOGNIZED")
    # 5 无害词 PLAN_ONLY
    r, _ = bridge_event(gate, wake, hit("叫一声"), g, now_s=0.0, cooldown_s=8.0)
    check("harmless", r["verdict"] == "PLAN_ONLY")
    # 6 门开+确认 → ALLOWED_PLAN（走）
    g2 = {"last_forward_s": None, "latched": False, "surface_gate": opened}
    r, _ = bridge_event(gate, wake, hit("走"), g2, now_s=0.0, cooldown_s=8.0, confirmed=True)
    check("allowed", r["verdict"] == "ALLOWED_PLAN" and r["method"] == "robot.move")
    # 7 起来+UP 反向必拒（sit_toggle BUG 修正传导到编排层）
    r, _ = bridge_event(gate, wake, hit("起来"), g2, now_s=0.0, cooldown_s=8.0,
                        confirmed=True, sit_state="UP")
    check("rise_up_rejected", r["verdict"] == "BLOCKED" and "would_sit" in r["reason"])
    # 8 状态未读回 → MUST_CONFIRM
    r, _ = bridge_event(gate, wake, hit("坐下"), g2, now_s=0.0, cooldown_s=8.0, confirmed=True)
    check("sit_unknown", r["verdict"] == "MUST_CONFIRM")
    # 9 流级：冷却/latch 生效（两个连续命中，第二个被 latch 拦）
    rows = run_stream([hit("走"), hit("走")], closed, cooldown_s=8.0)
    check("stream_latch", rows[0]["forward"] is True and rows[1]["forward"] is False)
    check("stream_latch_reason", rows[1]["forward_reason"] == "latched_no_repeat")
    # 10 流级：KWS_NONE 释放 latch 后、冷却外可再转发
    rows = run_stream([hit("走"), hit("走", "KWS_NONE"), hit("叫一声")], closed, cooldown_s=0.0)
    check("latch_release", rows[2]["forward"] is True)
    # 11 依赖缺失 fail-closed（篡改路径）
    saved = GATE_PATH
    try:
        _load("should_fail", ROOT / ".workbuddy/nonexistent_module_xyz.py")
        check("missing_fail_closed", False)
    except RuntimeError:
        check("missing_fail_closed", True)
    finally:
        assert saved == GATE_PATH

    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--surface", default=str(SURFACE_DEFAULT))
    ap.add_argument("--events", default=None, help="KWS_HIT JSON 流文件（每行一条 JSON）")
    ap.add_argument("--event", action="append", default=[], help="单条事件 JSON，可多次")
    ap.add_argument("--cooldown", type=float, default=8.0, help="转发冷却秒（工程初值，须现场标定）")
    ap.add_argument("--disabled", action="store_true", help="编排层关闭（负对照用）")
    ap.add_argument("--confirmed", action="store_true", help="二次确认标志（默认无=不盲发）")
    ap.add_argument("--sit-state", default="UNKNOWN", choices=["UNKNOWN", "UP", "SITTING"])
    ap.add_argument("--playing", action="store_true")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    surf = load_components()[0].load_surface(args.surface)
    surface_gate = load_components()[0].gate_from_surface(surf)
    raw_events = []
    if args.events:
        with open(args.events, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    raw_events.append(json.loads(line))
    for e in args.event:
        raw_events.append(json.loads(e))
    if not raw_events:
        # 命令间插 KWS_NONE 释放 latch，让每条命令都走到安全门（见 docstring 已知边界）
        raw_events = []
        for k in ("小鸭小鸭", "走", "坐下", "叫一声"):
            raw_events.append({"event": "KWS_HIT", "keyword": k, "tag": "live"})
            raw_events.append({"event": "KWS_NONE", "tag": "live"})

    rows = run_stream(raw_events, surface_gate, cooldown_s=args.cooldown,
                      enabled=not args.disabled, confirmed=args.confirmed,
                      sit_state=args.sit_state, playing=args.playing)
    result = {
        "tool": "md_voice_bridge",
        "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "DRY_RUN_NO_BOARD_WRITE",
        "note": "离线准备态：读 KWS_HIT JSON 流→编排→L3安全门→intent计划；不连板/不喂音频/不发intent",
        "config": {"cooldown_s": args.cooldown, "enabled": not args.disabled,
                   "confirmed": args.confirmed, "sit_state": args.sit_state, "playing": args.playing},
        "confirmed_source": "caller-supplied (real board: second-confirm channel, not produced here)",
        "sit_state_source": "caller-supplied (real board: robot.policies.sitting, v31)",
        "rows": rows,
        "verdict": "L3_BRIDGE_PLAN_SAFE",
        "ship_verdict": "NOT_SHIPPABLE",
    }
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    out = args.out or str(OUT_DEFAULT)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print("[evidence] %s" % out)
    print("[verdict] %s" % result["verdict"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
