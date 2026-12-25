# 真机身体化：全感官 + 分层完全控制（2026-12-25）

> 目标：把真机当「自己的身体」感知与探索外界。先查一手资料，再落地工具，最后用实机数据划清边界。
> 结论：**全感官已通、控制面已按 API73 全量封装并分层授权；但「抬头探索外界」被坐姿→直立未闭合硬挡住，本轮不宣称可自由探索。`autonomous=false` / `ship_verdict=NOT_SHIPPABLE` 不变。**

## 1. 一手资料链（先查资料后动手）

| 来源 | 关键事实 |
|---|---|
| `duck-ipc-proto/src/lib.rs:976-983` | 连续意图 `robot.move`/`robot.head`/`robot.pose`/`robot.mouth` 为**通知**（无 id、无应答），20–50 Hz、last-writer-wins、过期失效；离散动作返回 `IntentResult` |
| `lib.rs:2977-2993` | `MoveParams{vx,vy,vyaw}` `deny_unknown_fields`，全字段必带；`HeadParams` 含 `alpha`（v60） |
| `lib.rs:998` / `main.rs:7926` | 本构建 `robot.head` 是**观测意图，不驱动头舵机**；真头动走 commissioning-only `robot.calibrationHead`，TTL 1–2000 ms，仅 policy/autonomy off + 直立 HOME + 零 twist |
| `main.rs:5920-5940` | 控制环仅在 `bringup==Ready && !driving && !in_limp_fall && !safety.fallen()` 时应用 `calibration_head` latch |
| `home_start.rs:107-165` | `ready` 需 `home_phase` + 关节全新鲜 + IMU 就绪 + 扭矩确认 + **最大关节误差 ≤5°** + **tilt ≤10°** 连续稳定样本 |
| `duck-control/src/safety.rs:74,381` | `deadman_ms=500`；意图超时即归零 twist |
| `lib.rs:1052` / `main.rs:7986` | `robot.do` 返回 `accepted` 只表示**入队**，50 Hz 控制环仍可仲裁拒绝；不得把 ACK 当完成 |
| `docs/design/autonomous.md` §1 | `robot.autonomous {active}` 是 `autod` 大脑开关，默认关；关掉即一帧零 twist |
| `lib.rs:1029` / `main.rs:8630` | `robot.relax` 断力（会瘫倒），`robot.stop` 只归零速度、**不断力**；relax 从不因姿态拒绝 |
| `main.rs:5436` | 17:15 刷入 `35dea892` 新增 `HD1910_SEATED_BRINGUP_20261225`：坐姿起身交 sitstand，不走站立 HOME |
| fanhao `HD1910-20261012-夜-IMU校准与首次迈步.md:63` | Start 第一下回 HOME、第二下模型接管；Select 卸力；D-pad 下=`sit_toggle` |
| fanhao `HD1910-20261013-官方更新与UDP手柄.md:51-55` | 手柄断连 1 s 先问「是不是已经坐着」，不是才发 `sit_toggle`；已坐时不会发（否则站起来） |

## 2. 落板工具（全部 `--selftest` 全绿）

| 工具 | 自检 | 职责 |
|---|---|---|
| `.workbuddy/evidence/_ssh_helper/md_body_explore.py` | 11/11 | 板端只读全感官采样：本体（`robot.state`+`robot.health`+`robot.policies`）、前庭（`head_imu.stream`）、深度（`tof.stream` 8×8 + 官方 nav_pad 有效掩码 + ASCII 深度图 + 近场独立字段）、视觉（`media.frame` UYVY 1280×720）、听觉（`arecord md_mic_shared` SoundSentry）。零物理写 token 自检 |
| `md_body_explore_fetch.py` | 5/5 | 主机一键：板端跑采集 → SFTP 拉回 → numpy/PIL 按 BT.601 转 UYVY→RGB PNG（含 rotate=90）→ 精简 JSON 报告；自带 `connect()/run()` 先读后取退出码 |
| `md_body_control.py`（已上板 `/usr/local/lib/md-perception-ring/`） | 20/20 | API73 分层完全控制：READ / EMERGENCY(`robot.stop`,`robot.relax` 永不门控) / EXPRESS(head,mouth,sound,look,calibrationHead) / POSTURE(init,enable,do,rest,rebootMotors) / MOTION(move,pose) / AUTONOMY(**硬拒**)。`--plan` 干跑门判定、`--commit` 执行、`--observe` 采闭环状态；参数 `deny_unknown_fields` + 包络 + 实时物理门；ACK 一律标 `ACK_ONLY` |
| `md_body_cli.py` | 4/4 | 一条命令入口：`sense` / `status` / `plan` / `commit` / `relax` / `stop` |

