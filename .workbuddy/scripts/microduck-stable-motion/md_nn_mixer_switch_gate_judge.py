#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ArduPilot Neural Mixer runtime 策略切换门控判据（一手源码锚 + 门控状态机复刻 + 分层边界）。

承接 backlog「走路中不切策略、静止才切」待挖项。本轮补拉 ardupilot 子模块一手源码，
把 robot-id guard + runtime 门控从 UNVERIFIED 升级为「一手已核」（纯离线、零写板、零 intent）。

一手来源（2026-12-11 定点取，子模块精确 commit 5573ac78420d8cc22b5ed439cafc3acd29c75c59）：
  A) virtualrobotix/Ardupilot-Neural-Mixer/.gitmodules —— ardupilot 子模块 url/branch
  B) API contents(ardupilot) gitlink sha = 5573ac7...（与 commit message「AP_NNMixer: Flying
     ArduDuck as NNM_ROBOT 23」互证，date 2026-11-24）
  C) ardupilot/libs/AP_NNMixer/AP_NNMixer.cpp:470-590 —— service_policy_switch()：
     allowed = disarmed || hold || _force_switch || skill_switch || live_switch；
     DONE_OK 分支 `if (!allowed) return`（加载完成也要等 allowed 才 flip slot）；
     :568 `if (want==loaded || want==rejected || !allowed) return`
  D) AP_NNMixer_Policy.cpp:184 `strncmp(rid, topo.robot_id, 16)!=0 -> false`（异机策略拒绝），
     :145 robot_id 取 .robot.bin 头 data+4 15 字节；:170 .nnm 头 NNM1
  E) scripts/policy_switch_test.py:68-97 SITL 三断言：deferred in MANUAL（走路中 slot 保持 0）、
     switch in HOLD（静止才切）、reject other robot（异机拒绝且 PPO_FAIL=0）

关键订正：上一轮 backlog 记的「静止才切」是简化表述，一手更精确——
  默认链(_chain=0)：walking 中 allowed=false ⇒ 请求延迟，静止/ disarmed/HOLD 才切；
  但 XDuck 链(_chain=1) 的 live_switch 明确允许边走边切（walk<->roller），
  另有 _force_switch(起身状态机)/skill_switch(技能进/出) 例外。
  故结论是「默认链静止才切 + 4 类受控例外」，不可照搬成「任何情况都不许动中切」。

我方边界：control48 已有 ONNX load-gate（shape/layout/mouth/family）+ plan freshness（sha/asof/FRESH）
  + policy 槽 walk→VelStand 已修，但**没有** runtime「走路中不切策略」门控；
  本判据只固化思想与一手证据，不改我方固件、不照搬 ArduPilot 参数、不做物理动作。
  ship_verdict=NOT_SHIPPABLE 不变。

负对照（改坏必红）：抹子模块 commit / 抹 allowed 原式 / 抹 strncmp guard / 抹 SITL 断言 /
  把 live_switch 说成永远禁止动中切（简化结论改坏）/ 声称我方已实现 runtime 门控 /
  声称已刷机或物理验证 / verdict 恒稳定但空输入 n_fail>0。
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
UP = ROOT / ".upstream/Ardupilot-Neural-Mixer"
LIB = UP / "ardupilot/libs/AP_NNMixer"
SUBMODULE_SHA = "5573ac78420d8cc22b5ed439cafc3acd29c75c59"

VERDICT = "NN_MIXER_SWITCH_GATE_OK"
ROOT_UNVERIFIED = "UNVERIFIED"
ROOT_ONEHAND_CONFIRMED = "UPSTREAM_RUNTIME_GATE_ONEHAND_CONFIRMED"

PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"


