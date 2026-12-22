#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 DuckEMW
# SPDX-License-Identifier: Apache-2.0
"""统一 walk verdict：读 rehearsal JSON 的 runs，按**预先声明**的 pass rule 逐 run 判定。

借鉴来源
--------
Isaac Sim 入门仓 `course-files/sil/walk_verdict.py`（commit 8123760c）的三条判据要素：
  1. pass rule **先于结果声明**——"If we choose the rule after seeing the numbers,
     we can make any result look good"；
  2. **摔倒即截断、速度记 n/a**——fell 的 run 速度不进判据、不进均值；
  3. **双轴**——不摔 + 速度达标，缺一不可。
阈值口径按本平台定（0.97，项目记忆 §2 判决双轴），**不是** Isaac Sim 的 0.8。

为什么需要它（现有工具的缺口）
--------------------------------
`judge_summary.py::cell()` 无条件 `vx.append(v)`——摔倒 run 的速度也进了均值，
与项目记忆 §11「摔倒即截断且 vx 记 n/a」铁律冲突（截断后存活偏差 0.5389>0.4632
的教训）。`gate_sym_pilot.py` 是 A/B 专用、`eval_roulade.py` 是 rollout 层。
本工具补 verdict 汇总层：从已有 JSON 重判，不重跑、不碰训练、不刷板。

PASS RULE（预注册，不随结果改）
--------------------------------
  AXIS-1  no_fall   : stability.fell == False
  AXIS-2  speed_ok  : speed.vx_mean_steady >= 0.97 * command.vx
  摔倒 run：speed 记 n/a（不进 AXIS-2、不进均值），verdict = FAIL(fell)
  n/a run（not_applicable 含 speed/heading，如 cmd=0 的 stand 语义）：单独标注，不硬判
  最终 PASS = AXIS-1 and AXIS-2（两轴都 applicable）

用法
----
    python tools/hd1910/walk_verdict.py out/kpsweep/p12_y0.json \
        out/kpsweep/p5_y0.json --json out/walk_verdict.json
    python tools/hd1910/walk_verdict.py --selftest
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics as st
import sys

# ── PASS RULE：写在最前面，判定前固定，绝不看结果后改 ──────────────────
SPEED_FRACTION = 0.97     # 项目记忆 §2 判决双轴的 vx 下限（非 Isaac Sim 的 0.8）
MIN_SPEED_APPLICABLE = 0.15   # cmd<=0.12 有双稳态死区（项目记忆 §4），速度轴不适用
ROLLOUT_FELL_SPEED_NA = True  # 摔倒即截断、速度记 n/a（项目记忆 §11）
# ────────────────────────────────────────────────────────────────────────

RULES = {
    "speed_fraction": SPEED_FRACTION,
    "min_speed_applicable": MIN_SPEED_APPLICABLE,
    "fell_speed_is_na": ROLLOUT_FELL_SPEED_NA,
    "source": "project MEMORY.md §2 (0.97 dual-axis) / §4 (deadzone) / §11 (fell=>vx n/a)",
}


def judge_run(r: dict) -> dict:
    """单 run 判定。输入 rehearsal 的一条 runs[]，输出 verdict/detail。"""
    cmd = float((r.get("command") or {}).get("vx", 0.0))
    stab = r.get("stability") or {}
    spd = r.get("speed") or {}
    fell = bool(stab.get("fell", False))
    na = list(r.get("not_applicable") or [])
    raw_vx = spd.get("vx_mean_steady")

    # 摔倒即截断：速度记 n/a，不进判据也不进均值
    if fell and ROLLOUT_FELL_SPEED_NA:
        speed = None
        why = "fell"
    else:
        speed = raw_vx
        why = ""

    speed_applicable = (not fell) and cmd > MIN_SPEED_APPLICABLE and "speed" not in na
    if speed_applicable:
        speed_ok = (speed is not None) and (speed >= SPEED_FRACTION * cmd)
        if not speed_ok and not why:
            why = "too_slow"
    else:
        speed_ok = None   # n/a，不硬判

    passed = (not fell) and (speed_ok is True)
    verdict = "PASS" if passed else (f"FAIL({why})" if why else "NOT_APPLICABLE")
    return {
        "condition": r.get("condition"),
        "command_vx": cmd,
        "fell": fell,
        "speed": round(speed, 4) if speed is not None else None,
        "speed_fraction_of_cmd": round(speed / cmd, 4) if (speed is not None and cmd > 0) else None,
        "axis_no_fall": not fell,
        "axis_speed_ok": speed_ok,
        "verdict": verdict,
        "reason": why,
        "speed_applicable": speed_applicable,
        "not_applicable": na,
    }


def load_runs(path: str) -> list:
    d = json.load(open(path, encoding="utf-8"))
    return d.get("runs") or ([d] if "runs" not in d else [])


def summarize(path: str, runs: list) -> dict:
    judged = [judge_run(r) for r in runs]
    speeds = [j["speed"] for j in judged if j["speed"] is not None]
    n_pass = sum(1 for j in judged if j["verdict"] == "PASS")
    n_fell = sum(1 for j in judged if j["fell"])
    n_na = sum(1 for j in judged if j["verdict"] == "NOT_APPLICABLE")
    return {
        "file": path,
        "rules": RULES,
        "n_runs": len(judged),
        "n_pass": n_pass,
        "n_fell": n_fell,
        "n_not_applicable": n_na,
        "pass_rate": round(n_pass / len(judged), 4) if judged else None,
        "mean_speed_excluding_fell": round(st.mean(speeds), 4) if speeds else None,
        "runs": judged,
    }


def selftest() -> int:
    """纯逻辑自检，含负对照：摔倒必须记 n/a 且 FAIL；慢速必须 FAIL；达标必须 PASS。"""
    cases = [
        ("healthy", {"command": {"vx": 0.4}, "stability": {"fell": False},
                     "speed": {"vx_mean_steady": 0.40}}, "PASS"),
        ("too_slow", {"command": {"vx": 0.4}, "stability": {"fell": False},
                      "speed": {"vx_mean_steady": 0.20}}, "FAIL(too_slow)"),
        ("fell_speed_na", {"command": {"vx": 0.4}, "stability": {"fell": True},
                           "speed": {"vx_mean_steady": 0.30}}, "FAIL(fell)"),
        ("deadzone_na", {"command": {"vx": 0.12}, "stability": {"fell": False},
                         "speed": {"vx_mean_steady": 0.08}}, "NOT_APPLICABLE"),
    ]
    ok = True
    print(f"{'case':18s} {'expect':16s} {'got':16s} result")
    for name, r, exp in cases:
        got = judge_run(r)
        good = got["verdict"] == exp
        ok &= good
        print(f"{name:18s} {exp:16s} {got['verdict']:16s} {'OK' if good else 'FAIL'}")
    # 负对照：摔倒 run 的速度必须被剔除，不能进均值
    fr = judge_run(cases[2][1])
    neg_ok = fr["speed"] is None
    ok &= neg_ok
    print(f"{'fell_speed_excluded':18s} {'None':16s} {str(fr['speed']):16s} {'OK' if neg_ok else 'FAIL'}")
    print("ALL_PASS=", ok)
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json_files", nargs="*")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.json_files:
        ap.error("give at least one rehearsal JSON (or --selftest)")

    reports = [summarize(p, load_runs(p)) for p in a.json_files]
    for rep in reports:
        print(f"\n{rep['file']}: {rep['n_pass']}/{rep['n_runs']} PASS  "
              f"fell={rep['n_fell']} n/a={rep['n_not_applicable']}  "
              f"mean_speed(excl fell)={rep['mean_speed_excluding_fell']}")
        print(f"  {'condition':20s} {'cmd':>5} {'fell':>5} {'speed':>7} {'ratio':>6} verdict")
        for j in rep["runs"]:
            print(f"  {str(j['condition']):20s} {j['command_vx']:5.2f} "
                  f"{str(j['fell']):>5} {str(j['speed']):>7} "
                  f"{str(j['speed_fraction_of_cmd']):>6} {j['verdict']}")
    if a.json:
        p = pathlib.Path(a.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(reports, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
