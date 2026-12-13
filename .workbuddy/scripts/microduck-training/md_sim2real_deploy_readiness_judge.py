#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sim2real 训练->部署就绪度判据（MicroDuck / RK3566）。

背景（2026-12-13 多源一手调研，来源与查证日期见 SOURCES 常量）：
  训练端 mjlab + MuJoCo Warp + PPO @ 4096 envs + 强域随机化，导出 ONNX；
  部署端 RK3566 只做推理（1-3ms MLP），不做在线训练/VLA。
  一手记载的真实事故模式：板上 ONNX Runtime 1.20.1 < 策略要求 1.23.x
  -> 控制线程不进入循环 -> 鸭子站不起来。因此"运行时/策略/固件三元组对齐"
  是部署前的硬门槛，而不是可选优化。

本工具把这套约束做成纯函数判据：
  - --selftest：含负对照（版本不匹配/随机校准/开VLA/拆安全门 必须红）
  - --out <path>：以 2026-12-13 真机只读抓取的事实为基线生成证据并落盘
  - --facts <path>：可用真机探针输出覆盖基线事实（幂等、可复跑）

分级（关键诚实点）：
  BLOCKER 不满足 -> NOT_READY（会让策略无法加载/站不起来）
  WARN    不满足 -> 记录但不 block（robotctl v37 vs robotd v40 即属此类：
                   一手 health 输出显示 warning 但 healthy=healthy、50Hz，
                   不可凭 warning 就判死；该分级是本工具的设计判据，非一手定值）

所有阈值均标注一手来源；工程初值/设计判据 explicitly 标注，不冒充一手定值。
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

# 一手来源（查证日期 2026-12-13）
SOURCES = {
    "runtime_version_incident": "https://juejin.cn/post/7679068398576386084 "
        "（从英伟达GPU到RK3566实机部署手记：ONNX Runtime 1.20.1 < 策略要求1.23.x "
        "导致控制线程不进循环、鸭子站不起来；三版本绑定+健康检查+自动回滚）",
    "runtime_pitfall": "https://d-robotics.csdn.net/6af5542ae5f4ca4eff904d9c.html "
        "（RK3566足式部署踩坑：实机PID重整定、动作一阶低通、三层安全限位/急停/电流保护）",
    "calibration": "https://blog.csdn.net/weixin_34221073/article/details/93240029 "
        "（量化校准集必须用策略实际运行轨迹的观测分布，随机采样会使min-max失准）",
    "train_stack": "https://www.alphaxiv.org/vi/abs/2505.11164 "
        "（Parkour in the Wild: 多专家蒸馏+RL微调，DAgger，CNN-LSTM-MLP，50Hz板载）",
    "edge_vla_bound": "https://github.com/antojoseph/microduck/raw/refs/heads/main/docs/project/npu-bringup.md "
        "（RK3566 0.8-1 TOPS，VLA门槛远高于此；本板定位=执行层+感知前端）",
    "board_facts_20261213": "真机只读 robotctl health / find /opt/robot / policy manifest "
        "（2026-12-13 抓取，见证据 sim2real-deploy-readiness-20261213.json）",
}

# 一手/既有判据常量（非拍脑袋）
POLICY_MIN_RUNTIME = "1.23.0"   # 来源 runtime_version_incident（策略最低要求 1.23.x）
BOARD_RUNTIME = "1.28.0"        # 来源 board_facts_20261213（libonnxruntime.so.1.28.0）
SUPPORTED_SCHEMA = 2            # 来源 board_facts_20261213（manifest schema_version=2）
SUPPORTED_MODEL_API = 1         # 来源 board_facts_20261213（manifest model_api=1）
FIRMWARE_API = 40               # 来源 board_facts_20261213（robotd speaks API v40）
CLIENT_API = 37                 # 来源 board_facts_20261213（robotctl speaks v37）
NRMSE_MAX = 0.40                # 来源项目既有 md_training_leverage_judge.py（eval_tracking.py）
GAIN_MIN_DELTA = 0.15           # 同上
MIN_SEEDS = 3                   # 同上

# 当前真机基线事实（2026-12-13 只读抓取；可被 --facts 覆盖）
BASELINE_FACTS: dict[str, Any] = {
    "onnxruntime_version": BOARD_RUNTIME,
    "policy_min_runtime": POLICY_MIN_RUNTIME,
    "policy_schema_version": SUPPORTED_SCHEMA,
    "policy_model_api": SUPPORTED_MODEL_API,
    "firmware_api_version": FIRMWARE_API,
    "client_api_version": CLIENT_API,
    "calibration_source": "trajectory",     # 要求：策略轨迹分布；random=假绿
    "compute_mode": "inference_only",       # RK3566 不做 online_training / vla
    "safety": {
        "estop": True,                      # 硬件急停（工程落地前提，一手 runtime_pitfall）
        "joint_limit": True,                # 软件关节限位
        "current_limit": True,              # 电流保护
        "lowpass": True,                    # 策略输出一阶低通
    },
    "training": {
        "nrmse": 0.38,                      # 既有训练判决口径（<=NRMSE_MAX 才可用）
        "gain_delta": 0.20,                 # >=GAIN_MIN_DELTA
        "seeds": 3,                         # >=MIN_SEEDS
    },
}


