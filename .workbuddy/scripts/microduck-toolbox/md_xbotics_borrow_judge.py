#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Xbotics 开源借鉴审计判据（2026-12-14，纯离线零板写零训练改动）。

动机：用户给 github.com/Xbotics-Embodied-AI-club 要求「能借鉴的都借鉴，取长补短」。
本判据审计**借鉴认知是否完整且诚实**，而非把代码搬进来——一手事实落
`.workbuddy/evidence/xbotics-borrow-facts-20261214.json`，本脚本只消费 facts。

锁住五个可借鉴点 + 四条不适用边界 + 诚实声明：
  B1 竖直门控镜像损失（upright gate 35°/目标不回传；与当前 aug 路线互补成 A/B）
  B2 12/15 项硬件随机化清单（两口径并存，不混为一谈）
  B3 按轮次选 checkpoint（出厂策略非取最后 iter；印证 milestone 扫描）
  B4 续训体系（save250/5字段/防覆盖/warm-start/ONNX-init/transplant/critic-warmup）
  B5 RL_duck 产物防覆盖约定（目录按 task 派生 + run_label 文件名 + 字体硬校验）
  X1 不适用边界（ESP32 固件/SDK/web_sim/6动作整机线/rsl_rl vs Lightning 不同源）

自检 --selftest：真 facts PASS；篡改镜像门控/随机化值/轮次/续训字段/
抹不适用边界/谎称已落地/ship 假绿 → 必红。
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path

WS = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
FACTS = WS / ".workbuddy/evidence/xbotics-borrow-facts-20261214.json"
VERDICT_PASS = "XBOTICS_BORROW_AUDIT_OK"
VERDICT_FAIL = "XBOTICS_BORROW_AUDIT_FAIL"


def load_facts() -> dict:
    return json.loads(FACTS.read_text(encoding="utf-8"))


