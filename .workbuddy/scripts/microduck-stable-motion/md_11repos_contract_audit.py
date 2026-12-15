#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11 仓技术契约交叉审计判据（纯离线、只读最新快照、零板写）。

2026-12-15 用户"11个仓库都找方向挖掘"：每仓找一个之前没打开过的具体技术方向做一手查证，
与 community11 fresh audit(L1-L10 血缘/差量/方法论/纪律)错开维度——本判据查**技术契约**：
  [1] 官方 microduck policy-manifest schema2：65/15 mouth family 正式契约化，mixed pair fetch/load 双拒；
  [2] diy imu_to_dxl v0.3：Dynamixel2.0/ID200/1Mbps/读地址124/12B(gyro i16+quat IEEE half，w主机重建)；
  [3] community-kit feetech.rs：纯 framing 无依赖可 drop-in、HD-1910 帧格式与校验和来源；
  [4] kissqy joint-scale-design148：policy.action_scale 默认0.70、联合倍率独立部署配置、权重/倍率一致性校验；
  [5] replica 官方更新跟踪 12-15：七个程序源码补齐但逐字节复现/A7Z/实机仍待验证；
  [6] rdk-x5 分段颈根：离线测试只验证时序非实机步态/稳定性；
  [7] build-tutorial velocity cfg：课程/步态 reward 配置 + 删 base_lin_vel/height_scan 观测；
  [8] hd1910m source_manifest：全文件 sha256 清单完整性范式。

八层一手对照（全部真源码逐字子串，无推演）。诚实边界：契约事实归契约，数值/硬件线禁照搬；
schema2 65/15 是官方契约但本项目板上部署 61/14；imu_to_dxl ID200/地址124 是血缘规格非本项目现网配置；
action_scale 0.70 是 kissqy 教学值；源码补齐≠逐字节复现≠实机验证；offline cfg 非实机步态。
零板写零 intent 零 torque 零训练启动，ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
BASE = ROOT / ".workbuddy/evidence/community-scan-20261215"

F_MANIFEST = BASE / "microduck-258add0bb8/docs/policy-manifest.md"
F_DIY_IMU = BASE / "microduck-diy-db04d323ca/imu_to_dxl/README.md"
F_KIT_FT = BASE / "microduck-community-kit-07f12f01f8/firmware/v1/patches/feetech.rs"
F_KISS_SCALE = BASE / "Microduck-kissqy-b0aaaa5d25/microduck-hd1910/firmware/console/docs/joint-scale-design148.md"
F_REP_TRACK = BASE / "microduck-replica-330624270e/docs/官方更新跟踪.md"
F_RDK_CTRL = BASE / "rdk-x5-microduck-1b7698dae7/progress/2026-10-23/control/README.md"
F_BT_CFG = BASE / "Microduck-build-tutorial-49678215d0/mjlab_microduck/src/mjlab_microduck/tasks/microduck_velocity_env_cfg.py"
F_HD_MANIFEST = BASE / "microduck-hd1910m-59d5117d2a/docs/source_manifest.json"

G1 = ("schema2_mouth_family", "mixed_pair_refused")
G2 = ("imu_dxl_contract", "quat_half_w_rebuild")
G3 = ("feetech_dropin_framing", "frame_checksum_source")
G4 = ("action_scale_default", "joint_scale_separate", "weight_scale_consistency")
G5 = ("seven_programs_sources", "not_byte_repro_verified")
G6 = ("offline_timing_only", "apache_upstream")
G7 = ("curriculum_reward_cfg", "obs_pruned")
G8 = ("full_file_sha_manifest",)


def _txt(p):
    return p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else ""


def _has(text, *subs):
    return all(s in text for s in subs)


