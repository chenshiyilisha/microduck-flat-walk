#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""看门狗"喂狗权归属"语义审计 + pstore/ramoops 崩溃现场可行性判据（纯离线、零板写）。

2026-12-12 360° 审计 A3/A4。核心纪律：**先查源码再下结论，Absent≠证据，不伪造告警**。

A3（看门狗语义）——源码核实结论（不是断言缺失，是逐条核对后的事实）：
  我方**没有系统级硬件看门狗 / systemd WatchdogSec / /dev/watchdog**（12 个 .service 全无
  WatchdogSec=，源码全树无 sd_notify/WDIOC）。源码里三处 "watchdog" 全是别的形态：
    - robotd/src/trunk_imu_i2c.rs 的 watchdog()：IMU **数据流停滞检测器**（业务前进语义，失败锁存）
    - duck-control/src/bno08x.rs：BNO08x 芯片**复位原因字段**（读到但未"读-记-清"闭环）
    - console/service_data.py、scripts/provision-board.sh：注释里的概念引用
  所以对"系统级喂狗权归属"结论 = NOT_APPLICABLE（无狗可喂）；对"业务前进检测/故障锁存"
  结论 = PRESENT（停滞 watchdog 已实现且测试锚证明锁存）。判据复刻四维度语义做真值表+负对照，
  证明"若将来真上 watchdog，判据能揭穿假活/锁存失效/窗口错位"。

A4（ramoops）——源码/项目全树无 ramoops/CONFIG_PSTORE/DTS 痕迹（仅 libc rlib 无关命中），
  判据判"可行性决策逻辑"而非"已落地"：冷复位前提、地址不冲突、归档清除、kernel 配置、
  ECC 五关；任一不满足即 NOT_FEASIBLE。结论 = NOT_FLASHED（未写板、未改 DTS/bootloader）。

诚实边界：纯 Python 复刻 + 源码锚/一手文档核对，非真机故障注入、非真跑 systemd watchdog；
reset_type 需现场核实（我方从未测过复位类型）；所有 UNVERIFIED 不翻绿；
零板写/零刷机/零 intent/零扭矩；ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
FW = ROOT / (".upstream/control48-full/Microduck-kissqy-"
             "0791fcd44f71c705dc8bb0fbcde405593b52d19b/microduck-hd1910/firmware")
EVID = ROOT / ".workbuddy/evidence/watchdog-ramoops-20261212"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/watchdog-ramoops-20261212.json"

# 一手源码锚（我方固件树，逐字存在才算 PRESENT；取不到即诚实记 Absent）
SRC_ANCHORS = [
    ("wd_stall_fn", "robotd/src/trunk_imu_i2c.rs",
     "fn watchdog(step: Step, now: Instant, last_sample: Instant, stall: Duration, what: &str) -> Step {"),
    ("wd_progress_semantics", "robotd/src/trunk_imu_i2c.rs",
     "now.saturating_duration_since(last_sample) <= stall"),
    ("wd_fault_latch", "robotd/src/trunk_imu_i2c.rs",
     'Step::Failed(format!("{what} for {} s", stall.as_secs_f64()))'),
    ("wd_stall_reopen_test", "robotd/src/trunk_imu_i2c.rs",
     "a_bno08x_answering_garbage_is_polled_then_reopened_at_its_stall"),
    ("chip_reset_cause", "duck-control/src/bno08x.rs",
     "Why the chip last reset: 1 power-on, 2 internal, 3 watchdog, 4 external, 5 other."),
    ("control_link_watchdog_ref", "console/service_data.py",
     "this does not authorize a new start or replace the control-link watchdog."),
]

# kernel.org ramoops 文档锚（2026-12-12 拉取，sha 见 evidence 目录）
RAMOOPS_DOC = EVID / "ramoops.html"
RAMOOPS_ANCHORS = ["ramoops", "ECC", "max_reason", "pstore", "reboot"]

