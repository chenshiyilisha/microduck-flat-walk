#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fold 基准 0x0B 重校零位 —— 专用现场脚本（2026-12-02）

与通用 `md_rezero_0x0b.py --basis fold` 的关系：
  - 复用已修好的底层执行器（目标表、三条安全网、备份、回滚、持久复核）；
  - **把基准写死为 fold**，现场不再有机会选成 pose；
  - 确认提示改为 fold 专用 FOLD_READY（底层通用脚本已同步改成按 basis 提示）；
  - apply 后强制核对每颗 target 与 FOLD_TARGETS 逐字一致，不合格直接停手，
    不允许进入后续 TOML 生成/安装。

一手依据与摆姿顺序见：
  docs/active/microduck-重校零位上板执行单-2026-12-02.md §4–§7
  .workbuddy/scripts/microduck-stand-walk/md_rezero_0x0b.py 头部

运行位置：板（robotd 已停、/dev/ttyS2 空闲）；本地只跑 --selfcheck。

用法：
  python3 md_rezero_fold.py --dry-run                       # 默认，零写操作
  python3 md_rezero_fold.py --apply --yes                   # 人摆好折叠后输入 FOLD_READY
  python3 md_rezero_fold.py --verify-persist /tmp/md-rezero-applied-*.json
  python3 md_rezero_fold.py --selfcheck                     # 零硬件，含真跑 apply 负对照

退出码：0=通过；2=自检失败；3=判据不通过/拒绝；1=执行失败。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import md_rezero_0x0b as core

IDS = core.IDS
FOLD_TARGETS = core.FOLD_TARGETS
FOLD_CONFIRM = ("确认鸭子已趴平、按一手顺序摆好官方折叠"
                "（髋/膝/踝/头颈，膝贴大腿舵机）？输入 FOLD_READY 继续: ")


def fold_plan():
    """零写：返回 fold 基准的逐颗计划。"""
    return core.do_rezero(None, apply=False, basis="fold")


def check_applied(rep, report_path=None):
    """apply 报告硬门禁：只认 fold、15 颗全 PASS、逐颗 target 正确。"""
    out = {"verdict": "UNVERIFIED", "reasons": [], "report": report_path}
    if not isinstance(rep, dict):
        out["reasons"].append("report_not_dict")
        return out
    if rep.get("basis") != "fold":
        out["reasons"].append("basis_not_fold")
    if rep.get("mode") != "APPLIED":
        out["reasons"].append("mode_not_applied")
    if rep.get("negative_control") != "PASS":
        out["reasons"].append("negative_control_not_pass")
    # 2026-12-03：字段由探针派生后，detail 若明说幽灵应答必须一并拒绝；
    # 旧报告无 detail 时不额外判失败，避免把历史证据倒推成无效。
    nc_detail = rep.get("negative_control_detail")
    if isinstance(nc_detail, dict) and nc_detail.get("answered"):
        out["reasons"].append("negative_control_answered")
    rows = rep.get("results")
    got = {}
    if not isinstance(rows, list) or len(rows) != len(IDS):
        # 不能提前返回：否则 verdict 留在 UNVERIFIED，看起来像"没证据"而不是"判据失败"。
        out["reasons"].append("results_not_15")
    else:
        for row in rows:
            if not isinstance(row, dict):
                out["reasons"].append("bad_row")
                continue
            pid = row.get("id")
            got[pid] = row
            if pid not in IDS:
                out["reasons"].append("unknown_id_%s" % pid)
            if row.get("status") != "PASS":
                out["reasons"].append("id_%s_not_PASS" % pid)
            want = FOLD_TARGETS.get(pid)
            if row.get("target") != want:
                out["reasons"].append("id_%s_target_%s_want_%s" %
                                      (pid, row.get("target"), want))
            if not (row.get("offset_changed") or row.get("already_at_target")):
                out["reasons"].append("id_%s_no_offset_change" % pid)
        if set(got) != set(IDS):
            out["reasons"].append("ids_incomplete")
    out["targets"] = {pid: got.get(pid, {}).get("target") for pid in IDS}
    out["verdict"] = ("APPLIED_FOLD_OK" if not out["reasons"]
                      else "APPLIED_FOLD_MISMATCH")
    return out


def run_apply(port, baud, require_confirm=True):
    """真写 EEPROM：先人工确认折叠姿态，再逐颗 0x0B，最后判目标硬门禁。"""
    if require_confirm:
        ans = input(FOLD_CONFIRM).strip()
        if ans != "FOLD_READY":
            raise RuntimeError("FOLD_CONFIRM_FAIL abort; no register written")
    tty = core.Tty(port, baud)
    try:
        rep = core.do_rezero(tty, apply=True, require_hold=False, basis="fold")
    finally:
        tty.close()
    applied = "/tmp/md-rezero-applied-%s.json" % time.strftime("%Y%m%d-%H%M%S")
    with open(applied, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=2)
    out = check_applied(rep, applied)
    out["applied_report"] = applied
    out["backup"] = rep.get("backup")
    out["next_step"] = (
        ("断电≥10 s 再上电 → --verify-persist %s → 生成 TOML --centered-at zero" % applied)
        if out["verdict"] == "APPLIED_FOLD_OK"
        else "停手：按执行单 §11 回滚；不要生成 TOML、不要开扭矩")
    return out