def judge():
    mf = _txt(F_MANIFEST)
    diy = _txt(F_DIY_IMU)
    ft = _txt(F_KIT_FT)
    ks = _txt(F_KISS_SCALE)
    rep = _txt(F_REP_TRACK)
    rdk = _txt(F_RDK_CTRL)
    bt = _txt(F_BT_CFG)
    hdm = _txt(F_HD_MANIFEST)
    return {
        "g1_manifest": {
            "schema2_mouth_family": _has(mf, "The policy manifest, schema 2",
                                         "65` for the mouth family", "`65`/`15`"),
            "mixed_pair_refused": _has(mf, "a mixed pair (`65`/`14`, `61`/`15`) is refused at fetch and at load"),
            "layer": "OFFICIAL_CONTRACT_SCHEMA2",
            "note": "官方 schema2 把 65/15 mouth family 契约化、mixed pair 双拒；对位本项目训练侧65D mouth-v1有官方依据但板上仍61/14",
        },
        "g2_imu": {
            "imu_dxl_contract": _has(diy, "ID 200", "Dynamixel **2.0**", "1 000 000", "控制环读地址"),
            "quat_half_w_rebuild": _has(diy, "IEEE half", "`w` 由主机重建"),
            "layer": "IMU_BUS_CONTRACT",
            "note": "血缘上游 imu_to_dxl v0.3 规格 ID200/地址124/12B；是血缘规格非本项目现网配置，禁照搬",
        },
        "g3_feetech": {
            "feetech_dropin_framing": _has(ft, "deliberately dependency-free",
                                           "can be dropped into `duck-control`"),
            "frame_checksum_source": _has(ft, "instruction: FF FF ID LEN INST",
                                          "SUM          = ID + LEN + INST + ADDR"),
            "layer": "ACTUATOR_FRAME_PROTOCOL",
            "note": "HD-1910 帧格式与校验和来源一手；纯framing范式可迁移，帧值属上游硬件线",
        },
        "g4_scale": {
            "action_scale_default": _has(ks, "policy.action_scale", "默认 0.70", "0.10—1.00"),
            "joint_scale_separate": _has(ks, "deployment-execution.json.action_scale"),
            "weight_scale_consistency": _has(ks, "相同 ONNX 配旧倍率不能报告成功"),
            "layer": "WEIGHT_CONFIG_CONSISTENCY",
            "note": "权重与运行倍率分离+加载一致性校验范式；0.70/1.00 是kissqy教学值禁照搬",
        },
        "g5_replica": {
            "seven_programs_sources": _has(rep, "2026-12-15", "补齐七个配套程序的公开源码"),
            "not_byte_repro_verified": _has(rep, "逐字节复现", "实机表现仍待验证",
                                            "本次只核对源码和发布元数据，未重跑测试"),
            "layer": "TRACK_NOT_INTEGRATE",
            "note": "12-15 补齐七程序源码但逐字节复现/A7Z/实机未验证；追踪≠集成新一手证据",
        },
        "g6_rdk": {
            "offline_timing_only": _has(rdk, "只验证11号分段时序", "不是实机步态、动力学或稳定性验证"),
            "apache_upstream": _has(rdk, "许可沿用仓库Apache-2.0"),
            "layer": "OFFLINE_VERIFY_HONESTY",
            "note": "离线测试只验证时序非实机步态；与本项目彩排≠评估诚实边界同构",
        },
        "g7_build_tutorial": {
            "curriculum_reward_cfg": _has(bt, "reward_based_staged_curriculum", "stepping_curriculum"),
            "obs_pruned": _has(bt, 'del cfg.observations["actor"].terms["base_lin_vel"]'),
            "layer": "TRAIN_CFG_XL330_LINE",
            "note": "XL330线 velocity 课程/观测裁剪配置；硬件线不同只记差异不照搬",
        },
        "g8_hd_manifest": {
            "full_file_sha_manifest": _has(hdm, "README.md", "docs/training.md", "docs/skill_validation.json"),
            "layer": "ARTIFACT_INTEGRITY_PARADIGM",
            "note": "全文件 sha256 清单范式；对位本项目 KWS 模型完整性判据，清单存在≠逐项已验",
        },
    }


GROUPS = {
    "g1_manifest": G1, "g2_imu": G2, "g3_feetech": G3, "g4_scale": G4,
    "g5_replica": G5, "g6_rdk": G6, "g7_build_tutorial": G7, "g8_hd_manifest": G8,
}


