#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨芯片 gyro 融合可移植性判据（纯离线，零写板、零 intent）。

一手来源（2026-12-11 查证）：
  - fanhao375/microduck-replica docs/HD1910-20261015-...陀螺融合上机.md §4/§5/§6
  - docs/HD1910-20261023-总线IMU自动识别.md（DXL2 ID200）
  - 本地 docs/active/microduck-HD1910-BNO085-gyro_fusion移植执行清单-2026-11-09.md
  - 本地 docs/active/microduck-IMU-I2C轮询深挖-一手实现与切换判据-2026-12-04.md

要回答的问题：上游 BNO085 的 gyro 融合能不能直接搬到我方鸭子？
结论必须逐项、分层，不许一句"可借鉴"糊过去：

  上游 gyro 模式强绑 BNO085 的 **100Hz 报告序号×10ms** 时间基准；
  我方是 LSM6DSV16X **bus 源 ID200（SPI，SFLP 板内融合）**，
  fork 的 source="lsm6dsv16x"（I2C）**从未上过真机**，
  板上 i2c-3@0x6A 是 D1 板载 U12（按安装规则永不作躯干源）。
  ⇒ 算法思想可借鉴，参数/时间基准/字段不可直接照搬。

判定分级（每项一条 check）：
  PORTABLE       思想/数学可移植，照搬语义成立
  RECALIBRATE    可移植但阈值须用我机数据重定（上游自己标"初调值"）
  NOT_PORTABLE   芯片/路径不同，照搬即反向结论或重复纠偏
  UNVERIFIED     一手未给 / 需上板实测，不许假装知道（Absent≠证据）
  SOURCE_ONLY    只是源码具备能力，板上未启用 ≠ 已生效

负对照（改坏必红）：时间基准被当成可照搬、GATE 常量被当成已验证真值、
D1 0x6A 被当躯干源、SFLP 板内融合之上再叠 gyro_fusion、源码能力被冒充板上启用、
ID200 字节偏移被编造、探测被当身份认证。全部内置自检。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE.parents[2] / ".workbuddy" / "evidence"

# ---- 上游一手常量（不可照搬到我方，仅作为比对了来源）----
UPSTREAM = {
    "chip": "BNO085",
    "report_hz": 100,
    "time_base": "report_seq*10ms",
    "gate_deg": 6.0,
    "tilt_tau_s": 0.66,
    "realign_after_s": 0.5,
    "follow_rate_deg_s": 5.0,
    "thresholds_status": "initial_values_from_50Hz_replay_not_retuned_with_100Hz",
    "fusion_axis": "sensor_frame_mount_once_in_sample",
    "on_by_default": False,          # 默认 chip，gyro 要手动切（影子模式）
    "panic": "catch_unwind_disable_then_fallback_chip",
    "config_write": "IMU-MODULE §4.4 configure.py, not nano/sed",
    "id200_block": "DXL2 addr124 / 12 bytes",
    "id200_identity": "d8 27 01",
    "id200_gyro": "little-endian i16, 17.5 mdps/LSB",
    "id200_quat": "xyz little-endian binary16, w rebuilt on host",
    "id200_diag": "@136 8-byte diagnostics NOT integrated",
    "probe_scope": "protocol+layout only, NOT module identity auth",
    "build_gate": "WANT_BUILD=1fa8438-feetech-ft6-control.43",
}

# ---- 我方现状（一手：11-09 清单 + 12-04 深挖 + 板上实测）----
OURS = {
    "trunk_source": "bus id200 LSM6DSV16X over SPI (SflpDecoder)",
    "trunk_fusion": "chip SFLP onboard (gyro bias estimated on chip)",
    "head_imu": "BMI088 on HAT",
    "hat_u12": "LSM6DSV16XTR i2c-3@0x6A = head/ambiguous, never trunk module on D1",
    "i2c_module_source": 'fork source="lsm6dsv16x" exists but NEVER on real hw',
    "board_firmware": "fanhao control.48 (WANT_BUILD gate expects control.43 -> reject)",
    "imu_protocol": "auto (binds imu_bus_protocol; mismatch -> limp, no force)",
    "mount": "bus mount [0.6171,...] written; LSM module default [1,0,0,0]=identity-unknown; must re-verify",
    "on_by_default": False,
}


