# MicroDuck 三类失效预防预案：站不起来 / 站不稳 / 走路摔倒（2026-12-16）

> 结论先行：**三类的"预防准备"离线这一侧已经做成可复核判据（`PREVENTION_PLAN_COMPLIANT_HONEST`、
> 25/25 一手锚、selftest 10/10），但物理侧全部 UNVERIFIED。** 本鸭走 fanhao375/microduck-replica
> 复刻 + HD-1910 + kissqy fork，**没有 microban 那种 `getup.nnm` 自动起身 policy——摔倒后靠人工扶正**。
> 谁说"站不起来抬手就来/摔倒会自己爬起"，是拿别人的能力冒充本鸭，判据里被诚实门挡死。

## 0. 边界（先定端）

- 全程离线、零板写、零 intent、零 torque、零 HOME、零 0x0B。`ship_verdict=NOT_SHIPPABLE`。
- 本判据只判"预防预案是否齐备 + 是否诚实区分别人/本鸭"，**不产生任何物理结论**：
  `can_claim_self_righting / no_fall / physical_done / stands / walks` 恒 false。
- 一手来源优先级按用户规矩：先本地 11 upstream，查不到再外网。外网只作普适性交叉确认。

## 1. 别人怎么做（一手，非本鸭实测）

### 1.1 站不起来 → 起身 policy（microban / HumanUP）
- **microban 两阶段起身**（本地 `Ardupilot-Neural-Mixer/docs/robots/gesture_imitation.md` §365-456 逐字）：
  Fase I 仿真助力发现（HoST，头部按阶段 reward）→ 录制自身 clip → Fase II 闭环 clip 跟踪
  + `walk.nnm` 当 master 保持站立。one-shot 时钟 `θ=π·min(t/NNM_GETUP_S,1)`。
  固件状态机：躯干超 `NNM_GETUP_TILT` 持续 **300ms** 自动切起身 policy，站住 `NNM_GETUP_HOLD` 后交回。
  实测趴卧起身 100%（4-11s）、仰卧 100%（1.5-3s），`walk` 接管保持 100%。
- **三条踩坑（同文档，极有价值）**：
  1. 只看 `g_z` reward 分不清俯卧/仰卧（v7 仰卧要 roll 到 prono 才起不来，v8 加 `g_x` 线性 roll 奖励才解）；
  2. 无姿态约束会卡"鸭子坐"局部最优（髋 ±1rad、脚 14cm、臂饱和 ±2rad 当配重），稳但没有任何 walk policy 能接管 → v5 加姿态约束（髋 yaw ±0.35、臂 ±0.7）；
  3. **开环 replay clip 在软舵机上站不起来**，必须闭环跟踪（"neanche q0 da solo regge in anello aperto sui servo cedevoli"）。
- **HumanUP（RSS 2025, arXiv 2502.12152）外网交叉确认**：两阶段 curriculum（先发现肢体轨迹、再 refine 成平滑可部署动作）；Unitree G1 六地形趴/仰起身 78.3% vs 内置控制器 41.7%；论文明说"起身不是 locomotion 的子问题"——大面积接触+构型剧变，locomotion 策略直接外推不成立。证据：`.workbuddy/evidence/failure-prevention-20261216/humanup-external-20261216.json`（标 `EXTERNAL_REFERENCE_NOT_ONBOARD_NOT_THIS_ROBOT`）。

### 1.2 站不稳 → 站立前置 / 标定 / 脚底
- fanhao 一手（`r_踩坑记录.md`）：站立接管前 robotd 查 **每关节离 HOME ≤5°、机身倾斜 ≤10°、连续 3 帧**，过不了再回一次 HOME。
- IMU 固定偏差：BNO085 模块装歪前倾 8.5°/右倾 1.75° → 模型一直往后救、0.6-21s 就摔；站 HOME 反算偏差补进安装四元数后，接管 70s 没倒。摔过/碰过 IMU/换过线要复查零点，>1-2° 重校。
- 膝盖 P5 偏软：站 HOME 有时被压弯 5-9°、机身前倾 17°，第二下 Start 被拒——放平地、手拿开、等站稳，别私自加增益（偏离训练条件会把电源拉垮）。
- 脚底摩擦：`摩擦系数 = tan(开始滑的角度)`，35°≈0.7 是训练下限；斜板用同材料矮样块测。
- 别人：XGO `recovery.py` 跌倒恢复状态机（pitch>55° 或 roll>35° 持续 0.15s → getup）——架构参考，**55/35/0.15 是另一硬件线数值，不照搬本鸭**。

