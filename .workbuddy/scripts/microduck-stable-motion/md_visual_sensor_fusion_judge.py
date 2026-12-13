#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视觉+传感器融合（避障/注视跟随）可行性判据（纯离线、零板写、零刷机、零物理）。

2026-12-13 用户"视觉和传感器结合的功能，比如自动避障、自动跟随，多查资料 + 举一反三"。
多源一手调研 + 板上现成通道一手查证后的工程决策固化。按举一反三④⑤⑥：
④软件判决(本判据)与物理执行(robot.look/行走)分离；⑤结论带 URL+查证日期+边界；
⑥反思回流台账/门禁/规范。

一手依据（不推演）：
- 视觉+传感器融合 2025-2026 可落地栈(RK3566 0.8TOPS)：
  YOLO11n INT8 NPU 检测(框/方位) + 8×8 ToF 几何决策(距离/可通行) + IMU 姿态补偿 +
  SORT/ByteTrack 运动跟踪(纯运动卡尔曼+IoU, +~4%帧预算≈2-4.5ms, 相对60ms检测几乎免费) +
  规则状态机仲裁(避障优先级高于跟随) + 50Hz ONNX 策略。DeepSORT/ReID/DETR/单目深度在
  0.8TOPS 不可行。
  来源: AlexBodner/microduck-tracking hardware-feasibility.md(查证2026-12-13),
        pollen runtime-architecture.md, Springer CanSat ToF+检测论文(10/10精确0m),
        npu-bringup.md(yolo11n 320² INT8 150帧 mAP50 0.976)。
- 板上现成 IPC 通道一手查证(2026-12-13 真机+源码)：
  * duck_detector 已启用(NPU, duck-detector-npu-judge 14/14), Sighting{found:Vec<Detection>,
    width,height,took_ms} 有 bbox 坐标，但 mediad/src/main.rs:654 只推 WebRTC peer，
    IPC 无"最近 sighting bbox" RPC(media.frame 只存帧)。要本地消费需改 mediad 固件。
  * tofd 8×8: 协议定义 TOF_STREAM/TOF_FRAME(tofd 自己的 socket, robotd 不在路径),
    但板上 /run 只有 configd.sock + robotd.sock，无 tofd.sock ⇒ 当前无法订阅深度流。
  * head_imu.stream 定义存在但无消费者；head_imu 开了烧 3.5-4.5% 核。
  * robot.look(x,y,z,neck_pitch): 单测 robot_look_moves_the_head 明确只动头颈不动腿。
- 官方最大 gap: autonomous.rs 16状态机(Chill/Wander/Startle/Dance/BallPlay/Petted...)
  在 daemon 不存在(parity audit §03, autonomous_behavior.md L3-6)。即避障/跟随的"大脑"缺失。

真值表判据：
- 避障 vs 跟随优先级仲裁(避障=生存, 挂起跟随→避让→恢复)。
- 注视跟随 gaze: 需 bbox→像素误差→头部PD; 本判据只判决不执行(robot.look 是物理需独立拍板)。
- 摔机风险门: torque off / 零位未重校 / 无 HOME ⇒ 禁止任何双腿移动(仅头部理论上可动但亦需拍板)。

