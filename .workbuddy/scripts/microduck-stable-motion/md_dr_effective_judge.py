#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Domain-randomization「声明了但没生效」静态判据（离线、零板写）。

一手来源（2026-12-11 本地完整源码逐字核对）：
  A) 我方 mjlab + BAM（microduck-software/.upstream/hd1910m/microduck_rl）：
     - tasks/mdp.py:6281-6286 randomize_dof_field_scaled docstring：
       "under the BAM actuator, dof_frictionloss and dof_damping are zeroed in
        edit_spec (BAM models friction itself), so scaling them is a no-op"
     - tasks/mdp.py:3601-3629 randomize_bam_friction：文档明确 stock
       dr.dof_frictionloss 是 no-op，改为 set_friction_scale(env_ids, samples)
       乘 BAM 的 velocity-independent friction budget（生效替代路径）。
     - tasks/microduck_velocity_env_cfg.py:466-497：
       ENABLE_JOINT_FRICTION_RANDOMIZATION 走 randomize_bam_friction（活）；
       ENABLE_JOINT_DAMPING_RANDOMIZATION 走 randomize_dof_field_scaled
       (field=dof_damping)（BAM 下 no-op 死配置）。
     - tasks/microduck_velocity_env_cfg.py:455-464：pseudo_inertia 取代在
       mjlab 1.3.0 下同样静默 no-op 的旧 randomize_mass_and_inertia。
  B) Pixel-01（Justin-Riekehof/Robot-Project-Pixel-DIY-Humanoid@main）：
     - sim/train/walking.py:100-123 FootFrictionRandomizer 注释与实现：
       "ksim.FloorFrictionRandomizer (geom_friction) never reached the feet"，
       改 pair_friction[:, :2].set(mu)；显式 <contact> pair 覆盖 geom。
     - docs/policy-friction.md：随机化"跑了但没生效"，直到实机 parquet 2 步
       打滑 / laminate 0.9-4.8s 才发现；condim 3 下 Bohr 摩擦根本不参与计算。

判据对象 = 一条「随机化事件声明」：
  declared_field : 声明要随机的模型字段（dof_damping / geom_friction / pair_friction ...）
  actuator       : 执行器/模型类型（bam / xml_position / ksim_explicit_contact）
  field_state    : 该字段在此执行器下的实际处置 active | zeroed | overridden_by_contact
  alt_path       : 真正生效的替代路径（friction_scale / pair_friction 等），或 None
  note           : 人读备注

判定（单条 status）：
  field_state=active                            -> EFFECTIVE
  field_state=zeroed/overridden 且有 alt_path   -> ALTERNATIVE_PATH
      （声明字段是死配置，但同目标量经替代路径生效；不可把死配置计入随机化覆盖）
  field_state=zeroed/overridden 无 alt_path 且 disclosed=True
                                              -> DISCLOSED_NOOP（源码已披露的知情死配置，
                                                 不计功但不算假绿，如我方 randomize_joint_damping）
  field_state=zeroed/overridden 无 alt_path 且 disclosed=False
                                              -> NO_OP_MASKED（未披露、声称随机化实际固定值 = 假绿）
  declared_field 不在已知集合                  -> ABSENT（不猜，Absent fields not evidence）

全局 verdict：
  - 任一 NO_OP_MASKED -> DR_FAKE_GREEN（最严重：未披露的假绿）
  - 否则有 ALTERNATIVE_PATH/DISCLOSED_NOOP -> DR_DEAD_CONFIG_DISCLOSED（死配置已披露/有活路径，不计功）
  - 否则全部 EFFECTIVE -> DR_EFFECTIVE_OK（PASS）
  - 空事件列表/字段缺失 -> DR_ABSENT（UNVERIFIED）

负对照（改坏必红）：见 selftest()。边界：纯静态判定，不跑训练/仿真、不证明随机值
分布正确、不碰真机；只回答「声明的随机化是否作用到目标量」这一可判真伪问题。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[2] / ".workbuddy" / "evidence"

PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"
ZEROED_STATES = ("zeroed", "overridden_by_contact")
VALID_STATES = ("active",) + ZEROED_STATES

# 已知字段集合（未知字段一律 ABSENT，避免把编造字段判成生效）
KNOWN_FIELDS = {
    "dof_damping", "dof_frictionloss", "dof_armature",
    "body_ipos", "body_mass", "body_inertia",
    "geom_friction", "pair_friction",
    "timestep", "ctrl_dt",
}

# 一手案例锚点：key -> (声明字段, 执行器, 实际处置, 替代路径, 期望 status, 期望 verdict 贡献)
CASES = {
    # 我方 BAM：dof_damping 被 edit_spec 清零，且 damping 无替代路径 -> 死配置
    "ours_bam_damping": {
        "declared_field": "dof_damping", "actuator": "bam",
        "field_state": "zeroed", "alt_path": None, "disclosed": True,
        "status": "DISCLOSED_NOOP",
        "note": "randomize_joint_damping 在 BAM 下 no-op；cfg:487 注释明写 'NOTE: no-op under BAM'，知情保留，不计功但不算假绿",
    },
    # 我方 BAM：dof_frictionloss 被清零，但有 friction_scale 替代路径 -> 死配置+活路径
    "ours_bam_friction": {
        "declared_field": "dof_frictionloss", "actuator": "bam",
        "field_state": "zeroed", "alt_path": "friction_scale",
        "status": "ALTERNATIVE_PATH",
        "note": "stock dr.dof_frictionloss no-op；randomize_bam_friction 经 FrictionDRBamActuator.friction_scale 生效",
    },
    # 我方 BAM：armature 未被清零 -> 真生效
    "ours_bam_armature": {
        "declared_field": "dof_armature", "actuator": "bam",
        "field_state": "active", "alt_path": None,
        "status": "EFFECTIVE",
        "note": "BAM sets dof_armature (~0.0018)，未清零；dr.joint_armature ±10% 生效",
    },
    # Pixel-01 ksim：geom_friction 被显式 contact pair 覆盖 -> 死配置（无替代则假绿）
    "pixel_ksim_geom": {
        "declared_field": "geom_friction", "actuator": "ksim_explicit_contact",
        "field_state": "overridden_by_contact", "alt_path": None,
        "status": "NO_OP_MASKED",
        "note": "FloorFrictionRandomizer 改 geom_friction，显式 <contact> pair_friction 覆盖 -> 脚底 μ 固定 1.1",
    },
    # Pixel-01 ksim：pair_friction 直接生效
    "pixel_ksim_pair": {
        "declared_field": "pair_friction", "actuator": "ksim_explicit_contact",
        "field_state": "active", "alt_path": None,
        "status": "EFFECTIVE",
        "note": "FootFrictionRandomizer 在 pair_friction[:, :2].set(mu)，MJX 已核到接触生效",
    },
}


