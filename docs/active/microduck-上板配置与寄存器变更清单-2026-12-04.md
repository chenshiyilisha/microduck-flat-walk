# 上板配置与寄存器变更清单（2026-12-04）

> 这是**上板前计划**，不是执行记录。板子离线；所有条目的状态都是
> `BLOCKED_PENDING_BOARD` / `VERIFY_ONLY` / `DO_NOT_CHANGE`，没有一条写 `APPLIED`。
> 机器可读主人：`.workbuddy/scripts/microduck-board-change/board_change_manifest.json`
> （21 项，8/8 自检 + 6 组负对照，真清单 `MANIFEST_OK`）。
> `ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 使用规则

1. **先只读后写**：每条 `board_if_online` 命令跑完、与一手判据对上，才允许进入下一步。
2. **两份 toml 同改**：`/etc/robot/feetech-ft5/robotd.toml` 和 `robotd.saved.toml`
   必须同时改，否则下一次配置重建会回退。
3. **不把源码能力当板上事实**：I²C 模块源码完整 ≠ 板上已启用；审计工具真源码 verdict
   是 `NOT_ENABLED`，模拟 0x6B 方案才是 `READY_FOR_BOARD_CHECK`。
4. **0x6A 禁作躯干源**：fanhao 一手把 D1 的 0x6A 叫**头部 IMU**；躯干模块在 D1 上必须 0x6B。
5. **重烧不修零位**：`rebuild-config.py:76` 对 `calibrated=true` 直接跳过。

## 1. 全量清单（21 项）

| ID | 类别 | 对象 | 动作 | 当前状态 |
|---|---|---|---|---|
| REG-001 | 寄存器 | 15 舵机 reg31 pos-offset（经 0x0B） | 条件写 | BLOCKED_PENDING_BOARD |
| REG-002 | 寄存器 | 15 舵机 reg33 MODE | 只读核对 | VERIFY_ONLY |
| REG-003 | 寄存器 | 15 舵机 reg40 扭矩 | 只读核对 | VERIFY_ONLY |
| REG-004 | 寄存器 | reg41 accel / reg46 speed 收尾恢复 | 条件写 | BLOCKED_PENDING_BOARD |
| REG-005 | 寄存器 | reg55 lock（0 unlock / 1 默认） | 条件写 | BLOCKED_PENDING_BOARD |
| REG-006 | 寄存器 | reg48-51 P/D/转矩限制参数文件 | 不改 | DO_NOT_CHANGE |
| REG-007 | 寄存器 | IMU / ToF 芯片寄存器 | 只读 | DO_NOT_CHANGE |
| CFG-001 | 配置 | 两份 `robotd.toml` 的 `[trunk_imu]` | 条件写 | BLOCKED_PENDING_BOARD |
| CFG-002 | 配置 | `[bus] protocol / imu_protocol` | 只读核对 | VERIFY_ONLY |
| CFG-003 | 配置 | `[imu_mounts.<source>]` 分源槽 | 条件写 | BLOCKED_PENDING_BOARD |
| CFG-004 | 配置 | `hd1910-calibration.toml` + `.saved` | 条件写 | BLOCKED_PENDING_BOARD |
| CFG-005 | 配置 | `robotd.service.d/zzzz-r17-0151.conf` | 条件写 | BLOCKED_PENDING_BOARD |
| CFG-006 | 配置 | `padd.service.d/zzzz-replica-netpad.conf` | 不改 | DO_NOT_CHANGE |
| CFG-007 | 配置 | Walk 模型 `head_lowpass/legs_lowpass` | 不改 | DO_NOT_CHANGE |
| CFG-008 | 配置 | `[policy] walk/stand` 与策略目录 | 条件写 | **APPLIED 2026-12-05**（walk→VelStand `1cbf8730…`，stand→`none`；备份+回滚见 `microduck-policy槽修复-healthy变真但可走仍BLOCKED-2026-12-05.md`；healthy 已变真但三 gate 仍 BLOCKED） |
| IMG-001 | 镜像 | V112.img sha 与 rootfs | 不改 | DO_NOT_CHANGE |
| IMG-002 | 镜像 | `updater.toml` / updaterd | 不改，只读 | VERIFY_ONLY |
| IMG-003 | 镜像 | 版本链 control.43 ↔ control.48 | 只读核对 | VERIFY_ONLY |
| FW-001 | 固件 | IMU 节点 HEX 0.2.0 | 不刷 | DO_NOT_CHANGE |
| FW-002 | 固件 | HD-1910 舵机固件（reg0/1） | 只读 | VERIFY_ONLY |
| FW-003 | 固件 | VL53L5CX ToF | 只读，不写 NVM | VERIFY_ONLY |

每项的 `authority / authority_sources / verify / rollback / risk / board_if_online`
字段都在 JSON 清单里逐条写全；下面是容易踩错的路径。

## 2. 舵机寄存器：写路径与顺序

### 2.1 必须先做的只读快照

```
15 颗逐颗读：reg0/1 固件版本、reg31 pos-offset、reg33 MODE、
             reg40 torque、reg41 accel、reg46 speed、reg55 lock、reg56 pos
