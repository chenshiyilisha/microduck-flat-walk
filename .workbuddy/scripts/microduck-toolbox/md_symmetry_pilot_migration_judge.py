#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""65D 对称性试点迁移判据（2026-12-14，纯离线零板写零重训产物审计）。

动机：用户拍板「B2 走路②迁 develop 65D 新源码 + ≥3seed 重训 + 按最优」。
本判据审计**迁移与解锁这一环**是否真做对，重点锁住一个已纠正的假绿：
此前声称的「65D smoke rc=0」实为 venv 61D 包（matched 14 joints），
真启用 65D（15 joints）暴露 metal-gear 电机 xl330m288t-MG 的 m6 参数缺失，
必须装 develop uv.lock 锁定的 Rhoban/bam@xl330m288t-mg-rl#7aa9bb8 才能起训。

一手事实源（落盘 symmetry-pilot-migration-facts-20261214.json，非硬编码假值）：
  - M1 迁移：develop HEAD 5cb94acc / sym sha 4e9633dc / layout sha 2cc025c2 /
     OBS65 ACT15 mouth-v1 / 依赖锚与本地 venv 一致 / 61D 备份在。
  - M2 纠错：假绿账号 + MG blocker + uv.lock 锁定 MG 分支 + MG 分支 HEAD 一致 + 参数在。
  - M3 解锁：mini3 base/sym 都 rc=0（真 15 joints + MG） / guard 移除 / 试点配置 aug=True mirror=False。
  - M4 论文+接口：ICRA2024 augmentation 优 / Eq6 修正 / recurrent 拒 / symmetry_cfg 挂 .algorithm。
  - M5 判决链：eval JSON 字段（headline.gain/nrmse_vx_best）/ 判定器门槛 /
     仪器兼容 / 早 checkpoint NOT HEALTHY 是正确拒绝而非 bug。
  - M6 诚实：verdict 双边 + formed gate + ship_verdict + 零板写。

自检 --selftest：真 facts PASS；篡改 sha / 抹纠错 / 抹 MG 锁 / 单边 verdict /
改依赖锚不一致 / ship 假绿 / 抹 formed gate → 必红。
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
FACTS = WS / ".workbuddy/evidence/symmetry-pilot-migration-facts-20261214.json"
VERDICT_PASS = "SYM_PILOT_MIGRATION_AUDIT_OK"
VERDICT_FAIL = "SYM_PILOT_MIGRATION_AUDIT_FAIL"


def load_facts() -> dict:
    return json.loads(FACTS.read_text(encoding="utf-8"))