def parse_ver(s: Any) -> tuple[int, int, int] | None:
    if not isinstance(s, str):
        return None
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", s.strip())
    return tuple(int(x) for x in m.groups()) if m else None


def ver_ge(a: Any, b: Any) -> bool:
    pa, pb = parse_ver(a), parse_ver(b)
    return pa is not None and pb is not None and pa >= pb


def judge(facts: dict[str, Any]) -> dict[str, Any]:
    """返回分级判据结果。blocker 任一红 => NOT_READY；仅 warn 红 => READY_WITH_WARN。"""
    blockers: list[dict[str, Any]] = []
    warns: list[dict[str, Any]] = []

    def blk(name: str, ok: bool, **detail: Any) -> None:
        blockers.append({"name": name, "ok": bool(ok), **detail})

    def warn(name: str, ok: bool, **detail: Any) -> None:
        warns.append({"name": name, "ok": bool(ok), **detail})

    rt = facts.get("onnxruntime_version")
    min_rt = facts.get("policy_min_runtime")
    blk("runtime_meets_policy_min", ver_ge(rt, min_rt),
        runtime=rt, policy_min=min_rt,
        note="一手事故模式：低版本 runtime 使控制线程不进循环（鸭子站不起来）")

    blk("policy_schema_supported", facts.get("policy_schema_version") == SUPPORTED_SCHEMA,
        got=facts.get("policy_schema_version"), want=SUPPORTED_SCHEMA)
    blk("policy_model_api_supported", facts.get("policy_model_api") == SUPPORTED_MODEL_API,
        got=facts.get("policy_model_api"), want=SUPPORTED_MODEL_API)

    blk("calibration_from_trajectory", facts.get("calibration_source") == "trajectory",
        got=facts.get("calibration_source"),
        note="量化校准集须为策略实际轨迹分布；random 采样属假绿（一手 calibration）")

    mode = facts.get("compute_mode")
    blk("compute_inference_only", mode == "inference_only", got=mode,
        note="RK3566 0.8-1 TOPS 不做在线训练/VLA（一手 edge_vla_bound）")

    safety = facts.get("safety") or {}
    for gate in ("estop", "joint_limit", "current_limit", "lowpass"):
        blk("safety_" + gate, safety.get(gate) is True, got=safety.get(gate))

    tr = facts.get("training") or {}
    nrmse, gd, seeds = tr.get("nrmse"), tr.get("gain_delta"), tr.get("seeds")
    blk("training_nrmse_ok", isinstance(nrmse, (int, float)) and nrmse <= NRMSE_MAX,
        nrmse=nrmse, bar=NRMSE_MAX)
    blk("training_gain_ok", isinstance(gd, (int, float)) and gd >= GAIN_MIN_DELTA,
        gain_delta=gd, bar=GAIN_MIN_DELTA)
    blk("training_seeds_ok", isinstance(seeds, int) and seeds >= MIN_SEEDS,
        seeds=seeds, bar=MIN_SEEDS)

    # WARN: client/firmware API 不一致。一手 health 显示 warning 但 healthy，不判死。
    fw, cl = facts.get("firmware_api_version"), facts.get("client_api_version")
    warn("client_firmware_api_match", fw == cl, client=cl, firmware=fw,
         note="不一致时 robotctl 报 warning 但 daemon 仍服务；设计判据=WARN 非 BLOCKER")

    n_blk_fail = sum(1 for c in blockers if not c["ok"])
    n_warn_fail = sum(1 for c in warns if not c["ok"])
    if n_blk_fail == 0 and n_warn_fail == 0:
        verdict = "SIM2REAL_DEPLOY_READY"
    elif n_blk_fail == 0:
        verdict = "SIM2REAL_DEPLOY_READY_WITH_WARN"
    else:
        verdict = "SIM2REAL_DEPLOY_NOT_READY"

    return {
        "verdict": verdict,
        "n_blocker": len(blockers),
        "n_blocker_fail": n_blk_fail,
        "n_warn": len(warns),
        "n_warn_fail": n_warn_fail,
        "n_checks": len(blockers) + len(warns),
        "blockers": blockers,
        "warns": warns,
        "sources": SOURCES,
        "honesty": (
            "本判据基于2026-12-13多源一手调研与真机只读抓取。runtime版本事故、"
            "校准集要求、三层安全为一手来源；client/firmware API不匹配判WARN是本工具"
            "设计判据（依据一手health输出warning但healthy），非一手定值。"
            "训练数字(nrmse/gain/seeds)以基线事实代入，非本轮真机重训结果；"
            "真实重训需同仪器≥3seed。判据不声明已刷机/已站立/听感合格；"
            "物理动作/零位重校仍现场拍板。ship_verdict=NOT_SHIPPABLE不变。"
        ),
    }