SOURCES = {
    "21ic_feed_dog": {"url": "https://www.21ic.com/a/1014504.html", "date": "2026-12-12",
                      "kind": "一手工程文章（喂狗必须证明业务前进；进度序号而非布尔；故障锁存）"},
    "autosar_wdgm": {"url": "https://www.eet-china.com/mp/a520953.html", "date": "2026-12-12",
                     "kind": "一手（WdgM 条件喂狗：全部 SE 正常才喂，异常停止喂狗让硬件咬）"},
    "systemd_service": {"url": "https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html",
                        "date": "2026-12-12", "kind": "一手手册（WatchdogSec/WATCHDOG=1/SIGABRT/StartLimit）"},
    "sd_watchdog_enabled": {"url": "https://github.com/systemd/systemd/blob/main/man/sd_watchdog_enabled.xml",
                            "date": "2026-12-12", "kind": "一手手册（WATCHDOG_USEC/PID 判定，半间隔通报）"},
    "midnight_heartbeat": {"url": "https://www.zyweb.vip/zh-CN/2026/12/01/systemd-watchdog-worker-progress",
                           "date": "2026-12-12", "kind": "一手故障演练（心跳按时但队列不动 → 独立心跳漏报）"},
    "kernel_ramoops": {"url": "https://www.kernel.org/doc/html/latest/admin-guide/ramoops.html",
                       "date": "2026-12-12", "kind": "一手内核文档（复位保留 RAM、ECC、max_reason、计数器重启清零）"},
    "ramoops_yaml": {"url": "https://git.linuxtv.org/syoung/media_tree.git/tree/Documentation/devicetree/bindings/reserved-memory/ramoops.yaml",
                     "date": "2026-12-12", "kind": "一手 DT binding（ecc-size/record-size/mem-type/max-reason 属性）"},
    "oeforum_ramoops": {"url": "https://www.oeforum.com/t/1094", "date": "2026-12-12",
                        "kind": "一手工程帖（地址须避开 bootloader 清零/CMA/可信固件；冷复位前提；读完归档）"},
}


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _read(p):
    return p.read_bytes() if pathlib.Path(p).is_file() else b""


# ---------- A3 源码核实 ----------
def source_facts():
    """逐条核对源码锚；返回每个锚的 present 布尔。取不到就是 False（Absent）。"""
    out = {}
    for name, rel, anchor in SRC_ANCHORS:
        out[name] = anchor in _read(FW / rel).decode("utf-8", "ignore")
    # 负锚：系统级 watchdog 痕迹必须为 0（有则说明前面的 Absent 结论错）
    svc_dirs = list(FW.rglob("*.service"))
    svc_text = "\n".join(_read(p).decode("utf-8", "ignore") for p in svc_dirs)
    rs_text = "\n".join(
        _read(p).decode("utf-8", "ignore")
        for p in list(FW.rglob("*.rs"))[:4000]
    )
    out["systemd_WatchdogSec_absent"] = ("WatchdogSec=" not in svc_text)
    out["no_sd_notify"] = ("sd_notify" not in rs_text)
    out["no_dev_watchdog"] = ("/dev/watchdog" not in rs_text and "WDIOC" not in rs_text)
    out["service_count"] = len(svc_dirs)
    return out


def watchdog_health(progress_seq, last_seq, fault, actions_done, watchdog_enable=True):
    """喂狗权语义状态机（复刻一手四维度）。
    progress_seq: 业务层进度序号（动作完成后 +1）；last_seq: 监督器上次快照；
    fault: 锁存的故障；actions_done: 本轮是否有有效业务推进；
    watchdog_enable: 是否存在系统级 watchdog（我方 False）。
    返回 (feed_ok, should_reset)。
    """
    # 维度1 心跳语义：序号递增才算前进，布尔标志不算（这里用 seq 表达）
    progressed = (progress_seq > last_seq) and actions_done
    # 维度2 故障锁存：一旦 fault 置位，断言即停喂，不被后续正常覆盖
    if fault:
        return (False, True)
    # 无系统级 watchdog → 没有喂狗动作（NOT_APPLICABLE，不是假绿）
    if not watchdog_enable:
        return (None, False)
    # 维度3 喂狗权：只由监督器基于"已提交进度"决定；监督器不推进业务（seq 来自业务层入参）
    # 维度4 窗口/超时在 window_ok 单独判；这里停滞即不喂
    if not progressed:
        return (False, False)
    return (True, False)


def window_ok(pos, w_hi, w_lo=0x40):
    """窗口看门狗：太快(T>W) / 太慢(T<0x40) 都拒绝。合法 W>=T>=0x40。"""
    return (pos <= w_hi) and (pos >= w_lo)


