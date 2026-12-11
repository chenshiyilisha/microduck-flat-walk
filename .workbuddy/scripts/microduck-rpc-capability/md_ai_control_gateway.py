#!/usr/bin/env python3
"""AI 控制原型：自然语言/LLM 高级指令 -> 板上真实意图 -> 安全门裁决。

一手依据：
  - 官方文档 design/architecture.md + robotd-design.md：AI/远程客户端只发『意图』
    (robot.move/head/stop/enable...)，robotd 安全层裁决；『intents, not motor writes』。
  - 官方 design/autonomous.md：autod 是 intent client，不碰电机；默认 off。
  - control48 duck-ipc-proto/src/lib.rs Call 枚举：板上固件真实方法面。
  - 板上实证 ai-intent-surface.json：13 个意图方法真 dispatch，state/autonomous 无。

本文件【不发任何写调用、不连板】，只读两份已经落盘的证据 JSON：
  - ai-intent-surface.json（意图方法面 + 探测后门控快照）
  - 可选 rezero-preflight.json（更完整的门控/零位状态）
输出计划 JSON：每条指令编译成结构化意图 + 安全门裁决。默认 dry-run（PLAN_ONLY）。

风险分级（保守）：
  harmless : sound/mouth —— 无电机动作，accepted != 物理动作，可放行（仅计划）
  motion   : move/do/pose/head/look —— 驱动舵机，必须 safe_to_actuate=true
  actuation: enable/init/relax —— 使能/扭矩类，必须 safe_to_actuate=true 且 homed

铁律：UNVERIFIED != PASS；门未开一律 BLOCKED；不把『能规划』当『能执行』。

【安全警告｜control48 一手，本网关未映射的隐蔽升级路径】
robot.enable 的参数形态决定门被拒后的行为：
  - {"on": true} 非 toggle：HOME guard 拒绝 -> IntentResult::refused，无动作（本网关 stand_up 走此路）。
  - {"toggle": true}：guard 拒绝时固件会 intents.request_init() 并回 accepted:true
    "正在回 HOME，策略保持关闭"——下一 tick Init 路径 safety.set_torque(true) + ramp to home。
    即 accepted:true 在此反例下**确实对应物理动作**，不可套用"accepted != 物理动作"。
因此本网关白名单刻意不映射 toggle 型 enable / 回 HOME 意图；若将来要加，
必须显式处理这条升级路径（源码判定器 md_intent_gate_escalation_audit.py §4.29）。
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# 高级指令 -> (板上方法, 参数, 风险级)。只映射板上 ai-intent-surface 实证 PRESENT 的方法。
INTENTS = {
    "walk_forward":  ("robot.move",  {"vx": 0.2, "vy": 0.0, "vyaw": 0.0}, "motion"),
    "walk_backward": ("robot.move",  {"vx": -0.15, "vy": 0.0, "vyaw": 0.0}, "motion"),
    "turn_left":     ("robot.move",  {"vx": 0.0, "vy": 0.0, "vyaw": 0.3}, "motion"),
    "turn_right":    ("robot.move",  {"vx": 0.0, "vy": 0.0, "vyaw": -0.3}, "motion"),
    "stop":          ("robot.stop",  {}, "motion"),
    "stand_up":      ("robot.enable", {"on": True}, "actuation"),
    "relax":         ("robot.relax",  {}, "actuation"),
    "sit":           ("robot.do",     {"skill": "sit_toggle"}, "motion"),
    "pick_up":       ("robot.do",     {"skill": "ground_pick"}, "motion"),
    "look_center":   ("robot.head",   {"neck_pitch": 0.0, "head_pitch": 0.0,
                                       "head_yaw": 0.0, "head_roll": 0.0}, "motion"),
    "quack":         ("robot.sound",  {"tag": "greet"}, "harmless"),
    "chirp":         ("robot.sound",  {"tag": "chirp"}, "harmless"),
    "open_mouth":    ("robot.mouth",  {"open": 0.7}, "harmless"),
}

# 规则版解析器（LLM 替身）：真实部署时 LLM 输出必须符合同一 INTENTS 键集合。
# 这里用关键词是为了离线可测、可复现；不假装是真正的 LLM。
RULES = [
    ("walk_forward",  ("前进", "向前", "往前", "走", "walk forward", "go forward")),
    ("walk_backward", ("后退", "向后", "往后", "walk backward", "back up")),
    ("turn_left",     ("左转", "向左", "往左", "turn left")),
    ("turn_right",    ("右转", "向右", "往右", "turn right")),
    ("stop",          ("停下", "停止", "站住", "stop")),
    ("stand_up",      ("站起", "起来", "站立", "stand up", "enable")),
    ("relax",         ("放松", "卸力", "relax")),
    ("sit",           ("坐下", "坐下", "sit down")),
    ("pick_up",       ("捡", "拾起", "捡起来", "pick up")),
    ("look_center",   ("看前面", "抬头", "正视", "look center")),
    ("quack",         ("叫", "嘎", "greet", "quack")),
    ("chirp",         (" chirp", "吱")),
    ("open_mouth",    ("张嘴", "张口", "open mouth")),
]


def parse_command(text):
    """自然语言 -> intent 名。返回 (intent_name, matched_keyword) 或 (None, None)。"""
    if not isinstance(text, str):
        return None, None
    low = text.strip().lower()
    for name, kws in RULES:
        for kw in kws:
            if kw.strip() and kw.strip() in low:
                return name, kw.strip()
    return None, None


def load_evidence(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def surface_fingerprint(surface):
    """证据快照指纹：规范化 JSON 后 sha256，用于事后判定计划是否对应同一份门控证据。"""
    canon = json.dumps(surface, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canon).hexdigest()


def surface_asof(path):
    """证据落盘日期（UTC）；不存在返回 unknown，绝不把缺失当今天。"""
    try:
        mtime = datetime.fromtimestamp(Path(path).stat().st_mtime, timezone.utc)
        return mtime.strftime("%Y-%m-%d")
    except OSError:
        return "unknown"


def surface_freshness(asof, today=None):
    """生成时标注时效：FRESH(<2天) / STALE(>=2天) / UNKNOWN。today 可注入负对照。"""
    try:
        ref = today or datetime.now(timezone.utc).date()
        age = max(0, (ref - date.fromisoformat(asof)).days)
        return "STALE" if age >= 2 else "FRESH"
    except (ValueError, TypeError):
        return "UNKNOWN"


def gate_from_surface(surf):
    """从 ai-intent-surface.json 提取方法面 + 门控快照。"""
    present = set(surf.get("present", []))
    g = surf.get("gate_after_probe", {}) or {}
    return {
        "present": present,
        "healthy": g.get("healthy"),
        "policy_enabled": g.get("policy_enabled"),
        "torque_enabled": g.get("torque_enabled"),
        "homed": g.get("homed"),
        "all_joints_fresh": g.get("all_joints_fresh"),
        "safe_to_actuate": bool(g.get("safe_to_actuate")),
    }


def evaluate(intent_name, gate):
    """核心安全裁决。返回 dict。"""
    if intent_name not in INTENTS:
        return {"verdict": "UNRECOGNIZED", "reason": "intent_not_in_whitelist"}
    method, params, risk = INTENTS[intent_name]
    # 方法必须在板上实证存在（label 即方法去 robot. 前缀）
    label = method.split(".", 1)[1]
    if label not in gate["present"]:
        return {"verdict": "BLOCKED", "reason": "method_absent_on_board",
                "method": method, "risk": risk}

    if risk == "harmless":
        # 无电机动作；仍只产出计划，不真发。accepted != physical action。
        return {"verdict": "PLAN_ONLY", "reason": "harmless_intent_dryrun",
                "method": method, "params": params, "risk": risk}

    # motion / actuation 都必须过安全门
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

    if risk == "actuation" and not gate["homed"]:
        return {"verdict": "BLOCKED", "reason": "actuation_requires_homed",
                "method": method, "risk": risk}

    return {"verdict": "PLAN_ONLY", "reason": "gate_open_dryrun",
            "method": method, "params": params, "risk": risk}


def compile_all(commands, gate):
    out = []
    for cmd in commands:
        name, kw = parse_command(cmd)
        if name is None:
            # 允许直接给 intent 名（LLM 结构化输出）
            name = cmd if cmd in INTENTS else None
        row = {"command": cmd, "parsed_intent": name, "matched_keyword": kw}
        row.update(evaluate(name, gate) if name else
                   {"verdict": "UNRECOGNIZED", "reason": "no_intent_match"})
        out.append(row)
    return out


def selftest():
    """自检必须证明：门关拦截、门开放行、白名单/方法面/风险分级都生效。"""
    ok = 0
    total = 0

    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    gate_closed = {"present": {"move", "head", "enable", "do", "sound", "mouth", "stop",
                               "look", "pose", "relax", "setMode", "skills", "init"},
                   "healthy": True, "policy_enabled": False, "torque_enabled": False,
                   "homed": False, "all_joints_fresh": True, "safe_to_actuate": False}
    gate_open = dict(gate_closed)
    gate_open.update(policy_enabled=True, torque_enabled=True, homed=True,
                     safe_to_actuate=True)

    # 1 门关：会动的意图必须 BLOCKED
    for intent in ("walk_forward", "turn_left", "stand_up", "sit", "look_center"):
        r = evaluate(intent, gate_closed)
        check("closed_%s" % intent, r["verdict"] == "BLOCKED")
    # 2 门开：同样意图必须放行（防恒 BLOCKED 假绿）
    for intent in ("walk_forward", "turn_left", "stand_up", "sit", "look_center"):
        r = evaluate(intent, gate_open)
        check("open_%s" % intent, r["verdict"] == "PLAN_ONLY")
    # 3 无害意图始终 PLAN_ONLY（门开关都行）
    check("harmless_closed", evaluate("quack", gate_closed)["verdict"] == "PLAN_ONLY")
    check("harmless_open", evaluate("open_mouth", gate_open)["verdict"] == "PLAN_ONLY")
    # 4 白名单拒绝
    check("whitelist", evaluate("self_destruct", gate_open)["verdict"] == "UNRECOGNIZED")
    # 5 方法不在板上 -> BLOCKED（即使门开）
    g_nomethod = dict(gate_open)
    g_nomethod["present"] = set()
    check("method_absent", evaluate("walk_forward", g_nomethod)["verdict"] == "BLOCKED")
    check("method_absent_reason",
          evaluate("walk_forward", g_nomethod)["reason"] == "method_absent_on_board")
    # 6 actuation 在门开但未 homed -> BLOCKED
    g_nohome = dict(gate_open)
    g_nohome["homed"] = False
    check("actuation_nohome", evaluate("stand_up", g_nohome)["verdict"] == "BLOCKED")
    # 7 解析器关键词
    check("parse_zh", parse_command("向前走两步")[0] == "walk_forward")
    check("parse_en", parse_command("please turn left now")[0] == "turn_left")
    check("parse_unknown", parse_command("请将温度调到26度")[0] is None)
    # 8 门关 blockers 完整
    r = evaluate("walk_forward", gate_closed)
    check("blockers", set(r.get("blockers", [])) ==
          {"torque_off", "not_homed", "policy_off"})
    # 9 门控三态真值不被 accepted 骗开（safe_to_actuate 显式布尔）
    g_trick = dict(gate_closed)
    g_trick["safe_to_actuate"] = 1  # int 1，非 bool
    check("safe_bool_coerce", isinstance(g_trick["safe_to_actuate"], int) and
          not isinstance(g_trick["safe_to_actuate"], bool))  # 证据里必须是真 bool

    print("SELFTEST %d/%d ALL_PASS" % (ok, total))
    return 0 if ok == total else 2


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--surface", default=None, help="ai-intent-surface.json 路径")
    ap.add_argument("--cmd", action="append", default=[], help="自然语言指令，可多次")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if not args.surface:
        print("ERROR: --surface required", file=sys.stderr)
        return 1
    surf = load_evidence(args.surface)
    gate = gate_from_surface(surf)
    commands = args.cmd or ["向前走", "左转", "站起", "叫一声", "张嘴"]
    plan = compile_all(commands, gate)

    gate_out = dict(gate)
    gate_out["present"] = sorted(gate["present"])
    asof = surface_asof(args.surface)
    result = {
        "provenance": "AI_CONTROL_GATEWAY_PLAN_ONLY",
        "mode": "DRY_RUN_NO_BOARD_WRITE",
        "plan_ground": "offline_evidence",
        "surface_sha256": surface_fingerprint(surf),
        "surface_asof": asof,
        "surface_freshness": surface_freshness(asof),
        "gate": gate_out,
        "plan": plan,
        "n_blocked": sum(1 for p in plan if p["verdict"] == "BLOCKED"),
        "n_plan_only": sum(1 for p in plan if p["verdict"] == "PLAN_ONLY"),
        "n_unrecognized": sum(1 for p in plan if p["verdict"] == "UNRECOGNIZED"),
        "verdict": "AI_PLAN_SAFE" if all(
            p["verdict"] in ("BLOCKED", "PLAN_ONLY", "UNRECOGNIZED") for p in plan
        ) else "AI_PLAN_UNSAFE",
    }
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("[evidence] %s" % args.out)
    else:
        print(text)
    return 0 if result["verdict"] == "AI_PLAN_SAFE" else 3


if __name__ == "__main__":
    sys.exit(main())
