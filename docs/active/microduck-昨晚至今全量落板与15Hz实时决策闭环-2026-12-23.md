# 昨晚至今研究产物全量落板 + 15 Hz 实时感知决策闭环（2026-12-23 19:35–19:55）

> 口径：源码事实 / 实机事实 / 判据边界分列；板 `192.168.50.216` 在线，训练后台续跑，物理门全程关闭。翻案即登记。

## 0. 结论

- **昨晚（12-22 晚）至今所有「应落板」的离线研究资产已全部落到板端常驻目录 `/usr/local/lib/md-perception-ring/`**（本轮新增 7 文件，合计 18 个部署文件 + 1 个常驻守护本体 = 19 个 `.py`），全部备份 + 板端 `py_compile` + 单测硬中止 + sha 回读 + 服务 2 轮 `ok=True` 验收。
- **补上「感知链路 → 自主决策」的速率断层**：新增常驻服务 `md-perception-intent.service`，以 **15 Hz** 直连 `/run/tofd/tof.sock` 订阅 `tof.stream`，复用 v3 帧解析 + OpenLoong 逐帧完整性闸门 + 决策桥 `gate_ok/CAP/刹车`，板端实测 **14.95–15.29 Hz**（45–46 帧/3 s，`age_s≈0.0002 s` 远低于 `TOF_MAX_AGE_S=0.25`）。默认 `--plan-only`，零 `/run/robotd.sock` 写。
- **仍未打通的是「决策 → 物理执行」**：`gate_ok` 4 条原因全关（`autonomous=false / fallen_unknown_or_true / pad_driving / head_imu_MOUNT_uncalibrated`），物理门禁开；`ship_verdict=NOT_SHIPPABLE` 不变。
- **MOUNT 两姿态标定取得一手反证**：`policy_enabled=true`（walk 模式）下 `robot.head` 被策略覆盖，关节目标完全不动（3 姿态均为 `neck_pitch=0.3359 / head_pitch=0.4234`），故未取得正交姿态、**不伪造 MOUNT、不刷板**。

## 1. 全量对账（12-22 晚 → 12-23）

| 类别 | 产物 | 状态 |
|---|---|---|
| 已上板（前序） | control.69 三件套 `robotd f0a67a03` / `robotctl 303c3437` / `autod f7457026`；`autod.service` 去两禁止参数；感知环 v3 + 逐帧闸门 + 决策桥 + L1/L2/L3 + nav ONNX + head exit guard + ToF floor model + auto bringup + 坐后倒探针（11 文件） | ✅ 运行进程 sha 回读 / 常驻 `ok=True` |
| **本轮新上板（7 文件）** | `md_realtime_intent_consumer.py` `1fdc8087`、`md_workbuddy_gateway.py` `ee86ea3b`、`md_imu_mount_calib.py` `1d215261`、`md_head_imu_mount_adapt.py` `81b0935e`、`md_head_imu_mount_cal.py` `64eff2b4`、`md_policy_swap_guard.py` `bd0de206`、`md_head_imu_pose_probe.py` `e1587822` | ✅ 备份 `backup-20261223-194042` / `194225` / `195009`，板端 46/46 自检，最终 PID 90003 |
| **本轮新增常驻服务** | `md-perception-intent.service` `c42243b0`，`ExecStart=... md_realtime_intent_consumer.py --hz 15 --plan-only --json` | ✅ `active` + `enabled`，PID 83787，禁止 `--emit/--approve` 断言 |
| 不上板（host 离线工具） | `md_static_hold_scan.py`、`md_reward_prereqs.py`（依赖 mujoco 3.7，板端无）、`b-65d-hd1910-rough-20261223/extras/md_training_extras.py`（训练侧，默认 `profile="off"`） | 合理边界 |
| 条件未满足 / 继续研究 | ① head_imu MOUNT 两姿态解算与刷板 ② 坐后倒 v3 真机探针 ③ 起身 N≥10 保持统计 ④ HD-1910 定版 `sitstand` ONNX 换装（当前仍 XL330 `65d-8303fc`）⑤ L2/L3 真权重与上层导航真权重 ⑥ `posture.rs` 阈值重标 ⑦ `goal_raw` 固件刷板 | 见 §4 |

## 2. 15 Hz 实时感知→决策消费链（本轮核心落地）