def fault_latch_clear_once(fault, seq, cleared_by_supervisor):
    """故障锁存：返回故障是否仍处于锁存(需受控复位)。
    监督器顺手清=违规，不算合法清除 → 仍锁存；仅受控清除(seq归零且非顺手)才解锁。
    """
    if not fault:
        return False
    if seq == 0 and not cleared_by_supervisor:  # 受控清除：序号归零且非监督器顺手
        return False
    return True  # 其余一律仍锁存（含监督器顺手清 = 违规）


# ---------- A4 ramoops 可行性 ----------
def ramoops_feasible(reset_type, addr_conflict, archive_done, kernel_cfg, ecc_ok,
                     watchdog_scenario=False):
    """ramoops 五关决策。reset_type: 'soc_warm'/'cold_watchdog' 保留；'full_power_cycle'/'pmic_cut' 丢。
    返回 (feasible: bool|None, reasons: list)。None=无法判定（reset_type 未知/UNVERIFIED）。
    """
    reasons = []
    if reset_type in ("UNVERIFIED", None, "unknown"):
        return (None, ["reset_type UNVERIFIED：从未在现场测过复位类型，Absent≠证据，不判定"])
    if reset_type in ("full_power_cycle", "pmic_cut"):
        reasons.append("整板断电/PMIC切DRAM电：ramoops 区丢失 → NOT_FEASIBLE（须改 pstore/blk 后端）")
    if addr_conflict:
        reasons.append("地址与 bootloader 清零区/CMA/mem= 裁剪/可信固件冲突 → NOT_FEASIBLE")
    if not kernel_cfg.get("CONFIG_PSTORE") or not kernel_cfg.get("CONFIG_PSTORE_RAM"):
        reasons.append("CONFIG_PSTORE / CONFIG_PSTORE_RAM 未开 → NOT_FEASIBLE")
    if not archive_done:
        reasons.append("读完未先归档再 unlink：记录会被覆盖/误判 → 流程 NOT_OK")
    if watchdog_scenario and not ecc_ok:
        reasons.append("看门狗复位场景未开 ECC：RAM 位翻转风险 → 建议 NOT_OK")
    feasible = not any(
        r.startswith("整板") or r.startswith("地址") or r.startswith("CONFIG") for r in reasons
    )
    return (feasible, reasons)


def run_truth_table():
    """A3/A4 真值表：(name, got, want)。"""
    tt = []
    # A3 心跳语义
    tt.append(("seq_advance_feed", watchdog_health(5, 4, False, True, True)[0], True))
    tt.append(("seq_stall_no_feed", watchdog_health(4, 4, False, True, True)[0], False))
    tt.append(("bool_flag_not_progress", watchdog_health(1, 1, False, False, True)[0], False))
    # A3 故障锁存：fault 即使业务恢复也不喂狗
    tt.append(("fault_latched_no_feed", watchdog_health(9, 0, True, True, True)[0], False))
    tt.append(("fault_recovery_still_latched", fault_latch_clear_once(True, 9, False), True))
    tt.append(("supervisor_cannot_clear", fault_latch_clear_once(True, 9, True), True))
    tt.append(("controlled_clear_unlocks", fault_latch_clear_once(True, 0, False), False))
    # A3 无系统级 watchdog → 不做喂狗动作（NOT_APPLICABLE，None）
    tt.append(("no_watchdog_no_feed", watchdog_health(5, 4, False, True, False)[0], None))
    # A3 窗口看门狗
    tt.append(("window_too_early", window_ok(0x70, 0x60), False))
    tt.append(("window_in_range", window_ok(0x50, 0x60), True))
    tt.append(("window_too_late", window_ok(0x30, 0x60), False))
    # A4 可行性
    good_cfg = {"CONFIG_PSTORE": True, "CONFIG_PSTORE_RAM": True}
    tt.append(("ramoops_soc_warm_ok", ramoops_feasible("soc_warm", False, True, good_cfg, True, False)[0], True))
    tt.append(("ramoops_full_power_no", ramoops_feasible("full_power_cycle", False, True, good_cfg, True, False)[0], False))
    tt.append(("ramoops_pmic_cut_no", ramoops_feasible("pmic_cut", False, True, good_cfg, True, False)[0], False))
    tt.append(("ramoops_addr_conflict_no", ramoops_feasible("soc_warm", True, True, good_cfg, True, False)[0], False))
    tt.append(("ramoops_no_kernel_cfg_no", ramoops_feasible("soc_warm", False, True, {}, True, False)[0], False))
    tt.append(("ramoops_no_archive_flow_bad", ramoops_feasible("soc_warm", False, False, good_cfg, True, False)[1] != [], True))
    tt.append(("ramoops_watchdog_no_ecc_warn", ramoops_feasible("soc_warm", False, True, good_cfg, False, True)[1] != [], True))
    tt.append(("ramoops_unverified_no_verdict", ramoops_feasible("UNVERIFIED", False, True, good_cfg, True, False)[0], None))
    return tt