### 1.3 走路摔倒 → 陀螺融合 / deadman / 低压
- **走路摔倒根因（fanhao 一手）**：BNO085 芯片自融合姿态走路时 20ms 跳 20~60°（同刻陀螺只转 1~2°），
  模型以为在倒、一纠正就真倒。改 `bno08x_fusion=gyro`（陀螺积分）：chip 模式推摇杆 9s 摔 2 次，
  gyro 模式推摇杆 60s 一次没摔。**判跳变的尺子要跟延迟对齐**（融合判定 vs 下一帧陀螺），否则摔倒本身会误触发退回规则。
- deadman 语义：意图归零 ≠ 物理静止（已有 `md_deadman_physical_judge.py`）；跌倒预警前先证明录帧起点干净
  （`md_fall_onset_baseline_judge.py`：0.05gz/0.07rad/3.0rad/s）。
- 低压/掉电：任一舵机 <6.6V 就停；走起来电流大，7.4V 供电在舵机端掉到 6.5V 会触发卸力。
  已改为保持/恢复阶段不因低压卸力，电源约 8.0V 留余量（HD-1910 上限 8.4V，满电 NP-F550 零余量）。
- control48 安全网真焊在源码（`md_stability_safety_judge.py` 24 锚）：`HOST_IMU_MAX_AGE=50ms`、
  `JOINT_COAST_TICKS=3`、丢帧保持最后测量姿态（拒绝 hold 会释放扭矩→摔倒）、gravity 是 fall detection 信任来源。

## 2. 三类场景现场 SOP（做什么 / 命令 / 预期 / 验证）

> 命令里的 `python` 指项目 python；所有命令只读离线源，不连板。真正上板动作必须人在场、板在线后按执行单做。

### G1 站不起来
- **做什么**：确认是否只按了一次 Start（第一次只锁姿、第二次模型才接管）；被拒看膝盖/IMU/身子歪三项；
  标定模式站不起来属设计使然（只有单颗移动），用 fork `f4bbe53` 的 `hold-home` 且**全程手扶**；
  摔倒后人工扶正 → 复查 IMU 零点 → 重走站立前置，**不宣称自恢复**。

  **为什么本鸭无自动起身（三层根因，源码级硬判据，设计使然而非坏了）**：
  ① 训练层——本鸭训练栈 obs/reward 无 getup/upright 起身任务，策略只会站着走，不会从躺姿爬起；
  ② 部署层——control48 无多 policy 切换状态机（microban 靠 `NNM_GETUP_*` 倾角超阈 300ms 自动切起身 policy），
     `trunk_imu.rs:182` 只有 fall detection（gravity 信任来源），**检测到摔倒后没有起身 policy 可执行**；
  ③ 硬件保护—`feetech.rs` "Reboot recovery is always limp"，摔/重启一律卸力护舵机，安全优先。
  踩坑记录里唯一一次"起身"是现场人扶起后继续走（10-13 掉电条），不是自动。
- **命令**：`python .workbuddy/scripts/microduck-stable-motion/md_failure_prevention_playbook_20261216.py --json`
- **预期**：`G1: PLANNED`，`can_claim_self_righting=false`。
- **验证**：判据里 G1 6 锚真读存在 + 4 条兜底 SOP 非空；neg2/neg3/neg4 负对照证明"缺兜底/谎称能自起/冒称板测"会翻红。

### G2 站不稳
- **做什么**：放平地、手拿开，等自检过（每关节≤5°、倾斜≤10°、连续3帧）再接管；供电≈8.0V；
  摔过/碰过 IMU/换线复查零点；脚底斜板 tanθ<0.7 视为训练条件外。
- **命令**：同上（`--selftest` 可只跑负对照确认判据健康）。
- **预期**：`G2: PLANNED`，6 锚齐（≤5°/≤10°/3帧/膝盖压弯/IMU偏/摩擦下限）。
- **验证**：`md_calib_pose_verify_judge.py`、`md_stability_series_judge.py` 已有单项判据；本判据只核"预案齐备"。

### G3 走路摔倒
- **做什么**：推杆前确认 `bno08x_fusion=gyro`；人工虚护 2-3cm、速度 0 只判站不判走、第一次短距；
  deadman 后等物理静止再靠近；低压<6.6V 或整机重启先查供电；摔倒后立即查 IMU 是否漂。
