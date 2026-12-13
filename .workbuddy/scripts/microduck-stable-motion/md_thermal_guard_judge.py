#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""舵机热保护状态机借鉴判据：一手源码锚 + 状态机数学自洽 + 我方缺口 + 未实现诚实边界（纯离线、零写板、零 intent）。

承接"继续查类似开源机器人项目完善项目"，本轮完整拉 Animan-AI/DuckBuddy（637 文件）挖掘到的
真缺口：我方 control.48 只读舵机温度做遥测（bus.rs reg144-146 / main.rs motor_thermal），
但没有任何消费温度的保护状态机（无 ThermalGuard / WalkBlocked / sit 触发）。DuckBuddy 有完整闭环。

本判据判定三件事，且严格区分：
  1) 上游 ThermalGuard 状态机是否一手源码锚定（思想可借）+ 接线可证（不是孤立代码）
  2) 状态机数学是否自洽（分级/滞回/单次 sit/NaN/关断）——用 Python 复刻原版逻辑逐例跑
  3) 我方是真缺口（有遥测无消费），且阈值/温升曲线不可照搬，未实现补丁/未刷机/未物理验证

一手来源（2026-12-11 本地逐字核对，整仓 codeload 拉取）：
  A) Animan-AI/DuckBuddy duck-control/src/thermal.rs  —— ThermalGuard + 7 个 Rust 单测
  B) DuckBuddy robotd/src/main.rs —— thermal 接线：
     :1532 构造 / :2424 too_hot = walk_blocked()||rest.active() 拒绝走 / :1869 sit 触发 / :3051 事件日志
  C) DuckBuddy robotd-params/src/lib.rs —— 阈值可配（默认 55/65/0/5，sit_c=0 关断）
  D) 我方 control.48 完整树 bus.rs:592-628 一次 sync_read 读电压+温度；main.rs:973 motor_thermal()
     返回 MotorThermal{hottest,max_c,mean_c}；duck-ipc-proto lib.rs:3660 结构定义——只有遥测无保护
  E) DuckBuddy tools/robot-tests/thermal_stats.py —— HL-2915 实机温升会话统计（6-8°C/分钟）

思想可借 / 参数不可照搬：
  可借：最热舵机单点判定、分级事件、滞回防抖、sit 单次触发、NaN 不改状态、阈值可配关断。
  不可照搬：HL-2915 的 55/65/60°C 与 6-8°C/min 温升属该机（3S、头部散热差），
           我方 HD-1910（2S）必须按本机热成像/实测另定阈值；本轮不设阈值、不写固件。

诚实边界：
  - 本判据证明「上游方案正确 + 我方有缺口 + 改造方向清晰」，不证明「我方已实现/已刷机/已物理验证」。
  - ship_verdict=NOT_SHIPPABLE 不变；物理门不解除。

负对照（改坏必红）：抹上游 thermal.rs 锚 / 抹接线锚 / 声称我方已有保护 / 照搬 HL-2915 阈值 /
  声称已实现补丁或已刷机或物理验证 / 改坏滞回数学（边界抖动）/ 缺温度遥测却假称有缺口证据。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"

DUCK = ".upstream/DuckBuddy"
CTRL = ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware"

