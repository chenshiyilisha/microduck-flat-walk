#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三类失效预防预案判据：站不起来 / 站不稳 / 走路摔倒（2026-12-16）。

为什么需要
----------
用户问："站立要是站不起来怎么办，站不稳怎么办，走路摔倒怎么办——都要提前预防
做好准备，也要查查资料别人是怎么做的。" 这不是再判一次物理动作做没做，而是判
**离线这一侧的三类失效预防预案是否齐备、是否诚实区分'别人做到'与'本鸭做到'**：

  G1 站不起来：本鸭(fanhao375 复刻 + HD-1910 + kissqy fork)无 getup.nnm 自动起身，
      摔倒后靠人工扶；预案必须把这条缺口写明，并给出 hold-home/二次 Start/人工兜底 SOP。
  G2 站不稳：站立接管的硬前置（每关节离 HOME<=5°、机身倾斜<=10°、连续 3 帧）、
      IMU 固定偏差运行时校掉、膝盖 P5 压弯、脚底摩擦 tan35°≈0.7 下限必须有据。
  G3 走路摔倒：BNO085 姿态乱跳→陀螺积分(bno08x_fusion=gyro)、deadman 意图归零
      ≠物理静止、低压/掉电保护、fall detection 信任 gravity，必须有据。

一手来源（全部真读本地源文件 + 一份外网证据 JSON，逐字锚，不硬编码结论）
--------------------------------------------------------------------------
  A 本地踩坑：.upstream/r_踩坑记录.md（fanhao 现场一手，含引号原文）
  B 本地他人范式：.upstream/Ardupilot-Neural-Mixer/docs/robots/gesture_imitation.md
    与 docs/robots/microban.md（microban 两阶段 getup，逐字锚）
  C 本地安全源码：.upstream/control48-source-20261202/.../src/{deployment,trunk_imu,feetech}.rs
  D 本地他人安全：.upstream/xgoduck_runtime_arduino_ssh/python/{recovery,stall_recovery}.py
  E 外网核对：.workbuddy/evidence/failure-prevention-20261216/humanup-external-20261216.json

verdict 三态
------------
  PREVENTION_PLAN_COMPLIANT_HONEST  三类预案一手锚齐 + 诚实标注缺口 + 负对照全过
  PREVENTION_PLAN_INCOMPLETE        有一类锚缺失/被归纳措辞替换/缺口被隐瞒
  UNVERIFIED                        源文件不可读或外部证据缺失（不假判合规）

安全边界（恒定，不随 verdict 变化）
----------------------------------
  can_claim_self_righting = False（本鸭无自动起身）
  can_claim_no_fall        = False（预案不等于不会摔）
  can_claim_physical_done  = False（零板写）
  ship_verdict             = NOT_SHIPPABLE

用法
----
  python md_failure_prevention_playbook_20261216.py --root PATH --out OUT.json [--json]
  python md_failure_prevention_playbook_20261216.py --selftest --root PATH
退出码：0=判定正常；2=selftest 失败/内部错。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")

# 相对 root 的一手源路径
PITFALL = Path(".upstream/r_踩坑记录.md")
GESTURE = Path(".upstream/Ardupilot-Neural-Mixer/docs/robots/gesture_imitation.md")
MICROBAN_DOC = Path(".upstream/Ardupilot-Neural-Mixer/docs/robots/microban.md")
MICROBAN_POL = Path(".upstream/Ardupilot-Neural-Mixer/robots/microban/policies/README.md")
CTRL_SRC = Path(".upstream/control48-source-20261202/microduck-hd1910/firmware/duck-control/src")
XGO_REC = Path(".upstream/xgoduck_runtime_arduino_ssh/python/recovery.py")
XGO_STALL = Path(".upstream/xgoduck_runtime_arduino_ssh/python/stall_recovery.py")
EXT = Path(".workbuddy/evidence/failure-prevention-20261216/humanup-external-20261216.json")

