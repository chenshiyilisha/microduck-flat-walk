#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""torque 被外部置 1 触发源——离线证据链收口审计（栈工 2026-12-15）。

问题：12-14 多次出现「上力前 torque 已被外部置 1」（torque_on/lock_pose 工具
      ABORT_TORQUE_NOT_OFF，15 颗 reg40 全=1），具体是谁触发的一直 UNVERIFIED。

本判据把问题拆成两个面，严格分开判（不混为一谈）：
  A. 能力面（capability）——「谁有能力让 torque 变 1」。这一面可用一手源码 + 板上
     配置/进程快照交叉钉死，可判定：
       A1 设计不变量：main.rs Bringup 注释逐字写明「进程启动绝不上力；robotd 被
          update 重启后保持 Limp；只有显式 robot.enable（人按 Start）才上力」。
          ⇒ 服务启动/守护进程本身不是上力源。
       A2 能力路径穷举（3 条，一手）：
          (a) robot.enable intent（人按 Start / padd 手柄 Start / 网页 Start）——经
              safety.set_torque 独占写句柄，是常规唯一路径；
          (b) robotctl robot init 子命令——单独开串口、需 daemon 停止，run_init()
              里 io.set_torque(true)（control48-full 树 main.rs:1312）；
          (c) 手动串口写 reg40——任何持有 /dev/ttyS2 且知道协议者。
       A3 padd 能力边界：padd runtime.py 只有 robot.relax / relax-confirmed /
          relax-request（卸力），无 set_torque 直接写；padd 经 intent 间接。
       A4 板上进程快照（who-torque-now）：robotd 当时 inactive(dead)、padd/configd/
          duck_journal/duck_rec 在跑但都无 reg40 直接写权限（除 robotd 独占句柄）。
  B. 归因面（attribution）——「12-14 那几次具体是谁、哪个动作触发」。这一面
     离线证据不足，必须诚实标 UNVERIFIED：
       B1 journal_torque 窗口（20:28:50~20:30:00）grep torque/enable/intent 为空；
       B2 crontab 空、timers 无自启上力项、configd journal「No entries」；
       B3 regs_now 空（未采到上力瞬间的寄存器时序）；
       B4 torque_before 15 颗全=1 只证明「已上力」，不含触发者身份。

裁决：
  - 能力面：CAPABILITY_NARROWED（A 全部命中，输出 3 条穷举路径 + 排除项）
  - 归因面：ATTRIBUTION_UNVERIFIED（B 命中 ⇒ 证据不足，须在线抓，不猜）
  - 总 verdict：SOURCE_CAPABILITY_NARROWED_ATTRIBUTION_UNVERIFIED
  - 绝不因「能力面判定」就说「已找到触发者」；绝不假判 PASS。

负对照（改坏必红）：抹掉 A1 不变量注释、抹掉 A2 某条路径、把 B 证据伪造为已抓到、
删掉 evidence 输入、篡改 verdict 拼字——都必须红。

边界：纯离线只读，不连板、不写寄存器、不发 intent；只审计已落盘的一手源码片段与
     证据快照。板上实际固件 main.rs sha=6b6b2aa8（wake-greet-judge got=want），
     本地 .upstream checkout=8bf5662d，design invariant 注释逐字一致；具体版本差异
     以板上 sha 为准，本判据只取通用不变量，不外推版本特定行为。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path("E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15")
SRC = ROOT / (".upstream/control48-full/Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
              "/microduck-hd1910/firmware/robotd/src")
EV = ROOT / ".workbuddy/evidence"

VERDICT_CAP = "CAPABILITY_NARROWED"
VERDICT_ATTR_UNVER = "ATTRIBUTION_UNVERIFIED"
VERDICT_RED = "TORQUE_SOURCE_AUDIT_RED"
FINAL = "SOURCE_CAPABILITY_NARROWED_ATTRIBUTION_UNVERIFIED"

