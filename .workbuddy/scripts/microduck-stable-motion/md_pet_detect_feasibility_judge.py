#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pet-detect 二级感知 worker 落地可行性判据（纯离线、只读落盘一手证据、零板写）。

2026-12-15 用户"自己找一个方向"：选本项目待拍板项② pet-detect 二级感知 worker。
深挖 DuckBuddy 发现 pet-detect crate(~20KB CNN/40-band log-mel/PettingDetector
streaming+hysteresis/pet-features train-infer parity)，README 与 Cargo.toml 注释明写
"Ported from `apirrone/microduck_pet_detect`"。按本项目 KWS 许可证判据范式——
许可证先行、上游无许可证则 UNVERIFIED 不臆测——先查一手证据：
  * apirrone/microduck_pet_detect GitHub API: license=None, README/Cargo.toml 均无 LICENSE 声明；
  * DuckBuddy 自身 Apache-2.0，但其 pet-detect 是 ported from 无许可证上游 + 自带 ONNX 权重；
  * 板上 plughw:aic3104 麦克风已存在([audio] 开启即读，AEC 判据板上事实)，与 DuckBuddy 同款 codec。

五层一手对照（全部真源码/真 API 逐字子串，无推演）：
 L1 上游许可证 UNVERIFIED：apirrone repo meta license=null + README/Cargo.toml 无 LICENSE 字样
    => 许可证 UNVERIFIED_NO_LICENSE，不可声称可借鉴/可移植。
 L2 ported 血缘 + DuckBuddy 自带许可：DuckBuddy Cargo/README 逐字 "Ported from apirrone"
    + DuckBuddy NOTICE/Cargo 自身 Apache-2.0 + per-component 分层 => ported 不等于上游许可可用。
 L3 算法契约可迁移(方法论级)：40-band log-mel/1s@16k/~20KB CNN/PettingDetector+Start/End
    hysteresis/pet-features 同二进制 train-infer parity => 方法论可迁移，非代码可照搬。
 L4 板上硬件同构但能力未上板：本项目 AEC 判据 board_facts plughw:aic3104 + mic read when
    [audio] on + "KWS 未上板" => 硬件通道同构，但二级感知 worker 未部署、听摸未验证。
 L5 结论边界：许可证 UNVERIFIED + 权重来源未声明 + worker 未上板 + 触觉事件非紧急安全
    => 需先澄清上游许可/权重来源，再现场拍板是否做；零板写零 intent 零 torque 零训练启动；
    ship_verdict=NOT_SHIPPABLE 不变。

