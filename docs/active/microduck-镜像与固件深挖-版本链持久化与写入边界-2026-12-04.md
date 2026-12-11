# 镜像与固件深挖：版本链、持久化与写入边界（2026-12-04）

_承接同日「上板配置与寄存器清单」。只做离线一手源码/镜像契约核对；板子仍离线，未刷机、未重做卡、未写任何寄存器。`ship_verdict=NOT_SHIPPABLE`。_

## 0. 一句话结论

镜像和固件这次挖出来的不是「还能改什么」，而是**三条不能混的东西**：

1. **镜像是 sha-pin 的底座**：V112 镜像 `d8207ede…24f41` 与做卡脚本/基线清单绑定，
   改 rootfs 会破坏可复现链；即使重烧，错误零位也不会被修掉。
2. **daemon 发布包有版本链**：kissqy `control.43` / `1fa8438-feetech-ft6-control.43` /
   V167 中控是一套；我们板上现在是 fanhao `control.48`（`/opt/robot/fanhao/robotd`）。
   IMU 模块安装器硬门槛是前者，**不能照搬到当前板**。
3. **真正持久化的是配置/标定文件，不是芯片**：舵机 EPROM 零位、两份 toml、标定 TOML
   会在重装/回滚中按各自规则保留或删除；IMU/ToF 芯片侧配置基本是 RAM，掉电重来。

---

## 1. 镜像层：V112 / R1 / 做卡链

### 1.1 已被本机实算 pin 的量

| 对象 | 值 | 性质 |
|---|---|---|
| `microduck-zero3w-0.15.1-R1-V112.img` | `d8207edea3a3abf8234cb16cf18c859c94292ca492e5f2eff3a981e2fbd24f41`（3,157,262,336 B） | `LOCAL_COMPUTED`，基线清单与镜像实体同存 |
| kissqy R1 原包 | `75da978b5d56acd9e4146256431732381de84523bb683e4ab7ac9f0580a7bce5` | `UPSTREAM_PUBLISHED`，做卡脚本注释引用发布页值，本机无原包 |
| U-Boot deb | `fb319203ab7d568aac77505504c05698385aea8a0e8f895c226c6bc557a1bce7` | 两个做卡脚本独立写成同一值，互证 |
| IMU 节点 HEX | 文件 `10ef4813…` / 解码 Flash `66bc7c53…`，10,724 B | `LOCAL_COMPUTED` + 独立 HEX 解码互算，两个 sha 是不同量 |

**边界**：R1 原包 sha 不是本机实算，第三个槽 `robot_console_v167` 仍未 pin；
`--ship-gate` 因「非本地实算」如实 rc=1，不能靠改判据洗绿。

### 1.2 镜像内已读过、这轮明确「不实施」的项

| 项 | 一手事实 | 判决 |
|---|---|---|
| `/etc/fstab` | `defaults,,commit=120,errors=remount-ro`；内核文档默认 `commit=5s`，同类 Armbian 实现逐字命中双逗号+120s 风险 | **只登记**：改 rootfs 会破坏 sha pin 与可复现链，且开机行为需实机验证 |
| journald | 主配置全注释，但 `journald.conf.d/10-robot.conf` 实读已有 `Storage=persistent` / `SystemMaxUse=200M` / `MaxRetentionSec=3month` | **无需追加 drop-in**；上一轮「无上限」描述已订正 |
| overlay | `extlinux.conf` 的 `fdtoverlays` 含 `rk3568-uart2-m0` / `i2c4-m0` / `aic3104-i2c3` / `rpi-camera-v2` / `npu-enable` | V112 换引导卡改 `extlinux.conf`，`armbianEnv.txt` 不生效 |
| `robotctl` vs `robotd` | 实机 `robotctl v37` / `robotd v40`（后升级 control.43/48），`robotctl version` 自带 not-built-together 警告 | 版本错配是镜像历史遗留，只读登记；不靠警告判当前 API |
| `updaterd` | 实机是 `disabled` + `zzzz-r17-manual.conf`，镜像故意手动 | 不是故障；fanhao 包与官方 `daemon` channel 不兼容，曾只能直接换二进制 |
| BLE `hci0` | `btd.service` 与 `padd.service` 两条独立注释互证：上电约 **73 s** 才出现 | App 连接要容忍该时序，不是改镜像能解决 |

### 1.3 回滚的真实边界

kissqy R1 / fanhao 换引导卡是**单分区 extlinux 卡**，没有 A/B 分区、没有 RAUC。
官方 Yocto 仓库页描述的 A/B RAUC 签名更新 + 健康检查自动回滚属于**另一条线**，
不能借来说成这块卡有自动回滚。daemon 发布包的回滚是 `updater.toml` 里
`keep_previous=1` + 30 s health gate，作用在 `/opt/robot/daemon` 的发布目录，
不是分区级回滚；而且当前 updaterd 是手动状态。

---

## 2. 固件层：版本链与「谁认谁」

```
R1 镜像（control.40 预装）
   └─ kissqy 中控 1.0.167 → R17 V167 / control.43 (1fa8438)
         └─ fanhao fork → control.48（当前板上 /opt/robot/fanhao/robotd）
```

