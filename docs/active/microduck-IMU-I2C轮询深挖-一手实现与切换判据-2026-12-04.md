# IMU 走 I²C 轮询：一手实现深挖与切换判据（2026-12-04）

> 前情：`microduck-HAT源码深挖-未启用功能盘点-2026-12-04.md` 发现 IMU INT1 虽接到 `IO_22`，
> control.48 源码树里 `IO_22 / gpio22 / imu_int / drdy` 零命中，据此判断「数据走 I²C 轮询」。
> 本文把那条推断落到**一手源码字节**上，并给出可执行的切换前置判据。
>
> **证据等级**：本文是 `SOURCE_FIRSTHAND`（源码实读）+ `BOARD_UNVERIFIED`（板上固件版本与
> `[trunk_imu]` 实际配置未知）。源码有能力 ≠ 板上已启用；真机采样与 gate 行为仍为
> `INCONCLUSIVE_LIVE`。`ship_verdict` 保持 `NOT_SHIPPABLE`。

## 1. 一手来源与补齐动作

本地 `.upstream/control48-source-20261202/tree.json` 的根 sha 是
`0791fcd44f71c705dc8bb0fbcde405593b52d19b`，仓库是 **`kissqy/Microduck-kissqy`**（不是
fanhao375/microduck-replica；先前按 fanhao 分支名拉取得到 404，已纠正）。

裁剪树原先只有 10 个 `.rs`，缺了这次要害的 4 个文件。已按该 commit 从 GitHub raw 取回并
原路径归档（未改任何字节）：

| 文件 | 作用 | 大小 |
|---|---|---|
| `robotd/src/trunk_imu_i2c.rs` | reader 线程 / 两颗芯片状态机 / i2c-dev | 89,178 B |
| `robotd/src/trunk_imu_raw_log.rs` | BNO 原始报告日志 | 18,204 B |
| `duck-control/src/trunk_imu.rs` | `HostImuGate` / `HostImu` 契约 | 19,599 B |
| `duck-control/src/lsm6dsv16x.rs` | `BRING_UP` / FIFO 解码 | 27,738 B |

sha256 与解析结果落在 `.workbuddy/evidence/imu-i2c-20261204/imu-i2c-audit.json`。

## 2. 架构：控制线程不碰 I²C

`robotd/src/main.rs:1338` 在启动控制线程前调用 `trunk_imu_i2c::spawn_for(&params.trunk_imu)`：

- 返回 `None` ⇒ 走总线 IMU（ID 200），`main.rs:1354` 的日志是
  `trunk IMU is a module on I2C; ID 200 is not read` 只在 module 源出现。
- module 源由**独立线程独占** i2c-dev 文件（`flock` + `I2C_SLAVE` / `I2C_RDWR`），
  Linux only；非 Linux 只跑状态机并报「没有设备可开」。
- 线程与 `HostImu` 之间只有 `ArcSwapOption<HostImuSample>` 加 `AtomicU8/U32/U64`：
  `fn latest()` 是一次 `sample.load()`，**没有 `.lock()`**。注释写得很直白：
  「a slow, wedged or absent sensor shows up as an old sample」，即 I²C 卡住不会阻塞 50 Hz 控制环，
  而是变成旧样本被 gate 拒掉。

这与 `imu-displace`（ICM-42670-P）那条线不同：那份文档的 `ExternalImuIo` 仍是**同步读**，
每 tick 约 1 ms，且 `robotd` 侧当时根本没接线（`IMU-MODULE.md:80-91`）。
control.48 的 module 源是已接进运行时的版本。

## 3. LSM6DSV16X 轮询的确切参数（全部源码实读）

`trunk_imu_i2c.rs` 的常量：

