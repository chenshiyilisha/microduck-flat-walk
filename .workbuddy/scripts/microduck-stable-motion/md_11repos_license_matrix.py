#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11 仓许可证矩阵判据（纯离线、只读最新快照、零板写）。

2026-12-15 用户"11个仓库继续找方向挖掘"：换许可证维度——本项目硬规则"许可证先行"
(KWS 权重许可证/xgoduck KWS 对照都栽在这)，而 11 仓混着 Apache-2.0 / MIT /
CC BY-NC-SA 4.0 非商业 / CC-BY-4.0 / 无声明 UNVERIFIED，正是"哪些能借、哪些禁商用"
的现成一手矩阵。本判据只读各仓 LICENSE/NOTICE/LICENSE-MODELS/THIRD_PARTY 原文，不臆测授权。

六组一手对照（全真文件逐字子串）：
 G1 官方代码vs模型分层：microduck LICENSE=Apache-2.0；microduck_rl LICENSE-MODELS.md 明写
    *.stl = CC BY-NC-SA 4.0 非商业、其余(xml/json)=Apache-2.0 —— 同一仓两套许可。
 G2 衍生仓继承NC：replica NOTICE 代码Apache/3D模型CC BY-NC-SA/衍生作品同许可；rdk-x5 NOTICE
    新增代码Apache但机械+实拍CC BY-NC-SA、"不意味着可据此销售上游产品"。
 G3 非商业复刻明确边界：fanduck LICENSES.md "软件Apache不覆盖机械模型"+"不等于商业生产授权"；
    hd1910m THIRD_PARTY "不将第三方文件统一改授为本项目许可"。
 G4 DuckBuddy 多层：NOTICE 主 Apache-2.0/YuNet MIT/文档 CC-BY-4.0/SenseVoice+GTCRN 安装时各自许可。
 G5 软件仓纯宽松：build-tutorial LICENSE=MIT；diy imu_to_dxl LICENSE=MIT（硬件参考板）。
 G6 apirrone 无声明 UNVERIFIED：pet-detect 上游 license=null（见 pet-detect-feasibility 判据），
    与上述有明确许可证的仓对照 = 无声明不可当作可借。

诚实边界：许可证事实归事实，仓库有 LICENSE ≠ 其内容全部可商用(模型/媒体常 NC)；
Apache/MIT 宽松仓内的 STL/照片可能仍是 NC；CC BY-NC-SA 禁商用且衍生须同许可；
无声明(license=null)判 UNVERIFIED 不可臆测；本判据只读许可证文本不做法务结论、
不改变任何权重可用性、零板写零 intent 零 torque 零训练启动，ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
BASE = ROOT / ".workbuddy/evidence/community-scan-20261215"
PD_EV = ROOT / ".workbuddy/evidence/pet-detect-20261215/apirrone-repo-meta.json"

F_MD_LIC = BASE / "microduck-258add0bb8/LICENSE"
F_RL_MODELS = BASE / "microduck_rl-5cb94acc14/LICENSE-MODELS.md"
F_REP_NOTICE = BASE / "microduck-replica-330624270e/NOTICE.md"
F_RDK_NOTICE = BASE / "rdk-x5-microduck-1b7698dae7/NOTICE.md"
F_FANDUCK = BASE / "fanduck-eb883790b6/LICENSES.md"
F_HD_TP = BASE / "microduck-hd1910m-59d5117d2a/THIRD_PARTY.md"
F_DB_NOTICE = BASE / "DuckBuddy-2348b507c8/NOTICE"
F_BT_LIC = BASE / "Microduck-build-tutorial-49678215d0/LICENSE"
F_DIY_LIC = BASE / "microduck-diy-db04d323ca/imu_to_dxl/LICENSE"

G = {
    "g1_official_split": ("code_apache", "stl_nc_sa", "rest_apache"),
    "g2_derived_nc": ("replica_split", "rdk_split", "no_sale"),
    "g3_nc_boundary": ("fanduck_no_commercial", "hd_no_relicense"),
    "g4_duckbuddy_layers": ("main_apache", "yunet_mit", "docs_ccby", "unused_own_license"),
    "g5_permissive": ("build_tutorial_mit", "diy_mit"),
    "g6_unverified": ("apirrone_no_license",),
}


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


