#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A3/A6/A7 只读诊断门禁：确保系统信息/服务/日志、策略/模型、更新状态
这条只读链路的结构约束不被无声回退（stdlib-only）。

为什么需要它：这三个功能只做只读展示，零运动风险。最容易被后人「顺手」破坏的
是三条铁律：① 把只读方法误当写类（丢失断链重放能力）；② Mock 下也去查（伪造实机
读数）；③ 缺字段被填成 0/false（造假）。纯功能测试锁不住这些结构性质，故设门禁。

判据（绑一手 fanhao 副本 API40 lib.rs / route.rs）：
  · Wire.Method 必有 system.services / update.listInstalled / update.log 等常量；
  · system.logs 的 deny_unknown_fields ⇒ 源码写键时只用 unit/lines/boot 三键；
  · RobotSession.isReadOnly 白名单包含全部新增只读方法；
  · RobotRepository.refreshDiagnostics 必须 Mock 不查 + 未 READY 不查；
  · UI 必须有刷新入口且经 ViewModel（不绕过用户主动触发）。

判据独立于被测值：只锁结构性签名，不锁文本内容/数量。
verdict: OK / NOT_PASS / UNVERIFIED_ARTIFACTS_ABSENT；末尾打印 RESULT: N errors。

用法：
    python tools/check_diagnostics_readonly.py
    python tools/check_diagnostics_readonly.py --selftest
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CORE = BASE / "core/src/main/kotlin/io/microduck/app/core"
APP = BASE / "app/src/main/kotlin/io/microduck/app"

FILES = {
    "wire": CORE / "Wire.kt",
    "session": CORE / "RobotSession.kt",
    "repo": CORE / "RobotRepository.kt",
    "diag": CORE / "DiagnosticsSnapshot.kt",
    "vm": APP / "MainViewModel.kt",
    "activity": APP / "MainActivity.kt",
    "health": CORE / "HealthSnapshot.kt",
    "drive": APP / "DriveActivity.kt",
}

# 一手 lib.rs：这些是只读诊断方法，必须进 isReadOnly 白名单
READ_ONLY_METHODS = [
    "SYSTEM_INFO", "SYSTEM_SERVICES", "SYSTEM_LOGS",
    "ROBOT_POLICIES", "ROBOT_MODE", "ROBOT_SKILLS", "ROBOT_MODEL",
    "PAD_STATUS", "PAD_BINDINGS", "ROBOT_VOLUME",
    "UPDATE_STATUS", "UPDATE_LIST_INSTALLED", "UPDATE_LOG",
]

# Wire.Method 必须定义的方法名常量（字符串字面值，抄自 lib.rs pub mod method）
METHOD_CONSTANTS = {
    "SYSTEM_SERVICES": "system.services",
    "ROBOT_SKILLS": "robot.skills",
    "ROBOT_MODE": "robot.mode",
    "PAD_STATUS": "pad.status",
    "PAD_BINDINGS": "pad.bindings",
    "ROBOT_VOLUME": "robot.volume",
    "UPDATE_LIST_INSTALLED": "update.listInstalled",
    "UPDATE_LOG": "update.log",
    "NET_FORGET": "net.forget",
}

# 一手 result 形状为顶层数组的方法：configd/src/main.rs:472 units::all() → Vec<ServiceUnit>；
# updaterd 的 status/listInstalled 同样是 Vec。call() 用 getAsJsonObject 会吞成 null ⇒ 假未读到。
ARRAY_RESULT_METHODS = [
    "SYSTEM_SERVICES", "UPDATE_STATUS", "UPDATE_LIST_INSTALLED",
]


def load_all() -> dict[str, str]:
    out: dict[str, str] = {}
    for k, p in FILES.items():
        try:
            out[k] = p.read_text(encoding="utf-8")
        except OSError:
            out[k] = ""
    return out


