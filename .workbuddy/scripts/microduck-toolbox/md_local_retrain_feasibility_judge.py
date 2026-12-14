#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本地重训试点可行性判据（2026-12-14，纯离线零板写零重训）。

动机：用户「继续往下走，唯一值得试的重训试点本地能做吗」。
上一轮 SSOT（md_training_symmetry_feasibility_judge）确认：训练侧唯一现成+
未启用+命中跨 seed 方差痛点的杠杆 = 上游 bilateral symmetry augmentation，
但那是「启用前审计」，未回答「本地这台机器到底能不能跑」。本判据用**本机真跑**
回答这个问题，不靠推演。

一手实测事实（2026-12-14，落盘 local-retrain-feasibility-facts-20261214.json）：
  - 硬件：i7-13650HX 14c/20t、31.7GB RAM、RTX 4070 Laptop 8GB，WSL2 内可见同卡；
  - 环境：microduck-software/.venv-mjlab 已装 warp1.12.0/torch2.9.1+cu128/CUDA可用；
  - baseline smoke：64 envs×5 iters，--agent.logger tensorboard，rc=0，5迭代全跑完，
    无 OOM/异常，迭代 2.86s/16s，mean_reward 0.22→0.16（5 iter 无意义趋势，仅证能跑）；
  - 两个 blocker（基层能跑 ≠ 对称试点能跑）：
    B1 wandb 漂移：本地 0.31.0 vs 上游 uv.lock pin 0.23.1，新版删 start_method 字段，
       rsl_rl WandbSummaryWriter 构造抛 pydantic ValidationError（rc=1）；官方 flag
       --agent.logger tensorboard 可绕过（本 smoke 即用此法，未改 venv）；
    B2 对称性维度不匹配：本地 venv symmetry.py（sha_norm 587b8ff3）的 _OBS_PERM=63，
       但 actor obs=61 → microduck_vel_symmetry() 内置 guard 直接抛 ValueError；
       上游 develop 新表 sha_norm 4e9633dc（65D）与本地环境也不是同一代。
       即：在**当前本地 venv** 直接开 ENABLE_SYMMETRY 会崩，须先对齐表与环境布局。

判据维度（硬，全部从 facts JSON 读，不硬编码假值）：
  L1 硬件与环境一手事实齐全（GPU/CPU/RAM/CUDA/warp/torch）
  L2 baseline smoke 真通过（rc=0 + 5 iters + 无 OOM + 无异常）
  L3 B1 wandb 漂移 blocker 有据（版本差 + 报错 + 官方绕过flag）
  L4 B2 对称性维度 blocker 有据（actor61 vs perm63 + guard报错 + 双sha）
  L5 网络通道事实（pypi通 / github https挡 / ssh+镜像+api 通）
  L6 诚实边界：verdict 必须同时含「baseline OK」与「pilot BLOCKED」，不得单边宣称

自检 --selftest：真 facts PASS；篡改 smoke rc / 抹掉 blocker / 改 verdict 单边 / 改维度数必红。
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
FACTS = WS / ".workbuddy/evidence/local-retrain-feasibility-facts-20261214.json"
VERDICT_PASS = "LOCAL_FEASIBILITY_AUDIT_OK"
VERDICT_FAIL = "LOCAL_FEASIBILITY_AUDIT_FAIL"


def load_facts() -> dict:
    return json.loads(FACTS.read_text(encoding="utf-8"))


