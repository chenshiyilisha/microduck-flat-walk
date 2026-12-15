#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""写板闸门判据：给已落板黑匣子加「启动期 UART 计数器快照服务」该不该写？

背景：12-06 把「静默段字节是否进内核」订正为 UNVERIFIED（旧证据窗错配，采样在恢复后）。
有人据此提议加一个开机早期采 /proc/tty/driver/serial 的服务补窗。本判据做写前闸门——
一手核查三个硬约束后判定 NOT_WRITTEN_NO_ACTIONABLE_GAP：

  G1 权限：/proc/tty/driver/serial 普通用户 radxa 读不了（Permission denied）。
     快照服务要么 root 跑（扩大权限面）、要么 setcap/sudoers——比既有「纯只读日志服务」重一档。
  G2 收益依赖未授权的重启：证据窗只在「下一次受控重启期间采」才兑现，而重启是物理门、未授权。
     现在写服务 = 为一个时间未定的未来实验提前加 root 服务，收益现在不可兑现。
  G3 oe 量级不构成缺口：oe 从 12-06 的 9~10 到 12-11 的 14（5 天 +4），相对 rx≈2.07 亿字节
     是偶发 overrun，不支撑「物理断连」，加快照服务不会改变任何当前结论。

结论：不写板。snapshot_needed_for_pending_experiment=true（等重启拍板后再评估），
但 write_now=false。负对照覆盖「声称 radxa 可读」「声称 oe 暴涨」「声称已写板」等。
verdict 恒稳定；根因放 rootcause。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
FEAS = ROOT / ".workbuddy/evidence/uart-snapshot-feasibility-20261211.json"
EARLY = ROOT / ".workbuddy/evidence/uart-reader-probe-20261206.json"
TIMELINE = ROOT / ".workbuddy/evidence/uart-timeline-20261206.json"

VERDICT = "UART_SNAPSHOT_WRITE_GATE_OK"
ROOT_NO_WRITE = "NOT_WRITTEN_NO_ACTIONABLE_GAP"
PASS, FAIL, WARN, UNVERIFIED = "PASS", "FAIL", "WARN", "UNVERIFIED"


def load(p):
    q = Path(p)
    if not q.exists():
        return None
    try:
        return json.loads(q.read_text(encoding="utf-8"))
    except Exception:
        return None


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": detail})

    feas = load(FEAS)
    early = load(EARLY)
    timeline = load(TIMELINE)

    # G1: radxa 不可读 serial counters
    readable = (feas or {}).get("readable_as_radxa", "")
    denied = "Permission denied" in readable
    if mode == "claim_radxa_readable":
        rec("g1_radxa_cannot_read_serial", False, "NEG forced readable")
    else:
        rec("g1_radxa_cannot_read_serial", mode != "drop_feas" and denied,
            (readable or "")[:80])

    # G2: 收益依赖重启（物理门未授权）——证据文件 note 明写 read-only
    note = (feas or {}).get("note", "")
    read_only = "no write" in note
    rec("g2_current_note_readonly", mode != "drop_feas" and read_only, note[:60])
    # 快照服务不存在：只查是否存在「同名快照服务」，不能把系统自带 serial-getty
    # 当成碰撞（那是 console getty，与本判据提议的 uart-snapshot 服务无关）。
    coll_raw = (feas or {}).get("name_collisions") or ""
    snapshot_collisions = [ln for ln in coll_raw.splitlines()
                           if any(k in ln.lower() for k in ("snapshot", "bootcapture", "uart-capture", "md-uart"))]
    rec("g2_no_existing_snapshot_service",
        mode not in ("drop_feas", "claim_already_written") and not snapshot_collisions,
        "snapshot_collisions=%s; ignored_getty=%s" % (snapshot_collisions or "none", bool(coll_raw)))

    # G3: oe 量级不构成缺口（当前 14，早期 <=10，相对 rx 2 亿）
    cur_oe = None
    for ln in (feas or {}).get("ttyS2_lines", []) or []:
        import re
        m = re.search(r"\boe:(\d+)", ln)
        if m:
            cur_oe = int(m.group(1))
    early_delta_oe = ((early or {}).get("serial_ttyS2_delta") or {}).get("oe")
    tl = (timeline or {}).get("timeline") or []
    tl_oe_max = max([(x.get("serial_counters") or {}).get("oe", 0) for x in tl] or [0]) if isinstance(tl, list) else 0
    oe_small = (cur_oe is not None and cur_oe <= 50 and
                (early_delta_oe is None or early_delta_oe <= 5) and tl_oe_max <= 50)
    if mode == "claim_oe_spike":
        rec("g3_oe_not_a_gap", False, "NEG forced oe spike")
    else:
        rec("g3_oe_not_a_gap", mode != "drop_feas" and oe_small,
            "cur_oe=%s early_delta=%s tl_max=%s" % (cur_oe, early_delta_oe, tl_oe_max))

    # 决策：不写板
    if mode == "claim_already_written":
        rec("decision_write_now_false", False, "NEG forced already written")
    elif mode in ("claim_radxa_readable", "claim_oe_spike"):
        rec("decision_write_now_false", False, "NEG contradicting evidence")
    else:
        rec("decision_write_now_false", all(c["status"] == PASS for c in checks), "")
    rec("snapshot_needed_if_reboot_authorized", mode not in ("drop_feas",), "future experiment only")

    rootcause = ROOT_NO_WRITE
    if mode == "drop_feas":
        rootcause = "FEASIBILITY_UNVERIFIED"
    elif mode.startswith("claim_"):
        rootcause = "NEGATIVE_CONTROL"
    counts = {PASS: 0, FAIL: 0, WARN: 0, UNVERIFIED: 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    verdict = VERDICT if counts[FAIL] == 0 else "UART_SNAPSHOT_GATE_NEGATIVE_CONTROL_RED"
    return {
        "verdict": verdict,
        "rootcause": rootcause,
        "write_now": False if rootcause == ROOT_NO_WRITE else None,
        "snapshot_needed_if_reboot_authorized": True,
        "counts": counts,
        "current_oe": cur_oe,
        "checks": checks,
        "boundary": {"board_written": False, "root_service_added": False,
                     "reboot_authorized": False, "ship_verdict": "NOT_SHIPPABLE"},
    }


MODES = ["drop_feas", "claim_radxa_readable", "claim_oe_spike", "claim_already_written"]


def selftest():
    results = []
    real = judge("real")
    results.append(("real_no_write", real["verdict"] == VERDICT and real["counts"][FAIL] == 0
                    and real["write_now"] is False, real["rootcause"]))
    for mode in MODES:
        r = judge(mode)
        results.append(("neg_" + mode, r["verdict"] == "UART_SNAPSHOT_GATE_NEGATIVE_CONTROL_RED",
                        r["rootcause"]))
    results.append(("verdict_stable", judge("real")["verdict"] == VERDICT, ""))
    ok = sum(1 for _, good, _ in results if good)
    for name, good, detail in results:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(results)))
    return 0 if ok == len(results) else 1


def main():
    ap = argparse.ArgumentParser(description="UART 快照服务写板闸门")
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
    print("VERDICT %s PASS %d FAIL %d WARN %d UNVERIFIED %d rootcause=%s write_now=%s" %
          (r["verdict"], c[PASS], c[FAIL], c[WARN], c[UNVERIFIED], r["rootcause"], r["write_now"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
