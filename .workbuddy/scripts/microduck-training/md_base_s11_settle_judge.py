#!/usr/bin/env python3
"""base s11 单腿续训「完成度 + 收敛趋势」诚实结算器（纯离线，零板零训练）。

背景：2026-12-15 base s11 从 model_3500 resume 到 5000（envs=4096, seed=11）。
这次是单腿续训、无 sym/seed 对照 ⇒ md_pilot_verdict_chain_judge 会 SUMMARY_EMPTY_NOT_FORMED
诚实拒绝（对称性/gainΔ/seed 方差判不了）。本工具只判能判的：
  1) 训练正常完成（rc=0 + ckpt 链 3500→4000→4500→4999 + onnx 存在）
  2) reward 收敛方向（Train/mean_reward 前段 vs 后段均值）
  3) 稳定性信号（fell_over 趋势、Policy/mean_std 非塌缩）
明确 NOT_FORMED 项：symmetry / gain_delta / seed_variance —— 无对照数据不假判。

铁律：UNVERIFIED≠PASS、COLLECTED≠PASS；自检含负对照（改坏必红）；ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations
import argparse, json, re, sys, glob
from pathlib import Path
from typing import Any

NOT_SHIPPABLE = "NOT_SHIPPABLE"
NOT_FORMED = ["symmetry_effect", "gain_delta", "seed_variance", "autonomous_stand", "walk_readiness"]

def _mean(xs): return sum(xs) / len(xs) if xs else None

def _linear_vals(evs):
    return [float(e.value) for e in evs if e.value == e.value]  # drop NaN

def read_tb(events_path: str) -> dict[str, Any]:
    """一手解析 tensorboard events；缺库/缺文件返回 error，不猜。"""
    try:
        from tensorboard.backend.event_processing.event_accumulator import EventAccumulator
    except Exception as e:
        return {"ok": False, "error": f"tensorboard import failed: {e}"}
    p = glob.glob(str(events_path).replace("events.out.tfevents.*", "events.out.tfevents.*"))
    if not p:
        return {"ok": False, "error": "events file not found"}
    ea = EventAccumulator(p[0]); ea.Reload()
    tags = ea.Tags().get("scalars", [])
    out = {"ok": True, "n_scalars": len(tags), "series": {}}
    for t in ["Train/mean_reward", "Train/mean_episode_length",
              "Episode_Termination/fell_over", "Policy/mean_std",
              "Loss/value", "Episode_Reward/track_linear_velocity"]:
        if t not in tags:
            continue
        vals = _linear_vals(ea.Scalars(t))
        if not vals:
            continue
        q = max(1, len(vals) // 5)
        out["series"][t] = {
            "n": len(vals),
            "first": round(vals[0], 6),
            "last": round(vals[-1], 6),
            "head_mean": round(_mean(vals[:q]), 6),
            "tail_mean": round(_mean(vals[-q:]), 6),
            "max": round(max(vals), 6),
            "min": round(min(vals), 6),
        }
    return out

def scan_ckpts(run_dir: str) -> dict[str, Any]:
    d = Path(run_dir)
    pts = sorted(d.glob("model_*.pt"), key=lambda p: int(re.search(r"model_(\d+)", p.name).group(1)))
    iters = [int(re.search(r"model_(\d+)", p.name).group(1)) for p in pts]
    onnx = list(d.glob("*.onnx"))
    return {"ok": bool(pts), "iters": iters, "n_ckpt": len(pts),
            "monotonic": all(b > a for a, b in zip(iters, iters[1:])),
            "last": iters[-1] if iters else None,
            "onnx": [p.name for p in onnx]}

def parse_pilot_log(log_path: str) -> dict[str, Any]:
    p = Path(log_path)
    if not p.exists():
        return {"ok": False, "error": "pilot.log not found"}
    txt = p.read_text(encoding="utf-8", errors="ignore")
    done = "SINGLE_LEG_BASE_S11_TRAIN_DONE" in txt
    # pilot.log 混有 12-14 旧试点 + 12-15 本次；必须取最后一条 rc 记录，
    # 且它要跟在本次的 SINGLE_LEG launch 之后，否则会抓到旧的 model_599。
    lines = txt.splitlines()
    launch_idx = max((i for i, l in enumerate(lines) if "SINGLE_LEG base s11" in l), default=-1)
    rc_recs = []
    for i, l in enumerate(lines):
        m = re.search(r"TRAIN base s11: rc=(\d+) ckpt=(\S+)", l)
        if m:
            rc_recs.append((i, int(m.group(1)), m.group(2)))
    # 优先取 launch 之后的记录；没有 launch 则用最后一条（旧格式兜底）
    post = [r for r in rc_recs if r[0] > launch_idx] if launch_idx >= 0 else []
    chosen = post[-1] if post else (rc_recs[-1] if rc_recs else None)
    return {"ok": done, "done_marker": done,
            "rc": chosen[1] if chosen else None,
            "final_ckpt": chosen[2] if chosen else None,
            "rc_records_total": len(rc_recs),
            "chosen_after_launch": bool(post),
            "launch_line_idx": launch_idx}

def decide(pilot: dict, ckpt: dict, tb: dict) -> dict[str, Any]:
    """纯函数判据：只判完成度+趋势，不碰对照类结论。"""
    checks = {}
    checks["train_done_marker"] = pilot.get("done_marker") is True
    checks["train_rc_zero"] = pilot.get("rc") == 0
    checks["ckpt_chain_nonempty"] = ckpt.get("n_ckpt", 0) >= 2
    checks["ckpt_monotonic"] = ckpt.get("monotonic") is True
    checks["ckpt_reaches_5000"] = (ckpt.get("last") or 0) >= 4999
    checks["onnx_exported"] = len(ckpt.get("onnx", [])) >= 1
    checks["tb_events_readable"] = tb.get("ok") is True

    s = tb.get("series", {})
    rw = s.get("Train/mean_reward", {})
    # reward 趋势：允许尾部略低于峰值（噪声），但不得塌到接近首段以下
    checks["reward_tail_not_collapsed"] = bool(rw) and (rw.get("tail_mean") or 0) > (rw.get("head_mean") or 0) * 0.8
    fell = s.get("Episode_Termination/fell_over", {})
    checks["fell_over_nonincreasing"] = bool(fell) and (fell.get("tail_mean") or 1e9) <= (fell.get("head_mean") or 0) + 1e-6
    std = s.get("Policy/mean_std", {})
    checks["policy_std_not_collapsed"] = bool(std) and (std.get("tail_mean") or 0) > 1e-4

    passed = sum(1 for v in checks.values() if v)
    verdict = "BASE_S11_COMPLETED_CONVERGING" if passed == len(checks) else "BASE_S11_INCOMPLETE_OR_CHECK_FAILED"
    return {"verdict": verdict, "checks": checks, "passed": passed, "total": len(checks),
            "not_formed": NOT_FORMED, "ship_verdict": NOT_SHIPPABLE}

def selfcheck() -> int:
    ok = True
    def ck(name, cond):
        nonlocal ok
        print(("PASS " if cond else "FAIL ") + name)
        ok = ok and cond
    good_pilot = {"done_marker": True, "rc": 0, "final_ckpt": "model_4999.pt"}
    good_ckpt = {"n_ckpt": 4, "monotonic": True, "last": 4999, "onnx": ["x.onnx"]}
    good_tb = {"ok": True, "series": {
        "Train/mean_reward": {"head_mean": 0.5, "tail_mean": 1.2},
        "Episode_Termination/fell_over": {"head_mean": 0.8, "tail_mean": 0.2},
        "Policy/mean_std": {"tail_mean": 0.5}}}
    ck("good_all_pass", decide(good_pilot, good_ckpt, good_tb)["verdict"] == "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：rc非0
    p = dict(good_pilot); p["rc"] = 1
    ck("rc_nonzero_red", decide(p, good_ckpt, good_tb)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：ckpt不到5000
    c = dict(good_ckpt); c["last"] = 4000
    ck("ckpt_short_red", decide(good_pilot, c, good_tb)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：ckpt非单调
    c = dict(good_ckpt); c["monotonic"] = False
    ck("ckpt_nonmono_red", decide(good_pilot, c, good_tb)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：reward塌缩
    t = {"ok": True, "series": dict(good_tb["series"])}
    t["series"]["Train/mean_reward"] = {"head_mean": 1.2, "tail_mean": 0.1}
    ck("reward_collapse_red", decide(good_pilot, good_ckpt, t)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：fell_over升高
    t = {"ok": True, "series": dict(good_tb["series"])}
    t["series"]["Episode_Termination/fell_over"] = {"head_mean": 0.2, "tail_mean": 0.9}
    ck("fell_rise_red", decide(good_pilot, good_ckpt, t)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：policy std塌缩
    t = {"ok": True, "series": dict(good_tb["series"])}
    t["series"]["Policy/mean_std"] = {"tail_mean": 1e-8}
    ck("std_collapse_red", decide(good_pilot, good_ckpt, t)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 负对照：tb不可读
    t = {"ok": False, "series": {}}
    ck("tb_unreadable_red", decide(good_pilot, good_ckpt, t)["verdict"] != "BASE_S11_COMPLETED_CONVERGING")
    # 契约：NOT_FORMED 不得含 PASS 字样
    ck("not_formed_honest", all("PASS" not in x for x in NOT_FORMED))
    # 负对照：pilot.log 混合旧记录时，必须取 launch 之后的那条 rc
    import tempfile, os
    mixed = ("[12:01] TRAIN base s11: rc=0 ckpt=/old/mini3/model_599.pt\n"
             "[08:30] LAUNCH single-leg base s11\n"
             "[08:30] SINGLE_LEG base s11: resume\n"
             "[10:18] TRAIN base s11: rc=0 ckpt=/new/formal/model_4999.pt\n"
             "SINGLE_LEG_BASE_S11_TRAIN_DONE\n")
    fd, tmp = tempfile.mkstemp(suffix=".log"); os.write(fd, mixed.encode()); os.close(fd)
    pp = parse_pilot_log(tmp); os.unlink(tmp)
    ck("pilot_ignores_stale_rc", "model_4999" in (pp.get("final_ckpt") or "") and pp.get("chosen_after_launch") is True)
    print(f"SELFCHECK {'ALL_PASS' if ok else 'FAIL'}")
    return 0 if ok else 1

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--pilot-log", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if not a.run_dir or not a.pilot_log:
        print("need --run-dir and --pilot-log", file=sys.stderr); return 2
    pilot = parse_pilot_log(a.pilot_log)
    ckpt = scan_ckpts(a.run_dir)
    tb = read_tb(a.run_dir + "/events.out.tfevents.*")
    verdict = decide(pilot, ckpt, tb)
    result = {"kind": "base_s11_settle", "date": "2026-12-15",
              "run_dir": a.run_dir, "pilot": pilot, "ckpt": ckpt,
              "tensorboard": tb, "verdict_obj": verdict,
              "board_actions": "ZERO", "ship_verdict": NOT_SHIPPABLE}
    if a.out:
        Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print("WROTE", a.out)
    print("VERDICT", verdict["verdict"], f"({verdict['passed']}/{verdict['total']})")
    for k, v in verdict["checks"].items():
        print(("  PASS " if v else "  FAIL ") + k)
    return 0 if verdict["verdict"] == "BASE_S11_COMPLETED_CONVERGING" else 1

if __name__ == "__main__":
    sys.exit(main())