| 量 | 值 | 出处/含义 |
|---|---|---|
| `LSM6DSV16X_POLL` | **4 ms** | 空 FIFO 时的轮询间隔；注释为 120 Hz 采样周期的一半 |
| `LSM6DSV16X_POR_POLL` | 5 ms | 等 software reset 完成 |
| `LSM6DSV16X_WORDS_PER_STEP` | 32 | 一步最多读的 FIFO word 数 |
| `LSM6DSV16X_BACKLOG_WORDS` | 48 | 超 16 个样本（约 133 ms）判为历史，flush + 新 epoch |
| `LSM6DSV16X_STALL` | **1 s** | 一秒无新样本 ⇒ 设备故障，关设备退避重开 |
| `IO_FAILURE_LIMIT` | 5 | 连续 5 次传输失败才算 device fault；少量失败只计数 |
| `TIMING.retry_min/max` | 500 ms → 10 s | 设备重开翻倍退避 |

`stream()` 的关键语义：**只有读到 FIFO 头（没有积压）时才发布，且只发布最新一帧**。
源码注释：从 backlog 里读出来的 word 是「测在先、读在后」，拿当前时刻给它盖时间戳会把旧姿态
冒充成当前姿态。FIFO `lost_data` ⇒ 重新 bring-up；积压 > 48 words ⇒ flush（bypass→stream）并
开新 epoch。

`lsm6dsv16x.rs` 的 `BRING_UP` 不是自创配置，是照搬总线板固件 `imu.c`（commit `6996f32`）
逐条 ST 调用解出的寄存器操作：

- `WHO_AM_I(0x0F)` 必须读到 `ID=0x70`；
- `FUNC_CFG_ACCESS.SW_POR(0x04)` 软复位，30 ms 后轮询清除，100 ms 超时；
- `BDU=1`、`IF_INC=1`（自动增址，所以一个 7-byte FIFO word 可一次读出）；
- 加速度 ±4 g、陀螺 ±500 dps（解码端按此换算）；
- XL/GY/SFLP 全部 120 Hz：XF_CTRL1/2=0x06，`SFLP_ODR(0x5E)` bits 5:3=0x18，
  `EMB_FUNC_FIFO_EN_A` 只开 `SFLP_GAME_FIFO_EN`；
- `FIFO_CTRL4` 进 STREAM 模式，末尾逐项回读校验；
- **不写任何掉电持久内容**，也没有陀螺零偏标定（与 `imu.c:115` 一致）。

## 4. 与总线板完全同构的放行判据

`duck-control/src/trunk_imu.rs:178-185`：

```text
HOST_IMU_MAX_AGE = 50 ms     # 与 Feetech ImuSample::is_fresh 同一上限
HOST_IMU_SETTLE  = 1 s       # 新 epoch 后融合未稳，一律不放行
HOST_IMU_REPEATS = 3         # 连续 3 次重复序号，第 4 次判 frozen
```

`HostImuGate::check` 顺序：无样本 → epoch 变化则清 repeat run → 序号重复计数 →
age > 50 ms → epoch 未满 1 s → 放行。**所有拒绝文本都以 `Feetech IMU not ready or stale`
开头**，控制环和 console 不需要为两个源写两套匹配。

`HostImuSample.received_at` 取的是「姿态与角速度里较旧的那个」的时间，所以新四元数不能带着旧
陀螺越过 gate。`sequence` 每个新姿态 +1，`epoch` 在设备重开/芯片自复位/FIFO 丢数时 +1。

## 5. 落到我们这块板：三个必须先解决的坑

### 5.1 默认配置指向的 I²C 总线不是板载 IMU 所在的总线

`deploy/robotd.toml:42-66`：

- `# source = "bus"`（默认仍是总线 ID 200）
- `# i2c_device = "/dev/i2c-4"`、`# i2c_address = 0x4B`

而我们的 HAT D1 板载 LSM6DSV16X 在 **I²C3 = `/dev/i2c-3` @ 0x6A**（KiCad D1 一手 + 本机
`i2cdetect -y 3` 实读）。`/dev/i2c-4` 是 40 针 27/28 脚的 i2c4 overlay，不是 J6 改焊 R16/R17
（后者切的是 J6 到 ID 总线，不改变 U12 接线）。

