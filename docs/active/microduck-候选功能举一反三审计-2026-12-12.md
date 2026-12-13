# MicroDuck 候选功能「举一反三」审计（2026-12-12）

## 任务来源

用户："继续，顺便看看能加什么功能，我之前提了一个低电量提示，你也可以举一反三" + "除了可监测、可提示，其他的也行，只要能用上的都行，多查查资料"。

本轮**不是再做一个功能**，而是把「还能加什么」变成可复核的判据清单：以已落地的低电量提示为范式，从一手源码字段面 + 同构固件实践里穷举候选，逐项标注一手依据、分层、边界。纯离线，零板写、零 intent、零固件改动。

## 核心方法：低电范式拆解

低电提示为什么能落地、且是安全的？一手拆解（main.rs sha `92f92356…`）：
1. **有可监测的一手字段**：`battery.volts`（来自总线 ADC，源码明确 "Reported, never judged"）。
2. **有现成输出通道**：`SoundTag::Alarm` 声音队列独占（低电只入队，不坐下/不断力）。
3. **有成熟状态机**：`low_battery_warn_step()` = 阈值 + 迟滞(7.00/7.16) + 60s 冷却 + 未知值 no-op。
4. **有阈值派生源**：`BATTERY_EMPTY_V=6.6`/`BATTERY_FULL_V=8.2` → 7.00/7.16，不硬编码。

「举一反三」就是拿这四条去筛候选：**字段一手存在 + 通道现成 + 可复用状态机 + 阈值有源**，缺哪条就诚实标注缺什么、该谁拍板。

## 一手依据（2026-12-12 查证）

| 来源 | 关键事实 | URL / sha |
|---|---|---|
| duck-ipc-proto `lib.rs` | `HealthResult`(:2429) 的 battery/motors/cpu_temp_c/control_loop/bus/imu **全部 "Reported, never judged"**；`RobotState`(:2645) 有 gyro/odom/temps_c/currents_ma/rest | sha `be55fc15…` |
| duck-control `bus.rs` | `STALE_RUN_WARN=25`(:56) + "orientation is frozen" warn(:262)，上游只记日志不发声 | sha 见工具 SOURCES |
| duck-ipc-proto `lib.rs` | `ImuHealth::FROZEN_RUN=25`(:2571)、`frozen()`(:2578) | 同上 |
| duck-control `rest.rs` | `RestReason::Hot` + 热休不可提前唤醒(:334) + `eta_s` 冷却预估 | sha `63b5ca9e…` |
| duck-control `thermal.rs` | `ThermalGuard`(Warn/WalkBlocked/Sit) + 滞回 + NaN 不改状态 | sha `0b25ab35…` |
| 我方 control48 `main.rs` | 低电范式 `low_battery_warn_step()` + `SoundTag::Alarm` | sha `92f92356…` |
| xiaozhi-esp32 v1.4.4（**二手旁证**） | 官方 release 列："增加系统音效(开机完成、网络错误提示音)" + "低电量多语言提示" + "电量显示与电源管理" | github.com/78/xiaozhi-esp32/releases/tag/v1.4.4，查证 2026-12-12 |

**重要诚实点**：`rest.rs`/`thermal.rs` 的热保护逻辑在 **上游 DuckBuddy 库**，但我方 control48 板状态仍是 `THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED`（见 `md_thermal_guard_judge.py` 与记忆）。"上游有 ≠ 板上有" —— 不能把上游代码当已落地。

## 8 个候选功能（全部 NEEDS_APPROVAL）

| id | 候选功能 | 一手字段锚 | 同构先例 | 为什么需拍板 |
|---|---|---|---|---|
| F01 | 舵机过温早提醒 | `motors.max_c/hottest` 已遥测、无消费 | 低电范式 + 上游 ThermalGuard | 要改固件；阈值不可照搬 HL-2915 的 55/65°C（我方 2S vs 3S） |
| F02 | IMU 冻结提示 | `consecutive_stale_blocks` + `FROZEN_RUN=25` | bus.rs 已有 warn | 上游只记日志；发声是新增行为，改固件需拍板 |
| F03 | 控制环掉速/卡死提示 | `achieved_hz`/`missed`/`last_tick_age_ms` | 我方 loop-deadline-budget 工具 | `healthy` 已含此判据，重复提示会打扰 |
| F04 | 总线启动失败提示 | `bus.startup_failures` | 启动等待 1h58m 归因边界判据 | reg40 全舵机无回波物理根因 UNVERIFIED，误报代价高 |
| F05 | 舵机过流/堵转提示 | `currents_ma` 逐关节 | 低电同源 SoundTag 队列 | 逐关节电流已读未消费；堵转阈值需带载实测；只提示不切力 |
| F06 | SoC 过热提示 | `cpu_temp_c`（与 motors 分开） | lib.rs 明确"热 SoC + 凉舵机"是独立失效 | Absent off Linux 需 no-op；不能与舵机热合并 |
| F07 | 开机完成/网络错误提示音 | `SoundTag` 有 Greet/Alarm | xiaozhi v1.4.4 同构先例 | 改固件 + 声音语义需人耳确认；xiaozhi 是旁证非一手 |
| F08 | 电量分级播报 | `battery.percent/volts` | 低电单点(7.00V)已刷机 + xiaozhi 多语言 | 单点→分级是扩展；增加打扰需拍板 |

## 判据工具

`md_feature_candidate_audit.py`（离线，零板写）：
- 自检 **8/8**（含抹 sha / 抹字段 / 谎报分层 / 声称已实现 / 低电重复 / 无先例 / xiaozhi 当一手 共 7 个负对照）。
- 真判 `FEATURE_CANDIDATE_AUDIT_OK`（45 check、0 FAIL、8 候选全 NEEDS_APPROVAL）。
- 分层四档：`READY_OFFLINE`（可离线做工具）/ `NEEDS_APPROVAL`（需独立拍板改固件或写板）/ `ON_SITE`（需物理现场）/ `NOT_APPLICABLE`（不适用须给一手理由）。本轮 8 项全落 NEEDS_APPROVAL——这是**诚实的结论**，不是工具没算出来。

## 固化与验证

- 门禁新增 §4.102（selftest 8 + 真判 1 = 9 判据），§4.61 硬编码 58→59。
- 台账 58→**59 工具**、2355→**2364 判据**；一致性判据复核 `tools=59 criteria=2364 gate_anchor=59` 全绿。
- 全量门禁验证结果见当日记忆日志续篇。报告、记忆、backlog 已更新。**未提交**（本轮无提交要求）。

## 诚实边界

- 本审计是「可加什么」的**分层清单 + 证据锚**，不实现任何功能、不改固件、不刷机、不发 intent。
- 8 项都"可监测"，但"可提示/可动作"全部需独立拍板——尤其任何涉及坐下、断力、切策略的都不是"提示"，属物理动作。
- 一手以 lib.rs / bus.rs / rest.rs / 我方 main.rs 为准；xiaozhi 仅为同构固件的功能旁证。
- 物理三项（低电听感、走路非 limp 录帧、0x0B 零位重校）仍待现场；`ship_verdict=NOT_SHIPPABLE` 不变。

## 下一步（需用户拍板之一）

若要从清单里推进具体功能，每项都需先授权改固件/写板。最低风险、最贴低电范式的首选是 **F02 IMU 冻结提示**（上游已有 25 读阈值与 warn，判据源最完整，只需决定是否加声音）；其次是 **F01 舵机过温早提醒**（但阈值必须本机热成像实测后定，不可照搬上游）。
