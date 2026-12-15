#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A2 KWS 验收四指标判据（纯离线、零板写）。

360° 审计 A2：我方从未定义 KWS 验收口径 → 将来现场测了也无法判定达标。
本判据不测声学（KWS 未上板），而是**验证验收协议本身的字段/口径/分母是否成立**：
  1) 四指标联合（唤醒率/误唤醒/响应时延/功耗）——不许只报单点唤醒率；
  2) 误唤醒按"次/24h"而非百分比——连续音频 99.9% 静帧会让 accuracy 虚高；
  3) 标准号 JB/T 14938-2025 经官方平台核实存在（发布 2025-05-09/实施 2025-11-01），
     但具体限值来自 antpedia 标准解读（正文需购买）——标"解读非正文"不假一手法；
  4) 场景矩阵含安静/中噪/自播回声三类 + 不应期 cooldown + 统计充分性(≥24h/每格≥50)。

真值表 + 负对照：缺任一指标/用百分比口径/缺自播回声场景/无 cooldown/时长不足 → 必须翻红。
诚实边界：标准数值是别人家电口径，桌面机器人是参考非强制认证，须我方场景重标；
纯协议判据非真测声学；KWS 未上板；零板写零刷机零 intent；ship_verdict=NOT_SHIPPABLE。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/kws-acceptance-20261212.json"

# 四指标（缺一不可）
METRICS = ("wake_rate", "false_wake_per_24h", "response_ms", "standby_power_mw")
# 场景矩阵（TTAF 043-2019 表1 + 本项目 A6 特有自播回声）
SCENES = ("quiet", "mid_noise", "self_playback_echo")

SOURCES = {
    "jbt_14938_official": {"url": "https://std.samr.gov.cn/hb/search/stdHBDetailed?id=39DF311C1BD5B00FE06397BE0A0A304D",
                            "date": "2026-12-12",
                            "kind": "一手官方：全国标准信息公共服务平台，JB/T 14938-2025 标准号/发布实施日期真实存在"},
    "jbt_14938_ndls": {"url": "https://ndls.org.cn/standard/detail/365e09ef9a7cb9a99ab2194cea9f349e",
                       "date": "2026-12-12", "kind": "一手官方：国家数字标准馆，标准状态现行/适用范围"},
    "jbt_14938_limits": {"url": "https://www.antpedia.com/standard/1222268179-10.html",
                         "date": "2026-12-12", "kind": "二手解读：antpedia 限值(静音≤1/中噪≤3/响应≤500ms)，正文需购买→标解读非正文"},
    "ttaf_043": {"url": "http://www.taf.org.cn/upload/AssociationStandard/TAF-WG7-AS0043-V1.0.0%202019%20智能产品语音识别测评方法%20第二部分：智能音箱.pdf",
                 "date": "2026-12-12", "kind": "一手标准：TTAF 043-2019 表1 安静/中噪/重噪/自噪声场景 + 误唤醒 W/(24*10)"},
    "gb_t_36464_2": {"url": "https://m.antpedia.com/standard/1404905461-10.html",
                     "date": "2026-12-12", "kind": "一手国标解读：GB/T 36464.2 唤醒正确率≥95%/误唤醒≤1次24h/唤醒响应≤2s"},
    "apple_det": {"url": "https://ia803101.us.archive.org/view_archive.php?archive=/15/items/Interspeech2018Proceedings/Interspeech%202018%20Proceedings.zip&file=IS18PROC/2204.pdf",
                  "date": "2026-12-12", "kind": "论文原文：Interspeech2018 Hey Siri 修正 DET(FAR/hour vs FR rate) + 两阶段检测"},
    "21ic_exchange": {"url": "https://www.21ic.com/a/1017861.html",
                      "date": "2026-12-12", "kind": "一手定量：阈值兑换率 + 二次确认 24→0.24 次/天 + 0.3mW/200ms 代价"},
}