🔴 **本轮补漏订正**：上一版把 0x6A 当成「板载躯干 IMU」并建议直接 `i2c_address=0x6A`，
这是错的。fanhao 一手安装文档 `IMU-MODULE.md` 明写：D1 的 0x6A 是**头部 IMU**，
躯干模块在 D1 上**必须用 0x6B**（SA0 接高）；J5 上只有一颗 0x6B 时安装脚本还拒绝自动装，
因为 R30 没焊好时头部 IMU 也可能落到 0x6B。头部 IMU 跟躯干一起倾斜，
`verify-imu` 的姿态判据拦不住这种错认。⇒ **0x6A 的角色是 `UNVERIFIED_HEAD_OR_TRUNK`，
禁止直接当躯干源**；物理确认前按 `BLOCKED_HEAD_IMU_AMBIGUITY` 处理。

⇒ 只写 `source = "lsm6dsv16x"` 而不覆盖 device/address，等于让 reader 去 0x4B 找一个
BNO08x，结果必然 WHO_AM_I 不符，反复重开。源码注释也明写 LSM 必须显式设 `i2c_address`，
否则 robotd 拒绝默认值。

### 5.2 I²C3 与 ToF 共总线，故障域又合回来了

I²C3 上同时有 `0x18`(aic3104 codec)、`0x6A`(IMU)、`0x29`(ToF)。2026-12-03 的 ToF 接线
事故已经实证：错误接线会把整条 I²C3 拉死，`i2cdetect` 全地址假 ACK、IMU 读数归零；拔线即恢复。

I²C 轮询方案的卖点之一是「IMU 挂了不再让整笔 sync_read 作废」，但若把 module 源挂在 I²C3，
ToF 拉死总线就会直接变成姿态丢失——**故障域从舵机总线挪到了 I²C3，并没有真正分开**。
上机前必须确认 ToF 模块供电/接线稳定。

🔴 **本轮补漏订正**：上一版说「不能把 IMU 挪到 i2c4」只对**板载 U12**成立（HAT 原理图
`sensors.kicad_sch` 里 U12 的 SDA/SCL 固定接 `IO_02/IO_03`，即 I²C3；改焊 R16/R17 只是把
J6 排针切到 ID 总线）。对**外接躯干模块**并非如此：fanhao 一手建议在 40 针 27/28 脚走
`/dev/i2c-4`（开 `i2c4-m0` overlay，V112 换引导卡要改 `extlinux.conf` 而不是
`armbianEnv.txt`），并把 ToF 改到 i2c4（`tofd --bus /dev/i2c-4`）。我们的 ToF 已焊在 J5，
要隔离就得重新走线，不是改配置能解决。

### 5.3 mount 必须按源分别标定，且 LSM 默认值明确是「未知」

`trunk_imu.rs:51-59`：

- Bus 默认 `SflpDecoder::DEFAULT_MOUNT`；
- BNO08x 默认 `[0.5,0.5,0.5,0.5]`（有实机 trial 依据，但仍是默认）；
- **LSM6DSV16X 默认 `[1,0,0,0]`，源码原话是 "Identity says 'unknown' honestly"**。

我们已写入的 `imu_mount_quat = [0.6171,-0.5952,0.3317,-0.3935]` 属于 **bus 源**，
不能搬给 LSM。module 源必须重新走 `robotd bus verify-imu --confirmed` 的**两段式**：
站立残余倾角 ≤ **5°**（回显 `residual_tilt_deg`），再在 **20 s** 内低头 **15–30°** 并保持；
低头量从站立读数算起须 ≥ 12°，重力变化朝 +x 且偏离正前 ≤ 20°，连续 **5 帧**一致才写，
反向连续 5 帧拒绝，中途方向变了重新计数。远端命令给 30 s、控制台面板给 35 s。源码里
bus 源是「一次性 --confirmed」，module 源低头那条是强制的。