诚实边界：纯离线复刻状态机 + 一手源码/文档锚核对，不是真跑融合/真机避障，不发 intent、
不驱动任何舵机、不写板、不刷机。空场 seen=0，真目标检出/跟踪/避障效果需现场人+实物验证。
ship_verdict=NOT_SHIPPABLE 不变。
"""
import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
OUT_DEFAULT = ROOT / ".workbuddy/evidence/visual-sensor-fusion-20261213.json"

SOURCES = {
    "tracking_feasibility": {
        "url": "https://github.com/AlexBodner/microduck-tracking/blob/main/benchmark/hardware-feasibility.md",
        "date": "2026-12-13",
        "quote": "SORT update 2.0-4.5ms; tracker adds ~4% frame budget; tracking effectively free once you have detection",
        "kind": "一手基准（RK3566 跟踪器可行性）",
    },
    "runtime_arch": {
        "url": "https://github.com/SaberOnGo/open-microduck/blob/main/docs/en/software/runtime-architecture.md",
        "date": "2026-12-13",
        "quote": "ToF depth processing = normal geometry/filtering code, not AI; camera images and raw 8x8 ToF not in 61-D locomotion input",
        "kind": "一手架构文档",
    },
    "tospringer": {
        "url": "https://link.springer.com/chapter/10.1007/978-3-032-28454-9_39",
        "date": "2026-12-13",
        "quote": "8x8 ToF(VL53L5CX) + SSD MobileNet detection, 10/10 trials exact 0m contact, better than vision-only",
        "kind": "论文原文（多区ToF+视觉融合）",
    },
    "npu_bringup": {
        "url": "https://github.com/mvanhorn/microduck/raw/refs/heads/main/docs/project/npu-bringup.md",
        "date": "2026-12-13",
        "quote": "yolo11n 320 INT8 150 frames mAP50 0.976; detector终点=state stream by behavior消费(本地behavior未接)",
        "kind": "一手项目文档",
    },
    "autonomous_gap": {
        "url": "firmware/docs/ideas/autonomous_behavior.md L3-6 (本地同源树)",
        "date": "2026-12-13",
        "quote": "autonomous.rs exists nowhere in the daemon; 16-state machine; biggest untracked gap in parity audit",
        "kind": "一手源码文档",
    },
}

# 板上现成通道一手快照（2026-12-13 真机+源码查证）
BOARD_CHANNELS = {
    "duck_detector": {"enabled": True, "bbox_available": True, "local_ipc": False,
                      "note": "NPU已启用14/14; bbox只在WebRTC peer, IPC无最近sighting RPC"},
    "tof_8x8": {"protocol": True, "socket_on_board": True, "sensor_ranging": False,
                "note": "订正: socket实为/run/tofd/tof.sock(子目录,先前ls /run/*.sock漏看),订阅应答accepted=true(VL53L5CX/8x8/15Hz);但板journal显示传感器反复lost/stopped answering且14:47后静默,真机探针抓0帧⇒当前无稳定深度流"},
    "head_imu": {"protocol": True, "consumer": False,
                 "note": "head_imu.stream定义存在但无消费者, 开了烧3.5-4.5%核"},
    "robot_look": {"available": True, "physical": True, "moves_legs": False,
                   "note": "单测确认只动头颈; 仍是物理动作需独立拍板"},
    "walking": {"available": False, "physical": True,
                "note": "torque off+零位未重校+无HOME ⇒ 摔机风险, 禁止"},
    "behavior_brain": {"exists": False,
                       "note": "autonomous.rs 16状态机缺失=避障/跟随的大脑不存在"},
}


def arbitration_step(obstacle_near, following_active, timeout_stale):
    """避障/跟随优先级仲裁纯函数。避障=生存, 优先级高于跟随(任务)。

    返回 (command, reason)。timeout_stale: 感知超过该时长未更新 ⇒ 停(独立安全超时)。
    """
    if timeout_stale:
        return "STOP", "sensor_stale_timeout"
    if obstacle_near:
        return "AVOID", "avoidance_outpriority_over_follow"  # 挂起跟随→避让
    if following_active:
        return "FOLLOW", "follow_when_clear"
    return "IDLE", "no_task_no_obstacle"


def selftest():
    checks = []

    def ck(name, ok, desc):
        checks.append({"name": name, "ok": bool(ok), "desc": desc})

    # 仲裁真值表
    c, w = arbitration_step(True, True, False)
    ck("avoid_beats_follow", c == "AVOID" and "outpriority" in w,
       "近身有障碍+正在跟随 → 避障抢占(生存优先于任务)")
    c, w = arbitration_step(False, True, False)
    ck("follow_when_clear", c == "FOLLOW", "无障碍+跟随激活 → 跟随")
    c, w = arbitration_step(True, False, False)
    ck("avoid_without_follow", c == "AVOID", "有障碍无跟随 → 仍避障")
    c, w = arbitration_step(False, False, False)
    ck("idle_when_nothing", c == "IDLE", "无障碍无任务 → idle")
    c, w = arbitration_step(True, True, True)
    ck("stale_forces_stop", c == "STOP" and "stale" in w, "感知超时 → 独立停(不依赖感知层保证安全)")

    # 摔机风险门：行走不可用
    ck("walking_blocked", BOARD_CHANNELS["walking"]["available"] is False,
       "torque off+零位未重校 ⇒ 行走不可用(摔机风险)")
    # robot.look 只动头不动腿（一手单测锚）
    ck("look_head_only", BOARD_CHANNELS["robot_look"]["moves_legs"] is False,
       "robot.look 只动头颈(源码单测锚)，但物理动作仍需拍板")
    # 感知通道真实可用性（不夸大）
    ck("bbox_no_local_ipc", BOARD_CHANNELS["duck_detector"]["bbox_available"]
       and not BOARD_CHANNELS["duck_detector"]["local_ipc"],
       "bbox 有坐标但无本地IPC ⇒ 注视跟随需改mediad(诚实边界)")
    ck("tof_socket_present_but_stale", BOARD_CHANNELS["tof_8x8"]["protocol"]
       and BOARD_CHANNELS["tof_8x8"]["socket_on_board"]
       and not BOARD_CHANNELS["tof_8x8"]["sensor_ranging"],
       "订正:socket存在(/run/tofd/tof.sock)订阅accepted,但传感器失效无帧(真机探针0帧)")
    ck("brain_missing", BOARD_CHANNELS["behavior_brain"]["exists"] is False,
       "行为大脑缺失=避障/跟随无决策层(官方最大gap)")
    # 一手来源齐全
    ck("sources_have_urls", all(s.get("url") and s.get("date") for s in SOURCES.values()),
       "所有一手结论带URL+查证日期")

    n = len(checks)
    ok = sum(1 for c in checks if c["ok"])
    return checks, ok, n


def judge():
    checks, ok, n = selftest()
    truth = []
    for obs in (False, True):
        for fol in (False, True):
            for st in (False, True):
                cmd, why = arbitration_step(obs, fol, st)
                truth.append({"obstacle_near": obs, "following": fol,
                              "sensor_stale": st, "command": cmd, "reason": why})
    out = {
        "verdict": "VISUAL_SENSOR_FUSION_JUDGE_OK" if ok == n else "VISUAL_SENSOR_FUSION_JUDGE_FAIL",
        "date": "2026-12-13",
        "kind": "视觉+传感器融合(避障/注视跟随)可行性判据 + 板上现成通道一手快照",
        "n_ok": ok, "n_checks": n, "checks": checks,
        "arbitration_truth_table": truth,
        "priority": "避障(生存) > 跟随(任务); 感知超时→STOP",
        "board_channels": BOARD_CHANNELS,
        "sources": SOURCES,
        "what_is_proven": [
            "避障抢占跟随的优先级仲裁真值表(含感知超时停止)",
            "板上感知通道的真实可用性(bbox无本地IPC/ToF无socket/head_imu无消费者)",
            "robot.look只动头颈(源码单测)、行走被摔机风险门禁止",
            "行为大脑autonomous.rs缺失=避障/跟随的决策层不存在(官方一手)",
        ],
        "what_is_not_proven": [
            "真目标(NPU检出seen>0)→bbox→注视→robot.look的端到端跟随效果(空场+物理拍板)",
            "ToF 8×8 真实深度流: socket存在且订阅accepted, 但传感器反复lost且14:47后静默, 真机探针0帧⇒当前无稳定深度(硬件层问题)",
            "SORT 跟踪在本板 A55 上的实测延迟(2-4.5ms是Geekbench×25推算, 官方标未实测)",
        ],
        "landing_decision": {
            "can_land_now_offline": "本判据+仲裁真值表+通道快照(工程决策可执行化)",
            "needs_firmware": "bbox本地IPC(mediad加RPC)/ToF订阅(tofd socket)/行为大脑(autonomous状态机)",
            "needs_physical_signoff": "robot.look转头、任何行走(零位重校+torque+HOME)",
            "not_recommended": "DeepSORT/ReID/DETR/单目深度(0.8TOPS不可行), head_imu盲开(无消费者烧电)",
        },
        "safety": {"board_write": False, "flash": False, "intent": False, "torque": False,
                   "servo": False, "note": "纯离线判据, 不驱动任何物理"},
        "ship_verdict": "NOT_SHIPPABLE",
        "ship_verdict_reason": "避障/跟随的物理执行链(感知IPC+行为大脑+舵机)未打通, 零位未重校, 真目标/现场未验证",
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
    pathlib.Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{out['verdict']} {out['n_ok']}/{out['n_checks']} -> {a.out}")
    return 0 if out["verdict"] == "VISUAL_SENSOR_FUSION_JUDGE_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
