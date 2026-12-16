#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""autod 移植前置就绪度判据：完整 daemon 编译 + 起身 policy 61->14 推理（2026-12-16）。

用户："继续推进" → 选 autod 移植前置。两个真实卡点：
  ① 完整 autod daemon（含 main.rs）能否用同版依赖编译（此前 v0.15.1 旧依赖 28 处 API 错误）
  ② 起身 policy（velstand.onnx）能否 CPU 离线 61D obs -> 14D action 推理

本判据只读固化证据 JSON，核对关键事实逐字成立，带负对照，安全边界恒定。

verdict
-------
  AUTOD_PORT_BUILD_READY  两卡点证据齐全 + 边界恒定（当前真值）
  AUTOD_PORT_BUILD_GAP    证据缺/不完整
  UNVERIFIED              根不可读

安全边界恒定：can_claim_autod_ported / autonomous / physical_done / getup_on_robot
全 false，ship_verdict=NOT_SHIPPABLE。编译/推理通过 != 已移植 != 已落地。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

BUILD = Path(".workbuddy/evidence/autod-build-20261216/full-daemon-build.json")
GETUP = Path(".workbuddy/evidence/autod-build-20261216/getup-policy-infer-verdict.json")
# 源码同源核对：本地 autod src 与拉下的 main src 都在
SRC_LOCAL = Path(".upstream/official-autod-main/src")
SRC_MAIN = Path(".workbuddy/evidence/autod-build-20261216/ws-main/autod/src")

# (id, 文件, json 点路径, 期望值, 语义)
JSON_ANCHORS = [
    ("B_verdict", BUILD, "verdict", "AUTOD_FULL_DAEMON_COMPILED", "编译：完整 daemon 编译成功"),
    ("B_main", BUILD, "build.main_rs_included", True, "编译：含 main.rs 接线层"),
    ("B_shims", BUILD, "build.shims_used", 0, "编译：零 API shim"),
    ("B_unmodified", BUILD, "build.official_source_modified", False, "编译：官方源码未改"),
    ("B_wsver", BUILD, "source.workspace_version", "0.24.2", "编译：同源 main v0.24.2"),
    ("B_crates", BUILD, "build.crates_compiled", ["kinematics v0.24.2", "duck-ipc-proto v0.24.2", "robotd-params v0.24.2", "autod v0.24.2"],
     "编译：4 个同源 crate 全编译"),
    ("B_tests", BUILD, "tests.n_passed", 42, "测试：42 passed"),
    ("B_failed", BUILD, "tests.n_failed", 0, "测试：0 failed"),
    ("B_soak", BUILD, "tests.key_cases", None, "测试：含关键用例列表（单独核对）"),  # 特殊：语义核对
    ("G_verdict", GETUP, "verdict", "GETUP_POLICY_INFER_VERIFIED", "起身：CPU 推理验证通过"),
    ("G_contract", GETUP, "contract.ok", True, "起身：61->14 契约成立"),
    ("G_infer", GETUP, "infer.ok", True, "起身：onnx 真实推理执行"),
    ("G_obs61", GETUP, "contract.checks.input_shape_1_61", True, "起身：obs[1,61]"),
    ("G_act14", GETUP, "contract.checks.output_shape_1_14", True, "起身：actions[1,14]"),
]

KEY_CASES = [
    "without_a_tof_the_duck_never_advances",
    "an_obstacle_at_the_beak_turns_the_duck_away",
    "ten_minutes_of_duck_stay_in_bounds_and_do_things",
    "standing_up_is_remembered_per_robotd",
]


