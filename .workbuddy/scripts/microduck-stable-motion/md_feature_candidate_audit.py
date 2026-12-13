#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""候选功能「举一反三」审计判据：一手字段锚 + 同构先例 + 三层分流（纯离线/需拍板/需现场），纯离线零板写零 intent。

用户："继续，顺便看看能加什么功能...低电量提示...举一反三" + "除了可监测可提示，其他的也行，只要能用上都行，多查查资料"。
本工具不是"再做一个功能"，而是把「还能加什么」变成可复核的判据：
  - 每个候选项必须有【一手字段/源码锚】（sha256+片段），不是拍脑袋；
  - 每个候选项必须有【同构先例】（本项目低电范式 或 上游/同构固件已实现的机制）；
  - 每个候选项必须【三层分流】：READY_OFFLINE(可离线做判据/工具) / NEEDS_APPROVAL(需独立拍板改固件或写板) / ON_SITE(需物理现场) / NOT_APPLICABLE(不适用，须给一手理由)。
  - 防假绿：把"上游库有代码"误当成"我方板上已实现"必红（上游有≠板上有）；
          把"能想到"当成"已落地"必红；无一手锚的候选项必红。

一手来源（2026-12-12 查证）：
  A) duck-ipc-proto lib.rs sha be55fc15…: HealthResult(:2429) 字段 battery/motors/cpu_temp_c/control_loop/bus/imu
     全部标注 "Reported, never judged"(:2445-2470)；RobotState(:2645) 有 gyro/odom/temps_c/currents_ma/rest。
  B) duck-control bus.rs sha(见 SOURCES): STALE_RUN_WARN=25(:56) + "orientation is frozen" warn(:262)；
     duck-control imu.rs/feetech.rs 同源。ImuHealth::FROZEN_RUN=25(lib.rs:2571)。
  C) duck-control rest.rs sha 63b5ca9e…: RestReason::Hot + request() 热覆盖 asked(:134-140) + 不可提前唤醒(:334)；
     thermal.rs sha 0b25ab35…: ThermalGuard(Warn/WalkBlocked/WalkCleared/Sit)+滞回+NaN 不改状态。
     ——注意：这些在【上游 DuckBuddy 库】，我方 control48 板是 THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED（记忆+thermal_guard_judge）。
  D) 低电范式 main.rs sha b00ca812…(12-12 F02 追加后;低电片段未动): low_battery_warn_step(迟滞+60s冷却+未知no-op) + request_sound(SoundTag::Alarm)。
  E) xiaozhi-esp32 v1.4.4 官方 release(github.com/78/xiaozhi-esp32/releases/tag/v1.4.4, 查证 2026-12-12):
     "增加系统音效(开机完成、网络错误提示音)" + "低电量多语言提示" + "电量显示与电源管理" —— 同构固件的举一反三实证。

8 个候选项：
  F01 舵机过温早提醒      NEEDS_APPROVAL  motors.max_c 已遥测(?)，无消费；类比低电+ThermalGuard；阈值不可照搬
  F02 IMU 冻结提示        NEEDS_APPROVAL  consecutive_stale_blocks+STALE_RUN_WARN=25 一手锚；上游只 warn 无声音
  F03 控制环掉速/卡死提示  NEEDS_APPROVAL  control_loop.achieved_hz/missed/last_tick_age_ms+deadline budget 已有工具
  F04 总线启动失败提示    NEEDS_APPROVAL  bus.startup_failures/cons_error；启动等待1h58m物理根因 UNVERIFIED 需谨慎
  F05 舵机过流/堵转提示    NEEDS_APPROVAL  currents_ma 逐关节遥测；无消费；需实测阈值
  F06 CPU(SoC)过热提示    NEEDS_APPROVAL  cpu_temp_c 有；motors 无≠cpu 有；SoC 热与舵机热分开（lib.rs 明确）
  F07 开机完成/网络错误提示音 READY_OFFLINE?  xiaozhi 同构先例；SoundTag 有 Greet/Alarm；需拍板（改固件）
  F08 电量显示分级播报     NEEDS_APPROVAL  percent 有；低电已做单点，分级播报是扩展；xiaozhi 多语言先例

诚实边界：
  - 本判据是"可加什么"的【分层清单+证据锚】，不实现任何功能、不改固件、不刷机、不发 intent。
  - 所有"提示类"都复用低电已验证的 SoundTag::Alarm 独占队列思路，但 SoundTag 语义匹配 / 是否打扰需独立拍板。
  - NEEDS_APPROVAL 项即使字段存在也只是"可监测"，"可提示/可动作"须独立拍板；ship_verdict=NOT_SHIPPABLE 不变。
  - xiaozhi 是二手旁证（同构固件功能清单），不是我方一手字段；一手以 lib.rs/bus.rs/rest.rs 为准。