🔴 **上机现实限制（一手实施记录）**：`verify-imu` 只能在调试模式做，而调试模式一启动就**卸力**；
手扶软鸭子读到过 15.2° 倾角，做不到 5°。必须用垫块/支架支撑，或先把鸭子摆到 HOME 再确认。
另外 module 源要求 robotd 所在单元有 `DeviceAllow=char-i2c rw`，且不能有别的服务
（servo-web 的 `imu_i2c.py`）占着同一把 `flock`。

## 6. 离线工具与判据固化

新工具 `.workbuddy/scripts/microduck-imu-i2c/md_imu_i2c_audit.py`：

- 逐字节解析上述 5 个文件（含 sha256），不把推断硬编码成 PASS；
- 判据：`source_firsthand` / `gate_matches_bus` / `control_never_waits`（真查
  `ArcSwapOption` 与 `latest()` 无 `.lock()`）/ `module_off_by_default`；
- 配置模拟：`--source lsm6dsv16x --i2c-device /dev/i2c-3 --i2c-address 0x6A`
  ⇒ `READY_FOR_BOARD_CHECK` + `SHARED_WITH_TOF`；
  只写 source 不改地址 ⇒ `BLOCKED_CONFIG`；BNO 地址 0x4B ⇒ `BLOCKED_CONFIG`。
- `--selfcheck` **28/28**，含 8 组真负对照：源码常量漂移、lock-free 槽换成 Mutex、
  抹掉「D1 0x6A 是头部 IMU」警告、安装脚本版本 pin 漂移、默认地址误用、错误芯片地址、
  BNO/LSM 地址混用、源码缺失。
  新增解析 5 份上机前置一手文件（`IMU-MODULE.md`、实施记录、`imu-module-install.sh`、
  `calibration-config.py`、`robotd-params/src/lib.rs`），任一缺失/关键句漂移即红。
- 独立门禁 `bash .workbuddy/scripts/microduck-imu-i2c/selftest_all.sh` ⇒ `ALL_IMU_I2C_SELFTESTS_PASS`
  （并额外硬守 `0x6A → BLOCKED_HEAD_IMU_AMBIGUITY`）。

真源码跑出的 verdict 是 **`NOT_ENABLED`**：源码具备能力，但默认配置仍是 bus 源。
这一条写进门禁守卫，防止把「源码能切」冒充「板上已开」。

## 7. 上板执行单（板子在线后按顺序，全程先只读）

1. **确认版本**：`robotctl health` / `busStatus`，记录固件版本与 `native.imu_reader` 字段；
   若不是 control.48 这一系，先停——其他版本的 `[trunk_imu]` 语义可能不同。
2. **核对真实接线**：`sudo i2cdetect -y -r 3` 应见 `0x18 UU`、`0x6a UU`、`0x29`（ToF），
   且**不能**出现全地址假 ACK。若有，先拔 ToF 排查，不要动 IMU 配置。
3. **只读取样**：连续抓 100 帧 `busStatus.native.imu_reader`，确认 `state=streaming`、
   `sequence` 单调递增、`epoch` 不变、`dropped/errors` 不涨；这是切源前的基线。
4. **选源与安装**（需用户明确同意后）：
   - D1 板载 0x6A **不得**当躯干源；要么用 J5 上的外接 `lsm6dsv16x @0x6B`（与 ToF 共 I²C3），
     要么用 27/28 脚的 `bno08x @0x4A/0x4B`（`/dev/i2c-4`，需 overlay）。
   - 先只读 `sudo bash imu-module-install.sh detect`；`install … auto` 要求恰好一颗，
     装后等 robotd 自己进入 `streaming`（15 s），否则自动撤回。
   - 🔴 该脚本硬门槛 `WANT_BUILD=1fa8438-feetech-ft6-control.43`；我们板上是 fanhao
     `control.48`（`/opt/robot/fanhao/robotd`），**会直接拒绝**。它只能当流程参考，
     不能照抄命令；要用它得先把板上版本链对齐 control.43，属独立变更。
   - 手动改配置时也必须同时改 `/etc/robot/feetech-ft5/robotd.toml` 与 `robotd.saved.toml`，
     保留既有 `bno08x_fusion` / `bno08x_raw_log` 行；确认 `[bus] protocol="feetech"`、
     `[bus] imu_protocol="auto"`（或显式 `feetech`，不能 `dxl2`）。
