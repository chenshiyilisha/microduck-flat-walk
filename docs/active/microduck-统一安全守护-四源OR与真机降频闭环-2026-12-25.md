# MicroDuck 统一安全守护：四源 OR + 软分级 + 真机降频闭环（2026-12-25 16:3x）

> 结论先行：已把上一轮列出的「现在零固件改动就能加」的功能全部落板，合并为**单进程** `md_safety_guard.py` + `md-safety-guard.service`，停旧 `md-low-battery-sit.service`（保留备份与脚本，不删）。唯一**不做**的是充电状态识别——本板无一手引脚/ADC 依据，见 §5。第三档 ToF 物理执行、ID30 过载分支仍等 `hYenOD` 定版，未开。

## 1. 落板清单与 sha 回读

| 文件 | 作用 | 板端 sha256 前 16 |
|---|---|---|
| `md_safety_guard.py` | 统一守护本体（25/25 自检） | `0a3dd00b4a1b134` |
| `md-safety-guard.service` | 新常驻服务，`MainPID=26372`，1Hz `IDLE` | `1487f92c3a0b1c2` |
| `md_realtime_intent_consumer.py` | 新增 `safety_degrade()` 抽帧降载（27/27） | `f607705525c80ff` |
| `md_auto_bringup.py` | 新增软预警禁上力门（14/14） | `f11d53cf356fa9f` |
| `md_safety_guard_deploy.py` | 部署工具（host 侧，备份/staged 硬中止/回滚） | — |

旧服务 `md-low-battery-sit.service` 已 `inactive`；备份在板 `/tmp/md-safety-backup-20261225-162839` 与 `/tmp/md-safety-backup-20261225-163235`。`autonomous=false`、`ship_verdict=NOT_SHIPPABLE` 不变。

## 2. 四源 OR 硬触发（全部读 `robot.health`，零固件改动）

| 源 | 判据（连续满足） | 恢复滞回 | 实测当前值 |
|---|---|---|---|
| `low_battery` | `battery.volts ≤ 7.20 V` / 3 s | `> 7.40 V` / 3 s | 7.78 V（74.2%） |
| `motor_overheat` | `motors.max_c ≥ 70 °C` / 3 s | `< 60 °C` / 3 s | 25.0 °C（`hottest=head_yaw`） |
| `control_watchdog` | `last_tick_age_ms>200` 或 `bus.consecutive_errors≥3` 或 `imu.consecutive_stale_blocks≥3` / 2 s | 三项全 `< 1/2` 阈值 / 3 s | `ratio=0.035`（age≈7 ms） |
| `cpu_overheat` | `cpu_temp_c ≥ 95 °C` / 3 s | `< 85 °C` / 3 s | 73.3 °C |

- **一手依据**：`ft1910/robotd/src/main.rs:4045-4055` 明确 `motors.max_c` **不做平滑**以抓爬向 reg13=80 °C 硬件 latch 的单个舵机（SSOT:370），`duck-control/src/io.rs:91` 的平均值会掩盖；`ft1910/docs/design/robotd-design.md:362` Radxa Zero 3 在 95 °C 锁频；`jlckfb/easyduck` `runtime/robotd/src/low_battery.rs` + `main.rs:1437,2300-2340` 一次性锁存/先坐后断力/不关机/滞回解锁；`md_safe_relax.py` S4c 真蹲下判据（膝 ≥ 0.60 rad + `policy=sit`）。
- **动作**：任一源触发 → `robot.sound{alarm}` → `--arm` S4c `43e1d3ea…` → `robot.enable` → `sit_toggle` 反馈等坐稳 0.5 s → `robot.relax`；6 s 超时或权重不可用则 fail-closed 直接断力。全进程唯一拥有 `relax`，杜绝多守护互抢。

## 3. 软分级与联动消费端

| 软预警 | 阈值 | 效果 |
|---|---|---|
| `low_battery_warn` | `volts ≤ 7.50 V` | `soft_warning=true`、`peck` 提示（30 s 限频） |
| `motor_warm` | `max_c ≥ 65 °C` | 同上 |
| `cpu_hot` | `cpu_temp_c ≥ 85 °C` 或 `cpu_throttle.level ≥ 3` | `degrade=true` → 15 Hz 感知环抽帧至 5 Hz |
| `watchdog_marginal` | `0.5 ≤ watchdog_ratio < 1.0` | 仅记录，不动作 |

- **提示音走官方 IPC**：`robot.sound` + `SoundParams{tag}`（`ft1910/duck-ipc-proto/src/lib.rs:2211-2255`），板端实测 `{"tag":"alarm"}` 返回 `accepted:true`；不裸调 `aplay`，避免与 `robotd/src/sound.rs:256` 争 PCM。`alarm`/`chirp` 是状态边沿，绕过 30 s 冷却，防止刚播过的 `peck` 吞掉硬报警。
- **禁上力门**：`md_auto_bringup.py` 在 `robot.init` 前读 `/tmp/md_safety_guard.json`（15 s 新鲜度），`soft_warning=true` 则 `PREFLIGHT_REFUSE_SOFT_WARNING`（exit 3）；显式 `--override-soft-warning` 为人工逃生口。已卸力坐姿仍先命中 `ALREADY_SEATED_SAFE_NO_INIT`，不会上力。
- **真机降频闭环实测**：停守护→注入 `degrade=true`→意图环日志 **15.50 Hz → 5.67 Hz**→恢复守护→**15.50 Hz**，停/启期间 `plan_only` 零物理写。

## 4. 错误 134 / 135（已当场记入复盘）

- **错误 134**：`ThresholdGuard` 的触发去抖与恢复去抖共用 `since`，`recover()` 在失活时清 `since`，导致 `observe()` 每周期从零重数、**硬触发永不发生**。修复为独立 `low_since` / `high_since`，并把多周期 OR 与恢复写成自检硬门。
- **错误 135**：把推送流（tofd 15 Hz）的降频实现为拉长 `sleep` 周期，结果帧在 socket 缓冲积压、一次 recv 吐多帧，决策频率实测仍 15 Hz。改为按时间门控**丢弃积压帧**（`should_skip_frame`），实测降到 5.67 Hz。

## 5. 未做与未闭合（诚实边界）

- **充电状态识别：不做**。实测板端 `/sys/class/power_supply` 为空、`iio:device0` 的 `in_voltage0..7` 无 label、`robot.health`/`busStatus` 无 charging 字段，本地文档也未给出充电检测引脚的一手依据；按铁律不猜 ADC 通道。且守护从不主动上力，电压滞回已等价满足「充电中不解坐、不自动上力」。
- **阈值仍属工程推断**：7.20/7.50 V、65/70 °C、95 °C 尚未做可控电源降压与持续出力温升试验，只有 80 °C 硬件 latch 是一手规格。
- **软预警禁上力门真机非坐姿态未实测**：当前是坐姿卸力态，会在软预警门之前命中 `seated_safe`；离线 14/14 自检覆盖。
- **第三档未开**：ToF 实时避障物理执行、ID30 颈部过载分支等 `hYenOD` 2048×6000 站起定版。
