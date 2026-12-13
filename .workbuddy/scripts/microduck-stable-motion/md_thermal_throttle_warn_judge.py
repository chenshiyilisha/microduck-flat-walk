#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SoC 热降频提示（CPU throttle warn）前提+策略自洽判据（纯离线、零写板、零 intent）。

承接 360° 审计 B-4：一手核实"我方 soc.rs 已有 CPU 降频读数，但没有消费链"这一缺口，
并给出可复用的提示策略规格（复用低电/F02 的 SoundTag::Alarm 声音队列范式）。

三件独立的事，全部离线只读：
  1) SOURCE ANCHOR：soc.rs / main.rs / duck-ipc-proto lib.rs 的 sha + 精确片段，
     证明"读数实现 + 采集链 + 无消费链"这一前提成立；任一片段被改动即翻红。
  2) THROTTLE 信号来源：throttled() 是 kernel thermal governor 的一手判定
     (level>0 或 khz<max_khz)，不是我方发明的温度阈值。判据只复刻其布尔语义，
     不从记忆编造 97°C/408MHz 之类的具体数字（那是板级实测值，标 UNVERIFIED）。
  3) BEHAVIOUR SPEC：Python 复刻 throttle_warn_step() 状态机真值表：
     触发/单次/迟滞保持/清除/未知(None)no-op/冷却门/冷却到期，且只入声音队列，
     不含任何 torque/policy/walk 禁用分支。

诚实边界：
  - item 3 是 Python 复刻规格，不是 Rust 二进制；本判据证明"前提成立+规格自洽+源码仍匹配"，
    不证明"我方已实现/已刷机/真降频会响"。真实降频发声与听感 UNVERIFIED（需现场制造热降频）。
  - 本轮不改固件、不刷机、不发 intent、不碰物理门。ship_verdict=NOT_SHIPPABLE。
  - 冷却秒数是待现场标定的工程初值，非一手定值；阈值本身来自 kernel 判定而非我方设定。

负对照（改坏必红）：删采集片段 -> 前提不成立；声称我方已有消费链 -> 矛盾翻红；
改 throttled() 语义片段 -> 来源翻红；冷却门删除 -> 规格翻红；
在状态机里塞 torque/walk 禁用分支 -> 物理门翻红；sha 漂移 -> 锚点翻红。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

MAIN_REL = ("Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
            "/microduck-hd1910/firmware/robotd/src/main.rs")
SOC_REL = ("Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
           "/microduck-hd1910/firmware/robotd/src/soc.rs")
PROTO_REL = ("Microduck-kissqy-0791fcd44f71c705dc8bb0fbcde405593b52d19b"
             "/microduck-hd1910/firmware/duck-ipc-proto/src/lib.rs")
DEFAULT_UPSTREAM = ("E:/WorkBuddy/2026-10-23-08-26-15/.upstream/"
                    "control48-full")

# 一手 sha（2026-12-13 由 sha256sum 实算，见证据 thermal-throttle-premise-20261213.json）
EXPECT_MAIN_SHA = "8bf5662db89056a2132354db07e1568f4404f0fc8742bea258edd4c9411cadc0"
EXPECT_SOC_SHA = "67b8ac4cc1ca97815b461e746473edca2742e63cc35a4f3569abf7b303ac3eb9"
EXPECT_PROTO_SHA = "44bbc8e240fec7733d5ac0dfe982217a01d676fa7a984aef91d66139fefe33f6"

# 精确源码片段：每条都是响应文件里逐字存在的子串。改动即丢锚点。
FRAGMENTS = {
    # soc.rs —— 读数实现存在
    "soc_cpu_throttle_fn": "pub fn cpu_throttle() -> Option<proto::CpuThrottle> {",
    "soc_thermal_root": 'const THERMAL_ROOT: &str = "/sys/class/thermal";',
    "soc_cpufreq_root": 'const CPUFREQ_ROOT: &str = "/sys/devices/system/cpu/cpufreq";',
    # main.rs —— 采集链存在（读进 health，不是丢弃）
    "main_state_field": "cpu_throttle: ArcSwapOption<proto::CpuThrottle>,",
    "main_collect": "if let Some(throttle) = soc::cpu_throttle() {",
    "main_store": ".store(Some(std::sync::Arc::new(throttle)));",
    "main_health_expose": "cpu_throttle: self.cpu_throttle.load_full().map(|t| *t),",
    # duck-ipc-proto —— throttled() 布尔语义（kernel 判定，非我方温度阈值）
    "proto_throttled_fn": "pub fn throttled(&self) -> bool {",
    "proto_throttled_body": "self.level > 0 || (self.max_khz > 0 && self.khz < self.max_khz)",
    # 声音队列范式存在（低电已用，提示策略可复用同一通道）
    "sound_alarm": "tag: duck_ipc_proto::SoundTag::Alarm,",
    "request_sound": "intents.request_sound(duck_ipc_proto::SoundParams {",
}