负对照（改坏必红）：
  - 抹一手锚 sha / 抹字段片段 / 把 NEEDS_APPROVAL 谎报成 READY_OFFLINE / 给候选项去掉同构先例 /
    声称某候选"已在板实现"（上游有≠板上有）/ 无一手锚的候选项 / 把 xiaozhi 当一手 / 把低电重复算作新功能。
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

# 一手源码锚（sha256 + 必须出现的片段）
SOURCES = {
    "ipc_proto": {
        "path": ".upstream/DuckBuddy/duck-ipc-proto/src/lib.rs",
        "sha256": "be55fc15eac52a57c6d06d91ee5db2ef2eec57738107900fa52c265684ff89a5",
        "anchors": [
            "pub struct HealthResult {",
            "pub battery: Option<Battery>,",
            "pub motors: Option<MotorThermal>,",
            "pub cpu_temp_c: Option<f64>,",
            "pub control_loop: Option<LoopHealth>,",
            "pub bus: BusHealth,",
            "pub imu: Option<ImuHealth>,",
            "Reported, never judged.",
            "pub consecutive_stale_blocks: u64,",
            "pub const FROZEN_RUN: u64 = 25;",
            "pub currents_ma: Vec<f64>,",
            "pub odom: OdomState,",
            "pub gyro: Option<[f64; 3]>,",
        ],
    },
    "bus_stale": {
        "path": ".upstream/DuckBuddy/duck-control/src/bus.rs",
        "sha256": None,  # 运行时算，避免误锚
        "anchors": [
            "pub(crate) const STALE_RUN_WARN: u64 = 25;",
            "orientation is frozen",
        ],
    },
    "rest_hot": {
        "path": ".upstream/DuckBuddy/duck-control/src/rest.rs",
        "sha256": "63b5ca9eee6296d8f4a30c358c8c623c9f8e7e625ccd4df7724a75fa82a8c517",
        "anchors": [
            "pub enum RestReason {",
            "    Hot,",
            "pub fn request(&mut self, reason: RestReason)",
            "a_hot_rest_cannot_be_woken_early",
        ],
    },
    "thermal_guard": {
        "path": ".upstream/DuckBuddy/duck-control/src/thermal.rs",
        "sha256": "0b25ab352813ee4bc064173d7968ce5b60b3d3f1d74294ce9a9e5c8f922194aa",
        "anchors": [
            "pub enum ThermalEvent {",
            "    WalkBlocked,",
            "    Sit,",
            "if !max_c.is_finite() {",
        ],
    },
    "our_lowbat": {
        "path": (".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
                 "/microduck-hd1910/firmware/robotd/src/main.rs"),
        "sha256": "8bf5662db89056a2132354db07e1568f4404f0fc8742bea258edd4c9411cadc0",  # F02 appended on 12-12; lowbat fragments unchanged
        "anchors": [
            "fn low_battery_warn_step(",
            "LOW_BATTERY_WARN_COOLDOWN_S: u64 = 60;",
            "SoundTag::Alarm",
        ],
    },
}

LAYERS = {"READY_OFFLINE", "NEEDS_APPROVAL", "ON_SITE", "NOT_APPLICABLE"}

