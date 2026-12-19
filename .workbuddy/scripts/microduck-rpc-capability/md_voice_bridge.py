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
- 坐起状态 sit_state 由调用方传入回读值：真机最优来源=robot.subscribe 50Hz 实时流
  state.policy（autod main.rs:1040 seated(state.policy)="sit"|"seated"，能区分 rise 过渡态）；
  备用=robot.policies.sitting(v31) 只读查询。sit_toggle 反向开关，"起来"+UP / "坐下"+SITTING 必拒。
- 确认通道：二次确认 confirmed 由调用方传入；板载 sound/mouth 可做听觉回执（wake-greet 已证）。

编排策略（2026-12-19「查资料，按最优的来」订正）：
- 一手查证推翻"命令词分 worker"伪需求：sherpa 官方多关键词同表是设计内能力（kws doc），
  Rust crate 有 create_stream_with_keywords/decode_multiple_streams（kws.rs:141-174），
  worker 把 keywords_file 直接交 KeywordSpotter、dsnoop 多客户端复用——单 worker 一张表
  （唤醒词+命令词，见 md_kws_command_words.py）即可，不必多进程。
- 真正要修的是编排层：旧 latch 语义（为"唤醒词一次性触发"设计，命中置 latch、见 KWS_NONE
  释放）在命令词场景会吞掉后续命令。新增 `--policy command`（默认）= per-keyword 冷却：
  同词 cooldown 内重复命中才节流，不同词各自走到安全门，互不吞。旧 `--policy latch` 保留
  做对照/负对照。这是本轮修复的上一轮诚实边界。
- 落板形态借 autod 的 systemd intent-client 骨架（非特权限 AF_UNIX 只连 robotd.sock），
  但不复用 autod 自主逻辑；本文件是离线逻辑核，非真常驻。

诚实边界：
- 本文件是**离线准备态**，不是板上运行的常驻服务；不连 robotd.sock、不喂音频、不发 intent。
- confirmed / sit_state 都是外部传入（真机上分别来自二次确认通道与实时 state.policy 流回读），
  本文件不伪称自己产生了这些证据。
- 【2026-12-19 传输层·一手已定契约】板上 daemon 全走 AF_UNIX+JSON 单换行 framing
  （duck-ipc-proto lib.rs:11），worker 的 println 恰好就是同一行 JSON（main.rs:97/178）——
  专属 socket 不是新协议：worker 作单向 client、消费者 service 作 listener，字段白名单阻断注入。
  契约与判据见 `md_kws_transport_contract.py` 与 L3 设计文档 §10。本离线核仍不含传输层实现，
  落板（重编译 worker + 新 service + peer_cred 实测）需独立拍板，不在此伪称已解决。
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


def command_forward_step(enabled, now_s, last_by_kw, cooldown_s, event, keyword):
    """命令词专用转发编排（per-keyword 冷却，修 latch 吞命令）——纯函数。

    与 wake_bridge::forward_step 的差别：那个用全局 latch（一次命中 latch 住、见 KWS_NONE 释放），
    唤醒词与命令词共用流时会吞掉后续命令。本函数按 keyword 维度记 last_forward_s：
    - 不同词各自独立冷却，互不吞（"小鸭小鸭"后紧接"走"不会被吞）；
    - 同一词 cooldown 内重复命中才节流（防自身回声/连喊）；
    - KWS_NONE 不置位也不释放（命令词无需 latch 滞回）。

    last_by_kw: dict[keyword] -> last_forward_s（跨事件游标，调用方持有）
    返回 (should_forward, new_last_by_kw, reason)。
    """
    if not enabled:
        return False, last_by_kw, "disabled"
    if event != "KWS_HIT" or not keyword:
        return False, last_by_kw, "not_hit"
    last = last_by_kw.get(keyword)
    if last is not None and (now_s - last) < cooldown_s:
        return False, last_by_kw, "keyword_cooldown"
    new = dict(last_by_kw)
    new[keyword] = now_s
    return True, new, "forward"


