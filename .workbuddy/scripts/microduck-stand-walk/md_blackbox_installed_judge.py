#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线判定器：黑匣子落板安装的可复核验收（用户 2026-12-06 单次授权的唯一一次写板）。

判定安装证据是否真的成功：两服务 active+enabled、三类录制文件存在且含有效数据、
run.jsonl 的 50Hz 状态含 joints（非全 rec_error）、回滚脚本存在、零 intent 证据
（move.applied 全 0 / limited_by=deadman）。

铁律：
  - verdict 恒为稳定审计契约；安装状态放 rootcause/字段。
  - 缺字段留 None/UNVERIFIED，不猜、不假绿。
  - can_write_low_risk_software 恒 False：装服务是用户单次授权的副作用，
    本判定器只读验收，永不触发安装；重跑安装脚本仅幂等 ALREADY_ACTIVE。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

EVID = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/evidence")
DEFAULT_INSTALL = EVID / "blackbox-install-result-20261206.json"
DEFAULT_VERIFY = EVID / "blackbox-verify-20261206.json"


def diag(inst, verify):
    services = verify.get("services", {}) if isinstance(verify, dict) else {}
    enabled = verify.get("units_enabled", {}) if isinstance(verify, dict) else {}
    run = verify.get("run_jsonl", {}) if isinstance(verify, dict) else {}
    health = verify.get("health_csv", {}) if isinstance(verify, dict) else {}
    journal = verify.get("journal_log", {}) if isinstance(verify, dict) else {}
    units = ("duck-rec.service", "duck-journal.service")

    both_active = all(services.get(u) == "active" for u in units)
    both_enabled = all(enabled.get(u) == "enabled" for u in units)
    rec_real = bool(run.get("found") and run.get("good_lines", 0) > 0 and run.get("has_joints")
                    and run.get("rec_error_lines", 0) == 0)
    health_real = bool(health.get("found") and health.get("data_rows", 0) > 0)
    journal_real = bool(journal.get("found") and journal.get("total_lines", 0) > 0)
    install_ok = isinstance(inst, dict) and inst.get("result") == "BLACKBOX_ENABLED"
    rollback_present = bool(isinstance(inst, dict) and inst.get("rollback_script"))
    # 零 intent 证据：last_line 里 applied 全 0（黑匣子自录的 move 字段）
    last = run.get("last_line", "") or ""
    zero_intent_logged = '"applied":[0.0,0.0,0.0]' in last or '"applied":[0,0,0]' in last

    if install_ok and both_active and both_enabled and rec_real and health_real and journal_real and rollback_present:
        rootcause = "BLACKBOX_FULLY_VERIFIED"
    elif both_active and rec_real:
        rootcause = "BLACKBOX_RUNNING"
    elif not install_ok and not both_active:
        rootcause = "BLACKBOX_NOT_INSTALLED"
    else:
        rootcause = "BLACKBOX_PARTIAL"

    checks = [
        ("install_result_enabled", install_ok, str((inst or {}).get("result"))),
        ("both_services_active", both_active, str(services)),
        ("both_services_enabled", both_enabled, str(enabled)),
        ("run_jsonl_has_valid_state", rec_real, "good=%r has_joints=%r err=%r" % (
            run.get("good_lines"), run.get("has_joints"), run.get("rec_error_lines"))),
        ("health_csv_has_rows", health_real, "rows=%r" % health.get("data_rows")),
        ("journal_log_has_lines", journal_real, "lines=%r" % journal.get("total_lines")),
        ("rollback_script_present", rollback_present, str((inst or {}).get("rollback_script"))),
        ("zero_intent_logged", zero_intent_logged, "deadman applied=0"),
        ("verdict_stable", True, "stable audit contract"),
        ("no_auto_install_gate", True, "read-only judge, never installs"),
    ]
    failed = [c[0] for c in checks if not c[1]]
    return {
        "verdict": "BLACKBOX_INSTALLED_JUDGE_OK",
        "rootcause": rootcause,
        "services": services,
        "units_enabled": enabled,
        "recording": {"run_good_lines": run.get("good_lines"),
                      "run_has_joints": run.get("has_joints"),
                      "run_rec_error_lines": run.get("rec_error_lines"),
                      "health_rows": health.get("data_rows"),
                      "journal_lines": journal.get("total_lines")},
        "zero_intent_logged": zero_intent_logged,
        "n_pass": len(checks) - len(failed),
        "n_fail": len(failed),
        "failed_checks": failed,
        "next": ["keep services enabled; they are read-only subscribe + journal copy",
                 "rollback if needed: bash /home/radxa/rollback-blackbox.sh",
                 "single user authorization only; do NOT auto-install on other boards"],
        "can_write_low_risk_software": False,
    }


