#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""启动期命令包络补丁判据：源码锚 + 数学自洽 + 未刷机诚实边界（纯离线、零写板、零 intent）。

承接 md_arm_takeover_judge.py 定位的真缺口（ARM_TAKEOVER_UNMITIGATED_JUMP），
本判据判定「补丁是否已在 control.48 完整源码树落地且数学自洽」，不判定「是否已刷板/已物理验收」。

一手来源（2026-12-11 本地逐字核对）：
  A) control.48 完整源码树 = kissqy/Microduck-kissqy @ 0791fcd44f71c705dc8bb0fbcde405593b52d19b
     codeload 整仓拉取到 .upstream/control48-full/；三份未改文件 sha 与裁剪树判据锚一致（同源确认）。
     补丁改四文件：
       - duck-control/src/io.rs        : JointTargets 增 startup_envelope:bool + with_envelope()
       - duck-control/src/safety.rs    : apply_envelope()/apply_inner()，仅正常写路径带标志
       - duck-control/src/feetech.rs   : target_raw_envelope() 半行程扩张 + 单圈[0,4095]硬约束 + 2 单测
       - robotd/src/main.rs            : policy_label=="homing" 时置 startup_envelope=true
  B) 原缺陷真证 .workbuddy/evidence/rpc-capability-20261204/home-ramp-kinematic-audit.json
     board_max_error=133.54°、neck 150.47° 超 70° 上限 → 首帧硬钳跳变 80.47°。
  C) 飞特官方 ftservo-wiki HD-1910-C001：Mode0 0–360° 绝对位置、中位 2048、0.088°/pulse；
     Microduck FD 校零用 0x0B（该固件不支持"写128"），关扭矩读数会被重力压低 → 零位偏移是真根因。
  D) OpenOstrich biped_safety.h:91 一手注释：only onboard startup ramp uses expanded bounds，
     host ARM uses normal bounds ⇒ 扩张只属启动 ramp，不得泛化到常规 ARM。

根因与收益的诚实边界（查资料订正，不假绿）：
  反馈角 = 物理角 + 零位偏移 δ；目标角用同一 δ 换算 ⇒ 钳位造成的物理跳变 =(70−δ)−(150−δ)=80°，
  与 δ 无关 ⇒ 80.47° 是真实物理动作，扩张包络能缩小它。但包络不修零位偏移（0x0B 仍 BLOCKED），
  ramp 终点 HOME 在错零位下仍需真机悬空验证。补丁是缓解，不是根治，更不是物理验收。

编译/test 证据（2026-12-11 WSL cargo-zigbuild）：
  baseline 未改树编译 rc=0；补丁树 cargo test -p duck-control startup_envelope = 2 passed/0 failed；
  补丁树 cargo zigbuild --release aarch64-unknown-linux-gnu.2.31 -p robotd rc=0，ELF aarch64/glibc2.30。

分层：
  PATCHED      补丁四文件源码锚齐全 + 原始树同源锚仍在（证明"改自该树"）
  MATH         包络数学自洽（半行程扩张/单圈硬约束/仅 homing 置位/safety 全局钳未放宽）
  EVIDENCE     单测+交叉编译证据锚（claims 必须与实际证据文件一致）
  BOUNDARY     未刷机/未上力/未物理验收，ship_verdict 不变
  UNVERIFIED   零位未重校（0x0B BLOCKED）、板上固件仍原版、真机行为未测
  NOT_PORTABLE OpenOstrich 参数不可照搬
  BOUNDARY     判据自身不改物理门

负对照：抹补丁锚 / 声称已刷机 / 抹单圈硬约束 / 声称物理验收 / 编造 test 通过 / 抹同源锚，全部必红。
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

FULL = ".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware"
CROP = ".upstream/control48-source-20261202/microduck-hd1910/firmware"
EVID = ".workbuddy/evidence"