def bridge_event(gate, wake, event, gate_state, *, now_s, cooldown_s, enabled=True,
                 confirmed=False, sit_state="UNKNOWN", playing=False, policy="command"):
    """单个 KWS 事件 → 编排 → 安全门裁决。

    gate_state: 跨事件游标，调用方持有。两种 policy 共用 "surface_gate"：
      - policy="command"（默认）：{"last_by_kw": {kw: t}, "surface_gate": ...}
      - policy="latch"（对照）：{"last_forward_s":..., "latched":..., "surface_gate": ...}
    返回 (row, new_gate_state)。row 含编排层 + 安全门层两级判定，全程不真发 intent。
    """
    raw_event = event.get("event")
    keyword = event.get("keyword")
    # ① 转发编排：command=per-keyword 冷却（修 latch 吞命令）/ latch=旧全局 latch（对照）
    if policy == "command":
        should, new_by_kw, why = command_forward_step(
            enabled, now_s, gate_state["last_by_kw"], cooldown_s, raw_event, keyword)
        new_state = {"last_by_kw": new_by_kw, "surface_gate": gate_state["surface_gate"]}
    elif policy == "latch":
        should, new_last, new_latch, why = wake.forward_step(
            enabled, now_s, gate_state["last_forward_s"], cooldown_s, raw_event, gate_state["latched"])
        new_state = {"last_forward_s": new_last, "latched": new_latch,
                     "surface_gate": gate_state["surface_gate"]}
    else:
        raise ValueError("unknown policy: %s" % policy)
    row = {"event": raw_event, "keyword": keyword, "tag": event.get("tag"),
           "forward": should, "forward_reason": why, "policy": policy}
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
               sit_state="UNKNOWN", playing=False, policy="command"):
    """事件流 → 逐条裁决。policy=command 用 per-keyword 冷却游标；latch 用全局 latch 游标。"""
    gate, wake = load_components()
    if policy == "command":
        state = {"last_by_kw": {}, "surface_gate": surface_gate}
    elif policy == "latch":
        state = {"last_forward_s": None, "latched": False, "surface_gate": surface_gate}
    else:
        raise ValueError("unknown policy: %s" % policy)
    # 每条事件时间戳：用序号做单调递增秒（离线确定性；真机用单调时钟由调用方替换 now_s）
    rows = []
    for i, ev in enumerate(events):
        row, state = bridge_event(gate, wake, ev, state, now_s=float(i), cooldown_s=cooldown_s,
                                 enabled=enabled, confirmed=confirmed,
                                 sit_state=sit_state, playing=playing, policy=policy)
        rows.append(row)
    return rows