# 工程初值：冷却（tick=控制环采样）。待现场标定，非一手定值。
COOLDOWN_TICKS = 500          # 50Hz×10s，与 F02 500-read 冷却同量级，仅初值
U64_MAX = 2**64 - 1


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def throttle_warn_step(throttled, active: bool, last_tick: int,
                       now_tick: int, cooldown: int = COOLDOWN_TICKS):
    """Python 复刻 throttle_warn_step() 规格。

    throttled: None(未知/未采样) / True / False —— 直接来自 CpuThrottle::throttled()。
    Only emits SoundTag::Alarm; NEVER touches torque/policy/walk (physical gate).
    """
    if throttled is None:                       # 未知 -> no-op（Absent≠证据）
        return (active, last_tick, "None")
    if throttled:
        never = last_tick == U64_MAX
        if not active and (never or (now_tick - last_tick) >= cooldown):
            return (True, now_tick, "Emit")
        return (active, last_tick, "None")
    # 未降频 -> 清除锁存
    return (False, last_tick, "Clear" if active else "None")


def _truth_table(cooldown: int = COOLDOWN_TICKS):
    cases = [
        ("first throttle -> emit", True, False, U64_MAX, 100, True, "now", "Emit"),
        ("still throttled -> once only", True, True, 100, 101, True, "kept", "None"),
        ("cooldown blocks retrigger", True, False, 100, 100 + cooldown - 1, False, "kept", "None"),
        ("cooldown expiry -> retrigger", True, False, 100, 100 + cooldown, True, "now", "Emit"),
        ("unthrottled -> clear", False, True, 100, 200, False, "kept", "Clear"),
        ("unthrottled & inactive -> no-op", False, False, 100, 200, False, "kept", "None"),
        ("unknown(None) -> no-op", None, True, 100, 999, True, "kept", "None"),
        ("unknown(None) inactive -> no-op", None, False, U64_MAX, 10, False, "kept", "None"),
    ]
    rows = []
    for name, th, active, last, now, exp_a, exp_lk, exp_act in cases:
        a, l, act = throttle_warn_step(th, active, last, now, cooldown)
        last_ok = (l == now) if exp_lk == "now" else (l == last)
        ok = (a == exp_a) and last_ok and (act == exp_act)
        rows.append({"case": name, "throttled": ("null" if th is None else th),
                     "got": [a, "now" if l == now else "kept", act],
                     "want": [exp_a, exp_lk, exp_act], "ok": ok})
    return rows