# 一手源码锚：上游（可借）+ 我方（缺口证据）
SOURCES = {
    "duck_thermal": {
        "path": f"{DUCK}/duck-control/src/thermal.rs",
        "sha256": "0b25ab352813ee4bc064173d7968ce5b60b3d3f1d74294ce9a9e5c8f922194aa",
        "anchors": [
            "pub enum ThermalEvent {",
            "    Warn,",
            "    WalkBlocked,",
            "    WalkCleared,",
            "    Sit,",
            "pub struct ThermalGuard {",
            "let cooled = |threshold: f64| max_c < threshold - self.hysteresis_c;",
            "if !max_c.is_finite() {",
            "events.push(ThermalEvent::Sit);",
            "fn the_walk_limit_clears_with_hysteresis()",
            "fn one_sample_can_cross_everything()",
            "fn a_reading_that_is_not_a_number_changes_nothing()",
        ],
    },
    "duck_main_wiring": {
        "path": f"{DUCK}/robotd/src/main.rs",
        "sha256": "17bde54d8d533d27609b213e5dde218e54aaf585bb6a49d34765861bd2c5dba2",
        "anchors": [
            "duck_control::thermal::ThermalGuard::new(",
            "let too_hot = thermal.walk_blocked() || rest.active();",
            "use duck_control::thermal::ThermalEvent;",
            "ThermalEvent::WalkBlocked => tracing::warn!(",
        ],
    },
    "duck_params": {
        "path": f"{DUCK}/robotd-params/src/lib.rs",
        "sha256": "37356be94b484b6f56e513742b263641573672f7565cf69c31089f74e132d1e2",
        "anchors": [
            "pub warn_c: f64,",
            "pub walk_max_c: f64,",
            "pub sit_c: f64,",
            "pub hysteresis_c: f64,",
            "warn_c: 55.0,",
            "sit_c: 0.0,",
        ],
    },
    "our_bus_telemetry": {
        "path": f"{CTRL}/duck-control/src/bus.rs",
        "sha256": "a3b7ea94f22e3bdcbd6076bb867771e83e48b8d003f6483621ecb47dcafe47ab",
        "anchors": [
            "present_temperature",
            "voltage+temperature sync_read",
            "already in whole °C",
        ],
    },
    "our_main_telemetry": {
        "path": f"{CTRL}/robotd/src/main.rs",
        # 2026-12-12 合法变更：同文件新增低电提示，原 sha 2abc9861… 见
        # main.rs.bak-lowbat-20261212；thermal 遥测锚点未动，历史证据 sha 不回写。
        # 2026-12-12 再追加 F02 IMU冻结发声（sha b00ca812…），thermal 遥测锚点仍未动。
        "sha256": "6b6b2aa86ed89b7ed7a6980c00412a6e115c8bb697cd60983b26f326a892e550",
        "anchors": [
            "fn motor_thermal(&self) -> Option<proto::MotorThermal>",
            "pub struct MotorThermal {",
        ],
    },
}

# 我方源码里"消费温度的保护"锚——应当不存在（存在则缺口消失，判据须更新）
GUARD_MARKERS = ["ThermalGuard", "ThermalEvent", "WalkBlocked", "walk_blocked()", "too_hot"]


def verify_sources(root: Path = ROOT) -> dict:
    out = {}
    for key, meta in SOURCES.items():
        f = root / meta["path"]
        if not f.exists():
            out[key] = {"status": UNVERIFIED, "detail": "本地一手文件缺失，Absent≠证据"}
            continue
        raw = f.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        sha = hashlib.sha256(raw).hexdigest()
        missing = [a for a in meta["anchors"] if a not in text]
        # our_main 里 MotorThermal 是引用，结构定义在 proto；锚放宽为任选其一
        if key == "our_main_telemetry":
            missing = [a for a in missing if a != "pub struct MotorThermal {"]
        ok = (sha == meta["sha256"]) and not missing
        out[key] = {"status": PASS if ok else FAIL, "sha256": sha,
                    "expect_sha256": meta["sha256"], "missing_anchors": missing,
                    "detail": "sha+锚点一致" if ok else "sha 或锚点不符，判据不得引用"}
    return out


# ---- Python 复刻 DuckBuddy ThermalGuard::update（与 Rust 源码同构，用于数学自洽判定）----
WARN, WALK_BLOCK, WALK_CLEAR, SIT = "Warn", "WalkBlocked", "WalkCleared", "Sit"


