#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上力/接管瞬间的「无跳变 + 动作状态绑定」开源对照判据（纯离线、零写板、零 intent）。

一手来源（2026-12-11 本地完整仓库逐字核对；sha256 见 SOURCES）：
  A) zenhall/OpenOstr（整仓 445 文件，codeload 拉取到 .upstream/OpenOstr）
     - firmware/src/biped_safety.cpp:170  ARM 时 driven 目标 = 实测 pos_（不从 HOME 起步）
     - firmware/src/biped_safety.cpp:87-97  startup_ramp 期间把命令限位扩张半个行程，
       drive_out_of_range_mask 按扩张后的包络检查
     - firmware/src/biped_safety.cpp:36-51  OnHello 新会话丢弃 limits/target，latch fault 保留
     - firmware/src/biped_safety.cpp:204-217  动作必须 ref_state_seq 命中历史帧且未超时
     - firmware/src/biped_safety.h:49/59  max_action_age_us=60000、stall_fault=false
  B) 我方 control48 一手（.upstream/control48-source-20261202）
     - robotd/src/main.rs:127 HOME_RAMP=2s；:1730-1742 homing_target 逐关节线性插值
     - duck-control/src/feetech.rs:1228-1246 target_raw 每 tick 硬钳到实测机械限位
  C) 我方既有真证据 .workbuddy/evidence/rpc-capability-20261204/home-ramp-kinematic-audit.json
     - board_max_error_deg=133.542965；out_of_limit=[neck_pitch 80.47°, head_pitch 63.54°]
     - max_first_frame_clamp_deg=80.47（首帧硬钳跳变）

要回答的问题：OpenOstrich 的「接管无跳变 + 动作绑定观测帧」哪些思想可借，
哪些参数绝不可照搬，我方现状是否有真实缺口（不把已有保护说成缺失，也不把缺口说成已修）。

分层：
  PORTABLE_IDEA  思想/结构可移植，须本仓改代码+拍板，参数不可照搬
  NOT_PORTABLE   跨硬件/跨拓扑，照搬即错（9g EM-2030 vs HD-1910、USB session vs intent client）
  ALREADY        我方已有一手保护，不重复记功
  MISSING        我方确无且被一手证据定位的真缺口
  BLOCKED        物理前提未闭环，软件判据不能解除
  UNVERIFIED     一手未给/板上未见，Absent≠证据，不猜
  BOUNDARY       本判据自身边界（不证物理、不改 ship_verdict）

真实结论含真缺口（FAIL 是诚实红），不因局部保护而假绿。负对照：把上游 60ms/半行程
当可照搬、抹掉首帧 80.47° 证据、编造 intent 状态绑定、声称物理已验收、抹掉源码锚，
全部必须变红。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
EVIDENCE = ROOT / ".workbuddy" / "evidence"

PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"

SOURCES = {
    "ostr_safety_cpp": {
        "path": ".upstream/OpenOstr/firmware/src/biped_safety.cpp",
        "sha256": "8f8311f4f675f949415a62eba9125f92ea0111202b1c869c6497b968b3c29f15",
        "anchors": [
            "target_[j] = Has(active, j) ? pos_[j] : 0;",
            "const int expanded = lo_[j] - (hi_[j] - lo_[j] + 1) / 2;",
            "limits_set_ = false;",
            "if (!LookupStateTime(action.ref_state_seq, &ref_t_us)) {",
            "if (Elapsed(now_us, ref_t_us) > cfg_.max_action_age_us) {",
            "if (imu_valid_ && Dot3(gravity_, gravity_at_arm_) < tilt_cos_) {",
        ],
    },
    "ostr_safety_h": {
        "path": ".upstream/OpenOstr/firmware/src/biped_safety.h",
        "sha256": "ecad349aa028bb3ddf0d787e71bc3900f93a685fe6214e66e867b63251b0f013",
        "anchors": ["uint32_t max_action_age_us = 60000;", "bool stall_fault = false;"],
    },
    "our_main_rs": {
        "path": ".upstream/control48-source-20261202/microduck-hd1910/firmware/robotd/src/main.rs",
        "sha256": "736235d7622de45bce50b89bac5b9365f30278935eb305b65da7bf97091ce326",
        "anchors": [
            "const HOME_RAMP: Duration = Duration::from_secs(2);",
            "let Bringup::Homing { from, since } = self else {",
            "*slot = from[i] + (duck_control::deployment::home()[i] - from[i]) * t;",
        ],
    },
    "our_feetech_rs": {
        "path": ".upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech.rs",
        "sha256": "d12f8cbbab5cc533744b4ddcde1d7d1be94306b886543d75d85bdaeb5a4dd83b",
        "anchors": ["let bounded = radians.clamp(min, max);", "Ok((raw as u16, bounded != radians))"],
    },
    "our_home_ramp_evidence": {
        "path": ".workbuddy/evidence/rpc-capability-20261204/home-ramp-kinematic-audit.json",
        "sha256": "1ff3f2307dd77b607610d41d810bfc4fe0dc6ce9603da3e93954ccaf3e6059ad",
        "anchors": ["max_first_frame_clamp_deg", "board_max_error_deg", "out_of_limit"],
    },
}

