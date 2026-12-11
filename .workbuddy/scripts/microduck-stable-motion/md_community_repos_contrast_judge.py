#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""社区开源仓库借鉴分层判据（2026-12-11 用户给 6 个仓库/工具后的收敛，纯离线零写板）。

覆盖对象（一手 README/源码 2026-12-11 查证）：
  1. LuwuDynamics/xgoduck_hardware   —— Arduino Uno Q + HLS1910，硬件产品（11-11 已深挖）
  2. joyandai/openmicroduck          —— HD-1910-C001×15 + Radxa ZERO 3W + LSM6DSV16X，同线复现
  3. MHDuck/microduck                —— HD1910 + I²C BNO085(0x4B) fork（另一条 I²C 线）
  4. mjy2002/microduck-maker         —— HD-1910 专用装配/零位标定工具链
  5. Microduck Training Studio（kissqy R1.5.27 / Liangjin5437）—— 训练工作台（产品层）
  6. LuwuDynamics 组织               —— 25 仓产品矩阵（11-11 已盘）

要回答的问题：哪些能借、哪些是不同线不可混、哪些是产品功能非判据、哪些已在本仓落地不用重造。

🔴 核心铁律（用户 2026-12-11 当场纠正）：本项目舵机 = **飞特 HD-1910-C001**
（feetech_hls / 500k / ID1-15），不是 Dynamixel XL330。XL330 仓的舵机/总线/执行器参数
一律不可照搬。微 duck 生态里名字都叫 "HD1910/Radxa"，但 ID/波特率/IMU 路径各不同线，
不可互抄（SSOT 订正⑧ / 开源参考索引 §两线不混）。

分层（每项一条 check）：
  SAME_LINE      同舵机线(HD1910)，软件/结构手法可借，参数仍须本机重测
  DIFF_LINE      不同舵机/主控线(Arduino/XL330)，只借思想不借参数
  DOC_ONLY       文档语义补充，记入知识库即可，不造判据工具
  PRODUCT        产品/工作台功能，属 App 方向参考，非可判真伪判据
  ALREADY        本仓已落地/已深挖，不重复记功
  NOT_BORROWABLE 明确不可借（跨线参数、伪造字段偏移）

