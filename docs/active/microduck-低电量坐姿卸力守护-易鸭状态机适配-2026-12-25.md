# MicroDuck 低电量坐姿卸力守护：EasyDuck 状态机适配（2026-12-25）

> 用户诉求：「电量不足时也要坐姿卸力」。证据分档：**源码事实 / 配置事实 / 推断 / 实机事实**。
> 本轮板 `192.168.50.216` ping 不通（离线），故工具已离线自检但**未落板、未真机验证**。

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

- 新增 `.workbuddy/evidence/_ssh_helper/md_low_battery_sit.py`（stdlib-only，板端 Python 3.13）与 `md-low-battery-sit.service`；离线自检 **11/11 ALL_PASS**（含无效读数、瞬态毛刺、一次性锁存、坐稳持续性、6 s 超时、滞回恢复、电压源负对照）。
- 部署命令（板在线后执行）：上传两文件到 `/usr/local/lib/md-perception-ring/` 与 `/etc/systemd/system/`，`systemctl daemon-reload && systemctl enable --now md-low-battery-sit.service`，回读 `journalctl -u md-low-battery-sit` 与 `/tmp/md_low_battery_sit.json`。
- 真机验证须用可控电源把总线电压降到 ≤7.20 V 并保持 3 s（静止态），观察 `policy=sit` + 膝角 ≥0.60 rad + `torque=false` + `fallen=false`；**未做之前该阈值与守护均属 UNVERIFIED**。
- 板端现状：`192.168.50.216` 15:5x ping 不通，无法部署；`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。

## 5. 防错登记（错误 132）

`busStatus.nominal_voltage` 是配置常量而非实时电压；`md_safe_relax.py` 的 `snap()["voltage"]` 目前取该常量（未参与决策），须在后续版本改读 `robot.health.battery.volts` 或移除，避免被误用为低电判据。板离线期间不改已固化脚本 sha，保持 host/board 一致。