def verdict(data):
    ok = all(all(data[g][k] for k in keys) for g, keys in GROUPS.items())
    b = data.get("honest_boundary", "")
    ok = ok and all(s in b for s in ("NOT_SHIPPABLE", "禁照搬", "契约", "不等于"))
    return "REPOS_CONTRACT_AUDIT_OK" if ok else "REPOS_CONTRACT_JUDGE_FAIL"


HONEST = (
    "★11仓每仓找方向挖掘=技术契约交叉审计，与community11(血缘/差量/方法论/纪律)维度错开："
    "官方schema2把65/15 mouth family契约化(mixed pair fetch/load双拒)——本项目训练侧65D mouth-v1"
    "有官方依据但板上仍61/14；imu_to_dxl ID200/地址124/IEEE half是血缘规格非本项目现网配置禁照搬；"
    "HD-1910帧格式与校验和来源一手、纯framing范式可迁移但帧值属上游硬件线；kissqy action_scale0.70/"
    "联合倍率1.00是教学值禁照搬，权重与运行倍率分离+加载一致性校验范式可借鉴；replica 12-15补齐"
    "七程序源码但逐字节复现/A7Z/实机表现仍待验证——追踪不等于集成；rdk-x5离线测试只验证时序非实机；"
    "build-tutorial是XL330硬件线配置仅记差异；hd1910m全文件sha清单存在不等于逐项已验；"
    "本判据只读最新快照零板写零intent零torque零训练启动，不声称本项目已具备上述任一能力，"
    "ship_verdict=NOT_SHIPPABLE 不变。"
)


def selfcheck():
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    good = {g: {k: True for k in keys} for g, keys in GROUPS.items()}
    good["honest_boundary"] = HONEST
    add("正向判据通过", verdict(good) == "REPOS_CONTRACT_AUDIT_OK")
    for g, keys in GROUPS.items():
        for k in keys:
            d = json.loads(json.dumps(good)); d[g][k] = False
            add(f"负对照:{g}.{k}丢失必红", verdict(d) == "REPOS_CONTRACT_JUDGE_FAIL")
    d = json.loads(json.dumps(good)); d["honest_boundary"] = ""
    add("负对照:诚实边界抹掉必红", verdict(d) == "REPOS_CONTRACT_JUDGE_FAIL")

    j = judge()
    live = {
        "源码:G1 schema2 mouth family 逐字": j["g1_manifest"]["schema2_mouth_family"] and j["g1_manifest"]["mixed_pair_refused"],
        "源码:G2 imu_to_dxl 契约逐字": j["g2_imu"]["imu_dxl_contract"] and j["g2_imu"]["quat_half_w_rebuild"],
        "源码:G3 feetech framing 逐字": j["g3_feetech"]["feetech_dropin_framing"] and j["g3_feetech"]["frame_checksum_source"],
        "源码:G4 weight/config 一致性逐字": all(j["g4_scale"][k] for k in G4),
        "源码:G5 replica 追踪不等于集成逐字": all(j["g5_replica"][k] for k in G5),
        "源码:G6 rdk 离线诚实逐字": all(j["g6_rdk"][k] for k in G6),
        "源码:G7 build-tutorial cfg 逐字": all(j["g7_build_tutorial"][k] for k in G7),
        "源码:G8 hd manifest 逐字": j["g8_hd_manifest"]["full_file_sha_manifest"],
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
    ap.add_argument("--out", default=str(BASE / "repos-contract-audit-20261215.json"))
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    data = judge()
    data["id"] = "repos-contract-audit-20261215"
    data["checked_date"] = "2026-12-15"
    data["scope"] = "用户11仓都找方向挖掘：每仓一个未打开过的具体技术方向，查技术契约(与community11血缘/差量/方法论/纪律维度错开)"
    data["honest_boundary"] = HONEST
    data["verdict"] = verdict(data)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"verdict={data['verdict']} out={out}")
    for g in GROUPS:
        print(f"{g}={data[g]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
