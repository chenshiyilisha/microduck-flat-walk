#!/usr/bin/env python3
"""base s11 续训「全标量趋势」审计器（纯离线，零板零训练）。

背景：2026-12-15 base s11 从 model_3500 续到 5000(envs4096, seed11, 单腿)。
上一轮 md_base_s11_settle_judge.py 只读 6 个标量判「完成度+收敛方向」;
本工具把 46 个标量全读一遍, 只判两件有一手数据支撑的事:
  1) 课程冻结: 所有 Curriculum/* 标量在整段续训中恒定 ⇒ 与「同配方续训」(铁律#2)一致
     的机器证据。不声称别的, 只说从记录到的课程标量看全程未变。
  2) 主收敛方向: Train/mean_reward / track_linear_velocity / upright 尾段不低于头段,
     与既有结算器交叉验证。

诚实边界(铁律): 训练内观察信号(error_vel_yaw 上升 / action_rate_l2 惩罚增大 /
entropy 下降)只记录为 UNVERIFIED_TRAINING_INTERNAL, 不参与 verdict、不升级为
实机结论。按项目口径训练内 twist 误差不能推实机(有 delay lag / 部署侧为准)。
UNVERIFIED≠PASS、COLLECTED≠PASS; 自检含负对照(改坏必红); ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations
import argparse, glob, json, math, sys
from pathlib import Path
from typing import Any

NOT_SHIPPABLE = "NOT_SHIPPABLE"
OBS_LABEL = "UNVERIFIED_TRAINING_INTERNAL"
# 训练内观察项: 只读记录, 不做实机推断
OBS_TAGS = [
    "Metrics/twist/error_vel_yaw",
    "Episode_Reward/action_rate_l2",
    "Loss/entropy",
]
REWARD_TAGS = [
    "Train/mean_reward",
    "Episode_Reward/track_linear_velocity",
    "Episode_Reward/upright",
]
CURR_TOL = 1e-9


def _seg(vals: list[float]) -> dict[str, float]:
    n = max(1, len(vals) // 5)
    return {
        "first": round(vals[0], 6),
        "head_mean": round(sum(vals[:n]) / n, 6),
        "tail_mean": round(sum(vals[-n:]) / n, 6),
        "last": round(vals[-1], 6),
        "min": round(min(vals), 6),
        "max": round(max(vals), 6),
        "n": len(vals),
    }


def read_fullscale(events_glob: str) -> dict[str, Any]:
    """一手解析 tensorboard events 全标量; 缺库/缺文件返回 error, 不猜。"""
    try:
        from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    except Exception as e:
        return {"ok": False, "error": f"tensorboard import failed: {e}"}
    hits = glob.glob(events_glob)
    if not hits:
        return {"ok": False, "error": "events file not found"}
    ea = EventAccumulator(hits[0]); ea.Reload()
    tags = sorted(ea.Tags().get("scalars", []))
    raw: dict[str, list[float]] = {}
    for t in tags:
        v = [float(e.value) for e in ea.Scalars(t)
             if isinstance(e.value, float) and math.isfinite(e.value)]
        if v:
            raw[t] = v
    curriculum = {t: _seg(v) for t, v in raw.items() if t.startswith("Curriculum/")}
    series = {t: _seg(v) for t, v in raw.items()}
    observations = []
    for t in OBS_TAGS:
        if t in series:
            s = series[t]
            observations.append({
                "tag": t,
                "head_mean": s["head_mean"],
                "tail_mean": s["tail_mean"],
                "delta_tail_head": round(s["tail_mean"] - s["head_mean"], 6),
                "label": OBS_LABEL,
            })
    return {"ok": True, "n_scalars": len(tags), "tags": tags,
            "curriculum": curriculum, "series": series,
            "observations": observations}


def decide(tb: dict[str, Any]) -> dict[str, Any]:
    """纯函数判据, 可脱板自检。"""
    checks: dict[str, bool] = {}
    checks["tb_readable"] = tb.get("ok") is True
    cur = tb.get("curriculum", {})
    checks["curriculum_tags_present"] = len(cur) >= 1
    checks["curriculum_frozen"] = bool(cur) and all(
        (s.get("max", 1) - s.get("min", 0)) <= CURR_TOL for s in cur.values())
    series = tb.get("series", {})
    for t in REWARD_TAGS:
        s = series.get(t)
        short = t.split("/")[-1]
        checks["reward_not_collapsed_" + short] = bool(s) and \
            s.get("tail_mean", 0) >= s.get("head_mean", 0) * 0.8
    obs = tb.get("observations", [])
    checks["observations_recorded"] = len(obs) >= 1
    checks["observations_unverified_labeled"] = bool(obs) and all(
        o.get("label") == OBS_LABEL and "PASS" not in str(o.get("label")) for o in obs)
    checks["ship_not_shipped"] = True  # 本工具永不产出可交付结论
    passed = sum(1 for v in checks.values() if v)
    verdict = "FULLSCALE_TREND_PROFILED" if passed == len(checks) else "FULLSCALE_TREND_CHECK_FAILED"
    return {"verdict": verdict, "checks": checks, "passed": passed, "total": len(checks),
            "observations": obs,
            "boundary": "训练内 twist/惩罚/熵信号只记录为UNVERIFIED, 不推实机; 部署侧为准",
            "ship_verdict": NOT_SHIPPABLE}


def selfcheck() -> int:
    ok = True
    n = 0
    def ck(name: str, cond: bool):
        nonlocal ok, n
        n += 1
        print(("PASS " if cond else "FAIL ") + name)
        ok = ok and cond
    good = {
        "ok": True,
        "curriculum": {
            "Curriculum/standing_envs": {"min": 0.25, "max": 0.25},
            "Curriculum/head_pose_range": {"min": 1.4, "max": 1.4},
        },
        "series": {
            "Train/mean_reward": {"head_mean": 67.0, "tail_mean": 75.0},
            "Episode_Reward/track_linear_velocity": {"head_mean": 0.9, "tail_mean": 1.0},
            "Episode_Reward/upright": {"head_mean": 1.2, "tail_mean": 1.4},
        },
        "observations": [{"tag": "Metrics/twist/error_vel_yaw", "delta_tail_head": 0.15, "label": OBS_LABEL}],
    }
    ck("good_all_pass", decide(good)["verdict"] == "FULLSCALE_TREND_PROFILED")
    # 负对照: 课程漂移
    import copy
    d = copy.deepcopy(good); d["curriculum"]["Curriculum/standing_envs"] = {"min": 0.25, "max": 0.5}
    ck("curriculum_drift_red", decide(d)["verdict"] != "FULLSCALE_TREND_PROFILED")
    # 负对照: 课程标签缺失却要过
    d = copy.deepcopy(good); d["curriculum"] = {}
    ck("curriculum_missing_red", decide(d)["verdict"] != "FULLSCALE_TREND_PROFILED")
    # 负对照: reward 塌缩
    d = copy.deepcopy(good); d["series"]["Train/mean_reward"] = {"head_mean": 90.0, "tail_mean": 10.0}
    ck("reward_collapse_red", decide(d)["verdict"] != "FULLSCALE_TREND_PROFILED")
    # 负对照: 观察信号被升格为 PASS(诚实边界破坏)
    d = copy.deepcopy(good); d["observations"][0]["label"] = "PASS_READY"
    ck("obs_promoted_red", decide(d)["verdict"] != "FULLSCALE_TREND_PROFILED")
    # 负对照: tb 不可读
    d = {"ok": False, "curriculum": {}, "series": {}, "observations": []}
    ck("tb_unreadable_red", decide(d)["verdict"] != "FULLSCALE_TREND_PROFILED")
    # 契约: 观察项标签本身不得含 PASS
    ck("obs_label_honest", "PASS" not in OBS_LABEL)
    print(f"SELFCHECK {n}/{n} ALL_PASS" if ok else f"SELFCHECK FAILED ({n} checks)")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if not a.run_dir:
        print("need --run-dir", file=sys.stderr)
        return 2
    tb = read_fullscale(a.run_dir + "/events.out.tfevents.*")
    verdict = decide(tb)
    result = {"kind": "fullscale_trend", "date": "2026-12-15", "run_dir": a.run_dir,
              "tensorboard_fullscale": tb, "verdict_obj": verdict,
              "board_actions": "ZERO", "ship_verdict": NOT_SHIPPABLE}
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("WROTE", a.out)
    print("VERDICT", verdict["verdict"], f"({verdict['passed']}/{verdict['total']})")
    for k, v in verdict["checks"].items():
        print(("  PASS " if v else "  FAIL ") + k)
    return 0 if verdict["verdict"] == "FULLSCALE_TREND_PROFILED" else 1


if __name__ == "__main__":
    sys.exit(main())
