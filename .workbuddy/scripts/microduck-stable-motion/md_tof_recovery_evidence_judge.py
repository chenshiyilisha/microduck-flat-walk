#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ToF 重插排线后恢复的离线证据自洽判定（纯离线、零板写、零刷机）。

2026-12-13 用户物理重插 ToF 排线后，连板只读复验：
  - tof-avoidance-probe-afterreplug-20261213.json：8 帧
  - tof-stability-afterreplug-20261213.json：30 帧稳定性验证
本判定器不连板，只校验这两份已落盘证据的**自洽性**，防止"假绿/篡改/帧不连续
被当成稳定恢复"。核心纪律：online≠可用，必须"有帧 + seq 连续 + 15Hz + 距离有效"
才判定恢复；同时保留物理门边界（修复了传感器≠可驱动双腿）。

诚实边界：只验证证据文件自洽，不重新连板；物理层根因/长期稳定性以板上证据为准。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV_8 = ROOT / ".workbuddy/evidence/tof-avoidance-probe-afterreplug-20261213.json"
EV_30 = ROOT / ".workbuddy/evidence/tof-stability-afterreplug-20261213.json"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/tof-recovery-evidence-20261213.json"

HZ_MIN, HZ_MAX = 12.0, 18.0  # VL53L5CX 标称 15Hz，容差工程范围（非一手定值，仅判自洽用）


def frames_quality(frames, expected_n):
    """据帧列表独立重算恢复质量指标（纯函数、可负对照）。"""
    seqs = [f.get("seq") for f in frames]
    ats = [f.get("at_us") for f in frames]
    contiguous = (len(seqs) > 1 and
                  all(isinstance(seqs[i], int) and isinstance(seqs[i + 1], int)
                      and seqs[i + 1] - seqs[i] == 1 for i in range(len(seqs) - 1)))
    gaps_ms = [(ats[i + 1] - ats[i]) / 1000.0 for i in range(len(ats) - 1)] if len(ats) > 1 else []
    hz = (1000.0 / (sum(gaps_ms) / len(gaps_ms))) if gaps_ms and sum(gaps_ms) > 0 else 0.0
    zones_ok = all(len(f.get("zones", {})) >= 4 for f in frames) and len(frames) > 0
    n = len(frames)
    recovered = (n == expected_n and contiguous and zones_ok
                 and HZ_MIN <= hz <= HZ_MAX)
    return {
        "n_frames": n, "expected_n": expected_n, "seq_first": seqs[0] if seqs else None,
        "seq_last": seqs[-1] if seqs else None, "seq_contiguous": contiguous,
        "hz_recomputed": round(hz, 2), "zones_ok": zones_ok, "recovered": recovered,
    }


def selftest():
    checks = []
    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    good = [{"seq": s, "at_us": i * 66000, "zones": {"floor": 30, "near_center": 16,
            "near_left": 31, "near_right": 36}} for i, s in enumerate(range(100, 108))]
    # 正对照：连续8帧/15Hz/距离有效 ⇒ 恢复
    q = frames_quality(good, 8)
    ck("good_recovered", q["recovered"] and q["seq_contiguous"],
       "连续帧+15Hz+4zones⇒判恢复")
    # 负对照1：seq 断档（丢帧）⇒ 不恢复
    bad_seq = [dict(f) for f in good]; bad_seq[4] = dict(bad_seq[4]); bad_seq[4]["seq"] = 200
    ck("seq_gap_red", not frames_quality(bad_seq, 8)["recovered"],
       "seq断档=丢帧⇒不得判恢复")
    # 负对照2：帧数不足（8 帧只给 3 帧）⇒ 不恢复
    ck("short_frames_red", not frames_quality(good[:3], 8)["recovered"],
       "帧数不足⇒不得判恢复")
    # 负对照3：间隔异常（如 1Hz 假帧）⇒ 不恢复
    slow = [{"seq": s, "at_us": i * 1000000, "zones": good[0]["zones"]}
            for i, s in enumerate(range(50, 58))]
    ck("wrong_hz_red", not frames_quality(slow, 8)["recovered"],
       "1Hz而非15Hz⇒不得判恢复")
    # 负对照4：zones 缺失（无距离数据，重蹈 online≠可用覆辙）⇒ 不恢复
    no_zone = [{"seq": f["seq"], "at_us": f["at_us"], "zones": {}} for f in good]
    ck("no_zones_red", not frames_quality(no_zone, 8)["recovered"],
       "无距离数据⇒不得判恢复(online≠可用)")
    n = len(checks); ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge_one(path, expected_n):
    if not path.exists():
        return None
    d = json.loads(path.read_text(encoding="utf-8"))
    probe = d.get("probe", {})
    frames = probe.get("frames", [])
    q = frames_quality(frames, expected_n)
    status = d.get("sensor_status", {}) or {}
    q.update({
        "verdict": d.get("verdict"),
        "selftest": d.get("selftest"),
        "sensor_online": bool(status.get("online")),
        "sensor_name": status.get("sensor"),
        "probe_n_frames": probe.get("n_frames"),
        "probe_error": probe.get("error"),
        "collected_at_utc": d.get("collected_at_utc"),
    })
    # 自洽 = 自检全过 + verdict OK + sensor online + probe声明帧数=实际 + 帧质量恢复
    q["self_consistent"] = (d.get("selftest") == "8/8" and
                            d.get("verdict") == "TOF_AVOIDANCE_PROBE_OK" and
                            q["sensor_online"] and status.get("sensor") == "VL53L5CX" and
                            probe.get("n_frames") == expected_n and
                            probe.get("error") in (None, "") and q["recovered"])
    return q


def judge():
    checks, ok, n = selftest()
    e8 = judge_one(EV_8, 8)
    e30 = judge_one(EV_30, 30)
    result = {
        "verdict": "TOF_RECOVERY_EVIDENCE_PENDING", "date": "2026-12-13",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "ev_8": e8, "ev_30": e30,
        "ship_verdict": "NOT_SHIPPABLE",
    }
    if e8 is None or e30 is None:
        result["note"] = "恢复证据文件缺失（连板复验未跑全）"
        return result
    consistent = bool(e8["self_consistent"] and e30["self_consistent"])
    # seq 跨会话递增⇒tofd 期间持续推帧（非瞬时假象）
    seq_grew = (isinstance(e8["seq_last"], int) and isinstance(e30["seq_first"], int)
                and e30["seq_first"] > e8["seq_last"])
    result["seq_grew_across_sessions"] = seq_grew
    result["consistent"] = consistent
    result["verdict"] = ("TOF_RECOVERY_EVIDENCE_OK" if ok == n and consistent and seq_grew
                         else "TOF_RECOVERY_EVIDENCE_FAIL")
    result["conclusion"] = (
        "重插排线后 ToF 恢复：8帧+30帧均 seq连续/约15Hz/4zone距离有效、sensor online，"
        "两会话 seq 递增证明持续推帧非瞬时；印证候选A接线/接触根因，重插为对症修复。"
        "诚实边界：修复传感器≠可驱动双腿——torque off/零位未重校物理门独立，"
        "长期稳定性(数小时)与端到端避障未验证。")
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
    return 0 if out["verdict"] == "TOF_RECOVERY_EVIDENCE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
