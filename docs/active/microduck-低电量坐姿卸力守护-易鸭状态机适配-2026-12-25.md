# MicroDuck 低电量坐姿卸力守护：EasyDuck 状态机适配（2026-12-25）

> 用户诉求：「电量不足时也要坐姿卸力」。证据分档：**源码事实 / 配置事实 / 推断 / 实机事实**。
> 16:0x 板在线后已落板并验证常驻/闭环（见 §6）；7.20 V 触发阈值仍属**推断**，未做可控电源降压真机验证。
> **16:3x 演进**：本守护已并入四源统一安全守护 `md_safety_guard.py` / `md-safety-guard.service`，旧 `md-low-battery-sit.service` 已停（保留备份）。完整落板与降频闭环见 `docs/active/microduck-统一安全守护-四源OR与真机降频闭环-2026-12-25.md`。

## 1. 一手现状：为什么现在电量不足会直接摔

| 项 | 一手事实 | 后果 |
|---|---|---|
| 板端 `[safety]`（`robotd.toml.before-s4c-relax-20261225` 实读） | `auto_recover=true`、`limp_fall=true`、**`battery_empty_shutdown=false`** | 电池耗尽时 robotd 不触发坐下/关机，舵机欠压直接掉力，站立姿态倒下 |
| 官方 control.69 `robotd/src/main.rs:4448-4508` | `battery_empty_shutdown && battery_v <= BATTERY_EMPTY_V(6.6 V, ~10 s EMA)` → `shutdown` → `can_sit` 则 `begin_shutdown_sit()`，否则 `cut_torque_before_poweroff()` | 开关打开也救不了 HOME 保持态：`can_sit` 要求 `snapshot.enabled && Ready && !fallen && has_sitstand()`，`enabled=false` 时直接站立断力矩（错误 129，tilt 85.39°） |
| `duck-control/src/model.rs:276-297` | `BATTERY_FULL_V=8.2`、`BATTERY_EMPTY_V=6.6`，线性百分比 | 6.6 V 已是电压底线，留不下坐姿下蹲约 3.5 s 的大电流余量 |
| `robotd/src/main.rs:6023` / `raw_stream.rs:93` | **`busStatus.nominal_voltage` = `policy_cfg.nominal_voltage`（配置常量 8.0 V）**，实时电压在 `robot.health` → `result.battery.{volts,percent}`（舵机平均总线电压 10 s EMA） | 若拿 `nominal_voltage` 判低电会永远不触发（新错误 132） |
| control.69 源码检索 | `low_battery_warning` / `7.00` / `7.16` 均无命中 | 旧 fanhao robotd 的 7.00/7.16 V 低电提示音不在 control.69 在役二进制内，不能指望它预警 |

**结论**：不能简单把 `battery_empty_shutdown` 改成 `true`——触发太晚（6.6 V）、`can_sit` 在 HOME 保持态失效、且会走 `poweroff()` 整机断电。正确做法是**提前在低电预警线主动坐姿卸力待机（不关机）**。

## 2. 查资料：白名单仓 `jlckfb/easyduck` 的现成状态机

本地一手 `microduck-software/.upstream/jlckfb-easyduck-20261216/runtime/robotd/src/low_battery.rs`（126 行）+ `main.rs:1437,2300-2340,2407` + `control.rs:195-214` + `docs/zh-CN/low-battery.md`：

1. **一次性锁存**：`observe()` 仅首次有效电压 ≤ 阈值时激活；无效/0/NaN/未上力不触发。
2. **抢占控制**：激活后屏蔽 enable/init/普通通知，保留手动 relax；`battery_empty_shutdown` 在 `low_battery_sit` 启用时被旁路（**不关机**）。
3. **坐稳反馈才断力**：坐下模型运行 ≥2 s，且腿部关节速度 `<0.15 rad/s`、目标误差 `<0.15 rad` 持续 0.5 s；`6 s` 超时兜底断力并记 `sit timed out`，不声称坐下成功。
4. **恢复解锁**：确认断力后，电压 `>6.6 V` 连续 3 s 才解锁；解锁后**仍保持断力，不自动上力**。
5. 板级 `low_battery_sit=true / low_battery_voltage=6.2 / battery_empty_shutdown=false`——其 6.2 V 是泰山派 2S 电压体系，**阈值不可搬**。

外部对照：CN121232883A（掉电预警 SoC<20% 或压降>0.5 V/s → 受控下停到半蹲安全落位）、Microban 过流代理先于 BMS 跳闸切力矩、通用电源安全原则「BMS 管电芯，急停/软件管姿态安全」——方向一致：软件先于硬件硬切电，把机器人带到低重心安全态。

## 3. 本板落地方案（推断，待真机降压验证）

| 参数 | 值 | 依据 |
|---|---|---|
| 实时电压源 | `robot.health` → `result.battery.volts` | 源码事实；禁用 `nominal_voltage` |
| 触发线 `TRIGGER_V` | **7.20 V（≈37.5%）** | 推断：fanhao PSU 8.0 V 静止 7.7 V / 出力 6.98–7.0 V；旧低电提示 7.00/7.16 V；比 6.6 V 留 0.60 V 坐下余量 |
| 去抖 `DEBOUNCE_S` | 3.0 s 连续 ≤7.20 V | 过滤出力瞬时压降 |
| 坐稳判据 | `policy=="sit"` + 膝角 ≥0.60 rad 持续 0.5 s | 复用 `md_safe_relax.py` 已真机验证门（S4c 膝 1.2793/1.0815 rad） |
| 超时兜底 | 6 s 未坐稳 → `robot.relax` 并记录 | EasyDuck `low_battery.rs:29` 语义 |
| 前置权重 | `md_sit_relax_mode.py --arm` 确保 S4c 在役 | 否则 `65d-8303fc` 假坐下（错误 129） |
| 恢复解锁 | `>7.40 V` 连续 3 s（0.20 V 滞回） | 解锁后仍 `torque=false`，不自动上力 |
| 关机 | **不关机**，`battery_empty_shutdown` 保持 `false` | 避开 `can_sit` 缺口与 `poweroff()` 断电风险 |

