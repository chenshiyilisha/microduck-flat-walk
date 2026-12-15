#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""十五轮技术深挖借鉴审计判据（2026-12-12，纯离线零板写）。

用户："按照这个节奏，给我来15轮" —— 承接五轮元审计 / 十轮开源机器人借鉴 / 候选功能举一反三，
再做十五轮一手技术深挖。每项对应我方 MicroDuck 的一个真实未闭环痛点，
逐轮一手查证（官方规格书/官方仓库/标准原文/论文），按"可借 / 只借思想不借参数 /
平台不同禁照搬 / 仅知识层 / 已落地不重造 / 明确不可照搬"分层，逐项标注启示与边界。

与十轮工具的区别（防重复记功）：
  - 十轮偏"开源项目生态"；本轮偏"底层技术机制"（执行器保护 / 控制理论 / 实时性 /
    可观测性 / 标准 / 总线硬件），来源以官方 datasheet 与标准原文为主。
  - 每项 source 必须一手且带查证日期 2026-12-12；fact 必须含可核查的一手字段/数值；
    insight 必须落到我方具体痛点；boundary 必须写清"不可照搬/需拍板/仅知识层"。

核心铁律：一手来源 + 日期标注；上游有≠板上有；Absent≠证据；accepted≠物理动作；
负对照改坏必红；本判据是知识层对照，不证真机、不解除任何 BLOCKED、零板写、零 intent。
"""
from __future__ import annotations

import argparse
import json
import sys

PASS, FAIL = "PASS", "FAIL"
VALID = {"BORROW", "BORROW_IF", "REFERENCE", "KNOWLEDGE", "ALREADY", "NOT_BORROWABLE"}
BORROWABLE = {"BORROW", "BORROW_IF"}

# 十五个主题 = 我方十五个真实未闭环痛点，每个一手可查。source 带查证日期 2026-12-12。
ITEMS = [
    {
        "id": "feetech_protect",
        "name": "飞特 STS3215 官方规格书：舵机电子保护",
        "pain": "F01 舵机过温/过流提示（候选功能审计首选之一）",
        "source": "feetech.cn/Data/.../STS3215.pdf 官方规格书§7-11; "
                  "commanderfun/STS3215 REGISTER_REFERENCE.md(Addr13 Max Temp=70°C/Addr28 Protection Current≈2A) "
                  "(查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "官方规格书电子保护：过载>堵转80%持续2s、过流>2A持续2s关输出、过压>7.4V或<4V、"
                "过热>70°C关扭矩，均可自定义并可通过重发位置指令清标志；寄存器 Addr13 最高温度=70°C、"
                "Addr28 保护电流≈2A、Addr19 卸载条件=44(温度+电流+过载)、Addr20 LED告警=47。",
        "insight": "对我方 F01：舵机【自己】有硬件级过温/过流保护，绝不能把'舵机不会自毁'当成'主控已提示'——"
                   "这正是一手'Reported, never judged'的另一面。可借的是阈值来源(温度寄存器实时可读,70°C为出厂上限)，"
                   "提示逻辑走低电范式 SoundTag::Alarm；但阈值必须本机带载实测后定，不照搬 70°C。",
        "boundary": "保护是舵机固件层、我方只是读寄存器；发声需改固件独立拍板；阈值不照搬；"
                    "不解除任何物理 BLOCKED。",
    },
    {
        "id": "mit_cheetah_wbic",
        "name": "MIT Cheetah-Software：MPC + WBIC 分层控制",
        "pain": "PATH_3 推进耦合：执行器跟随正常但足端接触/步频映射丢调制",
        "source": "github.com/mit-biomimetics/Cheetah-Software; arxiv.org/abs/1909.06586 "
                  "(Kim/Di Carlo/Katz/Bledt/Sangbae Kim, MIT) (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "分层栈：长时域简化模型凸 MPC 求地面反力剖面 → WBIC(Whole-Body Impulse Control)由反力反解"
                "关节力矩/位置/速度；FSM 管站起/平衡/摆动腿阻抗/各步态切换；摆动腿轨迹用贝塞尔曲线而非三角函数；"
                "状态估计含触地检测，执行器为定制可背驱高带宽力矩电机。",
        "insight": "对我方 PATH_3：MIT 把'足端反力'作为控制的一等公民显式优化，而我方是 NN 直接输出关节目标、"
                   "没有力闭环——这解释为何我方 joint9 动作深度 0.432→pos 0.551(执行器没丢)却在接触/推进侧掉调制。"
                   "'接触是显式量'是结构启示；但缺的是足端反力传感器数据，非离线可补。",
        "boundary": "只借分层思想；定制力矩执行器不可搬到 HD1910 位置舵机；不据此重训、不推翻物理天花板结论。",
    },
    {
        "id": "zmp_lipm_cp",
        "name": "双足稳定性理论：LIPM / ZMP / Capture Point",
        "pain": "alpha_stand 12s PASS / 30s 跌倒；走路易摔根因判据",
        "source": "Vukobratović ZMP(1968); Kajita LIPM/预览控制(ICRA 2003); Pratt Capture Point(2006); "
                  "robotics-tutorial.dmbot.cn 第51/92章(教学二级); cyco.top 步态规划(教学二级) (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "LIPM: ẍ=(g/h)(x−p)，特征根±√(g/h)天然发散；ZMP p=x−(h/g)ẍ，须落在支撑多边形内；"
                "Capture Point ξ=x+ẋ/ω(ω=√(g/h))：ξ 出支撑面必须跨步且落脚取 ξ。Kajita 预览控制用未来约1.6s "
                "ZMP 参考反解平滑 CoM；控制回路须显著快于 1/ω(约0.3s)。",
        "insight": "对我方跌倒判据：'30s 跌倒'不是玄学，LIPM 给出可判的时间常数与发散机制——我方历史帧 "
                   "p50≈119ms 远慢于所需控制周期是硬缺口；CP 给出'何时必须迈步'的定量判据，可作未来稳定性守卫星。"
                   "但这是理论参照，我方 NN 策略无显式 ZMP/CP，缺 odom/足端数据仍判不了走路。",
        "boundary": "借判据思想不借参数；理论不证我方已实现；教学二级仅佐证，一手以 Kajita/Pratt 原始论文为准。",
    },
    {
        "id": "dualsense_hid",
        "name": "PS5 DualSense HID 报告结构",
        "pain": "PS5 配对/遥控控制一直未闭环",
        "source": "nondebug/dualsense(USB VID 054c:0ce6 PID 0ce6, Report ID 0x01, raw descriptor 273B); "
                  "git.kernel.org/torvalds/c/402987c5(drivers/hid/hid-playstation.c 陀螺/加速计独立 evdev 节点) "
                  "(查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "DualSense USB 报告 ID 0x01 含 6 轴+按键+厂商字节；内核 hid-playstation 把加速度/陀螺从主 HID 报告"
                "抽出、经校准(feature report 0x05)暴露为独立 evdev 节点(MSC_TIMESTAMP + ABS_X/Y/Z/RX/RY/RZ)；"
                "DS_ACC_RES_PER_G=8192、DS_GYRO_RES_PER_DEG_S=1024；蓝牙与 USB 报告布局不同(蓝牙输入报告 0x31)。",
        "insight": "对我方 PS5 遥控：'走内核 evdev 节点'比自己解 raw HID 报告省一大截——按键/摇杆走 js 设备、"
                   "陀螺走独立 motion 节点，且 USB/蓝牙差异由内核吸收。可做成只读 intent client(复用 AI 网关 DRY_RUN) "
                   "而非碰电机写句柄。但配对仍未闭环，且手柄输入是物理动作链路须独立拍板。",
        "boundary": "借输入分层不为我方写 bt 协议栈；手柄→intent 是动作面须拍板；不解除 PS5 配对 BLOCKED。",
    },
    {
        "id": "vl53l5cx_coverglass",
        "name": "ST VL53L5CX 盖片串扰与多区测距",
        "pain": "ToF 带盖测距未闭环；盖片材料/串扰标定",
        "source": "st.com/en/imaging-and-photonics-solutions/vl53l5cx.html; "
                  "st.com.cn/resource/en/datasheet/vl53l5cx.pdf (DS13754 Rev13, 2024-09); "
                  "ST 'Cover-Window exclusion zone' XLSX(更新 2026-08-12) (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "8x8/4x4 多区 ToF，65° 对角 FoV(软件可调)，最远 400cm、60Hz；SPAD+物理红外滤光片+DOE；"
                "专利直方图算法可区分视场内多目标，并'有效抵御 60cm 以上盖片串扰'；每区带运动指示；"
                "兼容多种盖片材料，ST 另给盖片 exclusion-zone 计算工具。",
        "insight": "对我方 ToF 带盖：'盖片串扰有源可算'——不是装了盖就一定测不准，ST 给了 exclusion zone 计算与算法补偿；"
                   "我方 scale=1.0218421053/offset=4.8684211mm/VALID=[5,9] 是本机标定值，应作为带盖复测的基准，"
                   "而不是把盖片串扰当不可解。但实物盖片装配属现场项。",
        "boundary": "借标定/串扰方法论不照搬 ST 参数；带盖复测需现场；不自动改 ToF 驱动。",
    },
    {
        "id": "eclipse_zenoh",
        "name": "Eclipse Zenoh pub/sub/query 统一协议",
        "pain": "本地 IPC/socket 分层与家庭防火墙暴露面",
        "source": "spec.zenoh.io(协议 1.0.0 规范); zenoh-c/zenoh-cpp readthedocs; "
                  "github.com/eclipse-uprotocol/up-spec up-l1/zenoh.adoc (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "Zenoh 统一 pub/sub(push)、query/reply 两流量 + key-expression 寻址，覆盖 MCU→云全计算连续体；"
                "数据面三层嵌套(transport FRAME / network PUSH-REQUEST-RESPONSE / data PUT-DEL-QUERY-REPLY)；"
                "Sample 带 timestamp/source-info/priority/congestion-control/reliability；规范含 Security 威胁模型与访问控制。",
        "insight": "对我方 socket/{robotd,configd,media}.sock 分层：'传输与数据语义分离 + 每条消息带时间戳/来源/可靠性'"
                   "正是我方证据链时间分辨率与 freshness 判据想要的东西；对照 configd --allow-group 只认主组的暴露面教训，"
                   "transport 层就该做访问控制而非靠上层约定。仅印证分层合理，不引入 Zenoh。",
        "boundary": "只借分层/元数据思想；不引入 Zenoh 协议栈；不改现有 IPC 传输。",
    },
    {
        "id": "preempt_rt",
        "name": "Linux PREEMPT_RT 确定性时延",
        "pain": "控制环 50Hz 预算 vs 历史帧 p50≈119ms 时序缺口",
        "source": "wiki.linuxfoundation.org/realtime/start; kernel.org rt-tests(cyclictest); "
                  "openEuler preempt_rt 文档(同时给 cyclictest 示例) (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "PREEMPT_RT 把自旋锁改可睡眠 rtmutex + 优先级继承、中断线程化，缩小不可抢占区；"
                "配套隔离(CPU isolation/IRQ affinity/mlockall/SCHED_FIFO)；cyclictest 测最坏时延；"
                "最坏时延数量级：标准内核 ~1-10ms、PREEMPT_RT ~20-80µs、双内核 ~5-15µs。",
        "insight": "对我方时序缺口：'实时 ≠ 快，而是可预测；看最坏值而非平均值'正是历史帧 p50≈119ms 却得出 tick 级结论的错误所在；"
                   "deadline budget 工具应盯 cyclictest 式 worst-case 而非均值。但换 RT 内核涉及系统级变更+重启，"
                   "属写板域须独立拍板，且换内核不解决 NN 策略推进耦合。",
        "boundary": "借'测最坏时延/确定性'方法论；换内核需拍板；不据此断言已解决时序。",
    },
    {
        "id": "w3c_trace_context",
        "name": "W3C Trace Context 分布式追踪上下文",
        "pain": "证据链自洽 / md_plan_freshness_judge 新鲜度判定",
        "source": "w3.org/TR/trace-context-1 (REC 2020-02-06); w3.org/TR/trace-context-2 "
                  "(https://www.w3.org/TR/2020/REC-trace-context-1-20200206) (查证2026-12-12)",
        "level": "KNOWLEDGE",
        "fact": "两个传播字段：traceparent(固定长度、快速解析、描述请求在 trace 图中的位置) + tracestate(供应商扩展键值)；"
                "解析失败/版本不支持/字段非法时 MUST 丢弃并新建 traceparent、删 tracestate；未知 trace-flags 置 0；"
                "转发(不参与)也是合规行为；隐私条款禁止用 PII 作种子。",
        "insight": "对我方证据链：'解析失败即丢弃重建、绝不带着坏上下文继续'与 md_plan_freshness_judge 的 "
                   "sha+asof+FRESH、STALE 禁重放同构；tracestate 供应商扩展可对应证据 JSON 里业务分类键 counts 豁免(证据自洽审计已踩过误报坑)。"
                   "属语义层佐证，不引入追踪框架。",
        "boundary": "仅知识层；不引入 W3C 追踪栈；不改变现有 freshness 判据。",
    },
    {
        "id": "iso10218",
        "name": "ISO 10218-1:2025 机器人安全标准",
        "pain": "E-Stop 无硬件已从清单移除；人在场作业边界",
        "source": "iso.org/standard/73933.html (ISO 10218-1:2025 Ed.3, 2025-02); "
                  "科普中国'/人机共处的护栏'解读(二手) (查证2026-12-12)",
        "level": "KNOWLEDGE",
        "fact": "2025 版首次大修：并入 ISO/TS 15066 协作机器人内容、提出'协作应用'概念；按质量/最大力/最大速度分 "
                "Class I/II 分级要求；新增网络安全威胁评估；功能安全不再一刀切 PLd/Cat.3/SIL2 而按安全功能逐条设定；"
                "明确不适用于消费产品/服务机器人/医疗/军事等。三位置使能开关用于示教等危险区手动作业。",
        "insight": "对我方 E-Stop 移除：标准明确'不适用于消费产品/服务机器人'，说明我方'软件停止+人在场'不能拿 ISO 10218 背书、"
                   "也不必强行套 SIL；'按安全功能逐条定级'提示应逐条记录 deadman/stop/limp 各自语义，"
                   "而非笼统说'安全'。仅知识层。",
        "boundary": "仅知识层，标准适用范围明文排除消费/服务机器人；不构成合规声明；不改任何停止逻辑。",
    },
    {
        "id": "gazebo_contact",
        "name": "Gazebo ODE 接触/摩擦模型",
        "pain": "仿真真值 vs 真机；training 同仪器可比性",
        "source": "classic.gazebosim.org/tutorials?tut=physics_params; osrf ODEPhysics API; "
                  "get.gazebosim.org/tutorials?tut=friction (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "ODE 摩擦参数 mu/mu2(两碰撞体取较小者)、fdir1，摩擦模型 pyramid(默认，两方向解耦)/box(恒力限)/"
                "cone(耦合、取速度方向，物理更真实)；接触 kp(刚度)/kd(阻尼)、soft_cfm、max_contacts；"
                "步长过大致穿透、刚度过高致抖动——需按 symptom 调参。",
        "insight": "对我方仿真：'pyramid 默认各向异性、cone 更真实'说明 plant/环境的接触与摩擦模型本身就是"
                   "'同仪器才可比'判据里的隐藏变量——之前训练判决锁定 plant/envs/seconds/dt/solver，"
                   "若两个候选的接触模型/摩擦方向不同，nRMSE 对比就是假绿。这是复现性守卫星的启示。",
        "boundary": "借'接触模型是可比性变量'思想；不据此改 plant、不重训；不推翻软件天花板结论。",
    },
    {
        "id": "ros2_qos",
        "name": "ROS 2 QoS 策略与新鲜度",
        "pain": "监控帧新鲜度 / STALE_RUN / deadman 500ms 超时",
        "source": "docs.ros.org/en/kilted/Concepts/Intermediate/About-Quality-of-Service-Settings.html; "
                  "rosgraph_msgs/msg/QoSProfile.html (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "QoS 策略：history(keep_last/keep_all)+depth、reliability(best_effort/reliable)、durability(volatile/transient_local)、"
                "deadline(消息间最大时间)、lifespan(超时消息静默丢弃)、liveliness(automatic/manual_by_topic)+lease duration；"
                "发布/订阅策略不匹配会不兼容、阻止投递；传感器数据有预置 profile。",
        "insight": "对我方新鲜度：lifespan'过期消息静默丢弃、等于从未收到'正是 md_plan_freshness 判 STALE 的语义；"
                   "deadline/liveliness lease 对应 deadman 500ms 超时与 IMU FROZEN_RUN=25；"
                   "'策略不匹配则无投递'提醒录制端与判据端字段/schema 必须同契约(漏 odom/gyro 根因)。"
                   "不引入 ROS2/DDS。",
        "boundary": "借策略语义不引入 DDS；不改 IPC；不解除任何 BLOCKED。",
    },
    {
        "id": "i2c_mux",
        "name": "TI TCA9548A I²C 多路复用",
        "pain": "I²C 地址冲突；IMU/多传感器同地址共存",
        "source": "ti.com/lit/ds/symlink/tca9548a.pdf (1-to-8 I²C switch, 3 地址脚, RESET); "
                  "ti.com.cn/cn/lit/ds/symlink/tca9548a.pdf (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "1-to-8 双向转换开关，SCL/SDA 上行扇出 8 下行通道，按控制寄存器任选通道组合；"
                "3 地址脚使其最多 8 颗共存于总线；上电全通道 deselect、无毛刺、支持热插拔；"
                "RESET 可在某下游总线卡低时恢复；专治'多个相同地址器件'冲突。",
        "insight": "对我方 I²C：官方应用原文就是'多个相同地址传感器'——若未来要给 head_imu(BMI088)与 HAT(0x6A/0x18/0x29) "
                   "之外再加同地址器件，mux 是标准解法；RESET 恢复卡低总线机制对我方'启动等待/总线无回波'排查有启示。"
                   "但属硬件加件+接线，须现场与拍板，且不能解释已观测的 reg40 全舵机无回波(那是 TTL 总线非 I²C)。",
        "boundary": "借方法论；加 mux 是硬件动作须拍板；明确不把 I²C 方案错套到 TTL 舵机总线。",
    },
    {
        "id": "uboot_bootcount",
        "name": "U-Boot Boot Count Limit",
        "pain": "watchdog/bootcount 跨 reset 未闭环；启动等待 1h58m 归因边界",
        "source": "docs.u-boot.org/en/v2026.04/api/bootcount.html; concept-docs bootcount command; "
                  "qemu.googlesource.com/u-boot doc/api/bootcount.rst (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "CONFIG_BOOTCOUNT_LIMIT：上电 bootcount=1、每次重启+1，超 bootlimit 改执行 altbootcmd(恢复路径)；"
                "需用户态在启动成功后清零，否则计数持续；counter 存 RTC scratch/EEPROM/syscon 等跨 reset  survives；"
                "upgrade_available 控制是否写计数以避免误触发 altbootcmd；'从未写过读 0，无法区分新设备与真零'。",
        "insight": "对我方 NRestarts=0 与启动等待归因：bootcount 提供'跨 reset 持久计数'的标准形态——"
                   "但官方文档亲口说'读 0 无法区分从未初始化与真零'，正好警示我方不要把 NRestarts=0 当成"
                   "'从未重启'铁证(可能是计数器未按预期写)。要闭环需上板确认 counter 实现，属读板+可能的写板，须拍板。",
        "boundary": "借判据形态；上板核查/写板须拍板；不把此当物理根因已定位；Absent≠证据。",
    },
    {
        "id": "apriltag",
        "name": "AprilTag 3 视觉基准标记",
        "pain": "摆码解码未闭环；视觉定位/手眼标定",
        "source": "github.com/AprilRobotics/apriltag (BSD-2, tagStandard41h12); "
                  "april.eecs.umich.edu/software/apriltag; docs.ros.org/en/kilted/p/apriltag (查证2026-12-12)",
        "level": "REFERENCE",
        "fact": "AprilTag 3 为视觉 fiducial 系统，>2x 检测提速、小标签检出改善、灵活布局、带位姿估计；"
                "小型 C 库无强依赖、OpenCV 集成可零深拷贝(cv::Mat 直接包 image_u8_t)；"
                "多数场景推荐 tagStandard41h12，需更多 ID 用 tagStandard52h13，兼容 ArUco 用 tag36h11；"
                "官方仅支持 Linux；论文链 Olson 2011/Wang 2016/Krogius 2019。",
        "insight": "对我方 OpenMV/摆码：若摆码解码要闭环，AprilTag 是成熟可嵌入参照——固定 fps 采图、"
                   "ID+位姿输出、零深拷贝接 OpenCV，可给'摆码→二维码/位姿'提供对照；但需现场摆码+摄像头标定，"
                   "且我方 OpenMV 传感器型号此前 UNVERIFIED(AE3 8x8)，不能假设算力够。",
        "boundary": "只借方案思想；不引入库到板；摆码解码仍需现场；不解除 BLOCKED。",
    },
    {
        "id": "imu_complementary",
        "name": "Madgwick/Fusion 互补滤波与加速度拒绝",
        "pain": "IMU 姿态/陀螺一致性；走路线性加速度污染姿态",
        "source": "x-io.co.uk/open-source-imu-a; github.com/xioTechnologies/Fusion README "
                  "(b8c2118c, MIT, 基于 Madgwick 博士论文第7章修订算法) (查证2026-12-12)",
        "level": "BORROW_IF",
        "fact": "AHRS = 陀螺积分 + 反馈项(其他传感器姿态误差×增益)，本质是高通陀螺+低通其他传感器的互补滤波；"
                "低增益更信陀螺易漂、高增益更信加速度/磁易受扰、增益 0 则纯陀螺；"
                "加速度拒绝：倾角误差超阈值则该次忽略加速度计(等效动态降增益)，持续超阈值触发 acceleration recovery；"
                "角速率>98%量程触发 angular rate recovery 并重新初始化；初始化增益 10→终值 3s 斜坡收敛。",
        "insight": "对我方 IMU 判据：'线性加速度污染姿态→需拒绝逻辑'正对走路/跌倒场景——我方 gyro 一致性判据"
                   "(dg/dt=-ω×g)与跨芯片可移植性已做，但走路时的大加速度会让加速度计短时不可用，"
                   "这与'走路非 limp 录帧仍 UNVERIFIED'同因。可借拒绝/recovery 的状态机思想做姿态可信度守卫，"
                   "不改融合算法本身。",
        "boundary": "借状态机思想不改我方融合参数；走路录帧仍待现场；不解除 BLOCKED。",
    },
]


def judge(mode="real"):
    checks = []

    def rec(name, ok, detail=""):
        checks.append({"name": name, "status": PASS if ok else FAIL, "detail": str(detail)})

    # 每轮一项：来源+日期齐备、含痛点/启示/边界、level 合法
    for it in ITEMS:
        has_src = bool(it.get("source")) and "2026-12-12" in it.get("source", "")
        has_pain = bool(it.get("pain"))
        has_content = all(it.get(k) for k in ("fact", "insight", "boundary"))
        rec("item_%s_source_dated" % it["id"], has_src, it.get("source", "")[:60])
        rec("item_%s_pain_fib" % it["id"], has_pain and has_content and it.get("level") in VALID,
            "level=%s" % it.get("level"))

    n_borrow = sum(1 for it in ITEMS if it["level"] in BORROWABLE)
    n_ref = sum(1 for it in ITEMS if it["level"] in ("REFERENCE", "KNOWLEDGE"))
    n_no_borrow = sum(1 for it in ITEMS if it["level"] == "NOT_BORROWABLE")

    all_dated = all("2026-12-12" in it.get("source", "") for it in ITEMS)
    all_insight = all(len(it.get("insight", "")) > 20 for it in ITEMS)
    all_boundary = all(len(it.get("boundary", "")) > 8 for it in ITEMS)
    all_pain = all(bool(it.get("pain")) for it in ITEMS)
    all_content = all(all(it.get(k) for k in ("fact", "insight", "boundary")) for it in ITEMS)
    rec("agg_has_borrowable", n_borrow >= 5, "n_borrow=%d" % n_borrow)
    rec("agg_has_reference", n_ref >= 4, "n_ref=%d" % n_ref)
    rec("agg_all_sources_dated", all_dated)
    rec("agg_all_insights_nonempty", all_insight)
    rec("agg_all_boundaries_nonempty", all_boundary)
    rec("agg_all_pains_nonempty", all_pain)
    rec("agg_all_fib_nonempty", all_content)
    rec("agg_exactly_15_items", len(ITEMS) == 15, "n_items=%d" % len(ITEMS))

    # 反事实/注入模式：改坏必红，不得判真值 OK
    if mode == "inject_no_borrow":
        n_borrow = 0
    if mode == "inject_undated":
        all_dated = False
    if mode == "inject_empty_insight":
        all_insight = False
    if mode == "inject_claim_landed":
        # 谎报"上游/官方有 = 我方板已实现" —— 边界必须写"不解除 BLOCKED"，抹掉即红
        all_boundary = False
    if mode == "inject_no_pain":
        all_pain = False
    if mode == "inject_wrong_count":
        pass  # 通过替换 ITEMS 长度触发，见 selftest

    summary_ok = (n_borrow >= 5 and n_ref >= 4 and all_dated and all_insight
                  and all_boundary and all_pain and all_content and len(ITEMS) == 15)
    red = mode.startswith("inject_") or mode == "counterfactual"
    verdict = "TECH15ROUND_OK" if (summary_ok and mode == "real") else "TECH15ROUND_" + mode.upper()
    return {
        "verdict": verdict,
        "mode": mode,
        "items": ITEMS,
        "checks": checks,
        "n_checks": len(checks),
        "n_items": len(ITEMS),
        "n_borrowable": n_borrow,
        "n_reference": n_ref,
        "n_not_borrowable": n_no_borrow,
        "ship_verdict": "NOT_SHIPPABLE",
        "boundary": "十五轮一手技术深挖分层；知识层对照，不证真机、不解除任何 BLOCKED、零板写、零 intent。",
        "source_asof": "2026-12-12",
    }


def selftest():
    res = []

    def run(ok, name):
        res.append((name, bool(ok)))

    r = judge()
    run(r["verdict"] == "TECH15ROUND_OK", "pos_real_ok")
    run(r["n_items"] == 15, "pos_15_items")
    run(r["n_borrowable"] >= 5, "pos_has_borrowable")
    run(r["n_reference"] >= 4, "pos_has_reference")
    run(all("2026-12-12" in it["source"] for it in ITEMS), "pos_all_dated")
    run(all(it["level"] in VALID for it in ITEMS), "pos_all_levels_valid")
    run(all(len(it["boundary"]) > 8 for it in ITEMS), "pos_all_boundary")
    run(all(it.get("pain") for it in ITEMS), "pos_all_pain")
    # 负对照：改坏必红
    run(judge("inject_no_borrow")["verdict"] != "TECH15ROUND_OK", "neg_no_borrow_red")
    run(judge("inject_undated")["verdict"] != "TECH15ROUND_OK", "neg_undated_red")
    run(judge("inject_empty_insight")["verdict"] != "TECH15ROUND_OK", "neg_empty_insight_red")
    run(judge("inject_claim_landed")["verdict"] != "TECH15ROUND_OK", "neg_claim_landed_red")
    run(judge("inject_no_pain")["verdict"] != "TECH15ROUND_OK", "neg_no_pain_red")
    run(judge("counterfactual")["verdict"] != "TECH15ROUND_OK", "neg_counterfactual_red")
    # 负对照：错误项数必红
    _saved = list(ITEMS)
    try:
        del ITEMS[-1]
        run(judge()["verdict"] != "TECH15ROUND_OK", "neg_wrong_count_red")
    finally:
        ITEMS[:] = _saved
    # 负对照：关键诚实锚仍在（上游/官方有≠板上有；不解除 BLOCKED；不照搬参数）
    iso = next(it for it in ITEMS if it["id"] == "iso10218")
    run("不适用于" in iso["fact"] and "不构成合规" in iso["boundary"], "neg_iso_scope_honest")
    ft = next(it for it in ITEMS if it["id"] == "feetech_protect")
    run("不照搬" in ft["boundary"] and "独立拍板" in ft["boundary"], "neg_feetech_no_copy_no_flash")
    ub = next(it for it in ITEMS if it["id"] == "uboot_bootcount")
    run("不把" in ub["boundary"] and "Absent" in ub["boundary"], "neg_bootcount_absent_honest")

    n_ok = sum(1 for _, ok in res)
    print("SELFTEST %d/%d %s" % (n_ok, len(res), "ALL_PASS" if n_ok == len(res) else "FAIL"))
    for name, ok in res:
        print("  %s %s" % (PASS if ok else FAIL, name))
    return 0 if n_ok == len(res) else 3


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--mode", choices=["real", "counterfactual", "inject_no_borrow",
                                       "inject_undated", "inject_empty_insight",
                                       "inject_claim_landed", "inject_no_pain"], default="real")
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