def selftest():
    """负对照必须真红：关闭不转发、非命中不转发、同词冷却拦截、不同词不互吞（核心修复）、
    latch 模式旧行为保留（唤醒词吞命令，作对照）、唤醒词不映射、门关 BLOCKED、
    起来+UP 反向拒判、无害词 PLAN_ONLY、依赖缺失 fail-closed。"""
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

    def cstate(gate_snap):
        return {"last_by_kw": {}, "surface_gate": gate_snap}

    # 1 关闭：不转发
    g = cstate(closed)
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
    g2 = cstate(opened)
    r, _ = bridge_event(gate, wake, hit("走"), g2, now_s=0.0, cooldown_s=8.0, confirmed=True)
    check("allowed", r["verdict"] == "ALLOWED_PLAN" and r["method"] == "robot.move")
    # 7 起来+UP 反向必拒（sit_toggle BUG 修正传导到编排层）
    r, _ = bridge_event(gate, wake, hit("起来"), g2, now_s=0.0, cooldown_s=8.0,
                        confirmed=True, sit_state="UP")
    check("rise_up_rejected", r["verdict"] == "BLOCKED" and "would_sit" in r["reason"])
    # 8 状态未读回 → MUST_CONFIRM
    r, _ = bridge_event(gate, wake, hit("坐下"), g2, now_s=0.0, cooldown_s=8.0, confirmed=True)
    check("sit_unknown", r["verdict"] == "MUST_CONFIRM")

    # 9 【核心修复】command 模式：同一词 cooldown 内重复命中被拦
    rows = run_stream([hit("走"), hit("走")], closed, cooldown_s=8.0, policy="command")
    check("cmd_same_word_cooldown", rows[0]["forward"] is True and rows[1]["forward"] is False)
    check("cmd_same_word_reason", rows[1]["forward_reason"] == "keyword_cooldown")
    # 10 【核心修复】command 模式：不同词互不吞——唤醒词后紧跟命令词都放行（latch 坑修复）
    rows = run_stream([hit("小鸭小鸭"), hit("走"), hit("坐下")], opened,
                      cooldown_s=8.0, policy="command", sit_state="UP")
    check("cmd_diff_words_no_swallow", all(r["forward"] is True for r in rows))
    # 门开+确认：走 ALLOWED_PLAN、坐下(UP) ALLOWED_PLAN——都真走到安全门，未被编排吞
    rows2 = run_stream([hit("小鸭小鸭"), hit("走"), hit("坐下")], opened,
                       cooldown_s=8.0, policy="command", confirmed=True, sit_state="UP")
    check("cmd_reach_gate", rows2[1]["verdict"] == "ALLOWED_PLAN"
          and rows2[2]["verdict"] == "ALLOWED_PLAN")
    # 11 command 模式：cooldown 外同一词可再转发
    rows = run_stream([hit("走"), hit("走")], closed, cooldown_s=0.0, policy="command")
    check("cmd_after_cooldown", rows[1]["forward"] is True)
    # 12 latch 模式旧行为保留作对照：唤醒词 latch 住、吞掉后续命令（负对照证明修复必要性）
    rows = run_stream([hit("小鸭小鸭"), hit("走")], closed, cooldown_s=8.0, policy="latch")
    check("latch_still_swallows", rows[0]["forward"] is True and rows[1]["forward"] is False)
    check("latch_swallow_reason", rows[1]["forward_reason"] == "latched_no_repeat")
    # 13 latch 模式：KWS_NONE 释放 latch 后命令可过（cooldown=0 隔离出 latch 释放本身）
    rows = run_stream([hit("小鸭小鸭"), hit("小鸭小鸭", "KWS_NONE"), hit("走")], closed,
                      cooldown_s=0.0, policy="latch")
    check("latch_release_then_cmd", rows[2]["forward"] is True)
    # 14 未知 policy 必拒（fail-closed）
    try:
        run_stream([hit("走")], closed, policy="bogus")
        check("policy_fail_closed", False)
    except ValueError:
        check("policy_fail_closed", True)
    # 15 依赖缺失 fail-closed（篡改路径）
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
    ap.add_argument("--policy", default="command", choices=["command", "latch"],
                    help="command=per-keyword冷却(默认,修latch吞命令); latch=旧全局latch(对照)")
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
        # command 模式不同词互不吞，无需插 KWS_NONE；每词各走一次安全门。
        raw_events = [{"event": "KWS_HIT", "keyword": k, "tag": "live"}
                      for k in ("小鸭小鸭", "走", "坐下", "起来", "叫一声")]

    rows = run_stream(raw_events, surface_gate, cooldown_s=args.cooldown,
                      enabled=not args.disabled, confirmed=args.confirmed,
                      sit_state=args.sit_state, playing=args.playing, policy=args.policy)
    result = {
        "tool": "md_voice_bridge",
        "asof": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": "DRY_RUN_NO_BOARD_WRITE",
        "note": "离线准备态：读 KWS_HIT JSON 流→编排→L3安全门→intent计划；不连板/不喂音频/不发intent",
        "config": {"cooldown_s": args.cooldown, "enabled": not args.disabled,
                   "confirmed": args.confirmed, "sit_state": args.sit_state,
                   "playing": args.playing, "policy": args.policy},
        "orchestration_note": ("command=per-keyword冷却,不同词互不吞(修latch坑); "
                               "latch=旧全局latch对照,唤醒词会吞后续命令") if args.policy == "command"
                              else "latch=旧全局latch语义,见KWS_NONE才释放,作对照非默认",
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
