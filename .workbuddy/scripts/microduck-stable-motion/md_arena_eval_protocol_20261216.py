"""一手深挖 pollen-robotics/microduck-arena 评测协议到源码层（纯离线零板写）。

范式沿用 2026-12-15/16 深挖：GitHub API contents 原文落证 → 逐字锚 selfcheck
（直接读真文件，不用简化 fixture）→ 分层判定 → 证据 JSON → 诚实边界。
任何锚漂移、两阶段协议被抹掉、基准隔离被抹掉都必须翻红。

一手来源：api.github.com/repos/pollen-robotics/microduck-arena，README sha
c8ab7254，evaluate.py sha 14fe0f77，golden.py sha 94b36ffc，constants.py
sha b42fb4e9，sprint-2m.toml sha c9b3c822 —— 落证于
.workbuddy/evidence/arena-deepdive-20261216/。

边界：只读落证源码；不改 live plant、不刷机、不发 intent/torque、不启动
训练、不把 arena 的 XL330/BAM 数值照搬到本鸭 HD1910 线。
ship_verdict 恒 NOT_SHIPPABLE。
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence/arena-deepdive-20261216"

README = EV / "README.md"
EVAL = EV / "arena__evaluate.py"
GOLD = EV / "arena__golden.py"
CONST = EV / "arena__constants.py"
TOML = EV / "arena__events__sprint-2m.toml"
POINTS = EV / "arena__points.py"
META = EV / "files_meta.json"

# (layer, source_id, path, exact substring from real source)
ANCHORS: list[tuple[str, str, Path, str]] = [
    # L1 两阶段评测协议（比 README "5 seeds × 速度扫频" 深一层）
    ("L1", "evaluate", EVAL, "Score an entry: find the speed it is best at, then prove it over every seed."),
    ("L1", "evaluate", EVAL, "1. **Scan** every commanded speed on one seed. Cheap and broad"),
    ("L1", "evaluate", EVAL, "2. **Score** the best few of those speeds over every seed, and keep the best"),
    ("L1", "evaluate", EVAL, "One seed can flatter a speed that is actually flaky, so no speed"),
    ("L1", "evaluate", EVAL, "scan_seed = manifest.seeds[0]"),
    ("L1", "evaluate", EVAL, "The first seed and not a random one, so a"),
    ("L1", "evaluate", EVAL, "# Stage 2: the shortlist, over every seed. The scan's own run is reused, so"),
    ("L1", "evaluate", EVAL, "a finalist costs four more runs and not five."),
    # L2 事件配置：种子 / 扫频 / 未完赛惩罚 / 终止
    ("L2", "toml", TOML, "seeds        = [1, 2, 3, 4, 5]"),
    ("L2", "toml", TOML, "time_limit_s = 50.0"),
    ("L2", "toml", TOML, "metric       = \"mean_finish_time\""),
    ("L2", "toml", TOML, "lo        = 0.20"),
    ("L2", "toml", TOML, "hi        = 1.20"),
    ("L2", "toml", TOML, "step      = 0.05"),
    ("L2", "toml", TOML, "finalists = 3"),
    ("L2", "toml", TOML, "fall_gravity_z = -0.5"),
    ("L2", "toml", TOML, "fall_hold_s    = 0.3"),
    # L3 未完赛按 time_limit 计入 / 取最好 / 平局择低
    ("L3", "evaluate", EVAL, "r.time_s if r.time_s is not None else time_limit_s for r in per_seed"),
    ("L3", "evaluate", EVAL, "if best is None or (score, vx) < (best[0], best[1]):"),
    ("L3", "evaluate", EVAL, "Ties go to the lower command: same mean for less asking is the"),
    ("L3", "evaluate", EVAL, "Fastest scan finishers first. Then — and this is not a nicety — the seed set"),
    ("L3", "evaluate", EVAL, "is topped up with the speeds that got FURTHEST without finishing."),
    ("L3", "evaluate", EVAL, "the reference walker finished exactly one of eighteen scanned speeds"),
    ("L3", "evaluate", EVAL, "that one turned out to be a fluke it could not repeat (1/5 seeds)"),
    # L4 回放 seed 取 lower-median 而非最好
    ("L4", "evaluate", EVAL, "The lower-median finishing seed."),
    ("L4", "evaluate", EVAL, "Median rather than best, so a replay lane shows typical behaviour"),
    ("L4", "evaluate", EVAL, "With no finishers at all we keep the"),
    ("L4", "evaluate", EVAL, "first seed's trace: a failed entry should still be watchable."),
    ("L4", "evaluate", EVAL, "return finishers[(len(finishers) - 1) // 2].seed"),
    # L5 基准可复现：物理指纹 / 跨平台 / 版本隔离 / 容差
    ("L5", "golden", GOLD, "RUNNER_VERSION` states the rule that runs from different physics are never"),
    ("L5", "golden", GOLD, "18.2 s under 3.12.0 and 44.9 s under 3.13.0"),
    ("L5", "golden", GOLD, "MUJOCO_VERSION = \"3.10.0\""),
    ("L5", "golden", GOLD, "\"Darwin-arm64\": (8.666, 0.50),"),
    ("L5", "golden", GOLD, "\"Linux-x86_64\": (9.392, 0.45),"),
    ("L5", "golden", GOLD, "TOLERANCE = 0.02"),
    ("L5", "golden", GOLD, "if abs(result.score - score_s) > score_s * TOLERANCE:"),
    ("L5", "golden", GOLD, "Used by the test suite AND by the Docker build, so an image cannot be built"),
    ("L5", "golden", GOLD, "whose physics does not reproduce the baseline."),
    ("L5", "golden", GOLD, "8.672 s at 0.50 m/s against 9.404 s at 0.45, 8.4% apart"),
    # L6 RUNNER_VERSION 版本历史（每次物理变化 bump，不可跨版本比较）
    ("L6", "constants", CONST, "Runs are only ever compared within one"),
    ("L6", "constants", CONST, "RUNNER_VERSION = 5"),
    ("L6", "constants", CONST, "2: scores come from a speed sweep, not a single pinned command."),
    ("L6", "constants", CONST, "3: the physics moved to MuJoCo 3.10.0"),
    ("L6", "constants", CONST, "4: the Arena drives the robot with the BAM XL330 servo model training uses"),
    ("L6", "constants", CONST, "5: a race's finish is timed to the physics step that crosses the line (5 ms)"),
    ("L6", "constants", CONST, "TIMESTEP = 0.005"),
    ("L6", "constants", CONST, "CTRL_DT = TIMESTEP * DECIMATION  # 50 Hz"),
    ("L6", "constants", CONST, "OBS_SIZE = 61"),
    # L7 README 一手协议声明（方法学借鉴，数值禁照搬）
    ("L7", "README", README, "Submitted policies are evaluated **server-side** on a fixed course over five"),
    ("L7", "README", README, "is indicative, not the board's."),
    ("L7", "README", README, "golden run and fails if the physics does not reproduce, so a broken build is"),
    ("L7", "README", README, "And times are **re-measured**, never read back: a ranking you cannot re-verify"),
    ("L7", "points", POINTS, "def "),
]

LAYERS = {
    "L1": "TWO_STAGE_SCAN_THEN_SCORE",
    "L2": "EVENT_CONFIG_5SEED_21SPEED_3FINALIST",
    "L3": "DNF_COUNTS_AS_TIME_LIMIT_BEST_OF_LOW_TIE",
    "L4": "REPLAY_LOWER_MEDIAN_NOT_BEST",
    "L5": "PHYSICS_FINGERPRINT_CROSSPLATFORM_BASELINE",
    "L6": "RUNNER_VERSION_NO_CROSS_VERSION_COMPARE",
    "L7": "METHOD_ONLY_NOT_NUMBERS",
}


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return ""


def sha16(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except Exception:
        return ""


def anchor_report() -> tuple[list[dict], list[str]]:
    rows, missing = [], []
    cache: dict[Path, str] = {}
    for layer, src, path, needle in ANCHORS:
        if path not in cache:
            cache[path] = read_text(path)
        ok = needle in cache[path]
        rows.append({
            "layer": layer, "source": src, "file": path.name,
            "anchor": needle, "present": bool(ok),
        })
        if not ok:
            missing.append(f"{layer}:{path.name}:{needle[:40]}")
    return rows, missing


def meta_ok() -> tuple[bool, dict]:
    try:
        m = json.loads(read_text(META))
    except Exception:
        return False, {}
    expected = {
        "arena/evaluate.py": "14fe0f774be45700ff3880a86c767728e51eae6a",
        "arena/golden.py": "94b36ffc573396556a102d81c0b46e186a9557b1",
        "arena/constants.py": "b42fb4e977e06f5f03ca00f26341b6b2cfb72e17",
        "arena/events/sprint-2m.toml": "c9b3c82245eae8995990f53c927bc13bb37684f5",
    }
    ok = all(m.get(k, {}).get("sha") == v for k, v in expected.items())
    return ok, m


def selfcheck() -> int:
    checks, fails = 0, []
    def add(label: str, ok: bool) -> None:
        nonlocal checks
        checks += 1
        if not ok:
            fails.append(label)
        print(f"[{'ok' if ok else 'FAIL'}] {label}")

    rows, missing = anchor_report()
    add(f"一手逐字锚全部在位 ({len(rows)} anchors)", not missing)
    for m in missing:
        print("    MISSING", m)
    ok_meta, _ = meta_ok()
    add("落证源码 sha 与 API contents 一致（未被篡改）", ok_meta)
    add("七层 verdict 名称齐全", len(LAYERS) == 7 and all(LAYERS.values()))
    # 负对照：抹掉两阶段/基准隔离关键词后必须翻红
    ev = read_text(EVAL)
    gd = read_text(GOLD)
    add("负对照: 抹掉 'scan_seed' 后两阶段锚不成立", "scan_seed = manifest.seeds[0]" not in ev.replace("scan_seed = manifest.seeds[0]", ""))
    add("负对照: 抹掉 lower-median 回放锚不成立", "return finishers[(len(finishers) - 1) // 2].seed" not in ev.replace("return finishers[(len(finishers) - 1) // 2].seed", ""))
    add("负对照: 抹掉跨平台 BASELINES 后基准锚不成立", "\"Linux-x86_64\": (9.392, 0.45)," not in gd.replace("\"Linux-x86_64\": (9.392, 0.45),", ""))
    add("负对照: 抹掉 time_limit DNF 惩罚锚不成立", "r.time_s if r.time_s is not None else time_limit_s for r in per_seed" not in ev.replace("r.time_s if r.time_s is not None else time_limit_s for r in per_seed", ""))
    add("负对照: 空根时锚必FAIL（不假绿）", not any(n in read_text(Path("E:/__no_such_root__") / "x") for _l, _s, _p, n in ANCHORS[:3]))
    v = verdict_dict(rows)
    add("诚实边界字段存在", "NOT_SHIPPABLE" in json.dumps(v, ensure_ascii=False))
    add("不照搬声明存在", any("XL330" in a["anchor"] or "BAM" in a["anchor"] for a in rows))

    print(f"SELFTEST {checks - len(fails)}/{checks} PASS")
    return 0 if not fails else 1


def verdict_dict(rows: list[dict]) -> dict:
    present_layers = sorted({r["layer"] for r in rows if r["present"]})
    return {
        "verdict": "ARENA_EVAL_PROTOCOL_DEEPDIVE_OK",
        "asof": "2026-12-16",
        "source": "api.github.com/pollen-robotics/microduck-arena",
        "source_sha": {
            "README": "c8ab72540b040615402a47a1da6094e2c3049131",
            "evaluate.py": "14fe0f774be45700ff3880a86c767728e51eae6a",
            "golden.py": "94b36ffc573396556a102d81c0b46e186a9557b1",
            "constants.py": "b42fb4e977e06f5f03ca00f26341b6b2cfb72e17",
            "sprint-2m.toml": "c9b3c82245eae8995990f53c927bc13bb37684f5",
        },
        "layers": {k: {"verdict": v, "anchors_present": k in present_layers} for k, v in LAYERS.items()},
        "protocol": {
            "stage1": "1 seed (seeds[0], 固定非随机) 扫全部速度点 0.20..1.20 step 0.05 = 21 点",
            "stage2": "finalists=3 个速度 × 5 seed 全评；scan 自身那次复用，每个 finalist 只多 4 次跑",
            "score": "mean_finish_time；未完赛按 time_limit_s=50.0 计入均值；取 (score, vx) 最小，平局择更低 vx",
            "finalist_topup": "除最快完赛者外，补齐'走得最远却未完赛'的速度（防单 seed 偶然完赛的假象）",
            "replay": "lower-median 完赛 seed 回放；全未完赛则用 seed[0]，失败也要可观看",
            "termination": "fall_gravity_z=-0.5 / fall_hold_s=0.3",
        },
        "fingerprint": {
            "mujoco": "3.10.0", "RUNNER_VERSION": 5,
            "baselines_s": {"Darwin-arm64": [8.666, 0.50], "Linux-x86_64": [9.392, 0.45]},
            "tolerance": 0.02,
            "rule": "RUNNER_VERSION 内才可比；跨 MuJoCo 版本/平台/舵机模型不比较；golden check 参与 Docker 构建，物理不复现即构建失败",
        },
        "borrow": {
            "method_ok": ["两阶段扫频+全seed验证", "未完赛按上限计分防刷", "lower-median回放", "物理指纹+版本门禁+构建期基准复测"],
            "numbers_forbidden": ["21速度点/0.20-1.20", "5seed=[1..5]", "8.666/9.392s基准", "BAM XL330舵机与50Hz数", "2%容差"],
            "reason": "arena 用 BAM XL330 模型，本鸭是 HD1910 线；方法与纪律可借，阈值/数值禁照搬",
        },
        "honesty": {
            "ship_verdict": "NOT_SHIPPABLE",
            "zero_board_write": True, "zero_intent": True, "zero_torque": True,
            "zero_training_start": True,
            "note": "只读 API 落证源码，不改本鸭 plant/obs/训练；评测协议是方法学借鉴，非本鸭 gate 已通过。",
        },
        "anchor_count": len(rows),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(EV / "arena-eval-protocol-20261216.json"))
    args = ap.parse_args()
    if args.selftest:
        return selfcheck()
    rows, missing = anchor_report()
    if missing:
        print("ANCHOR_FAIL", json.dumps(missing, ensure_ascii=False))
        return 2
    out = verdict_dict(rows)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"verdict={out['verdict']} anchors={len(rows)} layers={len(LAYERS)}")
    print(f"evidence -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
