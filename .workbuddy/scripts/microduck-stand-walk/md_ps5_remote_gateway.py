#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PS5 DualSense 遥控网关（离线编译 + 安全门裁决，默认 DRY_RUN，不连板/不发写意图）。

一手依据（pollen-v0.15.1-full/padd/src/main.rs + control48 padd Cargo.toml gilrs=0.11）：
  gilrs 读手柄 -> 转成 robot intent -> robotd.sock；padd 是 unprivileged intent client，
  安全由 robotd 独占裁决。按键映射逐条锚定 padd 源码 main() 的事件循环：
    Start       第一段 robot.init（未 up），第二段 robot.enable {on:false,toggle:true}
    Y (North)   头模式（mode=Head，双摇杆 pose head，速度归零）—— 本网关只读计划，不维持模式状态
    B (East)    姿态模式（robot.pose），退出发 pose active:false
    A (South)   robot.do skill=bindings.a（默认 ground_pick）
    X (West)    robot.do skill=bindings.x（可长按续接）
    LB/RB       robot.do skill=bindings.lb/rb（默认左右踢）
    DPad-Down   robot.do skill=bindings.dpad_down（默认 sit_toggle）
    RT/LT       robot.mouth open=max(rt,lt)；RT 上升沿 robot.sound chirp；LT robot.sound wheee
    Select      短按释放 robot.relax（功能停止，非急停）；长按2s robot.shutdown
    DPad-Right  robot.rebootMotors
    DPad-Up 3s  robot.setMode {mode:walk|roller}
    左摇杆      robot.move {vx=-left_y*max_linear, vy=-left_x*max_linear, vyaw=-right_x*max_angular}
    右摇杆      Head 模式下 robot.head {neck_pitch=right_y*max_head, head_pitch=-left_y*max_head, ...}

安全铁律（B22 意图门反例）：
  - padd 第二段 Start 用 robot.enable {"on":false,"toggle":true}；本网关**不映射裸 toggle
    升级**：init/enable 两段式在物理门未开时一律 BLOCKED（homed=false / 零位样机指纹）。
  - 所有会动意图（move/head/pose/do/init/enable/relax/rebootMotors/setMode）过安全门；
    harmless（sound/mouth）只出 PLAN_ONLY（accepted != 物理动作）。
  - 默认 DRY_RUN_NO_BOARD_WRITE：不连板、不发任何写调用、不假定 accepted=物理动作。