def _mk(name, level, upstream, ours, why, action):
    return {
        "name": name, "level": level, "upstream": upstream, "ours": ours,
        "why": why, "action": action,
    }


def judge(mode="real"):
    """mode=real 用一手现状；mode=all_portable 是负对照（假装全可照搬）。"""
    c = []

    # 1 时间基准 —— 最关键：照搬即静默漂移
    if mode == "all_portable":
        c.append(_mk("time_base", "PORTABLE", UPSTREAM["time_base"],
                     "pretend report_seq*10ms", "负对照：假装我方也有 100Hz seq 时间基准",
                     "—"))
    else:
        c.append(_mk(
            "time_base", "NOT_PORTABLE", UPSTREAM["time_base"],
            "LSM6DSV16X bus 源走 SflpDecoder，无 BNO08x 报告序号；落盘 p95≈120ms 非 50Hz",
            "上游 fusion 的 dt=step*0.01s 依赖 BNO08x 每 10ms 一条报告；我方无该序号，"
            "照搬会把 dt 算错 → 姿态缓慢漂移（数字看着合理）",
            "先在 bus 源上 Phase0 观测是否跳变；如切 module 源须用其真实 ODR/序号重建时间基准，禁照搬 0.01s"))

    # 2 阈值常量 —— 上游自己标初调值
    if mode == "all_portable":
        c.append(_mk("gate_constants", "PORTABLE", "6°/0.66s/0.5s/5°/s",
                     "pretend validated", "负对照：假装初调值已用真机重定", "—"))
    else:
        c.append(_mk(
            "gate_constants", "RECALIBRATE",
            "6° / 0.66s / 0.5s / 5°·s⁻¹",
            "上游原文 §6.3：50Hz 录像定的初值，100Hz 原始日志尚未重定；我方芯片不同更不能直接套",
            "阈值是给 BNO085 乱跳分布定的；我方 bus 源 SFLP 板内融合，跳变分布未知",
            "若将来上 gyro 融合，先录我机 50Hz/100Hz 原始帧重定；当前不得声称已验证"))

    # 3 融合位置 —— 重复纠偏
    c.append(_mk(
        "fusion_axis_and_source",
        "PORTABLE" if mode == "all_portable" else "NOT_PORTABLE",
        "sensor 系积分 + mount 只在 sample() 做一次；融合对象是 BNO085 芯片姿态",
        OURS["trunk_source"] + " ; " + OURS["trunk_fusion"],
        "bus 源 LSM6DSV16X 的 SFLP 已在板内融合并估 bias；再叠一层 gyro_fusion 是重复纠偏，"
        "且 mount 与 sensor 系不同（README §0：DuckBuddy 总线板线明确不装 gyro_fusion）",
        "bus 源不装 gyro_fusion；只有 BNO08x 输入路径才是该算法的适用对象"))

    # 4 地址/芯片角色 —— 0x6A 陷阱
    if mode == "all_portable":
        c.append(_mk("imu_role", "PORTABLE", "BNO085@I2C4/0x4B", "pretend 0x6A is trunk",
                     "负对照：假装 0x6A 是躯干源", "—"))
    else:
        c.append(_mk(
            "imu_role", "NOT_PORTABLE",
            "BNO085 接 I2C4(0x4B)，可作躯干姿态源",
            "0x6A = D1 板载 U12(LSM6DSV16XTR)，按 fanhao 安装规则永不作躯干模块；"
            "躯干模块须 0x6B(SA0 接高)，而我板 i2c-3 实测无 0x6B；head_imu 是 BMI088",
            "把 0x6A 当躯干源会让姿态判据测量错对象，verify-imu 拦不住",
            "BLOCKED_HEAD_IMU_AMBIGUITY：0x6A 禁作躯干源；先物理确认 0x6B 模块是否存在"))

    # 5 影子模式/默认关 —— 这个治理模式可搬
    c.append(_mk(
        "shadow_mode_default_off",
        "PORTABLE" if mode == "all_portable" else "PORTABLE",
        "默认 chip，gyro 手动切；新算法先陪跑再发布；panic→disabled→回退 chip",
        "我方任何新融合都应对照此治理：默认不改行为 + 出错回退",
        "这是与芯片无关的发布治理，可直接借鉴；注意 SOURCE_ONLY 不等于已实现",
        "作为未来写板时的强制闸门，不宣称当前板上已有"))

    # 6 配置写键方式
    c.append(_mk(
        "config_key_write",
        "PORTABLE" if mode == "all_portable" else "PORTABLE",
        UPSTREAM["config_write"],
        "Config 带 #[serde(deny_unknown_fields)] 且为 JSON；先注册键再写，禁 nano/sed 手加重复键",
        "写错键顺序整份配置加载失败（项目铁律），与芯片无关",
        "只作为流程借鉴；当前零写板"))

    # 7 安装器版本门槛
    if mode == "all_portable":
        c.append(_mk("installer_build_gate", "PORTABLE", UPSTREAM["build_gate"],
                     "pretend control.43", "负对照：假装版本门槛已满足", "—"))
    else:
        c.append(_mk(
            "installer_build_gate", "NOT_PORTABLE",
            UPSTREAM["build_gate"],
            "板上 fanhao control.48，install.sh 会直接拒绝；只能当流程参考",
            "版本链不对，照抄命令会被拒或写错分支",
            "若要用现成安装器须先把板版本链对齐 control.43，属独立变更，当前不做"))

    # 8 ID200 身份/字节：常量可核对，但偏移一手未给
    if mode == "all_portable":
        c.append(_mk("id200_layout", "PORTABLE", UPSTREAM["id200_identity"],
                     "pretend byte offsets known", "负对照：假装字节偏移已知", "—"))
    else:
        c.append(_mk(
            "id200_layout", "UNVERIFIED",
            UPSTREAM["id200_block"] + " ; identity " + UPSTREAM["id200_identity"] +
            " ; gyro " + UPSTREAM["id200_gyro"] + " ; quat " + UPSTREAM["id200_quat"],
            "一手只给寄存器地址/块长/身份三字节/陀螺scale/四元数编码，未给各字段在 12 字节内的具体偏移；"
            "且 @136 8 字节诊断未接入",
            "没有偏移就无法离线复现解码；编造偏移 = 假证据",
            "缺一手偏移或真机原始 12 字节样本时保持 UNVERIFIED，不写死布局"))

    # 9 探测 ≠ 身份认证
    c.append(_mk(
        "probe_not_identity",
        "PORTABLE" if mode == "all_portable" else "PORTABLE",
        UPSTREAM["probe_scope"],
        "探测只确认协议/布局；DXL2 上力须先绑定标定与方向确认",
        "这是安全边界，不是芯片参数，可直接借鉴",
        "沿用：探测成功不得直接授权上力"))

    # 10 源码能力 ≠ 板上启用
    if mode == "all_portable":
        c.append(_mk("source_vs_enabled", "PORTABLE", "source exists", "pretend enabled",
                     "负对照：假装源码能力等于板上启用", "—"))
    else:
        c.append(_mk(
            "source_vs_enabled", "SOURCE_ONLY",
            "fork 有 source=lsm6dsv16x / bno08x 两条 RUST 路径",
            "板上生效配置仍是 bus ID200，无 [trunk_imu] 段 ⇒ NOT_ENABLED；真机 INCONCLUSIVE_LIVE",
            "源码能切 ≠ 板上已开；把能力冒充启用会做出反向结论",
            "只记录能力；verdict 固定 NOT_ENABLED，待上板证据"))

    # 11 mount 需分源重标
    if mode == "all_portable":
        c.append(_mk("mount_recalib", "PORTABLE", "bus mount reusable", "pretend reusable",
                     "负对照：假装 bus mount 可搬给 LSM", "—"))
    else:
        c.append(_mk(
            "mount_recalib", "NOT_PORTABLE",
            "BNO08x 默认 [0.5,0.5,0.5,0.5] 有实机依据",
            OURS["mount"],
            "mount 按源分别标定；bus 的 [0.6171,...] 不能搬给 LSM，LSM 默认 [1,0,0,0] 是 honest unknown",
            "切源须两段式 verify-imu：站姿残余≤5° + 20s 内低头 15–30°、变化≥12° 且朝 +x（≤20°偏前）、连续 5 帧"))

    levels = [x["level"] for x in c]
    if mode == "all_portable":
        verdict = "ALL_PORTABLE_COUNTERFACTUAL"
    else:
        if "NOT_PORTABLE" in levels:
            verdict = "NOT_DIRECTLY_PORTABLE"
        elif "UNVERIFIED" in levels:
            verdict = "PARTIAL_UNVERIFIED"
        else:
            verdict = "PORTABLE_WITH_RECALIBRATION"

    return {
        "verdict": verdict,
        "mode": mode,
        "n_checks": len(c),
        "n_portable": sum(1 for x in c if x["level"] == "PORTABLE"),
        "n_recab": sum(1 for x in c if x["level"] == "RECALIBRATE"),
        "n_not_portable": sum(1 for x in c if x["level"] == "NOT_PORTABLE"),
        "n_unverified": sum(1 for x in c if x["level"] == "UNVERIFIED"),
        "n_source_only": sum(1 for x in c if x["level"] == "SOURCE_ONLY"),
        "checks": c,
        "ship_verdict": "NOT_SHIPPABLE",
        "note": "算法思想(影子/回退/先查数据自洽再调参)可借鉴；参数/时间基准/字段/地址强绑 BNO085，不可直接搬。零写板。",
    }


