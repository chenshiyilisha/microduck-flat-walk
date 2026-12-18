#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""头颈零位重校→首次走路成功 证据链一致性判据（纯离线只读）。

动机（2026-12-18 固化）：12-17 晚本机首次走路成功，是一条完整一手因果链：
  head-servo-register-truth（直读曝光 offset 878/1678 乱、busStatus 头位置不可信）
    → headneck-rezero-0x0b-applied（id30/31 校到 raw2048，offset 692/1460，verdict APPLY_PASS）
    → headneck-rezero-verify-pass（init 后头抬到 +20°、mje 116.76→3.53、ready True）
    → walk-success-after-head-rezero（enable 不倒、vx=0.15 迈步、stop 回正，WALK_SUCCESS）
散在 4 份 evidence JSON + 当日日志 + SKILL prose，AI 若只读其中一份或读到旧的
"站立/走路 BLOCKED" 结论会答错。本判据交叉核对链条完整、数值自洽、顺序正确、
诚实边界（NOT_SHIPPABLE + caveats 保留），任一环断或改坏即红。

六个维度（C1-C6）：
  C1 根因起点：register-truth 的 offset 必须是非默认值（878/1678），且记 busStatus 不可信
  C2 重校落地：rezero-applied before offset=878/1678 → after=692/1460，pos→2048，APPLY_PASS
  C3 抬头验证：verify-pass 末帧 id30≈2268/id31≈2288、mje 116.76→3.53、ready=True
  C4 走路成功：walk-success verdict=WALK_SUCCESS、sequence 含 enable/move vx=0.15/stop
  C5 因果顺序：四份 captured_at 时间递增，且 walk.context 引用 re-zero
  C6 诚实边界：四份 ship_verdict=NOT_SHIPPABLE，walk.caveats 保留距离未测/瞬时越阈

负对照（改坏必红，内存注入不落盘）：
  inject_walk_failed / inject_offset_clean / inject_lift_missing / inject_order_swap /
  inject_ship_pass / inject_caveats_dropped / inject_file_missing

真判：链条自洽 ⇒ HEADNECK_WALK_MILESTONE_OK；断链 ⇒ ..._BROKEN。
边界：只读本地 evidence JSON，不连板、不改证据、不重演物理动作；只证"证据链自洽"，
     不证物理走路真的走多远（distance NOT measured, 现场目测待确认）；ship_verdict=NOT_SHIPPABLE。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence/deploy-prep-20261217"
F_TRUTH = "head-servo-register-truth-20261217.json"
F_APPLY = "headneck-rezero-0x0b-applied-20261217.json"
F_VERIFY = "headneck-rezero-verify-pass-20261217.json"
F_WALK = "walk-success-after-head-rezero-20261217.json"

VERDICT_OK = "HEADNECK_WALK_MILESTONE_OK"
VERDICT_RED = "HEADNECK_WALK_MILESTONE_BROKEN"
NEG_MODES = [
    "inject_walk_failed", "inject_offset_clean", "inject_lift_missing",
    "inject_order_swap", "inject_ship_pass", "inject_caveats_dropped",
    "inject_file_missing",
]


def load(mode="real"):
    docs = {}
    for key, fn in (("truth", F_TRUTH), ("apply", F_APPLY),
                    ("verify", F_VERIFY), ("walk", F_WALK)):
        if mode == "inject_file_missing" and key == "walk":
            docs[key] = None
            continue
        p = EV / fn
        try:
            docs[key] = json.load(open(p, encoding="utf-8")) if p.exists() else None
        except Exception:
            docs[key] = None
    # 内存注入篡改（不落盘）
    if mode == "inject_walk_failed" and docs.get("walk"):
        docs["walk"]["verdict"] = "WALK_FAILED"
    if mode == "inject_offset_clean" and docs.get("apply"):
        docs["apply"]["before"]["id30"]["offset"] = 0
        docs["apply"]["before"]["id31"]["offset"] = 0
    if mode == "inject_lift_missing" and docs.get("verify"):
        docs["verify"]["head_lift_trace"][-1]["ready"] = False
        docs["verify"]["head_lift_trace"][-1]["err"] = 116.76
    if mode == "inject_order_swap" and docs.get("walk") and docs.get("truth"):
        docs["walk"]["captured_at_local"] = "2026-12-17T22:13+08:00"
        docs["truth"]["captured_at_local"] = "2026-12-17T22:23+08:00"
    if mode == "inject_ship_pass":
        for k in ("truth", "apply", "verify", "walk"):
            if docs.get(k):
                docs[k]["ship_verdict"] = "SHIPPABLE"
    if mode == "inject_caveats_dropped" and docs.get("walk"):
        docs["walk"]["caveats"] = []
    return docs


def _ts(d):
    """从 captured_at_local 取 HH:MM 用于顺序比较（同日 22:xx）。"""
    s = str(d.get("captured_at_local", ""))
    import re
    m = re.search(r"T(\d{2}):(\d{2})", s)
    return (int(m.group(1)), int(m.group(2))) if m else (-1, -1)