5. **重标定 mount**：调试模式会卸力，先支好鸭子；站姿残余 ≤5° `--confirmed`，再低头
   15–30° 完成第二段；写入的是 LSM/BNO 自己的 `[imu_mounts.<source>]`，
   **不要覆盖 bus 的 `imu_mount_quat` / `imu_bus_protocol`**。保存前核对 `imu_source`。
6. **判据复核**：50 ms age / 1 s settle / 3 repeats 与 bus 一致；
   `verify-imu` 通过只说明 mount 对，**不等于五项判据通过**，仍按 `md_verify_five.py` 跑。
7. **回滚**：把 `source` 改回 `"bus"`（两份 toml）并重启；bus 的 mount 与零位未动。
   若走过 installer，`rollback <备份目录>` 不恢复标定文件（故意保留之后重标的 mount），
   且日志会提示 `joint-filters` 不自动回滚。

## 8. 当前结论

- 源码层：I²C 轮询路径**完整存在且已接进 robotd**；4 ms 轮询 / 120 Hz / FIFO / lock-free /
  与 bus 同源 gate，全部有一手字节证据。
- 板上层：当前仍是 bus ID 200，`[trunk_imu]` 未启用 ⇒ `NOT_ENABLED`。
- 风险层：i2c3 共总线 + mount 需重标 + module 仅 Feetech backend，三条都是上机前硬前置。
- 真机层：`INCONCLUSIVE_LIVE`；`ship_verdict=NOT_SHIPPABLE` 不变。

## 9. 第二轮补漏（同日，改写了上面两处结论）

新拉取并按 commit 原路径归档的一手文件（未改字节）：

| 文件 | 作用 |
|---|---|
| `docs/IMU-MODULE.md`（59,573 B，sha256 `fd87d931…b6741d`） | fanhao fork 的板侧安装/调参/验证手册 |
| `docs/trunk-imu-i2c.zh-CN.md`（23,267 B，sha256 `90f18992…eabf6d4c`） | 每日实施记录与评审修正 |
| `docs/lib.rs`（robotd-params，180,858 B） | `[trunk_imu]` 真实字段、默认值、跨段校验 |
| `deploy/imu-module-install.sh`（71,594 B） | 现成的 detect/install/rollback/check 安装器 |
| `packaging/calibration-config.py`（6,745 B） | 按当前源校验 mount 的落盘器 |

**四条真补漏**：

1. **0x6A 角色歧义**（上面 §5.1/§5.2 已订正）：D1 的 0x6A 是头部 IMU，躯干模块必须 0x6B；
   上一版推荐的 `i2c_address=0x6A` 已撤销。审计工具现在把 0x6A 判为
   `BLOCKED_HEAD_IMU_AMBIGUITY`，门禁里加了硬守卫。
2. **现成安装器但不能直接用**：`imu-module-install.sh` 的 `WANT_BUILD` 钉死
   `1fa8438-feetech-ft6-control.43`，板上 control.48 会被拒；它写入两份 robotd.toml、
   重写 `DeviceAllow=char-i2c rw` drop-in、加 padd AF_INET drop-in，回滚却故意不恢复标定文件。
3. **verify-imu 的物理前置**：只在调试模式可用且启动即卸力；5°/12°/5 帧阈值 + 支架要求，
   上一版只写了「低头 15–30°」，漏了站立残余角和卸力现实。
4. **另一条配置链**：`imu_protocol` 默认 auto，绑定 `imu_bus_protocol` 后不匹配会 limp 且
   不许上力；`[imu_mounts.<source>]` 与 bus 槽分离；`servo-parameters` 写舵机 RAM 48–51，
   install/upgrade/reset-models 会删参数文件；`joint-filters` 改动在 rollback 中不恢复。