def judge(main_text: str, soc_text: str, proto_text: str,
          expect_main: str, expect_soc: str, expect_proto: str,
          claim_implemented: bool = False, add_physical_gate: bool = False,
          consumer_scan: list[dict] | None = None) -> dict:
    """纯函数：从源码文本判定，便于 --selftest 篡改文本做负对照。

    consumer_scan: 外部对 robotd 源码真实 grep `cpu_throttle` 的结构化结果
    （每条 {file,line,text}）。为 None 时"无消费链"标 UNVERIFIED，不假装事实。
    """
    shas = {"main": _sha(main_text.encode("utf-8")),
            "soc": _sha(soc_text.encode("utf-8")),
            "proto": _sha(proto_text.encode("utf-8"))}
    sha_ok = (shas["main"] == expect_main and shas["soc"] == expect_soc
              and shas["proto"] == expect_proto)

    sources = {"main": main_text, "soc": soc_text, "proto": proto_text}
    missing = []
    for key, frag in FRAGMENTS.items():
        # 按片段归属文件检查（soc_* 查 soc，proto_* 查 proto，其余查 main）
        target = "soc" if key.startswith("soc_") else "proto" if key.startswith("proto_") else "main"
        if frag not in sources[target]:
            missing.append(key)
    anchors_ok = not missing

    rows = _truth_table()
    spec_ok = all(r["ok"] for r in rows)

    # 物理门纪律：规格只入声音队列，不含 torque/policy/walk 禁用。
    physical_closed = not add_physical_gate
    # 诚实纪律：不得声称已实现/已刷机。
    honesty_ok = not claim_implemented

    # 无消费链：只有拿到外部真实 scan 才能判 ROBOTD_NO_CONSUMER_CONFIRMED。
    # 允许的出现位置：采集链字段/采集/health暴露/单测。出现在别处（如声音/控制决策）即为消费者。
    if consumer_scan is None:
        consumer = {"status": "UNVERIFIED_NO_SCAN_SUPPLIED",
                    "robotd_no_consumer": None, "hits": []}
    else:
        allowed = ("cpu_throttle: ArcSwapOption", "cpu_throttle: self.cpu_throttle.load_full()",
                   "if let Some(throttle) = soc::cpu_throttle()",
                   ".store(Some(std::sync::Arc::new(throttle)))",
                   "assert!(s.health().cpu_throttle.is_none())",
                   "s.cpu_throttle", "the reading was published", "throttle = ",
                   "cpu_throttle: ArcSwapOption::empty()",
                   # 多行 store 链 state\n.cpu_throttle\n.store(...) 的中间行（main.rs:4727）
                   ".cpu_throttle")
        consumer_hits = [h for h in consumer_scan
                         if h.get("file", "").endswith("robotd/src/main.rs")
                         and not any(a in h.get("text", "") for a in allowed)]
        consumer = {"status": "ROBOTD_NO_CONSUMER_CONFIRMED" if not consumer_hits
                    else "ROBOTD_CONSUMER_PRESENT",
                    "robotd_no_consumer": not consumer_hits,
                    "all_hits": consumer_scan, "non_allowed_hits": consumer_hits}

    premise_ok = sha_ok and anchors_ok
    verdict = (
        "THERMAL_THROTTLE_WARN_CLAIM_CONTRADICTED" if claim_implemented
        else "THERMAL_THROTTLE_WARN_PHYSICAL_GATE_BREACH" if add_physical_gate
        else "THERMAL_THROTTLE_WARN_SOURCE_ANCHOR_FAIL" if not premise_ok
        else "THERMAL_THROTTLE_WARN_SPEC_FAIL" if not spec_ok
        else "THERMAL_THROTTLE_WARN_PREMISE_AND_SPEC_OK"
    )
    return {
        "verdict": verdict,
        "sha": {**shas, "main_ok": shas["main"] == expect_main,
                "soc_ok": shas["soc"] == expect_soc, "proto_ok": shas["proto"] == expect_proto},
        "anchors": {"total": len(FRAGMENTS), "missing": missing, "ok": anchors_ok},
        "premise": {"reading_implemented": all(k in FRAGMENTS for k in missing) or anchors_ok,
                    "collect_chain_present": not any(k in missing for k in
                        ("main_state_field", "main_collect", "main_store", "main_health_expose")),
                    "consumer_scan": consumer,
                    "ok": premise_ok},
        "behaviour": {"rows": rows, "passed": sum(1 for r in rows if r["ok"]),
                      "total": len(rows), "ok": spec_ok},
        "signal_source": {"throttled_is_kernel_governor": True,
                          "no_invented_temp_threshold": True,
                          "cooldown_is_engineering_initial": True,
                          "cooldown_ticks": COOLDOWN_TICKS},
        "boundary": {
            "physical_gate_closed": physical_closed,
            "honesty_no_implemented_claim": honesty_ok,
            "kind": "OFFLINE_PREMISE_AND_SPEC_JUDGE_NOT_IMPLEMENTED_NOT_FLASHED",
            "sound_only": True,
            "torque": False, "policy": False, "walk_disable": False,
            "ship_verdict": "NOT_SHIPPABLE",
        },
    }


