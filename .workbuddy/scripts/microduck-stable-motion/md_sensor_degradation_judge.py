#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""传感器失效分级降级状态机判据（纯离线、零板写、零刷机、零物理）。

2026-12-13 用户"继续 + 举一反三"。由 ToF 失效一手诊断引出的决策层缺口：
现有 md_visual_sensor_fusion_judge.py 的 arbitration_step 只有 timeout_stale→STOP
一刀切，无法表达"部分传感器失效时按剩余能力降级"。本工具补上分级降级。

一手依据（官方文档，查证 2026-12-13，不推演）：
- Nav2 Range Sensor Layer / Obstacle Layer 官方文档：
  * no_readings_timeout: "if the layer does not receive sensor data for this amount
    of time, the layer will warn the user and the layer will be marked as not
    current" ⇒ 失效通道被剔除(not current)，不是全局停、更不是假装有效。
  * combination_method=Max / observation_sources / expected_update_rate ⇒ 多源
    各自独立判定新鲜度，融合时取有效源。
  URL: https://docs.nav2.org/configuration/packages/costmap-plugins/range.html
       https://docs.nav2.org/jazzy/configuration_and_development/configuration_guide/core_servers/costmap_2d/costmap_plugins/obstacle/
- Nav2 CollisionMonitor CostmapSource API: source_timeout_ = "Maximum time
  interval in which data is considered valid"; getSourceData returns true only
  if valid, non-stale data ⇒ 陈旧数据判无效。
  URL: https://api.nav2.org/nav2-rolling/html/classnav2__collision__monitor_1_1CostmapSource.html