- **设计**：只做时钟/连接/调度，不重写采集或决策逻辑——直接复用 `md_perception_ring_v3.tof_frame / tof_zones / tof_metrics / TOF_FRAME_SCHEMA`、`md_frame_completeness.validate_frame`、`md_perception_decision_bridge.normalize_robot_state / decide`、`md_head_exit_guard.head_zero_frame`。
- **护栏**：默认 `--plan-only`（绝不写 `/run/robotd.sock`）；`--emit` 必须同时 `--approve` 且 `gate_ok=True` 且仅官方 notify 白名单方法；`atexit` 仅在曾发过 head 命令时归零；帧缺失/残缺/陈旧一律零命令。
- **本地自检 13/13**；板端实测证据 `.workbuddy/evidence/realtime_consumer_board_20261223.json`：`frames=46, elapsed_s=3.009, hz=15.29, emit_mode=plan_only`，末帧 `verdict=GATE_BLOCKED`、`tof_reason=tof_no_valid_cells`、`age_s=0.000260 s`、`rpc_frames=[robot.move{0,0,0}, robot.mouth{open:0}]`。安装后常驻 journal 同口径（`seq=65451`, `age_s=0.000243 s`, `emit=plan_only`）。
- **与 5 s 常驻环的分工**：`md-perception-ring.service` 负责摄像头/ToF/头 IMU/麦克风全硬件证据采集与落盘；`md-perception-intent.service` 负责 15 Hz 实时 ToF 决策。两者并行，互不抢 `/run/tofd/tof.sock`。
- **重要一手**：control.69 上 `robot.state` 返回 `-32601 unknown method`，`normalize_robot_state` 只能从 `robot.policies` / `robot.mode` 取到 `policy_enabled/homed`，拿不到 `safety.fallen` 与 `move.source` ⇒ `fallen_unknown_or_true` 与 `pad_driving` 是**未知而 fail-closed**，不是实测跌倒/手柄驾驶。不开 `autonomous` 就不会绕过。

## 3. MOUNT 两姿态探针：一手反证，不伪造

- 新增 `_ssh_helper/md_head_imu_pose_probe.py`（已上板）：受控发 3 组 `robot.head`（HOME / 归零 / 低头 1.0 rad），每姿态采 45 帧 `head_imu.stream` + 关节位置 + `home_start_guard.tilt_deg`，`tilt>10°` 或 `home_recovery=true` 立即中止，`finally` 恢复原头姿。
- **实机事实**（`.workbuddy/evidence/head_imu_pose_probe_20261223.json`）：`ok=true`，三姿态 `n_frames=45`、`|a|=9.9437–9.9447`，但 `joints` 三次完全相同（`neck_pitch=0.33594 / head_pitch=0.42338`），`accel_mean` 三次相同（`[-3.750, -9.209, -0.014]`），`tilt 5.085° → 5.066° → 5.085°`，`home_recovery=false`。
- **一手定位**：control.69 `robotd/src/intents.rs:383-398` `set_head_at` 确实写 `head` intent，但 `main.rs` 在 `policy_enabled=true`（`mode=walk`）下由策略占用头颈关节，`robot.head` 被覆盖。故本板 MOUNT 标定必须先在 `policy_enabled=false` 的 HOME 保持态完成，且需补本板运动学正解参考姿态（HOME 头低垂 43.5°，不能直接套 `calibrate()` 的「水平 + 90° 点头」两正交假设）。
- **结论**：不伪造两姿态样本、不改 `head_imu.rs:128 MOUNT`、不刷板；探针与标定链工具已上板供下一窗口使用。

## 4. 继续研究（全自动，条件满足即推进）

1. **HD-1910 65D sitstand 重训**：后台 `3950/17600`（19:37 读数），ETA ~8 h；定版后按 `md_policy_swap_guard.py` 换装并做三轴 gate。
2. **MOUNT 闭合路径**：在 `policy_enabled=false` 窗口做受控头姿扫描，先建立本板 head 关节→重力参考正解，再解 `q_delta` 并乘当前 `MOUNT=[0.5,0.5,-0.5,-0.5]`，WSL 交叉编译刷板后验帧。
3. **感知驱动自主决策的物理门**：需先满足 `autonomous=on` 前置（三轴 gate + 定版策略 + 站立保持 + MOUNT 标定）；开启前 `md-perception-intent.service` 保持 `--plan-only`。
4. **坐后倒 v3 / 起身 N≥10 / 上层导航真权重 / `posture.rs` 阈值重标**：按作业单等待定版策略与受控物理流程。

## 5. 验收汇总

- 板端 6 服务全 `active`：`robotd autod tofd mediad md-perception-ring md-perception-intent`；`robotctl autonomous` = `the duck on its own is off`。
- 一键全链自检 `md_board_online_flash_all.py --selftest` **19/19 ALL_PASS**；板端资产部署器 `md_perception_board_deploy.py --selftest` **46/46 ALL_PASS**；实时消费链服务部署器 `md_realtime_consumer_service.py --selftest` PASS。
- `ship_verdict = NOT_SHIPPABLE` 不变；训练后台不中断。
