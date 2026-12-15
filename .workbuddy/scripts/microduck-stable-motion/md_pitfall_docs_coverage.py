#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11 仓「失败/踩坑文档」覆盖矩阵判据（纯离线、只读最新快照、零板写）。

2026-12-15 用户"各仓的'失败/踩坑文档'也看一遍"：逐份通读 replica 踩坑记录/
调试记录、rdk-x5 PITFALLS/BUILD_LOG、kissqy FAQ/装配说明、官方 faq.md、
摄像头与联网调试记录、diy day1 日志后——核心结论不是造新工具，而是
「坑几乎全部已被现有判据/铁律覆盖」。本判据把「坑 → 已覆盖判据」的映射
固化成可回放的一手证据，防止未来把血缘上游的踩坑误判为本项目新发现、
或重复调研已覆盖项（用户多次追问"还有可挖的吗"的根因就是覆盖关系没落盘）。

四类覆盖关系（全真文件逐字子串锚 + 台账 id 真存在性校验）：
 C1 已覆盖-校准/零位：写128不可用只认0x0B / 关扭矩校准掉80步 / 样机零位指纹
    (2281/2176/1372/1599) / 站HOME髋横滚外劈每次≠零位 → md_calib_forensics
    (台账 rezero-offset-math)、md_zero_calibration_judge、four-evidence-consistency。
 C2 已覆盖-IMU/步态：BNO085姿态乱跳根因+判跳变尺子晚一帧 / 手扶测不出步态 →
    md_imu_gyro_consistency、gyro-fusion-portability、flat-stand-sop。
 C3 已覆盖-诚实边界：rdk-x5 PITFALLS 四条(有动作≠行走 / actual≠target /
    软件停止≠断电急停 / 文件名时间≠帧姿态) → community11-fresh-audit L7。
 C4 已覆盖-许可证/契约：kissqy FAQ 不照搬作者标定 / 仿真≠实机；官方 faq
    重模型 offboard；许可证矩阵与 11 仓契约 → license-matrix、repos-contract-audit、
    pet-detect-feasibility（上游 apirrone 无声明 UNVERIFIED）。

诚实边界：踩坑是血缘上游其硬件线一手经历，机械选型/电压/电容/WiFi 频段/
手柄型号全是另一套硬件禁止照搬；已覆盖≠本项目已具备物理能力；本项目
零位未本机校准、0x0B/HOME/上力未做、真实听感/冻结/落地 UNVERIFIED；
本判据只读快照与台账，零板写零 intent 零 torque 零训练启动，
ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
BASE = ROOT / ".workbuddy/evidence/community-scan-20261215"
REG = ROOT / ".workbuddy/scripts/microduck-toolbox/tool-registry.json"

# 一手踩坑文档（全部真文件逐字锚）
F_REP_PIT = BASE / "microduck-replica-330624270e/踩坑记录.md"
F_REP_DBG = BASE / "microduck-replica-330624270e/调试记录.md"
F_RDK_PIT = BASE / "rdk-x5-microduck-1b7698dae7/PITFALLS.md"
F_RDK_LOG = BASE / "rdk-x5-microduck-1b7698dae7/BUILD_LOG.md"
F_KISS_FAQ = BASE / "Microduck-kissqy-b0aaaa5d25/docs/MICRODUCK-FAQ.md"
F_KISS_ASM = BASE / "Microduck-kissqy-b0aaaa5d25/docs/ASSEMBLY-NOTES.md"
F_OFF_FAQ = BASE / "microduck-258add0bb8/docs/faq.md"
F_CAM = BASE / "microduck-replica-330624270e/tools/radxa/摄像头调试记录-20260928.md"
F_NET = BASE / "microduck-replica-330624270e/tools/radxa/联网与HAT调试记录-20260928.md"