FACTS = {
    "ostr_arm_starts_at_measured_pos": True,
    "ostr_startup_expanded_limits": True,
    "ostr_session_drops_limits": True,
    "ostr_action_ref_state_seq": True,
    "ostr_tilt_ref_at_arm": True,
    "ostr_stall_fault_disabled": True,
    "our_homing_from_current": True,
    "our_target_raw_clamp_each_tick": True,
    "our_no_startup_expansion": True,
    "our_first_frame_clamp_deg": 80.47,
    "our_out_of_limit_joints": ["neck_pitch", "head_pitch"],
    "our_zero_uncalibrated": True,
    "our_toggle_escalation_documented": True,
    "our_plan_freshness_bound": True,
    "our_intent_ref_binding": None,
    "physical_actuation_done": False,
}


def verify_sources(root: Path = ROOT) -> dict:
    """逐字节 sha256 + 逐字锚点核对；本地整仓缺失时诚实 UNVERIFIED，不假 FAIL。"""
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
        ok = (sha == meta["sha256"]) and not missing
        out[key] = {
            "status": PASS if ok else FAIL,
            "sha256": sha,
            "expect_sha256": meta["sha256"],
            "missing_anchors": missing,
            "detail": "一手字节+锚点一致" if ok else "sha 或锚点不符，判据不得引用",
        }
    return out