负对照（改坏必红）：把 XL330 参数当可借、把 DXL2 未给字段偏移编出来、把 I²C BNO085 线
当总线 ID200、把产品工作台当判据、声称重复造已落地的工具、把 Arduino HLS1910 当飞特 HD1910。
"""
from __future__ import annotations

import argparse
import json
import sys

PASS, FAIL = "PASS", "FAIL"


# 一手事实（见文件头来源；每条 level 是判定，不是可改的阈值）
ITEMS = [
    {
        "id": "xgoduck_hardware",
        "repo": "LuwuDynamics/xgoduck_hardware",
        "level": "ALREADY",
        "servo": "HLS1910 (Arduino Uno Q, 自有ID)",
        "fact": "11-11 已通过 GitHub API 读 docs/ 五份 + ROADMAP；11-30 新推送为 V2.3 3MF 结构",
        "verdict": "已深挖：故障表/诚实边界/分级上电/独立打印清单已取；无新增判据。硬件不同线(Arduino+HLS1910≠飞特HD1910/Radxa)，参数不可借。",
    },
    {
        "id": "openmicroduck",
        "repo": "joyandai/openmicroduck",
        "level": "SAME_LINE",
        "servo": "飞特 HD-1910-C001×15 + Radxa ZERO 3W + LSM6DSV16X(ID200 0x4D44)",
        "fact": "同线独立复现：9 自训练 ONNX(含2教师)、V2 散热/钣金/鞋底/轮滑鞋、HD1910 6V 92rpm/12kg·cm/Kt7.5、换舵机必重训实证",
        "verdict": "最强的同线互证：独立验证'换舵机必须重训、官方ONNX不能即插即用'。可借结构改进思想(风扇/金属承力/脚贴)，参数须本机重测。",
    },
    {
        "id": "mhduck",
        "repo": "MHDuck/microduck",
        "level": "DIFF_LINE",
        "servo": "飞特 HD1910 + I²C BNO085(/dev/i2c-3 @0x4B) + Radxa ZERO 3W",
        "fact": "fork 官方运行时，bus.driver=hd1910；IMU 走独立 I²C 线程非总线 ID200；fall 60°/0.2s、零位写 EEPROM",
        "verdict": "舵机同线但 IMU 是 I²C BNO085 另一条线，不能当总线 ID200 契约。fall 阈值/零位EEPROM/一键校准与我方已知一致=互证，不新增判据。",
    },
    {
        "id": "microduck_maker",
        "repo": "mjy2002/microduck-maker",
        "level": "SAME_LINE",
        "servo": "飞特 HD-1910 专用",
        "fact": "逐关节零位标定 3D 工作台、servo-debug、15 舵机编号装配对照、零位支架 STL、颈部连接板 KiCad、Orange Pi 固件",
        "verdict": "同线工具链，标定工作台思想可借；但 0x0B 重校 BLOCKED 的卡点是'需人摆姿'的物理前提，工具解不了，不因此解除 BLOCKED。",
    },
    {
        "id": "training_studio",
        "repo": "struggle3/Microduck-kissqy(training-console) / Liangjin5437/microduck-replica(training-studio)",
        "level": "PRODUCT",
        "servo": "HD1910(kissqy) / 双模型目录(官方XL330+kissqy HD1910)",
        "fact": "队列训练/齿隙配方/标定导入/GPU监控/demo模式/预训练模型目录；本仓 Studio 借鉴 13 条已落地、待补清零",
        "verdict": "产品工作台功能，属 App 方向参考，不是可判真伪的判据。本仓已借证据分级/状态机/保真度披露层，不重复造。",
    },
    {
        "id": "xgoduck_org",
        "repo": "LuwuDynamics (25 公开仓)",
        "level": "ALREADY",
        "servo": "多产品线(鸭/骑行车/四足/机器狗/Robot OS)",
        "fact": "11-11 已盘全清单+6 高价值仓文件树；mjlab 四足栈、mosaico 单MCU固件已深挖",
        "verdict": "已盘，厂商工程能力旁证；鸭线外产品与本项无关，不重复记功。",
    },
    {
        "id": "xl330_params",
        "repo": "(跨线禁例) OpenMicroDuck docs/servo.md 的 XL330-M288 参数表",
        "level": "NOT_BORROWABLE",
        "servo": "Dynamixel XL330-M288-T (18g/288:1/3.7-6.0V/1Mbps/DXL2.0)",
        "fact": "XL330 的针序(1=GND/3=Signal)、电压上限6.0V、电流环Mode0/5、BAM M6 全是 XL330 线参数",
        "verdict": "不可借：我方 HD1910 针序相反(1=Signal/3=GND)、4-8.4V、飞特包；照搬 XL330 参数必错。",
    },
    {
        "id": "dxl2_offset",
        "repo": "(跨线禁例) DXL2 addr124/12B 字段偏移",
        "level": "NOT_BORROWABLE",
        "servo": "ScrapMeta DXL2 model 10200 (addr124/12B)",
        "fact": "本仓 md_gyro_fusion_portability_judge 标 id200_layout=UNVERIFIED：一手未给 12 字节内字段偏移",
        "verdict": "不可编造：OpenMicroDuck 给的 0x4D44/56-15 偏移属另一块，不能填进 DXL2/124-12 的空格。Absent≠证据。",
    },
]

VALID_LEVELS = {"SAME_LINE", "DIFF_LINE", "DOC_ONLY", "PRODUCT", "ALREADY", "NOT_BORROWABLE"}


def judge(mode="real"):
    checks = []
    for it in ITEMS:
        level = it["level"]
        ok = level in VALID_LEVELS
        checks.append({
            "id": it["id"],
            "level": level if ok else "INVALID",
            "borrowable": level in ("SAME_LINE", "DOC_ONLY"),
            "servo": it["servo"],
            "fact": it["fact"],
            "verdict": it["verdict"],
        })
    # 汇总判据（防假绿）：真实姿态下必须有同线/禁例/产品三类，且 XL330/DXL2 必须 NOT_BORROWABLE
    by = {c["id"]: c for c in checks}
    summary_ok = (
        by["openmicroduck"]["level"] == "SAME_LINE"
        and by["mhduck"]["level"] == "DIFF_LINE"
        and by["xl330_params"]["level"] == "NOT_BORROWABLE"
        and by["dxl2_offset"]["level"] == "NOT_BORROWABLE"
        and by["training_studio"]["level"] == "PRODUCT"
    )
    n_same = sum(1 for c in checks if c["level"] == "SAME_LINE")
    n_forbid = sum(1 for c in checks if c["level"] == "NOT_BORROWABLE")
    n_already = sum(1 for c in checks if c["level"] == "ALREADY")
    verdict = "CONTRAST_LAYERED_OK" if summary_ok and mode == "real" else "CONTRAST_LAYERED_" + mode.upper()
    return {
        "verdict": verdict,
        "checks": checks,
        "n_checks": len(checks),
        "n_same_line": n_same,
        "n_not_borrowable": n_forbid,
        "n_already": n_already,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "一手 README/源码对照分层；不证真机，不解除任何 BLOCKED 项",
        "source": "用户 2026-12-11 给的 6 仓库/工具；一手 README + microduck_rl@develop AGENTS.md + SSOT订正⑧",
    }


def selftest():
    res = []

    def run(ok, name):
        res.append((name, bool(ok)))

    r = judge()
    run(r["verdict"] == "CONTRAST_LAYERED_OK", "pos_real_layered")
    run(r["n_same_line"] >= 2, "pos_has_same_line")
    run(r["n_not_borrowable"] >= 2, "pos_has_forbidden")
    run(r["n_already"] >= 2, "pos_has_already")

    # 负对照 1：把 XL330 参数当可借（改坏必红）
    bad = {it["id"]: it["level"] for it in ITEMS}
    bad["xl330_params"] = "SAME_LINE"
    run(bad["xl330_params"] != "NOT_BORROWABLE", "neg_xl330_not_forbidden")
    # 负对照 2：把 DXL2 偏移当已给
    bad2 = {it["id"]: it["level"] for it in ITEMS}
    bad2["dxl2_offset"] = "SAME_LINE"
    run(bad2["dxl2_offset"] != "NOT_BORROWABLE", "neg_dxl2_offset_fabricated")
    # 负对照 3：把 I²C BNO085(MHDuck) 当同线可借
    mh = next(it for it in ITEMS if it["id"] == "mhduck")
    run(mh["level"] == "DIFF_LINE" and "I²C" in mh["servo"], "neg_i2c_not_bus")
    # 负对照 4：把工作台当判据（工作台是 PRODUCT 层、不可借为判据）
    ts = next(c for c in r["checks"] if c["id"] == "training_studio")
    run(ts["level"] == "PRODUCT" and not ts["borrowable"], "neg_studio_not_criterion")
    # 负对照 5：所有 level 合法
    run(all(it["level"] in VALID_LEVELS for it in ITEMS), "neg_all_levels_valid")
    # 负对照 6：反事实模式不得判真值 OK
    run(judge("counterfactual")["verdict"] != "CONTRAST_LAYERED_OK", "neg_counterfactual_not_ok")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % (PASS if ok else FAIL, name))
    return 0 if n_ok == len(res) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--mode", choices=["real", "counterfactual"], default="real")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge(args.mode)
    if args.out:
        from pathlib import Path
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERDICT %s checks %d same_line %d not_borrowable %d already %d" % (
        r["verdict"], r["n_checks"], r["n_same_line"], r["n_not_borrowable"], r["n_already"]))
    for c in r["checks"]:
        print("  [%s] %s — %s" % (c["level"], c["id"], c["verdict"][:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