## 4. 工具与状态

- 新增 `.workbuddy/evidence/_ssh_helper/md_low_battery_sit.py`（stdlib-only，板端 Python 3.13）与 `md-low-battery-sit.service`；离线自检 **13/13 ALL_PASS**（含无效读数、瞬态毛刺、一次性锁存、坐稳持续性、6 s 超时、滞回恢复、电压源负对照、**跨周期去抖/锁存与恢复**）。
- 部署固化：`md_low_battery_sit_deploy.py`（`--selftest|--preflight|--status|--apply`；备份→staged py_compile+自检硬中止→原子替换→enable+显式 restart→sha 回读+journal+`--dry-run`，失败回滚）。
- 真机验证须用可控电源把总线电压降到 ≤7.20 V 并保持 3 s（静止态），观察 `policy=sit` + 膝角 ≥0.60 rad + `torque=false` + `fallen=false`；**未做之前 7.20 V 阈值属 UNVERIFIED**。

## 6. 2026-12-25 16:0x 板在线上板与闭环（实机事实）

板 15:5x 耗尽关机后 16:05 重启在线（`robotd` PID 993，sha `4d318e58…` 未变，实时电压 8.05 V/90.7%）。

1. **上板前修掉常驻循环缺口（错误 133）**：初版 `main()` 只跑一个周期就退出，而 service 为 `Type=simple` + `Restart=always` + `RestartSec=2`，等于每 2 s 重建 `LowBatteryGuard()`，**3 s 去抖与一次性锁存永远无法累积**。改为 `cycle()` 周期函数（可注入时钟/读数/动作做离线自检）+ `while True` 常驻（`PERIOD_S=1.0`，`--dry-run`/`--once` 单次退出），新增 2 条跨周期自检，13/13 ALL_PASS。
2. **部署与回读**：`md_low_battery_sit_deploy.py --apply` `ok=true`，板端 `/usr/local/lib/md-perception-ring/md_low_battery_sit.py` sha `79f686be33360ea33262d35528e981908886103474987147dbe24d41dbd554d4`、`/etc/systemd/system/md-low-battery-sit.service` sha `41d0317fb5eb1bbcc7ec294e4e8182156de70f622d03b90b1a2b101ac7fd4126`，`systemctl is-active=active`，`MainPID=5054`，journal 1 Hz 持续 `IDLE`，`--dry-run` 返回 `DRY_RUN / would_trigger=false`，备份 `/tmp/md-lb-backup-20261225-160753`。首次 staged 自检因 `/tmp` 缺 `md_safe_relax` 而硬中止（未碰在役文件），补 `PYTHONPATH=/usr/local/lib/md-perception-ring` 后通过。
3. **受控扶正→坐姿卸力闭环（同一守护全程在线）**：`md_auto_bringup.py` 13.7 s `AUTO_BRINGUP_OK`（tilt 3.909°/ready/homed/torque）；`md_safe_relax.py` 3.54 s `SAFE_RELAX_OK`（at_seat tilt 27.17°、膝 1.2226/1.0723 rad、policy=sit → relax 后 tilt 9.41°→9.52°、`fallen=false`、`torque=false`、`crouched=true`）。守护全程 `IDLE`、实时电压 7.87–7.91 V（>7.20 V），**未误触发**。
4. **错误 132 防错动作③闭合**：`md_safe_relax.py` 的 `snap()["voltage"]` 改读 `robot.health.battery.volts`（板端 sha `2739a5a6…`，10/10 自检含 `voltage_source_is_health`），实测 `voltage=7.9125` 与 health 一致；`md_low_battery_sit.py --dry-run` 复验通过。
5. **同批闭合 MOUNT 闸门**：整板重启后 `ROBOTD_RESTARTED`，经 `md_mount_resign.py --apply` 核对 `exe_sha==disk_sha==4d318e58…`（仅 PID 变化、四元数未动）后重签 `pid_start=1578`，`MOUNT_CALIBRATED=True`；显式重启 `md-perception-intent.service`（新 PID 8127）后 15 Hz 日志 `head_imu_MOUNT_uncalibrated` 消除，仅剩 `autonomous=false` / `homed=false` 两安全门，plan-only 零物理写。
6. **边界**：`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变；电压在静置下仍从 8.05→7.91 V 缓慢下降（未接充电器），7.20 V 触发效果仍待可控电源降压验证；已卸力坐姿态守护不动作属设计（已断力，无下坠源）。

## 5. 防错登记（错误 132）

`busStatus.nominal_voltage` 是配置常量而非实时电压；`md_safe_relax.py` 的 `snap()["voltage"]` 目前取该常量（未参与决策），须在后续版本改读 `robot.health.battery.volts` 或移除，避免被误用为低电判据。板离线期间不改已固化脚本 sha，保持 host/board 一致。