- PX4 failsafe 官方文档（main/zh/config/safety）：
  * 多故障取最高严重度动作("if multiple failsafes are triggered, the higher-level
    action is taken")；
  * 分级降级 Return→Land→Descend；Position Loss 按剩余能力降级
    (COM_POSCTL_NAVL: 有高度估计→Altitude，否则 Stabilized / Descend)。
  URL: https://docs.px4.io/main/en/config/safety
       https://docs.px4.io/v1.17/zh/config/safety

核心工程决策（据一手，非数值推演）：
- 通道可用性按"决策层能否真拿到数据"判定，不按"服务是否应答"：
  tof_usable = online AND frames>0 AND not stale；
  vision_usable = bbox_available AND local_ipc AND not stale。
  这直接复用 12-13 ToF 诊断教训：sensor_status.online=True 但 0 帧 ⇒ 不可用。
- 物理门是独立最高硬门：torque off / 零位未重校 / 无 HOME ⇒ HARD_LOCK，
  与感知好坏无关（软件判决与物理动作分离，用户铁律）。
- 降级不是一刀切：单通道失效按剩余能力降级（Nav2 剔除失效源），全失效才 SAFE_STOP。

诚实边界：纯离线状态机 + 官方文档锚核对；不连板/不执行 intent/不驱动舵机/
不写配置/不刷机。allowed 是"能力允许集"非"执行许可"——双腿动作仍需现场
物理拍板（零位重校+torque+HOME）。ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/sensor-degradation-20261213.json"

SOURCES = {
    "nav2_range_layer": {
        "url": "https://docs.nav2.org/configuration/packages/costmap-plugins/range.html",
        "date": "2026-12-13",
        "quote": "no_readings_timeout: if the layer does not receive sensor data for this amount of time, the layer will warn the user and the layer will be marked as not current",
        "kind": "官方文档（失效通道剔除语义）",
    },
    "nav2_obstacle_layer": {
        "url": "https://docs.nav2.org/jazzy/configuration_and_development/configuration_guide/core_servers/costmap_2d/costmap_plugins/obstacle/",
        "date": "2026-12-13",
        "quote": "observation_sources / expected_update_rate / combination_method=Max: 多源各自独立新鲜度判定后融合",
        "kind": "官方文档（多源独立新鲜度）",
    },
    "nav2_source_timeout": {
        "url": "https://api.nav2.org/nav2-rolling/html/classnav2__collision__monitor_1_1CostmapSource.html",
        "date": "2026-12-13",
        "quote": "source_timeout_: Maximum time interval in which data is considered valid; getSourceData returns true only if valid, non-stale data",
        "kind": "官方 API 文档（陈旧数据判无效）",
    },
    "px4_failsafe": {
        "url": "https://docs.px4.io/main/en/config/safety",
        "date": "2026-12-13",
        "quote": "if multiple failsafes are triggered, the higher-level action is taken; Position Loss 按剩余能力降级 Return/Land/Descend",
        "kind": "官方文档（多故障取最高级+分级降级）",
    },
    "px4_failsafe_zh": {
        "url": "https://docs.px4.io/v1.17/zh/config/safety",
        "date": "2026-12-13",
        "quote": "按严重程度升序的动作集合 None/Warning/Hold/Return/Land/Disarm/Flight termination; COM_POSCTL_NAVL 按可用估计降级",
        "kind": "官方文档中文版（降级阶梯）",
    },
}

# 板级当前事实（来自 12-13 一手证据，不臆测）
BOARD_NOW = {
    "tof_online": True,        # 订阅应答 sensor=VL53L5CX 无 unavailable（tof-avoidance-probe 证据）
    "tof_frames": 0,           # 真机探针抓 0 帧、读超时（同上）
    "tof_stale": True,         # t_ns 新鲜度门未满足（无帧）
    "vision_bbox": True,       # duck_detector NPU bbox 有坐标（14/14）
    "vision_local_ipc": False, # bbox 只推 WebRTC，无本地 RPC（mediad 需改）
    "vision_stale": False,
    "phys_gate_ok": False,     # torque off + 零位未重校 + 无 HOME ⇒ 物理门关
}

ACTIONS = ("geometry_avoid", "gaze_follow", "head_motion", "leg_motion")


def channel_usable(online, frames, bbox, local_ipc, stale):
    """决策层通道可用性 = 能真拿到数据（非服务应答）。

    - ToF: online 且至少 1 帧 且非陈旧才算可用（12-13 教训：online≠有帧）。
    - 视觉: bbox 有坐标 且本地 IPC 可取 且非陈旧才算可用。
    """
    return {
        "tof": bool(online) and int(frames) > 0 and not bool(stale),
        "vision": bool(bbox) and bool(local_ipc) and not bool(stale),
    }


def degradation_level(tof_usable, vision_usable, phys_gate_ok):
    """分级降级状态机。返回 (level, allowed:set, reason)。

    - HARD_LOCK: 物理门关（最高独立硬门，与感知无关）⇒ 全禁。
    - SAFE_STOP: 物理门开但所有感知通道失效（PX4 多故障取最高级）。
    - FULL/DEGRADED_*: 按剩余能力放行（Nav2 剔除失效通道，不假绿）。
    """
    allowed = set()
    if not phys_gate_ok:
        return "HARD_LOCK", allowed, "physical_gate_closed_torque_off_or_zero_uncalibrated"
    if not tof_usable and not vision_usable:
        return "SAFE_STOP", allowed, "all_perception_unusable"

    if tof_usable:
        allowed.add("geometry_avoid")   # ToF 8x8 几何避障
    if vision_usable:
        allowed.add("gaze_follow")      # bbox→头部注视跟随
        allowed.add("head_motion")      # robot.look 只动头颈
    # leg_motion: 只有 ToF 可用（有距离避障）才允许双腿趋近；纯视觉无距离不放行
    if tof_usable:
        allowed.add("leg_motion")

    if tof_usable and vision_usable:
        return "FULL", allowed, "all_perception_usable"
    if tof_usable:
        return "DEGRADED_AVOID_ONLY", allowed, "vision_not_current_keep_geometry_avoid"
    return "DEGRADED_GAZE_ONLY", allowed, "tof_not_current_keep_gaze_only"


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 真绿对照：全通道可用 + 物理门开
    lv, al, _ = degradation_level(True, True, True)
    ck("full_all_capabilities", lv == "FULL" and al == set(ACTIONS),
       "全感知可用+物理门开⇒FULL，四类能力全在允许集")

    # 负对照1（核心举一反三）：online=True 但 0 帧 ⇒ ToF 不可用，不假绿
    ch = channel_usable(True, 0, True, True, False)
    ck("online_zero_frames_not_usable", ch["tof"] is False,
       "online真但0帧⇒tof_usable=False（复用12-13 ToF诊断教训，不假绿）")

    # 负对照2：stale 通道被剔除
    ch = channel_usable(True, 5, True, True, True)
    ck("stale_channel_removed", ch["tof"] is False and ch["vision"] is False,
       "陈旧数据判无效（Nav2 not current / Nav2 source_timeout）")

    # 负对照3：视觉无本地IPC ⇒ 决策层不可用
    ch = channel_usable(True, 5, True, False, False)
    ck("bbox_no_ipc_not_usable", ch["vision"] is False,
       "bbox有坐标但无本地IPC⇒vision_usable=False（决策层拿不到）")

    # 分级降级（非一刀切）：ToF down + 视觉 OK ⇒ 仅注视，不全停
    lv, al, _ = degradation_level(False, True, True)
    ck("degraded_gaze_only", lv == "DEGRADED_GAZE_ONLY"
       and "gaze_follow" in al and "leg_motion" not in al,
       "ToF失效视觉在⇒仅注视跟随，禁双腿趋近（Nav2剔除失效源，非一刀切STOP）")

    # 分级降级：视觉 down + ToF OK ⇒ 仅几何避障
    lv, al, _ = degradation_level(True, False, True)
    ck("degraded_avoid_only", lv == "DEGRADED_AVOID_ONLY"
       and "geometry_avoid" in al and "gaze_follow" not in al,
       "视觉失效ToF在⇒仅几何避障，禁注视跟随")

    # 多故障取最高级：双通道失效 ⇒ SAFE_STOP（PX4）
    lv, al, _ = degradation_level(False, False, True)
    ck("all_down_safe_stop", lv == "SAFE_STOP" and not al,
       "双通道失效⇒SAFE_STOP（PX4多故障取最高严重度）")

    # 物理门独立最高硬门：全感知可用但物理门关 ⇒ HARD_LOCK
    lv, al, _ = degradation_level(True, True, False)
    ck("physical_gate_hard_lock", lv == "HARD_LOCK" and not al,
       "物理门关⇒HARD_LOCK即使感知全好（软件判决与物理动作分离）")

    # 板级当前事实映射：online真但0帧 + 视觉无本地IPC + 物理门关 ⇒ HARD_LOCK
    ch = channel_usable(BOARD_NOW["tof_online"], BOARD_NOW["tof_frames"],
                        BOARD_NOW["vision_bbox"], BOARD_NOW["vision_local_ipc"],
                        BOARD_NOW["tof_stale"])
    lv, al, why = degradation_level(ch["tof"], ch["vision"], BOARD_NOW["phys_gate_ok"])
    ck("board_now_hard_lock", lv == "HARD_LOCK" and not ch["tof"] and not ch["vision"],
       "板级当前(ToF0帧+无本地IPC+物理门关)⇒HARD_LOCK，诚实不放绿")

    # 一手来源齐全带日期
    ck("sources_have_urls", all(s.get("url") and s.get("date") for s in SOURCES.values()),
       "所有一手结论带官方URL+查证日期")

    n = len(checks)
    ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge():
    checks, ok, n = selftest()
    ch = channel_usable(BOARD_NOW["tof_online"], BOARD_NOW["tof_frames"],
                        BOARD_NOW["vision_bbox"], BOARD_NOW["vision_local_ipc"],
                        BOARD_NOW["tof_stale"])
    lv, al, why = degradation_level(ch["tof"], ch["vision"], BOARD_NOW["phys_gate_ok"])

    # 真值表：物理门开时穷举感知组合（物理门关恒 HARD_LOCK）
    truth = []
    for phys in (False, True):
        for tof in (False, True):
            for vis in (False, True):
                level, allowed, reason = degradation_level(tof, vis, phys)
                truth.append({"phys_gate_ok": phys, "tof_usable": tof,
                              "vision_usable": vis, "level": level,
                              "allowed": sorted(allowed), "reason": reason})

    out = {
        "verdict": "SENSOR_DEGRADATION_JUDGE_OK" if ok == n else "SENSOR_DEGRADATION_JUDGE_FAIL",
        "date": "2026-12-13",
        "kind": "传感器失效分级降级状态机（决策层）+ 板级当前事实映射",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "truth_table": truth,
        "allowed_actions_legend": {
            "geometry_avoid": "ToF 8x8 几何避障（需距离）",
            "gaze_follow": "bbox→头部注视跟随",
            "head_motion": "robot.look 只动头颈（物理仍需拍板）",
            "leg_motion": "双腿趋近（需 ToF 距离避障+物理门+现场拍板）",
        },
        "board_now": {
            "channels": ch, "level": lv, "allowed": sorted(al), "reason": why,
            "note": "allowed 是能力允许集非执行许可；双腿动作仍需零位重校+torque+HOME+现场拍板",
        },
        "principle": "物理门独立最高硬门 > 全感知失效SAFE_STOP > 单通道失效分级降级 > FULL",
        "what_is_proven": [
            "online≠可用：online真但0帧/stale/无本地IPC ⇒ 通道剔除，不假绿（Nav2 not current + 12-13 ToF教训）",
            "分级降级真值表：单通道失效按剩余能力降级，非一刀切STOP（Nav2多源剔除 + PX4按剩余能力降级）",
            "多故障取最高等级：双通道失效⇒SAFE_STOP（PX4 failsafe）",
            "物理门独立最高硬门：感知全好但torque off/零位未重校⇒HARD_LOCK（软件判决与物理动作分离）",
        ],
        "what_is_not_proven": [
            "真机按此状态机驱动避障/跟随的端到端效果（物理门关+现场未验证）",
            "通道可用性的时间阈值（no_readings_timeout 等）为工程初值，须现场标定，非一手定值",
            "stalking/tracking 的 SORT 跟踪在本板实测延迟",
        ],
        "sources": SOURCES,
        "safety": {"board_write": False, "flash": False, "intent": False, "torque": False,
                   "servo": False, "note": "纯离线判据，allowed 为能力允许集非执行许可，不驱动任何物理"},
        "ship_verdict": "NOT_SHIPPABLE",
        "ship_verdict_reason": "物理门关(零位未重校/torque off)、ToF 0帧硬件失效、视觉无本地IPC、行为大脑缺失、现场未验证",
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--out", default=str(OUT_DEFAULT))
    a = ap.parse_args()
    if a.selftest:
        checks, ok, n = selftest()
        for c in checks:
            print(f"[{'PASS' if c['ok'] else 'FAIL'}] {c['name']}: {c['desc']}")
        print(f"SELFTEST {ok}/{n} {'ALL_PASS' if ok == n else 'FAIL'}")
        return 0 if ok == n else 1
    out = judge()
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["verdict"] == "SENSOR_DEGRADATION_JUDGE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