- **命令**：同上。
- **预期**：`G3: PLANNED`，10 锚齐（gyro融合/乱跳量化/低压/余量/deadman/fall基线/IMU fresh/coast/XGO×2）。
- **验证**：`md_stability_safety_judge.py`（24 锚）、`md_deadman_physical_judge.py`、`md_fall_onset_baseline_judge.py` 交叉。

## 3. 自检 / 判定 / 证据

- 判据 selftest **10/10 ALL_PASS**：6 负对照（空根→UNVERIFIED、缺 G1 兜底、谎称自起、冒称板测、归纳措辞不算锚、锚缺失不合规）+ t0-t4。
- 真判 `PREVENTION_PLAN_COMPLIANT_HONEST`：**25/25 一手锚**、G1/G2/G3 全 PLANNED、`can_claim_*` 全 false、`ship_verdict=NOT_SHIPPABLE`。
- 证据：`.workbuddy/evidence/failure-prevention-20261216/`：`humanup-external-20261216.json`（外网）、
  `playbook-verdict.json`（真判）。
- 门禁：`selftest_all.sh` 新增 **§4.166**（selftest 10 + 判定 32 = 42）。
- 台账：新增 1 tool，criteria +42。

## 4. 诚实的缺口（不藏着）
1. **本鸭无自动起身**：microban/HumanUP 的 getup policy 是别人的，本鸭摔倒后必须人扶——这是能力缺口，不是"设计使然"的免疫。
2. 预案齐备 ≠ 不会摔、≠ 已站/已走；板 ping 3/3 不可达（见就绪度证据），三类物理效果全部 UNVERIFIED。
3. 78.3% 是 G1 特定六地形口径，换本体/地形需重测；HumanUP 官方可运行实现状态待核实。

## 5. 追加：训练闭环与避障融合（用户 2026-12-16 追问）

### 5.1 "跌倒起身也是训练的一环，只练走路没意义"——成立
- 完整部署韧性 = **走 → 摔 → 起 → 避障再摔** 的闭环。只练走路，heading A/B 再准也只是"干净场地上走得直"。
- 已固化为 `md_resilience_training_loop_20261216.py`（`RESILIENCE_LOOP_GAP_ACKNOWLEDGED`，13/13 锚）：
  - **T1 走路**：本鸭有（heading A/B var 臂 rel=0.30 在 GPU 训）。
  - **T2 起身**：本鸭缺。训练栈 `third_party/microduck_rl` grep 无 `upright/getup/alive` reward；
    对照 microban `ppo.yaml` 明写 `upright: 2.0` + `standing_stages` 课程、独立 `getup.nnm`；
    HumanUP(RSS2025) 两阶段可学；XGO 有专门 `xgoduck_getup` ONNX。
  - **T3 避障**：本鸭规划有、硬件有、进环无（详见 5.2）。
- 判据只读规划、不重训、不抢 GPU、不碰 heading A/B；`can_claim_getup/avoid/autonomous/physical_done` 恒 false。

### 5.2 "避障是不是摄像头和传感器结合更好"——有条件成立
- **方向对**：多源各判新鲜度、取有效源，优于单源。本鸭已有 `md_visual_sensor_fusion_judge.py`
  （视觉+ToF arbitration，stale→STOP）与 `md_sensor_degradation_judge.py`（分级降级：单通道失效按剩余能力降级，全失效才 SAFE_STOP），
  一手锚 Nav2 Range/Obstacle Layer 的 `combination_method=Max`、PX4 分级降级。
- **但有距离硬门**：`md_sensor_degradation_judge.py` 明写"双腿趋近只有 ToF 可用（有距离避障）才放行，
  纯视觉无距离不放行"——视觉 bbox 没有真实距离，不能顶替 ToF 做避障；融合是"视觉看语义 + ToF 给距离"分工。
- **本鸭现状（诚实）**：视觉 bbox 14/14 但 `vision_local_ipc=False`（只推 WebRTC，无本地 RPC）；
  ToF `sensor_status.online=True` 但 0 帧（tof-avoidance-probe）——两路都不可用 ⇒ 全失效 SAFE_STOP。
- 别人做法：XGO `forward_avoidance.py` 用 VL53L5CX 8x8、stop 100/slow 150/clear margin 50/max age 600ms、
  控制环内零硬件 I/O、只读缓存；**这些是另一硬件线数值，不照搬本鸭**。