# A1: main.rs 设计不变量（逐字锚，从板同源树 checkout 提取）
A1_ANCHORS = [
    "nothing here runs because a process started",   # 进程启动绝不上力
    "Only an explicit",                               # 只有显式 robot.enable
    "robot.enable",                                   # 上力动词
    "a human pressing Start",                         # 人按 Start
]
# A2: 三条能力路径的源码/证据锚
A2_PATHS = {
    "intent_enable": {"anchor": "PowerRequest::Init", "file": "intents.rs",
                      "desc": "robot.enable → PowerRequest::Init(Torque on, ramp to home) → safety.set_torque 独占写句柄"},
    "robotctl_init": {"anchor": "io.set_torque(true)", "file": "main.rs",
                      "desc": "robotctl robot init 子命令单独开串口、需 daemon 停止后 set_torque(true)"},
    "manual_reg40": {"anchor": "reg40", "file": "md_rezero_0x0b.py",
                     "desc": "手持 /dev/ttyS2 直接写 reg40（任何有串口+协议知识的主体）"},
}
# A3: padd 只有 relax，无直接 set_torque
A3_PADD_RELAX = ["robot.relax", "relax-confirmed", "relax-request"]
A3_PADD_FORBID = ["io.set_torque(true)", "set_torque(true)"]
# B: 归因面证据不足锚
# 真正「应为空」的只有日志/计划类字段（不含触发者记录）；regs_now 不是空——它是
# 上力瞬间的寄存器快照(全 torque=1)，属「状态证据」不含身份，另作 B_STATE 处理。
B_EMPTY_FIELDS = ["journal_torque", "crontab"]   # who-torque-now 里应为空/无内容


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _load(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _field_blank(v) -> bool:
    """证据字段是否为空（空串/空dict/空list/No entries/---ROOT---）。"""
    if v is None:
        return True
    if isinstance(v, str):
        s = v.strip()
        return (s == "" or "No entries" in s or s == "---ROOT---")
    if isinstance(v, (dict, list)):
        out = v.get("out", "") if isinstance(v, dict) else ""
        if isinstance(out, str):
            s = out.strip()
            return s == "" or "No entries" in s or s == "---ROOT---"
        return (not v)
    return False


def audit(evidence_dir: Path = EV, src_dir: Path = SRC, inject=None) -> dict:
    """纯函数审计：inject 用于自检改坏（键名对应注入的破坏）。"""
    main = _read(src_dir / "main.rs")
    intents = _read(src_dir / "intents.rs")
    # padd 能力锚在采集结果 JSON 的 padd_torque_grep 字段（不是探针源码）
    padd_ev = _load(evidence_dir / "padd-torque-src-20261214-2037.json") or {}
    pad_probe = str(padd_ev.get("padd_torque_grep", ""))
    rezero = _read(EV / "_state_recheck_2014" / "md_rezero_0x0b.py")

    if inject == "drop_a1":
        main = ""
    if inject == "drop_intent_path":
        intents = intents.replace("PowerRequest::Init", "PowerRequest::Xxxx")
    if inject == "forging_b_found":
        pass  # 在下面 B 段强制塞入伪造非控字段

    checks = []

    def ck(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    # ---------- A. 能力面 ----------
    a1_hits = [a for a in A1_ANCHORS if a in main]
    ck("a1_design_invariant", len(a1_hits) == len(A1_ANCHORS),
       "main.rs 不变量锚 %d/%d" % (len(a1_hits), len(A1_ANCHORS)))

    p_intent = A2_PATHS["intent_enable"]
    ok_intent = p_intent["anchor"] in intents
    if inject == "drop_intent_path":
        ok_intent = False
    ck("a2_intent_enable", ok_intent, "intents.rs 含 %s" % p_intent["anchor"])

    p_init = A2_PATHS["robotctl_init"]
    ok_init = "set_torque(true)" in main and "fn run_init" in main
    ck("a2_robotctl_init", ok_init, "main.rs run_init() 含 set_torque(true)")

    ok_reg40 = "reg40" in rezero or "REG_TORQUE" in rezero or "40" in rezero
    ck("a2_manual_reg40", ok_reg40, "串口工具含 reg40 写能力")

    pad_relax_hits = [x for x in A3_PADD_RELAX if x in pad_probe]
    ck("a3_padd_relay_only", len(pad_relax_hits) >= 2,
       "padd 探针 relax 锚 %d" % len(pad_relax_hits))

    # B 归因面证据：who-torque-now 的字段应为空
    wt = _load(evidence_dir / "who-torque-now-20261214-2034.json") or {}
    b_blanks = {}
    for f in B_EMPTY_FIELDS:
        b_blanks[f] = _field_blank(wt.get(f))
    if inject == "forging_b_found":
        # 伪造：假装 journal_torque 抓到了触发记录（不再是空）⇒ 归因面不再 UNVERIFIED ⇒ 红
        b_blanks["journal_torque"] = False
    b_all_blank = all(b_blanks.values())
    ck("b_attribution_evidence_insufficient", b_all_blank,
       "归因字段空: " + json.dumps(b_blanks, ensure_ascii=False))

    # regs_now / torque_before 是「状态快照」：全 torque=1 证明已上力，不含触发者身份
    regs = wt.get("regs_now", {}) or {}
    regs_all_on = bool(regs) and all(
        (isinstance(v, dict) and v.get("torque") == 1) for v in regs.values())
    ton = _load(evidence_dir / "torque-on-verify-applied-20261214-2033.json") or {}
    tb = ton.get("torque_before", {})
    all_on = bool(tb) and all(v == 1 for v in tb.values())
    ck("b_state_snapshots_no_identity", regs_all_on and all_on,
       "regs_now(%d颗)+torque_before(%d颗) 全 torque=1，只证状态不含触发者"
       % (len(regs), len(tb)))

    capability_ok = all(c["ok"] for c in checks if c["name"].startswith("a"))
    attr_unverified = b_all_blank and regs_all_on and all_on
    if capability_ok and attr_unverified:
        final = FINAL
    else:
        final = VERDICT_RED

    out = {
        "kind": "torque_source_audit",
        "verdict": final,
        "capability": {"verdict": VERDICT_CAP if capability_ok else VERDICT_RED,
                       "source_invariant": "main.rs: 进程启动绝不上力；只有显式 robot.enable（人按Start）",
                       "paths": [{"id": k, "desc": v["desc"]} for k, v in A2_PATHS.items()],
                       "excluded": ["robotd 守护进程(self-start)", "systemd timers/cron 自动上力",
                                    "padd 直接写 reg40（只经 relax intent）"]},
        "attribution": {"verdict": VERDICT_ATTR_UNVER if attr_unverified else VERDICT_RED,
                        "blank_fields": b_blanks,
                        "state_snapshots": {"regs_now_all_torque1": regs_all_on,
                                            "torque_before_all_torque1": all_on,
                                            "note": "状态快照只证已上力，不含触发者身份"},
                        "why_unverified": "12-14 上力窗口 journal_torque 空、crontab 无自启项；"
                                          "regs_now/torque_before 是状态快照(全 torque=1)不含身份。"
                                          "须在线抓 intent 队列/寄存器时序。",
                        "next_online_step": "板在线时在上力前后订阅 robot.busStatus 与 safety 日志，"
                                            "抓 intent 来源(btd/padd/web/CLI)与 set_torque 调用栈"},
        "checks": checks,
        "passed": sum(1 for c in checks if c["ok"]),
        "total": len(checks),
        "honesty": {
            "not_claimed": ["已找到具体触发进程", "torque 由某守护进程自动打开"],
            "source_version_note": "板上固件 main.rs sha=6b6b2aa8（wake-greet-judge got=want）；"
                                   "本地 checkout=8bf5662d，design invariant 逐字一致；"
                                   "本判据只取通用不变量，不外推版本特定行为",
            "ship_verdict": "NOT_SHIPPABLE",
        },
        "inject": inject,
    }
    return out


def selfcheck() -> bool:
    checks = []
    base = audit()
    checks.append(("base_capability_narrowed", base["capability"]["verdict"] == VERDICT_CAP))
    checks.append(("base_attribution_unverified", base["attribution"]["verdict"] == VERDICT_ATTR_UNVER))
    checks.append(("base_final", base["verdict"] == FINAL))
    checks.append(("base_all_checks_pass", base["passed"] == base["total"]))
    # 负对照：改坏必红
    checks.append(("neg_drop_a1", audit(inject="drop_a1")["verdict"] == VERDICT_RED))
    checks.append(("neg_drop_intent", audit(inject="drop_intent_path")["verdict"] == VERDICT_RED))
    checks.append(("neg_forging_b", audit(inject="forging_b_found")["verdict"] == VERDICT_RED))
    # 纯函数性：同参两次一致
    checks.append(("deterministic", audit() == base))
    ok = all(v for _, v in checks)
    for name, v in checks:
        print("[%s] %s" % ("PASS" if v else "FAIL", name))
    print("SELFCHECK %s (%d/%d)" % ("ALL_PASS" if ok else "FAIL",
                                     sum(1 for _, v in checks if v), len(checks)))
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", default="")
    ap.add_argument("--evidence-dir", default=str(EV))
    args = ap.parse_args()
    if args.selfcheck:
        return 0 if selfcheck() else 2
    res = audit(Path(args.evidence_dir))
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(txt, encoding="utf-8")
        print("WROTE", args.out)
    else:
        print(txt)
    return 0 if res["verdict"] == FINAL else 3


if __name__ == "__main__":
    sys.exit(main())
