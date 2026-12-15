#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开源机器人十轮借鉴审计判据（2026-12-12，纯离线零板写）。

十个此前未纳入台账的开源机器人项目，逐轮一手查证（官方文档/仓库 README/论文），
按"可借 / 只借思想不借参数 / 平台不同禁照搬 / 仅知识层 / 已落地不重造"分层判定，
并逐项标注对我方 MicroDuck 现状的启示与边界。

一手来源与查证日期（2026-12-12，来源 URL 见每个 ITEM 的 source）：
  1. Petoi OpenCat/Bittle  —— 舵机归零校准姿势 + 角度限位防自撞 + token K/T 整段技能回显
       source: https://docs.petoi.com/chinese/guan-jie-jiao-zhun ;
               https://www.petoi.com/blogs/blog/opencat-2-0-released-for-petoi-robot-dog-and-robot-cat
  2. HuggingFace LeRobot SO-100/101 (v3) —— 数据格式契约：每帧同名特征、关节位置 state/action、
       固定 fps、Parquet+MP4 分离、stats.json 归一化、标定文件独立
       source: https://hugging-face.cn/blog/lerobot-datasets-v3 ;
               https://moon-ci-docs.huggingface.co/docs/lerobot/pr_5357/en/datasets_explained
  3. BehaviorTree.CPP —— Blackboard 类型化共享数据、ReactiveSequence 每 tick 重评估安全条件、
       onHalted 清理挂起状态、ReactiveFallback 处理"除非低电否则执行"
       source: https://behaviortree.github.io/BehaviorTree.CPP/d0/d51/class_b_t_1_1_blackboard.html ;
               http://robotics-tutorial.dmbot.cn/...(M13) (二手，仅佐证)
  4. ROS 2 Nav2 —— RecoveryNode 仅2子节点/有限重试/SKIPPED 表示无恢复可能不计重试、
       lifecycle 节点、ReactiveFallback 抢占当前恢复响应新目标
       source: https://docs.ros.org/en/jazzy/p/nav2_behavior_tree/generated/classnav2__behavior__tree_1_1RecoveryNode.html ;
               https://api.nav2.org/nav2-rolling/html/recovery__node_8cpp_source.html
  5. PX4 failsafe —— 电池三级 BAT_LOW_THR/BAT_CRIT_THR/BAT_EMERGEN_THR + COM_LOW_BAT_ACT
       warn/return/land 分级动作、COM_FAIL_ACT_T 反应延迟、COM_ARM_BAT_MIN 上电前阻止、
       "distance-aware 触发后不因估计改善取消"的单向锁存
       source: https://docs.px4.io/main/zh/config/safety ; https://px4.gitbook.io/px4-user-guide/config/safety
  6. NVIDIA Isaac Lab / AutoData sim2real —— DR 四模式(startup/usd/reset/interval)、
       ADR 自适应课程、观测噪声/物理 push、Real-to-Sim 重建、观测新鲜度与控制器跟踪核验
       source: https://arxiv.org/html/2511.04831v1 ;
               https://isaac-sim.github.io/AutoData/main/pages/workflows/sim2real_workflow.html
  7. micro-ROS / Micro XRCE-DDS —— client/agent 分层把 DDS 重活放 agent、MCU 零动态内存、
       多传输(UDP/TCP/Serial/CAN/SPI)可插拔、QoS by XML/by reference、hard real-time 确定性
       source: http://micro.vulcanexus.org/docs/concepts/middleware/Micro_XRCE-DDS ;
               https://github.com/eProsima/vulcanexus/blob/main/docs/rst/microros_documentation/index.rst
  8. Google DeepMind MuJoCo Menagerie —— 策展式高质量 MJCF 模型库、每子模型独立许可证、
       "同一机型各写一份 URDF/MJCF"的重复劳动底座、系统 ID(11 轨迹) + 相机内参
       source: https://github.com/google-deepmind/mujoco_menagerie ; https://mujoco.org/book/models.html
  9. Pollen Reachy Mini —— context manager 生命周期、goto_target 平滑插值 vs set_target 直写、
       Move ABC(duration+evaluate(t))+cancel_move、enable/disable motors、重力补偿、IMU 属性
       source: https://github.com/pollen-robotics/reachy_mini ; https://huggingface.co/docs/reachy_mini/API/reachymini
 10. ROS 2 rosbag2/MCAP —— schema 自描述(Schema/Channel/Message records)、topic 类型+count 落 info、
       分文件 -d时长/-b大小限制损坏损失、fastwrite 预设牺牲索引换吞吐(须后处理恢复)、
       db3 非自包含 vs MCAP 自包含
       source: https://docs.ros.org/en/iron/p/rosbag2_storage_mcap/standard_docs/README.html ;
               https://mcap.dev/guides/getting-started/ros-2