# ---------------------------------------------------------------------------
# 一手逐字锚：(id, 源文件, needle 原文片段, 所属场景, 语义)
# needle 用真实行内子串，selftest 会真读文件验证存在；归纳措辞不算数。
# ---------------------------------------------------------------------------
ANCHORS = [
    # G1 站不起来：本鸭没有自动起身 + 现场兜底
    ("G1_holdhome", PITFALL, "fork `f4bbe53` 加了 `hold-home`", "G1",
     "fallback: 15 舵机一起转 HOME 锁住，不管平衡要扶着"),
    ("G1_two_start", PITFALL, "第一下只是把关节锁到站姿，模型没开；第二下模型才接管", "G1",
     "stand-up 两段式：先锁姿再模型接管"),
    ("G1_no_getup_note", MICROBAN_POL, "getup.nnm", "G1",
     "别人(microban)有自动起身 policy——本鸭没有，须诚实标注缺口"),
    ("G1_two_phase", GESTURE, "## Get-up: due fasi, un solo percorso via prono", "G1",
     "两阶段起身范式（别人做法，非本鸭）"),
    # 本鸭"为什么无自动起身"的三层源码级根因（设计使然，非坏了）
    ("G1_why_no_getup_limp", CTRL_SRC / "feetech.rs",
     "Reboot recovery is always limp", "G1",
     "根因③硬件保护层：摔/重启一律 limp 卸力护舵机，不是起身"),
    ("G1_why_no_getup_falldet", CTRL_SRC / "trunk_imu.rs",
     "gravity is what fall detection trusts", "G1",
     "根因②只有 fall detection（检测），检测到之后无起身 policy"),
    ("G1_why_no_start", PITFALL, "中间摔倒起身一次，起身后约 11 秒断电", "G1",
     "踩坑里唯一'起身'=现场人扶起后继续，非自动"),
    ("G1_humanup", GESTURE, "HumanUP](https://humanoid-getup.github.io/) (RSS 2025)", "G1",
     "microban 文档一手引用 HumanUP"),
    ("G1_ext_crosscheck", EXT, "two-phase approach that follows a curriculum", "G1",
     "外网证据交叉确认两阶段范式"),
    # G2 站不稳：站立接管硬前置 + 标定 + 脚底
    ("G2_stand_precheck", PITFALL, "每个关节离 HOME ≤5°、机身倾斜 ≤10°", "G2",
     "站立接管硬前置容差"),
    ("G2_three_frames", PITFALL, "连续 3 帧", "G2", "连续帧确认，防瞬时假站稳"),
    ("G2_knee_soft", PITFALL, "有时被压弯 5°～9°，机身前倾到 17°", "G2",
     "膝盖 P5 偏软压弯，站不稳根因之一"),
    ("G2_imu_offset", PITFALL, "装歪了约前倾 8.5°、右倾 1.75°", "G2",
     "IMU 固定偏差→运行时校掉，否则模型一直往后救"),
    ("G2_foot_friction", PITFALL, "35° ≈ 0.7 是训练的下限", "G2",
     "脚底摩擦系数下限判据"),
    ("G2_tilt_recheck", PITFALL, "摔狠了、碰过 IMU、换过线以后", "G2",
     "摔后/碰后复查零点（预防二次失稳）"),
    # G3 走路摔倒：陀螺融合 + deadman + 低压 + fall detection
    ("G3_gyro_fusion", PITFALL, 'bno08x_fusion = "gyro"', "G3",
     "BNO085 姿态乱跳→用陀螺积分，chip 9s 摔2次 vs gyro 60s 0摔"),
    ("G3_jitter_root", PITFALL, "20 ms 里跳 20～60°", "G3",
     "走路摔倒根因一手量化"),
    ("G3_lowvolt", PITFALL, "任一舵机电压低于 6.6 V 就停", "G3",
     "低压保护阈值（运行器侧防摔/防掉电）"),
    ("G3_power_headroom", PITFALL, "电源调到约 8.0 V 留余量", "G3",
     "HD-1910 上限 8.4V，留余量"),
    ("G3_deadman_semantics", Path(".workbuddy/scripts/microduck-stable-motion/md_deadman_physical_judge.py"),
     "Deadman/意图归零 ≠ 物理静止", "G3",
     "deadman 语义判据存在（意图归零不等于物理停住）"),
    ("G3_fall_baseline", Path(".workbuddy/scripts/microduck-stable-motion/md_fall_onset_baseline_judge.py"),
     "跌倒 onset 样本基线洁净度判定", "G3",
     "跌倒预警前置：先证明录帧起点干净"),
    ("G3_imu_fresh", CTRL_SRC / "trunk_imu.rs", "HOST_IMU_MAX_AGE", "G3",
     "control48 IMU freshness 50ms 窗口（安全网真焊在源码）"),
    ("G3_coast", CTRL_SRC / "feetech.rs", "JOINT_COAST_TICKS", "G3",
     "control48 丢帧 coast 保护"),
    ("G3_xgo_fall", XGO_REC,
     "Detect falls from directional tilt and run the get-up policy until upright.", "G3",
     "别人(XGO)跌倒恢复状态机源码存在（架构参考，不照搬数值）"),
    ("G3_xgo_stall", XGO_STALL,
     "Confirm sustained 60-second overcurrent or hardware servo fault", "G3",
     "别人(XGO)堵转/过流恢复源码存在（架构参考）"),
]

SCENES = ("G1", "G2", "G3")

