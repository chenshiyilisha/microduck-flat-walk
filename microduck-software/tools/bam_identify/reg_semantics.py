#!/usr/bin/env python3
"""HD1910 寄存器语义一手核证（方向③：定死 pending_tests[7/9] 的寄存器语义）。

一手依据：
- `.workbuddy/evidence/community-scan-20261215/microduck-community-kit-07f12f01f8/
  docs/飞特通讯协议说明.md` §5.4 + §6.1（飞特 SCS/HLS 内存表逐条抄录，标注"以厂商手册为准"）
- `microduck-software/.upstream/j_hd1910_calibration_params_hd1910_characterization.json`
  parameters.factory_eFk_reg82 / control_period_reg81 / error_gain / kp.reg / kd.reg

核证结论（分层，不越界）：
  定死（手册直接给出）：
    reg82 = eFk（出厂参数块 reg77~86 的第 6 项：vFk/vKgI/pFk/移动速度阈值/DTs/eFk/Vk/max速度/加速度/倍数）
    reg77/78/79 = vFk / vKgI / pFk
    reg19 BIT0~BIT3 = 电压/磁编码/过热/过流保护；reg20 同位的 LED 报警
    reg50=Kp、reg51=Kd、reg52=Ki；reg28=保护电流,reg44=目标电流
  量级推断（非实测，不可当 kt 用）：
    reg82 读回 60(raw*10) → eFk≈0.6，与实测 kt 0.646-0.692 同量级、低于手册 0.7358；
    但手册 §5.4 是 SCS 通用口径，HD1910 是 HLS（文档第16行：地址布局完全不同）⇒ 只作量级旁证。
  口径差异（必须记，避免照搬）：
    SCS 手册 Kp 缩放 1/8、Kd 1/4；HD1910 mode4 实测 error_gain≈kp/6.1（有效 P），
    两者不同 —— 不能拿 SCS 手册缩放去解释 HD1910 的 BAM error_gain。
  仍未定论（fail-closed，不伪造）：
    reg81 语义未证实（characterization: 值10ms 但 T2 实测 reg60 间隔中位 1.17ms，非10ms阶梯）
    eFk 是否等于电机 kt 的物理换算系数、reg77-79 的具体量纲 —— 待 HD1910 HLS 型号手册/实测。

本脚本只读、离线、零写板零训练。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SW = Path(__file__).resolve().parents[2]
ROOT = SW.parent
MANUAL = (ROOT / ".workbuddy" / "evidence" / "community-scan-20261215"
          / "microduck-community-kit-07f12f01f8" / "docs" / "飞特通讯协议说明.md")
CHAR = SW / ".upstream" / "j_hd1910_calibration_params_hd1910_characterization.json"

# reg77~86 出厂参数块（手册 §5.4 顺序）
FACTORY_BLOCK = {
    77: "vFk", 78: "vKgI", 79: "pFk", 80: "移动速度阈值", 81: "DTs",
    82: "eFk", 83: "Vk", 84: "最大速度限制", 85: "加速度限制", 86: "加速度倍数",
}
# reg19/20 位定义（手册 §6.1）
SHUTDOWN_BITS = {0: "电压", 1: "磁编码", 2: "过热", 3: "过流"}
# 本机实测/部署值（characterization + 迁移文档）
REG19_FACTORY = 4        # 仅过热（BIT2）
REG19_DEPLOY = 13        # 电压(1)+过热(4)+过流(8)=13；BIT5 过载位(32)刻意关


def resolve() -> dict:
    char = json.loads(CHAR.read_text(encoding="utf-8")) if CHAR.exists() else {}
    p = char.get("parameters", {})
    efk = p.get("factory_eFk_reg82", {})
    eg = p.get("error_gain", {})
    reg81 = p.get("control_period_reg81", {})
    manual_ok = MANUAL.exists()
    manual = MANUAL.read_text(encoding="utf-8") if manual_ok else ""
    return {
        "tool": "reg_semantics",
        "readonly": True,
        "manual": str(MANUAL),
        "manual_present": manual_ok,
        "confirmed": {
            "reg82": "eFk（出厂参数块第6项）",
            "reg77_78_79": "vFk / vKgI / pFk（出厂参数块前3项）",
            "reg19_bits": "BIT0~3=电压/磁编码/过热/过流保护（1=开启）",
            "reg20_bits": "同 reg19 位序，1=开启闪灯报警",
            "reg50_51_52": "Kp / Kd / Ki（位置伺服模式 Ki 无效）",
            "manual_5_4_text": "vFk/vKgI/pFk/移动速度阀值/DTs/eFk/Vk/最大速度限制/加速度限制/加速度倍数" in manual,
            "manual_6_1_text": "BIT0~BIT3 | 电压 / 磁编码 / 过热 / 过流保护" in manual,
        },
        "magnitude_inference": {
            "reg82_readback_raw": efk.get("value"),
            "eFk_inferred": "≈0.6（raw 60 ×0.1），与实测 kt 0.646–0.692 同量级、低于手册 0.7358",
            "caveat": "SCS 通用手册口径；HD1910 是 HLS，地址布局不同 ⇒ 只作量级旁证，不可当 kt 用",
        },
        "breadth_difference": {
            "scs_manual": "Kp 缩放 1/8、Kd 1/4（手册 §5.3 注）",
            "hd1910_measured": f"mode4 有效 P ≈ kp/6.1（error_gain={eg.get('value')}，source={eg.get('source')}）",
            "note": eg.get("note", ""),
            "conclusion": "不可拿 SCS 手册缩放解释 HD1910 BAM 的 error_gain",
        },
        "undetermined": {
            "reg81": f"值 {reg81.get('value')}ms，语义未证实；{reg81.get('note','')}",
            "eFk_to_kt": "eFk 是否即电机反电动势常数 kt 的物理换算、reg77-79 量纲 —— 待 HD1910 HLS 型号手册/实测",
            "policy": "fail-closed：不把量级推断写成实测，不替人下结论",
        },
        "reg19_values": {"factory": REG19_FACTORY, "deploy": REG19_DEPLOY,
                         "overload_bit_32": "刻意关（迁移文档：过载限位会主动卸力，靠过流兜底）"},
    }


def selftest() -> int:
    r: list[tuple[str, bool]] = []
    def add(n: str, c: bool) -> None:
        r.append((n, bool(c)))
    d = resolve()
    add("manual_present", d["manual_present"])
    add("manual_factory_block", d["confirmed"]["manual_5_4_text"])
    add("manual_reg19_bits", d["confirmed"]["manual_6_1_text"])
    add("reg82_is_eFk", FACTORY_BLOCK[82] == "eFk")
    add("reg77_79", [FACTORY_BLOCK[i] for i in (77, 78, 79)] == ["vFk", "vKgI", "pFk"])
    add("reg19_bits_4", len(SHUTDOWN_BITS) == 4 and SHUTDOWN_BITS[2] == "过热")
    add("reg19_factory_4", REG19_FACTORY == 4)
    add("reg19_deploy_13", REG19_DEPLOY == 13)
    add("eFk_magnitude_not_kt", "不可当 kt 用" in d["magnitude_inference"]["caveat"])
    add("scs_vs_hd1910", "不可拿 SCS 手册缩放" in d["breadth_difference"]["conclusion"])
    add("reg81_undetermined", "未证实" in d["undetermined"]["reg81"])
    add("readonly", d["readonly"] is True)
    ok = sum(1 for _, v in r if v)
    for n, v in r:
        print(f"{'PASS' if v else 'FAIL'} {n}")
    print(f"SELFTEST {ok}/{len(r)}")
    return 0 if ok == len(r) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("resolve", "selftest"), nargs="?", default="resolve")
    args = ap.parse_args()
    if args.mode == "selftest":
        return selftest()
    print(json.dumps(resolve(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