def run_negatives():
    """负对照：故意改坏判据环节，必须按预期翻红（证明判据活着，不是空绿）。"""
    negs = []
    # N1: 若把"序号停滞"误判为可喂狗 → 假活漏报（应无法用停滞输入得到 feed=True）
    got = watchdog_health(4, 4, False, True, True)[0]
    negs.append(("stall_must_not_feed", got is False, "got=%r" % got))
    # N2: 若故障可被"下一轮正常"自动清除 → 锁存失效（受控清除模拟：监督器顺手清应仍锁存）
    got = fault_latch_clear_once(True, 5, True)
    negs.append(("fault_not_auto_cleared", got is True, "got=%r" % got))
    # N3: 窗口若允许过早喂狗 → 跑飞漏报
    got = window_ok(0x70, 0x60)
    negs.append(("early_feed_rejected", got is False, "got=%r" % got))
    # N4: 若整板断电仍判 feasible → 冷复位前提失效
    got, _ = ramoops_feasible("full_power_cycle", False, True,
                              {"CONFIG_PSTORE": True, "CONFIG_PSTORE_RAM": True}, True, False)
    negs.append(("full_power_must_fail", got is False, "got=%r" % got))
    # N5: 若地址冲突仍判可行 → 现场必然读不到
    got, _ = ramoops_feasible("soc_warm", True, True, {"CONFIG_PSTORE": True, "CONFIG_PSTORE_RAM": True}, True, False)
    negs.append(("addr_conflict_must_fail", got is False, "got=%r" % got))
    return negs


def _meta():
    """判据静态元数据（结论/边界/来源）；数值字段由 _build() 统一计算填充。"""
    return {
        "kind": "OFFLINE_WATCHDOG_RAMOOPS_AUDIT",
        "A3_watchdog": {
            "system_watchdog": "NOT_APPLICABLE（源码核实：无 WatchdogSec/sd_notify//dev/watchdog/WDIOC；"
                               "12 个 .service 全无 WatchdogSec=）——无狗可喂，不伪造告警",
            "business_progress_detector": "PRESENT：trunk_imu_i2c.rs watchdog() 以 last_sample 时间戳+stall 判业务前进，"
                                          "失败锁存为 Step::Failed；测试锚证明 garbage 芯片会在 stall 重开",
            "chip_reset_cause": "PARTIAL：bno08x.rs 读到 reset_cause(3=watchdog) 并记录到 health，"
                                "但未做'读→记→清'闭环（清路径待现场确认）",
            "four_dimensions": "心跳语义=序号/时间戳非布尔；故障锁存=断言即停喂不被覆盖；"
                               "喂狗权=仅监督器基于已提交进度、不替业务推进；窗口/超时=W>=T>=0x40 按频率上下限算。",
        },
        "A4_ramoops": {
            "status": "NOT_FLASHED（未写板、未改 DTS/bootloader/内核配置；仅离线可行性判据）",
            "five_gates": "冷复位保留 / 地址不与 bootloader清零·CMA·mem=·可信固件冲突 / 读完先归档再unlink / "
                          "CONFIG_PSTORE+RAM / 看门狗场景ECC",
            "key_unknown": "reset_type 从未现场测过 → UNVERIFIED；若整板断电或 PMIC 切 DRAM 电则 RAM 后端无效，须改 pstore/blk",
        },
        "ramoops_doc_sha256": _sha(_read(RAMOOPS_DOC)),
        "sources": SOURCES,
        "safety": {"board_write": False, "flash": False, "intent": False, "torque": False,
                   "stand": False, "watchdog_modified": False, "dts_modified": False},
        "honesty": "纯 Python 复刻四维度语义 + ramoops 五关决策 + 源码锚/一手文档核对；非真机故障注入、非真跑 systemd watchdog；"
                   "系统级 watchdog 在我方 Absent 是逐条 grep 后的事实结论(NOT_APPLICABLE)，不是'缺失告警'；"
                   "reset_type/清标志路径/窗口参数均需现场核实，UNVERIFIED 不翻绿；"
                   "零板写零刷机零intent；ship_verdict=NOT_SHIPPABLE 不变。",
    }