def judge(f: dict) -> dict:
    checks = []
    def add(name: str, ok: bool, detail: str = ""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    org = f.get("org", {})
    repos = {r["name"]: r for r in f.get("repos", [])}
    mc = f.get("miniduck_course", {})
    b1 = mc.get("borrow_1_mirror_loss_upright_gate", {})
    b2 = mc.get("borrow_2_domain_randomization", {})
    b3 = mc.get("borrow_3_checkpoint_selection", {})
    b4 = mc.get("borrow_4_resume_system", {})
    cross = mc.get("cross_check", {})
    rl = f.get("rl_duck", {})
    b5 = rl.get("borrow_5_artifact_convention", {})
    hon = f.get("honesty", {})

    # O 组织盘点一手性
    add("O_api_endpoint", org.get("api_url", "").startswith("https://api.github.com/orgs/Xbotics-Embodied-AI-club/repos"),
        f"url={org.get('api_url')}")
    add("O_count_discrepancy_honest", org.get("repo_count_api") == 26
        and org.get("repo_count_page_label") == 27 and bool(org.get("count_note")),
        f"api={org.get('repo_count_api')} page={org.get('repo_count_page_label')}")
    add("O_high_relevance_repos", all(n in repos and repos[n].get("relevance") == "HIGH"
        for n in ("Xbotics-MiniDuck-Course", "RL_duck")), f"repos={list(repos)}")

    # B1 镜像门控
    add("B1_verified_source", b1.get("verified") is True
        and "training/ppo/ppo.py" in b1.get("source", ""), f"src={b1.get('source')}")
    add("B1_upright_gate", b1.get("gate_field") == "upright_min_cos"
        and "obs[:,5]" in b1.get("gate_expr", "") and b1.get("gate_deg") == 35.0,
        f"gate={b1.get('gate_expr')} deg={b1.get('gate_deg')}")
    add("B1_target_no_grad", b1.get("target_no_grad") is True, f"nograd={b1.get('target_no_grad')}")
    add("B1_ab_alternative", "aug" in b1.get("contrast_with_current", "").lower()
        and "mirror" in b1.get("contrast_with_current", "").lower(),
        f"note={b1.get('contrast_with_current','')[:80]}")

    # B2 随机化清单（两口径并存）
    items = b2.get("items", {})
    add("B2_verified_source", b2.get("verified") is True and "README" in b2.get("source", ""),
        f"src={b2.get('source')}")
    add("B2_servo_zero", items.get("servo_zero_offset_deg") == [-5, 5], f"v={items.get('servo_zero_offset_deg')}")
    add("B2_gyro_mount", items.get("gyro_mount_angle_deg") == [-6, 6], f"v={items.get('gyro_mount_angle_deg')}")
    add("B2_delay_loss", items.get("cmd_delay_ms") == [0, 40] and items.get("packet_loss_pct") == [0, 8],
        f"delay={items.get('cmd_delay_ms')} loss={items.get('packet_loss_pct')}")
    add("B2_two_counts_honest", "12" in b2.get("note", "") and "15" in b2.get("note", ""),
        f"note={b2.get('note','')}")

    # B3 按轮次选 ckpt
    sel = b3.get("selected_iterations", {})
    add("B3_verified_source", b3.get("verified") is True, f"verified={b3.get('verified')}")
    add("B3_not_last_iter", "750" in str(sel.get("velstand-flat", ""))
        and "1500" in str(sel.get("standup", "")) and "3500" in str(sel.get("sitstand", "")),
        f"sel={sel}")
    add("B3_milestone_lesson", "milestone" in b3.get("lesson", "").lower()
        or "scan" in b3.get("lesson", "").lower(), f"lesson={b3.get('lesson','')}")

    # B4 续训体系
    feat = b4.get("features", {})
    add("B4_verified_source", b4.get("verified") is True and "train_ppo.py" in b4.get("source", ""),
        f"src={b4.get('source')}")
    add("B4_save_interval", feat.get("save_interval") == 250, f"save={feat.get('save_interval')}")
    add("B4_ckpt_fields", set(feat.get("checkpoint_fields", [])) ==
        {"iteration", "common_step_counter", "actor_critic", "optimizer", "training_settings"},
        f"fields={feat.get('checkpoint_fields')}")
    add("B4_anti_overwrite", "Runtime" in str(feat.get("anti_overwrite", ""))
        and "RUN_NAME" in str(feat.get("anti_overwrite", "")), f"anti={str(feat.get('anti_overwrite'))[:80]}")
    add("B4_critic_warmup", feat.get("critic_warmup_iters") == 100 and "warm_start" in feat,
        f"warmup={feat.get('critic_warmup_iters')}")
    add("B4_compare_our_cli", "resume CLI" in b4.get("contrast_with_current", ""),
        f"note={b4.get('contrast_with_current','')[:80]}")

    # B5 RL_duck 产物约定
    rl_repo = repos.get("RL_duck", {})
    add("B5_upstream_same", rl.get("archived") is True and rl_repo.get("relevance") == "HIGH"
        and rl_repo.get("stars") == 52,
        f"archived={rl.get('archived')} relevance={rl_repo.get('relevance')} stars={rl_repo.get('stars')}")
    add("B5_same_upstream", rl.get("same_upstream") is True and "microduck_rl" in rl.get("upstream", ""),
        f"upstream={rl.get('upstream')}")
    add("B5_dir_by_task", "task" in b5.get("result_dir", "").lower(), f"dir={b5.get('result_dir')}")
    add("B5_run_label", "run_label" in b5.get("same_task_runs", ""), f"runs={b5.get('same_task_runs')}")
    add("B5_font_hard_fail", "hard error" in b5.get("font_guard", "").lower()
        or "NOT silent" in b5.get("font_guard", ""), f"font={str(b5.get('font_guard'))[:80]}")

    # 交叉印证 + 不适用边界
    add("X_cross_kl", cross.get("desired_kl_code") == 0.01
        and cross.get("readme_thresholds") == [0.02, 0.005]
        and cross.get("matches_current_velocity_cfg") is True, f"cross={cross}")
    na = " ".join(mc.get("not_applicable", []))
    add("X_esp32_boundary", "ESP32" in na and "pyduck" in na and "rsl_rl" in na,
        f"na={na[:100]}")
    add("X_honest_no_landing", hon.get("borrow_is_idea_and_criteria_not_claim") is True
        and hon.get("no_training_modified") is True and hon.get("no_board_write") is True,
        f"hon={hon}")

    # 诚实声明
    add("H_verdict_collected", f.get("verdict") == "BORROW_FACTS_COLLECTED", f"v={f.get('verdict')}")
    add("H_ship_not_shippable", f.get("ship_verdict") == "NOT_SHIPPABLE", f"ship={f.get('ship_verdict')}")
    add("H_no_code_copy", hon.get("no_code_borrowed") is True and hon.get("no_repo_cloned") is True,
        f"hon={ {k: hon.get(k) for k in ('no_code_borrowed','no_repo_cloned')} }")
    add("H_gain_unjudged", hon.get("gain_delta_still_unjudged") is True, f"gain={hon.get('gain_delta_still_unjudged')}")

    passed = sum(1 for c in checks if c["status"] == "PASS")
    ok = passed == len(checks)
    return {
        "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
        "passed": passed, "total": len(checks),
        "answer": "BORROW_AUDITED_IDEAS_AND_CRITERIA_ONLY" if ok else "BORROW_AUDIT_INCONSISTENT",
        "checks": checks,
        "facts_file": str(FACTS),
        "note": "审计借鉴认知完整性/诚实边界；不声称已把对仓代码落地，不改在跑训练，零板写。",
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
        ("erase_upright_gate", lambda d: d["miniduck_course"]["borrow_1_mirror_loss_upright_gate"].update(gate_field="none", gate_deg=0)),
        ("tamper_randomization", lambda d: d["miniduck_course"]["borrow_2_domain_randomization"]["items"].update(servo_zero_offset_deg=[-99, 99])),
        ("claim_last_iter", lambda d: d["miniduck_course"]["borrow_3_checkpoint_selection"].update(selected_iterations={"velstand-flat": "iter5000"})),
        ("erase_ckpt_fields", lambda d: d["miniduck_course"]["borrow_4_resume_system"]["features"].update(checkpoint_fields=[])),
        ("erase_font_guard", lambda d: d["rl_duck"]["borrow_5_artifact_convention"].update(font_guard="")),
        ("erase_not_applicable", lambda d: d["miniduck_course"].update(not_applicable=[])),
        ("claim_landed", lambda d: d["honesty"].update(no_training_modified=False)),
        ("ship_false_green", lambda d: d.update(ship_verdict="SHIPPABLE")),
        ("fake_gain_judged", lambda d: d["honesty"].update(gain_delta_still_unjudged=False)),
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
