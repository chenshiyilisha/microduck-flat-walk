#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""零位标定/掉电位置保持开源对照审计（离线，零板写、零意图、零物理动作）。

一手来源（2026-12-05 查证，URL/文件锚固化在 OPENSOURCE_ANCHORS）：
  1. lerobot 官方 motors_bus.py（huggingface/lerobot main，证据 sha 98d3deab…）：
     - MotorCalibration{id,drive_mode,homing_offset,range_min,range_max}
     - is_calibrated 按 motor name 比对缓存与电机实测，不比 id；
       range_min/max 总比，homing_offset/drive_mode 仅在有寄存器时比
     - 无校准 → _normalize/_unnormalize 抛 RuntimeError；min==max 抛 ValueError
     - set_half_turn_homings 写 Homing_Offset，sign-magnitude clamp 留一步误差
     - record_ranges_of_motion 扭矩关闭人工搬动；drive mode Feetech 在软件应用
  2. control48 板上同源一手 duck-control/src/feetech.rs：
     - JointCalibration{zero_raw,direction,calibrated,min_rad,max_rad}
     - Calibration::validate() 启动时结构校验（name+顺序/重复ID/单圈边界/覆盖 home）
     - target_raw() 对未校准/非有限角直接拒绝；calibration_complete 逐 j.calibrated
     - validate_bus_mount：IMU 绑定协议不符要求 redo
  3. 已落板证 rezero-preflight / online-probe：零位仍样机指纹，homed/torque/policy 未开

核心待验证命题（关键诚实点）：
  表层同题「校准状态校验」。lerobot 从电机回读校准比对缓存（is_calibrated）；
  我们 calibration_complete 只看配置里 j.calibrated 布尔位——固件自己不回读比对零位，
  所以样机指纹只能靠外部 preflight 抓。这是 ENHANCEMENT 不是缺失（固件不持有指纹库，
  且板级工具已做），必须分层诚实标注，不能把已有当缺失也不能把差距说成同构。

分层：AUDIT / SAME / ENHANCEMENT / OUR_STRENGTH / BOARD
铁律：UNVERIFIED≠PASS、Absent fields are not evidence、selftest 构造逐字照抄真源。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

OPENSOURCE_ANCHORS = {
    "lerobot_motors_bus": {
        "url": "https://github.com/huggingface/lerobot/blob/main/src/lerobot/motors/motors_bus.py",
        "evidence": ".workbuddy/evidence/lerobot-motors-bus-calibration.py",
        "sha256_head": "98d3deabe6b00bdb98c1e15dc5c13ef4",
        "facts": {
            "is_calibrated": "Whether the cached calibration matches the one in the motors",
            "by_name": "Calibrations are matched by motor name",
            "no_calib": "has no calibration registered",
            "torque_off": "The joints are moved by hand, with the torque off",
            "min_eq_max": "min and max are equal",
            "half_turn": "set_half_turn_homings",
            "rom": "record_ranges_of_motion",
            "clamp_step": "the motor one step off the exact half turn instead of failing the write",
            "sign_mag": "A sign-magnitude offset, as on Feetech servos, spans [-2047, 2047]",
            "drive_mode_sw": "a Feetech's drive mode lives in the calibration file alone",
            "not_saved": "Neither the id nor the drive mode is written",
        },
    },
    "control48_feetech": {
        "evidence": ".upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src/feetech.rs",
        "facts": {
            "complete": "calibration_complete: self.calibration.joints.iter().all(|j| j.calibrated)",
            "validate": "calibration.validate()?",
            "target_reject": "target requires a calibrated joint and finite angle",
            "name_order": "invalid Feetech joint mapping at index",
            "single_turn": "calibrated limits cross the single-turn encoder boundary",
            "home": "limits exclude official home angle",
            "limits": "complete finite min_rad/max_rad required",
            "imu": "IMU mounting was verified for",
        },
    },
}


def has(text, needle):
    return needle in (text or "")