★抗假绿纪律：所有锚=落盘一手证据/真源码逐字子串；selfcheck 直接读落盘 JSON+源码逐条断言；
上游许可证"无声明"用 null + 全文无 LICENSE 双重判定，缺一判红。
"""
import argparse
import base64
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
EV = ROOT / ".workbuddy/evidence/pet-detect-20261215"
BASE = ROOT / ".workbuddy/evidence/community-scan-20261215"
DB = BASE / "DuckBuddy-2348b507c8"

F_REPO = EV / "apirrone-repo-meta.json"
F_README = EV / "apirrone-README.json"
F_CARGO = EV / "apirrone-Cargo.json"
F_HEAD = EV / "apirrone-head.json"
F_TREE = EV / "apirrone-tree.json"

F_DB_PET_CARGO = DB / "pet-detect/Cargo.toml"
F_DB_PET_README = DB / "pet-detect/README.md"
F_DB_NOTICE = DB / "NOTICE"
F_DB_CARGO = DB / "Cargo.toml"
F_UP_LIB = DB / "pet-detect/src/lib.rs"
F_UP_TRAIN = DB / "pet-detect/training/train.py"

# 本项目板上音频事实（AEC 判据已落盘的一手证据）
F_AEC = ROOT / ".workbuddy/evidence/aec-selfwake-20261212.json"

L1_BOOL = ("repo_license_null", "readme_no_license", "cargo_no_license", "upstream_public_active")
L2_BOOL = ("ported_from_apirrone", "duckbuddy_apache_self", "weight_source_undeclared")
L3_BOOL = ("logmel_40band", "tiny_cnn", "hysteresis_events", "train_infer_parity")
L4_BOOL = ("board_mic_aic3104", "mic_read_when_audio", "kws_not_on_board")
L5_BOOL = ("license_unverified_gate", "no_claim_portable", "zero_board_write", "ship_not_shippable")


def _txt(p):
    return p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else ""


def _has(text, *subs):
    return all(s in text for s in subs)


def _json(p):
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return {}
    return {}


def _contents_text(p):
    """GitHub contents API 的 base64 content 解码成文本。"""
    d = _json(p)
    c = d.get("content", "")
    if not c:
        return ""
    try:
        return base64.b64decode(c).decode("utf-8", errors="ignore")
    except Exception:
        return ""


def judge_l1_license():
    meta = _json(F_REPO)
    readme, cargo = _contents_text(F_README), _contents_text(F_CARGO)
    lic = meta.get("license")
    head = _json(F_HEAD)
    head_list = head if isinstance(head, list) else []
    return {
        "repo_license_null": lic is None,
        "readme_no_license": "license" not in readme.lower() and "licence" not in readme.lower(),
        "cargo_no_license": "license" not in cargo.lower(),
        "upstream_public_active": (meta.get("private") is False and meta.get("archived") is False
                                   and bool(head_list) and head_list[0].get("sha", "").startswith("beae454")),
        "layer": "UPSTREAM_LICENSE_UNVERIFIED",
        "local_counterpart": "apirrone/microduck_pet_detect 一手 API license=null + README/Cargo 无 LICENSE => 上游许可证 UNVERIFIED_NO_LICENSE，不可声称可借鉴",
    }


def judge_l2_lineage():
    cargo, readme = _txt(F_DB_PET_CARGO), _txt(F_DB_PET_README)
    notice, dbcargo = _txt(F_DB_NOTICE), _txt(F_DB_CARGO)
    return {
        "ported_from_apirrone": _has(cargo, "Ported from `apirrone/microduck_pet_detect`",
                                     "same features, same model, same thresholds")
                                and _has(readme, "Ported from `apirrone/microduck_pet_detect`"),
        "duckbuddy_apache_self": _has(dbcargo, 'license = "Apache-2.0"')
                                 and _has(notice, "modified version of Microduck",
                                          "Apache License, Version 2.0"),
        "weight_source_undeclared": ("pet_detect.onnx" in readme)
                                    and ("models/pet_detect.onnx" in readme)
                                    and "Apache" not in readme.split("models/pet_detect.onnx")[-1][:200],
        "layer": "PORTED_LINEAGE_NOT_LICENSE",
        "local_counterpart": "DuckBuddy 自身 Apache-2.0 但其 pet-detect ported from 无许可证上游、ONNX 权重来源未在 pet-detect README 声明；ported 不等于上游许可可用",
    }


def judge_l3_algorithm():
    readme = _txt(F_DB_PET_README) + _contents_text(F_README)
    lib, train = _txt(F_UP_LIB), _txt(F_UP_TRAIN)
    return {
        "logmel_40band": _has(readme, "40-band log-mel", "16 kHz"),
        "tiny_cnn": _has(_contents_text(F_README), "20 KB tiny CNN", "Conv", "GAP", "Linear"),
        "hysteresis_events": _has(_contents_text(F_README), "PettingEvent::Start",
                                  "PettingEvent::End", "hysteresis")
                             and _has(readme, "PettingDetector", "hysteresis"),
        "train_infer_parity": _has(readme, "same code path the robot runs, so there is no train/infer drift")
                              and _has(_contents_text(F_README), "invokes the Rust `pet_features` binary"),
        "layer": "ALGORITHM_METHOD_TRANSFERABLE",
        "local_counterpart": "40-band log-mel/1s@16k/~20KB CNN/Start-End hysteresis/pet-features 同二进制 parity = 方法论可迁移，非代码可照搬",
    }


def judge_l4_board():
    aec = _json(F_AEC)
    bf = aec.get("board_facts", {})
    honesty = str(aec.get("honesty", ""))
    return {
        "board_mic_aic3104": bool(bf.get("plughw:aic3104")),
        "mic_read_when_audio": bool(bf.get("The mic is read whenever [audio] is on")),
        "kws_not_on_board": _has(honesty, "KWS 未上板", "前瞻设计约束非现网故障"),
        "layer": "BOARD_HARDWARE_ISOMORPHIC_CAPABILITY_NOT",
        "local_counterpart": "板上 plughw:aic3104 麦克风已存在且 [audio] 开启即读，与 DuckBuddy 同款 codec；但 AEC 判据明写 KWS 未上板，二级听摸 worker 未部署未验证",
    }


def judge_l5_boundary():
    return {
        "license_unverified_gate": judge_l1_license()["repo_license_null"]
                                   and judge_l1_license()["readme_no_license"],
        "no_claim_portable": _has(HONEST, "不可声称可借鉴/可移植", "ported 不等于"),
        "zero_board_write": _has(HONEST, "零板写零 intent 零 torque 零训练启动"),
        "ship_not_shippable": "NOT_SHIPPABLE" in HONEST,
        "layer": "DECISION_BOUNDARY",
        "local_counterpart": "许可证 UNVERIFIED + 权重来源未声明 + worker 未上板 => 需先澄清许可/来源再现场拍板；零板写零 intent 零 torque 零训练",
    }


def verdict(data):
    groups = (("l1_license", L1_BOOL), ("l2_lineage", L2_BOOL), ("l3_algorithm", L3_BOOL),
              ("l4_board", L4_BOOL), ("l5_boundary", L5_BOOL))
    ok = all(all(data[g][k] for k in keys) for g, keys in groups)
    b = data.get("honest_boundary", "")
    ok = ok and all(s in b for s in ("UNVERIFIED", "NOT_SHIPPABLE", "许可证", "不声称"))
    return "PET_DETECT_FEASIBILITY_OK" if ok else "PET_DETECT_JUDGE_FAIL"


HONEST = (
    "★许可证先行：apirrone/microduck_pet_detect 一手 API license=null、README/Cargo.toml 无 LICENSE "
    "声明 => 上游许可证 UNVERIFIED_NO_LICENSE，不可声称可借鉴/可移植；DuckBuddy 自身 Apache-2.0 但其 "
    "pet-detect 是 ported from 无许可证上游，ONNX 权重来源未在 pet-detect README 声明，ported 不等于"
    "上游许可可用；40-band log-mel/20KB CNN/Start-End hysteresis/pet-features parity 是方法论可迁移，"
    "非代码可照搬；板上 plughw:aic3104 麦克风已存在([audio] 开即读)与 DuckBuddy 同款 codec，但 AEC "
    "判据明写 KWS 未上板，二级听摸 worker 未部署未验证；听摸是触觉事件非紧急安全，是否做需现场拍板，"
    "不声称本项目已具备听摸能力/可照搬上游；本判据只读落盘一手证据零板写零 intent 零 torque 零训练启动，"
    "ship_verdict=NOT_SHIPPABLE 不变。"
)


def selfcheck():
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    good = {"l1_license": {k: True for k in L1_BOOL}, "l2_lineage": {k: True for k in L2_BOOL},
            "l3_algorithm": {k: True for k in L3_BOOL}, "l4_board": {k: True for k in L4_BOOL},
            "l5_boundary": {k: True for k in L5_BOOL}, "honest_boundary": HONEST}
    add("正向判据通过", verdict(good) == "PET_DETECT_FEASIBILITY_OK")
    for g, keys in (("l1_license", L1_BOOL), ("l2_lineage", L2_BOOL), ("l3_algorithm", L3_BOOL),
                    ("l4_board", L4_BOOL), ("l5_boundary", L5_BOOL)):
        for k in keys:
            d = json.loads(json.dumps(good)); d[g][k] = False
            add(f"负对照:{g}.{k}丢失必红", verdict(d) == "PET_DETECT_JUDGE_FAIL")
    d = json.loads(json.dumps(good)); d["honest_boundary"] = ""
    add("负对照:诚实边界抹掉必红", verdict(d) == "PET_DETECT_JUDGE_FAIL")

    # 真源逐字锚：直接读落盘一手证据 + DuckBuddy 源码
    meta = _json(F_REPO)
    live = {
        "一手:apirrone license=null": meta.get("license") is None,
        "一手:README/Cargo 无 LICENSE 逐字": "license" not in _contents_text(F_README).lower()
                                        and "license" not in _contents_text(F_CARGO).lower(),
        "源码:DuckBuddy ported from apirrone 逐字": _has(_txt(F_DB_PET_CARGO),
            "Ported from `apirrone/microduck_pet_detect`", "same features, same model, same thresholds"),
        "源码:DuckBuddy train-infer parity 逐字": _has(_txt(F_DB_PET_README),
            "same code path the robot runs, so there is no train/infer drift"),
        "一手:上游算法契约逐字": _has(_contents_text(F_README), "40-band log-mel",
            "20 KB tiny CNN", "PettingEvent::Start", "invokes the Rust `pet_features` binary"),
        "证据:板上 aic3104 + KWS未上板 逐字": (lambda a: bool(a.get("board_facts", {}).get("plughw:aic3104"))
            and "KWS 未上板" in str(a.get("honesty", "")))(_json(F_AEC)),
    }
    for name, ok in live.items():
        add(name, ok)

    npass = sum(1 for _, p in checks if p)
    for name, p in checks:
        print(("PASS" if p else "FAIL") + " " + name)
    print(f"SELFTEST {npass}/{len(checks)} " + ("PASS" if npass == len(checks) else "FAIL"))
    return 0 if npass == len(checks) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", default=str(EV / "pet-detect-feasibility-20261215.json"))
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    data = {
        "id": "pet-detect-feasibility-20261215",
        "checked_date": "2026-12-15",
        "scope": "用户自己找方向=本项目待拍板项② pet-detect 二级感知 worker; 一手查 apirrone 上游许可证+DuckBuddy ported 血缘+算法契约+板上 aic3104 事实",
        "sources": {
            "apirrone_repo": "https://api.github.com/repos/apirrone/microduck_pet_detect",
            "apirrone_head": "beae45441cb3d06eb756011c97017866f13bd6ab",
            "duckbuddy_snapshot": "community-scan-20261215/DuckBuddy-2348b507c8 (sha 2348b507c8)",
            "verified": "2026-12-15",
        },
        "l1_license": judge_l1_license(),
        "l2_lineage": judge_l2_lineage(),
        "l3_algorithm": judge_l3_algorithm(),
        "l4_board": judge_l4_board(),
        "l5_boundary": judge_l5_boundary(),
        "honest_boundary": HONEST,
    }
    data["verdict"] = verdict(data)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"verdict={data['verdict']} out={out}")
    for g in ("l1_license", "l2_lineage", "l3_algorithm", "l4_board", "l5_boundary"):
        print(f"{g}={data[g]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