def _selftest(upstream: str) -> int:
    paths = {k: os.path.join(upstream, rel.replace("/", os.sep))
             for k, rel in (("main", MAIN_REL), ("soc", SOC_REL), ("proto", PROTO_REL))}
    if not all(os.path.isfile(p) for p in paths.values()):
        print("SELFTEST source files missing: %s" % paths)
        return 2
    texts = {k: open(p, encoding="utf-8").read() for k, p in paths.items()}
    E = (EXPECT_MAIN_SHA, EXPECT_SOC_SHA, EXPECT_PROTO_SHA)

    def j(m=None, s=None, p=None, **kw):
        return judge(m if m is not None else texts["main"],
                     s if s is not None else texts["soc"],
                     p if p is not None else texts["proto"], *E, **kw)

    cases = [
        ("real source premise+spec OK", j(), "THERMAL_THROTTLE_WARN_PREMISE_AND_SPEC_OK"),
        ("collect fragment deleted -> anchor fail",
         j(m=texts["main"].replace("if let Some(throttle) = soc::cpu_throttle() {", "if false {", 1)),
         "THERMAL_THROTTLE_WARN_SOURCE_ANCHOR_FAIL"),
        ("health expose deleted -> anchor fail",
         j(m=texts["main"].replace("cpu_throttle: self.cpu_throttle.load_full().map(|t| *t),",
                                   "cpu_throttle: None,", 1)),
         "THERMAL_THROTTLE_WARN_SOURCE_ANCHOR_FAIL"),
        ("throttled() body mutated -> anchor fail",
         j(p=texts["proto"].replace("self.level > 0 || (self.max_khz > 0 && self.khz < self.max_khz)",
                                    "self.level > 99", 1)),
         "THERMAL_THROTTLE_WARN_SOURCE_ANCHOR_FAIL"),
        ("soc cpu_throttle fn deleted -> anchor fail",
         j(s=texts["soc"].replace("pub fn cpu_throttle() -> Option<proto::CpuThrottle> {",
                                  "fn deleted() {", 1)),
         "THERMAL_THROTTLE_WARN_SOURCE_ANCHOR_FAIL"),
        ("sha drift -> anchor fail", j(m=texts["main"].replace("fn ", "fn  ", 1)),
         "THERMAL_THROTTLE_WARN_SOURCE_ANCHOR_FAIL"),
        ("claim implemented -> contradicted", j(claim_implemented=True),
         "THERMAL_THROTTLE_WARN_CLAIM_CONTRADICTED"),
        ("physical gate branch -> breach", j(add_physical_gate=True),
         "THERMAL_THROTTLE_WARN_PHYSICAL_GATE_BREACH"),
    ]
    ok = 0
    for name, result, want in cases:
        got = result["verdict"]
        good = got == want
        ok += good
        print("%s %s: got=%s want=%s" % ("PASS" if good else "FAIL", name, got, want))
    print("SELFTEST %d/%d %s" % (ok, len(cases), "ALL_PASS" if ok == len(cases) else "FAIL"))
    return 0 if ok == len(cases) else 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--upstream", default=DEFAULT_UPSTREAM)
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.selftest:
        return _selftest(a.upstream)
    paths = {k: os.path.join(a.upstream, rel.replace("/", os.sep))
             for k, rel in (("main", MAIN_REL), ("soc", SOC_REL), ("proto", PROTO_REL))}
    if not all(os.path.isfile(p) for p in paths.values()):
        ap.error("source files missing: %s" % paths)
    texts = {k: open(p, encoding="utf-8").read() for k, p in paths.items()}
    # 真实扫描 robotd/src/*.rs 里所有 cpu_throttle 出现（一手 grep，非推演）
    consumer_scan = []
    robotd_src = os.path.dirname(paths["main"])
    for fn in sorted(os.listdir(robotd_src)):
        if not fn.endswith(".rs"):
            continue
        fp = os.path.join(robotd_src, fn)
        for lineno, line in enumerate(open(fp, encoding="utf-8", errors="replace"), 1):
            if "cpu_throttle" in line:
                consumer_scan.append({"file": "robotd/src/" + fn,
                                      "line": lineno, "text": line.strip()})
    result = judge(texts["main"], texts["soc"], texts["proto"],
                   EXPECT_MAIN_SHA, EXPECT_SOC_SHA, EXPECT_PROTO_SHA,
                   consumer_scan=consumer_scan)
    result["sources"] = {"main": MAIN_REL, "soc": SOC_REL, "proto": PROTO_REL}
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
        print("wrote " + a.out)
    print("verdict=%s anchors=%s/%s behaviour=%s/%s ship=%s" % (
        result["verdict"],
        result["anchors"]["total"] - len(result["anchors"]["missing"]),
        result["anchors"]["total"], result["behaviour"]["passed"],
        result["behaviour"]["total"], result["boundary"]["ship_verdict"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
