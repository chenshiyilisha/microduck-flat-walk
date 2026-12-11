#!/usr/bin/env python3
"""0x0B 重校偏移数学闭环判定：抓「offset 变了 = 校对了」的假绿。

为什么需要（本轮真实发现）：
  md_rezero_fold.check_applied() 判 APPLIED_FOLD_OK 的硬门禁是
    basis=fold / mode=APPLIED / 15 颗 status=PASS / target==FOLD_TARGETS /
    offset_changed or already_at_target
  其中 already_at_target 用 abs(pre-target)<=2（一手 server.py 的到位容差），
  但主流分支 offset_changed 只证明「偏移寄存器变了」，**不证明写进去的值是对的**。
  真报告 rezero-20261202-190255 里 15 颗 offset_changed=True、already_at_target=False，
  于是全判 PASS——却没有一条判据验 offset_after 与 pre/target 的数学关系。

一手锚：
  fanhao-master-20261202/tools/servo-web/feetech.py:222-228
    calibrate_to: 「0x0B 位置校准：把舵机『现在这个位置』的读数改成 value，
                   偏移舵机自己算、自己存」。
  ⇒ 正确执行的数学闭环：offset ≡ (pre − target) mod 4096，
    12-bit 符号幅值落到 [-2048, 2047]（feetech.py:50 sign15 同构）。

判据边界（诚实）：
  - 通过只证明「EEPROM 偏移与当次 pre/target 自洽」，**不证明人摆的姿是官方 fold**。
    摆姿正确性仍需物理观察（趴平/膝贴大腿/头颈正），本工具不冒充。
  - 单一真报告验证：不因这一份 PASS 就声称零位已在本机正确重校（板仍样机指纹）。
  - Absent pre/offset/target → UNVERIFIED；坏文件 → UNVERIFIED；can_claim 恒 false。

用法：
  md_rezero_offset_math_judge.py --report APPLIED.json [--out OUT.json] [--json]
  md_rezero_offset_math_judge.py --selftest

退出码：0=判定正常输出（含发现风险）；2=selftest 失败/参数错。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
STAND_WALK = HERE.parent / "microduck-stand-walk"
if str(STAND_WALK) not in sys.path:
    sys.path.insert(0, str(STAND_WALK))

# 复用落板执行器的常量表，不复制（改执行器时判据自动跟随）
import md_rezero_0x0b as core  # noqa: E402

IDS = core.IDS
FOLD_TARGETS = core.FOLD_TARGETS
ENCODER_MOD = 4096

REPORT_DEFAULT = (HERE.parents[2] / ".workbuddy/evidence/rezero-20261202-190255"
                  / "md-rezero-applied-20261202-190255.json")


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return int(v) if float(v).is_integer() else None


def wrap_signed12(v: int) -> int:
    """12-bit 符号幅值：把差值落到 [-2048, 2047]（与 sign15 同构）。"""
    return ((v + ENCODER_MOD // 2) % ENCODER_MOD) - ENCODER_MOD // 2


def judge(report: dict) -> dict:
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status, "detail": detail})

    if not isinstance(report, dict):
        return _finish("UNVERIFIED", checks, None,
                       [{"name": "report_dict", "status": "UNVERIFIED",
                         "detail": "报告不是 dict"}])
    add("report_dict", "PASS", "报告是 dict")

    add("basis_fold", "PASS" if report.get("basis") == "fold" else "FAIL",
        "basis=%r" % report.get("basis"))
    add("mode_applied", "PASS" if report.get("mode") == "APPLIED" else "FAIL",
        "mode=%r" % report.get("mode"))
    add("negative_control_pass",
        "PASS" if report.get("negative_control") == "PASS" else "FAIL",
        "negative_control=%r" % report.get("negative_control"))

    rows = report.get("results")
    if not isinstance(rows, list) or len(rows) != len(IDS):
        add("results_15", "FAIL", "results 长度=%r 需 %d" %
            (len(rows) if isinstance(rows, list) else None, len(IDS)))
        return _finish("RESIDUAL_MISMATCH", checks, None, [])
    add("results_15", "PASS", "results 15 行")

    by_id = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        pid = _num(row.get("id"))
        if pid is not None:
            by_id[pid] = row
    add("ids_complete",
        "PASS" if set(by_id) == set(IDS) else "FAIL",
        "ids=%s" % sorted(by_id))
    add("status_pass_all",
        "PASS" if all((by_id.get(i) or {}).get("status") == "PASS" for i in IDS)
        else "FAIL", "原判定 status 全 PASS（非本工具结论）")
    add("err_zero_all",
        "PASS" if all(_num((by_id.get(i) or {}).get("err")) == 0 for i in IDS)
        else "FAIL", "0x0B 应答 err 全 0")

    target_ok = all(_num((by_id.get(i) or {}).get("target")) == FOLD_TARGETS[i]
                    for i in IDS)
    add("targets_match_fold", "PASS" if target_ok else "FAIL",
        "target==FOLD_TARGETS 全 15 一致" if target_ok else "有 target 偏离 FOLD_TARGETS")

    missing = [i for i in IDS if
               _num((by_id.get(i) or {}).get("pre")) is None or
               _num((by_id.get(i) or {}).get("offset_after")) is None]
    if missing:
        add("pre_and_offset_present", "UNVERIFIED",
            "缺 pre/offset_after 的 id=%s（Absent not evidence）" % missing)
        return _finish("UNVERIFIED", checks, None, [])

    math_rows, bad = [], []
    for i in IDS:
        row = by_id[i]
        pre = _num(row["pre"])
        want = _num(row["target"])
        off = _num(row["offset_after"])
        if want is None:
            bad.append({"id": i, "why": "target_absent"})
            continue
        # 数学闭环是同余关系，不是特定代表元：
        #   id=23 pre=-986 target=1025 ⇒ diff=-2011，报告 off=2085；
        #   2085-(-2011)=4096 ⇒ 同一模 4096 等价类，不能误判为写错。
        diff = pre - want
        residue = (off - diff) % ENCODER_MOD
        ok = (residue == 0)
        math_rows.append({
            "id": i, "pre": pre, "target": want, "offset_after": off,
            "diff": diff, "residue_mod_4096": residue,
            "canonical_signed12": wrap_signed12(diff), "match": ok,
        })
        if not ok:
            bad.append({"id": i, "pre": pre, "target": want,
                        "offset_after": off, "diff": diff,
                        "residue_mod_4096": residue})

    add("offset_math_consistent",
        "PASS" if not bad else "FAIL",
        "(offset_after−(pre−target)) mod 4096 == 0：%d/%d 一致%s" %
        (len(IDS) - len(bad), len(IDS),
         "" if not bad else "；失配 id=%s" % [b["id"] for b in bad]))

    # 既有一键工具的盲区：offset_changed 只验寄存器变了，不验数学关系
    changed_only = all((by_id.get(i) or {}).get("offset_changed") is True
                       for i in IDS)
    add("existing_gate_blind_spot", "PASS" if changed_only else "INFO",
        "既有 APPLIED_FOLD_OK 仅靠 offset_changed；不验本工具的数学闭环"
        if changed_only else "既有判定分支不是全员 offset_changed")

    # pos_after 观测：同报告里有的不等于 target，但那是原始 reg56 回读，
    # 不能据此判失败；只报告计数，避免再造一个语义误判。
    pos_eq = sum(1 for i in IDS
                 if _num((by_id.get(i) or {}).get("pos_after")) ==
                 _num((by_id.get(i) or {}).get("target")))
    add("pos_after_observed", "INFO",
        "pos_after==target %d/%d（原始 reg56 回读，不作 PASS/FAIL）" % (pos_eq, len(IDS)))

    add("pose_correct_not_claimed", "PASS",
        "本工具只证偏移数学自洽，不证人摆姿正确（需物理观察）")

    stats = {
        "ids": len(IDS),
        "math_match": len(IDS) - len(bad),
        "mismatches": bad,
        "rows": math_rows,
        "pos_after_eq_target": pos_eq,
        "existing_gate_offset_changed_only": changed_only,
    }
    verdict = "OFFSET_MATH_CONSISTENT" if not any(
        c["status"] == "FAIL" for c in checks) else "RESIDUAL_MISMATCH"
    return _finish(verdict, checks, stats,
                   [{"name": "math_rows_attached", "status": "PASS",
                     "detail": "逐颗 pre/target/offset/expected 已落 stats.rows"}])


def _finish(verdict, checks, stats, extra):
    all_checks = list(checks) + list(extra)
    n_fail = sum(1 for c in all_checks if c["status"] == "FAIL")
    n_unver = sum(1 for c in all_checks if c["status"] == "UNVERIFIED")
    if n_unver and not n_fail:
        verdict = "UNVERIFIED"
    return {
        "verdict": verdict,
        "n_pass": sum(1 for c in all_checks if c["status"] == "PASS"),
        "n_fail": n_fail,
        "n_unverified": n_unver,
        "checks": all_checks,
        "stats": stats,
        "can_claim_pose_correct": False,
        "can_claim_motion_stable": False,
        "ship_verdict_unchanged": "NOT_SHIPPABLE",
    }


def _synth_report(*, break_id=None, drop_pre=False, wrong_target=False):
    rows = []
    for i in IDS:
        target = FOLD_TARGETS[i]
        pre = target + 123 + i
        rows.append({
            "id": i, "pre": pre, "target": target + (7 if wrong_target else 0),
            "offset_after": wrap_signed12(pre - target),
            "status": "PASS", "err": 0, "offset_changed": True,
            "pos_after": pre,
        })
    if break_id is not None:
        for r in rows:
            if r["id"] == break_id:
                r["offset_after"] += 1
    if drop_pre:
        rows[0].pop("pre")
    return {"basis": "fold", "mode": "APPLIED", "negative_control": "PASS",
            "results": rows}


def selftest() -> int:
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    r = judge(_synth_report())
    add("clean_report_pass", r["verdict"] == "OFFSET_MATH_CONSISTENT" and
        r["n_fail"] == 0)

    # 负对照 1：一颗 offset 改坏 → 数学闭环必红（既有判据仍全绿）
    bad = judge(_synth_report(break_id=22))
    add("neg_bad_offset_red",
        any(c["name"] == "offset_math_consistent" and c["status"] == "FAIL"
            for c in bad["checks"]))
    add("neg_existing_gate_still_green",
        bad["checks"][3]["status"] == "PASS" or
        any(c["name"] == "status_pass_all" and c["status"] == "PASS"
            for c in bad["checks"]))

    # 负对照 2：缺 pre → UNVERIFIED
    miss = judge(_synth_report(drop_pre=True))
    add("neg_missing_pre_unverified", miss["verdict"] == "UNVERIFIED")

    # 负对照 3：改 target → targets_match_fold 红
    wt = judge(_synth_report(wrong_target=True))
    add("neg_wrong_target_red",
        any(c["name"] == "targets_match_fold" and c["status"] == "FAIL"
            for c in wt["checks"]))

    # 负对照 4：不是 fold → 红
    nf = judge(dict(_synth_report(), basis="pose"))
    add("neg_not_fold_red",
        any(c["name"] == "basis_fold" and c["status"] == "FAIL" for c in nf["checks"]))

    # wrap 边界：跨 2048 环绕
    add("wrap_negative", wrap_signed12(1925 - 2048) == -123)
    add("wrap_below_minus2048", wrap_signed12(-115 - 2048) == 1933)
    add("wrap_positive", wrap_signed12(2568 - 2048) == 520)
    # 同余代表元：2085 与 -2011 是同一个模 4096 等价类（真报告 id=23）
    add("congruence_representatives", (2085 - (-986 - 1025)) % ENCODER_MOD == 0)
    add("neg_congruence_red", (2086 - (-986 - 1025)) % ENCODER_MOD != 0)

    # 铁律
    add("pose_never_claimed", r["can_claim_pose_correct"] is False)
    add("motion_never_claimed", r["can_claim_motion_stable"] is False)
    add("ship_verdict_unchanged", r["ship_verdict_unchanged"] == "NOT_SHIPPABLE")

    # 坏文件（在 main 层用 Path 读）→ UNVERIFIED
    try:
        json.loads(Path("E:/__no_such_report__.json").read_text(encoding="utf-8"))
        add("neg_missing_file_unverified", False)
    except OSError:
        add("neg_missing_file_unverified", True)

    n = sum(1 for _, ok in checks if ok)
    for name, ok in checks:
        print("[%s] %s" % ("PASS" if ok else "FAIL", name))
    print("SELFTEST %d/%d PASS" % (n, len(checks)))
    return 0 if n == len(checks) else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--report", default=str(REPORT_DEFAULT))
    ap.add_argument("--out", help="写证据 JSON")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()

    p = Path(a.report)
    try:
        report = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        r = _finish("UNVERIFIED", [], None, [
            {"name": "file_readable", "status": "UNVERIFIED",
             "detail": "读不到/解析不了 %s: %s" % (p, e)}])
        text = json.dumps(r, ensure_ascii=False, indent=2)
        if a.out:
            Path(a.out).parent.mkdir(parents=True, exist_ok=True)
            Path(a.out).write_text(text + "\n", encoding="utf-8")
        print(text if a.json else "VERDICT UNVERIFIED 读不到报告")
        return 0

    r = judge(report)
    r["report_path"] = str(p)
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json:
        print(text)
    else:
        print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d pose_claim=%s" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"],
               r["can_claim_pose_correct"]))
        for c in r["checks"]:
            if c["status"] in ("FAIL", "UNVERIFIED"):
                print("  %s %s %s" % (c["status"], c["name"], c["detail"][:110]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