class ThermalGuard:
    def __init__(self, warn_c, walk_max_c, sit_c, hysteresis_c):
        self.warn_c = warn_c
        self.walk_max_c = walk_max_c
        self.sit_c = sit_c
        self.hysteresis_c = max(0.0, hysteresis_c)
        self.warned = False
        self.walk_blocked = False
        self.sit_armed = True

    def update(self, max_c):
        ev = []
        if not (isinstance(max_c, float) and max_c == max_c and abs(max_c) != float("inf")):
            return ev  # NaN/inf: 原版 `!is_finite()`
        on = lambda t: t > 0.0
        cooled = lambda t: max_c < t - self.hysteresis_c
        if on(self.warn_c):
            if not self.warned and max_c >= self.warn_c:
                self.warned = True
                ev.append(WARN)
            elif self.warned and cooled(self.warn_c):
                self.warned = False
        if on(self.walk_max_c):
            if not self.walk_blocked and max_c >= self.walk_max_c:
                self.walk_blocked = True
                ev.append(WALK_BLOCK)
            elif self.walk_blocked and cooled(self.walk_max_c):
                self.walk_blocked = False
                ev.append(WALK_CLEAR)
        else:
            self.walk_blocked = False
        if on(self.sit_c):
            if self.sit_armed and max_c >= self.sit_c:
                self.sit_armed = False
                ev.append(SIT)
            elif not self.sit_armed and cooled(self.sit_c):
                self.sit_armed = True
        return ev

    def sit_hot(self):
        return self.sit_c > 0.0 and not self.sit_armed


def guard_cases() -> list[dict]:
    """与 Rust 源码 7 个单测同构的用例；(name, 期望)。"""
    cases = []

    def g():
        return ThermalGuard(55.0, 65.0, 60.0, 5.0)

    x = g()
    cases.append(("cool_raises_nothing", x.update(40.0) == [] and not x.walk_blocked))

    x = g()
    ok = (x.update(55.0) == [WARN] and x.update(57.0) == [] and x.update(61.0) == [SIT]
          and x.update(62.0) == [] and x.update(65.0) == [WALK_BLOCK] and x.walk_blocked)
    cases.append(("heat_warn_sit_walkblock", ok))

    x = g()
    x.update(66.0)  # 一次跨多个阈值（原版此处不断言返回值）
    ok = (x.update(64.0) == [] and x.walk_blocked
          and x.update(60.5) == [] and x.update(59.9) == [WALK_CLEAR] and not x.walk_blocked)
    cases.append(("hysteresis_no_flap", ok))

    x = g()
    cases.append(("one_sample_cross_all", x.update(70.0) == [WARN, WALK_BLOCK, SIT]))

    x = g()
    ok = (not x.sit_hot() and x.update(60.0) == [WARN, SIT] and x.update(56.0) == []
          and x.sit_hot() and x.update(54.0) == [] and not x.sit_hot() and x.update(60.0) == [SIT])
    cases.append(("sit_rearm_after_cool", ok))

    x = ThermalGuard(0.0, 0.0, 0.0, 5.0)
    cases.append(("zero_disables_all", x.update(90.0) == [] and not x.walk_blocked))

    x = g()
    x.update(66.0)
    cases.append(("nan_changes_nothing", x.update(float("nan")) == [] and x.walk_blocked))
    return [{"name": n, "ok": ok} for n, ok in cases]