证据：`.workbuddy/evidence/imu-i2c-20261204/imu-i2c-audit.json`（真源码 `NOT_ENABLED`）、
`imu-i2c-plan-0x6b.json`（模拟 0x6B 方案 `READY_FOR_BOARD_CHECK`，**不是板上已启用**）。

---

## 9. 板上实测订正（2026-12-04 晚，系列第 2 次上板）

板子在线后做了只读实测（证据 `.workbuddy/evidence/board-live-20261204/board-facts.json`），
把上面 §5 的「0x6A 角色」推断彻底查清。**判据结论不变（拦 0x6A / 放 0x6B），但理由要订正**。

### 9.1 三颗 IMU 不能混为一谈

| 传感器 | 芯片 | 物理位置 / 总线 | 一手依据 |
|---|---|---|---|
| 躯干 IMU（bus 源，ID 200） | LSM6DSV16X | 总线小板 STM32G031，**SPI** | `firmware/imu-source/src/main.c` 只有 `UI_SPI2_SHARED`，无 I²C 地址 |
| `[head_imu]`（tofd 读，默认关） | **BMI088** | HAT 头部，I²C3（C1 版 0x19/0x68） | `duck-ipc-proto/src/lib.rs:908`、`deploy/robotd.toml:[head_imu]` |
| HAT 板载 IMU（U12） | LSM6DSV16XTR | I²C3 @ **0x6A** | `sensors.kicad_sch:1540` 明标 `I2C Addr: 0x6A`；U12 `Value=LSM6DSV16XTR` |

上一轮把「fanhao 说的 D1 头部 IMU」理解成 kissqy 协议的 `[head_imu]`，是错的——
后者是 BMI088，跟 0x6A 的 LSM 不是一颗芯片。bus 板那颗 LSM 走 SPI，也不是 0x6A。

### 9.2 板上实测 → 判为 D1 HAT

- `sudo ioctl(0x0707)` 扫 i2c-3：`0x18`(codec)、`0x29`(ToF)、`0x6A`，**无 0x6B、无 0x19/0x68(BMI088)**
- `0x6A` 的 WHO_AM_I(reg `0x0F`) = `0x70` = LSM6DSV16X（一手 `lsm6dsv16x.rs:32`）
- 按 fanhao 自动识别规则（`IMU-MODULE.md:61/104`）：认出 C1 要 BMI088 两个地址都在；
  没认出 C1 就是 D1，板载 0x6A **永远不算躯干模块**，模块必须 0x6B。

⇒ 本板是 D1 HAT；**0x6A 不可作躯干源**，判据维持 `BLOCKED_HEAD_IMU_AMBIGUITY`。
理由订正为「D1 板载 0x6A 按安装规则永远不是躯干模块候选」，不再是「0x6A 是头部 IMU」
（后者只在 fanhao 的命名里成立，容易与 BMI088 混淆）。

### 9.3 工具固化

`md_imu_i2c_audit.py` 新增 `hat_variant_from_i2c(acked)`：由 i2c-3 ACK 集合判 C1/D1，
含 2 组负对照（BMI088 在则 C1 优先、空集合则 UNKNOWN）。自检 **28/28 → 31/31**，
统一门禁工具判据 **428 → 431**，真源码 verdict 仍 `NOT_ENABLED`。

### 9.4 仍未闭环

- 0x6A 物理角色（板载 U12 装在躯干还是头部结构上）**不能凭地址定**，需整机低头两段式
  `verify-imu`；当前舵机全离线（15 ID reg40 超时），`BLOCKED`。
- `i2c_address=0x6B` 只是「满足安装规则的候选地址」，板上并没有 0x6B 器件——
  要真正切 I²C 轮询，得先在 J5 或 27/28 脚**装一颗 SA0 接高的模块**。
- 生效配置是 `/etc/robot/feetech-ft5/robotd.toml`（drop-in 覆盖），无 `[trunk_imu]` 段。