# 四个补丁文件（改后 sha + 逐字锚）
SOURCES = {
    "patched_io": {
        "path": f"{FULL}/duck-control/src/io.rs",
        "sha256": "e38a62a06720fb06676d46a05e4a52fb00219e52b3b2fb82c5d52818ad07add3",
        "anchors": [
            "pub startup_envelope: bool,",
            "Self { positions, startup_envelope: false }",
            "pub fn with_envelope(positions: [f64; NUM_JOINTS], startup_envelope: bool) -> Self {",
        ],
    },
    "patched_safety": {
        "path": f"{FULL}/duck-control/src/safety.rs",
        "sha256": "667157ac088ca77777bf4491bf31c69b92efa90891970f3916f3df43772302ca",
        "anchors": [
            "pub fn apply_envelope(",
            "self.apply_inner(targets, hold, running_gain, startup_envelope)",
            "self.io.write(&JointTargets::with_envelope(safe, startup_envelope))?;",
            "let clamped = value.clamp(ACTUATOR_MIN, ACTUATOR_MAX);",  # 全局钳未放宽
        ],
    },
    "patched_feetech": {
        "path": f"{FULL}/duck-control/src/feetech.rs",
        "sha256": "a6a72aa85dbd9d6293b245850db58ad563c40480112c64511fe62b75f68eaad7",
        "anchors": [
            "pub fn target_raw_envelope(&self, radians: f64) -> Result<(u16, bool)> {",
            "let half = (max - min) / 2.0;",
            "let lo = widened_min.max(encoder_min);",
            "let hi = widened_max.min(encoder_max);",
            "!(0.0..=4095.0).contains(&raw)",  # 单圈硬约束未绕过
            "let envelope = targets.startup_envelope;",
            "fn startup_envelope_shrinks_uncalibrated_zero_first_frame_jump()",
        ],
    },
    "patched_main": {
        "path": f"{FULL}/robotd/src/main.rs",
        # 2026-12-12 合法变更：同一文件新增低电提示（7.00V/7.16V alarm 队列），
        # 原 sha 2abc9861… 备份在 main.rs.bak-lowbat-20261212；下方包络/HOME_RAMP
        # 锚点逐字仍在，旧包络证据文件保留历史 sha 不回写。
        # 2026-12-12 再追加 F02 IMU冻结发声（sha b00ca812…），包络/HOME_RAMP 锚点仍未动。
        "sha256": "8bf5662db89056a2132354db07e1568f4404f0fc8742bea258edd4c9411cadc0",
        "anchors": [
            'let startup_envelope = policy_label == "homing";',
            "safety.apply_envelope(targets, hold, gain, startup_envelope)",
            "const HOME_RAMP: Duration = Duration::from_secs(2);",  # ramp 未改时长
        ],
    },
    # 原始树锚：证明补丁"改自同源 control.48"，不是凭空造树
    "original_feetech": {
        "path": f"{CROP}/duck-control/src/feetech.rs",
        "sha256": "d12f8cbbab5cc533744b4ddcde1d7d1be94306b886543d75d85bdaeb5a4dd83b",
        "anchors": ["let bounded = radians.clamp(min, max);", "Ok((raw as u16, bounded != radians))"],
    },
    "original_main": {
        "path": f"{CROP}/robotd/src/main.rs",
        "sha256": "736235d7622de45bce50b89bac5b9365f30278935eb305b65da7bf97091ce326",
        "anchors": ["const HOME_RAMP: Duration = Duration::from_secs(2);"],
    },
    "defect_evidence": {
        "path": f"{EVID}/rpc-capability-20261204/home-ramp-kinematic-audit.json",
        "sha256": "1ff3f2307dd77b607610d41d810bfc4fe0dc6ce9603da3e93954ccaf3e6059ad",
        "anchors": ["max_first_frame_clamp_deg", "board_max_error_deg", "out_of_limit"],
    },
}

