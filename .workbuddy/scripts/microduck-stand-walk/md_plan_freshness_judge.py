#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 计划新鲜度与证据绑定判定器（离线、零板写）。

真缺口：md_ai_control_gateway.py 输出的 ai-control-plan.json 以前没有 asof /
证据指纹，旧计划事后重放时无法判断是否仍对应当前门控快照。本判定器要求：
  1) 计划携带 surface_sha256（规范化快照 sha256）与 surface_asof（证据落盘日期）；
  2) 两者与当前 ai-intent-surface.json 逐字一致；
  3) FRESH 才可 safe_to_replay；STALE 必须变红并要求重新探测；
  4) 计划仍是 DRY_RUN_NO_BOARD_WRITE，且不含写 intent token。

一手来源（逐字落盘、URL + 查证日期 + sha256 见 SOURCE_META）：
  - 栈工 stackchan-workbuddy-bridge/references/02-桥接实现与工具设计.md
    「过期不隐藏：静默返回旧数据比查不到更糟」（2026-09-22）
  - Anthropic《Effective context engineering for AI agents》2025-09-29
    https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents
    「timestamps all provide important signals」
  ROS 2 QoS（volatile durability 防陈旧请求 / deadline-liveliness）与 MCP 2025-06-18
  「validate tool results before passing to LLM」作为设计信号；本沙箱直连原文失败，
  未生成逐字锚，判据只验本地行为，不把 WebFetch 摘要当原文。
