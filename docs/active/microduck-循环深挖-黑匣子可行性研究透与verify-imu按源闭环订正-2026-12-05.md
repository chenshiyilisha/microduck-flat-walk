# 循环深挖：黑匣子可行性研究透 + verify-imu 按源闭环订正（2026-12-05 17:00）

_用户「完全研究透，有问题就查资料」。本轮全程只读+一手查证，未改板、未装组件、未写寄存器、未摆姿。`ship_verdict=NOT_SHIPPABLE` 不变。_

## 1. 黑匣子（duck-rec / duck-journal）——研究透的结论

### 1.1 一手源码（fanhao375/microduck-replica @ 3029c9e，WebFetch 官方 raw 取回）

- `tools/radxa/onboard-analysis/duck_rec.py`：**纯只读观察者**。只调 `robot.subscribe` 订阅 robotd 50 Hz 状态（关节角/目标/速度/IMU/安全/策略），每秒 `os.fsync` 一次（掉电最多丢 1 秒），robotd 断开记一行 `rec_error` 并自动重连。**不发任何控制指令**。
- `duck_health_log.py`：每 0.5 s 记 `robotctl health --json`（电压/温度/频率/WiFi/BT）到 CSV。
- `duck-rec.service` / `duck-journal.service`：`Type=simple`，**`User=duck`，路径写死 `/home/duck/tools`、`/home/duck/r17/rec`**，`Restart=always`。README 明确：kissqy 一键镜像用户是 `radxa`，用之前必须把路径改成 `/home/radxa/...`。
- 定位：Armbian 日志默认在 zram（内存）、不落盘是保护 SD 卡的有意设计；掉电后 `journalctl` 只剩本次开机。黑匣子的价值就是把状态流和系统日志每秒抄到卡上，供掉电/摔倒复盘。

### 1.2 板上实证（`md_blackbox_feasibility_board.py`，selftest 7/7 含 4 负对照）

| 关键问题 | 板上事实 | 判定 |
|---|---|---|
| 板上 control48 有没有 `robot.subscribe`？ | `-32602 unknown field __probe_illegal__, expected hz`；假方法负对照 ABSENT | **PRESENT**，装了能真订阅 |
| 参数兼容性（duck_rec.py 传空 `{}`） | 一手 `SubscribeParams { hz: Option<u32> }` 带 `#[serde(default, deny_unknown_fields)]`，注释 "Absent means every tick" | **兼容**，空参收全速 50 Hz，不会失败 |
| 有没有 `duck` 用户 / `/home/duck`？ | `id duck` → no such user；`/home/duck` 不存在；板用户是 `radxa` | **上游 service 直接装会起不来** |
| journald 是否已落盘？ | `Storage` 未设（默认 auto），`/var/log/journal` 不存在 | **未持久化**，掉电确实丢日志，黑匣子有价值 |
| robotd.sock 权限 | `660 root:robot` | 订阅者需在 robot 组（btd 已在，gid 989） |

### 1.3 判定与决策边界

`md_blackbox_feasibility_judge.py` → `BLACKBOX_ADAPT_NEEDED`（7 真判据 + 2 改坏必红负对照）。

**结论**：黑匣子脚本本体只读、方法在、参数兼容、证据链价值真实；但上游 service 写死 `duck` 用户和 `/home/duck` 路径，与板上 `radxa` 不符。要装必须**适配 unit**：`User=radxa`、路径改 `/home/radxa/...`、确保 radxa 在 robot 组能读 `/run/robotd.sock`。这属于"改系统服务配置 + 可能扩权限"，虽可回滚但超出纯只读研究边界，**本轮未安装，留给用户拍板**（装 / 接受无证据链人工记录）。这修正了上一轮"板上未装且原因不明"的状态——现在原因完全清楚、路径明确。

## 2. verify-imu——订正：bus 源早已闭环，不必摆姿

### 2.1 一手源码（control48 firmware）