- 结论：融合值得做，但前提是先把 ToF 帧恢复 + 视觉本地 IPC 打通；在此之前谈融合是无米之炊，`can_claim_avoid_trained=false`。

## 6. "能做到自主决策吗" + "这些都要做到"（2026-12-16 追问）

### 6.1 结论：现阶段做不到，且不能靠调参做到
已固化为 `md_autonomy_readiness_judge_20261216.py`：`AUTONOMY_NOT_READY_BRAIN_MISSING`，10/10 锚。
官方同源树 `docs/ideas/autonomous_behavior.md` 一手原文：`autonomous.rs exists nowhere in the daemon`
（parity §03 最大 gap）。三层缺口叠加：

| 层 | 缺口 | 性质 | 谁能做 |
|---|---|---|---|
| 决策层 | 16 状态行为大脑 `autonomous.rs` 整个不存在 | 组件未移植（设计使然） | 移植 + energy/mood + novelty-grid + gamepad↔autonomous toggle |
| 能力层 | 起身 policy 没有（训练栈无 reward、部署层无状态机） | 能力缺口 | 两阶段起身训练（microban/HumanUP 范式） |
| 感知层 | ToF 0 帧 + 视觉 bbox 无本地 IPC | 硬件/通道故障 | 先恢复 ToF 帧、打通视觉本地 IPC |

能做到的是**受控自动化**（人在场 + 明确指令 + 物理门放行），不是自主决策。`can_claim_autonomous` 恒 false。

### 6.2 分阶段落地路线（做什么 / 命令 / 预期 / 怎么验证）
> 顺序是硬依赖：感知不通 → 避障免谈；起身没有 → 自主闭环断了；大脑没移植 → 无从自主。
> 当前 heading A/B 变体臂在 GPU 训练，**全程不抢 GPU、不假装已训、不刷板**。

**P0 感知恢复（前置，最先）**
- 做什么：恢复 ToF 帧（tof-avoidance-probe 当前 0 帧；之前有 I²C3 总线拉死 + 重插恢复证据）、打通视觉本地 IPC（bbox 只推 WebRTC，需像 XGO 那样本地只读缓存）。
- 命令：`python .workbuddy/scripts/microduck-stable-motion/md_sensor_degradation_judge.py --selftest`；`md_tof_recovery_evidence_judge.py` 复核重插证据。
- 预期：ToF `online AND frames>0 AND not stale`、视觉 `bbox AND local_ipc AND not stale`。
- 验证：两路都 usable 才有资格谈避障/自主；否则 `SAFE_STOP`。

**P1 避障接入（依赖 P0）**
- 做什么：把 ToF 8×8 做成只读缓存层（参考 XGO `forward_avoidance.py` 控制环内零硬件 I/O），阈值只作架构参考不照搬；接入 `md_visual_sensor_fusion_judge` arbitration + `md_sensor_degradation_judge` 降级。
- 命令：`md_sensor_degradation_judge.py --selftest`（分级降级负对照齐）。
- 预期：双腿趋近仅在 ToF 距离可用时放行；视觉语义辅助但不顶替距离。
- 验证：单通道失效按剩余能力降级、全失效 SAFE_STOP 的负对照全绿。

**P2 起身训练（依赖走路基线，等 heading A/B 训完排期）**
- 做什么：照 microban 两阶段（Fase I 助力发现 → 录 clip → Fase II 闭环跟踪 + walk master），先在本鸭 plant 仿真验证再上真机；训练栈加 `upright` reward + `standing_stages` 课程。
- 命令：`md_stability_safety_judge.py --selftest`（现有安全网 24 锚）确认不破坏，再排训练队列（不抢当前 A/B）。
- 预期：仿真起身成功率与 walk 接管保持有数，**真机 UNVERIFIED 直到现场做**。
- 验证：`resilience-loop` T2 从"缺"翻"有"需真训出 policy + 改判据真值，绝不手改 verdict。

**P3 自主决策大脑（依赖 P0+P1+P2）**
- 做什么：移植官方 `autonomous.rs` 16 状态机到 daemon（energy/mood、novelty-grid、ToF 避障带 freshness gating、gamepad↔autonomous toggle）；声音反应加 self-audio/self-motion gating（A6 审计）。
- 命令：`md_autonomous_state_feasibility_judge.py --selftest`（16 状态分类 + BRAIN_MISSING 全局门）。
- 预期：大脑存在 + 感知可用 + 物理门开，才可能从 `BRAIN_MISSING` 逐状态转 `SOFTWARE_READY`/可落地。
- 验证：`autonomy-readiness` 真值从 `brain_present=False` 改为 True 必须由“真的移植进来”驱动，判据拒绝口头翻绿。

