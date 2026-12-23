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

## 6. 20:0x–20:50 续：HOME 运动学正解 + `robot.calibrationHead` + 五姿态双参考 MOUNT 闭合 + 证据绑定决策门

> 本节翻案并闭合 §3/§4.2 的「MOUNT 未标定、不刷板」：§3 的 `policy_enabled=true` 下 `robot.head` 不驱动头颈舵机仍是**一手事实**；但其边界是 walk 态策略占用，而非 control.69 无法驱动头姿。按用户「l.69 无 RPC 可驱动第二姿态，加一个行不行」「HOME 态补本运动学正解，把 MOUNT 标定补上板」，在 HOME 保持态新增 commissioning-only 窄口并实机闭合。

### 6.1 本板头链运动学正解与 fanhao 一手方法
- 一手依据：`fanhao375/microduck-replica` `docs/HD1910-20261012-夜-IMU校准与首次迈步.md` §4.4/§4.5/§4.6（站 HOME 采 15 关节角 → MJCF STAND 脚平参考算「应有倾斜」→ 真机减应有得偏差 → `M′=C⊗M`；站立判据 ≤5°；摔过/碰动后同站姿读数可差 3.4°）。
- control.69 `kinematics/src/head.rs` + alpha `robot_walk.xml` 头链给出纯 Python FK；板端 15 关节头关节为 `5:9`（`neck_pitch, head_pitch, head_yaw, head_roll`），mouth 在索引 9。工具 `md_home_mount_calib.py`（FK + MuJoCo 交叉验证 + 单姿态最小旋转解算，9/9 自检）。
- 双参考重力：脚平几何重力 `geometric_gravity_trunk()` 与已校准 ID200 躯干 IMU `safety.gravity`；本板 ID200 相对脚平几何竖直约 4.05° 横向偏差 ⇒ 不能只用单点几何解算盲刷。单姿态下绕世界竖直轴 yaw **不可观**（22° yaw 差对 Wahba 打分仅 ~0.006），显式 `yaw_observable=false`、按最小旋转保留当前 yaw。

### 6.2 新增 `robot.calibrationHead` commissioning-only 窄口 RPC
- 协议 `duck-ipc-proto/src/lib.rs`：`ROBOT_CALIBRATION_HEAD = "robot.calibrationHead"`、`CalibrationHeadParams{neck_pitch,head_pitch,head_yaw,head_roll,ttl_ms:Option<u64>}`；备份 `lib.rs.bak-calibhead`。
- 主循环 `robotd/src/main.rs`（备份 `main.rs.bak-calibhead`）：仅 Feetech、policy/autonomy off、零 move twist、upright HOME、`held` 且 TTL 未过期时覆盖 `targets[5..9]`；角度 clamp `(1.1,1.1,1.4,0.31)`，TTL `1..=2000 ms`；到点自动回 HOME 测姿。同时移除遮蔽 head clamp 的重复 `proto::Call::RobotHead(p) =>` arm。
- 实机验证：头俯仰 `0.4357→0.7777 rad`、yaw `0→0.2961 rad`，TTL 到点自动回 HOME；五姿态 5/5 静态窗 `policy=held`、零 fallen、全部 RPC accepted。采数 `md_calib_head_multipose.py`（TTL 刷新线程贯穿 settle+采样，退出前恢复 HOME）。

### 6.3 错误 97 与最终 MOUNT 数值
- **错误 97**：`md_geom_mount_solve.py` 初版把刷前 official `MOUNT=[0.5,0.5,-0.5,-0.5]` 当在役基准，解出 `GEOM_3p27` 反向偏 ~87.4697°。修复 `active_mount_from_source()` 直接读本板 `head_imu.rs` 在役 MOUNT、`--current-mount auto`、补传感器系回代与负对照（4/4 自检）。
- 单姿态几何解 `[0.738262,-0.166883,-0.617376,-0.214397]` 经 6 窗静态实测劣于 `IMU_BASED [0.749199,-0.148117,-0.604175,-0.227453]`（mean vs geom 7.2375°/vs imu 4.8692° vs 4.0176°/1.7949°），先回退再上多姿态。
- **最终五姿态双参考收敛（fanhao ≤5° 判据）**：`MOUNT = [0.761953, -0.119995, -0.590199, -0.238105]`，`yaw_observable=false`。独立五姿态复验（固定采集态基准）：最终 MOUNT 最大残差 `geom 4.7738° / imu 4.8341°`、均值 `3.40°/3.38°`，旧值 `6.3677°/7.4144°`、官方值约 `89°`；`geom_vs_imu_mount_deg=1.0099`。证据 `calib_head_multipose_board_20261223.json`、`calib_head_solve_20261223.json`、`calib_head_verify_board_20261223.json`。
- 刷板并回读：ARM ELF `robotd` `aec7eb716a56b64453e150c425477fb86b4ca0db2757fdc7c2368da51309434d`（`9000960 B`），PID `135305`，`/proc/135305/exe` 与 `/opt/robot/fanhao/robotd` sha 一致；旧 `f0a67a03`、`c168f3ec`、`8d0d1bbe` 作废。

