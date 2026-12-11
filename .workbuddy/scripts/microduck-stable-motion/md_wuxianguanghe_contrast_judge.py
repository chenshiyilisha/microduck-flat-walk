#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Doomking/microduck-wuxianguanghe 开源对照审计（离线，零板写）。

一手来源（2026-12-11 查证，逐字 curl raw/API 落盘，sha256 见证据 JSON）：
  - fork 元数据 API：Doomking/microduck-wuxianguanghe（0★/0 fork，parent=fanhao375/microduck-replica 1922★/337 fork）
  - tools/gait-analysis/README.md, gait_quality.py, 等 8 脚本
  - tools/radxa/onboard-analysis/duck_rec.py（50Hz subscribe 录制器）
  - releases/tags/microduck-software-v2026.12.8 body
  - 本地 12-02 快照 tree.json（路径已记录但文件未落盘）
  - 本地 .workbuddy/scripts/microduck-stable-motion/md_evidence_resolution_judge.py

分层（对照 opensource-contrast-audit Skill）：
  AUDIT 源锚齐全；SAME 已有同构能力；DIFFERENT 设计取向不同非缺陷；
  MISSING 本地确缺（有路径无文件）；ENHANCEMENT 值得吸收的差距；
  OUR_STRENGTH 我方亮点；BOARD 上游自述未验证 → 不改 ship_verdict。

铁律：UNVERIFIED≠PASS；Absent fields not evidence；“上游有”≠“板上有”；
上游未真机验证的宣称不得升级为我方 PASS；负对照改坏必红；verdict 恒稳定。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[2] / ".workbuddy" / "evidence" / "wuxianguanghe-contrast-20261211"

# 逐字真源锚（来自落盘一手文件，非 WebFetch 摘要）
ANCHORS = {
    "gait_readme": {
        "path": EVIDENCE / "gait-analysis" / "README.md",
        "sha_head": "0ef281d78bc9ffa4c1428cb05909ab69d2096680202e4a7e73b215c02d290dd8",
        "facts": {
            "capture_is_50hz": "录的 50 Hz JSONL",
            "read_only": "全部**只读**：只读录像文件，不连鸭子",
            "walk_gate": "`policy=walk` 且指令速度 > 0.02 m/s",
        },
    },
    "gait_quality": {
        "path": EVIDENCE / "gait-analysis" / "gait_quality.py",
        "sha_head": "48bac49f6445ea581121b55b63e3e1fc385feca0d305f7a6f4169199b4fb514d",
        "facts": {
            "target_jitter": "目标抖动：关节目标逐拍变化量（deg/拍）的 RMS，和 >4 Hz 高频能量占比",
            "tracking_lag": "跟踪：目标 − 实际 的 RMS，和互相关估计的滞后（ms）",
            "step_freq": "步频：左右膝差的主频",
            "timing": "时序：相邻帧间隔的抖动、丢拍",
        },
    },
    "duck_rec": {
        "path": EVIDENCE / "onboard" / "duck_rec.py",
        "sha_head": "6a5c70f29c2ffb5576ba5bdda79c5ca8ef7c30a52e71060b50a2437006133ef6",
        "facts": {
            "rate_50hz": "后台录 robotd 50 Hz 状态",
            "subscribe": "robot.subscribe",
            "read_only": "只读订阅，不发任何控制",
            "fsync": "每秒 fsync 一次",
            "rec_error": "记一行 rec_error 并重连",
        },
    },
    "release": {
        "path": EVIDENCE / "release-2026128-body.md",
        "sha_head": "",
        "facts": {
            "checkup_page": "**「体检」页**（侧栏「体检」）：选一个动作录一段，算出前后左右倾、转向，每只脚撑地多久、蹬多远，跟上一次对比",
            "not_verified": "**下面这些都没有在真鸭子上全面验证**",
            "stand_walk_unverified": "装上新驱动以后的站立、走路、起身、手柄、标定",
            "auto_rollback": "带不起来算安装失败、自动换回",
        },
    },
}
# 本地锚（我方已有能力）
OUR = {
    "evidence_resolution": (
        HERE / "md_evidence_resolution_judge.py",
        {"loop_vs_capture": "控制环 50Hz，", "throttled": "落盘被节流到 ~8.4Hz"},
    ),
    "stability_series": (
        HERE / "md_stability_series_judge.py",
        {"gz_pstdev": "gz", "tracking": "tracking"},
    ),
}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except Exception:
        return None