### 6.3 诚实收口
- "都要做到"是目标不是现状；P0→P3 有硬依赖，跳步=抢跑（项目已在 heading A/B 抢跑上吃过亏）。
- 本文档与三个新判据只做离线规划与门控，不实现大脑、不训练、不刷板、不抢 GPU。
- `ship_verdict=NOT_SHIPPABLE`、所有 `can_claim_*` 恒 false 不变；任一阶段完成都要真证据驱动改判据真值，不手改结论。

## 7. "自主行为大脑我要移植" + "没公开源码能不能自己写"（2026-12-16，外网一手纠正）

**结论（纠正）：不用自己写——官方 `autod` 源码是公开的（Apache-2.0），已拉到本地，直接移植。**
`md_autod_port_spec_20261216.py` 已从 `SOURCE_MISSING` 纠正为 `PORT_SPEC_SOURCE_AVAILABLE`，21/21 锚。

- **纠正过程**：先查本地 11 仓 + 所有 tar 包——无 `autonomous.rs`/`autod/src/*.rs` 源码，只有 5 份设计文档；
  旧判据据此判"官方没开源、需用户准许拉"。用户提醒"有问题多查资料"后补外网一手，推翻该结论：
  - GitHub API：https://api.github.com/repos/pollen-robotics/microduck/contents/ 顶层有 `autod/` 目录；
  - 官方 README：`autod is the duck's own brain, when it is switched on`；许可 Apache-2.0；
  - `autod/src/` 5 个源码文件已 raw 拉取到 `.upstream/official-autod-main/`：
    `main.rs`(1264) / `brain.rs`(2778) / `getup.rs`(194) / `obstacle.rs`(476) / `map.rs`(225) / `Cargo.toml`。
  - 外网证据：`.workbuddy/evidence/failure-prevention-20261216/autod-source-external-20261216.json`。
- **旧快照为何说"源码不存在"**：`.upstream/firmware-deep-dive-20261202/pollen-main`（无 autod）与
  v0.15.1 ideas 文档 `autonomous.rs exists nowhere in the daemon` 是 0791fcd 时代旧状态；官方 main 后来已移植。
  保留作诚实脉络，不作当前结论——这正是"多查资料"抓到的口径漂移。
- **官方源码把前面三个追问全实现了**：
  - `getup.rs`（站不起来）：跌倒起身 watcher，`Timing{timeout:5.0, reset:2.0, hold:1.0}`，
    "cut policy → 回 init pose → 再给回 → 重试"；真正站起靠官方 standing policy（产品页 Get back up ONNX）。
  - `obstacle.rs`（避障）：ToF `STOP_M=0.15`/`REACT_M=0.45`，`Reprojector` 按重力水平化 beam，
    255=`observed clear`，`STALE_S` 记忆障碍，双 zone 确认防噪——比 XGO 朴素阈值成熟。
  - `brain.rs`（自主决策）：16 状态 `enum State` + energy 模型 + novelty grid 磁盘持久化 + Wander 走 odometry 目标。
  - `main.rs`：三连接 commands/state/depth、deadman 保护、`A duck with no depth never advances`——ToF 是硬前置。
  - 起身权重也开源：官方 `microduck-policies/velstand.onnx` 是默认 perpetual 策略（零指令站立 + 摔倒平滑起身），
    起身打包在行走策略里而非单独 policy；本鸭 kissqy 自有 policy 缺此能力，可考虑直接部署官方 velstand
    （需 HD-1910 plant/接口对齐，不能拿来即用）。这是"多查资料"抓到的第二条口径漂移。
- **移植前置（源码有 ≠ 能落地）**：① 源码已到手；② 对齐本机 daemon 契约 `duck-ipc-proto`/`robotd-params`/`kinematics`
  （同源树都有）；③ P0 打通 ToF 帧（当前 0 帧）+ 视觉本地 IPC；④ 部署官方 standing policy；
  ⑤ brain/obstacle/getup 纯函数先 soak 测试不上机器人；⑥ 人在场 + 物理门开条件下现场验证。
- 全程不刷板、不抢 heading A/B GPU；`can_claim_autod_ported/autonomous/physical_done` 恒 false，
  `ship_verdict=NOT_SHIPPABLE`。
