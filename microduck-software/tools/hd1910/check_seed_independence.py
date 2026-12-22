#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 DuckEMW
# SPDX-License-Identifier: Apache-2.0
"""核对多-seed 判决是否真的用了独立、可复现的初始样本。

为什么存在
----------
Isaac Sim 入门仓 `sim_demo.py:387` 明写：lockstep 确定性下，光换 seed 不扰动
初始姿态，5 个 take 其实是同一个样本。映射到我们的 `eval_roulade.py`：
seed 循环只有 `torch.manual_seed(seed)`（line 269）+ `wrapped.reset()`（270），
而 roulade 的 `reset_roulade_state()` 用 `torch.rand(device=env.device)` 采样
yaw / pitch / is_mid / z / tuck —— device 默认 `cuda:0`。

单看代码判不了真假：`torch.manual_seed` 在多数版本会连带 seed CUDA RNG，
也可能因 CUDA 初始化时机/自定义 generator 没生效。按项目总纲「读数与算术
矛盾⇒错的一定是读数；找不到两个矛盾来源就判不了真假」——必须实测。

判定问题（只问「动没动、可不可复现」，不问「结果对不对」）：
  A. 同 seed 重复播种 + reset，初态指纹是否一致？  → 可复现性
  B. 不同 seed 的初态指纹是否不同？              → 独立性
  C. 同一 seed 连续两次 reset（不重新播种）是否不同？ → RNG 是否在推进

用法
----
    # 纯逻辑自检（不加载 env，可在任何机器跑）
    python tools/hd1910/check_seed_independence.py --selftest

    # 真实探针（加载 8-env roulade，只 reset 不跑 policy）
    .venv-mjlab/Scripts/python.exe tools/hd1910/check_seed_independence.py \
        --task Mjlab-Roulade-Flat-MicroDuck --envs 8 --seeds 3 \
        --json out/seed_independence_65d.json

注意：只做 reset，不跑 policy、不启训、不刷板。冻结条件与 eval_roulade.py
完全一致（curriculum.clear + standing-only + 关 obs corruption），否则测的
不是同一件事。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys


def fingerprint(t) -> str:
    """把 GPU/CPU tensor 初态压成短指纹；6 位小数避免末位噪声。"""
    x = t.detach().cpu().numpy().astype("float64")
    return hashlib.sha256(x.round(6).tobytes()).hexdigest()[:16]


def judge(per_seed, repeat_same, consecutive) -> dict:
    """纯逻辑判定，输入是指纹矩阵，输出可判定结论。selftest 用合成数据验证。"""
    # A: 同 seed 两次播种的指纹必须一致
    repro = all(v["fp_a"] == v["fp_b"] for v in per_seed)
    # B: 至少两个不同 seed 的初态指纹不同（真正独立）
    fps = [v["fp_a"] for v in per_seed]
    distinct = len(set(fps)) >= min(2, len(fps))
    # C: RNG 推进（同 seed 连续 reset 应不同）——这是「seed 生效」的旁证
    advancing = any(c["fp1"] != c["fp2"] for c in consecutive)
    if repro and distinct:
        verdict = "PASS"
        reason = "同 seed 可复现 且 不同 seed 初态不同 → 多-seed 判决是独立可复现样本"
    elif not repro and distinct:
        verdict = "WARN"
        reason = "不同 seed 初态不同，但同 seed 重播不一致 → 样本独立但不可复现（RNG 未完全受控）"
    elif repro and not distinct:
        verdict = "FAIL"
        reason = "同 seed 可复现，但不同 seed 初态相同 → seed 未生效，多个 seed 是同一数据（Isaac Sim lockstep 病）"
    else:
        verdict = "FAIL"
        reason = "同 seed 不可复现 且 不同 seed 初态相同 → RNG 完全失控，判决不可信"
    return {
        "verdict": verdict,
        "reason": reason,
        "checks": {"A_reproducible": repro, "B_seed_independent": distinct,
                   "C_rng_advancing": advancing},
    }


def selftest() -> int:
    cases = []
    # 正常：seed 独立且可复现
    cases.append(("healthy", {"verdict": "PASS"},
                  [{"fp_a": "a1", "fp_b": "a1"}, {"fp_a": "b2", "fp_b": "b2"}],
                  [{"fp1": "a1", "fp2": "x1"}]))
    # lockstep 病：不同 seed 初态相同
    cases.append(("lockstep", {"verdict": "FAIL"},
                  [{"fp_a": "same", "fp_b": "same"}, {"fp_a": "same", "fp_b": "same"}],
                  [{"fp1": "same", "fp2": "same"}]))
    # 不可复现：同 seed 两次不同
    cases.append(("not_reproducible", {"verdict": "WARN"},
                  [{"fp_a": "a1", "fp_b": "a9"}, {"fp_a": "b2", "fp_b": "b8"}],
                  [{"fp1": "a1", "fp2": "x1"}]))
    ok = True
    print(f"{'case':20s} {'expect':8s} {'got':8s} result")
    for name, exp, ps, cc in cases:
        got = judge(ps, cc, cc)
        good = got["verdict"] == exp["verdict"]
        ok &= good
        print(f"{name:20s} {exp['verdict']:8s} {got['verdict']:8s} {'OK' if good else 'FAIL'}")
    # 负对照：把健康样本改成 lockstep（seed 初态全同）必须翻红
    neg = judge([{"fp_a": "z", "fp_b": "z"}, {"fp_a": "z", "fp_b": "z"}], [], [])
    neg_ok = neg["verdict"] == "FAIL"
    ok &= neg_ok
    print(f"{'negative_control':20s} {'FAIL':8s} {neg['verdict']:8s} {'OK' if neg_ok else 'FAIL'}")
    print("ALL_PASS=", ok)
    return 0 if ok else 1


def probe(args) -> dict:
    import torch
    import mjlab.tasks  # noqa: F401
    from mjlab.tasks.registry import load_env_cfg
    from mjlab.rl import RslRlVecEnvWrapper
    from mjlab.envs import ManagerBasedRlEnv

    env_cfg = load_env_cfg(args.task, play=True)
    agent_cfg = None
    try:
        from mjlab.tasks.registry import load_rl_cfg
        agent_cfg = load_rl_cfg(args.task)
    except Exception:
        pass
    env_cfg.scene.num_envs = args.envs
    if hasattr(env_cfg, "curriculum"):
        env_cfg.curriculum.clear()
    _spawn = getattr(env_cfg.events, "get", lambda *_a, **_kw: None)("set_roulade_state")
    if _spawn is not None:
        _spawn.params.update(standing_prob=1.0, midroll_prob=0.0)
    if hasattr(env_cfg.observations, "get"):
        _obs = env_cfg.observations.get("actor")
        if _obs is not None:
            _obs.enable_corruption = False

    env = ManagerBasedRlEnv(cfg=env_cfg, device=args.device)
    clip = float(getattr(agent_cfg, "clip_actions", 0.0) or 0.0) if agent_cfg else 0.0
    wrapped = RslRlVecEnvWrapper(env, clip_actions=clip)
    robot = env.scene["robot"]

    def init_state():
        # 用组合指纹覆盖 reset 的全部随机源。注意：standing_prob=1 时 joint_pos
        # 固定回 HOME，随机化的是 yaw/pitch/z（reset_roulade_state 采样）——
        # 只看 joints 会误判「seed 未生效」，这正是首版探针读错的地方。
        # 字段名照抄 eval_roulade.py:292-293（root_link_pos_w / projected_gravity_b）
        g = robot.data.projected_gravity_b[:, :3]
        j = robot.data.joint_pos
        p = robot.data.root_link_pos_w[:, 2:3]
        parts = {"grav": fingerprint(g), "joints": fingerprint(j), "z": fingerprint(p)}
        parts["combo"] = hashlib.sha256(
            "".join(parts[k] for k in ("joints", "grav", "z")).encode()
        ).hexdigest()[:16]
        return parts

    per_seed, consecutive = [], []
    for seed in range(args.seeds):
        torch.manual_seed(seed)
        wrapped.reset()
        a = init_state()
        torch.manual_seed(seed)          # 同 seed 重播
        wrapped.reset()
        b = init_state()
        per_seed.append({"seed": seed, "fp_a": a["combo"], "fp_b": b["combo"],
                         "detail_a": a, "detail_b": b})
        if seed == 0:
            wrapped.reset()              # 不重新播种，连续 reset
            consecutive.append({"fp1": a["combo"], "fp2": init_state()["combo"]})

    wrapped.close()
    res = judge(per_seed, None, consecutive)
    res.update({"task": args.task, "device": args.device, "envs": args.envs,
                "seeds": args.seeds, "per_seed": per_seed, "consecutive": consecutive,
                "note": "fingerprints are of reset joint_pos; only reset, no policy rollout"})
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--task", default="Mjlab-Roulade-Flat-MicroDuck")
    ap.add_argument("--envs", type=int, default=8)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--device", default="cuda:0")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    rep = probe(args)
    print(json.dumps({k: rep[k] for k in ("verdict", "reason", "checks", "task", "device", "envs", "seeds")},
                     indent=2, ensure_ascii=False))
    if args.json:
        import pathlib
        p = pathlib.Path(args.json)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0 if rep["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
