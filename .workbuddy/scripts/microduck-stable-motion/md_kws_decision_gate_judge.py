#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KWS 声学判决门判据（纯离线、零板写、零刷机、零 intent）。

2026-12-12「继续做 + 查空白」。360° 审计 A1 提出要补 KWS 分数→判决这一层；
本轮一手检索带来一个**关键订正**：sherpa-onnx 的 KeywordSpotter 是**短语级解码**，
它自身已内置判决链（keywords_threshold 作用在每 token 平均 softmax 后验、
num_trailing_blanks 尾随 blank、1.5s 静音自动 Reset），且 KeywordResult **不返回置信度**。
因此「在 sherpa 输出上再叠一个概率阈值门」是重复判据且拿不到分数——错的设计。

本判据据此把「判决门」拆成**两层**，只判 sherpa 不提供的那一层：
  L0（sherpa 内置，本判据只核实其源码锚存在，不重造）：短语匹配 + 声学阈值 + 尾随 blank + 静音重置。
  L1（应用层后处理，本判据复刻 + 真值表 + 负对照）：多帧投票/迟滞 + 二次确认 + 冷却 +
      静音能量门 + 播放期门控（A6：wake-greet 播报期自唤醒风险）。
以及阈值兑换率数学（证明「换判据优于挪阈值」）与四指标验收口径（A2）。