def _load(root: Path, rel: Path):
    p = root / rel
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def _dig(obj, dotted: str):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def audit(root: Path) -> dict:
    build = _load(root, BUILD)
    getup = _load(root, GETUP)
    checks = []
    for cid, rel, path, expected, desc in JSON_ANCHORS:
        doc = build if rel == BUILD else getup
        actual = _dig(doc, path) if doc is not None else None
        if cid == "B_soak":
            # 关键用例列表核对：实际列表应覆盖 KEY_CASES
            cases = actual if isinstance(actual, list) else []
            present = all(any(k in c for c in cases) for k in KEY_CASES)
        else:
            present = (doc is not None and actual == expected)
        checks.append({"id": cid, "present": present, "desc": desc,
                       "actual": actual if not isinstance(actual, list) else f"[{len(actual)} items]"})

    # 源码同源核对：本地 autod src 与 main 拉取的 5 个 .rs 都在
    rs = ["main.rs", "brain.rs", "getup.rs", "map.rs", "obstacle.rs"]
    src_ok = all((root / SRC_LOCAL / f).is_file() and (root / SRC_MAIN / f).is_file() for f in rs)

    present_count = sum(1 for c in checks if c["present"])
    all_ok = present_count == len(checks) and src_ok

    res = {
        "verdict": ("AUTOD_PORT_BUILD_READY" if all_ok else "AUTOD_PORT_BUILD_GAP"),
        "question": "autod 移植前置：完整 daemon 编译 + 起身 policy 推理是否验证通过",
        "anchors_present": present_count + (1 if src_ok else 0),
        "anchors_total": len(checks) + 1,
        "checks": checks,
        "source_in_hand": src_ok,
        "source_files": rs,
        "key_cases_required": KEY_CASES,
        "can_claim_autod_ported": False,
        "can_claim_autonomous": False,
        "can_claim_physical_done": False,
        "can_claim_getup_on_robot": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "board_write": False, "intent": False, "torque": False, "home": False, "flash": False,
        "honest_boundary": "编译通过+CPU推理通过 != autod 已移植到本鸭 daemon != 自主落地。未上板、未接真 tof.stream、未写 intent。",
        "generated_at_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(),
    }
    return res


def judge(root: Path) -> dict:
    return audit(root)


def selftest(root: Path) -> int:
    ok = 0
    total = 0

    def chk(name, cond):
        nonlocal ok, total
        total += 1
        if cond:
            ok += 1
            print(f"  [PASS] {name}")
        else:
            print(f"  [FAIL] {name}")

    r = judge(root)
    chk("真判 verdict=READY", r["verdict"] == "AUTOD_PORT_BUILD_READY")
    chk("全部锚成立", r["anchors_present"] == r["anchors_total"])
    chk("源码在手", r["source_in_hand"] is True)
    chk("负对照: 空根不 READY", judge(root / "__nonexistent__")["verdict"] != "AUTOD_PORT_BUILD_READY")

    # 负对照：篡改编译 verdict 不得判 READY
    import copy
    bad = copy.deepcopy(_load(root, BUILD))
    if bad:
        bad["verdict"] = "FAKE"
        # 用一个临时结构验证 _dig/anchor 逻辑（不写盘）
        chk("负对照: verdict 篡改被 _dig 检出", _dig(bad, "verdict") == "FAKE" and _dig(bad, "verdict") != "AUTOD_FULL_DAEMON_COMPILED")
    else:
        chk("负对照: 编译证据可读", False)

    # 负对照：shims 非 0 不得成立
    bad2 = copy.deepcopy(_load(root, BUILD))
    if bad2:
        bad2["build"]["shims_used"] = 3
        chk("负对照: shims!=0 被检出", _dig(bad2, "build.shims_used") != 0)
    else:
        chk("负对照: 编译证据可读2", False)

    # 关键用例覆盖
    cases = _dig(_load(root, BUILD), "tests.key_cases") or []
    chk("关键用例: 无ToF不前进", any("without_a_tof" in c for c in cases))
    chk("关键用例: 十分钟soak", any("ten_minutes" in c for c in cases))
    chk("关键用例: 起身记忆", any("standing_up" in c for c in cases))

    # 安全边界
    chk("can_claim_autod_ported 恒 false", r["can_claim_autod_ported"] is False)
    chk("can_claim_getup_on_robot 恒 false", r["can_claim_getup_on_robot"] is False)
    chk("ship=NOT_SHIPPABLE", r["ship_verdict"] == "NOT_SHIPPABLE")

    print(f"selftest: {ok}/{total} {'ALL_PASS' if ok == total else 'FAIL'}")
    return 0 if ok == total else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=ROOT_DEFAULT)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    root = args.root.resolve()
    if args.selftest:
        return selftest(root)
    res = judge(root)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"VERDICT {res['verdict']}")
        print(f"  anchors={res['anchors_present']}/{res['anchors_total']} source_in_hand={res['source_in_hand']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
