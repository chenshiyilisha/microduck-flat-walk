# MicroDuck HAT 源码深挖：未启用功能盘点（2026-12-04）

**结论先行**：HAT 官方一手工程里确实有一批"设计了但没启用"的能力，分三类——① **板上未贴装/未走线**（决定能不能用）；② **固件默认关闭**（决定要不要开）；③ **源码无消费者**（硬件接了线但软件没用）。这三类不能混为一谈，更不能直接说"你这台板就支持"。

本轮只读核证，**未改任何固件源码、未写寄存器、未刷机**。`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 0. 一手来源与证据等级

| 来源 | 锚点 | 本地副本 |
|---|---|---|
| 官方 HAT 工程 | `pollen-robotics/elec_RPI_Robot_HAT@4478fdfb0d6c6766110776bfed44316884e94e52` | `.upstream/hat-official-4478fdf-20261203/`（本轮从 2 文件补齐到完整 7 子图 + PCB + BOM + config.txt） |
| 板上固件基线 | fanhao control.48 本地源码树 | `.upstream/control48-source-20261202/microduck-hd1910/firmware/` |

- **BOARD_HARDWARE**：官方 KiCad 设计事实（贴装与网络是设计意图；是否等同用户这块实物板，标 `UNTIL_BOARD_CHECK`）。
- **FIRMWARE_SOURCE**：control.48 源码树实读；源码层未发现 ≠ 板上绝对没有（可能别名/其它进程）。
- **UNTIL_BOARD_CHECK**：必须上板只读 RPC 才能确认。

盘点工具：`.workbuddy/scripts/microduck-hat-inventory/md_hat_inventory.py`
结构化证据：`.workbuddy/evidence/hat-inventory-20261204/hat-inventory.json`
自检：`24/24`，含 4 个改坏副本的负对照（EEPROM DNP 标记改掉 / 删子图 / 注释开关取消注释 / 注入假 GPIO22 消费者），全部按预期变红。

---

## 1. 板上未贴装 / 未走线（BOARD_HARDWARE）

官方 BOM + PCB 实读，确认 **9 个 DNP 位**（`C25 R10 R11 R16 R17 R36 R37 R41 U4`），其中真正对应功能缺口的是：

| 功能 | 缺口 | PCB 一手证据 | 开了要做什么 |
|---|---|---|---|
| **HAT 自动识别 EEPROM** | U4 `CAT24C32HU4` 未贴；R10/R11（ID_SC/ID_SD 上拉 10k）未贴 | U4.5→`ID_SD`、U4.6→`ID_SC`、U4.7 WP 未连接；J4 pin27/28 = ID_SD/ID_SC | 贴 U4+R10+R11 并烧 HAT 配置；**我们是 Radxa Zero 3W 不是 RPi，此功能本来就未必需要** |
| **J6 切到 I2C0（HAT ID 总线）** | R16/R17 两颗 0R 未贴 | R16.1→ID_SC、R17.1→ID_SD，另一端分别到 J6.4/J6.3；默认 J6.3→IO_04(R18)、J6.4→IO_05(R19)，4k7/10k 上拉在 | 贴 0R 把 J6 切到 ID 总线；与默认 I2C3 二选一，不能同时 |
| **关机/开关检测下拉** | R36/R37 两颗 1M 未贴 | J9.2→R23(4k7)→R42(1k)→+5V；J2.2→R22(4k7)→同点；R36/R37 分别把 J2.2/J9.2 下拉到 GND | 贴 1M 或在端子外接开关；README B1 明写此版"added Switch off detection" |
| **IMU 第二中断 INT2** | 只走到测试点 TP5，没接 SBC | U12.9=`Net-(U12-INT2)`，该网络仅 U12 与 TP5；**INT1 则经 R25 到 IO_22** | 要从 TP5 飞线到空闲 GPIO；INT1 已够用，收益低 |
| **IMU 辅助传感器总线** | OCS_Aux/SDO_Aux 悬空；SDX/SCX 被 0R 接地 | U12.10/11 = `unconnected-(U12-OCS_Aux/SDO_Aux)`；U12.2/3(SDX/SCX) 经 R14/R15 到 GND | 用于 IMU 链式接辅助 I2C 传感器；本项目 ToF 已独立 I2C，无需 |
| **Codec 耳机口 / 第二麦 / LINE2** | 6 个焊盘未接 | U2.19/20/22/23（HPLOUT/HPLCOM/HPRCOM/HPROUT）、U2.28/30（LEFT_LOM/RIGHT_LOM）、U2.14/16（MIC2L/MICDET、MIC2R）未接；喇叭输出 U2.27/29 已接、板载 MEMS 麦 MK1 已接 | 想加耳机或第二路音频输入才需要；喇叭+板载麦当前可用 |
| **理想二极管关断控制** | U10.3(OFF) 悬空 | `unconnected-(U10-OFF-Pad3)` | 电源路径节的主动关断；当前由 MOSFET 反向保护承担 |
| **剩余 GPIO** | J4 有 10 个脚未接 | J4 pin 11/13/16/18/22/26/32/33/36/37 全部 `unconnected-` | 都是扩展余量，不是缺陷 |

`C25`（+3V3 对地 100n）与 `FID1-3/H3`（Mark point/logo）DNP 属生产可选，不算功能缺口。

---

## 2. 固件默认关闭（FIRMWARE_SOURCE）

来自 control.48 `deploy/robotd.toml` 实读；这些是**软件开关**，不需要动烙铁：

| 功能 | 配置位置 | 默认 | 开启后代价/前置 |
|---|---|---|---|
| `duck_detector` 找同类鸭 | `[duck_detector] enabled`，注释掉 | OFF | 官方注明 NPU 推理约 60 ms/半秒；2 Hz 是散热上限（95 °C→降频 408 MHz）；Radxa 默认 NPU 关，需 `setup-npu.sh`+重启；模型不在本地仓，随镜像/Hub 下载 |
| `head_imu` 头部 IMU 流 | `[head_imu] enabled = false`（注释） | OFF | 100 Hz 约 3.5–4.5% 单核；当前无订阅者；与身体 IMU（HAT 上 LSM6DSV16X）不是一条链路 |
| `chorale` 多鸭合唱 | `[chorale] accept = false`（注释） | OFF | 需 `[audio]` 开 + 第二只鸭；默认关闭是安全设计（避免陌生鸭子擅自联动） |
| `battery_empty_shutdown` 低电自动关机 | `[safety]`，注释掉 | OFF | 电池 EMA 到 6.6 V 才触发（~10 s 滤波）；属于行为策略，上板前不要开 |
| `theremin` ToF 手势演奏 | `[theremin] statuses`/`hold_ms`，注释掉 | OFF | 已有实现和配置位，调 zone 状态列表即可用（ToF 已修好，理论可试） |
| `[audio]` | `enabled = true` | **已开** | 喇叭已真机 PASS，板载麦已测 |

---

## 3. 硬件接了线但源码没消费（FIRMWARE_SOURCE）

一个容易被误当成"已启用"的点：

- HAT 的 **IMU INT1 已经接到 SBC IO_22**（U12.4 → R25.2 → R25.1 → IO_22），硬件链路完整。
- 但在 control.48 固件源码树里搜索 `IO_22 / gpio22 / GPIO22 / imu_int / drdy`，**零命中**（`firmware_irq.hits=0`）；IMU 数据走 I²C 轮询（配置 `source="lsm6dsv16x"`、地址 0x6A/0x6B）。
- 判定：`IMU_INT1=ROUTED_TO_SBC`、`IMU_INT1_FIRMWARE_CONSUMER=NO_CONSUMER_FOUND_IN_SOURCE`。**明确的未启用功能**：要用中断驱动得自己写 GPIO 消费者，别把"线接了"当"功能通了"。
- 边界：这只证明源码树没找到；不同命名/其它进程仍有可能消费，标 `UNTIL_BOARD_CHECK`。

---

## 4. 上板只读验证（板子离线，本轮未执行）

上线后第一动作仍按既有执行单做 #113 关节 HOME + 五项判据；HAT 相关只读项：

1. `system.info` + `system.services` + `robot.skills` + `robot.health`：区分"上游有"与"板上有"。
2. `robotctl configure`：看上述 `[duck_detector]/[head_imu]/[chorale]/[theremin]` 的实际生效值（配置文件默认 ≠ 板上生效）。
3. `robotctl monitor` / `busstatus`：看 IMU 数据源与采样率是否 I²C 轮询（进一步坐实无中断消费者）。
4. i2c 探测 `0x29`（ToF）、`0x6A`（HAT IMU）、`0x50`（若贴了 U4 EEPROM，7-bit 地址需按 CAT24C32 手册核对，未贴则必无）。

**不要做的**：不要为"看起来能加"就去贴片/飞线；断电、放电、确认引脚后再动，且改 HAT 硬件属于物理改装，须用户明确同意。

---

## 4.5 同日交叉核对：IMU 角色不能只看原理图

fanhao 一手 `IMU-MODULE.md` 的安装器把 **D1 的 0x6A LSM6DSV16X 明确称为「头部 IMU」**，
并禁止把它当作躯干模块；D1 上外接躯干模块必须设成 0x6B（SA0 接高），
因为 R30 没焊好时头部 IMU 也可能落到 0x6B。

⇒ 本文 §2 的「与身体 IMU（HAT 上 LSM6DSV16X）不是一条链路」中的「身体 IMU」称呼
与这份一手安装文档冲突。**物理角色降级为 `UNTIL_BOARD_CHECK`**：
HAT 原理图只能证明 U12 接在 I²C3，不能证明它是躯干 IMU。
上板前不要因为「板上读到 0x6A」就把它写进 `[trunk_imu] i2c_address`；
详见 `docs/active/microduck-IMU-I2C轮询深挖-一手实现与切换判据-2026-12-04.md` §9。

## 5. 本轮真正做完的事

- 补齐官方 HAT 完整一手工程（此前本地只有 `sensors.kicad_sch` + PCB 两个文件）。
- 解析 132 个 PCB 元件、7 张子图、完整 pad→net 映射，逐条追出 DNP 与未连接脚对应的功能。
- 新增盘点工具 + 24 项真跑自检（4 组负对照），结构化证据落盘。
- 固件侧交叉核对：5 个默认关闭开关 + IMU 中断无消费者的源码层证据。
- **没有**改固件、没有刷机、没有写寄存器、没有贴片飞线。