def judge_event(ev: dict) -> dict:
    """判单条随机化事件声明。"""
    field = ev.get("declared_field")
    state = ev.get("field_state")
    alt = ev.get("alt_path")
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    if not field or state not in VALID_STATES:
        add("well_formed", UNVERIFIED, "declared_field/field_state 缺失或非法，不猜")
        return {"status": "ABSENT", "checks": checks, "detail": "字段不完整，Absent fields not evidence"}

    if field not in KNOWN_FIELDS:
        add("known_field", UNVERIFIED, "未知字段 %s，不判生效" % field)
        return {"status": "ABSENT", "checks": checks, "detail": "未知字段"}

    add("well_formed", PASS, "field=%s state=%s alt=%s" % (field, state, alt or "none"))

    if state == "active":
        add("effective", PASS, "该字段在执行器下 active，随机化直达目标量")
        status = "EFFECTIVE"
        detail = "声明即生效"
    elif alt:
        add("effective", WARN, "声明字段 %s 被 %s，但该量经替代路径 %s 生效" % (field, state, alt))
        add("no_false_credit", PASS, "死配置不得计入随机化覆盖，须按替代路径计功")
        status = "ALTERNATIVE_PATH"
        detail = "死配置 + 活替代路径 %s" % alt
    else:
        # 无替代路径：区分「源码已披露 no-op」与「未披露、声称生效的假绿」。
        # 前者如我方 randomize_joint_damping（cfg 注释明写 no-op under BAM），是知情保留的
        # 死配置——不算假绿，但同样不得计入随机化覆盖；后者如 Pixel-01 FloorFrictionRandomizer
        # （直到实机打滑才发现）才是真 NO_OP_MASKED。
        if ev.get("disclosed"):
            add("effective", WARN, "声明字段 %s 被 %s、无替代路径，但源码已披露 no-op（知情死配置）" % (field, state))
            add("no_false_credit", PASS, "已披露 no-op 仍不得计入随机化覆盖")
            status = "DISCLOSED_NOOP"
            detail = "已披露的死配置（不计功，但不算假绿）"
        else:
            add("effective", FAIL, "声明字段 %s 被 %s 且无替代路径、未披露 = 假绿（声称随机化实际固定值）" % (field, state))
            status = "NO_OP_MASKED"
            detail = "随机化跑了但没生效（未披露）"

    return {"status": status, "checks": checks, "detail": detail}


def judge(events: list) -> dict:
    """判一组声明，给出全局 verdict。"""
    results = []
    for i, ev in enumerate(events or []):
        r = judge_event(ev)
        r["index"] = i
        r["declared_field"] = ev.get("declared_field")
        r["note"] = ev.get("note", "")
        results.append(r)

    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1

    checks = [{"name": "event_count", "status": PASS if results else UNVERIFIED,
               "detail": "随机化事件 %d 条" % len(results)}]
    if not results:
        return {"verdict": "DR_ABSENT", "checks": checks, "results": results, "counts": counts}

    # 案例锚点核对：内置案例不得被改写成 EFFECTIVE 骗绿
    for r in results:
        ev = r["declared_field"]
        for key, c in CASES.items():
            if r.get("note", "").startswith("[%s]" % key):
                if r["status"] != c["status"]:
                    checks.append({"name": "anchor_%s" % key, "status": FAIL,
                                   "detail": "一手锚点要求 %s，实判 %s" % (c["status"], r["status"])})

    if counts.get("NO_OP_MASKED", 0) or any(c["status"] == FAIL for c in checks):
        verdict = "DR_FAKE_GREEN"   # 存在未披露的假绿，最严重
    elif counts.get("ALTERNATIVE_PATH", 0) or counts.get("DISCLOSED_NOOP", 0):
        verdict = "DR_DEAD_CONFIG_DISCLOSED"  # 有死配置但已披露/有活路径，不计功也不冤枉
    elif counts.get("EFFECTIVE", 0):
        verdict = "DR_EFFECTIVE_OK"
    else:
        verdict = "DR_ABSENT"
    return {"verdict": verdict, "checks": checks, "results": results, "counts": counts}


def builtin_events() -> list:
    """两组一手真案例：我方 mjlab+BAM 三条 + Pixel-01 ksim 两条。"""
    out = []
    for key in ("ours_bam_damping", "ours_bam_friction", "ours_bam_armature",
                "pixel_ksim_geom", "pixel_ksim_pair"):
        c = dict(CASES[key])
        c["note"] = "[%s] %s" % (key, c["note"])
        out.append(c)
    return out


