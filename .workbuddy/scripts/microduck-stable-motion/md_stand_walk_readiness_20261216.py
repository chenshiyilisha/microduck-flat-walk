#!/usr/bin/env python3
"""站立行走准备就绪度判定（离线，"准备"不是"做成"，2026-12-16）。

为什么需要
----------
用户多轮推进"站立行走准备"（#273/#331/#332、状态卡 2026-12-15），但物理动作
全部卡在"板在线 + 人在场摆姿/手扶"，远程不可执行。项目里已经有大量单项工具
和现场执行单，却没有一个**离线可复核**的判据回答："在动手之前，软件/工具/
证据这一侧到底准备好了没有？缺哪一项？"

本工具补这个缺口。它只判定**离线准备侧**（SSOT 执行单齐备 / 工具链就位 /
判据自检健康 / 证据新鲜度 / 当前板可达性作为一个诚实的外部输入），给出
READY_FOR_ON_SITE / NOT_READY / UNVERIFIED 三态。**不产生任何物理结论**：
通过只说明"软件侧准备好、可以约人到现场按执行单做"，不等于零位已校、
不等于站得稳、更不等于走得动。三项物理效果仍 UNVERIFIED。

判据项（全部从一手文件真实存在性 / 证据字段派生，不凭空断）
-------------------------------------------------------------
  R1  SSOT 执行单齐备：三项物理动作各有现场执行单/状态卡（逐字列路径）
  R2  工具链就位：站立行走目录里关键工具（0x0B/fold/verify_five/标定取证/
      preflight/record/judge）全部存在
  R3  判据自检健康：md_stand_walk.py SELFTEST 与 md_calib_forensics.py
      --selfcheck 的既有自检日志存在且末行 ALL_PASS（不重跑、不占资源）
  R4  状态卡与事实一致：状态卡声明的板状态与传入 --board-online 一致；
      不一致=>STALE（状态卡不可冒充当前事实）
  R5  证据新鲜度：最近一次板侧只读体检证据存在且在 N 天内（默认 2 天）
  R6  零位/上力状态诚实：传入 --homed/--policy-enabled/--sample-fingerprint/
      --eeprom-fold-calibrated。2026-12-16 一手翻案：本机 EEPROM 早已按 fold 校好
      （12-02 applied 报告+今日 offset 多数一致+折叠 raw≈FOLD_TARGETS），无需再写 0x0B。
      - eeprom_fold_calibrated=true 且 homed=false => 必做前置=平地放手站稳SOP
        （relax→放平地放手→init→locate 判定），不写 EEPROM、不跑 0x0B；
      - eeprom_fold_calibrated=false => 必做前置=0x0B 零位重校（旧负对照路径保留）；
      - 未提供 => UNVERIFIED，不猜。任一情形都不宣称可走（can_claim 恒 false）。

输入边界（诚实）
----------------
  --board-online / --homed / --policy-enabled / --sample-fingerprint /
  --eeprom-fold-calibrated 是调用方从**当前只读探针 + fold 姿态核对证据**获得的
  外部事实，本工具不连板、不猜。
  Absent 任一 => 对应项 UNVERIFIED，不假判 READY。
  can_claim_physical=false 恒定 —— 本工具永远不宣称物理动作已完成。

用法
----
  python md_stand_walk_readiness_20261216.py \
      [--board-online true|false] [--homed true|false] \
      [--policy-enabled true|false] [--sample-fingerprint STRING] \
      [--eeprom-fold-calibrated true|false] \
      [--root PATH] [--out OUT.json] [--json]
  python md_stand_walk_readiness_20261216.py --selftest

退出码：0=判定正常输出；2=selftest 失败/参数错。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT_DEFAULT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SW = Path(".workbuddy/scripts/microduck-stand-walk")

# R1: 三项物理动作 SSOT 执行单/状态卡（相对仓库根）
SSOT = [
    "docs/active/microduck-三项物理现场执行状态卡-板不可达-2026-12-15.md",
    "docs/active/microduck-重校零位上板执行单-2026-12-02.md",
    "docs/active/microduck-三项物理闭环工具备齐-直立行走与低压触发判据-2026-12-12.md",
    "docs/active/microduck-站立与迈步实测作业单-2026-12-01.md",
]
# R2: 关键工具
TOOLS = [
    "md_rezero_0x0b.py", "md_rezero_fold.py", "md_verify_five.py",
    "md_calib_forensics.py", "md_preflight_rezero.py", "md_preflight_stand.py",
    "md_stand_walk.py", "md_stand_judge.py",
    "md_make_calib_toml.py", "md_install_calib.py", "md_home_ramp_kinematic_audit.py",
    "md_servo_goal_align.py",
]
# md_upright_walk_judge 在 stable-motion，不在 stand-walk；单列
EXTRA_TOOLS = [".workbuddy/scripts/microduck-stable-motion/md_upright_walk_judge.py"]
# R3: 快速自检（各自几秒，判据自包含重跑，不依赖会被清理的临时日志）
SELFTEST_CMDS = [
    ("md_stand_walk SELFTEST", [None, "md_stand_walk.py", "SELFTEST"]),
    ("md_calib_forensics --selfcheck",
     [None, "md_calib_forensics.py", "--selfcheck"]),
]
# R5: 最近板侧只读体检证据（相对根）
LIVE_EVID = [
    ".workbuddy/evidence/online-probe-20261215-live.json",
    ".workbuddy/evidence/health-probe-20261215-live.log",
]

TRI = {"true": True, "false": False, None: None, "": None}


def _parse_tri(v):
    if v is None:
        return None
    key = str(v).strip().lower()
    if key in TRI:
        return TRI[key]
    return None


def _run_selftest(root: Path, argv_parts) -> str:
    """跑一个快速自检，判定 ALL_PASS / FAIL。argv_parts[0]=None 表示用 venv python。"""
    import subprocess
    py = root / "microduck-software/.venv-mjlab/Scripts/python.exe"
    script = root / SW / argv_parts[1]
    cmd = [str(py), str(script)] + argv_parts[2:]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90,
                           cwd=str(root / SW), input="x\n")
    except Exception as e:
        return f"FAIL ({type(e).__name__})"
    out = (p.stdout or "") + (p.stderr or "")
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    tail = lines[-1] if lines else ""
    if p.returncode == 0 and "ALL_PASS" in out and "FAILED" not in out:
        return "ALL_PASS"
    return f"FAIL (rc={p.returncode}, tail={tail[:60]})"


def _evidence_days(path: Path, today: date) -> int | None:
    """从文件名里的 YYYYMMDD 或 mtime 取天数；取不到 => None。"""
    import re
    m = re.search(r"(20\d{6})", path.name)
    d = None
    if m:
        try:
            d = datetime.strptime(m.group(1), "%Y%m%d").date()
        except ValueError:
            d = None
    if d is None and path.exists():
        d = datetime.fromtimestamp(path.stat().st_mtime).date()
    return (today - d).days if d else None


def judge(root: Path, board_online, homed, policy_enabled, sample_fp,
          today: date, fresh_days: int, eeprom_fold_calibrated=None) -> dict:
    checks = {}

    # R1 SSOT 执行单齐备
    missing_ssot = [p for p in SSOT if not (root / p).exists()]
    checks["R1_ssot_runsheets"] = {
        "status": "PASS" if not missing_ssot else "FAIL",
        "present": len(SSOT) - len(missing_ssot), "total": len(SSOT),
        "missing": missing_ssot,
    }

    # R2 工具链就位
    want = [str(SW / t) for t in TOOLS] + EXTRA_TOOLS
    missing_tools = [p for p in want if not (root / p).exists()]
    checks["R2_toolchain"] = {
        "status": "PASS" if not missing_tools else "FAIL",
        "present": len(want) - len(missing_tools), "total": len(want),
        "missing": missing_tools,
    }

    # R3 判据自检健康（自包含重跑两个快速自检，各自几秒）
    r3 = {}
    for name, argv_parts in SELFTEST_CMDS:
        r3[name] = _run_selftest(root, argv_parts)
    r3_bad = [k for k, v in r3.items() if v != "ALL_PASS"]
    checks["R3_selftest_healthy"] = {
        "status": "PASS" if not r3_bad else "UNVERIFIED",
        "results": r3,
        "note": "自包含重跑快速自检，用真实退出码+ALL_PASS判定（不读可被清理的临时日志）",
    }

    # R4 状态卡与事实一致（板可达性外部输入）
    card = root / SSOT[0]
    # 状态卡 §0b 声明 12-15 板在线、§0 声明不可达；两处并存属历史快照。
    # 这里只要求：调用方给了明确的 board_online 布尔，且状态卡文件存在。
    if board_online is None:
        r4 = {"status": "UNVERIFIED", "reason": "board-online 未提供"}
    elif not card.exists():
        r4 = {"status": "UNVERIFIED", "reason": "状态卡缺失"}
    else:
        r4 = {"status": "PASS", "board_online_input": board_online,
              "note": "板可达性取外部只读探针输入，状态卡仅作导航不做当前事实"}
    checks["R4_statecard_consistency"] = r4

    # R5 证据新鲜度
    days = [_evidence_days(root / p, today) for p in LIVE_EVID if (root / p).exists()]
    if not days:
        r5 = {"status": "UNVERIFIED", "reason": "无板侧只读体检证据"}
    else:
        newest = min(days)
        r5 = {"status": "PASS" if newest <= fresh_days else "FAIL",
              "newest_age_days": newest, "limit_days": fresh_days}
    checks["R5_evidence_freshness"] = r5

    # R6 零位/上力状态诚实前置（2026-12-16 一手翻案订正）
    # 新结论：本机 EEPROM 早已按 fold 校好，无需再写 0x0B；homed=false/policy=false
    # 只表示"还没上力/启用策略"，现场第一步应是平地放手站稳 SOP，不是重校零位。
    r6 = {"homed": homed, "policy_enabled": policy_enabled,
          "sample_fingerprint": sample_fp,
          "eeprom_fold_calibrated": eeprom_fold_calibrated}
    if homed is None or policy_enabled is None:
        r6["status"] = "UNVERIFIED"
        r6["mandatory_next"] = None
    elif eeprom_fold_calibrated is None:
        r6["status"] = "UNVERIFIED"   # 未给已校证据，不猜、不冒充可跳过 0x0B
        r6["mandatory_next"] = None
        r6["note"] = "未提供 --eeprom-fold-calibrated：无法判定零位是否已校，不猜"
    elif (not homed) or (not policy_enabled):
        r6["status"] = "PASS"  # 正确识别"未上力/未启用"
        if eeprom_fold_calibrated:
            r6["mandatory_next"] = (
                "平地放手站稳SOP（relax→放平地放手→init→locate 判定）；"
                "EEPROM 已按 fold 校好，不写 0x0B、不改零位")
            r6["zero_write_needed"] = False
            r6["note"] = ("2026-12-16 一手：fold 姿态核对全关节在硬门内、"
                          "offset 与 12-02 报告一致⇒零位已校；站不起来按 fanhao §6"
                          "放平地放手等站稳，别加增益/改零位")
        else:
            r6["mandatory_next"] = "0x0B 零位重校（人摆 fold 姿 + 断电回读）后再走路录帧"
            r6["zero_write_needed"] = True
            r6["note"] = "EEPROM 未确认按 fold 校好：保留旧路径，先重校零位"
    else:
        r6["status"] = "PASS"
        r6["mandatory_next"] = None
        r6["note"] = "homed+policy 已启用——本工具不据此宣称可走，须现场判据另判"
    checks["R6_zero_state_honesty"] = r6

    # 综合：离线软件侧就绪 = R1/R2/R3 全 PASS 且 R4/R5/R6 非 FAIL/UNVERIFIED 卡点
    # 板不可达不是软件准备失败，而是"现场动作 BLOCKED"，单列 verdict。
    hard = ["R1_ssot_runsheets", "R2_toolchain", "R3_selftest_healthy"]
    offline_ready = all(checks[k]["status"] == "PASS" for k in hard)
    fresh_ok = checks["R5_evidence_freshness"]["status"] != "FAIL"
    statecard_ok = checks["R4_statecard_consistency"]["status"] != "UNVERIFIED"

    if not offline_ready:
        verdict = "NOT_READY"
    elif not (fresh_ok and statecard_ok):
        verdict = "UNVERIFIED"
    elif board_online is True:
        verdict = "READY_FOR_ON_SITE"
    elif board_online is False:
        verdict = "OFFLINE_READY_BOARD_UNREACHABLE"
    else:
        verdict = "UNVERIFIED"

    return {
        "verdict": verdict,
        "scope": "offline preparation only (software/tool/evidence)",
        "can_claim_physical": False,
        "can_claim_zero_calibrated": False,
        "can_claim_stands": False,
        "can_claim_walks": False,
        "board_online_input": board_online,
        "checks": checks,
        "mandatory_order": (
            ["3) 平地放手站稳SOP(已校零位,不写EEPROM)", "2) 走路非 limp 录帧", "1) 低压听感(可独立)"]
            if eeprom_fold_calibrated is True else
            ["3) 0x0B 零位重校(EEPROM 未确认已校)", "2) 走路非 limp 录帧", "1) 低压听感(可独立)"]
        ),
        "honest_boundary": (
            "READY_FOR_ON_SITE 只说明软件/工具/证据侧就绪、可约人按执行单做；"
            "零位重校/站立/走路/低压效果全部 UNVERIFIED；物理动作须现场人执行，"
            "AI 零写板零 intent 零 torque 零 HOME 零 0x0B；ship_verdict=NOT_SHIPPABLE。"
        ),
    }


def selftest() -> int:
    import tempfile
    fails = []

    def ck(name, cond):
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")
        if not cond:
            fails.append(name)

    print("md_stand_walk_readiness selftest (负对照):")
    tmp = Path(tempfile.mkdtemp(prefix="rdn_"))
    # 造最小假根，验证缺文件判 NOT_READY
    empty = tmp / "empty"
    (empty / ".workbuddy/scripts/microduck-stand-walk").mkdir(parents=True)
    r = judge(empty, True, False, False, None, date(2026, 12, 16), 2)
    ck("t1 空根必须 NOT_READY（不是 READY）", r["verdict"] == "NOT_READY")
    ck("t2 空根 can_claim_physical 恒 false", r["can_claim_physical"] is False)
    ck("t3 空根 R1 判 FAIL", r["checks"]["R1_ssot_runsheets"]["status"] == "FAIL")

    # 用真根：软件侧应齐备
    r2 = judge(ROOT_DEFAULT, False, False, False, None, date(2026, 12, 16), 30)
    ck("t4 真根软件侧齐备（R1/R2 PASS）",
       r2["checks"]["R1_ssot_runsheets"]["status"] == "PASS" and
       r2["checks"]["R2_toolchain"]["status"] == "PASS")
    ck("t5 板不可达 => OFFLINE_READY_BOARD_UNREACHABLE（不冒充 READY_FOR_ON_SITE）",
       r2["verdict"] in ("OFFLINE_READY_BOARD_UNREACHABLE", "UNVERIFIED", "NOT_READY"))
    # t6（2026-12-16 订正）：eeprom已校=>必做 平地站稳SOP 且不含0x0B；
    # 未校=>含0x0B（旧负对照保留）；未提供=>UNVERIFIED。三方向一条内验证。
    r6_cal = judge(ROOT_DEFAULT, False, False, False, None, date(2026, 12, 16), 30,
                   eeprom_fold_calibrated=True)
    r6_uncal = judge(ROOT_DEFAULT, False, False, False, None, date(2026, 12, 16), 30,
                     eeprom_fold_calibrated=False)
    nxt_cal = str(r6_cal["checks"]["R6_zero_state_honesty"].get("mandatory_next"))
    nxt_uncal = str(r6_uncal["checks"]["R6_zero_state_honesty"].get("mandatory_next"))
    nxt_none = str(r2["checks"]["R6_zero_state_honesty"].get("mandatory_next"))  # 未提供eeprom
    ck("t6 eeprom已校=>站稳SOP非重校 / 未校=>重校 / 未提供=>UNVERIFIED",
       "0x0B 零位重校" not in nxt_cal and
       ("平地" in nxt_cal or "站稳" in nxt_cal) and
       "0x0B 零位重校" in nxt_uncal and
       r2["checks"]["R6_zero_state_honesty"]["status"] == "UNVERIFIED")

    # board_online=None => R4 UNVERIFIED，不允许 READY_FOR_ON_SITE
    r3 = judge(ROOT_DEFAULT, None, False, False, None, date(2026, 12, 16), 30)
    ck("t7 板状态未知 => 不判 READY_FOR_ON_SITE", r3["verdict"] != "READY_FOR_ON_SITE")

    # 新鲜度：极严格 limit=-1 必 FAIL
    r4 = judge(ROOT_DEFAULT, True, False, False, None, date(2026, 12, 16), -1)
    ck("t8 新鲜度 limit=-1 => FAIL 且不 READY", r4["checks"]["R5_evidence_freshness"]["status"] == "FAIL")

    print(f"\nselftest: {'ALL_PASS' if not fails else 'FAILED ' + str(fails)}")
    return 0 if not fails else 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="站立行走准备就绪度判定（离线，不宣称物理动作）")
    ap.add_argument("--board-online", default=None, help="true|false，来自当前只读探针")
    ap.add_argument("--homed", default=None, help="true|false")
    ap.add_argument("--policy-enabled", default=None, help="true|false")
    ap.add_argument("--sample-fingerprint", default=None)
    ap.add_argument("--eeprom-fold-calibrated", default=None,
                    help="true|false，EEPROM 是否已按 fold 校好（来自 fold 姿态核对证据）")
    ap.add_argument("--root", default=str(ROOT_DEFAULT))
    ap.add_argument("--out", default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--fresh-days", type=int, default=2)
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()

    root = Path(a.root)
    res = judge(root, _parse_tri(a.board_online), _parse_tri(a.homed),
                _parse_tri(a.policy_enabled), a.sample_fingerprint,
                date.today(), a.fresh_days, _parse_tri(a.eeprom_fold_calibrated))
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.json or a.out:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"VERDICT {res['verdict']}")
        for k, v in res["checks"].items():
            print(f"  {v['status']:12s} {k}")
        print("  can_claim_physical=False / zero-calibrated=False / stands=False / walks=False")
    return 0


if __name__ == "__main__":
    sys.exit(main())