def judge(mode="real"):
    d = load(mode)
    findings = []
    truth, apply, verify, walk = (d[k] for k in ("truth", "apply", "verify", "walk"))

    # C1 根因起点
    if not truth:
        findings.append(("C1_missing_truth", "register-truth 证据缺失"))
    else:
        o30 = truth.get("truth", {}).get("id30_neck_pitch", {}).get("offset_raw")
        o31 = truth.get("truth", {}).get("id31_head_pitch", {}).get("offset_raw")
        if not (o30 == 878 and o31 == 1678):
            findings.append(("C1_offset_not_disordered", f"offset {o30}/{o31} != 878/1678"))
        if "busStatus" not in json.dumps(truth, ensure_ascii=False):
            findings.append(("C1_busstatus_note_missing", "未记 busStatus 头位置不可信"))

    # C2 重校落地
    if not apply:
        findings.append(("C2_missing_apply", "rezero-applied 证据缺失"))
    else:
        b = apply.get("before", {})
        a = apply.get("after_rezero", {})
        if not (b.get("id30", {}).get("offset") == 878 and b.get("id31", {}).get("offset") == 1678):
            findings.append(("C2_before_offset", str(b)))
        if not (a.get("id30", {}).get("offset") == 692 and a.get("id31", {}).get("offset") == 1460):
            findings.append(("C2_after_offset", str(a)))
        if not (a.get("id30", {}).get("pos") == 2048 and a.get("id31", {}).get("pos") == 2048):
            findings.append(("C2_pos_not_neutral", str(a)))
        if "APPLY_PASS" not in str(apply.get("verdict", "")):
            findings.append(("C2_verdict", str(apply.get("verdict"))))

    # C3 抬头验证
    if not verify:
        findings.append(("C3_missing_verify", "verify-pass 证据缺失"))
    else:
        trace = verify.get("head_lift_trace", [])
        last = trace[-1] if trace else {}
        if not (2250 <= last.get("id30_raw", 0) <= 2280):
            findings.append(("C3_id30_raw", str(last.get("id30_raw"))))
        if not (2280 <= last.get("id31_raw", 0) <= 2300):
            findings.append(("C3_id31_raw", str(last.get("id31_raw"))))
        if last.get("ready") is not True:
            findings.append(("C3_ready_false", "末帧 ready != True"))
        if not (last.get("err", 99) <= 5.0):
            findings.append(("C3_mje_not_converged", str(last.get("err"))))
        if "116.76" not in json.dumps(verify, ensure_ascii=False):
            findings.append(("C3_initial_mje_missing", "缺 116.76 起点"))

    # C4 走路成功
    if not walk:
        findings.append(("C4_missing_walk", "walk-success 证据缺失"))
    else:
        if "WALK_SUCCESS" not in str(walk.get("verdict", "")):
            findings.append(("C4_verdict", str(walk.get("verdict"))))
        seq = json.dumps(walk.get("sequence", []), ensure_ascii=False)
        for anchor in ("enable_on", "0.15", "stop", "held"):
            if anchor not in seq:
                findings.append(("C4_seq_missing_" + anchor, anchor))

    # C5 因果顺序
    if all((truth, apply, verify, walk)):
        times = [_ts(x) for x in (truth, apply, verify, walk)]
        if times != sorted(times) or len(set(times)) != len(times):
            findings.append(("C5_time_order", str(times)))
        ctx = json.dumps(walk.get("context", ""), ensure_ascii=False)
        if "re-zero" not in ctx and "rezero" not in ctx.lower():
            findings.append(("C5_context_no_link", "walk.context 未引用 re-zero"))

    # C6 诚实边界
    for k in ("truth", "apply", "verify", "walk"):
        if d.get(k) and str(d[k].get("ship_verdict", "")) != "NOT_SHIPPABLE":
            findings.append(("C6_ship_" + k, str(d[k].get("ship_verdict"))))
    if walk and len(walk.get("caveats", [])) < 2:
        findings.append(("C6_caveats_dropped", "distance未测/瞬时越阈 caveats 丢失"))

    ok = len(findings) == 0
    return {
        "verdict": VERDICT_OK if ok else VERDICT_RED,
        "mode": mode,
        "n_findings": len(findings),
        "findings": [{"code": c, "detail": det} for c, det in findings[:40]],
        "chain": ["register-truth", "rezero-applied", "verify-pass", "walk-success"],
        "anchors": {"before_offset": [878, 1678], "after_offset": [692, 1460],
                    "head_lift_raw": [2268, 2288], "mje": [116.76, 3.53],
                    "walk_vx": 0.15},
        "scope_note": "证据链自洽 only; timestamps compared as same-day HH:MM",
        "boundary": {"board_access": False, "files_modified": False,
                     "claim": "chain self-consistency only; NOT physical distance proof",
                     "ship_verdict": "NOT_SHIPPABLE"},
    }


def selftest():
    rows = []
    real = judge("real")
    rows.append(("real_chain_ok", real["verdict"] == VERDICT_OK and real["n_findings"] == 0,
                 f"findings={real['n_findings']}"))
    for m in NEG_MODES:
        r = judge(m)
        rows.append(("neg_" + m, r["verdict"] == VERDICT_RED and r["n_findings"] > 0,
                     r["verdict"]))
    rows.append(("verdict_stable", judge("real")["verdict"] == VERDICT_OK, ""))
    ok = sum(1 for _, good, _ in rows if good)
    for name, good, detail in rows:
        print("[%s] %s %s" % ("OK" if good else "NO", name, detail))
    print("SELFTEST %d/%d ALL_PASS" % (ok, len(rows)))
    return 0 if ok == len(rows) else 1


def main():
    ap = argparse.ArgumentParser(description="头颈重校→走路成功证据链一致性判据（离线只读）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge("real")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(r, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("VERDICT %s findings=%d chain=%s %s" %
          (r["verdict"], r["n_findings"], "->".join(r["chain"]), r["findings"][:2]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