**以后怎么用**（`.venv-mjlab/Scripts/python.exe`）：
```bash
python .workbuddy/evidence/_ssh_helper/md_body_cli.py sense
python .workbuddy/evidence/_ssh_helper/md_body_cli.py status
python .workbuddy/evidence/_ssh_helper/md_body_cli.py plan '[{"method":"robot.init"}]' --allow-posture
python .workbuddy/evidence/_ssh_helper/md_body_cli.py commit '[...]' --allow-posture --observe 6
python .workbuddy/evidence/_ssh_helper/md_body_cli.py relax    # 紧急卸力，永不门控
```

## 3. 实机证据（2026-12-25 19:00–19:10）

### 3.1 全感官快照（`body_explore_20261225-190348.json`）
| 感官 | 实测 |
|---|---|
| 本体 | `policy=held`、`volts=7.7948 V`(74.7%)、`control_loop=49.98 Hz`、`cpu=70.56 °C`、`motors.max_c=25.0 °C`、`healthy=true` |
| 前庭 | `head_imu.stream` 30 帧、**59.70 Hz**、`accel_mean=[-8.1838,-2.8590,-4.4198]` m/s²（静止 std ≤0.002） |
| 深度 | ToF 8×8 8/8 帧，`raw_min=37 mm`，`too_close_fraction=1.0` → `FACE_NEAR_SURFACE_LT_120MM`；官方 120–4000 mm 有效掩码 `valid_count=0`（**不是传感器坏，是脸贴桌面**） |
| 视觉 | IMX219 1280×720 UYVY，转 PNG `body_explore_eye_20261225-190348.png` → **全黑**，与 ToF 贴面一致 |
| 听觉 | `md_mic_shared` 24 帧、`peak_rms=0.0265`、SoundSentry 事件 0 |

### 3.2 控制链路实测
1. `--plan [init, enable off, calibrationHead]` → 3/3 `OK`，实时 `volts=7.7906 / guard=IDLE / policy_enabled=false / tilt=11.2293°`。
2. `robot.enable {on:false}` → `accepted:true`（"disabled — returning to the home pose"）。
3. `robot.enable {on:true}`（首次，坐姿卸力态）→ `accepted:false`，reason「不能进入保持：尚未完成回 HOME，或正在卸力 / 关机」。
4. 判清错误 130 现场是**侧倒 tilt 87°**而非当前近竖直坐姿（tilt 11.23°、`gz=-1`），带 35° 自动回滚试 `robot.init` → `accepted:true`，`limp=false`、未跌倒，但 `tilt=17.44°`、`ready=false`（`max_joint_error_deg=73.23°`，膝 1.273/-1.255 rad）。
5. 坐姿策略接管例外（`main.rs:5436`）试 `robot.enable {on:true}` → `accepted:true`（"enabled — driving"），`policy=walk`，但 **tilt 恶化到 42.72°、电压跌到 7.61 V** → 立即 `robot.relax` 卸力回滚（期间自检捕获控制器漏登记 `relax`，见错误 144/145，已修为永不门控 EMERGENCY）。
6. 回滚后 `tilt=27.01°`、`policy_enabled=false`、`torque=false`、`fallen=false`；稳定后 `tilt=27.03°`、`volts=7.733 V`、`guard=IDLE`、`md_board_rejoin.py` 13/13 READY。

## 4. 硬边界与下一步

**为什么现在还不能「抬头探索」**：
- `robot.calibrationHead` 的 latch 由控制环消费，硬门是 `bringup==Ready` + 关节误差 ≤5° + tilt ≤10° 稳定样本（`main.rs:5920`, `home_start.rs:107-165`）。当前 `ready=false`（"关节实际位置尚未到 HOME"），头部 RPC 即使返回 `accepted` 也不会驱动舵机。
- 坐姿→直立的零人手路径未闭合：17:15 新固件的坐姿例外把 `walk` 策略放进了蹲姿（tilt 42.72°），必须立即卸力；`robot.init` 只上力不把膝角 ramp 到 HOME。这与用户既定「翻身和头顶地起身是两个问题」「ship_verdict=NOT_SHIPPABLE」一致。

**解锁条件（按序）**：
1. HD-1910 sitstand 定版上板 + 坐姿→直立 N≥10 稳定验证（当前在役 S4c `43e1d3ea` 只验证了直立→坐→卸力）。
2. 稳定供电后做可控电源降压实测，闭合 7.20 V / 65–70 °C 推断阈值。
3. 上述通过后，`calibrationHead` 抬头 + `head_yaw ±0.30` 扫视，用本工具逐姿态采 ToF 8×8 + 相机 PNG 建「身体视角」；`robot.move` 仅在独立物理门与 deadman 闭环验证后开放（20–50 Hz、退出零 twist + `robot.stop`）。
4. S3v9 完成后用 `md_s3v9_verdict.py` 判决，决定行走/起身策略是否具备上板资格。

## 5. 新错登记
错误 143（paramiko 大 stdout 死锁）、144（`FIELDS` 漏 `robot.relax` 致回滚失效）、145（字典重复键覆盖 EMERGENCY）、146（订阅通知名推导漏 `robot.subscribe→robot.state`），全文见 `microduck-一手查证防错规范-犯错复盘-2026-12-20.md`。
