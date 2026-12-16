#!/usr/bin/env python3
"""现场三项物理动作「强制顺序 + 前置依赖 + 跳步」复核判据化（2026-12-16）。

背景 / 缺口
-----------
执行单（microduck-三项物理闭环现场执行单-2026-12-12.md）§2 与状态卡 §2 反复强调：
    [3] 0x0B 零位重校  →  [2] 站立/走路录帧  →  [1] 低电压听感（可独立，随时）
「先重校零位 ... 先录帧没有意义且更易摔」「每步用对应判据脚本判据，不凭姿态肉眼下结论」。
但三项此前**只有各自的单项判据**：
    - 0x0B：md_rezero_offset_math_judge.py  -> OFFSET_MATH_CONSISTENT
    - 走路：md_upright_walk_judge.py         -> UPRIGHT_WALK_OK
    - 低压：md_lowbat_trigger_probe_board.py -> LOW_BAT_TRIGGER_OK
**没有任何判据复核跨项的「顺序对不对 / 有没有跳步 / 前置满不满足」**。
md_onboard_runbook.py 是板上线只读编排、md_recover_plan.py 是恢复命令生成器，都不覆盖此。
项目在 heading A/B 队列踩过「抢跑」的亏（2026-12-16 09:06 误把查询命令当试点进程），
现场三项若跳步同构——单项全绿但整体无效（错误零位下录的走路帧没有意义且更易摔）。

一手依据（逐字锚，selfcheck 真读源文件验证未漂移）
---------------------------------------------------
A1 执行单:34  "[3] 0x0B 零位重校  →  [2] 站立/走路录帧  →  [1] 低电压听感（可独立，随时）"
A2 执行单:37  "先录帧没有意义且更易摔"
A3 执行单:38  "必须在无人扶机、机器人静止时降压"
A4 执行单:43  "电压 ≥7.2 V"
A5 执行单:75  "前置：零位已重校、电压 ≥7.2 V、人在旁扶机"
A6 执行单:68  "重新生成 TOML"
A7 状态卡:65  "每步用对应判据脚本判据，不凭姿态肉眼下结论"
A8 状态卡:65  "回读 PASS ≠ 站立 PASS，站立 PASS ≠ 可步行"
A9 状态卡:42  "强制顺序（不可颠倒）"

判据命题
--------
把三项单项判据的 verdict + 完成时间戳，连同 0x0B 前的关键前置事实（zero 指纹、
电压、homed）送入。判据只做**离线可复核的顺序/前置逻辑**，不碰板、不宣称物理结论：

  S1 完整性   ：三项 verdict + 三时间戳在位（缺 -> UNVERIFIED，不假绿）
  S2 顺序      ：0x0B 回读 PASS 时刻 <= 走路录帧时刻（倒置/缺 0x0B 就录帧 -> VIOLATION）
  S3 走路前置 ：走路时零位非样机 2281/2176 指纹 且 电压 >=7.2V（否则 VIOLATION）
  S4 低压独立 ：降压在静止态、不与走路重叠（mode=independent 豁免；否则 60s 内重叠违规）
  S5 诚实分级 ：回读 PASS != 站立 PASS、站立 PASS != 可步行；can_claim_* 恒 false

  - PHYSICAL_SEQUENCE_COMPLIANT : 三项齐 + 顺序对 + 前置满足 + 低压独立
                                  （≠站得稳走得动、≠零位已物理校正）
  - PHYSICAL_SEQUENCE_VIOLATION : 任一跳步/顺序倒置/前置不满足/低压与走路重叠/锚被破坏
  - UNVERIFIED                  : 缺 verdict / 缺时间戳 / 缺前置事实（Absent not evidence）

诚实边界（恒真）
----------------
can_claim_rezero_done / stands / walks / sequence_shippable 恒 false。
本判据是「现场三项做完、回收证据后」的**离线逻辑复核**：过了只说明证据自洽、
顺序合规，不等于零位已物理校正/站得稳/走得动/低压听感真实。
全程离线只读，零板写零 intent 零 torque 零 HOME 零 0x0B，ship_verdict=NOT_SHIPPABLE 恒真。

用法
----
  python md_physical_sequence_judge.py --selftest
  python md_physical_sequence_judge.py --example > FIELD.example.json
  python md_physical_sequence_judge.py --input FIELD.json [--out OUT.json] [--json]
"""
import argparse
import json
import sys
from pathlib import Path

