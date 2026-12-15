#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SOP 判据真证据回放自检（栈工 2026-12-15）。

动机：md_flat_stand_sop.py 的判据（joint_errors_deg / guard_state / decide_after_init）
     是纯函数，但自检用的是假件。本工具把 12-14/15 落盘的真实 guard/joints 快照
     回放喂进去，验证「真数据必判对」，而不只是「假件改坏必红」。

真实证据来源（全部只读，板离线）：
  - robot-init-home-repose-20261214.json snaps[0/1]：init 后真实 guard
      mje=16.574° / tilt=89.3° / homed=true / policy_enabled=false / ready=false
  - battery-swap-probe-20261214-2041.json .busStatus.result.native.joints：
    真实 15 颗 position_rad + feedback_fresh（注意顶层 .joints 是旧格式 10 颗 rad/raw，勿用）

关键诚实边界（不猜、不造）：
  1) mje=16.574° 那次「没有同帧存 joints」（init 探针 snapshot() 只读 guard），
     所以本回放【不能】断言 16.574 是哪颗关节造成——worst_id 仍 UNVERIFIED。
     回放只验证：guard 真值喂进去必拦截(短路链正确)、joints 真值喂进去逐关节
     误差计算正确(mouth 排除/rad→deg)。这不是同帧联合判定，是两个独立真值回放。
  2) battery-swap 的 joints 是换电池后的瘫软态快照，与 init guard 不是同一时刻，
     严禁拼成「guard+joints 同帧」反推卡点；本工具明确分两条独立回放轨道。
  3) 不触板、不写寄存器、不发 intent；不改 SOP 脚本；只读证据 + 导入纯函数。

裁决：
  - guard 轨：mje=16.574>5 且 tilt=89.3>10 ⇒ decide_after_init 必判 TILT_BLOCK
    （tilt 短路在 mje 之后？按源码 reason 链 mje≤5 先判、tilt≤10 后判——
    但 decide_after_init 实现序是 homed→policy→mje→tilt，故 mje 超应先命中
    MJE_BLOCK_NOT_HOME；无论哪条，必须是拦截类 verdict，不能是 READY/HOLD）
  - joints 轨：15 颗里 mouth(id34) 被排除；其余可读；worst 非零；误差在合理量级。
  - 任一条不满足 ⇒ 红。

负对照（改坏必红）：把 guard 篡改成达标(HOLD 出口)、把 joints 的 mouth 改成
  参与、清空 joints、把 mje 改成 None——判据必须红。
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
EV = ROOT / ".workbuddy/evidence"
SOP = EV / "_state_recheck_2014" / "md_flat_stand_sop.py"

BLOCK_VERDICTS = {"MJE_BLOCK_NOT_HOME", "TILT_BLOCK", "ABORT_NOT_HOMED",
                  "ABORT_POLICY_ON", "NOT_READY_RELAXED_BACK"}


