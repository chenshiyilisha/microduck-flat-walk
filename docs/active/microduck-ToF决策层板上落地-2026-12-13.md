# ToF 决策层板上落地（proximity）— 2026-12-13

> 全部结论带一手依据与查证日期；工程初值明确标注；物理动作/未验证项标边界。
> 用户"上吧"授权写固件+刷机，并选"分档先软件层"。本轮只落地**决策层**，零物理驱动。

## 1. 结论先行

ToF 在 12-13 18:4x 重插排线后恢复（见 `microduck-ToF失效根因一手诊断-2026-12-13.md` §4c），
但此前**决策层无消费者**：`tofd` 广播 `tof.stream`，板上唯一 in-daemon 消费者是 theremin
（乐器，默认关），官方 `docs/design/architecture.md:88` 明言 "publishes and nobody else reads"。

本轮在 robotd 新增 `proximity` 决策层模块并**编译、刷机、配置、真机验证闭环**：
- 板上活消费者订阅 `tof.stream` → freshness gating → 避障/跟随决策 → `robot.state.proximity`
  状态字段 + AVOID 边沿 `robot.sound(Alarm)` 纯软件反馈。
- 真机证据：`robot.state` **20/20 帧**带 proximity 决策（`follow`, `fresh=true`, `range_m=0.565`,
  `zones=9`），journal 证订阅 `sensor=VL53L5CX hz=15`。重插修好的 ToF 现在被决策层真正消费。
- **决策 ≠ 执行**：`head_follow_allowed`/`drive_allowed` 能力位固件写死 `false`；torque off /
  零位未本机校准 / 未站立的物理门独立最高。本轮零 intent、零 torque、零舵机写、零物理动作。

## 2. 一手架构调查（改固件前，全部带 文件:行号）

同源源码树（= 板上 dc4594bf 固件来源）：`control48-full/Microduck-kissqy-…/microduck-hd1910/firmware`，
改前 main.rs sha `6b6b2aa8…`、intents.rs `ecf2313d…`（本轮已核对一致）。

- **ToF 帧**：`TofFrame{seq,at_us,t_ns,rows,cols,distance_mm,status}`（`duck-ipc-proto/src/lib.rs:4839-4854`）；
  `TofStreamResult{accepted,sensor,unavailable,rows,cols,hz}`（`:4811-4825`）；status 5/9=有效、255=无目标
  （`tof/src/lib.rs:84-86`）。
- **消费链现状**：真正订阅 tof.stream 的只有 theremin（`robotd/src/theremin.rs:234-277`，乐器默认关）、
  robotctl monitor（显示）、脚本层；**决策层消费者：无**。
- **多订阅者**：tofd 用 `tokio::sync::broadcast`（`tof/src/main.rs:206,610`）——新增 proximity 订阅
  与 theremin 并存，互不拖慢。
- **复用原语**：`kinematics::hand::Tracker`（`kinematics/src/hand.rs:109-154`）已是"正前方最近目标"
  追踪器（flicker 桥接、低百分位鲁棒距离、`Closness` 0远1近），theremin 已用；proximity 直接复用，
  不重造。
- **物理门**：唯一写句柄在 `Safety`（`duck-control/src/safety.rs:148,374-464`）；驱动双腿需
  `enabled && bringup==Ready && controller && imu_warm && !powered_off`（`main.rs:3652`）+ deadman 500ms。
- **安全插入点**：主循环 `intents.snapshot()` 后到 `controller.step()` 前有只读位置（`main.rs:2561-3757`），
  可算决策不碰写句柄。
- **纯软件反馈先例**：`robot.sound(SoundTag)` 只入 intent 槽播声音、不驱动舵机（`main.rs:5883-5894`）；
  `robot.look` 经 `intents.set_head()` 只写 4 个头关节（`main.rs:5738-5748`）。
- **官方行为语义**：`docs/ideas/autonomous_behavior.md:17` "ToF obstacle avoidance with freshness
  gating"、`:51` "Follow-the-leader — ToF handles the duck directly ahead"（完整跟随需第二只鸭，
  本轮只做决策）。
- **`autonomous.rs` 全树不存在**（`find` 一手确认）——官方 parity §03 最大 gap 真实。

## 3. 实现（严格守物理门）

新增 `robotd/src/proximity.rs`（sha `59a12f76…`）：
- `Proximity::spawn()` 命名线程 `proximity-tof-reader` 订阅 tof.stream（复用 theremin 骨架）；
  `ArcSwapOption<Frame>` 原子槽；断线 2s 退避重连。
- `decide(hand, fresh, cfg)` 纯函数（无 I/O/时钟/硬件，可单测）：freshness gate 失效或 zones 不足
  或距离非法 → `Hold`（**不假绿**）；`range<avoid_m` → `Avoid`；`avoid..follow` → `Follow`；否则 `Idle`。
- `Config{enabled（默认false）,avoid_m,follow_m,min_zones,sound_on_avoid}`。
- `Decision{action,range_m,zones,held,fresh}`。