```
任一项读不到就停，不假定默认值。reg40 读不到 ⇒ `TORQUE_STATE_UNKNOWN` 中止。

### 2.2 唯一允许的零位修复路径

1. 关扭矩 `reg40=0`，**回读确认真的关了**（扭矩开着执行 0x0B 会满速拉）。
2. 摆 fold 基准姿态；`unlock reg55=0`。
3. 逐颗 `0x0B` 校成该关节 fold 目标（无参数=2048；fold 用逐颗目标）。
4. **立刻回读 reg31**，判「偏移变化」而不是「位置等于目标」。
5. `finally`：恢复扭矩（仅校前 reg40==1 才恢复）、`reg55=1`、
   `reg41=0` / `reg46=3000`（速度用 ±32767 编码，不能用 offset 的 ±2047 编码裁切）。
6. 断电 10 s 再上电，逐颗回读 reg31 与校后快照一致。

工具：`md_rezero_fold.py` → 底层修好的 `md_rezero_0x0b.py`（底层 40/40、fold 13/13，
含幽灵零写入 / 回滚扭矩状态 / 限速恢复的真跑负对照）。

### 2.3 禁止事项

- 不给 HD-1910 写「扭矩 128」做校准：固件 3.46 不认，应答成功但 offset 不变。
- 不直接写 `reg18 phase`、ToF NVM、V112.img、`/etc/fstab`、`updater.toml`、信任公钥目录。
- `servo-parameters`（reg48-51）属于行为调参，不是修零位；只在用户明确要做 A/B 时才设。

## 3. I²C IMU 切换：配置顺序与硬前置

| 步骤 | 要改/要看 | 判据 |
|---|---|---|
| 0 | 只读 `robotctl health` / `busStatus` / `deployment-info` | 确认板上 control.48；不是就停 |
| 1 | `sudo i2cdetect -y -r 3` | 应见 `0x18 UU`、`0x6a UU`、`0x29`；**全地址假 ACK = ToF 接线故障，先拔线** |
| 2 | 抓 100 帧 `busStatus.native.imu_reader` | `state=streaming`、sequence 递增、epoch 不变、dropped/errors 不涨 |
| 3 | 选源 | D1 的 `0x6A` 禁用；选 `lsm6dsv16x @0x6B`（J5，共 I²C3）或 `bno08x @0x4A/0x4B`（i2c4） |
| 4 | 改两份 toml | `[trunk_imu] source/i2c_device/i2c_address`；`[bus] protocol="feetech"`、`imu_protocol="auto"`；保留 `bno08x_fusion/raw_log` |
| 5 | systemd | 仅 module 源要 `DeviceAllow=char-i2c rw`；不要跑要求 control.43 的安装器覆盖 control.48 ExecStart |
| 6 | 重标 mount | 调试模式启动即卸力 ⇒ 先支好；站立残余 ≤5°，20 s 内低头 15–30°/≥12°/+x 20°/连续 5 帧 |
| 7 | 复核 | 50 ms age / 1 s settle / 3 repeats；`verify-imu` 通过 ≠ 五项判据通过 |

**安装器的正确用法**：`imu-module-install.sh detect` 可只读跑；`install … auto` 因
`WANT_BUILD=1fa8438-feetech-ft6-control.43` 在当前 control.48 上会拒绝。
它写两份 toml、重写 drop-in、加 padd AF_INET，但 `rollback` 故意不恢复标定文件，
`joint-filters` 改动也不回滚——这些边界必须人工记账。

## 4. 镜像/固件：只核对不改

- V112 镜像 `d8207ede…24f41` 已 pin；`fstab` 的 `defaults,,commit=120` 只登记不实施。
- 单分区 extlinux 卡**没有 A/B/RAUC 自动回滚**；daemon 的 `keep_previous=1` + 30 s
  health gate 只覆盖 `/opt/robot/daemon` 发布目录，且当前 updaterd 为 disabled。
- `imu_to_dxl` HEX 0.2.0 文件 sha `10ef4813…`、解码镜像 sha `66bc7c53…`；
  认板前不刷，当前 ID200 兼容 DM 固件已由 control.48 auto 识别。
- 舵机固件只读 reg0/1（台架记录 3.46）；ToF 应用层补偿不写 NVM。

## 5. 上板顺序总览

```
A 只读版本链/总线/零位指纹/imu_reader 基线
  → B 若仍是样机零位：fold 0x0B 重校 + 断电复核（REG-001/004/005 → CFG-004）
  → C 五项判据（md_verify_five.py），不带盖 ToF 复核
  → D 仅在用户明确授权后：I²C 模块切换（CFG-001/002/003/005 + 0x6B/0x4B）
  → E 再跑五项判据 + 健康/版本一致性
```
任何一步失败即停；`COLLECTED != PASS`，不因 rc=0 就把观察值写成通过。

## 6. 证据与门禁

- 清单证据：`.workbuddy/evidence/board-change-20261204/board-change-manifest-check.json`（21 项，`MANIFEST_OK`）。
- I²C 源码证据：`.workbuddy/evidence/imu-i2c-20261204/imu-i2c-audit.json`（`NOT_ENABLED`）
  与 `imu-i2c-plan-0x6b.json`（模拟方案 `READY_FOR_BOARD_CHECK`）。
- 独立门禁：`bash .workbuddy/scripts/microduck-board-change/selftest_all.sh`、`bash .workbuddy/scripts/microduck-imu-i2c/selftest_all.sh`。
- 镜像/固件深挖详情：`docs/active/microduck-镜像与固件深挖-版本链持久化与写入边界-2026-12-04.md`。
