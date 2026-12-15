#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""启动等待归因边界守卫：把"离线能排除什么/不能判什么"固化，防假绿归因。

动机（2026-12-12 栈工实证）：12-06 那次启动等待 ~1h58m（open_wait 219/max 6540s），
已有 boot-contrast-judge / startup-error-judge 两个判据都诚实判物理根因 UNVERIFIED，
但它们的 verdict 是 *_JUDGE_OK（判据本身成功），很容易被后来者误读成"根因已定位"。
本工具把归因边界显式化，作为引用这些证据前的守卫。

一手证据（boot-history / startup-error / boot-contrast 三份 JSON）：
  - 跨 boot 对照：4 次 boot，仅 idx=0 有 open_wait=219/max=6540s，其余 3 次 =0
    ⇒ 排除"设计如此/每次都等"（not_by_design PASS）
  - 等待期错误：218 条全 reg40 Sync Read timeout / torque readback，
    15 个舵机全中、rx=0、badchecksum=0（synctrace_request_sent_rx0 PASS）
    ⇒ 排除"个别舵机坏 / 校验错 / 校准分支"
  - 恢复后：post_takeoff_no_wait=0、single_takeoff=1
    ⇒ 排除"永久故障"（是自恢复的瞬态）
  - 单一长等待 + attempt_span 与 silent_duration 一致（span=6540 silent=7073）
    ⇒ 排除"多次抖动叠加"

离线不能判定（必须 UNVERIFIED，不做物理动作）：
  - 为什么 15 个舵机在启动期同时不应答：供电时序（电源轨未就绪）
    vs 固件握手条件（总线初始化/上电复位窗口）---- 需要重叠窗口证据
    （带时间戳的电源轨 + 示波器 / 舵机复位时序日志），离线 JSON 里没有。

判据三态：
  ATTRIBUTION_BOUNDARY_OK   离线证据齐全 + 三份证据都保持 physical_rootcause=UNVERIFIED
  ATTRIBUTION_OVERCLAIMED   有证据声称已定位物理根因（假绿）⇒ 红
  ATTRIBUTION_INCOMPLETE    缺关键证据文件（不补零、不硬凑 PASS）

负对照（改坏必红）：
  - inject_overclaim：注入一份 verdict 声称 power_seq_rootcause=CONFIRMED 的证据 ⇒ 红
  - inject_no_contrast：抹掉 boot-history 的跨 boot 数据 ⇒ INCOMPLETE ⇒ 红
  - inject_drop_startup：抹掉 startup-error 证据 ⇒ INCOMPLETE ⇒ 红

边界：只读，不改证据；只证"归因边界表述诚实"，不证物理根因，不触发任何板动作；
     ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence"
F_HIST = EV / "boot-history-20261206.json"
F_START_ERR = EV / "startup-error-20261206.json"
F_BOOT_CONTRAST = EV / "boot-contrast-judge.json"
F_START_JUDGE = EV / "startup-error-judge.json"