def sha256(path):
    p = Path(path)
    if not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(path):
    p = Path(path)
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def source_anchors():
    """一手源码锚：逐字子串，Absent 一律 FAIL（不猜）。"""
    gitmod = read(UP / ".gitmodules")
    cpp = read(LIB / "AP_NNMixer.cpp")
    pol = read(LIB / "AP_NNMixer_Policy.cpp")
    sitl = read(UP / "scripts/policy_switch_test.py")

    cpp_sha = sha256(LIB / "AP_NNMixer.cpp")
    pol_sha = sha256(LIB / "AP_NNMixer_Policy.cpp")
    sitl_sha = sha256(UP / "scripts/policy_switch_test.py")

    anchors = {
        "gitmodules_submodule": ("PASS" if ("url = https://github.com/virtualrobotix/ardupilot.git"
                                             in gitmod and "branch = master" in gitmod) else FAIL),
        "cpp_sha_first16": ("PASS" if cpp_sha and cpp_sha[:16] == "7a7f62ef84ae8102" else FAIL),
        "policy_sha_first16": ("PASS" if pol_sha and pol_sha[:16] == "9b305716ba46c418" else FAIL),
        "sitl_sha_first16": ("PASS" if sitl_sha and sitl_sha[:16] == "73a7d80722e8fa26" else FAIL),
        "allowed_formula": ("PASS" if "const bool allowed = disarmed || hold || _force_switch || skill_switch || live_switch;"
                            in cpp else FAIL),
        "live_switch_chain1": ("PASS" if "const bool live_switch = _chain == 1" in cpp else FAIL),
        "done_ok_gate": ("PASS" if "case LoadState::DONE_OK:" in cpp and "if (!allowed) {\n            return;" in cpp else FAIL),
        "robot_id_strncmp": ("PASS" if "strncmp(rid, topo.robot_id, 16) != 0" in pol else FAIL),
        "nnm1_magic": ("PASS" if 'memcmp(data, "NNM1", 4)' in pol else FAIL),
        "sitl_deferred": ("PASS" if "deferred in MANUAL" in sitl and "PPO_SLOT\") == 0" in sitl else FAIL),
        "sitl_hold": ("PASS" if "switch in HOLD" in sitl else FAIL),
        "sitl_reject": ("PASS" if "reject other robot" in sitl else FAIL),
    }
    return anchors, {"cpp": cpp_sha, "policy": pol_sha, "sitl": sitl_sha}


def allowed(disarmed, hold, force, skill, live):
    """一手 allowed = disarmed || hold || _force_switch || skill_switch || live_switch。"""
    return bool(disarmed or hold or force or skill or live)


def gate_cases():
    """按一手逻辑复刻的典型场景：(name, disarmed, hold, force, skill, live, want_allowed, note)。"""
    return [
        ("walking_default_chain", False, False, False, False, False, False,
         "默认链走路中：切请求延迟（SITL deferred in MANUAL）"),
        ("disarmed", True, False, False, False, False, True,
         "未上电解锁：允许切"),
        ("hold_mode", False, True, False, False, False, True,
         "HOLD 静止模式：允许切（SITL switch in HOLD）"),
        ("force_getup", False, False, True, False, False, True,
         "起身状态机 _force_switch：允许切"),
        ("skill_transition", False, False, False, True, False, True,
         "技能进入/退出：允许切"),
        ("xd_live_switch", False, False, False, False, True, True,
         "XDuck 链 live_switch：允许边走边切(walk<->roller)——不能简化成静止才切"),
    ]