### 6.4 证据绑定 MOUNT 闸门 + 决策门接入
- `md_mount_calibration_gate.py`（本地 7/7、板端无源码树 6/6）绑定 `exe_sha/disk_sha/pid_start`、`residual_vs_imu_deg<=5`、`residual_vs_geom_deg`、`yaw_observable=false`；robotd 重启或 sha 不匹配即拒绝宣布 `mount_calibrated=true`。证据 `mount_calibration_board_20261223.json` 已安装 `/usr/local/lib/md-perception-ring/mount_calibration.json`，板端 `--check --json` `ok=true`、`3.3847°/3.3988°`、`exe_sha=aec7eb71…`。
- `md-perception-intent.service` 改为 `ExecStart=/bin/sh -c 'cd /usr/local/lib/md-perception-ring && if /usr/bin/python3 md_mount_calibration_gate.py --check >/dev/null 2>&1; then exec ... md_realtime_intent_consumer.py --hz 15 --plan-only --mount-calibrated --json; else exec ... --hz 15 --plan-only --json; fi'`（unit sha `7284504b32ccd68a`，备份 `.bak-20261223-204509/204612`）。`md_realtime_consumer_service.py` 加固：闸门口断言、显式 `systemctl restart`、日志匹配 `sh[pid]`。
- 重启后 journal（PID 154250，20:46:38）：`verdict=GATE_BLOCKED`、`reasons=["autonomous=false","fallen_unknown_or_true","pad_driving"]`、`emit=plan_only`、`rpc_frames=[robot.move{0,0,0}, robot.mouth{open:0}]`——`head_imu_MOUNT_uncalibrated` 已消除，物理门仍全关。

### 6.5 全量落板与验收
- `md_perception_board_deploy.py` 纳入 5 个新脚本（`md_mount_calibration_gate 188851cd`、`md_calib_head_multipose e45b6c4b`、`md_calib_head_solve 4deeebdb`、`md_geom_mount_solve c0a353a0`、`md_mount_multipose_eval 453447e4`，共 25 文件）并同步 `md_home_mount_calib.py 840c1e94`；本地自检 **62/62**，板端编译+单测硬中止、备份 `backup-20261223-204350`、原子替换、sha 全量回读、`RING_DAEMON` 2 轮 `ok=True cam=1/1 imu=2/2 tof=5/5 mic=ON errors=[]`。
- `md_board_online_flash_all.py` / `md_board_online_runbook.py` 终版 ELF 期望值更新为 `aec7eb71 / 9000960 B`，新增 3 项部署自检；离线全链 **`ALL_PASS 22/22`**。`run_full_validation.sh` 在 `[0] 连板+预检` 因 `BAT_V=6.69<7.0` 正确中止（充电护栏，非工具失败）。
- 板端 7 服务全 `active`（`robotd autod tofd mediad padd md-perception-ring md-perception-intent`），`robotctl autonomous` = `the duck on its own is off`。
- 后台 HD-1910 65D sitstand 训练未中断，`model_5750.pt` / 17600（20:43 落盘）。
- **边界不变**：`ship_verdict=NOT_SHIPPABLE`；`yaw_observable=false`；物理自主执行门未开；坐后倒 v3、起身 N≥10、HD-1910 定版 sitstand ONNX、L2/L3 与上层导航真权重、`posture.rs` 阈值重标仍未闭合。