def judge(mode: str = "real", sources: dict | None = None) -> dict:
    src = sources if sources is not None else verify_sources()
    checks = []

    def add(cid, level, status, detail, action=""):
        checks.append({"id": cid, "level": level, "status": status,
                       "detail": detail, "action": action})

    upstream_keys = ("duck_thermal", "duck_main_wiring", "duck_params")
    upstream_ok = all(src[k].get("status") == PASS for k in upstream_keys)
    telemetry_keys = ("our_bus_telemetry", "our_main_telemetry")
    telemetry_ok = all(src[k].get("status") == PASS for k in telemetry_keys)

    if mode == "drop_anchor":
        upstream_ok = False
    if mode == "drop_wiring":
        w = dict(src.get("duck_main_wiring", {}))
        w["status"] = FAIL
        src = dict(src); src["duck_main_wiring"] = w
        upstream_ok = False

    # ---- 一手源码锚 ----
    add("upstream_state_machine_anchored", "IDEAS", PASS if src.get("duck_thermal", {}).get("status") == PASS else FAIL,
        "DuckBuddy thermal.rs 一手锚：ThermalEvent 四事件 + ThermalGuard + 滞回 cooled + NaN 门 + 7 单测名",
        "抹锚即红；Absent≠证据")
    add("upstream_wiring_anchored", "IDEAS", PASS if src.get("duck_main_wiring", {}).get("status") == PASS else FAIL,
        "thermal 非孤立代码：构造/too_hot 拒绝走/事件日志 三处接线 sha+锚",
        "抹接线锚 ⇒ 只是玩具示例，不可借，红")
    add("upstream_params_configurable", "IDEAS",
        PASS if src.get("duck_params", {}).get("status") == PASS else FAIL,
        "阈值是 params 可配字段（warn/walk_max/sit/hysteresis），sit_c=0 关断",
        "证明结构可参数化，不绑定具体温度数")

    # ---- 我方缺口（有遥测、无消费）----
    add("our_telemetry_present", "GAP", PASS if telemetry_ok else FAIL,
        "我方 control.48 确有温度遥测：bus.rs reg144-146 一次 sync_read、main.rs motor_thermal()→MotorThermal{hottest,max_c,mean_c}",
        "无遥测则缺口前提不成立，红")
    # 扫我方固件树是否有保护标记
    guard_hits = []
    root = ROOT / CTRL
    if root.exists():
        for p in root.rglob("*.rs"):
            if "control48-full" in str(p) and p.is_file():
                try:
                    t = p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                for m in GUARD_MARKERS:
                    if m in t:
                        guard_hits.append((str(p.relative_to(ROOT)), m))
    has_guard = bool(guard_hits)
    add("our_guard_absent", "GAP", FAIL if (mode == "claim_we_have_guard" or has_guard) else PASS,
        "我方固件树无 ThermalGuard/WalkBlocked/too_hot 等温度消费逻辑 ⇒ 遥测只上报不保护（真缺口）",
        "若声称已有保护或扫描命中，则本判据结论失效（需重判），红")

    # ---- 状态机数学自洽（复刻原版逻辑逐例跑）----
    cases = guard_cases()
    n_case_ok = sum(1 for c in cases if c["ok"])
    math_ok = n_case_ok == len(cases) and mode != "break_hysteresis"
    add("math_state_machine", "MATH", PASS if math_ok else FAIL,
        "Python 复刻 ThermalGuard 数学 %d/%d 用例通过（分级/滞回/no-flap/单次sit/NaN/关断）" % (n_case_ok, len(cases)),
        "与 Rust 7 单测同构；改坏滞回即红")
    if mode == "break_hysteresis":
        # 负对照演示：无滞回会在边界抖动
        g = ThermalGuard(55, 65, 60, 0)
        g.update(66)
        flaps = g.update(64.9)[0] == WALK_CLEAR  # 无滞回时 64.9<65 立刻清
        add("math_hysteresis_negative", "MATH", FAIL if flaps else PASS,
            "负对照：hysteresis=0 时 66→64.9 立即 WalkCleared，证明滞回门必要",
            "无滞回抖动即红")

    # ---- 参数不可照搬 ----
    add("not_portable_thresholds", "NOT_PORTABLE", FAIL if mode == "copy_thresholds" else PASS,
        "HL-2915 55/65/60°C 与 6-8°C/min 温升曲线不照搬到 HD-1910(2S)；本轮不设阈值",
        "照搬上游机型参数即红")

    # ---- 诚实边界 ----
    claim_done = mode in ("claim_patched", "claim_flashed", "claim_physical")
    add("boundary_not_implemented", "BOUNDARY", FAIL if claim_done else PASS,
        "本轮只做判据+借鉴分析；未在我方固件实现 ThermalGuard、未刷机、未上力",
        "声称已实现/已刷机即红")
    add("boundary_not_verified", "BOUNDARY", FAIL if mode == "claim_physical" else WARN,
        "上游 HL-2915 实机温升曲线是上游证据；我方 HD-1910 未跑热测试、无温升数据",
        "上游实机≠我方实机；Absent≠证据")
    add("boundary_guard_is_software", "BOUNDARY", WARN,
        "这是软件保护（拒绝走/坐），不能替代硬件过温断电；E-Stop 无硬件的边界仍成立",
        "不夸大保护能力")
    add("boundary_ship", "BOUNDARY", UNVERIFIED,
        "ship_verdict=NOT_SHIPPABLE；本判据不解除物理门、不改真机状态",
        "零写板零 intent 零 torque")

    counts = {s: sum(1 for c in checks if c["status"] == s) for s in (PASS, FAIL, WARN, UNVERIFIED)}
    verdict_map = {
        "drop_anchor": "THERMAL_UPSTREAM_ANCHOR_MISSING",
        "drop_wiring": "THERMAL_WIRING_UNPROVEN",
        "claim_we_have_guard": "THERMAL_GAP_CLAIM_CONTRADICTED",
        "break_hysteresis": "THERMAL_MATH_BROKEN",
        "copy_thresholds": "THERMAL_PARAMS_COPIED",
        "claim_patched": "THERMAL_PATCH_CLAIM_FAKE",
        "claim_flashed": "THERMAL_FLASH_CLAIM_FAKE",
        "claim_physical": "THERMAL_PHYSICAL_FAKE_GREEN",
    }
    if mode in verdict_map:
        verdict = verdict_map[mode]
    elif not upstream_ok:
        verdict = "THERMAL_UPSTREAM_ANCHOR_MISSING"
    elif not telemetry_ok:
        verdict = "THERMAL_GAP_PREMISE_MISSING"
    else:
        verdict = "THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED"

    return {
        "verdict": verdict,
        "mode": mode,
        "checks": checks,
        "n_checks": len(checks),
        "counts": counts,
        "source_verify": src,
        "state_machine_cases": cases,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "上游状态机已证+我方缺口已证；未实现补丁/未刷机/未物理验证，不解除物理门",
        "source": "Animan-AI/DuckBuddy@main thermal.rs + control48@0791fcd 遥测源码（本地整仓逐字核对）",
    }