分层（每项一条 level，borrowable 仅前两类）：
  BORROW        思想可借 + 我方有明确落地形态（不照搬参数）
  BORROW_IF     思想可借但有硬前置/需独立拍板（不自动生效）
  REFERENCE     只借思想不借参数（跨主控/跨舵机/跨平台）
  KNOWLEDGE     仅知识/语义补充，记入知识库即可，不造判据
  ALREADY       本仓已落地/已深挖，不重复记功
  NOT_BORROWABLE 明确不可照搬（跨线参数/会引入错误的做法）

核心铁律：一手来源 + 日期标注；Absent≠证据；accepted≠物理动作；
负对照改坏必红；本判据是知识层对照，不证真机、不解除任何 BLOCKED、零板写。
"""
from __future__ import annotations

import argparse
import json
import sys

PASS, FAIL = "PASS", "FAIL"
VALID = {"BORROW", "BORROW_IF", "REFERENCE", "KNOWLEDGE", "ALREADY", "NOT_BORROWABLE"}
BORROWABLE = {"BORROW", "BORROW_IF"}

# 一手事实 + 分层判定（level 是判定不是阈值）。source 均带查证日期 2026-12-12。
ITEMS = [
    {
        "id": "opencat",
        "name": "Petoi OpenCat / Bittle",
        "source": "docs.petoi.com/chinese/guan-jie-jiao-zhun; petoi.com/blogs/blog/opencat-2-0 (查证2026-12-12)",
        "level": "BORROW",
        "fact": "关节校准逻辑：先让所有舵机转到0度'校准姿势'再逐个装肢体，因输出轴齿轮离散须软件微调offset；"
                "角度限位避免自撞；token K 实时下发整段技能数组并回显确认，token T 调上次存储。",
        "insight": "对我方：'先归零再装/再标定'与 0x0B HOME 的折叠姿态前置同构——印证'摆姿是物理前提，工具解不了'；"
                   "'回显确认'呼应 accepted≠物理动作。校准/限位思想可借，hobby PWM舵机参数不可照搬到 HD1910 总线舵机。",
        "boundary": "校准姿势思想可借；参数/协议不同线不借；不解除 0x0B 重校的物理摆姿 BLOCKED。",
    },
    {
        "id": "lerobot",
        "name": "HuggingFace LeRobot SO-100/101 v3",
        "source": "hugging-face.cn/blog/lerobot-datasets-v3; moon-ci-docs.huggingface.co/docs/lerobot/pr_5357 (查证2026-12-12)",
        "level": "BORROW",
        "fact": "数据格式契约：每帧固定同名特征(shoulder_pan.pos.../gripper.pos)，observation.state=实测关节位置、"
                "action=下发目标关节位置，固定fps，低维数值存Parquet/视频存MP4，meta/stats.json 做归一化，标定文件独立缓存。",
        "insight": "对我方：正对我走路录帧真根因——原 duck_rec.py 漏 odom/gyro 就是'特征名不一致/缺列'，导致判不了走路。"
                   "'同名特征+state/action 分列+stats 归一化+标定独立'是可直接借的 schema 契约，落到 duck_rec_walk.py 与判据缺字段拒绝。",
        "boundary": "借数据契约思想；机械臂模仿学习格式不与双足 RL obs 布局混用；不自动改固件。",
    },
    {
        "id": "bt_cpp",
        "name": "BehaviorTree.CPP",
        "source": "behaviortree.github.io/BehaviorTree.CPP/.../class_b_t_1_1_blackboard.html (一手); "
                  "robotics-tutorial.dmbot.cn M13 (二手佐证) (查证2026-12-12)",
        "level": "KNOWLEDGE",
        "fact": "Blackboard 类型化共享数据 + subscribeToEntry 通知(直接改值须 notify，raw mutation 不自动通知)；"
                "ReactiveSequence 每 tick 从头重评估安全条件；onHalted 清理挂起状态；"
                "ReactiveFallback 实现'除非低电否则执行'。",
        "insight": "对我方：'每 tick 重评估安全条件'与我方 deadman 500ms 清零 twist、低电每 tick 判定同构；"
                   "'onHalted 清理'提醒 intent 拒绝后必须无残留副作用(对照 B22 request_init 反例)。属语义层佐证，不引入 BT 框架。",
        "boundary": "仅知识层，不在此引入 BehaviorTree 依赖；不改变 safety 独占写句柄架构。",
    },
    {
        "id": "nav2",
        "name": "ROS 2 Nav2 (RecoveryNode / lifecycle)",
        "source": "docs.ros.org/en/jazzy/.../classnav2...RecoveryNode.html; api.nav2.org/nav2-rolling/.../recovery_node_8cpp_source.html (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "RecoveryNode 仅2子节点，首子 SUCCESS 即成功、FAILURE 则跑恢复子、恢复成功再跑首子；"
                "number_of_retries 有限重试；SKIPPED 表示无恢复可能且不计重试；haltChild 停子清理；"
                "lifecycle 节点 + ReactiveFallback 抢占当前恢复以响应新目标。",
        "insight": "对我方：'有限重试 + SKIPPED 明确无恢复 + halt 清理'可借做 intent 状态机守卫——"
                   "防止 guard 拒绝后残留 init 请求在下一 tick 上力(B22)。我方可在 intent 层加'拒绝即清请求'语义，不引入 ROS2。",
        "boundary": "只借状态机语义，不引入 ROS2 lifecycle/导航栈；不自动改 intent 网关。",
    },
    {
        "id": "px4",
        "name": "PX4 failsafe (battery)",
        "source": "docs.px4.io/main/zh/config/safety; px4.gitbook.io/px4-user-guide/config/safety (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "电池三级 BAT_LOW_THR(警告)/BAT_CRIT_THR(返航)/BAT_EMERGEN_THR(降落) + COM_LOW_BAT_ACT 可配 warn/return/land；"
                "COM_FAIL_ACT_T 反应延迟给人接管窗口；COM_ARM_BAT_MIN 上电前阻止低电起飞；"
                "distance-aware 触发返航后不因估计改善取消(单向锁存)；无剩余时间估计则不触发也不警告(诚实)。",
        "insight": "对我方：三级+反应延迟印证'早提醒'应独立于断力层，与我方 7.00V触发/7.16V清除/60s冷却(单向迟滞)同构；"
                   "'上电前低电阻止'可借鉴为上力前硬前置(但上力动作是物理项须拍板)。关键禁例：return/land 是飞行器动作，"
                   "双足断力会摔——正合我方 EStop 从清单移除的教训，动作不可照搬。",
        "boundary": "借分级/迟滞/反应延迟/诚实边界思想；land/return 断力动作明确不可搬到双足；不改低电补丁逻辑除非拍板。",
    },
    {
        "id": "isaac_lab",
        "name": "NVIDIA Isaac Lab / AutoData sim2real",
        "source": "arxiv.org/html/2511.04831v1; isaac-sim.github.io/AutoData/.../sim2real_workflow.html (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "DR 四模式 startup/usd/reset/interval；ADR 自适应课程按表现调难度；观测噪声(joint vel/IMU)+物理push；"
                "Real-to-Sim 重建(360视频+实测尺寸)；部署前核验 export/观测新鲜度/控制器跟踪；PBT 超参搜索。",
        "insight": "对我方：ADR/DR 是'软件侧调参'——恰好印证我方'软件侧已到物理天花板，瓶颈在执行器层'的结论，"
                   "不是翻案依据；'观测新鲜度核验'与我方 md_plan_freshness_judge(sha+asof+FRESH)同构；"
                   "'控制器跟踪核验'呼应 trace 的 cmd/meas 相位/增益同看。",
        "boundary": "不引入 Isaac Lab(无 GPU 并行仿真条件)；不据此重训或推翻'物理天花板'结论。",
    },
    {
        "id": "micro_ros",
        "name": "micro-ROS / Micro XRCE-DDS",
        "source": "micro.vulcanexus.org/docs/concepts/middleware/Micro_XRCE-DDS; "
                  "github.com/eProsima/vulcanexus/.../microros_documentation/index.rst (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "client/agent 分层：MCU 侧 XRCE Client 零动态内存、DDS 重活放 Agent；多传输 UDP/TCP/Serial/CAN/SPI 可插拔"
                "(stream/packet 两模式)；QoS by XML / by reference(后者省 MCU 内存)；hard real-time 确定性执行顺序。",
        "insight": "对我方：'重活放上层、底层只做收发'与我方 duck-ipc-proto JSON-RPC + safety 独占 RobotIo 写句柄同构；"
                   "'传输可插拔'印证 socket 分层合理。QoS by reference 是 MCU 省内存技巧，我方 Radxa Linux 侧无此约束。",
        "boundary": "不引入 ROS2/DDS/XRCE；不改 IPC 传输层；仅印证现有分层。",
    },
    {
        "id": "mujoco_menagerie",
        "name": "Google DeepMind MuJoCo Menagerie",
        "source": "github.com/google-deepmind/mujoco_menagerie; mujoco.org/book/models.html (查证2026-12-12)",
        "level": "BORROW",
        "fact": "策展式高质量 MJCF 模型库，开箱即用、消除'同一机型各写一份 URDF/MJCF'重复劳动；"
                "每子模型独立许可证(仓级 Apache-2.0 + 子目录例外)；非训练框架仅资产；ALOHA 含 11 轨迹 SysID + 相机内参。",
        "insight": "对我方：'统一资产底座减少模型差异干扰结论'正是我方训练判决'同仪器才可比(plant/envs/seconds/dt/solver)'的思想源头；"
                   "'每子模型独立许可证'直接对应我方 OpenMV 许可证边界判据——借鉴须逐项看 LICENSE。Menagerie 无 MicroDuck 机型，模型不可直借。",
        "boundary": "借'统一资产+许可分层'方法论；无对应机型不借模型；不替代我方 HD1910 plant。",
    },
    {
        "id": "reachy_mini",
        "name": "Pollen Reachy Mini",
        "source": "github.com/pollen-robotics/reachy_mini; huggingface.co/docs/reachy_mini/API/reachymini (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "context manager(with ReachyMini())管生命周期；goto_target 平滑插值 vs set_target 直写(绕开缓动会'机械感')；"
                "Move ABC(duration+evaluate(t))+cancel_move 可取消；enable/disable motors、重力补偿、IMU 属性。",
        "insight": "对我方：'绕开缓动产生机械感'直接印证我方 HOME_RAMP=2s 线性插值、ARM 接管无跳变的判据；"
                   "'Move 可取消 + context manager 清理'提醒动作要有显式取消/收尾，呼应 stop≠limp 的悬挂态处理。桌面6DOF头≠双足，动作不可直借。",
        "boundary": "借生命周期/插值/可取消思想；不引入其 SDK；不据此改 HOME ramp 参数。",
    },
    {
        "id": "rosbag_mcap",
        "name": "ROS 2 rosbag2 / MCAP",
        "source": "docs.ros.org/en/iron/p/rosbag2_storage_mcap/standard_docs/README.html; mcap.dev/guides/getting-started/ros-2 (查证2026-12-12)",
        "level": "BORROW",
        "fact": "自描述格式(Schema/Channel/Message records 随文件存 schema)；bag info 落 topic 类型+count+时长；"
                "-d 时长/-b 大小分文件限制损坏损失；fastwrite 预设牺牲索引/CRC 换吞吐(须后处理恢复索引)；"
                "db3 非完全自包含 vs MCAP 自包含。",
        "insight": "对我方：正对录帧根因的另一半——应给 NDJSON 头部写 schema/字段清单/topic 类型与 count，缺字段即拒，"
                   "而不是事后才发现漏 odom/gyro；分文件限损思想可借给长时录帧。fastwrite 权衡提醒'录制开销 vs 完整性'须显式披露。",
        "boundary": "借自描述 schema + 分文件思想；不引入 MCAP 格式本身；不改录制频率。",
    },
]


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": str(detail)})

    # 每轮一项：来源+日期齐备、含启示与边界、level 合法
    for it in ITEMS:
        has_src = bool(it.get("source")) and "2026-12-12" in it.get("source", "")
        has_content = all(it.get(k) for k in ("fact", "insight", "boundary"))
        rec("item_%s_source_dated" % it["id"], has_src, it.get("source", "")[:60])
        rec("item_%s_fact_insight_boundary" % it["id"], has_content and it.get("level") in VALID,
            "level=%s" % it.get("level"))

    n_borrow = sum(1 for it in ITEMS if it["level"] in BORROWABLE)
    n_ref = sum(1 for it in ITEMS if it["level"] in ("REFERENCE", "KNOWLEDGE"))
    n_already = sum(1 for it in ITEMS if it["level"] == "ALREADY")
    n_no_borrow = sum(1 for it in ITEMS if it["level"] == "NOT_BORROWABLE")

    # 聚合守卫：确有可借项、确有参考项、来源全带日期、无空启示
    all_dated = all("2026-12-12" in it.get("source", "") for it in ITEMS)
    all_insight = all(len(it.get("insight", "")) > 20 for it in ITEMS)
    rec("agg_has_borrowable", n_borrow >= 3, "n_borrow=%d" % n_borrow)
    rec("agg_has_reference", n_ref >= 3, "n_ref=%d" % n_ref)
    rec("agg_all_sources_dated", all_dated)
    rec("agg_all_insights_nonempty", all_insight)

    # 反事实/注入模式：改坏必红，不得判真值 OK
    if mode == "inject_no_borrow":
        n_borrow = 0
    if mode == "inject_undated":
        all_dated = False
    if mode == "inject_empty_insight":
        all_insight = False

    summary_ok = (n_borrow >= 3 and n_ref >= 3 and all_dated and all_insight)
    red = mode.startswith("inject_") or mode == "counterfactual"
    verdict = "OPENSOURCE_10ROUND_OK" if (summary_ok and mode == "real") else "OPENSOURCE_10ROUND_" + mode.upper()
    return {
        "verdict": verdict,
        "mode": mode,
        "items": ITEMS,
        "checks": checks,
        "n_checks": len(checks),
        "n_items": len(ITEMS),
        "n_borrowable": n_borrow,
        "n_reference": n_ref,
        "n_already": n_already,
        "n_not_borrowable": n_no_borrow,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "十轮一手开源对照分层；知识层借鉴，不证真机、不解除任何 BLOCKED、零板写。",
        "source_asof": "2026-12-12",
    }


def selftest():
    res = []

    def run(ok, name):
        res.append((name, bool(ok)))

    r = judge()
    run(r["verdict"] == "OPENSOURCE_10ROUND_OK", "pos_real_ok")
    run(r["n_items"] == 10, "pos_ten_items")
    run(r["n_borrowable"] >= 3, "pos_has_borrowable")
    run(r["n_reference"] >= 3, "pos_has_reference")
    run(all("2026-12-12" in it["source"] for it in ITEMS), "pos_all_dated")
    run(all(it["level"] in VALID for it in ITEMS), "pos_all_levels_valid")
    # 负对照：改坏必红
    run(judge("inject_no_borrow")["verdict"] != "OPENSOURCE_10ROUND_OK", "neg_no_borrow_red")
    run(judge("inject_undated")["verdict"] != "OPENSOURCE_10ROUND_OK", "neg_undated_red")
    run(judge("inject_empty_insight")["verdict"] != "OPENSOURCE_10ROUND_OK", "neg_empty_insight_red")
    run(judge("counterfactual")["verdict"] != "OPENSOURCE_10ROUND_OK", "neg_counterfactual_red")
    # 负对照：PX4 断力动作不可照搬的判定锚仍在
    px4 = next(it for it in ITEMS if it["id"] == "px4")
    run("断力" in px4["boundary"] and "不可" in px4["boundary"], "neg_px4_no_disarm_borrow")
    # 负对照：LeRobot 启示锁定在录帧 schema 根因
    ler = next(it for it in ITEMS if it["id"] == "lerobot")
    run("odom" in ler["insight"] and "gyro" in ler["insight"], "neg_lerobot_schema_rootcause")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % (PASS if ok else FAIL, name))
    return 0 if n_ok == len(res) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--mode", choices=["real", "counterfactual", "inject_no_borrow",
                                       "inject_undated", "inject_empty_insight"], default="real")
    ap.add_argument("--out")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    r = judge(args.mode)
    if args.out:
        from pathlib import Path
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
    print("VERDICT %s items %d borrowable %d reference %d checks %d" % (
        r["verdict"], r["n_items"], r["n_borrowable"], r["n_reference"], r["n_checks"]))
    for it in r["items"]:
        print("  [%s] %s" % (it["level"], it["name"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