- control.43 的 `BUILD.json`：`build=1fa8438-feetech-ft6-control.43`、`console_version=1.0.167`、
  `official_version=0.15.1`。本机完整固件树 `microduck-software/.upstream/kissqy-firmware`
  当前 HEAD `c32a65cec36eb0e54410955758c5e4235d3656ad`。
- 当前二进制：sha256 `e5ff7fb429fd0dfb762eb4da1bcc5a26b48b6d2dfdae4bb4904213e37e022ed0`，
  `deployment-info` 报 `replica-imu-verify-control.48`。
- **错误 correlate**：`1fa8438` 同时出现在官方 0.15.1 和 fanhao fork 的构建串里；
  单看 sha 前缀或「0.15.1」会误判线别，必须回读 `release_identity.py` / `deployment-info`
  与 ExecStart 路径三者。
- `imu-module-install.sh` 的 `WANT_BUILD=1fa8438-feetech-ft6-control.43`：
  板上 control.48 会被它拒绝；这份脚本只能当流程参考，不能直接执行。
- ID200 总线 IMU：板上是兼容 `imu_to_dxl` 的 DM 固件（`@56` 返回 15 B），
  control.43 只认 FT6 身份所以曾卡 startup；control.48 的 `[bus] imu_protocol=auto`
  已解决。不要为了让 control.43 开心去刷 FT6 或刷 HEX。

---

## 3. 持久化矩阵：重装/回滚后什么还在

| 对象 | 位置 | 重装/回滚行为 | 一手依据 |
|---|---|---|---|
| `/etc/robot/robotd.toml` | 板 | `install.sh:301-305` 已存在则保留，不覆盖 | kissqy-firmware `scripts/install.sh` |
| `robotd.saved.toml` | 板 | 与上面一并被安装器备份/恢复；手动改配置必须两份同改 | `imu-module-install.sh:54,858-884` |
| 本机零位 `hd1910-calibration.toml` | 板 | `rebuild-config.py:76` 对 `calibrated=true` 直接 `continue`；**重烧不会修错零位** | `packaging/rebuild-config.py` |
| `hd1910-calibration.saved.toml` | 板 | `calibration-config.py copy` 原子写 + 同名 `.saved`，下一次 prepare 优先读 | `packaging/calibration-config.py:91-93` |
| `imu_mounts.bno08x/lsm6dsv16x` | 标定文件 | 重装保留；安装器 `rollback` **故意不恢复**标定文件（保留之后重标的 mount） | `imu-module-install.sh:922-973` |
| `[trunk_imu]` | 两份 toml | 安装器写入；`bno08x_fusion`/`bno08x_raw_log` 保留原值 | `imu-module-install.sh:858-884` |
| `servo-test-parameters.json` | `/etc/robot/feetech-ft5/` | `service.sh` 的 `install / upgrade / reset-models` 会 `rm -f`；下次 HOME 才把 reg48-51 写进 RAM | `packaging/service.sh:159` |
| `joint-filters` 改动 | 当前 Walk 模型 `deployment-execution.json` | 首次改留 `.orig`；安装器 rollback 不自动恢复 | `IMU-MODULE.md` §4.2 |
| 舵机 reg31 零位 | EPROM（0x0B / unlock+写） | 掉电保持；必须用 0x0B 后断电 10 s 回读确认 | `md_rezero_0x0b.py` |
| 舵机 reg40/41/46 | SRAM | 掉电丢失；robotd 停止/崩溃也不自动卸力或恢复 | `registers.rs:148-152` |
| ToF NVM / IMU 芯片配置 | 传感器 | tofd 无 NVM 标定 IPC；LSM `BRING_UP` 是 RAM；BNO 报告设置退出时关 | 一手源码审计 |

⇒ **结论**：修复路径永远是「配置/标定文件 + 舵机 EPROM 显式写 + 回读」，
不是重刷镜像，也不是重装 daemon。

---

## 4. 这轮新增/复核的可执行门禁

- `.workbuddy/scripts/microduck-imu-i2c/md_imu_i2c_audit.py --selfcheck` **28/28**
  （新增解析安装器版本 pin、D1 0x6A 头部 IMU 警告、两段式 verify-imu、mount 槽分离）。
- `.workbuddy/scripts/microduck-board-change/md_board_change_manifest.py --selfcheck` **8/8**，
  真清单 21 项 `MANIFEST_OK`；禁止把计划写成 APPLIED，禁止对镜像/fstab/ROM NVM 下写操作。
- 镜像基线工具 `check_v112_image_baseline.py` 的已固化事实：16/16 文件、23/23 语义锚点、
  `BASELINE_MATCH`（本次未重挂镜像，沿用真跑记录，不冒充本轮新实测）。

---

## 5. 状态口径

`live_hardware_accessed=false`（板离线）· `INCONCLUSIVE_LIVE` 不变 · `ship_verdict=NOT_SHIPPABLE`。
本轮只读、只新增离线工具与文档；未刷机、未做卡、未改 V112.img、未写寄存器。