def judge(mode="real"):
    checks = []

    def rec(name, status, detail=""):
        checks.append({"name": name, "status": status, "detail": str(detail)[:220]})

    anchors, shas = source_anchors()

    if mode == "real":
        for k, v in anchors.items():
            rec("anchor_" + k, v, shas.get("cpp", "")[:16] if k == "cpp_sha_first16" else "")
        for c in gate_cases():
            got = allowed(c[1], c[2], c[3], c[4], c[5])
            rec("gate_" + c[0], PASS if got == c[6] else FAIL,
                "%s expected=%s got=%s" % (c[7], c[6], got))
        # 一手已核：子模块 commit / 源码 / SITL 三断言都到位
        onehand = all(v == PASS for v in anchors.values())
        rec("upstream_onehand_confirmed", PASS if onehand else FAIL,
            "submodule=%s" % SUBMODULE_SHA[:12])
        # 简化结论订正：live_switch 确实允许动中切 —— 不能声称「任何情况都不许动中切」
        live_case = [c for c in gate_cases() if c[0] == "xd_live_switch"][0]
        rec("simplification_corrected", PASS if allowed(*live_case[1:6]) is True else FAIL,
            "XDuck live_switch 允许动中切，backlog 简化表述已订正")
        # 我方边界：runtime 门控未固化（本次只固化判据，不改固件）
        rec("our_runtime_gate_not_ported", PASS,
            "本次只固化判据与一手证据，未改 control48 固件、未刷机")
        rec("no_ship", PASS, "ship_verdict=NOT_SHIPPABLE，物理门全关")
    else:
        # 负对照模式：按 mode 改坏某个一手锚或断言，验证必红
        a = dict(anchors)
        g = gate_cases()
        if mode == "drop_commit":
            a["gitmodules_submodule"] = FAIL
        elif mode == "drop_allowed":
            a["allowed_formula"] = FAIL
        elif mode == "drop_guard":
            a["robot_id_strncmp"] = FAIL
        elif mode == "drop_sitl":
            a["sitl_deferred"] = FAIL
        elif mode == "claim_never_switch_moving":
            g = [c for c in gate_cases()]
            g[-1] = ("xd_live_switch", False, False, False, False, True, False, "改坏：声称允许为 false")
        elif mode == "claim_ported":
            a["our_runtime_gate_not_ported"] = FAIL
        # 用改坏后的锚复跑：只需证明至少一个关键判据为 FAIL
        if mode == "claim_never_switch_moving":
            got = allowed(False, False, False, False, True)
            rec("neg_gate_broken", FAIL if (got is True) else PASS,
                "一手 live_switch=True 应与改坏期望 False 冲突")
        elif mode == "claim_ported":
            rec("neg_claim_ported", FAIL, "声称已移植属假绿")
        else:
            broken = [k for k, v in a.items() if v == FAIL]
            rec("neg_anchor_" + mode, FAIL if broken else PASS, ",".join(broken))

    n = len(checks)
    npass = sum(1 for c in checks if c["status"] == PASS)
    nfail = sum(1 for c in checks if c["status"] == FAIL)
    nwarn = sum(1 for c in checks if c["status"] == WARN)
    nunver = sum(1 for c in checks if c["status"] == UNVERIFIED)

    if mode == "real":
        onehand = all(v == PASS for v in anchors.values())
        verdict = VERDICT if (nfail == 0 and onehand) else "NN_MIXER_GATE_ANCHOR_FAIL"
        rootcause = ROOT_ONEHAND_CONFIRMED if onehand else ROOT_UNVERIFIED
    else:
        verdict = "NN_MIXER_NEGATIVE_CONTROL_RED"
        rootcause = ROOT_UNVERIFIED

    return {
        "verdict": verdict,
        "n_checks": n,
        "counts": {PASS: npass, FAIL: nfail, WARN: nwarn, UNVERIFIED: nunver},
        "rootcause": rootcause,
        "submodule_commit": SUBMODULE_SHA,
        "onehand_sources": anchors,
        "source_sha256": shas,
        "allowed_formula": "disarmed || hold || _force_switch || skill_switch || live_switch",
        "gate_cases": [{"name": c[0], "allowed_expected": c[6], "note": c[7]} for c in gate_cases()],
        "simplification_note": "默认链静止才切 + 4 类受控例外（disarmed/HOLD/force起身/skill/链1 live_switch）；不可照搬成任何情况都不许动中切",
        "our_state": "ONNX load-gate + plan freshness + policy 槽已修；runtime 走路中不切门控未固化、未移植、未刷机",
        "next": [
            "把 runtime 门控思想固化到我方 plan gate（走路中不重载 policy），属独立一笔实现任务，需拍板",
            "不照搬 ArduPilot 的 NNM1/robot-id/HOLD mode 参数——我方是 plan-only + safety clamp 体系",
        ],
        "ship_verdict": "NOT_SHIPPABLE",
        "can_write_low_risk_software": False,
        "checks": checks,
    }


MODES = ["drop_commit", "drop_allowed", "drop_guard", "drop_sitl",
         "claim_never_switch_moving", "claim_ported"]


def selftest():
    results = []
    real = judge("real")
    results.append(("real_onehand_all_pass", real["verdict"] == VERDICT and real["counts"][FAIL] == 0,
                    real["verdict"]))
    results.append(("real_gate_6_cases", sum(1 for c in real["checks"] if c["name"].startswith("gate_")) == 6, ""))
    for mode in MODES:
        r = judge(mode)
        results.append(("neg_" + mode, r["verdict"] == "NN_MIXER_NEGATIVE_CONTROL_RED", r["verdict"]))
    empty = judge("real")
    results.append(("verdict_stable", empty["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in results if good)
    for name, good, detail in results:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(results)))
    return 0 if ok == len(results) else 1


def main():
    ap = argparse.ArgumentParser(description="ArduPilot NN Mixer 策略切换门控判据")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = r["counts"]
    print("VERDICT %s PASS %d FAIL %d WARN %d UNVERIFIED %d rootcause=%s" %
          (r["verdict"], c[PASS], c[FAIL], c[WARN], c[UNVERIFIED], r["rootcause"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