OK_VERDICTS = {
    "rezero": "OFFSET_MATH_CONSISTENT",
    "walk": "UPRIGHT_WALK_OK",
    "lowbat": "LOW_BAT_TRIGGER_OK",
}
SAMPLE_FPS = {"2281", "2176", "1372", "1599", "sample", "EXPECTED_SAMPLE_CALIB"}
VOLTAGE_MIN = 7.2
LOWBAT_WINDOW_S = 60  # 无独立标记时，低压与走路相差 <60s 视为「非静止态重叠」保守判违规

# 逐字一手锚：(tag, 相对仓库根路径, 原文 needle)
ANCHORS = [
    ("A1_order", "docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md",
     "[3] 0x0B 零位重校  →  [2] 站立/走路录帧  →  [1] 低电压听感（可独立，随时）"),
    ("A2_no_frame_first", "docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md",
     "先录帧没有意义且更易摔"),
    ("A3_lowbat_static", "docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md",
     "必须在无人扶机、机器人静止时降压"),
    ("A4_voltage", "docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md",
     "电压 ≥7.2 V"),
    ("A5_walk_pre", "docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md",
     "前置：零位已重校、电压 ≥7.2 V、人在旁扶机"),
    ("A6_post_toml", "docs/active/microduck-三项物理闭环现场执行单-2026-12-12.md",
     "重新生成 TOML"),
    ("A7_judge_not_eyeball", "docs/active/microduck-三项物理现场执行状态卡-板不可达-2026-12-15.md",
     "每步用对应判据脚本判据，不凭姿态肉眼下结论"),
    ("A8_pass_ne_pass", "docs/active/microduck-三项物理现场执行状态卡-板不可达-2026-12-15.md",
     "回读 PASS ≠ 站立 PASS，站立 PASS ≠ 可步行"),
    ("A9_no_reorder", "docs/active/microduck-三项物理现场执行状态卡-板不可达-2026-12-15.md",
     "强制顺序（不可颠倒）"),
]


def _repo_root() -> Path:
    # 本文件 <root>/.workbuddy/scripts/microduck-stable-motion/xxx.py
    # parents[0]=stable-motion [1]=scripts [2]=.workbuddy [3]=root
    return Path(__file__).resolve().parents[3]


def _anchor_ok(rel: str, needle: str) -> bool:
    try:
        txt = (_repo_root() / rel).read_text(encoding="utf-8", errors="replace")
        return needle in txt
    except Exception:
        return False


