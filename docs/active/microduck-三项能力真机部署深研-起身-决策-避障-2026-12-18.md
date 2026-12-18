# 三项能力真机部署深研：自动起身 / 自主决策 / 自动避障（2026-12-18 20:0x）

> 用户「三个任务：研究自动起身、真机部署自主决策功能、真机部署自动避障功能，有问题查资料」。
> 全程一手源码/论文优先，零代码拷贝，外部阈值 REF_ 前缀由调用方传入，未验证一律不冒充。
> **物理动作零**——本轮零 intent / torque / HOME / 0x0B / 写板 / 开 autonomous。`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 结论速览

三件事的**代码此前都已上板**，本轮真正的增量是「部署侧判据」——上板前后怎么判、怎么降级、怎么证伪。

| 任务 | 板上现状（19:58 SSH 一手核验） | 本轮落地 |
|---|---|---|
| 自动起身 | walk=velstand 含倒地恢复；autod `getup.rs` 看门狗已编译 | SR/TTS/TTF 统计口径 + 三态恢复 + 急停安全 |
| 自主决策 | **autod active+enabled 但 idle**（autonomous off，build 0.24.2） | FSM/BT 分工 + 抢占准入 + 电量/失联分级 + bond |
| 自动避障 | ToF 决策层已刷机；brain.rs `apply_obstacle_gate` 已在板；双避障融合仅本地原型 | Collision Monitor 四动作 + 制动公式 + 双足三态 + sim2real |

**一句话判现场**：三项都卡在同一个物理门——autod 现在是 idle，真正「自主跑起来」要 `robotctl autonomous on`，那会触发站立/起身（摔机风险），必须现场扶机放行；避障要真给速度还得先配对手柄（`pad none paired`）。

## 1. 一手核验：板到底什么状态

`192.168.50.216` SSH banner 真（`OpenSSH_10.0p2`），19:58 只读采：

- **健康**：`healthy=true`，电压 **7.643V / 65.2%**（较 19:28 的 7.854V 继续下降，仍 ≥7.2V 门槛，但要抓紧现场窗口）。
- **autod**：`active` + `enabled`，进程 `/opt/robot/autod/autod --autonomous-source board`，build `0.24.2`。
- **关键日志**：`the duck on its own is off — idle (robotctl autonomous on ... switches it on)`——**自主决策没有在跑，只在上电待命**。
- **两个已知降级（non-fatal）**：hello 带 `client` 字段被 `-32602` 拒 → `api=0`，手柄抢占对 brain 不可见；`[proximity]` 等配置键被这个 build 忽略。
- **物理态**：侧躺/未上力的历史态、手柄未配对。本轮全部只读，没碰这些。

## 2. 自动起身：什么才算「自动站起来了」

### 2.1 破除三个误解（承接前轮深研）
- 起身不是「摔倒→播放起身动作」的开关，是 **velstand 策略内建能力**（板上 walk 槽 manifest 实读，stand 槽空）。
- `fallen` 只是报告（`safety.rs:22-23` "a report, not a rule … preempts nothing"），不触发动作。
- 加奖励解决不了起身差——TurinTech PR#54 是**蒸馏时机**问题（低角速度才克隆 stand expert），且该门控本地官方代码 `5cb94ac` 仍未合并、仅仿真。

### 2.2 本轮新增：怎么**统计**起身成功率（这是部署验证的核心）
一手 UniReLo（arXiv:2606.08922）三指标，落到 `AutonomyDeployment`：

- **SR**：分母是「设定试验次数」，不是「恢复发生次数」——后者只挑成功样本会虚高。
- **TTS**（到达直立耗时）：**只统计成功样本**（论文原话 evaluated only over successful trials）。把失败样本的 7s timeout 顶进去，均值从 3.0s 变 4.33s——本轮门禁专门用负对照锁死这条。
- **TTF**（首次稳定直立到二次跌倒）：只统计「先站起又二倒」的样本，防「站 0.5s 又倒」被算成功。
- **连续直立判据**：`fallen=false` 持续 ≥1s 才算起（对齐 autod `getup.rs` hold=1s），单帧 upright 是回弹。

### 2.3 恢复能力三态 + 急停反直觉
- Physical AI Lab：RECOVERABLE / UNCERTAIN / INEVITABLE 三态，转换要迟滞+截止时间，传感器不一致进安全默认；撞击后**锁定等检查**，不能无条件返回成功造成无限重启。
- H1-2（arXiv:2611.15928）：急停会移除平衡控制、机器人随即倒下——**人附近时「停」可能比「跌倒」更危险**。所以 `estopSafeWhenHumanNear(humanNear)=false`。
- 执行器模板：Juxi 四方向各测、14s 超时、1.5s 冷却重触发、最多换 5 次姿态参考；本项目 autod `getup.rs` 的 `timeout5s→cut2s→归位再试→GAVE_UP latch` 已实现同构骨架。

## 3. 自主决策：autod idle 之下该怎么做

### 3.1 架构分工（一手 Nav2 + PX4）
- **模式/权限用 FSM**（PX4 commander：谁拥有电机、failsafe 状态机）；**任务编排用 BT**（Nav2 bt_navigator：每 tick 从根重评估）。深树遍历开销使 FSM 在资源受限处仍有位置。

### 3.2 抢占准入——最容易被误解的一条
Nav2 一手源码（`bt_action_server_impl.hpp` + Navigator Plugin 教程）：
- **换 BT XML 不算真抢占**：`onPreempt` 必须拒绝并继续跑旧目标，要换树得 `cancel + 新 goal`。
- 抢占后**重置黑板** `number_recoveries=0`、重写 goal，否则旧任务状态污染新任务。
- 每个 Action 结束 `haltAllActions` 兜底（源码注释坦言是防自定义异步节点清理不彻底）。
- 本项目的 `defer-by` 多变量教训正好印证：改一个开关连带改别的、且不同步状态，等于埋雷。

### 3.3 分级降级与看门狗
- **电量三级**：PX4 `BAT_LOW/CRIT/EMERG` + `COM_LOW_BAT_ACT`；阈值必须 warn>crit>emerg，倒挂拒绝判定（本轮门禁锁死）。
- **失联三段式**：`COM_RC_LOSS_T` 判定 → `COM_RCL_ACT_T` 缓冲 → `NAV_RCL_ACT` 最终动作；**多故障并发取最严**（RC 丢失=Return 叠加 GPS 丢失=Land → 执行 Land）。地面机器人的缓冲默认值不能照抄飞行器 15s。
- **迟滞**：PX4 `Hysteresis` 防阈值附近抖动反复切模式。
- **看门狗两层**：Nav2 bond 心跳 0.25s/超时 4s，任一 server 无响应整组降级；BehaviorTree.CPP `Timeout`/`RunOnce` 防节点永远 RUNNING。respawn 后节点 IDLE、不自动恢复旧任务（对应 LeRobot「Faulted motion never resumes by itself」）。

### 3.4 落地现状
autod `brain.rs`（2778 行）本身就是一个能量模型驱动的随机状态机（Chill/Wander/Zoomies/Nap/BallPlay 等 17 态 + stop_heat 挫败脱困），决策机制**远比本报告的新参考模型复杂**——本轮落地的是「部署判据」，用于校核和降级，不是重造 brain。

## 4. 自动避障：从决策层到真正的安全层

### 4.1 板上已有什么（一手源码）
`autod/src/obstacle.rs`（476 行）已实现得相当完整：
- ToF 8×8 按实测重力 level、按里程计机身高度重投影（解决「机身俯仰把地板读成墙」）；
- **双束确认**（`CONFIRM_M=0.08`）：一个噪点不算障碍；
- **odometry 帧记忆**（`STALE_S=1.5s`）：确认的障碍即使后续帧看不见也记着，且随鸭子的行走越来越近；
- **beak 距离**（`BEAK_M=0.18`）：从喙尖而非机身中心量，避免撞了才停；
- 失败 status 不刷新也不造墙；转身/移动超过阈值则路径视为未观测；`away` 朝更空侧。
- `brain.rs:1746-1794` 的 `apply_obstacle_gate` 消费它：`<STOP_M(0.15)` 停并转向 + stop_heat 累计 ≥3 强转脱困；`<REACT_M(0.45)` 减速+转向；否则前进。

### 4.2 缺什么 + 一手成熟模式（落到 `AutonomyDeployment`）
- **独立安全层**：Nav2 Collision Monitor **绕过 costmap 和规划器**，CPU 级急停（非硬实时认证）。四动作 `stop/slowdown/limit/approach`，多区触发取最激进，`source_timeout` 按未知=危险，**VelocityPolygon 必须有 stopped 兜底**覆盖全速度域，exclusion zone 变换失效时**不移除任何点**（fail-safe 不静默丢保护）。
- **制动区硬公式**：`d = v·tr + v²/(2a) + dm`，tr（传感器周期+cmd 周期+底盘延迟）**和 a（零命令减速度）必须真机实测**；缺任一值不可判定，不能默认 0 冒充安全（本轮门禁锁死）。
- **双足不能照搬「停车即安全」**：急停重心前倾会摔，应 `DECEL_TO_STAND → SLOW_AND_STEER → CLEAR_ADVANCE` 三态；GuideWalk 用速度级引导+步态策略分层，去掉 DWA 引导后轨迹振荡。
- **sim2real**：NavRL++ 用伯努利(p≈0.3)随机隐藏动态障碍 + 噪声 + 延迟 + 增益±40%；**感知失效是成功率下降最大单因素(>5%)**，训练必须注入。
- **双避障融合边界**（承接 12-17）：视觉那路只做存在性/新鲜度门控，**不识别障碍**（duck-detector inactive、bbox 无本地 IPC）；融合是本地运行时原型、未接 autod 固件。

## 5. 落地与验证（都真跑了）

| 项 | 结果 |
|---|---|
| 新增 `AutonomyDeployment.kt` | 三任务部署判据，纯 JVM，`REF_` 阈值 + 调用方传入 + null 不可判定 |
| `ResearchCriteria` | +3 条部署判据，全部 `SOURCE_ONLY` |
| `CoreSelfTest` | +`testAutonomyDeployment`，core **1064 passed / 0 failed**（上轮 1003，+61） |
| `check_autonomy_deployment.py` | **8/8**（7 条篡改负对照：删标定/删 TTS 门/删制动区/删失联分段/判据升格/未注册自检/删守卫 全部必红） |
| 全量门禁 | **VERDICT = ALL_PASS**，新门禁已动态发现 |

过程中修了 5 个自己的断言/实现 bug（电量阈值合法性守卫写反、失联缓冲边界值、exclusion 语义、TTS 负对照前提、Kotlin 显式 return），没有一个是环境问题——说明门禁和自检真在守门。

## 6. 边界与下一步

- **全部 `SOURCE_ONLY` 参考模型**——验证的是「机制骨架理解对不对」，不是「阈值适合本板」。外部 14s/1.5s/0.25s/4s/15s/0.15m/0.45m/0.02m 等都是他机工程值，须现场标定。
- **不宣称**：本板起身成功率（92% 是 xl330 仿真、本板 hd1910 无自采）、真机自主决策已跑通（autod 现 idle）、真机避障成功（视觉一路不识别障碍）。
- **必须现场放行**：① 起身——扶机→摆近正立→开 autonomous→自采 SR/TTS/TTF；② 自主决策——确认后 `autonomous on`（触发站立/起身，摔机风险）+ 验证换树走 cancel+新 goal；③ 避障——真机实测 tr/a 算制动区、恢复 duck-detector + 本地 IPC 才能接视觉；④ 配对手柄（《pad none paired》）后才给速度。
- 电压已从早间 8.016V → 19:28 7.854V → 19:58 **7.643V**（仍够，但现场窗口在收窄）。

证据：`.workbuddy/evidence/autonomy-deployment-research-20261218.json`（13 条 file:line/论文级证据，均标 SOURCE_FIRSTHAND + 板上核验一手）。