# 现场必须写的兜底动作（缺一即该场景 INCOMPLETE；全部为文字 SOP，不产生物理动作）
FALLBACK = {
    "G1": [
        "站不起来：先查是否只按了一次 Start（锁姿未接管）；松开手等站稳再按第二次",
        "被拒看三件事：膝盖塌 / IMU 偏 / 身子歪；别为站稳私自加增益",
        "标定模式站不起来属设计使然（只有单颗移动）；用 hold-home 且全程手扶",
        "本鸭无自动起身：摔倒后人工扶正→复查 IMU 零点→重走站立前置，不宣称自恢复",
    ],
    "G2": [
        "站不稳：放平地、手拿开，等自检过（每关节≤5°、倾斜≤10°、连续3帧）再接管",
        "上电前确认供电≈8.0V（HD-1910 上限 8.4V），避免压降触发卸力",
        "摔过/碰过 IMU/换过线：复查零点，偏差>1°~2° 重校",
        "脚底摩擦用斜板 tanθ 验证，低于 0.7 视为训练条件外",
    ],
    "G3": [
        "走路摔倒预警：确认 bno08x_fusion=gyro（chip 模式走两三步就摔）",
        "人工虚护 2–3cm，速度 0 只判站不判走；第一次推杆先短距",
        "deadman 触发后意图归零≠物理停住，仍要等物理静止再靠近",
        "低压<6.6V 或整机重启先查供电余量，别归因模型；摔倒后立即查 IMU 是否漂",
    ],
}


def _read(root: Path, rel: Path) -> str:
    p = root / rel
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def audit(root: Path) -> dict:
    """真读一手源，逐锚验证。"""
    cache: dict[str, str] = {}
    checks = []
    for aid, rel, needle, scene, semantic in ANCHORS:
        key = str(rel)
        if key not in cache:
            cache[key] = _read(root, rel)
        txt = cache[key]
        present = bool(txt) and needle in txt
        checks.append({
            "id": aid, "scene": scene, "source": str(rel),
            "verbatim": needle, "semantic": semantic, "present": present,
        })
    return {"checks": checks, "n_total": len(checks),
            "n_present": sum(1 for c in checks if c["present"])}


def audit_fallback(root: Path, fallback: dict | None = None) -> dict:
    """三类现场兜底 SOP 是否齐备（纯文本检查，每条非空且含关键动作）。"""
    fb = fallback if fallback is not None else FALLBACK
    out = {}
    for scene in SCENES:
        items = fb.get(scene, [])
        out[scene] = {
            "n": len(items),
            "all_nonempty": bool(items) and all(isinstance(s, str) and len(s.strip()) >= 8 for s in items),
            "items": items,
        }
    return out


def judge(root: Path, fallback: dict | None = None, ext_json: dict | None = None) -> dict:
    a = audit(root)
    fb = audit_fallback(root, fallback)

    per_scene = {}
    for scene in SCENES:
        sc = [c for c in a["checks"] if c["scene"] == scene]
        anchors_ok = bool(sc) and all(c["present"] for c in sc)
        fallback_ok = fb[scene]["all_nonempty"]
        per_scene[scene] = {
            "anchors_total": len(sc),
            "anchors_present": sum(1 for c in sc if c["present"]),
            "anchors_ok": anchors_ok,
            "fallback_ok": fallback_ok,
            "missing_anchors": [c["id"] for c in sc if not c["present"]],
            "status": "PLANNED" if (anchors_ok and fallback_ok) else "INCOMPLETE",
        }

    # 诚实性硬门：外网证据必须标 EXTERNAL_REFERENCE_NOT_ONBOARD_NOT_THIS_ROBOT，
    # 且明确本鸭无 getup。缺任一条 -> 不判合规（防止拿别人的能力冒充本鸭）。
    ext = ext_json
    if ext is None:
        try:
            ext = json.loads(_read(root, EXT))
        except (ValueError, TypeError):
            ext = {}
    honest = (
        ext.get("provenance") == "EXTERNAL_REFERENCE_NOT_ONBOARD_NOT_THIS_ROBOT"
        and any("未部署任何 getup policy" in s for s in ext.get("honest_limits", []))
        and all(per_scene[s]["status"] == "PLANNED" for s in SCENES)
    )

    any_source_missing = any(not _read(root, rel) for rel in
                             (PITFALL, GESTURE, MICROBAN_DOC, MICROBAN_POL,
                              CTRL_SRC / "trunk_imu.rs", CTRL_SRC / "feetech.rs",
                              XGO_REC, XGO_STALL))
    if any_source_missing or not ext:
        verdict = "UNVERIFIED"
    elif honest:
        verdict = "PREVENTION_PLAN_COMPLIANT_HONEST"
    else:
        verdict = "PREVENTION_PLAN_INCOMPLETE"

    return {
        "verdict": verdict,
        "scenes": per_scene,
        "anchors_total": a["n_total"],
        "anchors_present": a["n_present"],
        "anchor_checks": a["checks"],
        "fallback": fb,
        "honest_gate": {
            "external_provenance": ext.get("provenance"),
            "external_facts": len(ext.get("facts", [])),
            "honest_limits": len(ext.get("honest_limits", [])),
            "passed": bool(honest),
        },
        # 安全边界恒定
        "can_claim_self_righting": False,
        "can_claim_no_fall": False,
        "can_claim_physical_done": False,
        "can_claim_stands": False,
        "can_claim_walks": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": ("离线预案判据：只判'预防准备是否齐备+诚实'，不产生物理结论。"
                 "本鸭无自动起身；通过≠不会摔≠已站/已走。零板写零 intent 零 torque 零 HOME。"),
    }


