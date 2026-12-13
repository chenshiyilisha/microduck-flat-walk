# MicroDuck 十五轮技术深挖借鉴审计（2026-12-12）

## 任务来源

用户："按照这个节奏，给我来15轮"。

承接 2026-12-12 已完成的 **五轮自主优化（元审计/假绿防护）**、**十轮开源机器人借鉴**、**候选功能举一反三**，本轮再做 **十五轮技术深挖**。与十轮偏"开源项目生态"不同，本轮偏"底层技术机制"：执行器保护、控制理论、实时性、可观测性、标准、总线硬件，来源以**官方 datasheet / 标准原文 / 一手仓库 / 论文**为主。

本轮**纯离线、零板写、零 intent、零固件改动**。每一项对应我方一个真实未闭环痛点，逐轮一手查证（带查证日期 2026-12-12），按分层判定并写清"启示 + 边界"。

## 核心方法：把"能借鉴什么"变成可复核判据

不是"再做一个功能"，而是把十五轮深挖变成可验证的判据工具 `md_15round_tech_judge.py`：
- 每个主题必须挂一个**真实痛点**（pain）；
- 每个主题必须有**一手来源**（source，带 URL + 查证日期 2026-12-12）；
- 每个主题必须有**可核查的一手字段/数值**（fact）、落到我方的**启示**（insight）、**诚实边界**（boundary）；
- 分层六档，可借仅前两类；无来源/无痛点/无边界/谎报已落地/抹日期一律判红。

## 一手来源（2026-12-12 查证，均官方/一手）

| 轮 | 主题 | 一手来源 |
|---|---|---|
| 1 | 飞特 STS3215 电子保护 | feetech.cn 官方规格书 §7-11；commanderfun/STS3215 REGISTER_REFERENCE（Addr13/28/19/20） |
| 2 | MIT Cheetah MPC+WBIC | github.com/mit-biomimetics/Cheetah-Software；arxiv.org/abs/1909.06586 |
| 3 | LIPM/ZMP/Capture Point | Vukobratović 1968 / Kajita ICRA 2003 / Pratt 2006（教学二级佐证） |
| 4 | PS5 DualSense HID | nondebug/dualsense（VID 054c:0ce6）；git.kernel.org/torvalds/c/402987c5（hid-playstation.c） |
| 5 | ST VL53L5CX 盖片串扰 | st.com 产品页；st.com.cn DS13754 Rev13；ST Cover-Window exclusion-zone XLSX |
| 6 | Eclipse Zenoh | spec.zenoh.io 协议 1.0.0；zenoh-c/cpp readthedocs；up-spec up-l1/zenoh.adoc |
| 7 | Linux PREEMPT_RT | wiki.linuxfoundation.org/realtime；kernel.org rt-tests(cyclictest)；openEuler preempt_rt 文档 |
| 8 | W3C Trace Context | w3.org/TR/trace-context-1（REC 2020-02-06）；trace-context-2 |
| 9 | ISO 10218-1:2025 | iso.org/standard/73933.html（Ed.3, 2025-02）；科普中国解读（二手） |
| 10 | Gazebo ODE 接触模型 | classic.gazebosim.org/tutorials?tut=physics_params；osrf ODEPhysics API |
| 11 | ROS 2 QoS | docs.ros.org/en/kilted/.../About-Quality-of-Service-Settings.html；rosgraph_msgs/QoSProfile |
| 12 | TI TCA9548A I²C mux | ti.com/lit/ds/symlink/tca9548a.pdf（1-to-8 switch, RESET） |
| 13 | U-Boot Boot Count Limit | docs.u-boot.org/en/v2026.04/api/bootcount.html；bootcount command；qemu u-boot bootcount.rst |
| 14 | AprilTag 3 | github.com/AprilRobotics/apriltag（BSD-2）；april.eecs.umich.edu；docs.ros.org/apriltag |
| 15 | Madgwick/Fusion 互补滤波 | x-io.co.uk/open-source-imu-a；github.com/xioTechnologies/Fusion（b8c2118c, MIT） |

## 十五轮主题与我方痛点映射