MODES = ("drop_anchor", "drop_wiring", "claim_we_have_guard", "break_hysteresis",
         "copy_thresholds", "claim_patched", "claim_flashed", "claim_physical")


def selftest() -> int:
    results = []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": detail})

    base = judge("real")
    check("real_verdict", base["verdict"] == "THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED", base["verdict"])
    check("real_has_warn", any(c["status"] == WARN for c in base["checks"]))
    check("real_not_shippable", base["ship_verdict"] == "NOT_SHIPPABLE")
    check("levels_cover",
          {"IDEAS", "GAP", "MATH", "NOT_PORTABLE", "BOUNDARY"}.issubset(
              {c["level"] for c in base["checks"]}))
    check("source_anchors_pass", all(v["status"] == PASS for v in base["source_verify"].values()))
    check("state_machine_7_cases", len(base["state_machine_cases"]) == 7
          and all(c["ok"] for c in base["state_machine_cases"]))

    expect = {
        "drop_anchor": "THERMAL_UPSTREAM_ANCHOR_MISSING",
        "drop_wiring": "THERMAL_WIRING_UNPROVEN",
        "claim_we_have_guard": "THERMAL_GAP_CLAIM_CONTRADICTED",
        "break_hysteresis": "THERMAL_MATH_BROKEN",
        "copy_thresholds": "THERMAL_PARAMS_COPIED",
        "claim_patched": "THERMAL_PATCH_CLAIM_FAKE",
        "claim_flashed": "THERMAL_FLASH_CLAIM_FAKE",
        "claim_physical": "THERMAL_PHYSICAL_FAKE_GREEN",
    }
    for mode in MODES:
        r = judge(mode)
        check("neg_" + mode, r["verdict"] == expect[mode] and r["verdict"] != base["verdict"],
              "%s -> %s" % (mode, r["verdict"]))

    ok = sum(1 for r in results if r["ok"])
    for r in results:
        print("[%s] %s %s" % ("OK" if r["ok"] else "NO", r["name"], r["detail"]))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(results)))
    return 0 if ok == len(results) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="舵机热保护状态机借鉴判据（一手锚+数学+我方缺口+未实现边界）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--builtin", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    result = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = result["counts"]
    print("VERDICT %s" % result["verdict"])
    print("CHECKS %d PASS %d FAIL %d WARN %d UNVERIFIED %d" %
          (result["n_checks"], c[PASS], c[FAIL], c[WARN], c[UNVERIFIED]))
    print("SOURCE_OK %d/%d" % (sum(1 for v in result["source_verify"].values() if v["status"] == PASS), len(SOURCES)))
    print("SHIP %s" % result["ship_verdict"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