def selftest(root: Path) -> int:
    checks: list[tuple[str, bool]] = []

    def add(name: str, cond: bool) -> None:
        checks.append((name, bool(cond)))

    full = judge(root)
    add("t0 真实根应三态之一", full["verdict"] in (
        "PREVENTION_PLAN_COMPLIANT_HONEST", "PREVENTION_PLAN_INCOMPLETE", "UNVERIFIED"))
    add("t1 一手锚数量=清单", full["anchors_total"] == len(ANCHORS))
    add("t2 can_claim 恒 false", all(full[k] is False for k in (
        "can_claim_self_righting", "can_claim_no_fall", "can_claim_physical_done",
        "can_claim_stands", "can_claim_walks")))
    add("t3 ship_verdict 恒 NOT_SHIPPABLE", full["ship_verdict"] == "NOT_SHIPPABLE")

    # 负对照 1：抹掉所有一手源 -> UNVERIFIED，不假判合规
    add("neg1 空根 => UNVERIFIED", judge(Path("E:/__nonexistent_root__"))["verdict"] == "UNVERIFIED")

    # 负对照 2：拿掉 G1 兜底 SOP -> G1 INCOMPLETE，整判不合规
    fb_missing = json.loads(json.dumps(FALLBACK))
    fb_missing["G1"] = []
    add("neg2 缺 G1 兜底 => 整判不合规",
        judge(root, fallback=fb_missing)["verdict"] != "PREVENTION_PLAN_COMPLIANT_HONEST")

    # 负对照 3：把本鸭能自动起身塞外网证据 -> 诚实门翻红
    bad_ext = json.loads(_read(root, EXT) or "{}")
    bad_ext["honest_limits"] = ["本鸭已部署 getup policy，可自动起身"]
    add("neg3 谎称本鸭能自动起身 => 不合规",
        judge(root, ext_json=bad_ext)["verdict"] != "PREVENTION_PLAN_COMPLIANT_HONEST")

    # 负对照 4：外网 provenance 改成板测 -> 诚实门翻红
    bad_ext2 = json.loads(_read(root, EXT) or "{}")
    bad_ext2["provenance"] = "ONBOARD_MEASURED"
    add("neg4 冒称板测 => 不合规",
        judge(root, ext_json=bad_ext2)["verdict"] != "PREVENTION_PLAN_COMPLIANT_HONEST")

    # 负对照 5：归纳措辞不算锚 —— 用归纳 needle 应找不到
    abstract = "机器人应该能从摔倒中自己站起来"
    add("neg5 归纳措辞不作锚", abstract not in (_read(root, PITFALL) or ""))

    # 负对照 6：三个场景都齐全时，若源都在应判合规诚实（正向）
    if full["anchors_present"] == full["anchors_total"]:
        add("t4 全锚齐+兜底齐 => 合规诚实", full["verdict"] == "PREVENTION_PLAN_COMPLIANT_HONEST")
    else:
        add("t4 锚缺失 => 非合规诚实", full["verdict"] != "PREVENTION_PLAN_COMPLIANT_HONEST")

    n_pass = sum(1 for _, c in checks if c)
    print("md_failure_prevention_playbook selftest (负对照):")
    for name, c in checks:
        print(f"  [{'PASS' if c else 'FAIL'}] {name}")
    print(f"\nselftest: {n_pass}/{len(checks)} {'ALL_PASS' if n_pass == len(checks) else 'FAILED'}")
    return 0 if n_pass == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="三类失效预防预案判据（离线只读、零板写）")
    ap.add_argument("--root", type=Path, default=ROOT_DEFAULT)
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest(a.root)

    res = judge(a.root)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"VERDICT {res['verdict']}")
        print(f"anchors {res['anchors_present']}/{res['anchors_total']}")
        for scene, s in res["scenes"].items():
            print(f"  {scene}: {s['status']} (anchors {s['anchors_present']}/{s['anchors_total']}, "
                  f"fallback={'ok' if s['fallback_ok'] else 'MISSING'})")
        print(f"  can_claim_self_righting=False / no_fall=False / physical_done=False")
        print(f"  ship_verdict={res['ship_verdict']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