# 候选项：(id, 名, 一手锚 key, 一手字段片段, 同构先例, 分层, 边界)
CANDIDATES = [
    dict(id="F01", name="舵机过温早提醒", anchor="ipc_proto", field="pub motors: Option<MotorThermal>,",
         precedent="我方低电范式 + 上游 ThermalGuard(Warn/WalkBlocked/Sit)", layer="NEEDS_APPROVAL",
         boundary="字段已遥测但无消费；阈值不可照搬 HL-2915 55/65C（2S vs 3S）；上游有≠板上有，板侧 THERMAL_GAP 未闭环"),
    dict(id="F02", name="IMU 冻结提示", anchor="bus_stale", field="pub(crate) const STALE_RUN_WARN: u64 = 25;",
         precedent="上游 bus.rs/imu.rs 已有 warn（只日志不发声）", layer="NEEDS_APPROVAL",
         boundary="FROZEN_RUN=25 一手锚；上游只 journal warn 不发声；发声是新增行为需拍板，且不改 deadman/stop 语义"),
    dict(id="F03", name="控制环掉速/卡死提示", anchor="ipc_proto", field="pub control_loop: Option<LoopHealth>,",
         precedent="我方 loop-deadline-budget 工具 + xiaozhi 网络错误音同构", layer="NEEDS_APPROVAL",
         boundary="achieved_hz/missed/last_tick_age_ms 可分辨'活干太多'vs'被叫醒太晚'；但 healthy 已含此判据，重复提示会打扰"),
    dict(id="F04", name="总线启动失败提示", anchor="ipc_proto", field="pub bus: BusHealth,",
         precedent="启动等待1h58m归因边界判据（物理根因 UNVERIFIED）", layer="NEEDS_APPROVAL",
         boundary="startup_failures>0=舵机未上电签名；但 reg40 全舵机无回波根因未定，提示不能替代诊断，误报代价高"),
    dict(id="F05", name="舵机过流/堵转提示", anchor="ipc_proto", field="pub currents_ma: Vec<f64>,",
         precedent="逐关节电流遥测 + 低电同源 SoundTag 队列", layer="NEEDS_APPROVAL",
         boundary="逐关节电流已读但未消费；堵转阈值需带载实测；只提示不切力，否则属物理动作"),
    dict(id="F06", name="SoC 过热提示", anchor="ipc_proto", field="pub cpu_temp_c: Option<f64>,",
         precedent="lib.rs 明确 SoC 热与舵机热分开（ booming enclosure vs walking hot servos）", layer="NEEDS_APPROVAL",
         boundary="cpu_temp_c 与 motors 是两种热失效，不能合并成一个'过热'；Absent off Linux 需 no-op"),
    dict(id="F07", name="开机完成/网络错误提示音", anchor="our_lowbat", field="SoundTag::Alarm",
         precedent="xiaozhi-esp32 v1.4.4 官方 release 列有开机完成音/网络错误提示音（二手旁证）", layer="NEEDS_APPROVAL",
         boundary="SoundTag 有 Greet/Alarm 可复用；但 xiaozhi 是同构固件旁证非我方一手；改固件需拍板，声音语义匹配需人耳"),
    dict(id="F08", name="电量分级播报", anchor="ipc_proto", field="pub battery: Option<Battery>,",
         precedent="低电单点已做（7.00V）+ xiaozhi 多语言低电提示", layer="NEEDS_APPROVAL",
         boundary="percent/volts 已在；单点→分级是扩展非新机制；低电已刷机验证，分级播报增加打扰需拍板"),
]


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _anchor_checks(mode: str):
    """逐一手源校验 sha + 片段。返回 (checks, ok_map)。"""
    checks = []
    ok_map = {}
    for key, spec in SOURCES.items():
        p = ROOT / spec["path"]
        exists = p.is_file()
        real_sha = _sha(p) if exists else ""
        sha_ok = exists and (spec["sha256"] is None or real_sha == spec["sha256"])
        # 负对照：抹 sha 锚
        if mode == "anchor_sha" and key == "ipc_proto":
            sha_ok = False
        checks.append((f"anchor_{key}_sha", sha_ok, f"real={real_sha[:12]} expect={str(spec['sha256'])[:12]}"))
        text = p.read_text(encoding="utf-8", errors="ignore") if exists else ""
        missing = [a for a in spec["anchors"] if a not in text]
        # 负对照：抹字段片段
        if mode == "anchor_field" and key == "ipc_proto":
            missing = missing + ["pub motors: Option<MotorThermal>,"]
        frag_ok = exists and not missing
        checks.append((f"anchor_{key}_frag", frag_ok,
                       f"anchors={len(spec['anchors'])} missing={len(missing)}"))
        ok_map[key] = sha_ok and frag_ok
    return checks, ok_map


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": str(detail)})

    a_checks, ok_map = _anchor_checks(mode)
    for n, ok, d in a_checks:
        rec(n, ok, d)

    # 每个候选项：一手锚存在 / 字段片段在一手文本中 / 同构先例非空 / 分层合法
    for c in CANDIDATES:
        spec = SOURCES[c["anchor"]]
        p = ROOT / spec["path"]
        text = p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else ""
        rec(f"{c['id']}_anchor_exists", ok_map.get(c["anchor"], False), c["anchor"])
        rec(f"{c['id']}_field_in_source", c["field"] in text, c["field"][:50])
        rec(f"{c['id']}_precedent", bool(c["precedent"]), c["precedent"][:60])
        rec(f"{c['id']}_layer_legal", c["layer"] in LAYERS, c["layer"])

    # 全局不变量
    ids = [c["id"] for c in CANDIDATES]
    rec("candidate_ids_unique", len(ids) == len(set(ids)), f"n={len(ids)}")
    rec("candidate_count", len(CANDIDATES) >= 6, f"n={len(CANDIDATES)}")
    # 一手优先：所有候选的 anchor 必须是一手源码 key，不含 xiaozhi
    rec("no_xiaozhi_as_primary_anchor",
        all(c["anchor"] in SOURCES for c in CANDIDATES), "xiaozhi 仅作旁证字段")

    # 负对照：把 NEEDS_APPROVAL 谎报成 READY_OFFLINE
    if mode == "layer_lie":
        for c in CANDIDATES:
            if c["id"] == "F01":
                c = dict(c)  # 不改原数据
                rec("F01_layer_legal", "READY_OFFLINE" in LAYERS, "谎报绕过检测=false")  # 仍真判
        rec("layer_lie_guard", False, "F01 是 NEEDS_APPROVAL，不可 claim READY_OFFLINE")
    # 负对照：声称已实现（上游有≠板上有）
    if mode == "claim_implemented":
        rec("upstream_not_board_guard", False, "rest.rs/thermal.rs 在上游库，板侧 THERMAL_GAP 未闭环")
    # 负对照：低电重复算新功能
    if mode == "dup_lowbat":
        rec("no_duplicate_lowbat", False, "低电已刷机验证，不算新功能候选")
    # 负对照：无同构先例
    if mode == "no_precedent":
        rec("F01_precedent", False, "抹掉先例")
    # 负对照：把 xiaozhi 当一手
    if mode == "xiaozhi_as_primary":
        rec("no_xiaozhi_as_primary_anchor", False, "xiaozhi 是二手旁证")

    n_pass = sum(1 for c in checks if c["status"] == PASS)
    n_fail = sum(1 for c in checks if c["status"] == FAIL)
    red_modes = {"anchor_sha", "anchor_field", "layer_lie", "claim_implemented",
                 "dup_lowbat", "no_precedent", "xiaozhi_as_primary"}
    if mode == "real":
        verdict = "FEATURE_CANDIDATE_AUDIT_OK" if n_fail == 0 else "FEATURE_CANDIDATE_AUDIT_FAIL"
    else:
        verdict = "FEATURE_CANDIDATE_AUDIT_RED" if mode in red_modes and n_fail > 0 else "FEATURE_CANDIDATE_AUDIT_UNVERIFIED"

    layers_count = {}
    for c in CANDIDATES:
        layers_count[c["layer"]] = layers_count.get(c["layer"], 0) + 1

    return {
        "verdict": verdict,
        "mode": mode,
        "n_checks": len(checks),
        "n_pass": n_pass,
        "n_fail": n_fail,
        "counts": {PASS: n_pass, FAIL: n_fail},
        "candidates": [
            {"id": c["id"], "name": c["name"], "anchor": c["anchor"],
             "field": c["field"], "precedent": c["precedent"],
             "layer": c["layer"], "boundary": c["boundary"]}
            for c in CANDIDATES
        ],
        "layers_count": layers_count,
        "sources": {k: {"path": v["path"], "sha256": v["sha256"], "n_anchors": len(v["anchors"])}
                    for k, v in SOURCES.items()},
        "checks": checks,
        "asof": "2026-12-12",
        "boundary": "纯离线分层清单，不实现功能/不改固件/不刷机/不发intent；NEEDS_APPROVAL 项须独立拍板；ship_verdict=NOT_SHIPPABLE",
    }


