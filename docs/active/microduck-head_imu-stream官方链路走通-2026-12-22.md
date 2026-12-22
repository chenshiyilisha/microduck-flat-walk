# MicroDuck head_imu.stream 官方链路走通（2026-12-22）

> 用户要求：**「先参考官方走通，再进行优化强化」** + **「硬件不一样，记得做适配」**。
> 本轮严格分层：驱动与链路原样照官方走通（零算法/数值私货），本板必需的硬件配置适配单独列出；MOUNT 标定留作走通后的适配强化步骤。

## 1. 硬件一致性一手核对（移植前）

| 项 | 本板实测 | 官方 `pollen-main/robotd/src/head_imu.rs` | 结论 |
|---|---|---|---|
| 总线 | `/dev/i2c-3` | `BUSES[0] = "/dev/i2c-3"` (:44) | 一致 |
| 地址 | `0x6A` | `ADDRESSES[0] = 0x6a` (:54) | 一致 |
| 芯片 | `WHO_AM_I = 0x70` = LSM6DSV16X | `WHO_AM_I_VALUE = 0x70` (:70) | 一致 |
| ODR | `CTRL1_XL=0x06`, `CTRL2_G=0x06` | `CONFIG` (`CTRL1,0x06`), (`CTRL2,0x06`) (:82-83) | 一致 |
| 帧契约 | `HeadImuFrame{seq,at_us,t_ns,gyro,accel,quat,temp_c}`、`HeadImuStreamResult{accepted,sensor,unavailable,hz}` | 逐字段相同 | 一致 |

proto 层已有 `HEAD_IMU_STREAM`、`Call::HeadImuStream`、`notify_head_imu_frame`、`as_head_imu_frame`，`robotd/Cargo.toml` 已有 `libc + tokio` → **协议层零改动**。

## 2. 原样移植 + 本板最小挂接

- `robotd/src/head_imu.rs`：**官方 632 行逐字节拷贝**，sha256 `e09f750d83b7df18b91f72a99bc839594c4d7da91dd4eb2fe9a08e40fd944b88`（与 `.upstream/firmware-deep-dive-20261202/pollen-main/robotd/src/head_imu.rs` 三者一致）。`MOUNT = [0.5, 0.5, -0.5, -0.5]` **未改**，留到适配强化。
- `robotd/src/main.rs` 5 处挂接（备份 `main.rs.bak-before-headimu-20261222`）：
  1. `mod head_imu;`
  2. `RobotState` 加 `head_imu_tx: broadcast::Sender<proto::HeadImuFrame>`、`head_imu: head_imu::HeadImuStatus`
  3. `RobotState::new` 初始化 `FRAME_BUFFER=128` 与 `HeadImuStatus::new()`
  4. `start_head_imu(&state, &params, args.fake || args.sim.is_some())`；本板 `robotd-params` 是老版，无 `enabled_on(board)` / `is_beta_main_board()`，故按 `[head_imu] enabled` 单开关判定，芯片由 reader `find()` 自探
  5. `stream_head_imu()` + 连接循环 `Call::HeadImuStream` 提前返回握手与帧流
- 板配置 `/etc/robot/feetech-ft5/robotd.toml` 追加 `["head_imu"] "enabled" = true`（备份 `.before-headimu-20261222`）。

## 3. 本板必需硬件适配（非算法改动）

**systemd 设备白名单**：`robotd.service` 有 `DeviceAllow=/dev/ttyS2 rw` 与 `DeviceAllow=char-alsa rw`，一旦存在 DeviceAllow 即默认拒绝其他设备；robotd 虽以 root 运行，`ioctl(I2C_SLAVE)` 仍报 `Operation not permitted (os error 1)`。root 手动打开 `/dev/i2c-3 0x6a` 读 `WHO_AM_I=70` 成功 → 排除 Unix 权限。
可回滚 drop-in `/etc/systemd/system/robotd.service.d/head-imu.conf`：
```ini
[Service]
DeviceAllow=/dev/i2c-3 rw
```
`daemon-reload && restart robotd` 后 reader 日志：`head IMU found: LSM6DSV16X, fused on the chip at="/dev/i2c-3 0x6a" hz=60`。

## 4. 编译与验证

- `cargo check -p robotd` 通过；`cargo test -p robotd --bin robotd -- head_imu` **9/9 PASS**（官方驱动单测全绿，含真实 burst 解码与 CONFIG 校验）
- 交叉编译 `aarch64-unknown-linux-gnu.2.31`：7151760B，sha `1ab0d676933edbf93027604baf56d3f3181c48cd4ab66dc1ee5837f320888981`
- 上板护栏：备份 `/opt/robot/fanhao/robotd.before-headimu-20261222`；stop→install→mv→`kill -9` 强制新 exec（避开错误 73 的旧 inode 复活）；`/proc/146866/exe` 与磁盘 sha 一致
- `verify_head_imu_stream.py` PASS（共存态复验）：
  - 握手 `{"accepted": true, "hz": 60, "sensor": "LSM6DSV16X"}`
  - 5 帧 `seq 3072→3076`、`t_ns` 递增、`temp_c=55.84`
  - 感知环 `md-perception-ring.service` 共存：round=3 `ok=True cam=1/1 imu=2/2 tof=5/5 mic=True errors=[]`
  - 物理态 `policy_enabled=False homed=False` 不变；零 intent、零运动

## 5. 下一步适配强化（本轮按用户要求未实施）

**MOUNT 失配的一手量化证据**（走通后立刻可验）：
- 本板头水平静止时，感知环直读 sensor 原轴 `accel_g ≈ [-0.0372, 0.1021, -0.9843]` → 芯片 `+z` 朝上；
- 官方 beta MOUNT `[0.5, 0.5, -0.5, -0.5]` 假定 beta 芯片 `+y` 朝上，套到本板后理论 head 系 `[0.9843, 0.0372, 0.1021] g`；
- 板上 `head_imu.stream` 实测（官方 MOUNT 生效）`accel ≈ [9.644, 0.370, 0.996] m/s²` —— 与理论预测 `[9.65, 0.365, 1.00]` 吻合，即 head 前向 `+x` 读出约 1g、上向 `+z` 仅 0.1g，**朝向明显错配**。

适配路径（二选一，需点头/抬头实测标定）：①按本板安装朝向重新标定 `MOUNT` 四元数并更新对应单测；②保持帧为 sensor 原轴，下游用本板 `kinematics::HeadFk::head_imu_in_trunk`（`frames.head_imu` site 四元数）做几何变换。另：实收帧率约 15Hz（与 `WAKE_HZ=15` 一致，60Hz 是芯片 FIFO 批产 ODR），后续按需求再决定是否提高 `WAKE_HZ`。

## 6. 错误登记

- **错误 77**：`mdsudo.sh` 展开为 `sudo -S -p '' $*`，`;` 或 `|` 之后的命令**不提权**（`sudo` 只作用于第一条）。写配置必须把整段包进 `sh -c '...'` 再传给 `mdsudo.sh`，且 `>>` 重定向不能直接写在参数里。
- **错误 78**：systemd `DeviceAllow=` 白名单会挡住 root 进程的 `/dev/i2c-*` ioctl（EPERM），与 Unix 文件权限无关；排查先 `systemctl cat` 查 `DeviceAllow`，再用 root 手动 `ioctl` 排除硬件/权限层，修法为可回滚 drop-in。

## 7. 边界

官方链路已通、帧可用；`autonomous` 未打开，head_imu 尚未接入动作决策；65D obs 与 50Hz 控制环零改动；`ship_verdict=NOT_SHIPPABLE` 不变；训练未碰。