输入：手柄事件列表（dict: {button|axis, value?}）+ 门控快照（复用 ai-intent-surface 结构）。
"""
import argparse
import json
import sys

# DualSense 逻辑按键（gilrs Button 语义）-> (方法, 参数构造, 风险级, 映射注记)
# 参数用占位符，compile 时由输入值代入；None 表示固定值。
BUTTON_MAP = {
    "Start":     ("robot.init",   {}, "actuation", "padd 第一段（未 up 时）"),
    "North":     ("MODE:head",    {}, "mode",      "padd Y：切头模式（本网关不维持状态，出 head 计划需显式 mode=head）"),
    "East":      ("MODE:pose",    {}, "mode",      "padd B：切姿态模式"),
    "South":     ("robot.do",     {"skill": "ground_pick"}, "motion", "padd A=bindings.a 默认 ground_pick"),
    "West":      ("robot.do",     {"skill": "roulade"},     "motion", "padd X=bindings.x 可长按续接"),
    "LeftTrigger":  ("robot.do",  {"skill": "kick_left"},   "motion", "padd LB=bindings.lb（gilrs 叫 LeftTrigger）"),
    "RightTrigger": ("robot.do",  {"skill": "kick_right"},  "motion", "padd RB=bindings.rb"),
    "DPadDown":  ("robot.do",     {"skill": "sit_toggle"},  "motion", "padd DPadDown=bindings.dpad_down"),
    "DPadRight": ("robot.rebootMotors", {}, "actuation", "padd DPadRight 重启舵机"),
    "DPadUp":    ("robot.setMode", {"mode": "roller"}, "actuation", "padd DPadUp 长按3s 切 walk/roller"),
    "Select":    ("robot.relax",  {}, "actuation", "padd Select 短按释放=功能停止（非急停）；长按2s=shutdown（本网关只映射短按）"),
}

AXIS_MAP = {
    "left_x":   ("robot.move", "vx=0,vy=-left_x*max_linear", "motion"),
    "left_y":   ("robot.move", "vx=left_y*max_linear(后退单独限幅),vy=0", "motion"),
    "right_x":  ("robot.move", "vyaw=-right_x*max_angular", "motion"),
    "right_y":  ("robot.move", "head 模式下 head_pitch=-left_y*max_head", "motion"),
    "LeftTrigger2":  ("robot.mouth", "open=max(rt,lt)", "harmless"),
    "RightTrigger2": ("robot.sound", "RT 上升沿 chirp", "harmless"),
}

MOTION_METHODS = {"move", "head", "do", "pose", "stop", "look", "setMode", "rebootMotors"}
ACTUATION_METHODS = {"init", "enable", "relax", "shutdown"}


def risk_of(method):
    """纯函数：按方法前缀分级。"""
    label = method.split(".", 1)[-1] if "." in method else method
    if label in ACTUATION_METHODS:
        return "actuation"
    if label in MOTION_METHODS:
        return "motion"
    return "harmless"


def evaluate(method, params, gate):
    """核心安全裁决：与 AI 网关同款，method_absent / 安全门 / harmless 分层。"""
    label = method.split(".", 1)[1] if "." in method else method
    risk = risk_of(method)
    if label.startswith("MODE:"):
        return {"verdict": "PLAN_ONLY", "reason": "mode_switch_is_local_state_dryrun",
                "method": method, "risk": "mode"}
    if label not in gate.get("present", set()):
        return {"verdict": "BLOCKED", "reason": "method_absent_on_board",
                "method": method, "risk": risk}
    if risk == "harmless":
        return {"verdict": "PLAN_ONLY", "reason": "harmless_intent_dryrun",
                "method": method, "params": params, "risk": risk}
    if not gate.get("safe_to_actuate"):
        blockers = []
        for k, tag in (("torque_enabled", "torque_off"), ("homed", "not_homed"),
                       ("policy_enabled", "policy_off"), ("all_joints_fresh", "servos_not_fresh")):
            if not gate.get(k):
                blockers.append(tag)
        return {"verdict": "BLOCKED", "reason": "safety_gate_closed", "blockers": blockers,
                "method": method, "params": params, "risk": risk}
    return {"verdict": "PLAN_ONLY", "reason": "gate_open_dryrun",
            "method": method, "params": params, "risk": risk}


def compile_events(events, gate, mode="drive"):
    """手柄事件列表 -> 逐条 intent 计划。events: [{"button": "Start"} | {"axis": "left_y", "value": 0.5}]"""
    out = []
    for ev in events:
        if not isinstance(ev, dict):
            out.append({"event": ev, "verdict": "UNRECOGNIZED", "reason": "bad_event_shape"})
            continue
        if "button" in ev:
            b = ev["button"]
            if b not in BUTTON_MAP:
                out.append({"event": ev, "verdict": "UNRECOGNIZED", "reason": "button_not_mapped"})
                continue
            method, params, risk, note = BUTTON_MAP[b]
            row = {"event": ev, "mapping_note": note}
            row.update(evaluate(method, dict(params), gate))
            out.append(row)
        elif "axis" in ev:
            a = ev["axis"]
            if a not in AXIS_MAP:
                out.append({"event": ev, "verdict": "UNRECOGNIZED", "reason": "axis_not_mapped"})
                continue
            method, formula, risk = AXIS_MAP[a]
            # 摇杆值不进真参数（离线不假定物理动作），只记录公式与死区后值
            v = ev.get("value", 0.0)
            dz = 0.1  # padd 默认 deadzone
            v = 0.0 if abs(v) < dz else v
            row = {"event": ev, "after_deadzone": v, "formula": formula}
            row.update(evaluate(method, {}, gate))
            out.append(row)
        else:
            out.append({"event": ev, "verdict": "UNRECOGNIZED", "reason": "no_button_or_axis"})
    return out


def selftest():
    ok = 0
    total = 0
    def check(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
        else:
            print("SELFTEST_FAIL %s" % name, file=sys.stderr)

    closed = {"present": {"move", "head", "do", "pose", "stop", "look", "setMode",
                          "skills", "init", "relax", "enable", "mouth", "sound",
                          "rebootMotors", "shutdown"},
              "policy_enabled": False, "torque_enabled": False, "homed": False,
              "all_joints_fresh": True, "safe_to_actuate": False}
    opened = dict(closed)
    opened.update(policy_enabled=True, torque_enabled=True, homed=True, safe_to_actuate=True)

    # 1 门关：会动按键全 BLOCKED
    for b in ("South", "West", "DPadDown", "Select", "DPadRight", "DPadUp", "Start"):
        r = compile_events([{"button": b}], closed)[0]
        check("gate_closed_%s" % b, r["verdict"] == "BLOCKED" and r["risk"] in ("motion", "actuation"))
    # 2 门开：会动按键 PLAN_ONLY（dryrun，不发）
    for b in ("South", "DPadDown"):
        check("gate_open_%s" % b, compile_events([{"button": b}], opened)[0]["verdict"] == "PLAN_ONLY")
    # 3 harmless 门关也只 PLAN_ONLY（sound/mouth，accepted != 物理动作）
    check("mouth_harmless", compile_events([{"axis": "RightTrigger2", "value": 0.8}], closed)[0]["verdict"] == "PLAN_ONLY")
    # 4 摇杆死区
    r = compile_events([{"axis": "left_y", "value": 0.05}], closed)[0]
    check("deadzone", r["after_deadzone"] == 0.0)
    # 5 未映射按钮/轴 UNRECOGNIZED
    check("unmapped_button", compile_events([{"button": "Share"}], closed)[0]["verdict"] == "UNRECOGNIZED")
    check("unmapped_axis", compile_events([{"axis": "gyro"}], closed)[0]["verdict"] == "UNRECOGNIZED")
    # 6 负对照：方法面缺失 -> BLOCKED（即使门开）
    noface = dict(opened); noface["present"] = {"sound", "mouth"}
    check("method_absent", compile_events([{"button": "South"}], noface)[0]["reason"] == "method_absent_on_board")
    # 7 负对照：不映射裸 toggle 型 robot.enable（B22 安全关键）
    # sit_toggle 是 skill 名不是 enable 的参数；只查 robot.enable 方法是否带 toggle 参数。
    check("no_toggle_enable", all(
        not (m == "robot.enable" and p.get("toggle"))
        for (m, p, _, _) in BUTTON_MAP.values())
        and "robot.enable" not in BUTTON_MAP)
    # 8 Start 是两段式 init（非 toggle）；第二段不在本网关白名单
    check("start_two_stage", BUTTON_MAP["Start"][0] == "robot.init" and "enable" not in BUTTON_MAP)
    # 9 坏事件形状
    check("bad_shape", compile_events(["junk"], closed)[0]["verdict"] == "UNRECOGNIZED")
    # 10 负对照：删 Start 映射必须变色（防恒 PLAN_ONLY 假绿）
    backup = BUTTON_MAP.pop("Start")
    check("neg_remove_start", compile_events([{"button": "Start"}], closed)[0]["verdict"] == "UNRECOGNIZED")
    BUTTON_MAP["Start"] = backup

    print(json.dumps({"selftest": ok == total, "checks": total, "passed": ok,
                      "negative_controls": 4}, ensure_ascii=False))
    return 0 if ok == total else 2


def main():
    if "--selftest" in sys.argv:
        return selftest()
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True, help="手柄事件 JSON 文件（list）")
    ap.add_argument("--gate", required=True, help="门控快照 JSON（ai-intent-surface.json 结构）")
    ap.add_argument("--out", default="ps5-remote-plan.json")
    a = ap.parse_args()
    events = json.load(open(a.events, encoding="utf-8"))
    surf = json.load(open(a.gate, encoding="utf-8"))
    g = surf.get("gate_after_probe", surf) or {}
    gate = {
        "present": set(surf.get("present", [])),
        "policy_enabled": g.get("policy_enabled"), "torque_enabled": g.get("torque_enabled"),
        "homed": g.get("homed"), "all_joints_fresh": g.get("all_joints_fresh"),
        "safe_to_actuate": bool(g.get("safe_to_actuate")),
    }
    plan = compile_events(events, gate)
    result = {"mode": "DRY_RUN_NO_BOARD_WRITE", "events": events, "plan": plan,
              "summary": {
                  "blocked": sum(1 for r in plan if r.get("verdict") == "BLOCKED"),
                  "plan_only": sum(1 for r in plan if r.get("verdict") == "PLAN_ONLY"),
                  "unrecognized": sum(1 for r in plan if r.get("verdict") == "UNRECOGNIZED"),
              }}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({"out": a.out, **result["summary"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
