# MicroDuck 开源借鉴：DuckBuddy 舵机热保护缺口 + ArduPilot Neural Mixer 策略切换对照（2026-12-11）

> 承接「继续查类似的开源机器人项目完善我的项目」。本轮按用户铁律「先完整拉仓再挖掘、官方/一手源码优先、有问题查资料」，
> codeload 整仓拉取两个此前未研究的项目到本地 `.upstream/`，基于完整源码逐文件分析，不靠 raw 逐文件猜测。
> 全程离线、零写板、零 intent、零 torque，`ship_verdict=NOT_SHIPPABLE` 不变。

## 1. 本轮新拉仓库

| 仓库 | 文件数 | 与本项目关系 | 一手价值 |
|---|---|---|---|
| `Animan-AI/DuckBuddy` | 637 | 几乎同线：Rust + 飞特 Feetech + Orange Pi + 基于 Pollen Microduck（`590b986b` 2026-08-27）的非官方扩展 | 舵机热保护 `ThermalGuard` 完整闭环 + 生命层 lifed；`UPSTREAM-CHANGES.md` 列出相对上游改的 37 文件（踩坑浓缩） |
| `virtualrobotix/Ardupilot-Neural-Mixer` | 935 | MicroDuck PPO 策略跑在 ArduPilot（ArduRover/UNO Q/Pixhawk），MuJoCo 当 SITL plant | 多策略实时切换（走/站/坐/滚/起身）+ robot-id guard + HIL 一致性工具链 |

两仓均落 `.upstream/DuckBuddy/`、`.upstream/Ardupilot-Neural-Mixer/`，tarball 保留便于重解压。

## 2. 核心发现：我方有温度遥测、无热保护消费逻辑（真缺口）

### 2.1 上游 DuckBuddy 的完整闭环（一手逐字核对）

- `duck-control/src/thermal.rs`：`ThermalEvent{Warn, WalkBlocked, WalkCleared, Sit}` + `ThermalGuard`。
  - **最热单点判定**：只看最热舵机，每热采样一次；`update(max_c)` 用滞回 `cooled = max_c < threshold - hysteresis`。
  - **分级事件**：warn（一次）、walk blocked/cleared（带滞回）、sit（一次触发，冷却后重新 armed）。
  - **健壮性**：`0` 阈值＝关断该动作；`!is_finite()`（NaN/inf）不改任何状态。
  - **7 个 Rust 单测**：冷舵机无事件、升温依次 warn→sit→walkblock、边界不抖动、单次采样跨全部阈值、sit 冷却才重新武装、0 关断、NaN 无副作用。
- `robotd/src/main.rs`（非孤立代码，三处接线）：
  - `:1532` 由 `[thermal]` 参数构造 `ThermalGuard::new(warn_c, walk_max_c, sit_c, hysteresis_c)`；
  - `:2424` `let too_hot = thermal.walk_blocked() || rest.active();` → 过热时**拒绝走路**；
  - `:1869` `if thermal_sit && !thermal.sit_hot()` → 触发坐下；`:3051` 事件日志 `ThermalEvent::{Warn,WalkBlocked,...}`。
- `robotd-params/src/lib.rs` + `deploy/robotd.toml`：阈值是**可配参数**，默认 `warn=55 / walk_max=65 / sit=0(关断) / hysteresis=5`。
- 实机依据（`thermal.rs` 头注释 + `tools/robot-tests/thermal_stats.py`）：HL-2915（3S）一次「1 分钟站 + 4–8 s 走」最热舵机升 6–8°C，连续 2–3 次到 58–61°C，歇 1.5 分钟从 61 降到 48°C；舵机自身寄存器 13=80°C 会锁存过温断电，中途切扭矩会摔机。

### 2.2 我方 control.48 现状（同源完整树 `@0791fcd`）

- `duck-control/src/bus.rs:592-628`：`present_input_voltage(144)` + `present_temperature(146)` 一次 `sync_read` 读回，注释明写「already in whole °C」。
- `robotd/src/main.rs:973 motor_thermal()` → `proto::MotorThermal{hottest, max_c, mean_c}`（`duck-ipc-proto/src/lib.rs:3660` 结构定义）。
- **扫描整棵固件树无任何 `ThermalGuard`/`ThermalEvent`/`WalkBlocked`/`too_hot`**：温度只上报遥测，没有任何消费逻辑。
- 结论：**遥测有、保护无**，是可落地的纯软件缺口（无需硬件、无需改 E-Stop 边界）。