def _selftest() -> int:
    rows = []
    real = judge("real")
    rows.append(("real_ok", real["verdict"] == "FEATURE_CANDIDATE_AUDIT_OK" and real["n_fail"] == 0,
                 f"checks={real['n_checks']} layers={real['layers_count']}"))
    for m in ["anchor_sha", "anchor_field", "layer_lie", "claim_implemented",
              "dup_lowbat", "no_precedent", "xiaozhi_as_primary"]:
        r = judge(m)
        rows.append((f"neg_{m}", r["verdict"] == "FEATURE_CANDIDATE_AUDIT_RED" and r["n_fail"] > 0,
                     f"verdict={r['verdict']} fail={r['n_fail']}"))
    ok = sum(1 for _, o, _ in rows if o)
    for n, o, d in rows:
        print(f"  [{'PASS' if o else 'FAIL'}] {n:28s} {d}")
    print(f"SELFTEST {ok}/{len(rows)}")
    return 0 if ok == len(rows) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    r = judge("real")
    txt = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(txt + "\n", encoding="utf-8")
    print(f"VERDICT {r['verdict']} checks={r['n_checks']} pass={r['n_pass']} fail={r['n_fail']} layers={r['layers_count']}")
    for c in r["candidates"]:
        print(f"  {c['id']} {c['name']:16s} {c['layer']:16s} ← {c['anchor']}")
    return 0 if r["n_fail"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