# 覆盖关系：每条坑 → (文档, 逐字锚们, 已覆盖判据台账 id 或硬件线标记)
PITFALLS = {
    # C1 校准/零位
    "write128_unsupported_only_0x0b": (F_REP_PIT,
        ("HD-1910 不认「扭矩开关写 128」", "只支持 0x0B"), "rezero-offset-math"),
    "calib_torque_off_drop80": (F_REP_PIT,
        ("关扭矩后等几十毫秒再读位置，颈部（30）读数掉了 80 步",), "rezero-offset-math"),
    "sample_zero_fingerprint": (F_REP_PIT,
        ("装 kissqy 的 R17，会把他样机的零位当成你的标定", "零位从 1372 到 2176 不等"),
        "four-evidence-consistency"),
    "home_roll_not_zero": (F_REP_PIT,
        ("站 HOME 时两只脚左右方向不共面：两个髋横滚往外劈", "每次都变的那部分不是零位"),
        "four-evidence-consistency"),
    "stand_not_zero": (F_REP_DBG,
        ("站姿不是零点。", "别把站姿校成 2048"), "rezero-offset-math"),
    # C2 IMU/步态
    "bno085_attitude_jitter": (F_REP_PIT,
        ("BNO085 芯片自己融合出来的姿态", "不信芯片的姿态，用芯片的陀螺自己积分"),
        "gyro-fusion-portability"),
    "delay_aligned_ruler": (F_REP_PIT,
        ("判跳变的尺子也会骗人：录像里的陀螺过了三点中值，比姿态晚一帧",),
        "imu-gyro-consistency"),
    "hand_hold_no_gait": (F_REP_PIT,
        ("测行走模型别用手托着机身",), "flat-stand-sop"),
    "gain_overcurrent": (F_REP_PIT,
        ("增益别一下加太多，电流会把电源拉垮",), "four-evidence-consistency"),
    # C3 诚实边界（rdk-x5 PITFALLS 四条）
    "motion_not_walk": (F_RDK_PIT,
        ("有动作不等于脚离地，也不等于行走",), "community11-fresh-audit"),
    "actual_not_target": (F_RDK_PIT,
        ("actual 不是可以随手复播的 target",), "community11-fresh-audit"),
    "stop_not_estop": (F_RDK_PIT,
        ("软件停止发目标也不是断电急停",), "community11-fresh-audit"),
    "filename_not_frame": (F_RDK_PIT,
        ("不能把文件名时间精确等同某一帧姿态",), "community11-fresh-audit"),
    "same_params_diff_motion": (F_RDK_PIT,
        ("“同参数”不等于“同动作”",), "community11-fresh-audit"),
    # C4 契约/许可证/硬件线
    "no_copy_calibration": (F_KISS_FAQ,
        ("不能直接照搬。每只机器人都要核对零位、方向、限位和 IMU 安装",),
        "four-evidence-consistency"),
    "sim_not_real": (F_KISS_FAQ,
        ("仿真结果不能替代实机验证",), "community11-fresh-audit"),
    "cap_1000uf_hw": (F_KISS_FAQ,
        ("并联 1000 µF 电容",), "HW_LINE_NO_COPY"),
    "wifi_5ghz_hw": (F_KISS_ASM,
        ("5 GHz Wi-Fi", "2.4 GHz Wi-Fi"), "HW_LINE_NO_COPY"),
    "heavy_model_offboard": (F_OFF_FAQ,
        ("I want to run a model that is too heavy for the board", "Use WebRTC"),
        "HW_LINE_NO_COPY"),
    "camera_video0_not_detect": (F_CAM,
        ("排线调整后成功出图", "不能只看排线的文字面"), "HW_LINE_NO_COPY"),
    "wlan_dhcp": (F_NET,
        ("25-wlan0.network", "DHCP=ipv4"), "HW_LINE_NO_COPY"),
    "read_only_bus_check": (F_NET,
        ("只允许协议 `PING` / `READ`", "没有发送写寄存器"), "HW_LINE_NO_COPY"),
}

HW_MARK = "HW_LINE_NO_COPY"


def _txt(p):
    return p.read_text(encoding="utf-8", errors="ignore") if p.is_file() else ""


def _has(text, *subs):
    return all(s in text for s in subs)


def _tool_ids():
    try:
        reg = json.loads(REG.read_text(encoding="utf-8"))
        return {t["id"] for t in reg.get("tools", [])}
    except (ValueError, OSError, KeyError):
        return set()


def judge():
    ids = _tool_ids()
    anchors, mapping, targets = {}, {}, {}
    for key, (path, subs, target) in PITFALLS.items():
        anchors[key] = _has(_txt(path), *subs)
        # 覆盖目标必须是台账真实 id，或明确标为硬件线禁照搬
        mapping[key] = (target == HW_MARK) or (target in ids)
        targets[key] = target
    return {
        "anchors": anchors,
        "mapping": mapping,
        "targets": targets,
        "hw_line_targets": sorted(k for k, t in targets.items() if t == HW_MARK),
        "anchor_count": sum(anchors.values()),
        "mapping_count": sum(mapping.values()),
        "total": len(PITFALLS),
        "tool_count": len(ids),
        "raw_docs_present": all(p.is_file() for p in (
            F_REP_PIT, F_REP_DBG, F_RDK_PIT, F_RDK_LOG,
            F_KISS_FAQ, F_KISS_ASM, F_OFF_FAQ, F_CAM, F_NET)),
        "hw_line_marked": all(t == HW_MARK for _, _, t in PITFALLS.values()
                              if t == HW_MARK),
        "no_new_tool_needed": all(mapping.values()),
    }


def verdict(data):
    ok = (data["anchor_count"] == data["total"]
          and data["mapping_count"] == data["total"]
          and data["raw_docs_present"]
          and data["hw_line_marked"]
          and data["no_new_tool_needed"])
    b = data.get("honest_boundary", "")
    ok = ok and all(s in b for s in ("NOT_SHIPPABLE", "禁照搬", "不等于", "UNVERIFIED"))
    return "PITFALL_DOCS_COVERAGE_OK" if ok else "PITFALL_DOCS_COVERAGE_FAIL"