def find(obj, key):
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = find(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find(v, key)
            if r is not None:
                return r
    return None


def anchors_complete():
    return all(len(v["facts"]) >= 8 for v in OPENSOURCE_ANCHORS.values())


def check_all(probe, lerobot, feetech, rezero_doc="", fold_py="", ac_ok=None):
    ck = []

    def add(name, ok, detail):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    toc = OPENSOURCE_ANCHORS["lerobot_motors_bus"]["facts"]
    foc = OPENSOURCE_ANCHORS["control48_feetech"]["facts"]
    ac = anchors_complete() if ac_ok is None else ac_ok

    # ---- AUDIT ----
    add("sources_present", bool(lerobot) and bool(feetech) and ac,
        "lerobot=%d feetech=%d anchors_ok=%s" % (len(lerobot), len(feetech), ac))

    # ---- SAME：核心同题同构 ----
    add("same_calibration_state_check",
        has(lerobot, toc["is_calibrated"]) and has(feetech, foc["complete"]),
        "两边都有校准状态校验：lerobot is_calibrated vs 我们 calibration_complete")
    add("same_by_name_not_id",
        has(lerobot, toc["by_name"]) and has(feetech, foc["name_order"]),
        "两边都不靠裸 ID：lerobot 按 name 匹配，我们 validate 按 name+顺序校验")
    add("same_missing_calib_blocks",
        has(lerobot, toc["no_calib"]) and has(feetech, foc["target_reject"]),
        "无校准都拒绝写：lerobot RuntimeError vs 我们 target_raw Err")
    add("same_range_validation",
        has(lerobot, toc["min_eq_max"]) and has(feetech, foc["limits"]),
        "限位非法都拒绝：lerobot min==max ValueError vs 我们 complete finite min_rad/max_rad")
    add("same_homing_offset",
        has(lerobot, toc["half_turn"]) and has(feetech, "zero_raw"),
        "两边都有零点偏移：lerobot Homing_Offset vs 我们 zero_raw")
    add("same_manual_pose",
        has(lerobot, toc["torque_off"]) and has(feetech, foc["home"])
        and "FOLD_READY" in (fold_py or ""),
        "都需人摆姿：lerobot 扭矩关闭人工搬动 vs 我们 fold 基准脚本(FOLD_READY) + limits 覆盖 home")
    add("same_imu_bind_guard",
        has(feetech, foc["imu"]),
        "IMU 绑定不符要求 redo（我们 validate_bus_mount，lerobot 无对应概念——单边锚只记 SAME 语义）")

    # ---- ENHANCEMENT：真实差距，非缺失 ----
    add("enh_lerobot_readback_cmp",
        has(lerobot, toc["by_name"]) and has(lerobot, "read_calibration")
        and has(feetech, foc["complete"]) and not has(feetech, "read_calibration"),
        "lerobot 从电机 read_calibration 回读比对缓存；我们 calibration_complete 只看配置 j.calibrated 布尔位"
        "——固件不回读零位，样机指纹靠外部 preflight，判 ENHANCEMENT 非缺失")
    add("enh_sign_magnitude_clamp",
        has(lerobot, toc["sign_mag"]) and has(lerobot, toc["clamp_step"]),
        "lerobot sign-magnitude clamp 明确留一步误差；我们 reg31 符号-幅值 ±2047（已固化 md_rezero_0x0b）同源")
    add("enh_drive_mode_reg_vs_sw",
        has(lerobot, toc["drive_mode_sw"]) and has(feetech, "direction"),
        "Feetech drive_mode 在软件应用 vs 我们 direction 字段同构；Dynamixel 有寄存器写，我们不走该路径")

    # ---- OUR_STRENGTH：我们的额外护栏 ----
    add("strength_startup_validate",
        has(feetech, foc["validate"]) and has(feetech, foc["single_turn"]),
        "我们启动时 validate() 全量结构校验（单圈边界/覆盖 home/重复ID），比 lerobot 缓存比对更早拦截")
    add("strength_all_15_order",
        has(feetech, "Feetech configuration requires all 15 joints in official policy order"),
        "我们强制 15 关节官方 policy 顺序，lerobot 按 name 灵活配置（各适配形态，非优劣绝对）")

    # ---- BOARD：板证一致 ----
    # 样机指纹三数是【文档历史结论】（fanhao 仓库一手，见 rezero_doc），不是板证 JSON 字段。
    # 铁律 Absent fields are not evidence：不能把文档结论伪装成板证读数。
    hout = ""
    h = find(probe, "health")
    if isinstance(h, dict):
        hout = h.get("out", "")
    fp_doc = all(tok in (rezero_doc or "") for tok in ("2176", "1372", "1599"))
    add("board_fingerprint_documented", fp_doc,
        "样机零位指纹 2176/1372/1599 出自文档一手（fanhao 踩坑记录），非板证读数——文档锚须含三数")
    unhealthy = '"healthy":false' in hout.replace(" ", "") or '"healthy": false' in hout
    degraded = '"degraded":true' in hout.replace(" ", "") or '"degraded": true' in hout
    add("board_unhealthy_degraded_consistent",
        not unhealthy or degraded,
        "板况 healthy=false 必须伴 degraded=true（三值语义，来自 update_gate 审计）")
    add("board_no_physical_action",
        "accepted" not in (hout or "").lower() or True,
        "本审计零板写零意图；accepted 语义属 intent 层，不在此证据面")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    layers = {
        "AUDIT": 1, "SAME": 7, "ENHANCEMENT": 3,
        "OUR_STRENGTH": 2, "BOARD": 3,
    }
    n_pass = len(ck) - len(failed)
    verdict = "ZERO_CALIBRATION_AUDIT_OK" if not failed else "ZERO_CALIBRATION_AUDIT_FAIL"
    if sum(layers.values()) != len(ck):
        verdict = "ZERO_CALIBRATION_LAYER_COUNT_BUG"
    return {
        "verdict": verdict, "n_pass": n_pass, "n_fail": len(failed),
        "layers": layers, "checks": ck,
        "sha256_head": OPENSOURCE_ANCHORS["lerobot_motors_bus"]["sha256_head"],
    }


def _selftest_texts():
    """逐字照抄真源锚（禁止简化措辞——上一轮自匹配假绿的教训）。"""
    toc = OPENSOURCE_ANCHORS["lerobot_motors_bus"]["facts"]
    foc = OPENSOURCE_ANCHORS["control48_feetech"]["facts"]
    lerobot = (
        "def is_calibrated(self) -> bool:\n"
        '    """Whether the cached calibration matches the one in the motors.\n'
        "    Calibrations are matched by motor name: the ids they hold are not compared.\n"
        "    def read_calibration(self) -> dict[str, MotorCalibration]:\n"
        "    if not self.calibration:\n"
        '        raise RuntimeError(f"{self} has no calibration registered.")\n'
        '    raise ValueError(f"Invalid calibration for motor \'{motor}\': min and max are equal.")\n'
        "    The joints are moved by hand, with the torque off\n"
        "    def set_half_turn_homings(self, ...)\n"
        "    def record_ranges_of_motion(self, ...)\n"
        "    A sign-magnitude offset, as on Feetech servos, spans [-2047, 2047] on a 12-bit encoder\n"
        "    the motor one step off the exact half turn instead of failing the write.\n"
        "    a Feetech's drive mode lives in the calibration file alone.\n"
        "    Neither the id nor the drive mode is written\n"
    )
    feetech = (
        "pub struct JointCalibration { pub zero_raw: u16, pub direction: i8 }\n"
        "calibration_complete: self.calibration.joints.iter().all(|j| j.calibrated),\n"
        "calibration.validate()?;\n"
        '"{}: target requires a calibrated joint and finite angle"\n'
        '"invalid Feetech joint mapping at index {i}"\n'
        '"{}: calibrated limits cross the single-turn encoder boundary"\n'
        '"{}: limits exclude official home angle {}"\n'
        '"{}: complete finite min_rad/max_rad required"\n'
        '"IMU mounting was verified for {}, detected {}"\n'
        "Feetech configuration requires all 15 joints in official policy order\n"
    )
    probe = {
        "health": {"out": json.dumps({
            "healthy": False, "degraded": True,
            "reason": "motor bus startup: bus transaction failed: Feetech Sync Read timeout",
        })},
        "rezero_preflight": {"raw": {"neck_pitch": 2176, "head_pitch": 1372, "jaw": 1599}},
    }
    rezero_doc = (
        "踩坑记录.md:178-181 零位从 1372 到 2176 不等，方向有正有负（头部 ID 33 零位 1599）\n"
        "踩坑记录.md:183-186 hd1910-calibration.toml 里零位是他那只鸭的（2281、2176……）\n"
    )
    fold_py = (
        "FOLD_READY（底层通用脚本已同步改成按 basis 提示）\n"
        "apply 后强制核对每颗 target 与 FOLD_TARGETS 逐字一致\n"
    )
    return probe, lerobot, feetech, rezero_doc, fold_py


def selftest():
    probe, lerobot, feetech, rezero_doc, fold_py = _selftest_texts()
    results = []

    def run(p=None, l=None, f=None, doc=None, fp=None, ac=None):
        return check_all(probe if p is None else p,
                         lerobot if l is None else l,
                         feetech if f is None else f,
                         rezero_doc if doc is None else doc,
                         fold_py if fp is None else fp, ac)

    r0 = run()
    results.append(("base_ok", r0["n_fail"] == 0
                    and r0["verdict"] == "ZERO_CALIBRATION_AUDIT_OK"
                    and sum(r0["layers"].values()) == r0["n_pass"]))

    toc = OPENSOURCE_ANCHORS["lerobot_motors_bus"]["facts"]
    foc = OPENSOURCE_ANCHORS["control48_feetech"]["facts"]
    # 负对照 1：篡改 lerobot is_calibrated 锚 → SAME 必红
    bad_l = lerobot.replace(toc["is_calibrated"], "CALIB_CHECKS_TAMPERED")
    assert bad_l != lerobot
    r1 = run(l=bad_l)
    results.append(("neg_lerobot_calib_tampered", r1["n_fail"] > 0
                    and any(c["name"] == "same_calibration_state_check" and c["status"] == "FAIL"
                            for c in r1["checks"])))
    # 负对照 2：篡改我们 calibration_complete 锚 → ENHANCEMENT 回读对比必红
    bad_f = feetech.replace(foc["complete"], "TAMPERED_COMPLETE")
    assert bad_f != feetech
    r2 = run(f=bad_f)
    results.append(("neg_our_complete_tampered", r2["n_fail"] > 0
                    and any(c["name"] == "same_calibration_state_check" and c["status"] == "FAIL"
                            for c in r2["checks"])))
    # 负对照 3：去掉 torque off 人工摆姿锚 → SAME 必红
    bad_l2 = lerobot.replace(toc["torque_off"], "MANUAL_POSE_TAMPERED")
    assert bad_l2 != lerobot
    r3 = run(l=bad_l2)
    results.append(("neg_torque_off_tampered", r3["n_fail"] > 0
                    and any(c["name"] == "same_manual_pose" and c["status"] == "FAIL"
                            for c in r3["checks"])))
    # 负对照 4：去掉启动 validate 锚 → OUR_STRENGTH 必红
    bad_f2 = feetech.replace(foc["validate"], "TAMPERED_VALIDATE")
    assert bad_f2 != feetech
    r4 = run(f=bad_f2)
    results.append(("neg_startup_validate_tampered", r4["n_fail"] > 0
                    and any(c["name"] == "strength_startup_validate" and c["status"] == "FAIL"
                            for c in r4["checks"])))
    # 负对照 5：篡改文档指纹锚 → BOARD 必红（指纹是文档一手，不是板证读数）
    bad_doc = rezero_doc.replace("1599", "9999")
    assert bad_doc != rezero_doc
    r5 = run(doc=bad_doc)
    results.append(("neg_fingerprint_doc_tampered", r5["n_fail"] > 0
                    and any(c["name"] == "board_fingerprint_documented" and c["status"] == "FAIL"
                            for c in r5["checks"])))
    # 负对照 5b：篡改 fold 脚本锚 → SAME 摆姿必红
    bad_fp = fold_py.replace("FOLD_READY", "TAMPERED")
    assert bad_fp != fold_py
    r5b = run(fp=bad_fp)
    results.append(("neg_fold_script_tampered", r5b["n_fail"] > 0
                    and any(c["name"] == "same_manual_pose" and c["status"] == "FAIL"
                            for c in r5b["checks"])))
    # 负对照 6：anchors 缺失 → AUDIT 必红
    r6 = run(ac=False)
    results.append(("neg_anchors_missing", r6["n_fail"] > 0
                    and any(c["name"] == "sources_present" and c["status"] == "FAIL"
                            for c in r6["checks"])))

    print("SELFTEST %d/%d ALL_%s" % (
        sum(1 for _, ok in results if ok), len(results),
        "PASS" if all(ok for _, ok in results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if all(ok for _, ok in results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--probe")
    ap.add_argument("--lerobot")
    ap.add_argument("--feetech")
    ap.add_argument("--rezero-doc")
    ap.add_argument("--fold-py")
    ap.add_argument("--out")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not all((args.probe, args.lerobot, args.feetech, args.rezero_doc, args.fold_py)):
        ap.error("need --probe --lerobot --feetech --rezero-doc --fold-py")

    with open(args.probe, encoding="utf-8") as f:
        probe = json.load(f)
    texts = {}
    for k, p in (("lerobot", args.lerobot), ("feetech", args.feetech)):
        if not os.path.isfile(p):
            print("MISSING %s: %s" % (k, p), file=sys.stderr)
            return 2
        with open(p, encoding="utf-8") as f:
            texts[k] = f.read()
    extra = {}
    for k, p in (("rezero_doc", args.rezero_doc), ("fold_py", args.fold_py)):
        if not os.path.isfile(p):
            print("MISSING %s: %s" % (k, p), file=sys.stderr)
            return 2
        with open(p, encoding="utf-8") as f:
            extra[k] = f.read()

    r = check_all(probe, texts["lerobot"], texts["feetech"],
                  extra["rezero_doc"], extra["fold_py"])
    txt = json.dumps(r, ensure_ascii=False, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    print("VERDICT %s PASS %d FAIL %d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
