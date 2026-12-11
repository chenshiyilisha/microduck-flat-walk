#!/usr/bin/env python3
"""控制环 deadline 预算判定：组合审计一手时间常量，闭环启动期 10ms 快速失败。

为什么需要（本轮真实发现）：
  现有 md_stability_safety_judge 逐条验证 24 个安全网常量**存在**，但没有验证
  它们之间的**组合关系**；也没有把 12-06 启动期 218 条 reg40 错误的
  elapsed_us≈10220 与源码预算对上。本工具补这两件事。

关键闭环：
  feetech.rs:135  TELEMETRY_DEADLINE_MS = 20           （每 tick 完整 telemetry）
  feetech.rs:142  CONTROL_READBACK_DEADLINE_MS = 10    （15 舵机状态切换确认）
  feetech.rs:637  (address,length)==(40,1)|(42,2) 且 ids.len()==15 ⇒ 走 10ms
  12-06 启动错误正是 reg40/1 + 15 IDs ⇒ elapsed_us≈10220 ≈ 10ms + 220µs 开销
  ⇒ 启动期是**按设计的 10ms 快速失败**（TX_SENT_RX_SILENT），不是 20ms 慢响应/总线拥塞。

预算层级（50Hz ⇒ 周期 20ms）：
  IMU 50ms < 关节 holding 80ms < 完整样本硬门 100ms；HOME ramp 2s 远大于 holding；
  telemetry 20ms 占满一个控制周期（紧预算），readback 10ms 为半周期。

铁律：
  - 源码锚缺失/改坏必红（负对照真跑）
  - 真证据缺 elapsed_us ⇒ UNVERIFIED，不拿空值造绿
  - 只判时间预算与证据一致性，不判断物理根因（供电/DE/握手仍 UNVERIFIED）
  - can_claim_motion_stable 恒 False；ship_verdict 恒 NOT_SHIPPABLE

用法：
  python md_loop_deadline_budget_judge.py [--src-root DIR] [--startup FILE] [--out FILE] [--json]
  python md_loop_deadline_budget_judge.py --selftest
退出码：0=判定正常输出（含发现风险）；2=selftest 失败/参数错。
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SRC_DEFAULT = (ROOT / ".upstream/control48-source-20261202/microduck-hd1910/firmware"
               / "duck-control/src")
STARTUP_DEFAULT = ROOT / ".workbuddy/evidence/startup-error-20261206.json"

CONTROL_HZ = 50.0
PERIOD_MS = 1000.0 / CONTROL_HZ  # 20ms
EXPECTED = {
    "telemetry_deadline_ms": 20,
    "readback_deadline_ms": 10,
    "sample_hard_age_ms": 100,
    "joint_holding_age_ms": 80,
    "imu_max_age_ms": 50,
    "home_ramp_s": 2,
}

ANCHORS = {
    "telemetry_deadline_ms": (SRC_DEFAULT / "feetech.rs",
                              r'TELEMETRY_DEADLINE_MS:\s*u64\s*=\s*(\d+)'),
    "readback_deadline_ms": (SRC_DEFAULT / "feetech.rs",
                             r'CONTROL_READBACK_DEADLINE_MS:\s*u64\s*=\s*(\d+)'),
    "joint_holding_age_ms": (SRC_DEFAULT / "feetech.rs",
                             r'JOINT_COAST_MAX_AGE:\s*Duration\s*=\s*Duration::from_millis\((\d+)\)'),
    "sample_hard_age_ms": (SRC_DEFAULT / "feetech.rs",
                           r'elapsed\(\)\s*>\s*Duration::from_millis\((\d+)\)'),
    "imu_max_age_ms": (SRC_DEFAULT / "trunk_imu.rs",
                       r'HOST_IMU_MAX_AGE:\s*Duration\s*=\s*Duration::from_millis\((\d+)\)'),
    "home_ramp_s": (ROOT / ".upstream/control48-source-20261202/microduck-hd1910/firmware"
                    / "robotd/src/main.rs", r'HOME_RAMP:\s*Duration\s*=\s*Duration::from_secs\((\d+)\)'),
}


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return ""


def extract_constants(src_root: Path) -> dict:
    """从源码抽数值；抽不到=None（Absent not evidence）。"""
    out = {}
    for key, (path, pattern) in ANCHORS.items():
        p = Path(src_root) / path.name if path.parent == SRC_DEFAULT else path
        # feetech.rs / trunk_imu.rs 在 duck-control/src；main.rs 用固定一手路径
        if path.parent == SRC_DEFAULT:
            p = Path(src_root) / path.name
        m = re.search(pattern, _read(p))
        out[key] = int(m.group(1)) if m else None
    return out


def has_reg40_route(src_root: Path) -> bool:
    text = _read(Path(src_root) / "feetech.rs")
    return bool(re.search(r'address\s*==\s*SYNC_ADDRESS', text) and
                re.search(r'\(40,\s*1\)\s*\|\s*\(42,\s*2\)', text) and
                re.search(r'CONTROL_READBACK_DEADLINE_MS', text))


def startup_elapsed_ms(path: str) -> dict:
    p = Path(path)
    if not p.is_file():
        return {"status": "UNVERIFIED", "reason": "file_missing"}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:
        return {"status": "UNVERIFIED", "reason": "parse_error:%s" % type(exc).__name__}
    vals = []
    for e in d.get("errors", []) if isinstance(d, dict) else []:
        text = e.get("error") if isinstance(e, dict) else None
        if not isinstance(text, str):
            continue
        m = re.search(r'elapsed_us=(\d+)', text)
        if m:
            vals.append(int(m.group(1)) / 1000.0)
    if not vals:
        return {"status": "UNVERIFIED", "reason": "no_elapsed_us"}
    return {"status": "ANALYZED", "n": len(vals),
            "min_ms": round(min(vals), 3), "median_ms": round(statistics.median(vals), 3),
            "max_ms": round(max(vals), 3)}


def judge(src_root: Path, startup_file: str) -> dict:
    c = extract_constants(src_root)
    ev = startup_elapsed_ms(startup_file)
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    def check_value(key, expected):
        v = c.get(key)
        add(key, "PASS" if v == expected else ("UNVERIFIED" if v is None else "FAIL"),
            "源码=%s 期望=%s" % (v, expected))

    for key, exp in EXPECTED.items():
        check_value(key, exp)

    # 路由：reg40/1 + 15 IDs 必须走 readback 预算
    route = has_reg40_route(src_root)
    add("reg40_uses_readback_budget", "PASS" if route else "FAIL",
        "feetech.rs 存在 (40,1)|(42,2) + 15 IDs ⇒ CONTROL_READBACK_DEADLINE_MS 分支")

    # 组合关系（逐条常量存在之外的新增价值）
    if c.get("readback_deadline_ms") is not None and c.get("telemetry_deadline_ms") is not None:
        ratio = c["readback_deadline_ms"] / c["telemetry_deadline_ms"] if c["telemetry_deadline_ms"] else None
        add("readback_half_of_telemetry", "PASS" if ratio == 0.5 else "FAIL",
            "readback/telemetry=%.3f（状态切换确认用半周期预算）" % ratio if ratio else "预算为0")
    else:
        add("readback_half_of_telemetry", "UNVERIFIED", "预算常量缺失")

    add("telemetry_fills_control_period",
        "PASS" if c.get("telemetry_deadline_ms") == PERIOD_MS else
        ("UNVERIFIED" if c.get("telemetry_deadline_ms") is None else "FAIL"),
        "telemetry=%sms 控制周期=%.0fms ⇒ 紧预算" % (c.get("telemetry_deadline_ms"), PERIOD_MS))

    trio = [c.get("imu_max_age_ms"), c.get("joint_holding_age_ms"), c.get("sample_hard_age_ms")]
    if any(v is None for v in trio):
        add("budget_hierarchy", "UNVERIFIED", "IMU/holding/sample 常量缺失")
    else:
        add("budget_hierarchy", "PASS" if trio[0] < trio[1] < trio[2] else "FAIL",
            "IMU %dms < holding %dms < sample %dms" % tuple(trio))

    if c.get("home_ramp_s") is not None and c.get("joint_holding_age_ms") is not None:
        add("home_ramp_exceeds_holding",
            "PASS" if c["home_ramp_s"] * 1000 > c["joint_holding_age_ms"] else "FAIL",
            "HOME %ds vs holding %dms" % (c["home_ramp_s"], c["joint_holding_age_ms"]))
    else:
        add("home_ramp_exceeds_holding", "UNVERIFIED", "常量缺失")

    # 真证据闭环：elapsed 必须匹配 10ms readback，而不是 20ms telemetry
    rb, tl = c.get("readback_deadline_ms"), c.get("telemetry_deadline_ms")
    if ev["status"] != "ANALYZED":
        add("startup_elapsed_matches_readback", "UNVERIFIED", ev["reason"])
        add("startup_fast_fail_not_slow", "UNVERIFIED", ev["reason"])
    elif rb is None or tl is None:
        add("startup_elapsed_matches_readback", "UNVERIFIED", "预算常量缺失")
        add("startup_fast_fail_not_slow", "UNVERIFIED", "预算常量缺失")
    else:
        med = ev["median_ms"]
        match = rb <= med <= rb + 2.0  # 10ms + 至多 2ms 调度开销
        add("startup_elapsed_matches_readback", "PASS" if match else "FAIL",
            "elapsed 中位=%.3fms 落在 [%.0f, %.0f]ms readback 预算" % (med, rb, rb + 2.0))
        add("startup_fast_fail_not_slow", "PASS" if med < tl else "FAIL",
            "elapsed 中位=%.3fms < telemetry %dms ⇒ 快速失败，非慢响应/总线拥塞" % (med, tl))

    statuses = [x["status"] for x in checks]
    if "FAIL" in statuses:
        verdict = "DEADLINE_BUDGET_BROKEN"
    elif "UNVERIFIED" in statuses:
        verdict = "UNVERIFIED"
    else:
        verdict = "DEADLINE_BUDGET_OK"

    return {
        "verdict": verdict,
        "n_checks": len(checks), "n_pass": statuses.count("PASS"),
        "n_fail": statuses.count("FAIL"), "n_unverified": statuses.count("UNVERIFIED"),
        "constants": c, "expected": EXPECTED,
        "control_period_ms": PERIOD_MS,
        "startup_evidence": ev,
        "conclusions": {
            "startup_reg40_timeout": ("READBACK_10MS_FAST_FAIL" if verdict == "DEADLINE_BUDGET_OK"
                                      else "UNVERIFIED"),
            "physical_rootcause": "UNVERIFIED (供电/DE/链路/固件握手未判)",
        },
        "can_claim_motion_stable": False,
        "ship_verdict_unchanged": "NOT_SHIPPABLE",
        "captured_at": time.strftime("%F %T"),
        "checks": checks,
    }


def mk_src(tmp: Path, *, telemetry=20, readback=10, holding=80, sample=100,
           imu=50, home_ramp=2) -> Path:
    d = tmp / "duck-control/src"
    d.mkdir(parents=True, exist_ok=True)
    (d / "feetech.rs").write_text(
        "pub const TELEMETRY_DEADLINE_MS: u64 = %d;\n"
        "pub const CONTROL_READBACK_DEADLINE_MS: u64 = %d;\n"
        "const JOINT_COAST_MAX_AGE: Duration = Duration::from_millis(%d);\n"
        "elapsed() > Duration::from_millis(%d)\n"
        "let budget = if address == SYNC_ADDRESS { TELEMETRY_DEADLINE_MS }\n"
        "else if ids.len() == NUM_JOINTS && matches!((address, length), (40, 1) | (42, 2)) "
        "{ CONTROL_READBACK_DEADLINE_MS } else { 4 };\n" %
        (telemetry, readback, holding, sample), encoding="utf-8")
    (d / "trunk_imu.rs").write_text(
        "pub const HOST_IMU_MAX_AGE: Duration = Duration::from_millis(%d);\n" % imu,
        encoding="utf-8")
    main = tmp / "robotd/src/main.rs"
    main.parent.mkdir(parents=True, exist_ok=True)
    main.write_text("const HOME_RAMP: Duration = Duration::from_secs(%d);\n" % home_ramp,
                    encoding="utf-8")
    return d


def mk_startup(tmp: Path, median_ms: float = 10.22) -> Path:
    p = tmp / "startup.json"
    p.write_text(json.dumps({"errors": [
        {"error": "reg40 Sync Read timeout; elapsed_us=%d; request_sent=true, rx_bytes=0" %
                  int(median_ms * 1000)} for _ in range(5)]}), encoding="utf-8")
    return p


def selftest() -> int:
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        src = mk_src(td)
        startup = mk_startup(td)
        r = judge(src, str(startup))
        add("real_constants_budget_ok", r["verdict"] == "DEADLINE_BUDGET_OK")
        add("startup_mapped_to_10ms",
            r["conclusions"]["startup_reg40_timeout"] == "READBACK_10MS_FAST_FAIL")
        add("never_claim_motion_stable", r["can_claim_motion_stable"] is False)
        add("ship_verdict_unchanged", r["ship_verdict_unchanged"] == "NOT_SHIPPABLE")

        # 负对照 1：抹空源码 → 全红
        empty = td / "empty"
        empty.mkdir()
        add("neg_empty_source_red", judge(empty, str(startup))["verdict"] != "DEADLINE_BUDGET_OK")

        # 负对照 2：readback 10→20 → 组合关系红 + 证据匹配红
        t2 = td / "case2"
        mk_src(t2, readback=20)
        r2 = judge(t2 / "duck-control/src", str(startup))
        add("neg_readback_20_red",
            any(c["name"] == "readback_half_of_telemetry" and c["status"] == "FAIL"
                for c in r2["checks"]) and
            any(c["name"] == "startup_elapsed_matches_readback" and c["status"] == "FAIL"
                for c in r2["checks"]))

        # 负对照 3：层级倒置 IMU 200 > holding 80 → hierarchy 红
        t3 = td / "case3"
        mk_src(t3, imu=200)
        r3 = judge(t3 / "duck-control/src", str(startup))
        add("neg_hierarchy_inverted_red",
            any(c["name"] == "budget_hierarchy" and c["status"] == "FAIL" for c in r3["checks"]))

        # 负对照 4：真证据 elapsed 改成 22ms（慢响应）→ 快速失败判据红
        slow = mk_startup(td, median_ms=22.0)
        r4 = judge(src, str(slow))
        add("neg_slow_response_red",
            any(c["name"] == "startup_fast_fail_not_slow" and c["status"] == "FAIL"
                for c in r4["checks"]))

        # 缺证据 → UNVERIFIED，不造绿
        r5 = judge(src, str(td / "nope.json"))
        add("missing_evidence_unverified", r5["verdict"] == "UNVERIFIED")

    n = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n, len(checks)))
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--src-root", default=str(SRC_DEFAULT), help="duck-control/src 目录")
    ap.add_argument("--startup", default=str(STARTUP_DEFAULT), help="startup-error JSON")
    ap.add_argument("--out", help="写证据 JSON")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()

    r = judge(Path(a.src_root), a.startup)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json:
        print(text)
    else:
        print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d startup=%s can_claim_motion_stable=%s" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"],
               r["conclusions"]["startup_reg40_timeout"], r["can_claim_motion_stable"]))
        for c in r["checks"]:
            if c["status"] in ("FAIL", "UNVERIFIED"):
                print("  %s %s %s" % (c["status"], c["name"], c["detail"][:110]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