def run_verify_persist(path, port, baud):
    """掉电回读：applied 报告须先过 fold 硬门禁，再逐颗比 offset。"""
    try:
        with open(path, encoding="utf-8") as fh:
            rep = json.load(fh)
    except (OSError, ValueError):
        return {"verdict": "UNVERIFIED", "reasons": ["applied_report_unreadable"]}
    checked = check_applied(rep, path)
    tty = core.Tty(port, baud)
    try:
        persisted = core.do_verify_persist(tty, path)
    finally:
        tty.close()
    ok = (checked["verdict"] == "APPLIED_FOLD_OK" and
          persisted.get("verdict") == "PASS")
    return {"verdict": "FOLD_PERSIST_PASS" if ok else "FOLD_PERSIST_FAIL",
            "applied_check": checked, "persist": persisted,
            "note": "掉电 PASS ≠ 站立 PASS；仍需五项判据"}


def selfcheck():
    checks = []
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    plan = fold_plan()
    checks.append(("plan_is_fold", plan["basis"] == "fold" and
                   plan["targets"][22] == 1025 and plan["targets"][12] == 3071))
    checks.append(("plan_dry_run_zero_write", plan["mode"] == "DRY_RUN"))
    checks.append(("fold_confirm_not_pose",
                   "折叠" in FOLD_CONFIRM and "站姿" not in FOLD_CONFIRM and
                   "FOLD_READY" in FOLD_CONFIRM))
    checks.append(("basis_hardcoded_in_apply",
                   'require_hold=False, basis="fold"' in src and
                   "FOLD_READY" in src))
    good = {"mode": "APPLIED", "basis": "fold", "negative_control": "PASS",
            "backup": "/tmp/x.json",
            "results": [{"id": p, "status": "PASS", "target": FOLD_TARGETS[p],
                         "offset_changed": True, "already_at_target": False}
                        for p in IDS]}
    checks.append(("applied_good", check_applied(good)["verdict"] == "APPLIED_FOLD_OK"))
    bad = json.loads(json.dumps(good))
    bad["results"][3]["target"] = 2048          # ID23 应是 1025
    checks.append(("neg_wrong_target",
                   check_applied(bad)["verdict"] == "APPLIED_FOLD_MISMATCH"))
    bad2 = json.loads(json.dumps(good))
    bad2["basis"] = "pose"
    checks.append(("neg_wrong_basis",
                   check_applied(bad2)["verdict"] == "APPLIED_FOLD_MISMATCH"))
    bad3 = json.loads(json.dumps(good))
    bad3["results"][0]["offset_changed"] = False
    bad3["results"][0]["already_at_target"] = False
    checks.append(("neg_no_offset_change",
                   check_applied(bad3)["verdict"] == "APPLIED_FOLD_MISMATCH"))
    bad4 = json.loads(json.dumps(good))
    bad4["results"] = bad4["results"][:-2]
    checks.append(("neg_short_results",
                   check_applied(bad4)["verdict"] == "APPLIED_FOLD_MISMATCH"))
    bad5 = json.loads(json.dumps(good))
    bad5["negative_control"] = "FAIL"
    checks.append(("neg_ghost_answered",
                   check_applied(bad5)["verdict"] == "APPLIED_FOLD_MISMATCH"))
    bad6 = json.loads(json.dumps(good))
    bad6["negative_control_detail"] = {"probe": "PING_ID99", "answered": True}
    checks.append(("neg_ghost_answered_in_detail",
                   check_applied(bad6)["verdict"] == "APPLIED_FOLD_MISMATCH"))
    checks.append(("neg_not_dict", check_applied([])["verdict"] == "UNVERIFIED"))
    # 复用底层 30 条自检：含 FakeTty 真跑 apply 路径的逐颗目标负对照
    checks.append(("core_selfcheck_30", core.selfcheck() == 0))
    passed = sum(1 for _, p in checks if p)
    print("FOLD_SELFCHECK %d/%d %s" %
          (passed, len(checks), "ALL_PASS" if passed == len(checks) else "FAILED"))
    for name, p in checks:
        if not p:
            print("  FAIL:", name)
    return 0 if passed == len(checks) else 2


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description="fold 基准 0x0B 重校零位（专用入口）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--verify-persist", metavar="APPLIED_JSON")
    ap.add_argument("--port", default="/dev/ttyS2")
    ap.add_argument("--baud", type=int, default=1000000)
    ap.add_argument("--selfcheck", action="store_true")
    a = ap.parse_args(argv)
    if a.selfcheck:
        return selfcheck()
    if a.verify_persist:
        rep = run_verify_persist(a.verify_persist, a.port, a.baud)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verdict"] == "FOLD_PERSIST_PASS" else 3
    if a.apply:
        if not a.yes:
            sys.exit("REFUSE: --apply needs --yes (EEPROM write)")
        try:
            rep = run_apply(a.port, a.baud)
        except Exception as e:
            print(json.dumps({"verdict": "EXEC_FAIL", "why": str(e)},
                             ensure_ascii=False, indent=2))
            return 1
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0 if rep["verdict"] == "APPLIED_FOLD_OK" else 3
    print(json.dumps(fold_plan(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
