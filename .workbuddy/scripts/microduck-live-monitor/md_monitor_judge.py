#!/usr/bin/env python3
"""真机状态监测离线判据：吃 capture_live 的 monitor.ndjson + health.json，
判定字段覆盖 / 重力合理性 / health RPC 形状，输出结构化 verdict。

判据来源（一手，独立于被测数据）：
  - RobotState 字段按 JOINT_NAMES 索引，15 关节（lib.rs:3781 / duck-ipc-proto）
  - safety.gravity 标准化重力向量，直立≈[0,0,-1]，|g|≈1（物理常数）
  - health 是独立 RPC，真机形状 robot.imu.consecutive_stale_blocks（lib.rs:2429/2544）
    （经一手核对：live_viewer._imu_health_from 是唯一解析权威；早先误记成 report.robot.imu，已订正）

铁律：判据不取自被测值；缺 health → UNVERIFIED 不是 PASS；负对照改坏必红。
零依赖纯标准库。不连板、不碰口令。

读数新鲜度（F）：
  - 帧里的 `t` 是 robotd 相对运行秒数（live_viewer.parse_state 的 t 字段），**不是墙钟**，
    不能拿来算读数年龄；权威时间源只能是采集侧墙钟：
      ① 旁带 `<monitor>.meta.json` 的 captured_at_epoch（录制工具落盘时写）
      ② 兜底用 monitor 文件 mtime（采集完成时刻，文件系统事实）
      两者都没有 → UNVERIFIED（不能证明是活体快照）。
  - 过期阈值 10 s 绑一手：fanhao375/microduck-replica 的 Studio README
    「状态栏每10秒检查一次，切页或后台取消，过期状态清空」。
    CLI 可用 --max-age 显式放宽，放宽值会写进 verdict detail 留痕。
  - 陈旧 ≠ 数据错：F 失败降 UNVERIFIED（不是 FAIL），与缺 health 同口径。
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path

# 复用一手 health 解析函数（与 verify_capture.py 同一函数），两条消费链口径一致。
# live_viewer.py 在软件仓 tools/hd1910/，与 verify_capture 的 import 方式相同。
import os
_H1910 = Path(__file__).resolve().parents[3] / "microduck-software" / "tools" / "hd1910"
if str(_H1910) not in sys.path:
    sys.path.insert(0, str(_H1910))
from live_viewer import _imu_health_from, parse_state, N as LIVE_N  # noqa: E402

# 判据常量（独立权威，不来自被测数据）
EXPECTED_JOINTS = LIVE_N      # 与一手 JOINT_NAMES 同源，不自造 15
G_NORM_MIN, G_NORM_MAX = 0.9, 1.1   # 标准化重力向量模长物理约束
MIN_FRAMES = 1
FRESHNESS_MAX_AGE_S = 10.0    # 一手：Studio 状态栏「每10秒检查一次，过期状态清空」


def _gravity_norm(frame: dict):
    """复用一手 parse_state().gravity，判据与查看器/verify_capture 同源。"""
    g = parse_state(frame).gravity
    if g is None:
        return None
    return math.sqrt(sum(float(x) ** 2 for x in g))


def _health_stale(health: dict | None):
    """复用一手 _imu_health_from（verify_capture 同一函数）：robot.imu 真机形状 + health.imu 旧式兼容。"""
    if not isinstance(health, dict):
        return None, "health 非对象/缺失"
    stale, healthy = _imu_health_from(health)
    return stale, f"_imu_health_from → stale={stale}, healthy={healthy}"


def judge(frames: list[dict], health: dict | None, meta: dict | None = None,
          max_age_s: float = FRESHNESS_MAX_AGE_S, now: float | None = None) -> dict:
    checks = {}
    total = len(frames)
    checks["A_frames"] = {"pass": total >= MIN_FRAMES, "detail": f"帧数={total} (≥{MIN_FRAMES})"}

    g_norms = [_gravity_norm(f) for f in frames]
    g_present = sum(1 for n in g_norms if n is not None)
    cov = (g_present / total) if total else 0.0
    checks["B_gravity_coverage"] = {
        "pass": total >= MIN_FRAMES and cov == 1.0,
        "detail": f"safety.gravity 覆盖 {g_present}/{total} (=100% 才 PASS)",
    }
    g_vals = [n for n in g_norms if n is not None]
    g_ok = bool(g_vals) and all(G_NORM_MIN <= n <= G_NORM_MAX for n in g_vals)
    checks["C_gravity_norm"] = {
        "pass": g_ok,
        "detail": f"|g| 范围 [{min(g_vals):.4f},{max(g_vals):.4f}] 应在 [{G_NORM_MIN},{G_NORM_MAX}]"
                  if g_vals else "|g| 无有效样本",
    }
    # 🔴 parse_state() 会把不足 15 的 joints 补零到 15（一手行为），
    # 故「长度==15」必须直接查原始帧裸数组（缺报 ≠ 补零后的静止）；有限值仍用一手 parse_state 验。
    def _joints_ok(f):
        raw = f.get("joints")
        if not isinstance(raw, list) or len(raw) != EXPECTED_JOINTS:
            return False
        return all(math.isfinite(x) for x in parse_state(f).joints)

    j_ok = total >= MIN_FRAMES and all(_joints_ok(f) for f in frames)
    checks["D_joints"] = {"pass": j_ok, "detail": f"每帧 joints == {EXPECTED_JOINTS} 且有限值"}

    stale, note = _health_stale(health)
    checks["E_health_shape"] = {
        "pass": stale is not None,
        "detail": f"health RPC: {note}; stale={stale}",
    }

    # F: 读数新鲜度。帧内 t 是相对秒数，不是墙钟；权威时间只取采集侧 meta/mtime。
    now_s = time.time() if now is None else float(now)
    captured, age_source = None, "none"
    if isinstance(meta, dict):
        c = meta.get("captured_at_epoch")
        if isinstance(c, (int, float)) and math.isfinite(float(c)):
            captured, age_source = float(c), "meta.captured_at_epoch"
        else:
            m = meta.get("file_mtime")
            if isinstance(m, (int, float)) and math.isfinite(float(m)):
                captured, age_source = float(m), "file.mtime"
    age_s = (now_s - captured) if captured is not None else None
    f_ok = (age_s is not None and 0.0 <= age_s <= float(max_age_s))
    if age_s is None:
        f_detail = "无采集侧墙钟(meta.captured_at_epoch / file.mtime) ⇒ 不能证明活体快照"
    else:
        f_detail = f"读数年龄={age_s:.1f}s 源={age_source} 阈值≤{float(max_age_s):g}s" \
                   + ("（--max-age 显式改写阈值）" if float(max_age_s) != FRESHNESS_MAX_AGE_S else "")
    checks["F_freshness"] = {"pass": f_ok, "detail": f_detail}

    must = ["A_frames", "B_gravity_coverage", "C_gravity_norm", "D_joints"]
    core_ok = all(checks[k]["pass"] for k in must)
    if not core_ok:
        verdict = "FAIL"
    elif not checks["E_health_shape"]["pass"] or not f_ok:
        # 缺 health / 陈旧快照都不算 PASS（UNVERIFIED != PASS）
        verdict = "UNVERIFIED"
    else:
        verdict = "PASS"
    return {"verdict": verdict, "frames": total, "gravity_coverage": cov,
            "health_stale": stale, "age_seconds": age_s, "age_source": age_source,
            "max_age_s": float(max_age_s), "checks": checks}


def load_inputs(monitor_path: str, health_path: str | None):
    frames = []
    for line in Path(monitor_path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            frames.append(obj)
    health = None
    if health_path and Path(health_path).is_file():
        try:
            health = json.loads(Path(health_path).read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            health = {"_parse_error": True}
    # 采集侧墙钟：旁带 meta 优先，文件 mtime 兜底。两者都是「采集完成时刻」的事实，
    # 不是从帧内 t（robotd 相对秒数）推出来的。
    mp = Path(monitor_path)
    meta: dict = {}
    meta_path = mp.with_suffix(".meta.json")
    if meta_path.is_file():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta.update(loaded)
        except (json.JSONDecodeError, OSError):
            meta["_meta_parse_error"] = True
    try:
        meta["file_mtime"] = mp.stat().st_mtime
    except OSError:
        meta["file_mtime"] = None
    return frames, health, meta


def _selftest_trials():
    """返回 (name, frames, health, expected_verdict)；含负对照，改坏必红。"""
    good = [{"joints": [0.0] * EXPECTED_JOINTS, "safety": {"gravity": [0.0, 0.0, -1.0]}} for _ in range(3)]
    good_health = {"robot": {"healthy": True, "imu": {"consecutive_stale_blocks": 2}}}
    no_g = [{"joints": [0.0] * EXPECTED_JOINTS, "safety": {}} for _ in range(3)]
    bad_g = [{"joints": [0.0] * EXPECTED_JOINTS, "safety": {"gravity": [3.0, 4.0, 0.0]}} for _ in range(3)]
    bad_shape = {"robot": {"imu": {"stale": 2}}}  # 缺 consecutive_stale_blocks（一手字段）⇒ 形状不匹配
    short_j = [{"joints": [0.0, 1.0], "safety": {"gravity": [0.0, 0.0, -1.0]}}]
    return [
        ("good", good, good_health, "PASS"),
        ("no_health", good, None, "UNVERIFIED"),
        ("bad_health_shape", good, bad_shape, "UNVERIFIED"),
        ("neg_no_gravity", no_g, good_health, "FAIL"),
        ("neg_bad_gravity_norm", bad_g, good_health, "FAIL"),
        ("neg_short_joints", short_j, good_health, "FAIL"),
        ("neg_empty", [], good_health, "FAIL"),
    ]


def selftest() -> int:
    # 注入固定时钟，判据可复现；不依赖真实 wall clock。
    now = 1_700_000_000.0
    fresh = {"captured_at_epoch": now - 1.0}
    rows = []
    for name, frames, health, expect in _selftest_trials():
        rows.append((name, judge(frames, health, meta=fresh, now=now)["verdict"], expect))
    good = [{"joints": [0.0] * EXPECTED_JOINTS, "safety": {"gravity": [0.0, 0.0, -1.0]}} for _ in range(3)]
    good_health = {"robot": {"healthy": True, "imu": {"consecutive_stale_blocks": 2}}}
    # 新鲜度负对照：陈旧 / 未来时钟 / 无时间源都必须 UNVERIFIED；mtime 兜底可用。
    rows += [
        ("neg_stale_snapshot", judge(good, good_health, meta={"captured_at_epoch": now - 3600}, now=now)["verdict"], "UNVERIFIED"),
        ("neg_future_clock", judge(good, good_health, meta={"captured_at_epoch": now + 60}, now=now)["verdict"], "UNVERIFIED"),
        ("neg_no_time_source", judge(good, good_health, meta=None, now=now)["verdict"], "UNVERIFIED"),
        ("mtime_fallback", judge(good, good_health, meta={"file_mtime": now - 2}, now=now)["verdict"], "PASS"),
    ]
    ok = 0
    for name, got, expect in rows:
        flag = "ok" if got == expect else "FAIL"
        print(f"  [{flag:4s}] {name:22s} expect={expect:11s} got={got}")
        ok += got == expect
    n = len(rows)
    print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAILED'}")
    return 0 if ok == n else 1


def main() -> int:
    ap = sys.argv[1:]
    if "--selftest" in ap:
        return selftest()
    monitor, health, max_age = None, None, FRESHNESS_MAX_AGE_S
    i = 0
    while i < len(ap):
        a = ap[i]
        if a in ("--health", "--max-age"):
            if i + 1 < len(ap):
                if a == "--health":
                    health = ap[i + 1]
                else:
                    try:
                        max_age = float(ap[i + 1])
                    except ValueError:
                        print("--max-age 必须是秒数", file=sys.stderr)
                        return 2
            i += 2
            continue
        if not a.startswith("--") and monitor is None:
            monitor = a
        i += 1
    if not monitor or not Path(monitor).is_file():
        print("usage: md_monitor_judge.py <monitor.ndjson> [--health health.json] [--max-age SECONDS]", file=sys.stderr)
        print("   or: md_monitor_judge.py --selftest", file=sys.stderr)
        return 2
    frames, h, meta = load_inputs(monitor, health)
    result = judge(frames, h, meta=meta, max_age_s=max_age)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["verdict"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