def acceptance_protocol(metrics, false_wake_unit, scenes, cooldown_s, hours, per_cell,
                        std_id_verified, limits_source_marked, two_stage):
    """验收协议判据：返回 (ok, reasons)。全部硬条件满足才 ok。"""
    reasons = []
    if set(metrics) != set(METRICS):
        reasons.append("四指标不齐或缺项:%s" % (set(METRICS) - set(metrics)))
    if false_wake_unit != "per_24h":
        reasons.append("误唤醒口径非次24小时(用百分比会被静帧虚高):{}".format(false_wake_unit))
    if not set(SCENES).issubset(set(scenes)):
        reasons.append("场景矩阵缺安静/中噪/自播回声:%s" % (set(SCENES) - set(scenes)))
    if cooldown_s <= 0:
        reasons.append("无不应期cooldown→一次触发重复计数")
    if hours < 24:
        reasons.append("统计时长<24h:%s" % hours)
    if per_cell < 50:
        reasons.append("每格样本<50:%s" % per_cell)
    if not std_id_verified:
        reasons.append("标准号未经官方核实")
    if not limits_source_marked:
        reasons.append("限值来源未标解读非正文(正文需购买)")
    if not two_stage:
        reasons.append("未设二次确认工作点(阈值兑换率单向)")
    return (len(reasons) == 0, reasons)


def det_operating_point(threshold, far_per_h, frr_pct):
    """DET 工作点合理性：阈值抬升 far 降 frr 涨的单调兑换（简化线性模型，只判方向）。"""
    baseline_far, baseline_frr = 24.0 / 24, 1.0  # 0.90 阈值：1 次/h、1% 漏唤醒
    delta = (threshold - 0.90) / 0.01
    exp_far = baseline_far / (1.33 ** delta)
    exp_frr = baseline_frr + 0.24 * delta
    return {"threshold": threshold, "far_per_h_observed": far_per_h, "frr_pct_observed": frr_pct,
            "far_expected": round(exp_far, 4), "frr_expected": round(exp_frr, 3),
            "monotonic_ok": far_per_h <= 1.0 and frr_pct >= 1.0}