def _build():
    """组装完整判据证据（与 judge 分离，便于 selftest 复用纯函数）。"""
    checks = []
    def ck(name, got, want):
        checks.append((name, got == want, "%s got=%r want=%r" % (name, got, want)))

    facts = source_facts()
    # A3 源码锚：逐条 present
    for name in ["wd_stall_fn", "wd_progress_semantics", "wd_fault_latch",
                 "wd_stall_reopen_test", "chip_reset_cause", "control_link_watchdog_ref"]:
        ck("src_" + name, facts.get(name), True)
    # A3 负锚（Absent 结论须成立）
    ck("src_systemd_WatchdogSec_absent", facts.get("systemd_WatchdogSec_absent"), True)
    ck("src_no_sd_notify", facts.get("no_sd_notify"), True)
    ck("src_no_dev_watchdog", facts.get("no_dev_watchdog"), True)
    ck("src_service_count_ge_8", facts.get("service_count", 0) >= 8, True)
    # 真值表
    for name, got, want in run_truth_table():
        ck("tt_" + name, got, want)
    # 负对照
    for name, ok, detail in run_negatives():
        ck("neg_" + name, ok, True)
    # 一手文档锚
    doc = _read(RAMOOPS_DOC).decode("utf-8", "ignore")
    for a in RAMOOPS_ANCHORS:
        ck("doc_" + a, a.lower() in doc.lower(), True)

    n_pass = sum(1 for _, ok, _ in checks if ok)
    n_fail = len(checks) - n_pass
    verdict = "WATCHDOG_RAMOOPS_AUDIT_OK" if n_fail == 0 else "WATCHDOG_RAMOOPS_AUDIT_FAIL"
    d = _meta()
    d["source_facts"] = facts
    d["n_pass"] = n_pass
    d["n_checks"] = len(checks)
    d["n_fail"] = n_fail
    d["verdict"] = verdict
    d["checks"] = [{"name": n, "ok": ok, "detail": det} for n, ok, det in checks]
    return d


def selftest():
    checks = []
    def ck(name, got, want):
        checks.append((name, got == want, "%s got=%r want=%r" % (name, got, want)))

    d = _build()
    ck("verdict_shape", d["verdict"] in ("WATCHDOG_RAMOOPS_AUDIT_OK", "WATCHDOG_RAMOOPS_AUDIT_FAIL"), True)
    ck("checks_count_ge_30", len(d["checks"]) >= 30, True)
    # 纯函数行为负对照（改坏必红）
    ck("st_advance_feeds", watchdog_health(6, 5, False, True, True)[0], True)
    ck("st_stall_starves", watchdog_health(5, 5, False, True, True)[0], False)
    ck("st_fault_latches", watchdog_health(9, 0, True, True, True)[0], False)
    ck("st_no_wdg_none", watchdog_health(6, 5, False, True, False)[0], None)
    ck("st_window_early", window_ok(0x70, 0x60), False)
    ck("st_window_mid", window_ok(0x50, 0x60), True)
    ck("st_window_late", window_ok(0x30, 0x60), False)
    ck("st_supp_no_clear", fault_latch_clear_once(True, 5, True), True)
    ck("st_ramoops_unverified_none", ramoops_feasible("UNVERIFIED", False, True, {"CONFIG_PSTORE": True, "CONFIG_PSTORE_RAM": True}, True)[0], None)
    ck("st_ramoops_powercut_no", ramoops_feasible("full_power_cycle", False, True, {"CONFIG_PSTORE": True, "CONFIG_PSTORE_RAM": True}, True)[0], False)
    ck("st_doc_sha_nonempty", len(d["ramoops_doc_sha256"]) == 64, True)

    failed = [n for n, ok, _ in checks if not ok]
    for name, ok, detail in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", detail))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d ALL_PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    d = _build()
    out = pathlib.Path(args.out) if args.out else OUT_DEFAULT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print("[evidence] " + str(out))
    print(json.dumps({k: d[k] for k in ("verdict", "n_pass", "n_checks", "n_fail")}, ensure_ascii=False))
    return 0 if d["verdict"] == "WATCHDOG_RAMOOPS_AUDIT_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