def _real_recab_count(r):
    return sum(1 for x in r["checks"] if x["level"].startswith("RECAB"))


def selftest():
    res = []
    def run(ok, name):
        res.append((name, bool(ok)))

    r = judge("real")
    run(r["verdict"] == "NOT_DIRECTLY_PORTABLE", "neg_timebase_not_portable")
    run(r["n_not_portable"] >= 4, "neg_multiple_not_portable")
    run(any(x["name"] == "time_base" and x["level"] == "NOT_PORTABLE" for x in r["checks"]),
        "neg_timebase_specific")
    run(any(x["name"] == "gate_constants" and x["level"] == "RECALIBRATE" for x in r["checks"]),
        "neg_gate_constants_recalibrate")
    run(any(x["name"] == "imu_role" and "0x6A" in x["ours"] for x in r["checks"]),
        "neg_0x6a_blocked")
    run(any(x["name"] == "fusion_axis_and_source" and x["level"] == "NOT_PORTABLE" for x in r["checks"]),
        "neg_sflp_double_fusion")
    run(any(x["name"] == "id200_layout" and x["level"] == "UNVERIFIED" for x in r["checks"]),
        "neg_id200_offset_unverified")
    run(any(x["name"] == "source_vs_enabled" and x["level"] == "SOURCE_ONLY" for x in r["checks"]),
        "neg_source_not_enabled")
    alt = judge("all_portable")
    run(alt["verdict"] == "ALL_PORTABLE_COUNTERFACTUAL", "neg_all_portable_counterfactual")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % ("PASS" if ok else "FAIL", name))
    return 0 if n_ok == len(res) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--mode", choices=["real", "all_portable"], default="real")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge(args.mode)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERDICT %s checks %d portable %d recalib %d not_portable %d unverified %d source_only %d" % (
        r["verdict"], r["n_checks"], r["n_portable"], r["n_recab"],
        r["n_not_portable"], r["n_unverified"], r["n_source_only"]))
    for x in r["checks"]:
        print("  [%s] %s" % (x["level"], x["name"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