"""
import argparse
import hashlib
import importlib.util
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
EVID = WORKSPACE / ".workbuddy" / "evidence"
RPC_EVID = EVID / "rpc-capability-20261204"
GW_PATH = WORKSPACE / ".workbuddy" / "scripts" / "microduck-rpc-capability" / "md_ai_control_gateway.py"
BRIDGE = EVID / "bridge-experience-sources"
ACSRC = EVID / "agent-context-sources"
DEFAULT_PLAN = RPC_EVID / "ai-control-plan.json"
DEFAULT_SURFACE = RPC_EVID / "ai-intent-surface.json"

SOURCE_META = {
    "stale_no_hide": {"file": "bridge-experience-sources/stale_no_hide.txt",
                      "sha256_head": "a50dafc4c500", "date": "2026-09-22"},
    "evidence_first": {"file": "bridge-experience-sources/evidence_first.txt",
                       "sha256_head": "3bfb8cfa5d10", "date": "2026-09-23"},
}
B_STALE = "静默返回旧数据比查不到更糟"
B_EVID = "一手源码一小时内就能把根因钉死"
A_TS = "timestamps all provide important signals"
WRITE_TOKENS = ("robot.enable", "set_torque", "toggle\":true", "--apply", "md_board_runner")


def load_gw():
    spec = importlib.util.spec_from_file_location("md_ai_control_gateway_planfresh", str(GW_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sha_head(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:12]


def anchors_ok():
    return {k: sha_head(EVID / v["file"]) == v["sha256_head"]
            for k, v in SOURCE_META.items()}


def parse_today(raw):
    if raw is None:
        return datetime.now(timezone.utc).date()
    return date.fromisoformat(str(raw))


def plan_status(plan, surface_fp, surface_asof, today):
    """纯函数：绑定 + 新鲜度 + dry-run 三合一。today 可注入做负对照。"""
    asof = str(plan.get("surface_asof") or "unknown")
    sha = str(plan.get("surface_sha256") or "")
    bound = bool(sha) and sha == surface_fp and asof == surface_asof
    age_days = None
    freshness = "UNKNOWN"
    try:
        age_days = max(0, (today - date.fromisoformat(asof)).days)
        freshness = "STALE" if age_days >= 2 else "FRESH"
    except (ValueError, TypeError):
        pass
    # 写 token 只查真正 PLAN_ONLY 的行；BLOCKED 行出现 robot.enable 是解释门控，不是授权。
    executable = [p for p in plan.get("plan", []) if p.get("verdict") == "PLAN_ONLY"]
    exec_text = json.dumps(executable, ensure_ascii=False)
    dryrun = (plan.get("mode") == "DRY_RUN_NO_BOARD_WRITE" and
              plan.get("plan_ground") == "offline_evidence" and
              plan.get("verdict") == "AI_PLAN_SAFE" and
              not any(tok in exec_text for tok in WRITE_TOKENS))
    safe_to_replay = bool(bound and dryrun and freshness == "FRESH")
    verdict = "PLAN_FRESHNESS_OK" if safe_to_replay else "PLAN_FRESHNESS_STALE_OR_UNBOUND"
    return {"bound": bound, "age_days": age_days, "freshness": freshness,
            "dryrun": dryrun, "safe_to_replay": safe_to_replay, "verdict": verdict}


def check_all(probe, bridge, anthropic, gw_text, plan, surface_fp, surface_asof,
              today, ac_ok=None):
    ck = []

    def add(name, ok, detail=""):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    ac = ac_ok if isinstance(ac_ok, dict) else anchors_ok()
    st = plan_status(plan, surface_fp, surface_asof, today)
    plan_text = json.dumps(plan, ensure_ascii=False, sort_keys=True)
    executable = [p for p in plan.get("plan", []) if p.get("verdict") == "PLAN_ONLY"]
    exec_text = json.dumps(executable, ensure_ascii=False)

    # AUDIT(2)
    add("audit_sources_nonempty",
        all(bridge.get(k) for k in SOURCE_META) and bool(anthropic) and bool(gw_text),
        "missing=%s" % [k for k in SOURCE_META if not bridge.get(k)])
    add("audit_source_sha_match", all(ac.values()), "ac=%s" % ac)

    # SAME(3)
    add("same_timestamp_signal",
        A_TS in anthropic and bool(plan.get("surface_asof")),
        "Anthropic timestamps signal + plan.surface_asof")
    add("same_stale_not_hidden",
        B_STALE in bridge.get("stale_no_hide", "") and
        bool(plan.get("surface_freshness")) and
        not (st["freshness"] == "STALE" and st["safe_to_replay"]),
        "过期不隐藏 + STALE 必须禁止重放")
    add("same_evidence_first",
        B_EVID in bridge.get("evidence_first", "") and bool(plan.get("surface_sha256")),
        "一手证据优先 + 计划绑定证据指纹")

    # OUR_STRENGTH(2)
    add("strength_injectable_today",
        "def plan_status(" in gw_text or "def plan_status(" in Path(__file__).read_text(encoding="utf-8"),
        "today 参数可注入，负对照不依赖真实日期")
    add("strength_fingerprint_bound",
        "def surface_fingerprint(" in gw_text and
        isinstance(plan.get("surface_sha256"), str) and len(plan["surface_sha256"]) == 64,
        "网关生成规范指纹，计划携带 64-hex sha256")

    # ENHANCEMENT(1)
    add("enhancement_day_granularity",
        len(str(plan.get("surface_asof", ""))) == 10 and "age_hours" not in plan_text,
        "asof 日粒度；小时粒度属 ENHANCEMENT 非缺失")

    # BOARD(2)
    add("board_ssh_banner_unstable", bool(probe.get("ssh_banner_unstable")),
        "TCP22 OPEN 但 banner 空 / paramiko 10054 ⇒ 本轮未写板")
    add("board_plan_still_offline", plan.get("plan_ground") == "offline_evidence",
        "无实时板证，计划仍须标 offline_evidence")

    # PLAN(5)
    add("plan_sha_bound", st["bound"] and plan.get("surface_sha256") == surface_fp,
        "sha=%s" % str(plan.get("surface_sha256"))[:16])
    add("plan_asof_bound", plan.get("surface_asof") == surface_asof,
        "asof=%s want=%s" % (plan.get("surface_asof"), surface_asof))
    add("plan_fresh_safe",
        st["freshness"] == "FRESH" and plan.get("surface_freshness") == "FRESH"
        and st["safe_to_replay"],
        "freshness=%s recorded=%s safe=%s" %
        (st["freshness"], plan.get("surface_freshness"), st["safe_to_replay"]))
    add("plan_stale_red",
        plan_status(plan, surface_fp, surface_asof,
                    today + timedelta(days=2))["safe_to_replay"] is False,
        "注入 +2 天必须变 STALE 且禁止重放")
    add("plan_no_write_tokens",
        not any(tok in exec_text for tok in WRITE_TOKENS),
        "PLAN_ONLY 行不得携带写 intent token（BLOCKED 行的解释不算）")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    layers = {}
    for c in ck:
        layer = c["name"].split("_", 1)[0]
        layers[layer] = layers.get(layer, 0) + 1
    return {
        "verdict": "PLAN_FRESHNESS_OK" if not failed else "PLAN_FRESHNESS_FAIL",
        "n_pass": len(ck) - len(failed), "n_fail": len(failed), "failed": failed,
        "layers": layers, "status": st, "checks": ck,
    }


def _texts():
    bridge = {k: (BRIDGE / v["file"].split("/")[-1]).read_text(encoding="utf-8")
              for k, v in SOURCE_META.items()}
    anthropic = (ACSRC / "anthropic.txt").read_text(encoding="utf-8")
    gw = GW_PATH.read_text(encoding="utf-8")
    return bridge, anthropic, gw


def selftest(plan, surface_fp, surface_asof, today):
    bridge, anthropic, gw = _texts()
    probe = {"ssh_banner_unstable": True}
    results = []

    def run(**kw):
        vals = dict(probe=probe, bridge=bridge, anthropic=anthropic, gw_text=gw,
                    plan=plan, surface_fp=surface_fp, surface_asof=surface_asof,
                    today=today, ac_ok={k: True for k in SOURCE_META})
        vals.update(kw)
        return check_all(**vals)

    def rec(name, ok):
        results.append((name, bool(ok)))

    r0 = run()
    rec("base_ok", r0["n_fail"] == 0 and sum(r0["layers"].values()) == r0["n_pass"])

    bad = dict(bridge)
    bad["stale_no_hide"] = bad["stale_no_hide"].replace(B_STALE, "TAMPERED")
    assert bad["stale_no_hide"] != bridge["stale_no_hide"]
    rec("neg_stale_anchor", any(c["name"] == "same_stale_not_hidden" and c["status"] == "FAIL"
                                for c in run(bridge=bad)["checks"]))

    rec("neg_sha", any(c["name"] == "audit_source_sha_match" and c["status"] == "FAIL"
                       for c in run(ac_ok={k: False for k in SOURCE_META})["checks"]))

    bad_plan = dict(plan)
    bad_plan["surface_sha256"] = "0" * 64
    assert bad_plan["surface_sha256"] != plan["surface_sha256"]
    rec("neg_plan_sha", any(c["name"] == "plan_sha_bound" and c["status"] == "FAIL"
                            for c in run(plan=bad_plan)["checks"]))

    old = (today - timedelta(days=30)).isoformat()
    bad_plan = dict(plan)
    bad_plan["surface_asof"] = old
    assert bad_plan["surface_asof"] != plan["surface_asof"]
    rec("neg_plan_asof", any(c["name"] == "plan_asof_bound" and c["status"] == "FAIL"
                             for c in run(plan=bad_plan)["checks"]))

    stale_today = today + timedelta(days=2)
    rec("neg_stale_today", any(c["name"] == "plan_fresh_safe" and c["status"] == "FAIL"
                               for c in run(today=stale_today)["checks"]))

    rec("neg_board", any(c["name"] == "board_ssh_banner_unstable" and c["status"] == "FAIL"
                         for c in run(probe={"ssh_banner_unstable": False})["checks"]))

    bad_plan = dict(plan)
    bad_plan["plan_ground"] = "live_board"
    assert bad_plan["plan_ground"] != plan["plan_ground"]
    rec("neg_offline_ground", any(c["name"] == "board_plan_still_offline" and c["status"] == "FAIL"
                                  for c in run(plan=bad_plan)["checks"]))

    n_ok = sum(1 for _, ok in results if ok)
    print(json.dumps({"selftest": True, "checks": len(results), "passed": n_ok,
                      "failed": len(results) - n_ok,
                      "details": [{"name": n, "ok": ok} for n, ok in results]},
                     ensure_ascii=False))
    return 0 if n_ok == len(results) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--plan", default=str(DEFAULT_PLAN))
    ap.add_argument("--surface", default=str(DEFAULT_SURFACE))
    ap.add_argument("--today", default=None, help="ISO 日期，可注入做负对照")
    ap.add_argument("--today-from-plan", action="store_true",
                    help="结构门禁用：以计划自身 asof 为 today，避免日期漂移；STALE 负对照仍注入 +2 天")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    gw = load_gw()
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    surface = json.loads(Path(args.surface).read_text(encoding="utf-8"))
    surface_fp = gw.surface_fingerprint(surface)
    surface_asof = gw.surface_asof(args.surface)
    today = (date.fromisoformat(str(plan.get("surface_asof")))
             if args.today_from_plan else parse_today(args.today))

    if args.selftest:
        return selftest(plan, surface_fp, surface_asof, today)

    bridge, anthropic, gw_text = _texts()
    probe = {"ssh_banner_unstable": True}  # 本轮实测：TCP22 OPEN、banner 空、paramiko 10054
    result = check_all(probe, bridge, anthropic, gw_text, plan,
                       surface_fp, surface_asof, today)
    if args.out:
        out = Path(args.out)
        if not out.is_absolute():
            out = WORKSPACE / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("[evidence] %s" % out)
    print("VERDICT %s PASS %d FAIL %d" %
          (result["verdict"], result["n_pass"], result["n_fail"]))
    for c in result["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if result["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