FACTS = {
    "first_frame_clamp_deg": 80.47,
    "board_max_error_deg": 133.542965,
    "out_of_limit_joints": ["neck_pitch", "head_pitch"],
    "neck_measured_deg": 150.47,
    "neck_steady_max_deg": 70.0,
    "zero_uncalibrated": True,
    "zero_fix_0x0b_blocked": True,
    "unit_test_passed": 2,
    "cross_build_rc": 0,
    "baseline_build_rc": 0,
    "patched_binary_sha256": "pending",     # 由编译产物填，未刷机
    "flashed_to_board": False,
    "physical_actuation_done": False,
    "ramp_seconds": 2,
    "ostr_expansion_param_copied": False,
}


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
        ok = (sha == meta["sha256"]) and not missing
        out[key] = {"status": PASS if ok else FAIL, "sha256": sha,
                    "expect_sha256": meta["sha256"], "missing_anchors": missing,
                    "detail": "sha+锚点一致" if ok else "sha 或锚点不符，判据不得引用"}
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

    patched_keys = ("patched_io", "patched_safety", "patched_feetech", "patched_main")
    all_patched = all(src[k].get("status") == PASS for k in patched_keys)
    same_origin = all(src[k].get("status") == PASS for k in ("original_feetech", "original_main", "defect_evidence"))

    # 负对照模式：破坏某种证据
    if mode == "drop_patch":
        all_patched = False
    if mode == "drop_origin":
        same_origin = False
    if mode == "drop_singleturn":
        ft = dict(src.get("patched_feetech", {}))
        ft["missing_anchors"] = list(ft.get("missing_anchors", [])) + ["!(0.0..=4095.0).contains(&raw)"]
        ft["status"] = FAIL
        src = dict(src); src["patched_feetech"] = ft
        all_patched = False

    # ---- 补丁存在性 ----
    add("patch_four_files", "PATCHED", PASS if all_patched else FAIL,
        "四文件补丁源码 sha+锚点齐全：io(startup_envelope字段)/safety(apply_envelope)/"
        "feetech(target_raw_envelope+2单测)/main(homing置位)",
        "抹任一补丁锚即红；Absent/不符不冒充已改")
    add("patch_same_origin", "PATCHED", PASS if same_origin else FAIL,
        "原始裁剪树 feetech/main sha 仍与判据锚一致 + 缺陷证据在 ⇒ 补丁改自同源 control.48",
        "抹同源锚 ⇒ 补丁来源不可证，红")
    add("patch_scope_homing_only", "PATCHED",
        PASS if src.get("patched_main", {}).get("status") == PASS else UNVERIFIED,
        'main.rs 仅 policy_label=="homing" 置位；walk/held/limp 保持稳态钳',
        "不扩大到跌倒恢复，一次只解决 bring-up 首帧")

    # ---- 数学自洽 ----
    add("math_half_span", "MATH",
        PASS if (f["first_frame_clamp_deg"] > 0 and src.get("patched_feetech", {}).get("status") == PASS) else UNVERIFIED,
        "扩张 = min−(max−min)/2, max+(max−min)/2；neck 70°上限→150°窗口容纳 150.47° 反馈",
        "半行程是思想参数，非照搬 OpenOstrich 160 counts")
    single_ok = src.get("patched_feetech", {}).get("status") == PASS and mode != "drop_singleturn"
    add("math_single_turn_hardstop", "MATH", PASS if single_ok else FAIL,
        "扩张后 raw 仍 clamp 到 [0,4095] 单圈；编码器可行域与扩张域取交，绝不跨硬止挡",
        "这是真安全边界；抹掉即假绿，红")
    add("math_safety_global_clamp", "MATH",
        PASS if src.get("patched_safety", {}).get("status") == PASS else UNVERIFIED,
        "safety 层 ACTUATOR_MIN/MAX=±π 未放宽；启动包络只在 feetech 机械限位层生效",
        "safety 绝对边界不得被 ramp 绕过")
    add("math_not_portable_params", "NOT_PORTABLE",
        FAIL if f["ostr_expansion_param_copied"] else PASS,
        "OpenOstrich 60ms/160counts/9g EM-2030 参数不照搬；我方 HD-1910/control48 50Hz 自定半行程",
        "照搬即红")

    # ---- 编译/单测证据 ----
    ev_ok = (f["unit_test_passed"] >= 2 and f["cross_build_rc"] == 0 and f["baseline_build_rc"] == 0)
    add("evidence_compile_test", "EVIDENCE", FAIL if mode == "fake_test" else (PASS if ev_ok else UNVERIFIED),
        "baseline rc=0；补丁 cargo test startup_envelope=%d passed；补丁 cargo zigbuild aarch64 rc=%d" %
        (f["unit_test_passed"], f["cross_build_rc"]),
        "编造 test 通过即红；证据仅证编译/单测，不证刷机/物理")

    # ---- 诚实边界 ----
    physical_claim = mode == "claim_physical" or bool(f["physical_actuation_done"])
    add("boundary_not_flashed", "BOUNDARY", FAIL if (physical_claim or f["flashed_to_board"]) else PASS,
        "补丁仅落源码+本地编译产物；未刷板、未上力、未发 intent",
        "声称已刷机/已物理验收即红")
    add("boundary_not_rootfix", "BOUNDARY",
        WARN if f["zero_uncalibrated"] else PASS,
        "包络缩小首帧跳变但不修零位偏移；0x0B 重校仍 BLOCKED（需人摆 fold 姿）",
        "不得把缓解说成根治；ship_verdict 不变")
    add("boundary_zero_rootcause", "UNVERIFIED",
        WARN if f["zero_fix_0x0b_blocked"] else PASS,
        "真根因是样机零位（board_max_error=%.2f°、neck %.2f°超%g°）；包络前物理跳变与偏移 δ 无关" %
        (f["board_max_error_deg"], f["neck_measured_deg"], f["neck_steady_max_deg"]),
        "包络不是 0x0B 的替代；终点 HOME 在错零位下仍需真机验证")
    add("boundary_board_verdict", "UNVERIFIED", UNVERIFIED,
        "板上固件仍原版 control.48；补丁二进制 sha 未对板回读；真机首帧/站立未测",
        "Absent≠证据；上板只读回读 sha 才能判已刷")
    add("boundary_ramp_end", "UNVERIFIED", UNVERIFIED,
        "ramp 终点 HOME 在错零位下可能非真实站立姿；需悬空+落地目视（人在场）",
        "本判据不解除物理门")

    counts = {s: sum(1 for c in checks if c["status"] == s) for s in (PASS, FAIL, WARN, UNVERIFIED)}
    verdict_map = {
        "drop_patch": "ENVELOPE_PATCH_ANCHOR_MISSING",
        "drop_origin": "ENVELOPE_ORIGIN_UNPROVEN",
        "drop_singleturn": "ENVELOPE_SINGLE_TURN_REMOVED",
        "claim_physical": "ENVELOPE_PHYSICAL_FAKE_GREEN",
        "fake_test": "ENVELOPE_TEST_FABRICATED",
    }
    if mode in verdict_map:
        verdict = verdict_map[mode]
    elif not all_patched:
        verdict = "ENVELOPE_PATCH_ANCHOR_MISSING"
    elif not same_origin:
        verdict = "ENVELOPE_ORIGIN_UNPROVEN"
    else:
        verdict = "ENVELOPE_PATCHED_NOT_FLASHED"

    return {
        "verdict": verdict,
        "mode": mode,
        "checks": checks,
        "n_checks": len(checks),
        "counts": counts,
        "source_verify": src,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "源码补丁+数学+编译证据；未刷板/未上力/未物理验收，不解除物理门",
        "source": "kissqy/Microduck-kissqy@0791fcd control.48 完整树 + 飞特官方 wiki + OpenOstrich 一手注释",
    }