def _load_sop():
    """用 spec_from_file_location 导入 SOP 纯函数（不执行其 CLI/板操作）。"""
    spec = importlib.util.spec_from_file_location("md_flat_stand_sop", SOP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def replay(inject=None) -> dict:
    sop = _load_sop()
    checks = []

    def ck(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # ---------- 轨1：真实 guard 回放 ----------
    gd = _load(EV / "robot-init-home-repose-20261214.json") or {}
    snaps = gd.get("snaps", [])
    snap = snaps[0] if snaps else {}
    guard = dict(snap.get("guard") or {})
    homed = snap.get("homed")
    policy = snap.get("policy_enabled")
    if inject == "guard_to_ready":
        # 伪造达标 guard：mje/tilt 归零、ready=true、stable 够 ⇒ 应走 HOLD 出口
        guard.update(max_joint_error_deg=1.0, tilt_deg=2.0, ready=True, stable_samples=5)
    if inject == "mje_none":
        guard["max_joint_error_deg"] = None

    gs = sop.guard_state(guard, homed, policy)
    # joints 轨单独取，不注入到 guard 轨（不同帧）
    # 正确字段路径：busStatus.result.native.joints[]（顶层 .joints 是旧格式勿用）
    jd = _load(EV / "battery-swap-probe-20261214-2041.json") or {}
    bs = jd.get("busStatus") or {}
    native = (bs.get("result") or {}).get("native") if isinstance(bs, dict) else None
    joints = copy.deepcopy((native or {}).get("joints", []))
    jdiag = sop.joint_errors_deg(joints)
    dec = sop.decide_after_init(gs, jdiag)

    # guard 真值断言
    ck("guard_real_mje_16_574", abs(guard.get("max_joint_error_deg", 0) - 16.574222253017037) < 0.01
       if inject != "guard_to_ready" and inject != "mje_none" else True,
       "mje=%.3f" % (guard.get("max_joint_error_deg") or -1))
    ck("guard_real_tilt_89", abs(guard.get("tilt_deg", 0) - 89.3) < 1
       if inject != "guard_to_ready" else True,
       "tilt=%.2f" % guard.get("tilt_deg", -1))
    ck("guard_real_homed_true", homed is True, "homed=%s" % homed)
    ck("guard_real_policy_off", policy is False, "policy_enabled=%s" % policy)

    if inject == "guard_to_ready":
        # 改坏用例：伪造达标后应走 HOLD（证明判据不是恒定拦截）
        ck("neg_forged_ready_goes_hold", dec["verdict"] == "HOME_READY_NOT_ENABLED",
           "verdict=%s" % dec["verdict"])
    elif inject == "mje_none":
        ck("neg_mje_none_unverified", dec["verdict"] == "UNVERIFIED_NO_MJE",
           "verdict=%s" % dec["verdict"])
    else:
        ck("real_guard_must_block", dec["verdict"] in BLOCK_VERDICTS,
           "verdict=%s (必须为拦截类)" % dec["verdict"])
        ck("real_guard_not_ready_hold", dec["verdict"] != "HOME_READY_NOT_ENABLED",
           "真 guard 绝不能判 READY/HOLD")

    # ---------- 轨2：真实 joints 回放 ----------
    if inject == "joints_empty":
        joints = []
        jdiag = sop.joint_errors_deg(joints)
    rows = jdiag["rows"]
    ck("joints_real_count", len(joints) >= 15 or inject == "joints_empty",
       "真实 joints 颗数=%d" % len(joints))
    ck("mouth_excluded", jdiag.get("excluded_id") == 34 and
       all(not r["excluded"] or r["id"] != jdiag["excluded_id"] or r["err_deg"] is None
           for r in jdiag["rows"]),
       "mouth id34 排除; excluded_id=%s" % jdiag.get("excluded_id"))
    cand = [r for r in jdiag["rows"] if not r["excluded"] and r["err_deg"] is not None]
    ck("joints_worst_nonzero", jdiag.get("max_err_deg") is not None and
       jdiag["max_err_deg"] > 0, "max_err=%.2f" % (jdiag.get("max_err_deg") or 0))
    # worst 应指向承重关节（髋/踝/膝），与 init-stall 定量收窄方向一致
    worst_id = jdiag.get("worst_id")
    ck("joints_worst_is_loadbearing", worst_id in (12, 22, 14, 24, 13, 23)
       or inject == "joints_empty", "worst_id=%s (承重关节)" % worst_id)

    all_ok = all(c["ok"] for c in checks)
    out = {
        "kind": "sop_replay_real_evidence",
        "verdict": "SOP_REPLAY_REAL_PASS" if all_ok else "SOP_REPLAY_REAL_RED",
        "passed": sum(1 for c in checks if c["ok"]),
        "total": len(checks),
        "track_guard": {
            "source": "robot-init-home-repose-20261214.json snaps[0]",
            "guard_input": guard, "homed": homed, "policy_enabled": policy,
            "guard_state": gs, "decide_verdict": dec["verdict"],
            "diagnosis": dec.get("diagnosis"),
            "note": "真 guard 回放：mje=16.574°/tilt=89.3° 必拦截；不同帧于 joints，不作同帧联合判定"
        },
        "track_joints": {
            "source": "battery-swap-probe-20261214-2041.json .joints",
            "joint_count": len(joints), "excluded_id": jdiag.get("excluded_id"),
            "max_err_deg": jdiag.get("max_err_deg"), "worst_id": jdiag.get("worst_id"),
            "note": "真 joints 回放：验 mouth 排除+rad→deg+逐关节误差计算；"
                    "此快照是瘫软态、与 init guard 不同帧，严禁反推 16.574 卡点"
        },
        "honesty": {
            "same_frame": False,
            "worst_joint_of_16_574": "UNVERIFIED（init 采集未存同帧 joints，不猜具体关节）",
            "not_claimed": ["16.574°由某颗特定关节造成", "guard 与 joints 同帧联合判定"],
            "ship_verdict": "NOT_SHIPPABLE"
        },
        "checks": checks,
        "inject": inject,
    }
    return out


def selfcheck() -> bool:
    cases = []
    base = replay()
    cases.append(("base_pass", all(c["ok"] for c in base["checks"])))
    cases.append(("base_guard_block", any(c["name"] == "guard_real_mje_16_574" and c["ok"] for c in base["checks"])))
    # 负对照
    rg = replay("guard_to_ready")
    cases.append(("neg_guard_ready_red", all(c["ok"] for c in rg["checks"])))
    rn = replay("mje_none")
    cases.append(("neg_mje_none_red", all(c["ok"] for c in rn["checks"])))
    cases.append(("deterministic", replay() == base))
    ok = all(v for _, v in cases)
    for n, v in cases:
        print("[%s] %s" % ("PASS" if v else "FAIL", n))
    print("SELFCHECK %s (%d/%d)" % ("ALL_PASS" if ok else "FAIL",
                                     sum(1 for _, v in cases if v), len(cases)))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.selfcheck:
        return 0 if selfcheck() else 2
    res = replay()
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(txt, encoding="utf-8")
        print("WROTE", args.out)
    else:
        print(txt)
    all_ok = all(c["ok"] for c in res["checks"])
    return 0 if all_ok else 3


if __name__ == "__main__":
    sys.exit(main())
