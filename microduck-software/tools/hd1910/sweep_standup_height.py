#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""外层 sweep：用高度口径（eval_standup_height.py）评测多个起身 checkpoint。

为什么存在
----------
rsl_rl 没有 best-by-eval；`model_3999.pt` 只是训练停止点，不是峰值。
`eval_standup.py` 的 z-up 判据对坐→站任务报假绿（坐姿也竖直），
必须用高度口径 `eval_standup_height.py` 在固定条件下扫多个 checkpoint，
才能回答「60.9% 是否随迭代提升」。

纪律（与 sweep_ckpt.py 同）
---------------------------
* 同仪器：固定 envs/seeds/device/max_steps，不同点之间才可比。
* 缓存复用：已有 json 且未 --force 就跳过，中断后续跑不重头来。
* 读数不筛选：失败的 checkpoint 也保留，不因「不好看」丢掉。
* 只评测不写板；plant 由被测工具自己回读并记录。

用法：
  .venv-mjlab/Scripts/python.exe tools/hd1910/sweep_standup_height.py \
      --ckpt-dir logs/rsl_rl/microduck_standup_hd1910/<run> \
      --ckpts 0,500,1000,1500,1900,2000,2500,3000,3500,3999 \
      --envs 64 --seeds 3 \
      --out <evidence>/standup-height-sweep-20261218
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "tools" / "hd1910" / "eval_standup_height.py"


def discover(ckpt_dir: Path) -> list[int]:
    return sorted(int(m.group(1)) for p in ckpt_dir.glob("model_*.pt")
                  if (m := re.fullmatch(r"model_(\d+)\.pt", p.name)))


def run_one(it: int, a, out: Path) -> dict | None:
    ckpt = Path(a.ckpt_dir) / f"model_{it}.pt"
    js = out / f"model_{it}.json"
    log = out / f"model_{it}.log"
    if js.exists() and not a.force:
        print(f"[cached] model_{it}", flush=True)
        return json.loads(js.read_text(encoding="utf-8"))
    cmd = [sys.executable, str(EVAL), "--checkpoint", str(ckpt),
           "--envs", str(a.envs), "--seeds", str(a.seeds),
           "--device", a.device, "--json", str(js)]
    if a.max_steps:
        cmd += ["--max-steps", str(a.max_steps)]
    env = dict(os.environ)
    env.setdefault("MUJOCO_GL", "glfw")
    print(f"[run] model_{it}  ({a.envs} envs x {a.seeds} seeds)", flush=True)
    with log.open("w", encoding="utf-8") as fh:
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env,
                              stdout=fh, stderr=subprocess.STDOUT)
    if not js.exists():
        print(f"[FAIL] model_{it}: no json (rc={proc.returncode}); see {log}", flush=True)
        return None
    return json.loads(js.read_text(encoding="utf-8"))


def row(r: dict) -> dict:
    j = r.get("judge", {})
    h = j.get("height", {})
    z = j.get("zup_original", {})
    def med(x):
        return x[0] if isinstance(x, list) and x else None
    return {
        "ckpt": Path(r.get("checkpoint", "?")).stem,
        "envs": r.get("envs"), "seeds": r.get("seeds"),
        "height_success": med(h.get("success_rate")),
        "started_seated": med(h.get("started_seated_rate")),
        "rose": med(h.get("rose_rate")),
        "stayed": med(h.get("stayed_rate")),
        "zup_success": med(z.get("success_rate")),
        "false_green_gap": r.get("false_green_gap"),
        "peak_h_m": h.get("peak_height_median_m"),
        "final_h_m": h.get("final_height_median_m"),
        "calibrated_stand_m": h.get("standing_height_calibrated_m"),
        "verdict": r.get("verdict"),
        "plant": (r.get("live_plant") or {}).get("detected"),
    }


def show(rows: list[dict]) -> None:
    hdr = ("ckpt", "height%", "zup%", "gap", "started%", "rose%", "stayed%", "peak m", "plant")
    print("\n| " + " | ".join(hdr) + " |")
    print("|" + "|".join(["---"] * len(hdr)) + "|")
    for r in rows:
        def pct(x): return "n/a" if x is None else f"{x*100:.1f}"
        print("| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            r["ckpt"], pct(r["height_success"]), pct(r["zup_success"]),
            "n/a" if r["false_green_gap"] is None else f"{r['false_green_gap']*100:.1f}pp",
            pct(r["started_seated"]), pct(r["rose"]), pct(r["stayed"]),
            r["peak_h_m"], r["plant"]))
    print()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt-dir", required=True)
    ap.add_argument("--ckpts", default="", help="comma list; empty = every 500th + last")
    ap.add_argument("--envs", type=int, default=64)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--device", default="cpu")
    ap.add_argument("--max-steps", type=int, default=0)
    ap.add_argument("--out", required=True)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    ckpt_dir = Path(a.ckpt_dir)
    if not ckpt_dir.is_absolute():
        ckpt_dir = (ROOT / ckpt_dir).resolve()
    if not ckpt_dir.exists():
        raise SystemExit(f"no such ckpt dir: {ckpt_dir}")
    have = discover(ckpt_dir)
    if not have:
        raise SystemExit(f"no checkpoints under {ckpt_dir}")
    if a.ckpts:
        its = [int(x) for x in a.ckpts.split(",") if x.strip()]
    else:
        its = sorted(set([i for i in have if i % 500 == 0] + [have[-1]]))
    missing = [i for i in its if i not in have]
    if missing:
        raise SystemExit(f"missing checkpoints {missing}; dir has {have}")

    out = Path(a.out)
    if not out.is_absolute():
        out = (ROOT / out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    print(f"ckpt dir {ckpt_dir}")
    print(f"iters    {its}")
    print(f"budget   {a.envs} envs x {a.seeds} seeds x {a.device}")
    print(f"out      {out}", flush=True)

    rows = []
    for it in its:
        r = run_one(it, a, out)
        if r is not None:
            rows.append(row(r))
    if not rows:
        raise SystemExit("no rows; read per-run .log")

    show(rows)
    summary = out / "summary.json"
    summary.write_text(json.dumps({
        "protocol": {"envs": a.envs, "seeds": a.seeds, "device": a.device,
                     "instrument": EVAL.name},
        "ckpt_dir": str(ckpt_dir),
        "rows": rows,
        "note": "同仪器纵比；跨 envs/seeds/device 的读数不可混用",
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {summary}")

    best = max((r for r in rows if r["height_success"] is not None),
               key=lambda r: r["height_success"], default=None)
    if best:
        print(f"best height success: {best['ckpt']} @ {best['height_success']*100:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