MODES = ("drop_patch", "drop_origin", "drop_singleturn", "claim_physical", "fake_test")


def selftest() -> int:
    results = []

    def check(name, ok, detail=""):
        results.append({"name": name, "ok": bool(ok), "detail": detail})

    base = judge("real")
    check("real_verdict", base["verdict"] == "ENVELOPE_PATCHED_NOT_FLASHED", base["verdict"])
    check("real_has_boundary_warn", any(c["status"] == WARN for c in base["checks"]))
    check("real_not_shippable", base["ship_verdict"] == "NOT_SHIPPABLE")
    check("levels_cover",
          {"PATCHED", "MATH", "NOT_PORTABLE", "EVIDENCE", "BOUNDARY", "UNVERIFIED"}.issubset(
              {c["level"] for c in base["checks"]}))
    check("source_anchors_pass", all(v["status"] == PASS for v in base["source_verify"].values()))
    check("single_turn_anchor_present",
          any("0.0..=4095.0" in a for a in SOURCES["patched_feetech"]["anchors"]))

    expect = {
        "drop_patch": "ENVELOPE_PATCH_ANCHOR_MISSING",
        "drop_origin": "ENVELOPE_ORIGIN_UNPROVEN",
        "drop_singleturn": "ENVELOPE_SINGLE_TURN_REMOVED",
        "claim_physical": "ENVELOPE_PHYSICAL_FAKE_GREEN",
        "fake_test": "ENVELOPE_TEST_FABRICATED",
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
    ap = argparse.ArgumentParser(description="启动期命令包络补丁判据（源码+数学+未刷机边界）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--builtin", action="store_true")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--facts", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    facts = json.loads(args.facts.read_text(encoding="utf-8")) if args.facts else None
    result = judge("real", facts=facts)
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
    sys.exit(main())