- `duck-control/src/feetech.rs:1902`：`imu_mount_verified() = calibration.imu_mount(kind).verified && (kind != Bus || validate_bus_mount(protocol))`。
- `feetech.rs:1197` `slot()`：`Bus => None`——**bus 源不用 `[imu_mounts.*]` 段**。
- `feetech.rs:1297`：bus 源用**顶层** `imu_mount_quat` / `imu_mount_verified`。
- `main.rs:1520`：motion 启动时 `calibration.validate_motion_for(kind)`；`main.rs:6212` bus 测试桩 `imu_mount_verified: true`。
- `docs/IMU-MODULE.md §3`：运动模式要求"当前源"的 mount verified，否则拒绝上力；§3A 的 `verify-imu --confirmed` 摆姿流程（直立≤5° + 前倾15–30°保持20 s）是**模块源**用的（另有"站 HOME 校零点"路线 B）。
- `docs/trunk-imu-i2c.zh-CN.md:29`：模块源两段式验证（直立+前倾）；bus 源无此要求。

### 2.2 板上实证（`md_imu_verify_probe_board.py`，selftest 4/4 含 2 负对照）

标定文件 `hd1910-calibration.toml` 顶层：
- `imu_mount_verified = true`
- `imu_mount_quat = [0.617113308, -0.595202723, 0.331710076, -0.393539463]`（单位四元数，与历史记录一致）

busStatus.native：`imu_source=bus`、`imu_mount_verified=true`、`imu_ready=true`、`imu_bus={board: imu_to_dxl, protocol: feetech, profile: legacy, identity:[1,1,0,68,77]}`、`calibration_complete=true`。

`[imu_mounts.*]` 段为空——**这是正常的**：板上是 imu_to_dxl 自定义 IMU 板（走舵机 Sync Read 的 feetech 协议），不是 0x6B 的 bno08x/lsm6dsv16x 模块。

### 2.3 判定（`md_imu_verify_judge.py` → `IMU_VERIFY_BUS_CLOSED`，9 真判据 + 3 改坏必红）

**订正长期记忆**：MEMORY §7 原记「verify-imu BLOCKED」不准确。真相是——

- **bus 源（板上实际在用的头部/躯干 IMU）verify-imu 已闭环**：`validate_motion_for(Bus)` 已在 motion 启动时通过（顶层 verified=true + `validate_bus_mount("feetech")` 成立），不需要摆姿、不需要 0x6B 模块。
- **模块源（B6，0x6B 硬件缺失）无从谈起**：`imu_mounts` 无条目、无 0x6B，这是硬件项 BLOCKED，与"verify-imu 软件闭环"是两回事。
- **bus 闭环 ≠ 整机可走**：`policy_enabled=false`、`torque=false`、`homed=false`、`home_start_guard.ready=false`、零位仍是样机指纹——可走仍 BLOCKED，判定器明确写此边界。

## 3. 固化与门禁

- 新增板侧只读探针：`md_blackbox_feasibility_board.py`（7 自检/4 负对照）、`md_imu_verify_probe_board.py`（4 自检/2 负对照）。
- 新增判定器：`md_blackbox_feasibility_judge.py`（7 真判据+2 负对照）、`md_imu_verify_judge.py`（9 真判据+3 负对照）。
- 证据：`.workbuddy/evidence/rpc-capability-20261204/{blackbox-feasibility,imu-verify-probe}.json`。
- 门禁 §4.26 +38，工具判据 729 → **767**，`ALL_SELFTESTS_PASS`，真 `GATE_RC=0`。

## 4. 边界

全程只读 + 一手查证，未改板、未装黑匣子、未写寄存器、未摆姿、未启 policy。黑匣子安装留给用户在"适配 unit / 接受无证据链"间拍板；verify-imu bus 源闭环不解锁可走，`ship_verdict=NOT_SHIPPABLE` 不变。