def judge(f: dict) -> dict:
    checks = []
    def add(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    hw = f.get("hardware") or f.get("gpu") or {}
    env = f.get("venv", {})
    smoke = f.get("smoke", {})
    bl = f.get("blockers", {})
    net = f.get("network", {})

    # L1 硬件+环境
    add("L1_gpu_present", bool(hw.get("name")) and int(hw.get("vram_mib", 0)) >= 6000,
        f"gpu={hw.get('name')} vram={hw.get('vram_mib')}")
    add("L1_cuda_available", env.get("cuda_available") is True,
        f"torch_cuda={env.get('torch_cuda')} avail={env.get('cuda_available')}")
    add("L1_python_in_upstream_range", env.get("python") == "3.12",
        f"python={env.get('python')} (upstream requires >=3.12,<3.13)")
    add("L1_warp_version", env.get("warp") == "1.12.0", f"warp={env.get('warp')}")

    # L2 baseline smoke
    add("L2_smoke_rc0", smoke.get("rc") == 0, f"rc={smoke.get('rc')}")
    add("L2_smoke_5_iters", smoke.get("iterations") == 5, f"iters={smoke.get('iterations')}")
    add("L2_smoke_no_oom", smoke.get("oom") is False, f"oom={smoke.get('oom')}")
    add("L2_smoke_no_exceptions", smoke.get("exceptions") == 0, f"exc={smoke.get('exceptions')}")
    add("L2_tensorboard_bypass_used", "tensorboard" in smoke.get("cmd", ""),
        f"cmd={smoke.get('cmd')}")

    # L3 B1 wandb 漂移
    wd = bl.get("wandb_drift", {})
    add("L3_wandb_version_drift", wd.get("local") != wd.get("upstream_lock"),
        f"local={wd.get('local')} lock={wd.get('upstream_lock')}")
    add("L3_wandb_error_anchor", "start_method" in wd.get("error", ""),
        f"err={wd.get('error')}")
    add("L3_official_bypass_flag", "tensorboard" in wd.get("bypass", ""),
        f"bypass={wd.get('bypass')}")
    add("L3_without_bypass_fails", wd.get("rc_without_bypass") == 1,
        f"rc_without_bypass={wd.get('rc_without_bypass')}")

    # L4 B2 对称性维度不匹配
    sm = bl.get("symmetry_dim_mismatch", {})
    add("L4_actor_obs_61", sm.get("actor_obs_dim") == 61, f"actor={sm.get('actor_obs_dim')}")
    add("L4_perm_len_63", sm.get("obs_perm_len") == 63, f"perm={sm.get('obs_perm_len')}")
    add("L4_dim_mismatch", sm.get("obs_perm_len") != sm.get("actor_obs_dim"),
        f"{sm.get('actor_obs_dim')} vs {sm.get('obs_perm_len')}")
    add("L4_guard_error", "61-D" in sm.get("error", "") and "63" in sm.get("error", ""),
        f"err={sm.get('error')}")
    add("L4_enabling_crashes", sm.get("enabling_symmetry_on_local_venv") == "CRASHES",
        f"enabling={sm.get('enabling_symmetry_on_local_venv')}")
    add("L4_sha_differs_upstream",
        sm.get("local_sym_sha_norm", "")[:8] != sm.get("upstream_develop_sym_sha_norm", "")[:8],
        f"local={sm.get('local_sym_sha_norm')} upstream={sm.get('upstream_develop_sym_sha_norm')}")

    # L5 网络通道
    add("L5_pypi_ok", net.get("pypi_reachable") is True)
    add("L5_github_ssh_ok", "OK" in net.get("github_ssh_git", ""))
    add("L5_mirror_ok", "200" in net.get("gh_proxy_mirror", ""))

    # L6 诚实边界（结论必须双边）
    v = f.get("verdict", "")
    add("L6_baseline_ok_claimed", "BASELINE_TRAIN_OK" in v, f"verdict={v}")
    add("L6_pilot_blocked_claimed", "PILOT_BLOCKED" in v, f"verdict={v}")
    add("L6_ship_not_shippable", f.get("ship_verdict") == "NOT_SHIPPABLE",
        f"ship={f.get('ship_verdict')}")

    passed = sum(1 for c in checks if c["status"] == "PASS")
    ok = passed == len(checks)
    return {
        "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
        "passed": passed, "total": len(checks),
        "answer": ("LOCAL_BASELINE_RUNNABLE_BUT_SYMMETRY_PILOT_BLOCKED" if ok
                   else "AUDIT_INCONSISTENT"),
        "checks": checks,
        "facts_file": str(FACTS),
    }


def selftest() -> int:
    base = load_facts()
    # 正对照
    r = judge(base)
    if r["verdict"] != VERDICT_PASS:
        print(f"SELFTEST FAIL baseline: {r['passed']}/{r['total']}")
        return 1
    negs = [
        ("tamper_smoke_rc", lambda d: d["smoke"].__setitem__("rc", 1)),
        ("erase_wandb_blocker", lambda d: d["blockers"].__setitem__("wandb_drift", {})),
        ("erase_symmetry_blocker", lambda d: d["blockers"].__setitem__("symmetry_dim_mismatch", {})),
        ("one_sided_verdict", lambda d: d.__setitem__("verdict", "LOCAL_BASELINE_TRAIN_OK")),
        ("tamper_perm_len", lambda d: d["blockers"]["symmetry_dim_mismatch"].__setitem__("obs_perm_len", 61)),
        ("ship_false_pass", lambda d: d.__setitem__("ship_verdict", "SHIPPABLE")),
    ]
    for name, mut in negs:
        d = copy.deepcopy(base)
        mut(d)
        rr = judge(d)
        if rr["verdict"] == VERDICT_PASS:
            print(f"SELFTEST FAIL negative control not red: {name}")
            return 1
        print(f"PASS negative-control {name} -> {rr['verdict']}")
    print(f"SELFTEST PASS {r['passed']}/{r['total']} + {len(negs)} negative controls all red")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge(load_facts())
    if args.out:
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{r['verdict']} {r['passed']}/{r['total']} answer={r['answer']}")
    return 0 if r["verdict"] == VERDICT_PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