def code_only(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def body_of(src: str, signature: str) -> str:
    i = src.find(signature)
    if i < 0:
        return ""
    j = src.find("{", i)
    if j < 0:
        return ""
    depth = 0
    for k in range(j, len(src)):
        if src[k] == "{":
            depth += 1
        elif src[k] == "}":
            depth -= 1
            if depth == 0:
                return src[j:k + 1]
    return src[j:]


def evaluate(src: dict[str, str], quiet: bool = False) -> tuple[str, list[str]]:
    errs: list[str] = []

    def need(cond: bool, msg: str) -> None:
        if not cond:
            errs.append(msg)

    for k, p in FILES.items():
        need(bool(src.get(k)), f"{k} 缺失或为空：{p}")
    if any(not src.get(k) for k in FILES):
        if not quiet:
            print("VERDICT = UNVERIFIED_ARTIFACTS_ABSENT")
        return "UNVERIFIED_ARTIFACTS_ABSENT", errs

    wire = code_only(src["wire"])
    session = code_only(src["session"])
    repo = code_only(src["repo"])
    diag = code_only(src["diag"])
    vm = code_only(src["vm"])
    act = code_only(src["activity"])
    health = code_only(src["health"])
    drive = code_only(src["drive"])

    # ① Wire.Method 常量（一手方法名，别自创）
    for name, value in METHOD_CONSTANTS.items():
        need(re.search(rf"const val {name}\s*=\s*\"{re.escape(value)}\"", wire) is not None,
             f"Wire.Method 缺 {name} = \"{value}\"")

    # ② 只读白名单包含全部诊断方法（isReadOnly 是 = method in setOf(...) 表达式体，
    #    用圆括号提取，不能用 body_of 找花括号 —— 会跨到下一个函数）
    ro_m = re.search(r"private fun isReadOnly\([^)]*\)\s*:\s*Boolean\s*=\s*method in setOf\(([^)]*)\)",
                     session, re.S)
    need(ro_m is not None, "RobotSession.isReadOnly 的 setOf 白名单未找到")
    ro = ro_m.group(1) if ro_m else ""
    for name in READ_ONLY_METHODS:
        # 词边界：Method.ROBOT_MODE 不能被 Method.ROBOT_MODEL 的子串假绿。
        need(re.search(rf"Method\.{re.escape(name)}\b", ro) is not None,
             f"isReadOnly 白名单缺 Method.{name}（断链后无法安全重放）")

    # ③ system.logs 的 deny_unknown_fields：参数只准 unit/lines/boot
    refresh = body_of(repo, "fun refreshDiagnostics()")
    need(bool(refresh), "RobotRepository.refreshDiagnostics 函数体未找到")
    logs_call = re.search(r"Method\.SYSTEM_LOGS\s*,\s*mapOf\(([^)]*)\)", refresh)
    need(logs_call is not None, "refreshDiagnostics 未按一手契约传 LogsParams")
    if logs_call:
        keys = set(re.findall(r'"(\w+)"\s+to', logs_call.group(1)))
        need(keys == {"unit", "lines", "boot"},
             f"LogsParams 键集不符 deny_unknown_fields（应 unit/lines/boot，实际 {keys}）")

    # ④ Mock 不查 + 未 READY 不查（防伪造实机读数）
    need("kind == \"MOCK\"" in refresh, "refreshDiagnostics 未排除 Mock（伪造实机读数）")
    need("RobotSession.State.READY" in refresh, "refreshDiagnostics 未要求会话 READY")

    # ④b 顶层数组 result 必须走 callRaw —— 一手 configd/src/main.rs:472 与 updaterd Vec。
    #     call() 内部 getAsJsonObject 遇数组抛异常吞成 null ⇒ 真机读到也显示「未读到」。
    for name in ARRAY_RESULT_METHODS:
        need(re.search(rf"callRaw\(\s*Method\.{name}\b", refresh) is not None,
             f"refreshDiagnostics 对 {name} 未用 callRaw（顶层数组被 call 吞成 null）")
        need(re.search(rf"(?<!Raw)\bcall\(\s*Method\.{name}\b", refresh) is None,
             f"refreshDiagnostics 对 {name} 仍用 call()（假未读到）")
    need("callRaw(Method.ROBOT_SKILLS)" in refresh,
         "refreshDiagnostics 未拉 robot.skills 只读技能表")
    need("call(Method.ROBOT_MODE)" in refresh,
         "refreshDiagnostics 未拉 robot.mode 只读模式")
    need("call(Method.PAD_STATUS)" in refresh,
         "refreshDiagnostics 未拉 pad.status 只读手柄")
    need("call(Method.PAD_BINDINGS)" in refresh,
         "refreshDiagnostics 未拉 pad.bindings 只读键位")
    need("call(Method.ROBOT_VOLUME)" in refresh,
         "refreshDiagnostics 未拉 robot.volume 只读音量")

    # ④c 解析器与一手字段对齐（字面量只出现在被测源码的字符串里，code_only 已去注释）
    need(re.search(r"result\.isJsonArray\s*->\s*result\.asJsonArray", diag) is not None,
         "parseServices 不认顶层 JsonArray（一手 result 形状）")
    pol_body = body_of(diag, "fun parsePolicies")
    need('"skills"' in pol_body, "parsePolicies 缺一手字段 skills（真机技能名恒空）")
    need("fun parseSkills" in diag and '"built_in"' in diag,
         "DiagnosticsSnapshot 缺 SkillsResult 解析（skills / built_in）")
    need("fun parsePolicyStatus" in diag and '"sitting"' in diag and '"homed"' in diag,
         "DiagnosticsSnapshot 缺 sitting/homed 解析（control.69 PoliciesResult）")
    need("fun parseMode" in diag and '"autonomous"' in diag,
         "DiagnosticsSnapshot 缺 robot.mode / autonomous 解析")
    need("fun parsePad" in diag and '"pads"' in diag and '"driver"' in diag,
         "DiagnosticsSnapshot 缺 pad.status 解析")
    need("fun parseVolume" in diag and '"applies"' in diag,
         "DiagnosticsSnapshot 缺 robot.volume / applies 解析")
    need("fun parsePadBindings" in diag and '"bindings"' in diag,
         "DiagnosticsSnapshot 缺 pad.bindings 解析")
    need('"slots"' in diag and "slotsPresent" in diag,
         "DiagnosticsSnapshot 缺 policies.slots 解析")
    need("goal_pwm" in health and "goalPwm" in health,
         "HealthSnapshot 缺 goal_pwm 解析")
    need("未读到" in health and "885" in health,
         "HealthSnapshot goal_pwm 缺席必须写未读到且标满量程 885")

    # ⑤ 缺数据不造假：解析器用 nullable / emptyList，不填 0/false
    need("data class DiagnosticsSnapshot" in diag, "DiagnosticsSnapshot 数据类缺失")
    need("isEmpty" in diag, "DiagnosticsSnapshot 缺 isEmpty（UI 无法区分未查询/空数据）")
    need("?: return emptyList()" in diag or "?: emptyList()" in diag,
         "诊断解析缺空列表兜底（缺数据可能造假）")

    # ⑥ UI：刷新入口经 ViewModel，且健康页有诊断文本
    need(re.search(r"fun onRefreshDiagnostics\(\)", vm) is not None,
         "MainViewModel 缺 onRefreshDiagnostics 事件入口")
    need(re.search(r"viewModel\.onRefreshDiagnostics\(\)", act) is not None,
         "MainActivity 未把刷新按钮接到 ViewModel")
    need("diagnosticsText" in act, "MainActivity 健康页缺诊断展示文本")
    need("robot.skills" in act, "MainActivity 健康页缺 robot.skills 技能表展示")
    need("robot.mode" in act, "MainActivity 健康页缺 robot.mode 只读展示")
    need("坐姿" in act, "MainActivity 健康页缺 sitting 只读展示")
    need("pad.status" in act, "MainActivity 健康页缺 pad.status 只读展示")
    need("pad.bindings" in act, "MainActivity 健康页缺 pad.bindings 只读展示")
    need("robot.volume" in act, "MainActivity 健康页缺 robot.volume 只读展示")
    need("App hello 发" in act, "MainActivity 未展示 App hello 与对端版本对照")
    need("不是板地址" in drive, "DriveActivity 把 127.0.0.1 回环说成板地址")
    need("记下板 IPv4" in act, "MainActivity 未提供记下板 IPv4（不填 7788）")
    need(":7788" in act, "记下板 IPv4 文案未声明不拼 7788")

    verdict = "NOT_PASS" if errs else "OK"
    if not quiet:
        print(f"VERDICT = {verdict}")
        print(f"RESULT: {len(errs)} errors")
    return verdict, errs


def selftest(src: dict[str, str]) -> list[tuple[str, bool]]:
    """注入式负对照：把只读链路改坏，判据必须变红。"""
    def variant(**kw: str) -> dict[str, str]:
        return {**src, **kw}

    wire = src.get("wire", "")
    session = src.get("session", "")
    repo = src.get("repo", "")
    diag = src.get("diag", "")
    vm = src.get("vm", "")
    act = src.get("activity", "")
    health = src.get("health", "")
    drive = src.get("drive", "")

    cases: list[tuple[str, dict[str, str]]] = [
        ("负对照:Wire 删 system.services 常量必红",
         variant(wire=wire.replace('const val SYSTEM_SERVICES = "system.services"', ''))),
        ("负对照:isReadOnly 剔除 system.logs 必红",
         variant(session=session.replace("Method.SYSTEM_LOGS,", ""))),
        ("负对照:LogsParams 多带非法键必红",
         variant(repo=repo.replace('"unit" to "robotd", "lines" to 80, "boot" to 0',
                                   '"unit" to "robotd", "extra" to 1'))),
        ("负对照:refreshDiagnostics 放开 Mock 必红",
         variant(repo=repo.replace('kind == "MOCK" || ', ''))),
        ("负对照:ViewModel 删刷新入口必红",
         variant(vm=vm.replace("fun onRefreshDiagnostics()", "fun noRefresh()"))),
        ("负对照:services 改回 call() 必红",
         variant(repo=repo.replace("callRaw(Method.SYSTEM_SERVICES)", "call(Method.SYSTEM_SERVICES)"))),
        ("负对照:update.status 改回 call() 必红",
         variant(repo=repo.replace("callRaw(Method.UPDATE_STATUS)", "call(Method.UPDATE_STATUS)"))),
        ("负对照:parsePolicies 删 skills 候选键必红",
         variant(diag=diag.replace('stringList(it, "skills", "policies", "installed", "names")',
                                   'stringList(it, "policies", "installed", "names")'))),
        ("负对照:删 robot.skills 解析必红",
         variant(diag=diag.replace("fun parseSkills", "fun noParseSkills"))),
        ("负对照:删 robot.skills UI 展示必红",
         variant(activity=act.replace("robot.skills", "robot.skillz"))),
        ("负对照:isReadOnly 剔除 robot.skills 必红",
         variant(session=session.replace("Method.ROBOT_SKILLS,", ""))),
        ("负对照:isReadOnly 剔除 robot.mode 必红",
         variant(session=session.replace("Method.ROBOT_MODE, ", ""))),
        ("负对照:refreshDiagnostics 不拉 robot.mode 必红",
         variant(repo=repo.replace("s.call(Method.ROBOT_MODE)", "s.call(Method.ROBOT_MODEL)"))),
        ("负对照:删 sitting 解析必红",
         variant(diag=diag.replace('"sitting"', '"sit_ting"'))),
        ("负对照:删 robot.mode UI 展示必红",
         variant(activity=act.replace("robot.mode", "robot.mod"))),
        ("负对照:isReadOnly 剔除 pad.status 必红",
         variant(session=session.replace("Method.PAD_STATUS, ", ""))),
        ("负对照:refreshDiagnostics 不拉 robot.volume 必红",
         variant(repo=repo.replace("s.call(Method.ROBOT_VOLUME)", "s.call(Method.ROBOT_MODEL)"))),
        ("负对照:删 pad.status UI 展示必红",
         variant(activity=act.replace("pad.status", "pad.statuz"))),
        ("负对照:isReadOnly 剔除 pad.bindings 必红",
         variant(session=session.replace("Method.PAD_BINDINGS, ", ""))),
        ("负对照:refreshDiagnostics 不拉 pad.bindings 必红",
         variant(repo=repo.replace("s.call(Method.PAD_BINDINGS)", "s.call(Method.ROBOT_MODEL)"))),
        ("负对照:删 pad.bindings UI 展示必红",
         variant(activity=act.replace("pad.bindings", "pad.bindingz"))),
        ("负对照:删 goal_pwm 解析必红",
         variant(health=health.replace("goal_pwm", "goal_pxm"))),
        ("负对照:删 netpad 回环诚实标注必红",
         variant(drive=drive.replace("不是板地址", "板地址"))),
    ]

    out: list[tuple[str, bool]] = []
    for label, evidence in cases:
        verdict, errs = evaluate(evidence, quiet=True)
        out.append((label, verdict != "OK" and len(errs) > 0))
    base_v, base_e = evaluate(src, quiet=True)
    out.append(("正对照:未改动源码零错误", base_v == "OK" and not base_e))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true", help="跑注入式负对照")
    args = ap.parse_args()
    src = load_all()
    verdict, errs = evaluate(src)
    for e in errs:
        print("  ERROR  " + e)
    rc = 1 if (errs or verdict not in ("OK",)) else 0
    if args.selftest:
        print("\n=== 注入式负对照 ===")
        checks = selftest(src)
        for label, ok in checks:
            print(("  PASS  " if ok else "  FAIL  ") + label)
            if not ok:
                rc = 1
        n = sum(1 for _, ok in checks if ok)
        print(f"SELFTEST: {n}/{len(checks)} passed")
    return rc


if __name__ == "__main__":
    sys.exit(main())
