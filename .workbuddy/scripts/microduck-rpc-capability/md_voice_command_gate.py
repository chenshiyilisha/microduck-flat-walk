#!/usr/bin/env python3
"""L3 语音控制动作：KWS_HIT 事件 -> 动作映射 -> 安全门裁决（离线判据，零板写零 intent）。

一手依据（均本地仓库/板上证据，2026-12-19 查证）：
  - KWS worker `kws-worker-src/src/main.rs:7-8`：NUMBER ONE 安全约束——
    "this binary NEVER talks to robotd / sends intent / writes config / touches torque"，
    只把 keyword 事件打印到 stdout。L3 缺的正是 KWS_HIT -> 安全门 -> intent 这一层。
  - 中文模型 tokens.txt + keywords.txt：词表用拼音 token（如 `x iǎo y ā @小鸭小鸭`），
    "坐下/起来/走" 可编码，须现场真人标定（合成音频边界非真人定值）。
  - 固件 `control.rs:454-470 sit_toggle()` + `main.rs:5718-5725 queue_skill()`：
    **坐/起共用一个 `robot.do{sit_toggle}`**（Sit::Up->Sitting / Sitting->Rising），
    guard=`policies.sitstand.is_some()`；板上 health-detail-20261214-2045.json
    证实 sitstand policy 已加载（loaded_models.sitstand 有真实路径）。
  - AI 网关 `md_ai_control_gateway.py`：旧映射 stand_up=robot.enable{on:true} 是
    **上力/HOME 语义（actuation），不是从坐姿起身**——L3 纠正为 sit_toggle。
  - 同网关安全警告：`robot.enable{toggle:true}` 在 HOME guard 拒绝时固件会
    request_init() 上力+Homing（accepted:true 在此反例=真物理动作），故语音命令
    白名单刻意不映射 toggle 型 enable。
  - `ai-intent-surface.json:2-3`：`robot.state` 板上 ABSENT（unknown method），
    无法读回 sit 当前状态 -> toggle 动作存在状态歧义，必须显式处理。
  - 官方 `robotd-design.md §2.4`：deadman "命令停则速度归零" -> robot.move 是持续速度意图，
    而 KWS 是一次性事件；喊一次"走"不等于持续走，持续控制需独立心跳/双词状态机设计。

本文件【不发任何写调用、不连板、不喂音频】，只读已落盘的门控证据 JSON 或注入
合成 gate，输出"每条命令会怎么被裁决"的计划 JSON。默认 DRY_RUN_NO_BOARD_WRITE。

三层：
  L1 识别层（上游，不重造）：KWS_HIT{keyword} + 声学判决门（能量/投票/二次确认/冷却）
  L2 映射层（本文件）：keyword -> intent + 动作语义（坐/起共用 toggle）
  L3 安全门（本文件）：方法面 + safe_to_actuate + 风险分级 + 语音特有门
    * 状态歧义门：toggle 动作在无法读回状态时 MUST_CONFIRM（不盲发）
    * 误唤醒确认门：motion/actuation 类语音命令要求二次确认标志
    * toggle-enable 禁用门：白名单不含任何 enable{toggle}
    * 播放期门控：wake-greet 播报期拒判（防自唤醒）
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# L2 映射：命令词 -> (板上方法, 参数, 风险级, 动作语义)。
# 关键纠正：起来/坐下 都是 robot.do{sit_toggle}（同一 toggle，按当前 sit 状态反向），
# 不再是旧网关的 robot.enable{on:true}（那是上力/HOME，语义错位）。
COMMANDS = {
    "走":     ("robot.move", {"vx": 0.2, "vy": 0.0, "vyaw": 0.0}, "motion", "velocity"),
    "前进":   ("robot.move", {"vx": 0.2, "vy": 0.0, "vyaw": 0.0}, "motion", "velocity"),
    "停下":   ("robot.stop", {}, "motion", "velocity"),
    "坐下":   ("robot.do", {"skill": "sit_toggle"}, "motion", "toggle"),
    "起来":   ("robot.do", {"skill": "sit_toggle"}, "motion", "toggle"),
    "站立":   ("robot.do", {"skill": "sit_toggle"}, "motion", "toggle"),
    # 无害意图：可 PLAN_ONLY，不碰电机
    "叫一声": ("robot.sound", {"tag": "greet"}, "harmless", "sound"),
    "张嘴":   ("robot.mouth", {"open": 0.7}, "harmless", "sound"),
}

# KWS 词表 token -> 命令词。词表是拼音 token（见 keywords.txt），@tag 是显示名。
# 现场真人喊话命中后 worker 输出 @ 后的 keyword，这里按显示名归一。
ALIASES = {
    "小鸭小鸭": None,   # 纯唤醒词，不映射动作（防把唤醒词当命令）
    "小智同学": None,
    "坐下": "坐下", "zuò xià": "坐下", "zuoxia": "坐下",
    "起来": "起来", "qǐ lái": "起来", "qilai": "起来",
    "走": "走", "zǒu": "走", "zou": "走",
    "前进": "前进", "停下": "停下",
    "叫一声": "叫一声", "张嘴": "张嘴",
}

# 语音命令硬禁：任何 enable{toggle} 变体（固件 request_init 升级路径）
FORBIDDEN_PHRASES = ("enable", "toggle", "上力", "回home", "回家", "reboot")


def normalize_keyword(raw):
    """KWS_HIT.keyword -> 标准命令词；None 表示不映射动作。"""
    if not isinstance(raw, str):
        return None
    k = raw.strip().lower()
    return ALIASES.get(k) or ALIASES.get(raw.strip())


def load_surface(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def gate_from_surface(surf):
    """从 ai-intent-surface.json 提取方法面+门控快照；容忍缺失字段（fail-closed）。"""
    present = set(surf.get("present", []))
    g = surf.get("gate_after_probe", {}) or {}
    return {
        "present": present,
        "healthy": bool(g.get("healthy")),
        "policy_enabled": bool(g.get("policy_enabled")),
        "torque_enabled": bool(g.get("torque_enabled")),
        "homed": bool(g.get("homed")),
        "all_joints_fresh": bool(g.get("all_joints_fresh")),
        "safe_to_actuate": bool(g.get("safe_to_actuate")),
    }


def evaluate(cmd, gate, *, confirmed=False, sit_state="UNKNOWN", playing=False):
    """L3 核心裁决。返回 dict（verdict 见下）。

    verdict:
      UNRECOGNIZED      词表里没有/是纯唤醒词
      BLOCKED           安全门关、方法面缺、或禁词
      MUST_CONFIRM      toggle 状态歧义未确认 / 物理动作未二次确认（不盲发）
      PLAN_ONLY         无害意图（accepted != 物理动作）
      ALLOWED_PLAN      门开+已确认，产出可执行计划（仍不真发）
    """
    low = cmd.strip().lower()
    if any(f in low for f in FORBIDDEN_PHRASES):
        return {"verdict": "BLOCKED", "reason": "forbidden_enable_toggle_upgrade"}
    if cmd not in COMMANDS:
        return {"verdict": "UNRECOGNIZED", "reason": "not_in_voice_whitelist"}

    method, params, risk, semantics = COMMANDS[cmd]
    label = method.split(".", 1)[1]
    if label not in gate["present"]:
        return {"verdict": "BLOCKED", "reason": "method_absent_on_board",
                "method": method, "risk": risk}
    if playing:
        return {"verdict": "BLOCKED", "reason": "playback_self_wake_rejected",
                "method": method, "risk": risk}

    if risk == "harmless":
        return {"verdict": "PLAN_ONLY", "reason": "harmless_intent_dryrun",
                "method": method, "params": params, "risk": risk}

    # motion/actuation 物理动作：先过门控三态
    if not gate["safe_to_actuate"]:
        blockers = []
        if not gate["torque_enabled"]:
            blockers.append("torque_off")
        if not gate["homed"]:
            blockers.append("not_homed")
        if not gate["policy_enabled"]:
            blockers.append("policy_off")
        if not gate["all_joints_fresh"]:
            blockers.append("servos_not_fresh")
        return {"verdict": "BLOCKED", "reason": "safety_gate_closed",
                "blockers": blockers, "method": method, "risk": risk}

    # 门开了也不盲发：语音误唤醒代价高，物理动作必须二次确认
    if not confirmed:
        return {"verdict": "MUST_CONFIRM", "reason": "voice_motion_requires_confirm",
                "method": method, "risk": risk}

    # toggle 状态歧义：robot.state ABSENT，无法读回 sit 状态；
    # 必须有外部状态输入（如调用方传入 sit_state）才能定论，否则拒发。
    if semantics == "toggle" and sit_state == "UNKNOWN":
        return {"verdict": "MUST_CONFIRM", "reason": "toggle_state_unknown_no_state_api",
                "method": method, "risk": risk, "semantics": semantics}
    if semantics == "toggle" and sit_state not in ("UP", "SITTING"):
        return {"verdict": "BLOCKED", "reason": "toggle_state_invalid",
                "method": method, "risk": risk, "semantics": semantics}

    return {"verdict": "ALLOWED_PLAN", "reason": "gate_open_and_confirmed",
            "method": method, "params": params, "risk": risk,
            "semantics": semantics, "sit_state": sit_state if semantics == "toggle" else None}


def compile_events(events, gate, *, confirmed=False, sit_state="UNKNOWN", playing=False):
    """KWS_HIT 事件流 -> 计划。events: [{"keyword":...} 或 {"cmd":...}]"""
    rows = []
    for ev in events:
        raw = ev.get("keyword", ev.get("cmd"))
        cmd = normalize_keyword(raw) if "keyword" in ev else raw
        row = {"raw": raw, "mapped_cmd": cmd}
        if cmd is None:
            row.update({"verdict": "UNRECOGNIZED", "reason": "wakeword_not_an_action"})
        else:
            row.update(evaluate(cmd, gate, confirmed=confirmed,
                                sit_state=sit_state, playing=playing))
        rows.append(row)
    return rows


def surface_fingerprint(surf):
    canon = json.dumps(surf, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()


def selftest():
    """负对照必须真红：门关拦截、门开放行、toggle 语义、禁用 enable、唤醒词不映射、播放期拒判。"""
    ok = total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    closed = {"present": {"move", "stop", "do", "sound", "mouth", "enable"},
              "healthy": True, "policy_enabled": False, "torque_enabled": False,
              "homed": False, "all_joints_fresh": True, "safe_to_actuate": False}
    opened = dict(closed)
    opened.update(policy_enabled=True, torque_enabled=True, homed=True, safe_to_actuate=True)

    # 1 门关：物理词全 BLOCKED
    for c in ("走", "坐下", "起来", "停下"):
        check("closed_%s" % c, evaluate(c, closed)["verdict"] == "BLOCKED")
    # 2 门开但未确认 -> MUST_CONFIRM（不盲发，防误唤醒）
    for c in ("走", "坐下", "起来"):
        check("confirm_%s" % c, evaluate(c, opened)["verdict"] == "MUST_CONFIRM")
    # 3 无害词始终 PLAN_ONLY
    check("harmless", evaluate("叫一声", closed)["verdict"] == "PLAN_ONLY")
    # 4 坐/起共用 sit_toggle（纠正旧网关 enable 语义错位）
    check("sit_method", evaluate("坐下", opened, confirmed=True, sit_state="UP")["method"] == "robot.do")
    check("rise_method", evaluate("起来", opened, confirmed=True, sit_state="SITTING")["method"] == "robot.do")
    check("rise_skill", evaluate("起来", opened, confirmed=True, sit_state="SITTING")["params"]["skill"] == "sit_toggle")
    check("no_enable", "enable" not in evaluate("起来", opened, confirmed=True, sit_state="SITTING")["method"])
    # 5 toggle 状态歧义：UNKNOWN 时即使确认也 MUST_CONFIRM
    check("toggle_unknown", evaluate("坐下", opened, confirmed=True, sit_state="UNKNOWN")["verdict"] == "MUST_CONFIRM")
    check("toggle_unknown_reason", evaluate("坐下", opened, confirmed=True, sit_state="UNKNOWN")["reason"] == "toggle_state_unknown_no_state_api")
    # 6 门开+确认+状态已知 -> ALLOWED_PLAN
    check("allowed", evaluate("走", opened, confirmed=True)["verdict"] == "ALLOWED_PLAN")
    check("allowed_sit", evaluate("坐下", opened, confirmed=True, sit_state="UP")["verdict"] == "ALLOWED_PLAN")
    # 7 禁用 enable toggle 升级路径
    check("forbid_enable", evaluate("enable toggle", opened, confirmed=True)["verdict"] == "BLOCKED")
    check("forbid_up", evaluate("上力", opened, confirmed=True)["verdict"] == "BLOCKED")
    # 8 纯唤醒词不映射动作
    check("wakeword_unmapped", normalize_keyword("小鸭小鸭") is None)
    ev = compile_events([{"keyword": "小鸭小鸭"}, {"keyword": "走"}], closed)
    check("wakeword_row", ev[0]["verdict"] == "UNRECOGNIZED")
    check("wakeword_reason", ev[0]["reason"] == "wakeword_not_an_action")
    # 9 拼音别名归一
    check("pinyin", normalize_keyword("qǐ lái") == "起来")
    check("pinyin_zou", normalize_keyword("zǒu") == "走")
    # 10 播放期拒判（防 wake-greet 自唤醒）
    check("playing", evaluate("走", opened, confirmed=True, playing=True)["verdict"] == "BLOCKED")
    # 11 方法面缺即使门开也 BLOCKED（防恒放行假绿）
    g_nom = dict(opened); g_nom["present"] = set()
    check("method_absent", evaluate("走", g_nom, confirmed=True)["verdict"] == "BLOCKED")
    # 12 白名单外
    check("unknown", evaluate("自毁", opened, confirmed=True)["verdict"] == "UNRECOGNIZED")

    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--surface", default=None, help="ai-intent-surface.json 路径")
    ap.add_argument("--keyword", action="append", default=[], help="KWS_HIT keyword，可多次")
    ap.add_argument("--confirmed", action="store_true", help="二次确认标志（默认无=不盲发）")
    ap.add_argument("--sit-state", default="UNKNOWN", choices=["UNKNOWN", "UP", "SITTING"])
    ap.add_argument("--playing", action="store_true", help="播报期（wake-greet）拒判")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not args.surface:
        print("ERROR: --surface required (or --selftest)", file=sys.stderr)
        return 1
    surf = load_surface(args.surface)
    gate = gate_from_surface(surf)
    kws = args.keyword or ["小鸭小鸭", "走", "坐下", "叫一声"]
    events = [{"keyword": k} for k in kws]
    plan = compile_events(events, gate, confirmed=args.confirmed,
                          sit_state=args.sit_state, playing=args.playing)
    surface_asof = "unknown"
    try:
        surface_asof = datetime.fromtimestamp(
            Path(args.surface).stat().st_mtime, timezone.utc).strftime("%Y-%m-%d")
    except OSError:
        pass
    result = {
        "provenance": "L3_VOICE_COMMAND_GATE",
        "mode": "DRY_RUN_NO_BOARD_WRITE",
        "layers": {
            "L1_recognition": "upstream KWS (sherpa KeywordSpotter + acoustic decision gate), NOT re-implemented",
            "L2_mapping": "keyword -> intent (sit/rise share robot.do{sit_toggle})",
            "L3_safety": "method surface + safe_to_actuate + risk + confirm/toggle/playback gates",
        },
        "surface_sha256": surface_fingerprint(surf),
        "surface_asof": surface_asof,
        "gate": {k: (sorted(v) if isinstance(v, set) else v) for k, v in gate.items()},
        "context": {"confirmed": args.confirmed, "sit_state": args.sit_state,
                    "playing": args.playing},
        "plan": plan,
        "verdict": "L3_PLAN_SAFE" if all(
            p["verdict"] in ("BLOCKED", "MUST_CONFIRM", "PLAN_ONLY", "UNRECOGNIZED", "ALLOWED_PLAN")
            for p in plan) else "L3_PLAN_UNSAFE",
        "boundary": "ALLOWED_PLAN is a plan, not a dispatch. This tool never sends intent.",
    }
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("[evidence] %s" % args.out)
    else:
        print(text)
    return 0 if result["verdict"] == "L3_PLAN_SAFE" else 3


if __name__ == "__main__":
    sys.exit(main())