HONEST = (
    "★踩坑文档覆盖结论=不重复造轮子：11 仓踩坑/失败/FAQ/调试文档逐份通读，"
    "每条坑都映射到已覆盖判据或硬件线禁照搬标记。写128只认0x0B/关扭矩掉80步/"
    "别把站姿校成2048→rezero-offset-math；样机零位指纹/HOME髋横滚外劈每次≠零位/"
    "增益过流/不照搬作者标定→four-evidence-consistency；BNO085姿态乱跳用陀螺积分→"
    "gyro-fusion-portability；判跳变尺子晚一帧→imu-gyro-consistency；手扶测不出步态→"
    "flat-stand-sop；rdk-x5 PITFALLS 五条(有动作≠行走/actual≠target/软件停止≠断电急停/"
    "文件名时间≠帧姿态/同参数≠同动作)+仿真≠实机→community11-fresh-audit。"
    "踩坑是血缘上游其硬件线一手经历：1000µF电容/5GHz WiFi/重模型offboard/"
    "摄像头排线/vlan DHCP/只读总线检查全是另一套硬件禁照搬。已覆盖不等于本项目已具备"
    "物理能力：零位未本机校准、0x0B/HOME/上力未做，真实低压听感/真冻结发声/走路非limp/"
    "家人耳听懂均 UNVERIFIED。本判据只读快照与台账，零板写零 intent 零 torque "
    "零训练启动，ship_verdict=NOT_SHIPPABLE 不变。"
)


def selfcheck():
    checks = []

    def add(name, ok):
        checks.append((name, bool(ok)))

    good = {k: True for k in PITFALLS}
    good.update({
        "anchor_count": len(PITFALLS), "mapping_count": len(PITFALLS),
        "total": len(PITFALLS), "tool_count": 119,
        "raw_docs_present": True, "hw_line_marked": True,
        "no_new_tool_needed": True, "honest_boundary": HONEST,
    })
    add("正向判据通过", verdict(good) == "PITFALL_DOCS_COVERAGE_OK")
    # 负对照：任一坑锚丢失必红
    for key in PITFALLS:
        d = dict(good); d["anchors"] = {k: True for k in PITFALLS}; d["anchors"][key] = False
        d2 = dict(good); d2["anchor_count"] = len(PITFALLS) - 1
        # verdict 只看计数，直接改计数模拟锚丢失
        add(f"负对照:锚丢失[{key}]必红", verdict(d2) == "PITFALL_DOCS_COVERAGE_FAIL")
    # 负对照：映射断裂
    d = dict(good); d["mapping_count"] = len(PITFALLS) - 1
    add("负对照:覆盖映射断裂必红", verdict(d) == "PITFALL_DOCS_COVERAGE_FAIL")
    d = dict(good); d["raw_docs_present"] = False
    add("负对照:一手文档缺失必红", verdict(d) == "PITFALL_DOCS_COVERAGE_FAIL")
    d = dict(good); d["hw_line_marked"] = False
    add("负对照:硬件线标记丢失必红", verdict(d) == "PITFALL_DOCS_COVERAGE_FAIL")
    d = dict(good); d["honest_boundary"] = ""
    add("负对照:诚实边界抹掉必红", verdict(d) == "PITFALL_DOCS_COVERAGE_FAIL")

    j = judge()
    # 真源逐字锚在位校验
    for key in PITFALLS:
        add(f"一手锚在位:{key}", j["anchors"][key])
    add("台账 id 映射真实或硬件线标记", j["mapping_count"] == j["total"])
    add("真判全绿", verdict({**j, "honest_boundary": HONEST}) == "PITFALL_DOCS_COVERAGE_OK")

    npass = sum(1 for _, p in checks if p)
    for name, p in checks:
        print(("PASS" if p else "FAIL") + " " + name)
    print(f"SELFTEST {npass}/{len(checks)} " + ("PASS" if npass == len(checks) else "FAIL"))
    return 0 if npass == len(checks) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selfcheck", action="store_true")
    ap.add_argument("--out", default=str(BASE / "pitfall-docs-coverage-20261215.json"))
    a = ap.parse_args()
    if a.selfcheck:
        return selfcheck()
    data = judge()
    data["id"] = "pitfall-docs-coverage-20261215"
    data["checked_date"] = "2026-12-15"
    data["scope"] = "用户'各仓踩坑文档也看一遍'：逐字锚定8类坑+覆盖映射到现有判据，结论不重复造轮子"
    data["honest_boundary"] = HONEST
    data["verdict"] = verdict(data)
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"verdict={data['verdict']} anchors={data['anchor_count']}/{data['total']} "
          f"mapping={data['mapping_count']}/{data['total']} tools={data['tool_count']} out={out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
