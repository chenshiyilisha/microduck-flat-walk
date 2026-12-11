# control.48 真源码核对：阈值同源、源码可得与 verify-imu 分支（2026-12-02）

## 1. 为什么要做这一轮

上一轮把 control.48 的 5°/10°/3帧 做成「上板 grep -a 文本可证」，但仍写着
「control.48 源码不可得、只能用 control.43 旁证」。本轮独立复核发现这是**又一个漏查**：

项目文档 `microduck-software/.upstream/replica/docs/HD1910-20261023-总线IMU自动识别.md:49,61`
早写明 runtime 源码提交 `0791fcd44f71c705dc8bb0fbcde405593b52d19b` 公开存在。
按 GitHub 官方 API 独立核对：

- 仓库真名是 **`kissqy/Microduck-kissqy`**（595 star，main 分支，公开；
  不是 `fanhao375/Microduck-kissqy`——后者 404，别照抄文档里的链接文字）。
- commit `0791fcd44f71c705dc8bb0fbcde405593b52d19b` **确实存在**：作者 fanhao375，
  2026-10-23，message `feat: autodetect compatible Feetech and DXL2 trunk IMUs`，
  1425 insertions / 93 deletions，parent `4734cbb0…`。

⇒ **control.48 的 runtime 源码可得**。已把 2173 条目的完整 tree 与 11 个 gate 相关源码
原样下载到 `.upstream/control48-source-20261202/`（未放临时目录，未改源码）。

## 2. 阈值核对结果：control.48 与 control.43 同源、数值逐字相同

`diff -u control.43/robotd/src/home_start.rs control.48/.../home_start.rs` 的唯一实质差异：

| 项 | control.43 (`c32a65c`) | control.48 (`0791fcd`) | 结论 |
|---|---|---|---|
| `MAX_JOINT_ERROR_DEG` | 5.0 | 5.0 | 相同 |
| `MAX_TILT_DEG` | 10.0 | 10.0 | 相同 |
| `STABLE_SAMPLES` | 3 | 3 | 相同 |
| `MAX_AGE` | 80 ms | 80 ms | 相同 |
| `MOUTH_INDEX` 排除嘴 | 是 | 是（`:120`） | 相同 |
| reason 文本 5°/10°/3帧 | 内嵌 | 内嵌（`:136,138,167`） | 相同 |
| `tilt_deg` 算法 | 内联 closure | 抽成 `pub fn tilt_deg`（`:14-21`） | **纯重构，算法逐字相同** |

四条 gate 的报错文本也都在 control.48 源码里：
`limits exclude official home angle`（feetech.rs:1379）、
`calculated zero is outside 0..4095`（feetech_commissioning.rs:407）、
`R17 policy start refused`（main.rs:3588,5820）、P/D readback（hd1910.rs）。

⇒ 此前"control.48 阈值 UNVERIFIED"现在应分级：
- **源码级已证**（control.48 本体源码，不再是旁证）：5°/10°/3帧/80ms/排除嘴/算法/四条 gate。
- **运行时仍 UNVERIFIED**：板上实际二进制是否就是这份源码编译、运行时是否按此执行。
  `md_confirm_gate_thresholds.py` 的 `sha256 e5ff7fb4` + `deployment-info` + grep 文本正是补这一环。

## 3. verify-imu：control.48 分两支，别用错流程

这是本轮最会改变上板操作的发现。control.43 里 `verify-imu --confirmed` 是一次性写入；
control.48 按 `[trunk_imu] source` 分两支（feetech_commissioning.rs:1055-1100）：

- **bus IMU**（`TrunkImuKind::Bus`，ID200 飞特/DXL2 总线 IMU）：
  仍是一次性写入——`save_verified(...)`，`imu_bus_protocol` 记下当前协议。
  源码注释 :72-78 明写"bus board 的验证就是操作者的话（operator's word）"。
- **module IMU**（I2C BNO08x / LSM6DSV16X 等）：**两段式**，不能一句 `--confirmed` 置位：
  1. 直立读数在待确认 mount 下 ≤ **5°**（`MODULE_UPRIGHT_DEG`，:688；注释明写取
     HOME guard 10° 的一半）；
  2. 直立通过后 **20 s 内**（`NOSE_DOWN_WINDOW`，:742）低头 **≥12°**（`NODE_DOWN_MIN_DEG`，:731；
     日志提示 15–30°）、航向偏离正前 ≤20°（`NOSE_DOWN_HEADING_DEG`，:736）、
     **连续 5 帧**同向（`NOSE_DOWN_READINGS`，:740）才写入；反向/不够低/晃动都会清零重计。

**我们板上走哪支**：切换记录与教程（`microduck-主程序切换fanhao-control48-2026-12-01.md:17,45`）
明写 `[bus] imu_protocol="auto"` 自动识别 ID200 飞特/DXL2 总线 IMU，750/750 cycles、
imu_faults=0，走的正是 **bus IMU 分支** ⇒ 上板 `verify-imu --confirmed` 仍是一次性写入，
**不需要低头动作**。低头两段式只在把 IMU 换成 I2C module 时才适用。

边界：`[trunk_imu] source` 的板上实际值仍以只读回读为准（`busStatus.native` / 配置），
本结论基于切换记录；若现场读到 module 源，必须改走两段式。

## 4. 其他 control.48 相对 control.43 的改动（源码级，仅记录不动）

- `duck-control/src/feetech.rs`：IMU stale 阈值从统一 24 改成 DXL2 序列帧 3 / 其他 24；
  torque 状态用 `adopt_torque_state()` 采纳实测；新增可选 servo P/D/torque-limit 文件
  （`servo-test-parameters.json`，None 时保持 V167 路径）。
- `robotd/src/feetech_commissioning.rs`：新增 `HoldHome`（十五关节一起 ramp 到 HOME 上力，
  供站立式 IMU 检查）、nose-down 验证状态机、`HOME raw` 越界/超物理限位 gate。
- 这些是 fanhao 针对本机 IMU 的适配，不是我们要照搬的功能；按借鉴契约只借方法/判据。

## 5. 落地与边界

- 新增源码副本 `.upstream/control48-source-20261202/`（tree.json + 11 源码文件），
  来源 commit `0791fcd44f71c705dc8bb0fbcde405593b52d19b`，未改字节、未进 git。
- 上板第一动作仍是 **0x0B 换掉样机零位**；IMU 配准备份 `imu_mount_quat` 已改过，
  但 `imu_mount_verified` 需按本节分支用 `verify-imu --confirmed` 确认（bus 分支一次性）。
- 未连板、未写寄存器、未重烧、未 `git add`；`ship_verdict=NOT_SHIPPABLE` 不变。