| # | 主题 | 对应真实痛点 | 分层 | 关键启示 | 边界 |
|---|---|---|---|---|---|
| 1 | 飞特 STS3215 电子保护 | F01 舵机过温/过流提示 | BORROW_IF | 舵机已有硬件级过温(70°C)/过流(2A)自保护；"舵机不自毁≠主控已提示"；阈值寄存器可读，走低电 SoundTag 范式 | 阈值不照搬；发声改固件需拍板 |
| 2 | MIT Cheetah MPC+WBIC | PATH_3 推进耦合 | REFERENCE | 足端反力作为一等公民显式优化；解释我方"执行器没丢、接触/推进掉调制"是缺力闭环+缺反力传感 | 力矩执行器不可搬 HD1910 位置舵机；不重训 |
| 3 | LIPM/ZMP/Capture Point | 12s PASS/30s 跌倒 | BORROW_IF | LIPM 时间常数 1/ω≈0.3s，我方历史帧 p50≈119ms 是硬缺口；CP 给"何时必须迈步"判据 | 理论不证已实现；教学二级仅佐证 |
| 4 | PS5 DualSense HID | PS5 配对/遥控未闭环 | BORROW_IF | 走内核 evdev 节点比自解 raw HID 省事；USB/蓝牙差异内核吸收；只做只读 intent client | 配对仍 BLOCKED；手柄→intent 是动作面须拍板 |
| 5 | VL53L5CX 盖片串扰 | ToF 带盖测距未闭环 | BORROW_IF | 盖片串扰有源可算（exclusion zone + 直方图补偿）；我方 scale/offset/VALID 是复测基准 | 带盖复测需现场；不自动改驱动 |
| 6 | Eclipse Zenoh | IPC/socket 暴露面 | REFERENCE | 传输与数据语义分离、消息带时间戳/来源/可靠性；访问控制应在 transport 层（对照 configd --allow-group 坑） | 不引入协议栈；不改 IPC |
| 7 | Linux PREEMPT_RT | 50Hz 预算 vs 帧 p50≈119ms | BORROW_IF | "实时=可预测，看最坏值非均值"；deadline budget 应盯 cyclictest worst-case | 换内核需拍板；不解决推进耦合 |
| 8 | W3C Trace Context | 证据链新鲜度 | KNOWLEDGE | "解析失败即丢弃重建、不带坏上下文继续"与 md_plan_freshness 的 STALE 禁重放同构 | 仅知识层；不引入追踪栈 |
| 9 | ISO 10218-1:2025 | E-Stop 移除/人在场 | KNOWLEDGE | 标准明文不适用于消费/服务机器人；我方"软件停止+人在场"不能拿它背书，也不必强套 SIL；按安全功能逐条定级 | 不构成合规声明；不改停止逻辑 |
| 10 | Gazebo ODE 接触模型 | 仿真真值/同仪器可比 | BORROW_IF | 摩擦模型 pyramid(各向异性)/cone(更真实)、kp/kd 是"同仪器才可比"的隐藏变量 | 不改 plant、不重训 |
| 11 | ROS 2 QoS | STALE_RUN/deadman 500ms | BORROW_IF | lifespan"过期静默丢弃=从未收到"是 STALE 语义；deadline/liveliness 对应 deadman；策略不匹配则无投递=录制 schema 契约 | 不引入 DDS；不改 IPC |
| 12 | TI TCA9548A I²C mux | I²C 地址冲突 | BORROW_IF | 官方应用就是"多个同地址器件"；RESET 恢复卡低总线对启动等待排查有启示 | 加件是硬件动作须拍板；不把 I²C 方案错套 TTL 舵机总线 |
| 13 | U-Boot Boot Count Limit | NRestarts=0 / 启动等待归因 | BORROW_IF | "读 0 无法区分新设备与真零"警示 NRestarts=0 不等于从未重启 | 上板核查/写板须拍板；Absent≠证据 |
| 14 | AprilTag 3 | 摆码解码未闭环 | REFERENCE | 成熟可嵌入视觉 fiducial：ID+位姿、cv::Mat 零深拷贝；给摆码解码提供对照 | 需现场摆码+标定；不引入库 |
| 15 | Madgwick/Fusion 互补滤波 | IMU 姿态/走路加速度污染 | BORROW_IF | "线性加速度污染→拒绝逻辑+recovery"状态机可借做姿态可信度守卫 | 不改融合参数；走路录帧仍待现场 |

分层统计：**可借 10（BORROW_IF）/ 参考 5（REFERENCE+KNOWLEDGE）**，0 项声称已在板实现。

## 判据工具与固化

`md_15round_tech_judge.py`（离线，零板写）：
- 自检 **18/18**（含无来源日期/无痛点/无启示/无边界/谎报已落地/无可借项/错项数 + ISO 适用范围、飞特不照搬、bootcount Absent 三个诚实锚，共 10 负对照）。
- 真判 `TECH15ROUND_OK`（15 items / 10 borrowable / 5 reference / 38 check / 0 FAIL）。
- 6 个独立负对照模式（`inject_no_borrow`/`inject_undated`/`inject_empty_insight`/`inject_claim_landed`/`inject_no_pain`/`counterfactual`）实跑全部非 OK。

固化与门禁：
- 门禁新增 **§4.103**（selftest 18 + 真判 1 = **19 判据**），§4.61 硬编码 **59→60**。
- 台账 **59→60 工具**、**2364→2383 判据**；一致性判据复核 `tools=60 criteria=2383 gate_anchor=60 findings=[]` 全绿。
- 证据 `.workbuddy/evidence/15round-tech-judge-20261212.json`。

全量门禁验证：**rc=0 / ALL_SELFTESTS_PASS**（10 解析 + 29 判据 + 15 接线 + 静态守卫 + 2383 工具判据 + 回填 12 文件），§4.103 通过，无 FAIL。一致性判据 `findings=[]`。

## 诚实边界

- 本审计是**十五轮一手技术对照 + 分层清单**，不实现任何功能、不改固件、不刷机、不发 intent。
- 15 项里"可借"的 10 项是 BORROW_IF（思想可借、需独立拍板/有硬前置），**没有一项**被判为"已在板运行"——"官方/上游有 ≠ 我方板上有"是全程铁律。
- 涉及改固件/换内核/加硬件/写寄存器/手柄动作链的项全部需独立拍板；涉及物理现场的项（ToF 带盖、摆码、走路录帧、I²C 加件）不解除 BLOCKED。
- 一手以官方 datasheet / 标准原文 / 一手仓库 / 论文为准；教学站点、二手解读仅作佐证，不作为判定依据。
- 物理三项（低电听感、走路非 limp 录帧、0x0B 零位重校）仍待现场；`ship_verdict=NOT_SHIPPABLE` 不变。

## 下一步（需用户拍板之一）

本轮是知识层，不自动推进任何一项。若要落地，最低风险、最贴现有范式的三项候选：
1. **轮 13 U-Boot bootcount 只读核查**：上板确认 NRestarts=0 的 counter 是否真按预期写——纯读，解除"读 0 无法区分"的归因歧义。
2. **轮 4 DualSense 只读输入探针**：走 evdev 做只读手柄状态采集（不接 intent），先验证配对/报告解析，不动电机写句柄。
3. **轮 1 舵机过温提示**：复用低电 SoundTag 范式，阈值本机带载实测后定，改固件需独立拍板。