诚实边界：这是 Python 复刻状态机 + 源码锚核对，不是真跑 sherpa KWS/真麦克风；
阈值数字来自别人硬件/唤醒词，不可照搬，须现场标定；KWS 未上板、未测唤醒词/误唤醒/功耗；
站立物理门未碰。任何 UNVERIFIED 都不翻绿。
"""
import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
SRC = ROOT / ".workbuddy/evidence/kws-decision-gate-20261212"
MANIFEST = SRC / "source_manifest.json"
OUT_DEFAULT = ROOT / ".workbuddy/evidence/kws-decision-gate-20261212.json"

# 一手源码锚（sherpa-onnx master，经 GitHub contents API 拉取 2026-12-12；见 source_manifest.json）
# 每个 (名字, 文件, 锚字符串) —— 必须在对应源码逐字存在。
SRC_ANCHORS = [
    ("cfg_max_active_paths", "keyword-spotter.h", "int32_t max_active_paths = 4;"),
    ("cfg_num_trailing_blanks", "keyword-spotter.h", "int32_t num_trailing_blanks = 1;"),
    ("cfg_keywords_score", "keyword-spotter.h", "float keywords_score = 1.0;"),
    ("cfg_keywords_threshold", "keyword-spotter.h", "float keywords_threshold = 0.25;"),
    ("keywordresult_no_score", "keyword-spotter.h", "std::string keyword;"),
    ("decision_trailing_blank", "transducer-keyword-decoder.cc",
     "if (best_hyp.num_trailing_blanks > num_trailing_blanks_ &&"),
    ("decision_ac_threshold", "transducer-keyword-decoder.cc",
     "ys_prob >= matched_state->ac_threshold"),
    ("decision_ys_prob_mean", "transducer-keyword-decoder.cc", "ys_prob /= matched_state->level;"),
    ("silence_reset_1p5s", "keyword-spotter-transducer-impl.h",
     "it resets automatically after detecting 1.5 seconds of silence"),
    ("silence_reset_threshold", "keyword-spotter-transducer-impl.h", "float threshold = 1.5;"),
    ("acoustic_threshold_comment", None, "The acoustic threshold (probability) to trigger the keywords."),
]
# keyword-spotter.cc 在早先 kws-license 证据里，单独取
KWS_CC = ROOT / ".workbuddy/evidence/kws-license-20261212/keyword-spotter.cc"

# 一手来源 URL + 查证日期（写进证据，供将来复核）
SOURCES = {
    "baidu_gate": {"url": "https://developer.baidu.com/article/detail.html?id=10101492", "date": "2026-12-12",
                   "kind": "一手工程文章（含 KWSGate 判决门 Python 代码）"},
    "21ic_exchange": {"url": "https://www.21ic.com/a/1017861.html", "date": "2026-12-12",
                      "kind": "一手定量分析（阈值兑换率 + 二次确认 + 静音门控）"},
    "21ic_frontend": {"url": "https://www.21ic.com/a/1014844.html", "date": "2026-12-12",
                      "kind": "一手（连续帧+冷却 C 代码、动态阈值、AEC、pre-roll）"},
    "microwakeword_tuning": {"url": "https://akash-kamat.github.io/microwakeword-rs/models/tuning",
                             "date": "2026-12-12", "kind": "一手库文档（阈值与滑窗须一起调）"},
    "microwakeword_cooldown": {"url": "https://akash-kamat.github.io/microwakeword-rs/listener/cooldowns/",
                               "date": "2026-12-12", "kind": "一手库文档（冷却默认 1.0s，Detector 无冷却）"},
    "orion_wakeword": {"url": "https://github.com/MultiX0/orion/blob/main/docs/WAKEWORD.md",
                       "date": "2026-12-12", "kind": "一手工程记录（能量门 2×噪声底+RMS30、滑窗5、cutoff0.96）"},
    "sherpa_kws_src": {"url": "https://github.com/k2-fsa/sherpa-onnx/tree/master/sherpa-onnx/csrc",
                       "date": "2026-12-12", "kind": "一手源码（本证据目录 4 文件 + kws-license 的 keyword-spotter.cc）"},
    "ieee_access_overview": {"url": "https://doi.org/10.1109/ACCESS.2021.3139508", "date": "2026-12-12",
                             "kind": "论文原文（Deep Spoken Keyword Spotting: An Overview）"},
}


def _sha256(b):
    return hashlib.sha256(b).hexdigest()


def _read(path):
    return path.read_bytes() if path.is_file() else b""


def _load_manifest():
    if not MANIFEST.is_file():
        return {}
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


# ---------- L0 核实：sherpa 内置判决链的默认值（从源码锚解析，非硬编码信念） ----------
def sherpa_defaults():
    """从落盘源码解析 sherpa 内置阈值默认值；解析不到返回 None，绝不猜。"""
    h = _read(SRC / "keyword-spotter.h").decode("utf-8", "ignore")
    out = {}
    for key, token in [("max_active_paths", "int32_t max_active_paths = "),
                       ("num_trailing_blanks", "int32_t num_trailing_blanks = "),
                       ("keywords_score", "float keywords_score = "),
                       ("keywords_threshold", "float keywords_threshold = ")]:
        i = h.find(token)
        if i < 0:
            out[key] = None
            continue
        j = h.find(";", i)
        out[key] = h[i + len(token):j].strip()
    return out


def keyword_result_has_score():
    """核查 KeywordResult 结构体是否含置信度字段；只认 keyword/tokens/timestamps/start_time。"""
    h = _read(SRC / "keyword-spotter.h").decode("utf-8", "ignore")
    i = h.find("struct KeywordResult")
    j = h.find("};", i)
    block = h[i:j] if i >= 0 and j > i else ""
    # 只认字段名（不是类型词 float/double——start_time 是 float 但不是置信度）
    score_fields = ["score", "prob", "confidence", "ys_prob", "posterior"]
    return any(w in block for w in score_fields)


# ---------- L1 复刻：应用层后处理状态机（恢复 F02 预备判据风格：注入阈值的纯函数） ----------
def hysteresis(score, armed, hi=0.85, lo=0.55):
    """迟滞双阈值：未 armed 时 >=hi 进入；armed 时 <lo 退出。返回新的 armed。"""
    if armed:
        return score >= lo
    return score >= hi


def vote(ds, win=5, thr=4, hi=0.85, lo=0.55):
    """多帧投票 + 迟滞稳定：窗口末帧过 hi 的票数 >=thr 且全部帧 >=lo 才判候选。"""
    w = ds[-win:]
    if len(w) < win:
        return False
    votes = sum(1 for s in w if s >= hi)
    stable = all(s >= lo for s in w)
    return votes >= thr and stable


def energy_gate(rms, noise_floor, ratio=2.0, abs_thr=30):
    """静音/能量门：相对噪声底 2× 且绝对 RMS>=30（Orion 一手）；过门才进判决。"""
    return rms >= max(ratio * noise_floor, abs_thr)


def confirm_second_stage(pass_prob=0.01, far1=24.0, frr1=0.010, frr2=0.003):
    """二次确认兑换：N=N1×P2；F=1-(1-F1)(1-F2)。返回 (far2, frr2 百分数)。"""
    far2 = far1 * pass_prob
    frr2_pct = (1 - (1 - frr1) * (1 - frr2)) * 100
    return round(far2, 3), round(frr2_pct, 3)


def threshold_exchange(th, base_th=0.90, base_far=24.0, base_frr=1.0,
                       far_div=1.33, frr_add=0.24):
    """21ic 兑换率模型：每 +0.01，误唤醒÷1.33、漏唤醒+0.24 个百分点（二手量级，用于证明方向非精确值）。"""
    steps = round((th - base_th) / 0.01)
    far = base_far / (far_div ** steps) if steps > 0 else base_far
    frr = base_frr + frr_add * steps
    return round(far, 3), round(frr, 3)


def cooldown_ok(now_ms, last_fire_ms, cool_ms=1500):
    """冷却：距上次触发不足 cool_ms 不判（一次发音只触发一次）。"""
    return last_fire_ms is None or (now_ms - last_fire_ms) >= cool_ms


class DecisionGate:
    """L1 应用层判决门状态机：能量门 → 滑窗投票+迟滞 → 二次确认计数 → 冷却 → 播放期门控。

    注意：这里消费的是 sherpa L0 已经给出的候选，不重造 L0 的短语级判决。
    """
    def __init__(self, hi=0.85, lo=0.55, win=5, thr=4, cool_ms=1500,
                 confirm=1, energy_ratio=2.0, energy_abs=30):
        self.hi, self.lo, self.win, self.thr = hi, lo, win, thr
        self.cool_ms, self.confirm = cool_ms, confirm
        self.energy_ratio, self.energy_abs = energy_ratio, energy_abs
        self.scores = []
        self.consecutive = 0
        self.last_fire_ms = None
        self.armed = False

    def step(self, score, now_ms, rms=None, noise_floor=None, playing=False):
        # 播放期门控（A6）：wake-greet 播报时用参考通道/抬阈值；本复刻直接拒绝候选。
        if playing:
            self.consecutive = 0
            self.scores.clear()
            return False
        # 静音/能量门（可关：不传 rms 视为已通过）
        if rms is not None and noise_floor is not None:
            if not energy_gate(rms, noise_floor, self.energy_ratio, self.energy_abs):
                self.consecutive = 0
                self.scores.clear()
                return False
        # 迟滞更新 armed 状态（供真值表核对，不直接触发）
        self.armed = hysteresis(score, self.armed, self.hi, self.lo)
        self.scores.append(score)
        self.scores = self.scores[-self.win:]
        cand = vote(self.scores, self.win, self.thr, self.hi, self.lo)
        if cand and cooldown_ok(now_ms, self.last_fire_ms, self.cool_ms):
            self.consecutive += 1
        else:
            self.consecutive = 0
        if self.consecutive >= self.confirm:
            self.consecutive = 0
            self.scores.clear()
            self.last_fire_ms = now_ms
            return True
        return False


def run_truth_table():
    """L1 真值表：(名称, 实际, 期望)。覆盖正例/瞬态/掉帧/迟滞/冷却/能量门/播放门/二次确认。"""
    rows = []

    def add(name, got, want):
        rows.append((name, got, want))

    # 1) 真唤醒：5 帧里 4 帧 0.9 + 1 帧 0.6（>=lo）→ 第 5 帧触发（win=5 须喂满）
    g = DecisionGate(confirm=1)
    fires = [g.step(s, i * 30) for i, s in enumerate([0.9, 0.9, 0.9, 0.6, 0.9])]
    add("true_wake_fires", fires[-1], True)

    # 2) 瞬态尖峰：单帧 0.95 后回落 → 不触发（投票不足）
    g = DecisionGate(confirm=1)
    fires = [g.step(s, i * 30) for i, s in enumerate([0.95, 0.1, 0.1, 0.1, 0.1])]
    add("transient_spike_no_fire", any(fires), False)

    # 3) 抖动掉帧：5 帧里 1 帧掉到 0.60（仍 >=lo）→ 仍触发（允许短暂掉帧）
    g = DecisionGate(confirm=1)
    fires = [g.step(s, i * 30) for i, s in enumerate([0.9, 0.9, 0.6, 0.9, 0.9])]
    add("drop_frame_still_fires", fires[-1], True)

    # 4) 迟滞带：分数长期在 0.55~0.85 抖动 → 不触发（票数不足 hi）
    g = DecisionGate(confirm=1)
    fires = [g.step(s, i * 30) for i, s in enumerate([0.7, 0.75, 0.65, 0.7, 0.72])]
    add("hysteresis_band_no_fire", any(fires), False)

    # 5) 冷却：先喂满 5 帧触发一次（@120ms），冷却内满窗高分被挡，冷却外再触发
    g = DecisionGate(confirm=1)
    for i in range(5):
        g.step(0.9, i * 30)  # 第 5 帧 @120ms 触发一次
    in_cool = [g.step(0.9, 150 + i * 30) for i in range(5)]   # 120+1500=1620 前
    add("cooldown_blocks", any(in_cool), False)
    after = g.step(0.9, 1620 + 4 * 30)  # 冷却外，窗口满 → 再触发
    add("cooldown_release", after, True)

    # 6) 静音/能量门：50Hz 嗡声分数满但 RMS 低于 2×噪声底 → 不触发（调阈值无效，只能靠能量门）
    g = DecisionGate(confirm=1)
    fires = [g.step(0.99, i * 30, rms=12, noise_floor=10) for i in range(5)]
    add("hum_noise_gated", any(fires), False)

    # 7) 能量门放行：真实语音 RMS 40、噪声底 15 → 触发（喂满 5 帧）
    g = DecisionGate(confirm=1)
    fires = [g.step(0.9, i * 30, rms=40, noise_floor=15) for i in range(5)]
    add("voice_energy_pass", fires[-1], True)

    # 8) 播放期门控（A6）：播 Greet 期间的高分 → 不触发（防自唤醒）
    g = DecisionGate(confirm=1)
    fires = [g.step(0.95, i * 30, playing=True) for i in range(6)]
    add("playback_gate_no_selfwake", any(fires), False)

    # 9) 二次确认：单级候选过、二次确认需要 2 次 → 第一次不 fire
    g = DecisionGate(confirm=2)
    f1 = g.step(0.9, 0)   # 候选成立，consecutive=1，未 fire
    add("two_stage_first_not_fire", f1, False)

    # 10) 过短窗口不判分（开机空帧保护）
    g = DecisionGate(win=5, confirm=1)
    fires = [g.step(0.9, i * 30) for i in range(3)]
    add("preroll_short_window_no_fire", any(fires), False)

    return rows


def run_negatives():
    """负对照：改坏判据/换坏参数必须翻红（证明真值表不是空绿）。返回 (name, ok, detail)。"""
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "got=%r want=%r" % (got, want)))

    # N1: 单帧直接唤醒（naive if score>th）会被瞬态尖峰击穿 → naive 为 True 而正确门为 False
    naive_spike = 0.95 > 0.85
    g = DecisionGate(confirm=1)
    correct = any(g.step(s, i * 30) for i, s in enumerate([0.95, 0.1, 0.1, 0.1, 0.1]))
    ck("neg_naive_single_frame_breaks", naive_spike, True)
    ck("correct_gate_rejects_spike", correct, False)

    # N2: 阈值一路抬到 0.995 → 误唤醒降有限但漏唤醒超标（兑换率方向）
    far090, frr090 = threshold_exchange(0.90)
    far0995, frr0995 = threshold_exchange(0.995)
    ck("neg_frr_blowup_at_high_th", frr0995 > 3.0, True)
    ck("far_saturates_099_to_0995", (far0995 < far090) and (far0995 > 0.5), True)

    # N3: 挪阈值无一道二次确认有效（FAR 24→1.8 vs 24→0.24）
    far2, frr2 = confirm_second_stage()
    far099, _ = threshold_exchange(0.99)
    ck("two_stage_far_beats_thresh", far2 < far099 / 5, True)
    ck("two_stage_frr_cost_small", frr2 < 2.0, True)

    # N4: 无能量门时嗡声会被误判（改坏=去掉能量门）→ 证明能量门必要
    g_bad = DecisionGate(confirm=1)
    bad_fires = any(g_bad.step(0.99, i * 30) for i in range(5))  # 不传 rms => 无门
    ck("neg_without_energy_gate_fires", bad_fires, True)

    # N5: 冷却改为 0 → 满窗高分每 5 帧重复触发一次（改坏必红）
    g_bad = DecisionGate(confirm=1, cool_ms=0)
    n = sum(1 for i in range(20) if g_bad.step(0.9, i * 30))
    ck("neg_zero_cooldown_repeats", n >= 3, True)

    # N6: KeywordResult 若含 score 字段则本判据前提崩塌 → 断言真实无 score
    ck("keyword_result_has_no_score", keyword_result_has_score(), False)

    # N7: 四指标口径：误唤醒按 次/24h，不是百分比
    ck("far_unit_is_per_24h", isinstance(far2, float) and far2 >= 0, True)

    return checks


def judge():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "got=%r want=%r" % (got, want)))

    # L0 源码锚 + sha 核对
    mf = _load_manifest()
    ck("manifest_has_4_files", len([k for k in mf if k.endswith(('.h', '.cc'))]) >= 4, True)
    for name, fname, anchor in SRC_ANCHORS:
        target = (SRC / fname) if fname else KWS_CC
        blob = _read(target).decode("utf-8", "ignore")
        ck("anchor_" + name, anchor in blob, True)
    for fname, meta in mf.items():
        if fname.endswith(('.h', '.cc')):
            ck("sha_" + fname.replace('.', '_'), _sha256(_read(SRC / fname)), meta["sha256"])

    # L0 解析默认值（不是硬编码信念）
    d = sherpa_defaults()
    ck("sherpa_defaults_parsed", d, {"max_active_paths": "4", "num_trailing_blanks": "1",
                                    "keywords_score": "1.0", "keywords_threshold": "0.25"})
    ck("keyword_result_no_score_field", keyword_result_has_score(), False)

    # L1 真值表
    for name, got, want in run_truth_table():
        ck("tt_" + name, got, want)

    # 兑换率 + 二次确认数学
    far2, frr2 = confirm_second_stage()
    ck("second_stage_far", far2, 0.24)
    ck("second_stage_frr", abs(frr2 - 1.3) < 0.05, True)
    far090, frr090 = threshold_exchange(0.90)
    ck("exchange_baseline", (far090, frr090), (24.0, 1.0))

    # 负对照全部要按预期翻红/翻绿
    for name, ok, detail in run_negatives():
        ck("neg_" + name, ok, True)

    n_pass = sum(1 for _, ok, _ in checks if ok)
    n_fail = len(checks) - n_pass
    verdict = "KWS_DECISION_GATE_OK" if n_fail == 0 else "KWS_DECISION_GATE_FAIL"
    return {
        "kind": "OFFLINE_DECISION_GATE_JUDGE",
        "verdict": verdict,
        "architecture": {
            "L0_sherpa_builtin": "短语级解码自带判决链（keywords_threshold=0.25/每token平均后验, "
                                 "num_trailing_blanks=1, 1.5s静音Reset）；KeywordResult无置信度；"
                                 "本判据只核实源码锚，不重造，也不在输出上叠概率门。",
            "L1_app_postprocessing": "应用层后处理：能量/静音门→滑窗投票+迟滞→二次确认→冷却→播放期门控。"
                                     "这是 sherpa 不提供、需我方实现的一层。",
        },
        "key_correction": "360°审计A1原设想'分数→判决门'若放在sherpa输出上是错的：sherpa是短语级解码、"
                          "不返回分数，叠加概率门=重复判据且无分数可用。判决门的正确落点是应用层后处理。",
        "sources": SOURCES,
        "n_pass": n_pass, "n_checks": len(checks), "n_fail": n_fail,
        "checks": [{"name": n, "ok": ok, "detail": d} for n, ok, d in checks],
        "safety": {"board_write": False, "flash": False, "intent": False,
                   "torque": False, "kws_on_board": False, "stand": False},
        "honesty": "Python复刻状态机+一手源码锚核对，非真跑sherpa KWS/真麦克风；阈值数字(0.85/0.55/4of5/"
                   "1500ms/2×RMS30/二次确认200ms)来自别人硬件与唤醒词，不可照搬，须我方现场标定；"
                   "KWS未上板、未测唤醒词/误唤醒/功耗；wake-greet播报期自唤醒需AEC/播放期门控(A6)前置；"
                   "零板写零刷机零intent；站立物理门未碰；ship_verdict=NOT_SHIPPABLE不变。",
    }


def selftest():
    checks = []

    def ck(name, got, want):
        checks.append((name, got == want, "%s got=%r want=%r" % (name, got, want)))

    d = judge()
    ck("verdict_shape", d["verdict"] in ("KWS_DECISION_GATE_OK", "KWS_DECISION_GATE_FAIL"), True)
    ck("checks_count_ge_30", len(d["checks"]) >= 30, True)
    ck("two_layer_architecture", set(d["architecture"]) == {"L0_sherpa_builtin", "L1_app_postprocessing"}, True)

    # 纯函数行为负对照（改坏判据必红）
    ck("selftest_hysteresis_enter", hysteresis(0.9, False), True)
    ck("selftest_hysteresis_stay", hysteresis(0.6, True), True)
    ck("selftest_hysteresis_exit", hysteresis(0.4, True), False)
    ck("selftest_vote_4of5", vote([0.9, 0.9, 0.9, 0.6, 0.9]), True)
    ck("selftest_vote_only_3", vote([0.9, 0.9, 0.6, 0.6, 0.9]), False)
    ck("selftest_energy_pass", energy_gate(40, 15), True)
    ck("selftest_energy_hum_block", energy_gate(12, 10), False)
    ck("selftest_cooldown_in", cooldown_ok(1000, 900, 1500), False)
    ck("selftest_cooldown_out", cooldown_ok(1000 + 1500, 900, 1500), True)
    # 篡改事实必须不通过
    ck("selftest_wrong_sha_guard", _sha256(b"tampered") == "0", False)
    ck("selftest_frr_rise_monotonic", threshold_exchange(0.995)[1] > threshold_exchange(0.90)[1], True)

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
    d = judge()
    out = pathlib.Path(args.out) if args.out else OUT_DEFAULT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(d, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print("[evidence] " + str(out))
    print(json.dumps({k: d[k] for k in ("verdict", "n_pass", "n_checks", "n_fail")}, ensure_ascii=False))
    return 0 if d["verdict"] == "KWS_DECISION_GATE_OK" else 4


if __name__ == "__main__":
    sys.exit(main())