def _ts(t):
    """时间 -> UTC epoch。离线可复现判据：绝不能让主机时区改变 verdict。

    2026-12-16 仿真压测发现的假绿 bug：旧版对 naive 串用 datetime.timestamp()，
    该函数按**主机本地时区**解释 naive 时间；同一份证据在 UTC 主机判 VIOLATION、
    在 UTC+8 主机判 COMPLIANT（mixed naive/aware 用例）。修复：naive 一律视为 UTC，
    aware 按自身 offset 换算。这样 verdict 只取决于证据本身，与跑判据的机器无关。
    """
    if isinstance(t, bool):  # bool 是 int 子类，先挡掉，避免 True->1.0 秒
        return None
    if isinstance(t, (int, float)):
        return float(t)
    if isinstance(t, str) and t.strip():
        try:
            from datetime import datetime, timezone
            dt = datetime.fromisoformat(t.strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:  # naive -> UTC（固定基准，消除主机时区依赖）
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def _fp_is_sample(fp):
    """样机指纹识别，大小写不敏感。

    2026-12-16 仿真压测发现的假绿 bug：'SAMPLE' / 'expected_sample_calib' 等
    大小写变体过去不在 SAMPLE_FPS 精确集合里，绕过 S3a 被当成"自定义标定"。
    统一 casefold 比较，堵住绕过。
    """
    if fp is None:
        return None
    needle = str(fp).strip().casefold()
    return any(needle == str(s).strip().casefold() for s in SAMPLE_FPS)


def _finish(verdict, checks, stats):
    n_fail = sum(1 for c in checks if c["status"] == "FAIL")
    if n_fail:  # 任何 FAIL 强制翻红（一手锚破坏/跳步/前置违规）
        verdict = "PHYSICAL_SEQUENCE_VIOLATION"
    return {
        "verdict": verdict,
        "n_pass": sum(1 for c in checks if c["status"] == "PASS"),
        "n_fail": n_fail,
        "n_unverified": sum(1 for c in checks if c["status"] == "UNVERIFIED"),
        "checks": checks,
        "stats": stats,
        "can_claim_rezero_done": False,
        "can_claim_stands": False,
        "can_claim_walks": False,
        "can_claim_sequence_shippable": False,
        "ship_verdict": "NOT_SHIPPABLE",
        "honesty_note": "回读 PASS ≠ 站立 PASS，站立 PASS ≠ 可步行；顺序合规≠站得稳走得动；"
                        "本判据只做回收证据后的离线逻辑复核，不代表任何物理动作已做。",
    }


def judge(payload):
    if not isinstance(payload, dict):
        return _finish("UNVERIFIED",
                       [{"name": "payload_dict", "status": "UNVERIFIED", "detail": "输入不是 dict"}],
                       {})
    checks = []
    node = {k: (payload.get(k) if isinstance(payload.get(k), dict) else {})
            for k in ("rezero", "walk", "lowbat")}

    # S1: 三项 verdict + 三时间戳在位
    for k in ("rezero", "walk", "lowbat"):
        v = node[k].get("verdict")
        ok = v == OK_VERDICTS[k]
        checks.append({"name": "S1_%s_verdict" % k,
                       "status": "PASS" if ok else ("UNVERIFIED" if v is None else "FAIL"),
                       "detail": "%s verdict=%r (期望 %s)" % (k, v, OK_VERDICTS[k])})
    ts = {k: _ts(node[k].get("at")) for k in node}
    for k in ts:
        checks.append({"name": "S1_%s_ts" % k,
                       "status": "PASS" if ts[k] is not None else "UNVERIFIED",
                       "detail": "%s at=%r" % (k, node[k].get("at"))})

    # S2: 顺序 —— 0x0B 回读 PASS 时刻 <= 走路录帧时刻
    rezero_ok = node["rezero"].get("verdict") == OK_VERDICTS["rezero"]
    if ts["rezero"] is not None and ts["walk"] is not None:
        order = "OK" if ts["rezero"] <= ts["walk"] else "VIOLATION"
    elif not rezero_ok and ts["walk"] is not None:
        order = "VIOLATION"  # 没有合法 0x0B 回读却已录帧 = 跳步
    else:
        order = "UNVERIFIED"
    checks.append({"name": "S2_order_rezero_before_walk",
                   "status": "PASS" if order == "OK" else
                             ("FAIL" if order == "VIOLATION" else "UNVERIFIED"),
                   "detail": "order=%s (rezero_ok=%s rezero_at=%r walk_at=%r)" %
                             (order, rezero_ok, node["rezero"].get("at"), node["walk"].get("at"))})

    # S3: 走路前置 —— 零位非样机 + 电压 >=7.2
    sample = _fp_is_sample(node["rezero"].get("zero_fingerprint"))
    checks.append({"name": "S3a_zero_not_sample",
                   "status": "PASS" if sample is False else ("FAIL" if sample is True else "UNVERIFIED"),
                   "detail": "zero_fingerprint=%r sample=%s" %
                             (node["rezero"].get("zero_fingerprint"), sample)})
    volts = (payload.get("precondition") or {}).get("voltage_v") \
        if isinstance(payload.get("precondition"), dict) else None
    try:
        volts_f = float(volts) if volts is not None else None
    except (TypeError, ValueError):
        volts_f = None
    vstat = "PASS" if (volts_f is not None and volts_f >= VOLTAGE_MIN) else \
            ("FAIL" if volts_f is not None else "UNVERIFIED")
    checks.append({"name": "S3b_voltage_ge_7_2", "status": vstat,
                   "detail": "voltage_v=%r (min %s)" % (volts, VOLTAGE_MIN)})

    # S4: 低压独立 —— 不与走路重叠（mode=independent 豁免）
    mode = str(node["lowbat"].get("mode", "")).strip()
    if mode == "independent":
        overlap = False
    elif ts["lowbat"] is not None and ts["walk"] is not None:
        overlap = abs(ts["lowbat"] - ts["walk"]) < LOWBAT_WINDOW_S
    else:
        overlap = None
    checks.append({"name": "S4_lowbat_static_no_overlap",
                   "status": "PASS" if overlap is False else ("FAIL" if overlap is True else "UNVERIFIED"),
                   "detail": "mode=%r overlap=%s (lowbat_at=%r walk_at=%r)" %
                             (mode, overlap, node["lowbat"].get("at"), node["walk"].get("at"))})

    # 逐字一手锚真读源文件
    for tag, rel, needle in ANCHORS:
        checks.append({"name": "anchor_" + tag,
                       "status": "PASS" if _anchor_ok(rel, needle) else "FAIL",
                       "detail": "一手锚 %s: %s" % (rel.split("/")[-1], needle[:44])})

    n_fail = sum(1 for c in checks if c["status"] == "FAIL")
    n_unver = sum(1 for c in checks if c["status"] == "UNVERIFIED")
    verdict = "PHYSICAL_SEQUENCE_VIOLATION" if n_fail else \
              ("UNVERIFIED" if n_unver else "PHYSICAL_SEQUENCE_COMPLIANT")
    stats = {
        "order": order, "lowbat_overlap": overlap, "zero_is_sample": sample,
        "verdicts": {k: node[k].get("verdict") for k in node},
        "timestamps_present": sum(1 for v in ts.values() if v is not None),
    }
    return _finish(verdict, checks, stats)


def _synth(*, reorder=False, sample_fp=False, voltage=8.0, lowbat_overlap=False,
           drop_verdict=None, drop_ts=None):
    """合成现场证据（仅自检/demo 用，绝不冒充现场实测）。"""
    p = {
        "rezero": {"verdict": "OFFSET_MATH_CONSISTENT", "persist_pass": True,
                   "at": "2026-12-17T10:30:00", "zero_fingerprint": "custom-calib"},
        "walk": {"verdict": "UPRIGHT_WALK_OK", "at": "2026-12-17T10:45:00"},
        "lowbat": {"verdict": "LOW_BAT_TRIGGER_OK", "at": "2026-12-17T11:30:00",
                   "mode": "independent"},
        "precondition": {"voltage_v": voltage, "homed_before_rezero": False},
    }
    if sample_fp:
        p["rezero"]["zero_fingerprint"] = "2281"
    if reorder:
        p["rezero"]["at"] = "2026-12-17T11:00:00"  # 晚于 walk -> 倒置
    if lowbat_overlap:
        p["lowbat"]["at"] = "2026-12-17T10:45:10"
        p["lowbat"].pop("mode", None)
    if drop_verdict:
        p[drop_verdict].pop("verdict", None)
    if drop_ts:
        p[drop_ts].pop("at", None)
    return p


def _synth_with_fp(fp):
    p = _synth()
    p["rezero"]["zero_fingerprint"] = fp
    return p


def selftest() -> int:
    checks = []

    def add(name, cond):
        checks.append((name, bool(cond)))

    clean = judge(_synth())
    add("clean_compliant",
        clean["verdict"] == "PHYSICAL_SEQUENCE_COMPLIANT" and clean["n_fail"] == 0)
    add("neg_reorder_violation",
        judge(_synth(reorder=True))["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")
    add("neg_sample_fp_violation",
        judge(_synth(sample_fp=True))["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")
    add("neg_low_voltage_violation",
        judge(_synth(voltage=6.9))["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")
    add("neg_lowbat_overlap_violation",
        judge(_synth(lowbat_overlap=True))["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")
    add("neg_missing_verdict_unverified",
        judge(_synth(drop_verdict="walk"))["verdict"] == "UNVERIFIED")
    add("neg_missing_ts_unverified",
        judge(_synth(drop_ts="walk"))["verdict"] == "UNVERIFIED")
    add("neg_nondict_unverified", judge(["not", "dict"])["verdict"] == "UNVERIFIED")

    # 2026-12-16 仿真压测回归：两个真发现的假绿 bug 必须被堵住
    # (a) 样机指纹大小写变体必须判 VIOLATION（旧版 SAMPLE/expected_sample_calib 绕过 S3a）
    for _i, variant in enumerate(("SAMPLE", "Sample", "expected_sample_calib", " 2281 ")):
        add("neg_fp_case_%d_%s" % (_i, variant.strip().lower()),
            judge(_synth_with_fp(variant))["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")
    # (b) naive/aware 混合时间必须按 UTC 固定基准，verdict 不随主机时区翻转
    add("ts_naive_is_utc",
        _ts("2026-12-17T10:50:00") == _ts("2026-12-17T10:50:00+00:00"))
    add("ts_bool_rejected", _ts(True) is None and _ts(False) is None)
    p_tz = _synth()
    p_tz["rezero"]["at"] = "2026-12-17T10:50:00"        # naive
    p_tz["walk"]["at"] = "2026-12-17T10:45:00+00:00"    # aware：rezero 晚 5 分钟
    add("neg_mixed_tz_order_violation",
        judge(p_tz)["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")

    # 抹一手锚 -> FAIL 翻红（monkeypatch Path.read_text，验证真读源文件）
    real_read = Path.read_text
    def fake_read(self, *a, **k):
        if "执行单" in str(self) or "状态卡" in str(self):
            return "# mock: 一手锚已抹除"
        return real_read(self, *a, **k)
    Path.read_text = fake_read
    try:
        r_noanchor = judge(_synth())
    finally:
        Path.read_text = real_read
    add("neg_anchor_erased_violation",
        r_noanchor["verdict"] == "PHYSICAL_SEQUENCE_VIOLATION")

    claims = ("can_claim_rezero_done", "can_claim_stands", "can_claim_walks",
              "can_claim_sequence_shippable")
    add("claims_always_false", all(not clean[k] for k in claims))

    ok = sum(1 for _n, v in checks if v)
    for name, v in checks:
        print("  %-4s %s" % ("PASS" if v else "FAIL", name))
    print("SELFTEST %d/%d %s" % (ok, len(checks), "ALL_PASS" if ok == len(checks) else "FAILED"))
    return 0 if ok == len(checks) else 2


def main():
    ap = argparse.ArgumentParser(description="现场三项物理动作强制顺序/前置/跳步复核判据")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--input", help="现场三项证据摘要 JSON（见 --example）")
    ap.add_argument("--example", action="store_true", help="打印输入样例")
    ap.add_argument("--out", help="结果 JSON 落盘")
    ap.add_argument("--json", action="store_true", help="stdout 打印完整 JSON")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if a.example:
        print(json.dumps(_synth(), ensure_ascii=False, indent=2))
        return 0
    if not a.input:
        print("需 --input 或 --selftest 或 --example", file=sys.stderr)
        return 1
    try:
        payload = json.loads(Path(a.input).read_text(encoding="utf-8"))
        r = judge(payload)
    except (OSError, ValueError) as e:
        r = _finish("UNVERIFIED",
                    [{"name": "file_readable", "status": "UNVERIFIED",
                      "detail": "读不到/解析不了: %s" % e}], {})
    text = json.dumps(r, ensure_ascii=False, indent=2)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    if a.json:
        print(text)
    else:
        print("VERDICT %s PASS %d FAIL %d UNVERIFIED %d" %
              (r["verdict"], r["n_pass"], r["n_fail"], r["n_unverified"]))
        for c in r["checks"]:
            if c["status"] in ("FAIL", "UNVERIFIED"):
                print("  %s %s %s" % (c["status"], c["name"], c["detail"][:110]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