def selftest() -> int:
    res = []

    def run(ok, name):
        res.append((name, ok))

    base = judge(builtin_events())
    # 内置真案例：damping=已披露死配置、friction=有活替代路径、armature=生效、
    # geom=未披露假绿、pair=生效 -> 有真 NO_OP_MASKED(geom) 故 DR_FAKE_GREEN。
    run(base["verdict"] == "DR_FAKE_GREEN" and
        base["counts"].get("NO_OP_MASKED") == 1 and
        base["counts"].get("DISCLOSED_NOOP") == 1, "base_one_fake_green_one_disclosed")

    # 正对照：只有已披露死配置（无未披露假绿）-> DR_DEAD_CONFIG_DISCLOSED，不冤枉也不计功
    disclosed_only = [CASES["ours_bam_damping"], CASES["ours_bam_friction"]]
    run(judge(disclosed_only)["verdict"] == "DR_DEAD_CONFIG_DISCLOSED", "disclosed_only_no_false_green")
    # 负对照：把已披露死配置的 disclosed 去掉 -> 立刻变假绿
    undisclosed = [dict(CASES["ours_bam_damping"])]; undisclosed[0]["disclosed"] = False
    run(judge(undisclosed)["verdict"] == "DR_FAKE_GREEN", "neg_strip_disclosure_red")

    # 负对照 1：我们的 friction 保留替代路径 -> 单判 ALTERNATIVE_PATH
    run(judge_event(CASES["ours_bam_friction"])["status"] == "ALTERNATIVE_PATH",
        "alt_path_detected")
    # 负对照 2：去掉替代路径 -> NO_OP_MASKED
    ev = dict(CASES["ours_bam_friction"]); ev["alt_path"] = None
    run(judge_event(ev)["status"] == "NO_OP_MASKED", "neg_remove_alt_path_red")
    # 负对照 3：把 zeroed 改成 active 骗绿 -> 案例锚点必红
    fake = builtin_events()
    for e in fake:
        if "[ours_bam_damping]" in e["note"]:
            e["field_state"] = "active"
    jf = judge(fake)
    run(any(c["status"] == FAIL and c["name"].startswith("anchor_") for c in jf["checks"]),
        "neg_rewrite_zeroed_to_active_anchor_red")
    # 负对照 4：未知字段不得判 EFFECTIVE
    unknown = {"declared_field": "magic_noop_field", "actuator": "bam", "field_state": "active"}
    run(judge_event(unknown)["status"] == "ABSENT", "neg_unknown_field_absent")
    # 负对照 5：空事件列表不得判 PASS
    run(judge([])["verdict"] == "DR_ABSENT", "neg_empty_absent")
    # 负对照 6：非法 state 不猜
    bad = {"declared_field": "dof_damping", "actuator": "bam", "field_state": "maybe"}
    run(judge_event(bad)["status"] == "ABSENT", "neg_illegal_state_absent")
    # 正对照：全 active -> DR_EFFECTIVE_OK
    all_active = [
        {"declared_field": "dof_armature", "actuator": "bam", "field_state": "active"},
        {"declared_field": "pair_friction", "actuator": "ksim_explicit_contact", "field_state": "active"},
    ]
    run(judge(all_active)["verdict"] == "DR_EFFECTIVE_OK", "all_effective_ok")
    # 正对照：只有死配置+替代路径 -> DR_DEAD_CONFIG_DISCLOSED
    alt_only = [CASES["ours_bam_friction"]]
    run(judge(alt_only)["verdict"] == "DR_DEAD_CONFIG_DISCLOSED", "alt_only_ok")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(res) else 3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--events", help="JSON 文件：随机化事件声明数组（或 {\"events\": [...]}）")
    ap.add_argument("--builtin", action="store_true", help="用内置两组一手真案例判定")
    ap.add_argument("--out")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    if args.builtin:
        events = builtin_events()
    elif args.events:
        raw = json.loads(Path(args.events).read_text(encoding="utf-8"))
        events = raw.get("events", raw) if isinstance(raw, dict) else raw
    else:
        print("MISSING_EVENTS (use --builtin or --events)", file=sys.stderr)
        return 2

    rep = judge(events)
    rep["source"] = "one-hand 2026-12-11: ours mjlab+BAM tasks/mdp.py:6281/3601 + velocity_env_cfg.py:455-497; pixel-01 walking.py:100-123 + policy-friction.md"
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(rep, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        print("[evidence] %s" % p)
    print("VERDICT %s counts=%s" % (rep["verdict"], json.dumps(rep["counts"], ensure_ascii=False)))
    for r in rep["results"]:
        print("  [%s] %s %s" % (r["status"], r["declared_field"], r["detail"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