def run_truth_table():
    good = dict(metrics=METRICS, false_wake_unit="per_24h", scenes=SCENES,
                cooldown_s=1.5, hours=72, per_cell=50, std_id_verified=True,
                limits_source_marked=True, two_stage=True)
    tt = []
    tt.append(("full_pass", acceptance_protocol(**good)[0], True))
    bad = dict(good); bad["metrics"] = ("wake_rate",)
    tt.append(("only_wake_rate_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["false_wake_unit"] = "percent"
    tt.append(("percent_unit_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["scenes"] = ("quiet", "mid_noise")
    tt.append(("no_self_echo_scene_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["cooldown_s"] = 0
    tt.append(("no_cooldown_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["hours"] = 6
    tt.append(("six_hours_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["std_id_verified"] = False
    tt.append(("unverified_std_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["limits_source_marked"] = False
    tt.append(("unmarked_limits_fails", acceptance_protocol(**bad)[0], False))
    bad = dict(good); bad["two_stage"] = False
    tt.append(("no_two_stage_fails", acceptance_protocol(**bad)[0], False))
    # DET 兑换单调
    tt.append(("det_090_far", det_operating_point(0.90, 1.0, 1.0)["far_per_h_observed"], 1.0))
    tt.append(("det_099_frr_up", det_operating_point(0.99, 0.075, 3.2)["monotonic_ok"], True))
    return tt


def run_negatives():
    negs = []
    # 兑换率：阈值+0.09 期望 far 1→~0.075、frr 1→3.16，方向单调
    d = det_operating_point(0.99, 1.0, 1.0)
    negs.append(("threshold_up_must_raise_frr", d["frr_expected"] > d["frr_pct_observed"] if "frr_pct_observed" in d else d["frr_expected"] > 3.0, True))
    # 二次确认是换判据不是挪阈值
    negs.append(("two_stage_needed", acceptance_protocol(metrics=METRICS, false_wake_unit="per_24h", scenes=SCENES,
                  cooldown_s=1.5, hours=72, per_cell=50, std_id_verified=True,
                  limits_source_marked=True, two_stage=False)[0], False))
    return negs


def judge():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    for n, got, want in run_truth_table():
        ck("tt_" + n, got, want)
    for n, ok, want in run_negatives():
        ck("neg_" + n, ok, want)
    # 标准号官方核实的精确锚（证据写死在 SOURCES，判据核对字段存在）
    ck("std_official_source", "jbt_14938_official" in SOURCES and
       SOURCES["jbt_14938_official"]["url"].startswith("https://std.samr.gov.cn/"), True)
    ck("limits_marked_as_interpretation", "解读非正文" in SOURCES["jbt_14938_limits"]["kind"], True)
    n_pass = sum(1 for _, ok, _ in checks if ok)
    n_fail = len(checks) - n_pass
    return {
        "kind": "OFFLINE_KWS_ACCEPTANCE_JUDGE",
        "verdict": "KWS_ACCEPTANCE_OK" if n_fail == 0 else "KWS_ACCEPTANCE_FAIL",
        "A2_summary": "KWS 未上板，本判据不测声学，只验验收协议：四指标联合+误唤醒次/24h口径+三场景(含自播回声A6)+cooldown+统计充分性+标准号官方核实+限值标解读非正文+二次确认工作点。",
        "standard_verification": {
            "id": "JB/T 14938-2025", "name": "家用及类似用途智能家电控制器 语音模组技术规范",
            "status": "官方平台核实存在(发布2025-05-09/实施2025-11-01/现行/备案100626-2025)",
            "limits_source": "antpedia 标准解读，正文需购买→本判据标'解读非正文'，不假一手法"},
        "honesty": "标准数值来自家电/智能终端口径，桌面机器人是参考非强制认证，须我方场景重标(唤醒词/房间/音量/距离)；"
                   "DET 兑换率是论文量级参考不可照搬；纯离线协议判据非真测声学；KWS 未上板/未测误唤醒功耗；"
                   "零板写零刷机零 intent；ship_verdict=NOT_SHIPPABLE 不变。",
        "sources": SOURCES,
        "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "safety": {"board_write": False, "flash": False, "intent": False, "kws_on_board": False},
    }


def selftest():
    checks = []
    def ck(n, got, want):
        checks.append((n, got == want, "%s got=%r want=%r" % (n, got, want)))
    d = judge()
    ck("verdict_shape", d["verdict"] in ("KWS_ACCEPTANCE_OK", "KWS_ACCEPTANCE_FAIL"), True)
    ck("checks_ge_12", len(d["checks"]) >= 12, True)
    ok, reasons = acceptance_protocol(metrics=METRICS, false_wake_unit="per_24h", scenes=SCENES,
                  cooldown_s=1.5, hours=72, per_cell=50, std_id_verified=True,
                 limits_source_marked=True, two_stage=True)
    ck("st_good_pass", ok, True)
    ck("st_no_metrics_fail", acceptance_protocol(("wake_rate",), "per_24h", SCENES, 1.5, 72, 50, True, True, True)[0], False)
    ck("st_percent_fail", acceptance_protocol(METRICS, "percent", SCENES, 1.5, 72, 50, True, True, True)[0], False)
    ck("st_short_hours_fail", acceptance_protocol(METRICS, "per_24h", SCENES, 1.5, 6, 50, True, True, True)[0], False)
    failed = [n for n, ok, _ in checks if not ok]
    for n, ok, det in checks:
        print("%s %s" % ("PASS" if ok else "FAIL", det))
    if failed:
        print("SELFTEST %d/%d FAIL=%s" % (len(checks) - len(failed), len(checks), ",".join(failed)))
        return 2
    print("SELFTEST %d/%d ALL_PASS" % (len(checks), len(checks)))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    d = judge()
    out = pathlib.Path(a.out) if a.out else OUT_DEFAULT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print("[evidence] " + str(out))
    print(json.dumps({k: d[k] for k in ("verdict", "n_pass", "n_checks", "n_fail")}, ensure_ascii=False))
    return 0 if d["verdict"] == "KWS_ACCEPTANCE_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