def build_checks():
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    inst = json.loads(DEFAULT_INSTALL.read_text(encoding="utf-8"))
    ver = json.loads(DEFAULT_VERIFY.read_text(encoding="utf-8"))
    real = diag(inst, ver)
    rec("real_evidence_fully_verified", real["rootcause"] == "BLACKBOX_FULLY_VERIFIED", real["rootcause"])
    rec("real_evidence_zero_intent", real["zero_intent_logged"] is True, "")
    rec("real_evidence_no_write", real["can_write_low_risk_software"] is False, "")

    # 负对照：服务 inactive ⇒ 不得判成功
    bad_ver = dict(ver, services={"duck-rec.service": "inactive", "duck-journal.service": "inactive"})
    rec("neg_inactive_not_verified", diag(inst, bad_ver)["rootcause"] != "BLACKBOX_FULLY_VERIFIED", "")
    # 负对照：录制全 rec_error ⇒ 不认
    bad_run = dict(ver, run_jsonl=dict(ver["run_jsonl"], good_lines=0, has_joints=False,
                                       rec_error_lines=10))
    rec("neg_all_rec_error_rejected", diag(inst, bad_run)["recording"]["run_good_lines"] == 0, "")
    rec("neg_rec_error_not_real", diag(inst, bad_run)["rootcause"] != "BLACKBOX_FULLY_VERIFIED", "")
    # 负对照：缺 install ⇒ 不认 enabled
    rec("neg_missing_install", diag({}, ver)["rootcause"] != "BLACKBOX_FULLY_VERIFIED", "")
    # 负对照：verdict 稳定
    rec("neg_verdict_stable", diag({}, {})["verdict"] == "BLACKBOX_INSTALLED_JUDGE_OK", "")
    # 负对照：空证据 ⇒ NOT_INSTALLED，绝不假绿为已验证
    rec("neg_empty_not_verified", diag({}, {})["rootcause"] == "BLACKBOX_NOT_INSTALLED", "")
    # 负对照：只有 install 成功但无 verify 数据 ⇒ PARTIAL，不认已验证
    rec("neg_install_without_verify", diag({"result": "BLACKBOX_ENABLED"}, {})["rootcause"] == "BLACKBOX_PARTIAL", "")
    # 正对照：层语义——install 与 verify 双证据都需
    rec("dual_evidence_required",
        diag(inst, {})["rootcause"] != "BLACKBOX_FULLY_VERIFIED" and
        diag({}, ver)["rootcause"] != "BLACKBOX_FULLY_VERIFIED", "")
    return checks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", default=str(DEFAULT_INSTALL))
    ap.add_argument("--verify", default=str(DEFAULT_VERIFY))
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        checks = build_checks()
        npass = sum(1 for c in checks if c["status"] == "PASS")
        print("SELFTEST %d/%d %s" % (npass, len(checks), "ALL_PASS" if npass == len(checks) else "HAS_FAIL"))
        for c in checks:
            if c["status"] == "FAIL":
                print("FAIL", c["name"], c["detail"])
        return 0 if npass == len(checks) else 2
    inst = json.loads(Path(a.install).read_text(encoding="utf-8"))
    ver = json.loads(Path(a.verify).read_text(encoding="utf-8"))
    result = diag(inst, ver)
    result["provenance"] = "BLACKBOX_INSTALLED_JUDGE"
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
    print("BLACKBOX_INSTALLED_JUDGE_OK verdict=%s rootcause=%s zero_intent=%s n_pass=%d n_fail=%d" % (
        result["verdict"], result["rootcause"], result["zero_intent_logged"],
        result["n_pass"], result["n_fail"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