接入：
- `duck-ipc-proto/src/lib.rs`：新增 `ProximityState`（additive、顶层无 deny_unknown_fields）+ `RobotState.proximity`
  字段（`Option`，skip if none）。
- `robotd-params/src/lib.rs`：新增 `ProximityParams`（`deny_unknown_fields`，加 `[proximity]` 段必须字段一致）。
- `robotd/src/main.rs`：State 加 `proximity_ready`；spawn（enabled 时）；主循环 tick 算决策、填 state、
  AVOID 边沿入 `SoundParams{tag:Alarm}`（15Hz 流不会每帧播）；`head_follow/drive` 能力位恒 false。
- `robotd/src/raw_stream.rs` 测试快照补 `proximity: None`。

## 4. 编译坑（查一手，不推演）

首次用 `cargo build --release --target aarch64` 链接失败：
`rust-lld: error: --fix-cortex-a53-843419 is only supported on AArch64`。
一手查证（rust-skills 交叉编译文档，查证 2026-12-13）：Rust 1.99.1（本机版本）在 x86_64 host 上
交叉编译 aarch64 默认用 host `cc`，rustc 注入该 AArch64 flag 被 host linker 拒绝；Rust 1.98+ 引入
（rust-lang/rust#155453），cargo-zigbuild 0.23+ 会过滤。项目一手正确做法（历史文档 + `.cargo/config.toml`）：
`cargo board`（= `cargo zigbuild --release --target aarch64-unknown-linux-gnu.2.31`，真 zig 0.17.1）。
改用 `cargo board --bin robotd` 编译成功，产物 sha `17c83802…`、7100736B、ELF aarch64（class2/machine183）。

## 5. 受控刷机与配置（带回滚）

- 备份：`/home/radxa/microduck-proximity-backup-20261213/`，活体固件 sha `dc4594bf…`，
  3 目录（fanhao/feetech-ft5-r5/etc-robot-feetech-ft5）全 BACKED_UP + tar_rc=0。
- verify（不写）：`PRECHECK_OK`——备份完整 + new sha 匹配 + ELF aarch64 + **四套标记全在**
  （F02 低电 wake-greet proximity，零回归）。
- flash：`FLASH_OK`——installed sha `17c83802…`，RPC healthy=true、control_loop 50.69Hz、
  bus errors=0、imu ready、battery 67%/7.67V。回滚点保留。
- 配置：一手 cmdline + systemd drop-in（`zzzz-r17-0151.conf`）双证 robotd 读
  `/etc/robot/feetech-ft5/robotd.toml`（历史双写坑）；加 `[proximity] enabled=true` + 工程初值阈值，
  原配置备份 `.bak-proximity-20261213`（sha `3adeaee3…`）。重启 robotd 后 healthy 50.69Hz/errors0。

## 6. 真机验证（决定性）

板级只读脚本 `md_proximity_verify_board.py` 订阅 robot.state 抓 20 帧：
- `frames_with_proximity=20/20`、`subscribe_error=None`；
- `action_histogram={follow:20}`、`last_proximity={action:follow,fresh:true,range_m:0.565,zones:9}`；
- journal：`robotd::proximity: proximity: subscribed to depth stream sensor=VL53L5CX unavailable=None hz=15`。
证据 `proximity-state-verify-20261213.json`。离线自洽判定器 `md_proximity_layer_evidence_judge.py`
自检 6/6（5 负对照：物理位泄漏/0帧/帧数篡改/非法action/follow无距离必红）、真判
`PROXIMITY_LAYER_EVIDENCE_OK consistent=true`，证据 `proximity-layer-evidence-20261213.json`。

## 7. sha 锚点同步（改共用源码的硬规则）

改 main.rs（`6b6b2aa8…`→`8bf5662d…`）与 proto lib.rs（IPC 锚 `74479b7c…`→`44bbc8e2…`）触发 6 判据：
low_battery_warn / wake_greet / feature_candidate_audit / startup_envelope / thermal_guard 的
`EXPECT_MAIN_SHA`，以及 imu_frozen_warn 的 `EXPECT_IPC_SHA`。全部同步 expect 到新值，
**历史 evidence 的 note 不回写**（保留当时 sha 叙述）。5 判据自检恢复全绿、IMU 判据恢复
`IMU_FROZEN_PREP_OK`。

## 8. 诚实边界

- 本轮是**决策层**：读深度、产决策、上报状态；**不含执行层**——不驱动头、不驱动腿、不上力、不发 move。
- `head_follow_allowed`/`drive_allowed` 恒 false；下一档（头部跟随/双腿驱动）需用户到场 +
  零位本机重校 + 站立 + torque on，且 drive 还要显式开关 + 急停 + 低速，单独拍板。
- 阈值 `avoid_m=0.20`/`follow_m=0.60`/`fresh_ms=500` 为**工程初值，非一手定值**，须现场标定。
- 真实"避障成功/跟随成功"的行为效果未验证（无物理驱动）；20 帧决策证据只证决策层在跑且自洽。
- `robot.state.proximity` 是 additive 字段，旧客户端忽略；通知形状与既有 state 流一致。
- `ship_verdict = NOT_SHIPPABLE` 不变。