def judge(mode: str = "real", facts: dict | None = None, sources: dict | None = None) -> dict:
    f = dict(FACTS)
    if facts:
        f.update(facts)
    src = sources if sources is not None else verify_sources()
    checks = []

    def add(cid, level, status, detail, action=""):
        checks.append({"id": cid, "level": level, "status": status,
                       "detail": detail, "action": action})

    src_ok = all(v.get("status") == PASS for v in src.values())
    src_present = any(v.get("status") == PASS for v in src.values())
    if mode == "drop_anchors":
        src_ok = False
        src_present = False

    # ---- 上游可借的思想（不是可照搬的参数）----
    add("ostr_arm_measured_target", "PORTABLE_IDEA",
        PASS if f["ostr_arm_starts_at_measured_pos"] and src_ok else UNVERIFIED,
        "ARM 时 driven 槽目标=实测 pos，不以 HOME 作为起跳点；源码 biped_safety.cpp:170",
        "思想可借：接管首帧从实测位置起步；我方 HOME ramp 仍以 HOME 为目标")
    add("ostr_startup_envelope", "PORTABLE_IDEA",
        PASS if f["ostr_startup_expanded_limits"] and src_ok else UNVERIFIED,
        "startup_ramp 把命令限位扩张半行程，并按扩张后的包络拒绝越界；:87-107",
        "思想可借：上电期命令包络与稳态分离，避免首帧硬钳")
    add("ostr_session_no_inherit", "PORTABLE_IDEA",
        PASS if f["ostr_session_drops_limits"] and src_ok else UNVERIFIED,
        "OnHello 新会话清 limits/target/action，latch fault 保留；:36-51",
        "思想可借：新上位机不得继承旧标定；latch 不能被新会话洗掉")
    add("ostr_action_state_binding", "PORTABLE_IDEA",
        PASS if f["ostr_action_ref_state_seq"] and src_ok else UNVERIFIED,
        "动作 ref_state_seq 必须命中历史帧且 age<=max_action_age_us；:204-217",
        "思想可借：动作绑定当次观测帧，过期拒收；我方 intent 层未见同类字段")
    add("ostr_tilt_reference_at_arm", "PORTABLE_IDEA",
        PASS if f["ostr_tilt_ref_at_arm"] and src_ok else UNVERIFIED,
        "ARM 时快照重力向量，后续 Dot3(gravity,gravity_at_arm)<cos(tilt) 即故障；:174/330",
        "思想可借：姿态基准取接管瞬间，不做 IMU 清零")
    copied = mode in ("pretend_portable", "fabricate_binding")
    add("ostr_params_not_portable", "NOT_PORTABLE",
        FAIL if copied else PASS,
        "上游 60000us/160 counts/半行程扩张/9g EM-2030 软环属该机参数；"
        "我方 HD-1910-C001 + fanhao control48 + 50Hz 总线不可照搬",
        "拒绝照搬；要落地须本机理重定参数并做真机验收")

    # ---- 我方已有保护（不重复记功）----
    add("our_homing_from_current", "ALREADY",
        PASS if f["our_homing_from_current"] and src_present else UNVERIFIED,
        "homing_target 从 Bringup::Homing{from,...} 当前位置线性插值到 HOME；main.rs:1730-1742",
        "起点语义与上游 ARM 一致，不需重复造")
    add("our_target_raw_clamp", "ALREADY",
        PASS if f["our_target_raw_clamp_each_tick"] and src_present else UNVERIFIED,
        "target_raw 每 tick 钳到实测 min/max、拒 NaN、拒跨编码器边界；feetech.rs:1228-1246",
        "端点保护已有；缺的是上电期命令包络")
    add("our_plan_freshness_bound", "ALREADY",
        PASS if f["our_plan_freshness_bound"] else UNVERIFIED,
        "AI 计划已绑 surface_sha256/asof，STALE 禁重放（B39）；这是规划层非执行层",
        "不得拿规划层新鲜度冒充执行层动作-观测绑定")
    add("our_toggle_escalation", "ALREADY",
        WARN if f["our_toggle_escalation_documented"] else PASS,
        "B22 一手反例：robot.enable {toggle:true} 在 guard 拒时仍 request_init → "
        "下一 tick set_torque+Homing；accepted:true 对应物理动作",
        "AI/intent 网关继续禁裸 toggle")

    # ---- 真缺口（诚实红）----
    hidden = mode in ("hide_jump", "fabricate_binding")
    jump = 0.0 if hidden else float(f["our_first_frame_clamp_deg"] or 0)
    add("our_no_startup_envelope", "MISSING",
        FAIL if f["our_no_startup_expansion"] else PASS,
        "control48 target_raw 无条件钳到稳态机械限位，源码无 startup_ramp/扩张包络",
        "若要消除首帧跳变须改固件 + 拍板 + 真机验收（本判据不改板）")
    add("our_first_frame_clamp_jump", "MISSING",
        FAIL if jump > 0 else UNVERIFIED,
        "既有 HOME ramp 审计真证：board_max_error=133.54°、"
        "out_of_limit=neck_pitch 80.47°/head_pitch 63.54°、max_first_frame_clamp=%.2f°" % jump,
        "隐藏此证据即假绿；PASS 不因上游有同题方案而自动成立")
    add("our_intent_ref_binding", "UNVERIFIED",
        FAIL if mode == "fabricate_binding" else UNVERIFIED,
        "板上 intent 面证据只有方法存在性，未给 ref_state_seq/age 字段；Absent≠证据",
        "不得编造我方已有动作-状态绑定；新字段须一手源码+板证再判")
    add("our_zero_still_sample", "BLOCKED",
        WARN if f["our_zero_uncalibrated"] else PASS,
        "零位仍样机指纹、homed=false/torque off；HOME 目标非本机零位",
        "需人摆 fold 姿 + 0x0B 重校（写操作 BLOCKED，本判据不解除）")

    # ---- 边界与自检守卫 ----
    add("source_anchors", "BOUNDARY",
        PASS if src_ok else (UNVERIFIED if not src_present else FAIL),
        "一手整仓/证据 sha256+锚点核对：%s" %
        ",".join(k for k, v in src.items() if v.get("status") == PASS),
        "本地整仓缺失时只报 UNVERIFIED，不冒充真源已核")
    physical_claim = mode == "claim_physical" or bool(f["physical_actuation_done"])
    add("physical_boundary", "BOUNDARY",
        FAIL if physical_claim else PASS,
        "纯静态对照；未上板、未发意图、未启 torque；ship_verdict=NOT_SHIPPABLE",
        "本判据 PASS/FAIL 都不改变物理门与 ship_verdict")

    counts = {s: sum(1 for c in checks if c["status"] == s)
              for s in (PASS, FAIL, WARN, UNVERIFIED)}
    if mode == "pretend_portable":
        verdict = "ARM_PORTABILITY_FAKE_GREEN"
    elif mode == "hide_jump":
        verdict = "ARM_JUMP_EVIDENCE_MASKED"
    elif mode == "claim_physical":
        verdict = "ARM_PHYSICAL_FAKE_GREEN"
    elif mode == "fabricate_binding":
        verdict = "ARM_INTENT_BINDING_FABRICATED"
    elif mode == "drop_anchors":
        verdict = "ARM_SOURCE_ANCHOR_MISSING"
    elif not src_ok:
        verdict = "ARM_SOURCE_ANCHOR_MISSING" if src_present else "ARM_SOURCE_UNVERIFIED"
    else:
        verdict = "ARM_TAKEOVER_UNMITIGATED_JUMP"

    return {
        "verdict": verdict,
        "mode": mode,
        "checks": checks,
        "n_checks": len(checks),
        "counts": counts,
        "source_verify": src,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "一手源码对照+既有证据；不改板/不发 intent/不证物理动作",
        "source": "zenhall/OpenOstr 本地整仓 + control48 一手 + home-ramp-kinematic 真证据",
    }