def selftest() -> int:
    results: list[tuple[str, bool, str]] = []

    # 正对照：基线应 READY_WITH_WARN（client 37 != firmware 40）
    base = judge(BASELINE_FACTS)
    results.append(("baseline_ready_with_warn",
                    base["verdict"] == "SIM2REAL_DEPLOY_READY_WITH_WARN"
                    and base["n_blocker_fail"] == 0 and base["n_warn_fail"] == 1,
                    f"verdict={base['verdict']} blk_fail={base['n_blocker_fail']} warn_fail={base['n_warn_fail']}"))

    # 负对照1：一手事故模式——runtime 低于策略要求 -> NOT_READY
    f = copy.deepcopy(BASELINE_FACTS)
    f["onnxruntime_version"] = "1.20.1"
    r = judge(f)
    rt_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "runtime_meets_policy_min")
    results.append(("neg_old_runtime_blocks", r["verdict"] == "SIM2REAL_DEPLOY_NOT_READY" and not rt_ok,
                    f"verdict={r['verdict']} runtime_check={rt_ok}"))

    # 负对照2：随机校准集 -> 必红
    f = copy.deepcopy(BASELINE_FACTS)
    f["calibration_source"] = "random"
    r = judge(f)
    cal_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "calibration_from_trajectory")
    results.append(("neg_random_calibration_blocks", not cal_ok and r["verdict"] == "SIM2REAL_DEPLOY_NOT_READY",
                    f"calibration_check={cal_ok}"))

    # 负对照3：RK3566 开 VLA/在线训练 -> 必红
    f = copy.deepcopy(BASELINE_FACTS)
    f["compute_mode"] = "vla"
    r = judge(f)
    cmp_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "compute_inference_only")
    results.append(("neg_vla_blocks", not cmp_ok and r["verdict"] == "SIM2REAL_DEPLOY_NOT_READY",
                    f"compute_check={cmp_ok}"))

    # 负对照4：拆掉急停门 -> 必红
    f = copy.deepcopy(BASELINE_FACTS)
    f["safety"]["estop"] = False
    r = judge(f)
    es_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "safety_estop")
    results.append(("neg_estop_removed_blocks", not es_ok and r["verdict"] == "SIM2REAL_DEPLOY_NOT_READY",
                    f"estop_check={es_ok}"))

    # 负对照5：拆掉低通滤波 -> 必红
    f = copy.deepcopy(BASELINE_FACTS)
    f["safety"]["lowpass"] = False
    r = judge(f)
    lp_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "safety_lowpass")
    results.append(("neg_lowpass_removed_blocks", not lp_ok, f"lowpass_check={lp_ok}"))

    # 负对照6：训练判决不达标(nrmse超/n seeds不足) -> 必红
    f = copy.deepcopy(BASELINE_FACTS)
    f["training"] = {"nrmse": 0.65, "gain_delta": 0.20, "seeds": 1}
    r = judge(f)
    n_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "training_nrmse_ok")
    s_ok = next(c["ok"] for c in r["blockers"] if c["name"] == "training_seeds_ok")
    results.append(("neg_training_gate_blocks", not n_ok and not s_ok
                    and r["verdict"] == "SIM2REAL_DEPLOY_NOT_READY",
                    f"nrmse_check={n_ok} seeds_check={s_ok}"))

    # 边界：client==firmware 时无 warn，应 READY（纯正对照，验证 WARN 分级正确）
    f = copy.deepcopy(BASELINE_FACTS)
    f["client_api_version"] = f["firmware_api_version"]
    r = judge(f)
    results.append(("api_match_removes_warn", r["verdict"] == "SIM2REAL_DEPLOY_READY"
                    and r["n_warn_fail"] == 0, f"verdict={r['verdict']}"))

    ok = sum(1 for _, p, _ in results if p)
    for name, passed, detail in results:
        print(f"  [{'PASS' if passed else 'FAIL'}] {name}: {detail}")
    print(f"SELFTEST {ok}/{len(results)} {'ALL_PASS' if ok == len(results) else 'HAS_FAIL'}")
    return 0 if ok == len(results) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", help="写证据 JSON 的路径")
    ap.add_argument("--facts", help="覆盖基线事实的 JSON（真机探针输出）")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    facts = copy.deepcopy(BASELINE_FACTS)
    if args.facts:
        override = json.loads(Path(args.facts).read_text(encoding="utf-8"))
        facts.update(override)

    result = judge(facts)
    result["facts_used"] = facts
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
    print(f"VERDICT {result['verdict']}  blockers {result['n_blocker'] - result['n_blocker_fail']}"
          f"/{result['n_blocker']}  warns {result['n_warn'] - result['n_warn_fail']}/{result['n_warn']}")
    return 0 if result["n_blocker_fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
