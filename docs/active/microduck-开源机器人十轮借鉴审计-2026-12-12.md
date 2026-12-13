# 开源机器人十轮借鉴审计（2026-12-12）

_工具 `.workbuddy/scripts/microduck-stable-motion/md_opensource_robotics_10round_judge.py`（自检 12/12，含 6 负对照）。证据 `.workbuddy/evidence/opensource-robotics-10round-20261212.json`（真判 `OPENSOURCE_10ROUND_OK`，10 项 / 6 可借 / 4 参考 / 24 check / 0 FAIL）。全部纯离线、零板写。_

## 方法与纪律

用户要求「查查开源机器人相关有没有值得借鉴的，来个 10 轮」。先确认已借鉴清单（ArduPilot NN Mixer、OpenMV、Bimo、OpenOstrich、Pixel01、六社区仓库、EasyDuck 等均已在台账），**只挑此前未纳入的 10 个项目**，逐轮一手查证（官方文档 / 仓库 README / 论文原文），每项标注来源 URL + 查证日期 2026-12-12，按分层判定：

- `BORROW` 思想可借 + 我方有明确落地形态（不照搬参数）
- `BORROW_IF` 思想可借但有硬前置 / 需独立拍板（不自动生效）
- `REFERENCE` 只借思想不借参数（跨主控 / 跨舵机 / 跨平台）
- `KNOWLEDGE` 仅语义补充，记知识库不造判据
- `NOT_BORROWABLE` 明确不可照搬

铁律贯穿：Absent≠证据；accepted≠物理动作；负对照改坏必红；本审计是**知识层对照，不证真机、不解除任何 BLOCKED**，`ship_verdict=NOT_SHIPPABLE`。

## 十轮逐项结论

| 轮 | 项目（一手来源） | 判定 | 对我方可借点 / 边界 |
|---|---|---|---|
| 1 | **Petoi OpenCat / Bittle**（docs.petoi.com 关节校准；petoi.com OpenCat 2.0 blog） | BORROW | 先让舵机转 0° 校准姿势再装肢体、齿轮离散故软件微调 offset、角度限位防自撞、token K/T 整段技能下发+回显。印证我方 0x0B HOME「摆折叠姿态是物理前提，工具解不了」与「accepted≠物理动作」。参数/协议不同线（PWM hobby 舵机≠HD1910 总线）不照搬。 |
| 2 | **HF LeRobot SO-100/101 v3**（hugging-face.cn blog；HF docs datasets_explained） | BORROW | 数据契约：每帧**同名特征**、`observation.state`=实测 / `action`=下发目标、固定 fps、Parquet 数值 + MP4 视频分离、`stats.json` 归一化、标定独立。正对我走路录帧真根因——原 `duck_rec.py` 漏 odom/gyro 就是「特征缺列」。借 schema 契约到 `duck_rec_walk.py` 与缺字段拒绝。机械臂格式不与双足 obs 布局混用。 |
| 3 | **BehaviorTree.CPP**（官方 Blackboard API；M13 教程二手佐证） | KNOWLEDGE | Blackboard 类型化共享 + 订阅通知、`ReactiveSequence` 每 tick 重评估安全条件、`onHalted` 清理挂起、ReactiveFallback「除非低电否则执行」。与我方 deadman 每 tick 清 twist、低电每 tick 判定同构；提醒 intent 拒绝后不得残留副作用（对照 B22）。仅语义层，不引入 BT 依赖。 |
| 4 | **ROS 2 Nav2**（docs.ros.org RecoveryNode；api.nav2.org recovery_node.cpp） | REFERENCE | RecoveryNode 仅 2 子节点、有限重试、`SKIPPED`=无恢复可能且不计重试、`haltChild` 停子清理、抢占恢复响应新目标。可借做 intent 状态机守卫（防 guard 拒绝后残留 init 在下一 tick 上力 = B22）。不引入 ROS2。 |
| 5 | **PX4 failsafe**（docs.px4.io/main/zh/config/safety；px4 gitbook） | BORROW_IF | 电池三级 threshold + warn/return/land 分级动作、反应延迟给人接管、上电前低电阻止、distance-aware 触发后不因估计改善取消（单向锁存）。三级+迟滞印证我方 7.00/7.16/60s 设计；「上电前阻止」可借鉴为上力前硬前置（物理项须拍板）。**关键禁例**：return/land 是飞行器动作，双足断力会摔——正合我方 EStop 从清单移除的教训，动作不可照搬。 |
| 6 | **NVIDIA Isaac Lab / AutoData**（arXiv 2511.04831；isaac-sim.github.io sim2real workflow） | REFERENCE | DR 四模式、ADR 自适应课程、观测噪声+物理 push、Real-to-Sim 重建、部署前核验观测新鲜度/控制器跟踪。ADR/DR 是软件侧调参——**恰好印证我方「软件侧已到物理天花板，瓶颈在执行器层」结论，不是翻案依据**；观测新鲜度核验与我方 `md_plan_freshness_judge`（sha+asof+FRESH）同构；跟踪核验呼应 trace 的 cmd/meas 相位+增益同看。不引入 Isaac Lab。 |
| 7 | **micro-ROS / Micro XRCE-DDS**（micro.vulcanexus.org；eProsima vulcanexus docs） | REFERENCE | client/agent 分层把 DDS 重活放 agent、MCU 侧零动态内存、多传输可插拔、QoS by XML/by reference、硬实时确定性。「重活上层、底层只收发」与我方 JSON-RPC + safety 独占 RobotIo 写句柄同构。QoS by reference 是 MCU 省内存技巧，我方 Radxa Linux 无此约束。不引入 ROS2/DDS。 |
| 8 | **DeepMind MuJoCo Menagerie**（github.com/google-deepmind/mujoco_menagerie；mujoco.org/models） | BORROW | 策展式高质量 MJCF、消除「同一机型各写一份」重复、每子模型独立许可证、非训练框架仅资产、ALOHA 11 轨迹 SysID+相机内参。「统一资产底座减少模型差异干扰结论」正是我方训练判决「同仪器才可比（plant/envs/seconds/dt/solver）」的思想源头；「逐子模型许可证」对应我方 OpenMV 许可证边界判据。Menagerie 无 MicroDuck 机型，模型不可直借。 |
| 9 | **Pollen Reachy Mini**（github.com/pollen-robotics/reachy_mini；HF reachymini API） | REFERENCE | context manager 管生命周期、`goto_target` 平滑插值 vs `set_target` 直写（绕开缓动会「机械感」）、Move ABC + `cancel_move`、enable/disable motors、重力补偿、IMU 属性。「绕开缓动产生机械感」直接印证我方 HOME_RAMP=2s 线性插值、ARM 接管无跳变判据；可取消 + 收尾提醒 stop≠limp 的悬挂态处理。桌面 6DOF 头≠双足，动作不可直借。 |
| 10 | **ROS 2 rosbag2 / MCAP**（docs.ros.org rosbag2_storage_mcap；mcap.dev/ros-2） | BORROW | 自描述（Schema/Channel/Message 随文件存 schema）、`bag info` 落 topic 类型+count+时长、`-d/-b` 分文件限损、fastwrite 牺牲索引换吞吐须后处理、db3 非自包含 vs MCAP 自包含。正对录帧根因另一半——NDJSON 头部应写 schema/字段清单/topic 类型与 count、缺字段即拒，而非事后才发现；分文件限损可借给长时录帧。fastwrite 权衡提醒「录制开销 vs 完整性」须显式披露。 |