def judge():
    md, rlm = _txt(F_MD_LIC), _txt(F_RL_MODELS)
    rep, rdk = _txt(F_REP_NOTICE), _txt(F_RDK_NOTICE)
    fan, hd = _txt(F_FANDUCK), _txt(F_HD_TP)
    db = _txt(F_DB_NOTICE)
    bt, diy = _txt(F_BT_LIC), _txt(F_DIY_LIC)
    apirrone = _json(PD_EV)
    return {
        "g1_official_split": {
            "code_apache": _has(md, "Apache License", "Version 2.0"),
            "stl_nc_sa": _has(rlm, "Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License",
                              "src/mjlab_microduck/robot/microduck/assets/*.stl"),
            "rest_apache": _has(rlm, "is licensed under the Apache License 2.0"),
            "layer": "SAME_REPO_TWO_LICENSES",
            "note": "官方 microduck 代码 Apache-2.0；microduck_rl 的 *.stl 是 CC BY-NC-SA 4.0 非商业、其余 Apache-2.0",
        },
        "g2_derived_nc": {
            "replica_split": _has(rep, "代码 Apache-2.0", "3D 模型 CC BY-NC-SA", "CC BY-NC-SA 的衍生作品"),
            "rdk_split": _has(rdk, "Apache License 2.0", "CC BY-NC-SA 4.0"),
            "no_sale": _has(rdk, "不意味着可据此销售上游产品"),
            "layer": "DERIVATIVE_INHERITS_NC",
            "note": "replica/rdk-x5 新增代码 Apache 但 3D/实拍/机械继承 CC BY-NC-SA，禁商用",
        },
        "g3_nc_boundary": {
            "fanduck_no_commercial": _has(fan, "CC BY-SA-NC", "软件的 Apache-2.0 条款不覆盖机械模型",
                                          "不等于完整开源硬件、商业生产授权"),
            "hd_no_relicense": _has(hd, "不将第三方文件统一改授为本项目许可", "Apache-2.0"),
            "layer": "LICENSE_DOES_NOT_COVER_MODEL",
            "note": "fanduck/hd1910m 明写软件许可不覆盖机械模型、不统一改授第三方许可",
        },
        "g4_duckbuddy_layers": {
            "main_apache": _has(db, "Apache License, Version 2.0"),
            "yunet_mit": _has(db, "YuNet face detector, OpenCV Zoo", "MIT License"),
            "docs_ccby": _has(db, "CC-BY-4.0"),
            "unused_own_license": _has(db, "SenseVoice and the", "GTCRN denoiser through sherpa-onnx"),
            "layer": "MULTI_COMPONENT_LICENSE",
            "note": "DuckBuddy 主 Apache/YuNet MIT/文档 CC-BY-4.0/SenseVoice+GTCRN 安装时各自许可",
        },
        "g5_permissive": {
            "build_tutorial_mit": _has(bt, "MIT License"),
            "diy_mit": _has(diy, "MIT License"),
            "layer": "PERMISSIVE_CODE_REPOS",
            "note": "build-tutorial 与 diy imu_to_dxl 是 MIT 宽松代码仓（硬件线不同仅记录）",
        },
        "g6_unverified": {
            "apirrone_no_license": apirrone.get("license") is None,
            "layer": "NO_LICENSE_UNVERIFIED",
            "note": "apirrone/microduck_pet_detect license=null——无声明判 UNVERIFIED，不可当作可借",
        },
    }


def verdict(data):
    ok = all(all(data[g][k] for k in keys) for g, keys in G.items())
    b = data.get("honest_boundary", "")
    ok = ok and all(s in b for s in ("NOT_SHIPPABLE", "禁商用", "UNVERIFIED", "不等于"))
    return "LICENSE_MATRIX_OK" if ok else "LICENSE_MATRIX_FAIL"


HONEST = (
    "★许可证先行矩阵：官方代码 Apache-2.0、microduck_rl 的 *.stl 是 CC BY-NC-SA 4.0 非商业"
    "（同仓两套许可）；replica/rdk-x5/fanduck 新增代码宽松但 3D 模型/实拍/机械继承 NC，"
    "fanduck 明写软件许可不覆盖机械模型、不等于商业生产授权，rdk-x5 明写不意味着可销售上游产品；"
    "CC BY-NC-SA 属 NC 非商业许可、此类模型/机械/媒体禁商用且衍生须同许可；"
    "hd1910m 不将第三方文件统一改授；DuckBuddy 主 Apache/YuNet MIT/文档 CC-BY-4.0/"
    "SenseVoice+GTCRN 安装时各自许可；build-tutorial 与 diy imu_to_dxl 是 MIT；apirrone pet-detect "
    "license=null 判 UNVERIFIED。仓库有 LICENSE 不等于其内容全部可商用（模型/媒体常 NC），"
    "Apache/MIT 仓内 STL/照片可能仍 NC，无声明不可臆测授权；本判据只读许可证文本不做法务结论、"
    "不改变任何权重可用性、零板写零 intent 零 torque 零训练启动，ship_verdict=NOT_SHIPPABLE 不变。"
)


def selfcheck():
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    good = {g: {k: True for k in keys} for g, keys in G.items()}
    good["honest_boundary"] = HONEST
    add("正向判据通过", verdict(good) == "LICENSE_MATRIX_OK")
    for g, keys in G.items():
        for k in keys:
            d = json.loads(json.dumps(good)); d[g][k] = False
            add(f"负对照:{g}.{k}丢失必红", verdict(d) == "LICENSE_MATRIX_FAIL")
    d = json.loads(json.dumps(good)); d["honest_boundary"] = ""
    add("负对照:诚实边界抹掉必红", verdict(d) == "LICENSE_MATRIX_FAIL")

    j = judge()
    live = {
        "一手:官方同仓两套许可证逐字": j["g1_official_split"]["stl_nc_sa"] and j["g1_official_split"]["rest_apache"],
        "一手:replica/rdk NC继承逐字": j["g2_derived_nc"]["replica_split"] and j["g2_derived_nc"]["no_sale"],
        "一手:fanduck软件不覆盖模型逐字": j["g3_nc_boundary"]["fanduck_no_commercial"] and j["g3_nc_boundary"]["hd_no_relicense"],
        "一手:DuckBuddy四层许可逐字": all(j["g4_duckbuddy_layers"][k] for k in G["g4_duckbuddy_layers"]),
        "一手:MIT宽松仓逐字": j["g5_permissive"]["build_tutorial_mit"] and j["g5_permissive"]["diy_mit"],
        "一手:apirrone license=null": j["g6_unverified"]["apirrone_no_license"],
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
    ap.add_argument("--out", default=str(BASE / "license-matrix-20261215.json"))
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    data = judge()
    data["id"] = "license-matrix-20261215"
    data["checked_date"] = "2026-12-15"
    data["scope"] = "用户11仓继续挖=许可证维度；本项目许可证先行铁律(权重/媒体常NC)的现成一手矩阵"
    data["honest_boundary"] = HONEST
    data["verdict"] = verdict(data)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"verdict={data['verdict']} out={out}")
    for g in G:
        print(f"{g}={data[g]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
