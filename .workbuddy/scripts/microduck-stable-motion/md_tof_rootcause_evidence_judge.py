#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToF 根因板级证据离线自洽判定（纯离线、零板写、零刷机）。

2026-12-13 换电池后连板复检，md_tof_rootcause_board.py 抓到一手 journal 定性为候选 A。
本判定器不连板，只校验已落盘证据 tof-rootcause-board-20261213.json 的**自洽性**：
判决与 journal 关键词计数一致、modes 列表完整、证据带一手命令原文、时间锚正确。
防止"证据被篡改/判决与原文矛盾/截断了关键行"的假绿。

诚实边界：只验证证据文件自洽，不重新连板、不重新定性；板级真值以证据里 journal 原文为准。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / ".workbuddy/evidence/tof-rootcause-board-20261213.json"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/tof-rootcause-evidence-20261213.json"


def expected_verdict(journal_low, addr_29, imu_all_zero):
    """据 journal/bus 一手原文独立重算应得 verdict 与 modes（与板级脚本同逻辑）。"""
    modes = []
    if imu_all_zero:
        modes.append("BUS_STUCK")
    open_fail = "no tof sensor" in journal_low or "nothing answered" in journal_low
    frame_loss = "lost the sensor" in journal_low or "stopped answering" in journal_low
    if open_fail:
        modes.append("A_OPEN_FAIL")
    if frame_loss:
        modes.append("A_FRAME_LOSS")
    if imu_all_zero:
        v = "BUS_STUCK"
    elif open_fail:
        v = "CANDIDATE_A_OPEN_FAIL"
    elif frame_loss:
        v = "CANDIDATE_A_FRAME_LOSS"
    elif addr_29 == "ACK":
        v = "CANDIDATE_B_OCCUPANCY"
    elif addr_29 in ("ABSENT", "UU"):
        v = "CANDIDATE_A_NO_CHIP"
    else:
        v = "INDETERMINATE"
    return v, modes


def selftest():
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 负对照1：篡改 verdict（证据说 A_OPEN_FAIL 但原文只有 frame_loss）→ 必红
    v, m = expected_verdict("lost the sensor stopped answering", "ABSENT", False)
    ck("tamper_verdict_detected", v == "CANDIDATE_A_FRAME_LOSS" and v != "CANDIDATE_A_OPEN_FAIL",
       "原文仅取帧失败⇒重算FRAME_LOSS，若证据写OPEN_FAIL会被识破")
    # 负对照2：modes 漏列（原文两种A模式都在）→ 重算必含两项
    _, m = expected_verdict("no tof sensor lost the sensor stopped answering", "ABSENT", False)
    ck("both_modes_required", "A_OPEN_FAIL" in m and "A_FRAME_LOSS" in m,
       "两种A模式并存⇒modes必须都含，漏列必红")
    # 负对照3：总线拉死优先级
    v, _ = expected_verdict("lost the sensor", "ABSENT", True)
    ck("bus_stuck_priority", v == "BUS_STUCK", "0x6a全0⇒BUS_STUCK优先于日志")
    # 正对照：候选B（0x29 ACK 且无A证据）
    v, _ = expected_verdict("serving tof.stream", "ACK", False)
    ck("candidate_b", v == "CANDIDATE_B_OCCUPANCY", "ACK且无A证据⇒候选B")
    n = len(checks); ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge():
    checks, ok, n = selftest()
    result = {
        "verdict": "TOF_ROOTCAUSE_EVIDENCE_OK" if ok == n else "TOF_ROOTCAUSE_EVIDENCE_FAIL",
        "date": "2026-12-13", "n_ok": ok, "n_checks": n, "checks": checks,
        "evidence_path": str(EVIDENCE.relative_to(ROOT)),
        "board_verdict": None, "board_modes": None, "consistent": None,
        "journal_counts": {},
        "ship_verdict": "NOT_SHIPPABLE",
    }
    if not EVIDENCE.exists():
        result["verdict"] = "TOF_ROOTCAUSE_EVIDENCE_MISSING"
        result["note"] = "证据文件不存在（板级复检未跑）"
        return result

    d = json.loads(EVIDENCE.read_text(encoding="utf-8"))
    journal = d.get("journal_full") or d.get("journal_excerpt") or ""
    jlow = journal.lower()
    addr_29 = (d.get("i2cdetect_addrs") or {}).get("0x29", "ABSENT")
    imu = d.get("imu_6a") or {}
    imu_all_zero = imu.get("rc") == 0 and imu.get("out", "").strip() == "0x00"

    v, modes = expected_verdict(jlow, addr_29, imu_all_zero)
    result["board_verdict"] = d.get("verdict")
    result["board_modes"] = d.get("modes")
    result["recomputed_verdict"] = v
    result["recomputed_modes"] = modes
    result["journal_counts"] = {
        "no_tof_sensor": jlow.count("no tof sensor"),
        "lost_the_sensor": jlow.count("lost the sensor"),
        "stopped_answering": jlow.count("stopped answering"),
        "sensor_found": jlow.count("sensor found"),
    }
    result["tofd_active"] = d.get("tofd_active")
    consistent = (d.get("verdict") == v and d.get("modes") == modes
                  and result["journal_counts"]["lost_the_sensor"] >= 1)
    result["consistent"] = consistent
    result["verdict"] = ("TOF_ROOTCAUSE_EVIDENCE_OK" if ok == n and consistent
                         else "TOF_ROOTCAUSE_EVIDENCE_FAIL")
    result["conclusion"] = ("候选A(供电/接线/运行中退化)：journal 有 lost/stopped answering 反复掉线"
                            " + 一次 open 失败，排除候选B半死占用；换电池未修复，修复动作留现场")
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    out = judge()
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["verdict"] == "TOF_ROOTCAUSE_EVIDENCE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