## 本轮真正收敛的三条可落地线索

1. **录帧 schema 契约（轮 2 + 轮 10 交叉印证）**：LeRobot 的「同名特征 + state/action 分列 + stats 归一化」与 rosbag2 的「自描述 schema + topic 类型/count」，从两个独立生态指向同一件事——我方能判「走路非 limp」的前提是录帧时就带 odom/gyro 且缺字段即拒。这与本轮之前 `duck_rec_walk.py` 补字段的方向一致，是**现已落地形态的知识层再确证**，非新板写。
2. **intent 状态的「拒绝即清请求」语义（轮 3 + 轮 4）**：BT 的 `onHalted` 清理与 Nav2 的 `haltChild`/`SKIPPED` 语义，共同指向 B22 反例的根因——guard 拒绝后残留 `request_init()` 在下一 tick 上力+Homing。这是可加到 intent 网关的守卫，但**改 intent 网关属固件/控制逻辑变更，须独立拍板**，本轮只记录不实施。
3. **Upper-arm 软件调参天花板的第三方旁证（轮 6）**：Isaac Lab 的 ADR/DR 全在软件侧，与我方「换执行器才是真杠杆」的结论一致，不构成重训依据；这降低了「再训一轮」的诱惑，是防假绿的认知加固。

## 边界与未闭环

- 十轮均为一手对照分层，**不证真机、不解除任何 BLOCKED**。
- 0x0B 零位重校、ToF 带盖、低电听感、走路非 limp 真帧、足端反力：仍需物理现场，本轮零动作。
- 线索 2 的 intent 网关守卫、线索 1 的录帧器 schema 强化若实施，属独立变更，须另行拍板 + 负对照自检 + 接门禁，不在此自动生效。
- 全部来源查证日期 2026-12-12；行为/参数以一手原文为准，二手教程仅作佐证并已标注。