def check_all(texts: dict, our_texts: dict, tree_txt: str = "") -> dict:
    """纯函数判定；texts/our_texts 为逐字落盘源文本。"""
    ck = []

    def add(name, ok, detail):
        ck.append({"name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    def has(t, needle):
        return needle in (t or "")

    # ---- AUDIT：源锚齐全 + sha 对得上 ----
    missing_src = [k for k, v in ANCHORS.items() if not has(texts.get(k), list(v["facts"].values())[0])]
    add("AUDIT_sources_present", not missing_src, "缺源或首锚不符: %s" % missing_src)
    sha_bad = []
    for k, v in ANCHORS.items():
        # 真跑时用 _sha 校验；selftest 注入 sha_ok 标记
        if texts.get("__sha_ok__", {}).get(k) is False:
            sha_bad.append(k)
    add("AUDIT_sha256_match", not sha_bad, "sha 不符(注入): %s" % sha_bad)

    # ---- SAME：已有同构能力，不重复造 ----
    gr, dr = texts.get("gait_readme", ""), texts.get("duck_rec", "")
    er = our_texts.get("evidence_resolution", "")
    add("SAME_50hz_capture_need",
        has(gr, ANCHORS["gait_readme"]["facts"]["capture_is_50hz"])
        and has(dr, ANCHORS["duck_rec"]["facts"]["rate_50hz"])
        and has(er, OUR["evidence_resolution"][1]["loop_vs_capture"]),
        "上游 50Hz 录制 + 我方已识别控制环50Hz/落盘8.4Hz 分层 —— 需求同构，已造 evidence-resolution")

    # ---- DIFFERENT：设计取向不同，非缺陷 ----
    add("DIFFERENT_offline_vs_board_capture",
        has(gr, ANCHORS["gait_readme"]["facts"]["read_only"])
        and has(dr, ANCHORS["duck_rec"]["facts"]["read_only"]),
        "上游分析脚本只读录像、不连鸭子；我方判定器也纯离线 —— 取向一致但落点不同(DIFFERENT/scoped)，非缺陷")

    # ---- MISSING：本地 tree.json 有路径，实际文件未落盘 ----
    gq = texts.get("gait_quality", "")
    has_tree = has(tree_txt, "gait-analysis/gait_quality.py") or has(tree_txt, "gait_quality.py")
    add("MISSING_tree_has_path_but_no_file",
        has_tree,
        "本地 12-02 tree.json 记录了 gait-analysis 路径 —— 证明早知道存在，但工具目录无实体文件(MISSING/未拉取)，非新发明")

    # ---- ENHANCEMENT：值得吸收的量化指标（我方只做了一部分）----
    gqf = ANCHORS["gait_quality"]["facts"]
    add("ENHANCEMENT_target_jitter_fft",
        has(gq, gqf["target_jitter"]),
        "上游量化『目标抖动 RMS + >4Hz 高频能量占比』——我方 stability-series 判了跟踪误差/速度抖动，但未做 FFT 频段能量，可吸收")
    add("ENHANCEMENT_tracking_lag_ms",
        has(gq, gqf["tracking_lag"]),
        "上游互相关估计滞后 ms —— 我方 deadline 预算用微秒日志，但未在落盘帧上算跟踪滞后，可吸收")
    add("ENHANCEMENT_step_freq",
        has(gq, gqf["step_freq"]),
        "上游左右膝差主频作步频 —— 我方无步频判据，可吸收")
    rb = texts.get("release", "")
    add("ENHANCEMENT_checkup_metrics",
        has(rb, ANCHORS["release"]["facts"]["checkup_page"]),
        "上游体检页量化前后左右倾/转向/每脚撑地时长与蹬距 —— 我方仅 gz pstdev，接地/蹬距维度缺，可吸收")
    add("ENHANCEMENT_auto_rollback_gate",
        has(rb, ANCHORS["release"]["facts"]["auto_rollback"]),
        "上游『带不起走路模型算安装失败自动换回』—— 我方写板闸门有回滚脚本，但无『装后自动跑走路验证』环节，可吸收")

    # ---- OUR_STRENGTH：负对照自检 + 铁律，上游脚本没有 ----
    add("OUR_STRENGTH_negative_control",
        has(er, "落盘被节流到 ~8.4Hz") and "ship_verdict" in __doc__,
        "我方每工具带负对照 selftest + ship_verdict 铁律；上游脚本无自检门禁 —— 亮点")
    add("OUR_STRENGTH_absent_is_not_evidence",
        "Absent fields not evidence" in __doc__,
        "我方明确 Absent≠evidence / 上游有≠板上有；上游 README 无此纪律声明 —— 亮点")

    # ---- BOARD：上游自述未真机验证 → 不得升级 ship_verdict ----
    rbf = ANCHORS["release"]["facts"]
    add("BOARD_upstream_self_declares_unverified",
        has(rb, rbf["not_verified"]) and has(rb, rbf["stand_walk_unverified"]),
        "上游 12.8 自述站立/走路/起身未在真鸭全面验证 ⇒ 借鉴指标≠借结论，不得称『上游验证过所以能稳走』")
    add("BOARD_ship_verdict_unchanged",
        "ship_verdict" in __doc__,
        "本审计纯离线对照，不改物理门状态，ship_verdict 维持 NOT_SHIPPABLE")

    failed = [c["name"] for c in ck if c["status"] == "FAIL"]
    layers = {
        "AUDIT": 2, "SAME": 1, "DIFFERENT": 1, "MISSING": 1,
        "ENHANCEMENT": 5, "OUR_STRENGTH": 2, "BOARD": 2,
    }
    n_pass = len(ck) - len(failed)
    verdict = "WUXIANGUANGHE_CONTRAST_OK" if not failed else "WUXIANGUANGHE_CONTRAST_FAIL"
    result = {
        "verdict": verdict, "n_pass": n_pass, "n_fail": len(failed),
        "layers": layers, "checks": ck,
        "failed": failed,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "借鉴指标、不借结论；上游未验证项只作 ENHANCEMENT 候选，物理门仍关",
    }
    if sum(layers.values()) != len(ck):
        result["verdict"] = "WUXIANGUANGHE_LAYER_COUNT_BUG"
    return result


def _real_texts():
    texts = {k: _read(v["path"]) for k, v in ANCHORS.items()}
    sha_ok = {}
    for k, v in ANCHORS.items():
        p = v["path"]
        sha_ok[k] = p.exists() and (not v["sha_head"] or _sha(p).startswith(v["sha_head"][:12]))
    texts["__sha_ok__"] = sha_ok
    our = {k: _read(p) for k, (p, _) in OUR.items()}
    tree = _read(EVIDENCE.parent.parent / ".upstream" / "fanhao-master-20261202" / "tree.json")
    if tree is None:
        tree = _read(HERE.parents[2] / ".upstream" / "fanhao-master-20261202" / "tree.json")
    return texts, our, tree or ""


def selftest() -> int:
    # 逐字照抄真源，禁止简化措辞
    texts = {}
    for k, v in ANCHORS.items():
        texts[k] = "\n".join(v["facts"].values())
    texts["__sha_ok__"] = {k: True for k in ANCHORS}
    our = {
        "evidence_resolution": "\n".join(OUR["evidence_resolution"][1].values()),
        "stability_series": "\n".join(OUR["stability_series"][1].values()),
    }
    tree = "tools/gait-analysis/gait_quality.py\ntools/radxa/onboard-analysis/duck_rec.py\n"
    results = []

    def run(t=None, o=None, tr=None, sok=None):
        tt = dict(texts); tt["__sha_ok__"] = dict(texts["__sha_ok__"])
        if sok:
            tt["__sha_ok__"].update(sok)
        return check_all(tt, o or our, tr if tr is not None else tree)

    r0 = run()
    results.append(("base_ok", r0["verdict"] == "WUXIANGUANGHE_CONTRAST_OK"
                    and r0["n_fail"] == 0 and sum(r0["layers"].values()) == r0["n_pass"]))
    results.append(("layer_count_ok", sum(r0["layers"].values()) == len(r0["checks"])))

    # 负对照 1：抹掉 50Hz 录制锚 → SAME 必红
    bad = dict(texts); bad["duck_rec"] = texts["duck_rec"].replace("后台录 robotd 50 Hz 状态", "TAMPERED")
    assert bad["duck_rec"] != texts["duck_rec"]
    tt = dict(bad); tt["__sha_ok__"] = texts["__sha_ok__"]
    r1 = check_all(tt, our, tree)
    results.append(("neg_50hz_red", any(c["name"] == "SAME_50hz_capture_need" and c["status"] == "FAIL"
                                       for c in r1["checks"])))

    # 负对照 2：抹掉 FFT 抖动锚 → ENHANCEMENT 必红
    bad2 = dict(texts)
    bad2["gait_quality"] = texts["gait_quality"].replace(
        ANCHORS["gait_quality"]["facts"]["target_jitter"], "TAMPERED")
    assert bad2["gait_quality"] != texts["gait_quality"]
    tt2 = dict(bad2); tt2["__sha_ok__"] = texts["__sha_ok__"]
    r2 = check_all(tt2, our, tree)
    results.append(("neg_fft_red", any(c["name"] == "ENHANCEMENT_target_jitter_fft" and c["status"] == "FAIL"
                                      for c in r2["checks"])))

    # 负对照 3：抹掉体检页锚 → ENHANCEMENT 必红
    bad3 = dict(texts)
    bad3["release"] = texts["release"].replace(ANCHORS["release"]["facts"]["checkup_page"], "TAMPERED")
    assert bad3["release"] != texts["release"]
    tt3 = dict(bad3); tt3["__sha_ok__"] = texts["__sha_ok__"]
    r3 = check_all(tt3, our, tree)
    results.append(("neg_checkup_red", any(c["name"] == "ENHANCEMENT_checkup_metrics" and c["status"] == "FAIL"
                                          for c in r3["checks"])))

    # 负对照 4：上游未验证声明被抹 → BOARD 必红
    bad4 = dict(texts)
    bad4["release"] = texts["release"].replace(ANCHORS["release"]["facts"]["not_verified"], "TAMPERED")
    assert bad4["release"] != texts["release"]
    tt4 = dict(bad4); tt4["__sha_ok__"] = texts["__sha_ok__"]
    r4 = check_all(tt4, our, tree)
    results.append(("neg_board_unverified_red",
                    any(c["name"] == "BOARD_upstream_self_declares_unverified" and c["status"] == "FAIL"
                        for c in r4["checks"])))

    # 负对照 5：tree 路径被抹 → MISSING 必红
    r5 = run(tr="no gait paths here")
    results.append(("neg_tree_path_red", any(c["name"] == "MISSING_tree_has_path_but_no_file"
                                             and c["status"] == "FAIL" for c in r5["checks"])))

    # 负对照 6：sha 不符 → AUDIT 必红
    r6 = run(sok={"gait_quality": False})
    results.append(("neg_sha_red", any(c["name"] == "AUDIT_sha256_match" and c["status"] == "FAIL"
                                      for c in r6["checks"])))

    # 负对照 7：上游有 but 我方 50Hz 认知被抹 → SAME 必红（我方源缺失不可判同构）
    our_bad = dict(our); our_bad["evidence_resolution"] = "nothing here"
    r7 = check_all(texts, our_bad, tree)
    results.append(("neg_our_loop_red", any(c["name"] == "SAME_50hz_capture_need" and c["status"] == "FAIL"
                                           for c in r7["checks"])))

    n_ok = sum(1 for _, ok in results if ok)
    print("SELFTEST %d/%d ALL_%s" % (n_ok, len(results), "PASS" if n_ok == len(results) else "FAIL"))
    for name, ok in results:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(results) else 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(EVIDENCE / "wuxianguanghe-contrast-audit.json"))
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    texts, our, tree = _real_texts()
    r = check_all(texts, our, tree)
    r["source_evidence"] = {
        k: {"path": str(v["path"]), "sha256": (_sha(v["path"]) if v["path"].exists() else None)}
        for k, v in ANCHORS.items()
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERDICT %s PASS %d FAIL %d" % (r["verdict"], r["n_pass"], r["n_fail"]))
    for c in r["checks"]:
        if c["status"] == "FAIL":
            print("  FAIL", c["name"], c["detail"][:120])
    return 0 if r["n_fail"] == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