### 2.3 思想可借 / 参数不可照搬（严格分层）

| 可借（结构/思想） | 不可照搬（参数/机型） |
|---|---|
| 最热舵机单点判定、分级事件、滞回防抖、sit 单次触发、NaN 不改状态、阈值可配关断、与走路许可接线 | HL-2915 的 55/65/60°C 阈值、6–8°C/min 温升、寄存器 13=80°C 属该机（3S、头部散热差）；我方 HD-1910（2S）必须按本机实测另定。**本轮不设阈值、不写固件。** |

诚实边界：上游实机温升曲线是上游证据，不是我方实机；软件保护（拒绝走/坐）不替代硬件过温断电；E-Stop 无硬件的边界仍成立。

## 3. 对照项目：ArduPilot Neural Mixer（策略切换，本轮不重复造判据）

- `scripts/policy_switch_test.py`（SITL 真跑）：`NNM_POLICY` 双槽切换——**走路中切换请求 deferred**（`deferred in MANUAL`，`PPO_SLOT` 保持 0）、HOLD 模式才允许切、切异机策略被拒（`reject other robot`）、切后 `PPO_FAIL=0` 且 `PGOZ<-0.9`。
- `tools/robots/getup_clip_check.py`：起身动作片段的关节限位/act_max/运动学回放/BAM 动力学校验（prone+supine 双侧）。
- 与我方关系：我方已有 `md_onnx_loadgate_judge.py`（加载时元数据契约：shape/layout/mouth/family）、`md_plan_freshness_judge.py`（plan sha+asof+FRESH）、policy 槽 `walk→VelStand` 已修（B13）。**「走路中不切策略、静止才切」这一 runtime 门控**是我方尚未单独固化的点，记入 backlog；本轮先聚焦热保护一个缺口，一次一个问题。
- 诚实边界：ArduPilot 固件 `ardupilot/` 子模块在 codeload tarball 中为空，robot-id guard 的**固件实现一手源码未拉到**，只有工具侧 SITL 测试脚本 + 文档（`build_catalog_docs.py:301-302`）为证 ⇒ 该项标 UNVERIFIED，不冒充一手已核。

## 4. 固化交付

- 新判据 `.workbuddy/scripts/microduck-stable-motion/md_thermal_guard_judge.py`：
  - 一手源码 sha+逐字锚 **5/5**（上游 thermal.rs / main.rs 接线 / params + 我方 bus.rs 遥测 / main.rs motor_thermal）。
  - Python 复刻 `ThermalGuard` 状态机，与原版 7 个 Rust 单测同构 **7/7** 通过。
  - 分层 `IDEAS / GAP / MATH / NOT_PORTABLE / BOUNDARY`；真判 `THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED` 11 项（8 PASS / 0 FAIL / 2 WARN / 1 UNVERIFIED）。
  - 自检 **14/14**：含抹上游锚/抹接线/声称我方已有保护/改坏滞回/照搬阈值/声称已实现|已刷机|已物理验证 共 8 类负对照全红。
- 门禁新增 §4.79；台账 34→**35 工具**、判据 2095→**2110**（+15 = selftest 14 + 真判 1，与门禁 `TOOL_CHECKS_TOTAL` 累计口径一致）；门禁 tools 硬编码同步 35。
- 证据 `.workbuddy/evidence/thermal-guard-20261211/thermal-guard-judge.json`。
- 统一门禁 `ALL_SELFTESTS_PASS rc=0`（见提交记录）。

## 5. 未闭环（需拍板/人在场，本轮按边界没做）

- 若要把热保护落到我方：`ThermalGuard` 状态机移植 + 阈值按 HD-1910 实测标定 + 接线 `too_hot` 拒绝走 + 全量单测/交叉编译 + 刷机 + 温升实测。属独立一笔「实现+标定」任务，需先拍板阈值来源与是否刷机。
- Neural Mixer 的 runtime「静止才切策略」门控：待下一轮单独挖（需先补拉 `ardupilot` 子模块拿固件一手源码）。
- 既往物理门（0x0B 重校零位、ToF 带盖标定、真机悬空/落地、AI plan-only）状态不变。

`ship_verdict=NOT_SHIPPABLE` 不变。