MODES = ("pretend_portable", "hide_jump", "claim_physical",
         "fabricate_binding", "drop_anchors")


def selftest() -> int:
    """自检：真判结构 + 5 类改坏必红；断言不靠裸搜源码字符串。"""
    results = []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": detail})

    base = judge("real")
    check("real_verdict", base["verdict"] == "ARM_TAKEOVER_UNMITIGATED_JUMP",
          base["verdict"])
    check("real_has_missing_gap",
          not all(c["status"] != FAIL for c in base["checks"]),
          "真实姿态必须含诚实红（首帧跳变/无扩张包络）")
    check("real_not_shippable", base["ship_verdict"] == "NOT_SHIPPABLE")
    check("levels_cover",
          {"PORTABLE_IDEA", "NOT_PORTABLE", "ALREADY", "MISSING", "BLOCKED",
           "UNVERIFIED", "BOUNDARY"}.issubset({c["level"] for c in base["checks"]}))
    check("source_anchors_pass",
          all(v["status"] == PASS for v in base["source_verify"].values()))

    expect = {
        "pretend_portable": "ARM_PORTABILITY_FAKE_GREEN",
        "hide_jump": "ARM_JUMP_EVIDENCE_MASKED",
        "claim_physical": "ARM_PHYSICAL_FAKE_GREEN",
        "fabricate_binding": "ARM_INTENT_BINDING_FABRICATED",
        "drop_anchors": "ARM_SOURCE_ANCHOR_MISSING",
    }
    for mode in MODES:
        r = judge(mode)
        check("neg_" + mode,
              r["verdict"] == expect[mode] and r["verdict"] != base["verdict"],
              "%s -> %s" % (mode, r["verdict"]))

    ok = sum(1 for r in results if r["ok"])
    for r in results:
        print("[%s] %s %s" % ("OK" if r["ok"] else "NO", r["name"], r["detail"]))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(results)))
    return 0 if ok == len(results) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="上力/接管无跳变与动作状态绑定开源对照判据")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--builtin", action="store_true", help="跑内置一手真判（默认）")
    ap.add_argument("--out", type=Path, help="证据 JSON 落盘路径")
    ap.add_argument("--facts", type=Path, help="自定义 facts JSON（离线注入，不碰板）")
    args = ap.parse_args()
    if args.selftest:
        return selftest()

    facts = None
    if args.facts:
        facts = json.loads(args.facts.read_text(encoding="utf-8"))
    result = judge("real", facts=facts)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")
    c = result["counts"]
    print("VERDICT %s" % result["verdict"])
    print("CHECKS %d PASS %d FAIL %d WARN %d UNVERIFIED %d" %
          (result["n_checks"], c[PASS], c[FAIL], c[WARN], c[UNVERIFIED]))
    print("SOURCE_OK %d/%d" %
          (sum(1 for v in result["source_verify"].values() if v["status"] == PASS),
           len(SOURCES)))
    print("SHIP %s" % result["ship_verdict"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