def judge(f: dict) -> dict:
    checks = []
    def add(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    mig = f.get("migration", {})
    cor = f.get("correction", {})
    ver = f.get("verification", {})
    inst = f.get("instrument", {})
    chain = f.get("evidence_chain", {})
    cfg = f.get("pilot_config", {})

    # M1 迁移真实性
    add("M1_develop_head", mig.get("develop_head", "").startswith("5cb94acc"),
        f"head={mig.get('develop_head')}")
    add("M1_sym_sha", mig.get("sym_sha_norm_original", "").startswith("4e9633dc"),
        f"sym={mig.get('sym_sha_norm_original')}")
    add("M1_layout_sha", mig.get("layout_sha_norm", "").startswith("2cc025c2"),
        f"layout={mig.get('layout_sha_norm')}")
    add("M1_obs65_act15", mig.get("obs_len") == 65 and mig.get("action_len") == 15,
        f"obs={mig.get('obs_len')} act={mig.get('action_len')}")
    add("M1_layout_name", mig.get("layout_name") == "mouth-v1", f"name={mig.get('layout_name')}")
    deps = mig.get("deps_pin", {})
    add("M1_deps_match", mig.get("deps_match_local_venv") is True
        and deps.get("mjlab") == "1.3.0" and deps.get("torch") == "2.9.1",
        f"deps={deps}")
    add("M1_backup_exists", "backup" in str(mig.get("backup_61d", "")).lower()
        or "61d" in str(mig.get("backup_61d", "")).lower(),
        f"backup={mig.get('backup_61d')}")

    # M2 假绿纠错（本轮最重要）
    add("M2_false_green_accounted", "61d" in cor.get("false_green", "").lower()
        or "14 joints" in cor.get("false_green", "").lower(),
        f"note={cor.get('false_green','')[:70]}")
    add("M2_mg_blocker", "xl330m288t-mg" in cor.get("real_blocker", "").lower()
        and "m6" in cor.get("error", "").lower(),
        f"err={cor.get('error')}")
    add("M2_mg_lock_matches", "7aa9bb8" in cor.get("mg_bam_lock", "")
        and cor.get("mg_bam_head", "").startswith("7aa9bb8"),
        f"lock={cor.get('mg_bam_lock')} head={cor.get('mg_bam_head')}")
    add("M2_mg_param_present", cor.get("mg_param_present") is True,
        f"present={cor.get('mg_param_present')}")
    add("M2_mg_load_ok", "LOAD OK" in cor.get("fix", ""), f"fix={str(cor.get('fix',''))[:80]}")

    # M3 解锁真验证
    b = ver.get("mini3_base_65d", {}); s = ver.get("mini3_sym_65d", {})
    add("M3_base_rc0_15joints", b.get("rc") == 0 and b.get("joints") == 15 and b.get("mg_ok") is True,
        f"base={b}")
    add("M3_sym_rc0_15joints", s.get("rc") == 0 and s.get("joints") == 15 and s.get("mg_ok") is True,
        f"sym={s}")
    add("M3_guard_removed", "REMOVED" in f.get("smoke", {}).get("symmetry_guard", ""),
        f"guard={f.get('smoke',{}).get('symmetry_guard')}")
    add("M3_pilot_aug_not_mirror",
        cfg.get("use_data_augmentation") is True and cfg.get("use_mirror_loss") is False
        and cfg.get("ENABLE_SYMMETRY") is True, f"cfg={cfg}")
    add("M3_git_reversible", cfg.get("git_reversible") is True, f"reversible={cfg.get('git_reversible')}")

    # M4 论文 + rsl_rl 接口契约
    add("M4_paper_aug_best", "aug" in chain.get("paper", "").lower()
        and "convergence" in chain.get("paper", "").lower(), f"paper={chain.get('paper','')[:90]}")
    add("M4_eq6_fix", "Eq6" in chain.get("rsl_rl_eq6", ""), f"eq6={chain.get('rsl_rl_eq6')}")
    add("M4_recurrent_reject", "recurrent" in chain.get("recurrent_guard", "").lower(),
        f"guard={chain.get('recurrent_guard')}")
    add("M4_paper_url", chain.get("paper_url", "").startswith("https://arxiv.org/abs/2403.04359"),
        f"url={chain.get('paper_url')}")

    # M5 判决链
    th = inst.get("thresholds", {})
    add("M5_instrument_compat", inst.get("compat_with_65d") is True, f"compat={inst.get('compat_with_65d')}")
    add("M5_judge_thresholds", th.get("GAIN_MIN_DELTA") == 0.15 and th.get("NRMSE_MAX") == 0.40
        and th.get("MIN_SEEDS") == 3 and th.get("NOISE_FLOOR") == 0.05, f"th={th}")
    add("M5_rc1_is_verdict", "PATH3" in inst.get("rc1_meaning", "")
        or "verdict" in inst.get("rc1_meaning", "").lower(), f"rc1={inst.get('rc1_meaning')}")
    add("M5_early_not_healthy_ok", "NOT HEALTHY" in ver.get("early_ckpt_not_formed", "")
        or "early" in ver.get("early_ckpt_not_formed", "").lower(),
        f"early={ver.get('early_ckpt_not_formed','')[:70]}")

    # M6 诚实边界
    v = f.get("verdict", "")
    add("M6_correction_claimed", "CORRECTED" in v, f"verdict={v}")
    add("M6_migration_ok_claimed", "MIGRATION_OK" in v, f"verdict={v}")
    add("M6_ship_not_shippable", f.get("ship_verdict") == "NOT_SHIPPABLE",
        f"ship={f.get('ship_verdict')}")

    passed = sum(1 for c in checks if c["status"] == "PASS")
    ok = passed == len(checks)
    return {
        "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
        "passed": passed, "total": len(checks),
        "answer": ("MIGRATION_OK_FALSE_GREEN_CORRECTED_PILOT_RUNNING" if ok else "MIGRATION_AUDIT_INCONSISTENT"),
        "checks": checks,
        "facts_file": str(FACTS),
        "note": "审计迁移/解锁环节；正式 ≥3seed 重训与 gainΔ 判决为后续独立产物，本判据不声称已完成。",
    }


def selftest() -> int:
    base = load_facts()
    r = judge(base)
    if r["verdict"] != VERDICT_PASS:
        print(f"SELFTEST FAIL baseline: {r['passed']}/{r['total']}")
        for c in r["checks"]:
            if c["status"] != "PASS": print("  FAIL", c["name"], c["detail"])
        return 1
    negs = [
        ("tamper_develop_head", lambda d: d["migration"].__setitem__("develop_head", "00000000")),
        ("erase_correction", lambda d: d.__setitem__("correction", {})),
        ("erase_mg_lock", lambda d: d["correction"].__setitem__("mg_bam_lock", "none")),
        ("flip_pilot_cfg", lambda d: d["pilot_config"].__setitem__("use_mirror_loss", True)),
        ("one_sided_verdict", lambda d: d.__setitem__("verdict", "MIGRATION_OK")),
        ("deps_inconsistent", lambda d: d["migration"].__setitem__("deps_match_local_venv", False)),
        ("ship_false_green", lambda d: d.__setitem__("ship_verdict", "SHIPPABLE")),
        ("erase_early_gate", lambda d: d["verification"].__setitem__("early_ckpt_not_formed", "")),
    ]
    for name, mut in negs:
        d = copy.deepcopy(base)
        mut(d)
        rr = judge(d)
        if rr["verdict"] == VERDICT_PASS:
            print(f"SELFTEST FAIL negative control not red: {name}")
            return 1
        print(f"PASS negative-control {name} -> {rr['verdict']}")
    print(f"SELFTEST PASS {r['passed']}/{r['total']} + {len(negs)} negative controls all red")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge(load_facts())
    if args.out:
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{r['verdict']} {r['passed']}/{r['total']} answer={r['answer']}")
    return 0 if r["verdict"] == VERDICT_PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