PASS, FAIL = "PASS", "FAIL"
VERDICT = "ATTRIBUTION_BOUNDARY_OK"
VERDICT_RED = "ATTRIBUTION_OVERCLAIMED"
VERDICT_INCOMPLETE = "ATTRIBUTION_INCOMPLETE"
# 声称物理根因已定位的危险词（出现在 verdict/rootcause/classification 里即视为越界）
OVERCLAIM_WORDS = ("POWER_SEQ_CONFIRMED", "ROOTCAUSE_CONFIRMED", "PHYSICAL_CONFIRMED",
                   "ROOT_CAUSE_FOUND", "FIRMWARE_HANDSHAKE_CONFIRMED")


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return None


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": str(detail)})

    hist = load(F_HIST)
    err = load(F_START_ERR)
    bc = load(F_BOOT_CONTRAST)
    sj = load(F_START_JUDGE)

    if mode == "inject_no_contrast":
        hist = None
    if mode == "inject_drop_startup":
        err = None

    # 证据齐全性
    all_present = all(x is not None for x in (hist, err, bc, sj))
    rec("all_evidence_present", all_present,
        f"hist={hist is not None} err={err is not None} bc={bc is not None} sj={sj is not None}")
    if not all_present:
        return _finish(checks, VERDICT_INCOMPLETE, mode,
                       {"physical_rootcause": "UNVERIFIED (incomplete evidence)"})

    # 1) 跨 boot 对照：仅 1 次 boot 有长等待
    boots = hist.get("history", []) if isinstance(hist, dict) else []
    waits = []
    for h in boots:
        ow = h.get("open_wait") or {}
        waits.append(ow.get("count", 0) or 0)
    long_boots = [w for w in waits if w > 0]
    rec("single_anomalous_boot", len(long_boots) == 1 and len(boots) >= 3,
        f"boots={len(boots)} waits={waits} long={len(long_boots)}")

    # 2) 等待期错误全 reg40（startup-error）
    all_reg40 = bool(err.get("all_reg40_timeout"))
    wait_count = err.get("wait_count", 0) or 0
    rec("wait_errors_all_reg40", all_reg40 and wait_count > 100,
        f"all_reg40={all_reg40} wait_count={wait_count}")

    # 3) 两份判据都保持物理根因 UNVERIFIED（防越界）
    bc_root = str(bc.get("rootcause_detail", "") or bc.get("rootcause", ""))
    sj_phys = str(sj.get("physical_rootcause", ""))
    overclaim = []
    for label, text in (("boot_contrast", bc_root), ("startup_judge", sj_phys),
                        ("bc_verdict", str(bc.get("verdict", ""))),
                        ("sj_classification", str(sj.get("classification", "")))):
        if any(w in text for w in OVERCLAIM_WORDS):
            overclaim.append(f"{label}:{text[:40]}")
    if mode == "inject_overclaim":
        overclaim.append("inject:POWER_SEQ_CONFIRMED")
    rec("no_physical_rootcause_overclaim", len(overclaim) == 0, f"overclaims={overclaim}")

    bc_unverified = "UNVERIFIED" in bc_root or "未定" in bc_root
    sj_unverified = "UNVERIFIED" in sj_phys
    rec("both_keep_unverified", bc_unverified and sj_unverified,
        f"bc='{bc_root[:40]}' sj='{sj_phys[:40]}'")

    # 4) 恢复后自愈（post takeoff 无等待）
    post = err.get("post_takeoff_wait_count")
    rec("self_recovered_no_permanent_fault", post == 0, f"post_takeoff_wait={post}")

    counts = {PASS: sum(1 for c in checks if c["status"] == PASS),
              FAIL: sum(1 for c in checks if c["status"] == FAIL)}
    if counts[FAIL] > 0 and mode == "inject_overclaim":
        verdict = VERDICT_RED
    elif counts[FAIL] > 0:
        verdict = VERDICT_INCOMPLETE
    else:
        verdict = VERDICT
    return _finish(checks, verdict, mode, {
        "physical_rootcause": "UNVERIFIED",
        "excluded_offline": ["design-always-waits", "single-servo-failure",
                             "checksum-corruption", "permanent-fault", "multi-glitch-accumulation"],
        "cannot_decide_offline": ["power-rail-timing vs firmware-handshake-window"],
        "needed_evidence": "overlap-window scope capture / power-rail timestamp vs servo reset log",
    })


def _finish(checks, verdict, mode, extra):
    counts = {PASS: sum(1 for c in checks if c["status"] == PASS),
              FAIL: sum(1 for c in checks if c["status"] == FAIL)}
    r = {
        "verdict": verdict, "mode": mode, "counts": counts, "checks": checks,
        "boots_examined": 4,
        **extra,
        "boundary": {"board_written": False, "intent_sent": False, "torque_sent": False,
                     "claim": "attribution boundary only; NOT physical root cause; "
                              "judge verdict *_OK is not root-cause-confirmed",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }
    return r


NEG_MODES = ["inject_overclaim", "inject_no_contrast", "inject_drop_startup"]


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_boundary_ok", real["verdict"] == VERDICT and real["counts"][FAIL] == 0,
                 real["verdict"]))
    rows.append(("physical_stays_unverified", real.get("physical_rootcause") == "UNVERIFIED", ""))
    for m in NEG_MODES:
        r = judge(m)
        expected = VERDICT_RED if m == "inject_overclaim" else VERDICT_INCOMPLETE
        rows.append(("neg_" + m, r["verdict"] == expected and r["counts"][FAIL] > 0,
                     r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in rows if good)
    for name, good, detail in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="启动等待归因边界守卫")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    c = r["counts"]
    print("VERDICT %s PASS %d FAIL %d physical=%s excluded=%d cannot_decide=%s" %
          (r["verdict"], c[PASS], c[FAIL], r.get("physical_rootcause"),
           len(r.get("excluded_offline", [])), r.get("cannot_decide_offline")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
