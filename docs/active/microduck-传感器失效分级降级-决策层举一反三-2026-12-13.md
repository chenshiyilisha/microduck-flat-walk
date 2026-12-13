# MicroDuck 传感器失效分级降级（决策层举一反三）— 2026-12-13

## 0. 缘起与定位

用户「继续 + 举一反三」。上一轮 ToF 失效一手诊断（`microduck-ToF失效根因一手诊断-2026-12-13.md`）
暴露一个**决策层缺口**：现有 `md_visual_sensor_fusion_judge.py::arbitration_step()` 只有
`timeout_stale → STOP` 一刀切，无法表达「部分传感器失效时按剩余能力降级」。
本轮把这个缺口固化成可复用的**分级降级状态机判据**（纯离线、零板写）。

## 1. 一手依据（官方文档，查证 2026-12-13，不推演）

| 来源 | 关键事实 | 对本项目的含义 |
|---|---|---|
| Nav2 Range Sensor Layer | `no_readings_timeout`："若该层在此时长内未收到传感数据，警告并将该层标记为 **not current**" | 失效通道应被**剔除出融合**，不是假装有效、也不是全局停 |
| Nav2 Obstacle Layer | `observation_sources` / `expected_update_rate` / `combination_method=Max`：多源各自独立新鲜度判定后融合 | 多传感器独立判活， fusion 取有效源 |
| Nav2 CollisionMonitor `CostmapSource` | `source_timeout_ = Maximum time interval in which data is considered valid`；`getSourceData` 仅在 non-stale 时返回 true | 陈旧数据判无效 |
| PX4 failsafe（main/zh） | "if multiple failsafes are triggered, the higher-level action is taken"；降级阶梯 None→Warning→Hold→Return→Land→Disarm→Termination；`COM_POSCTL_NAVL` 按剩余能力降级（有高度估计→Altitude，否则 Stabilized/Descend） | 多故障取**最高严重度**；按**剩余能力**分级降级，不一刀切 |

URL：
- https://docs.nav2.org/configuration/packages/costmap-plugins/range.html
- https://docs.nav2.org/jazzy/configuration_and_development/configuration_guide/core_servers/costmap_2d/costmap_plugins/obstacle/
- https://api.nav2.org/nav2-rolling/html/classnav2__collision__monitor_1_1CostmapSource.html
- https://docs.px4.io/main/en/config/safety
- https://docs.px4.io/v1.17/zh/config/safety

## 2. 核心工程决策：online ≠ 可用（复用 ToF 诊断教训）

上一轮 ToF 诊断证明：`tof.stream` 订阅 `accepted=true`、`sensor=VL53L5CX`、`online=True`，
但**抓 0 帧**。所以通道可用性必须按「决策层能否真拿到数据」判定，不按「服务是否应答」：

```
tof_usable     = online AND frames>0 AND not stale
vision_usable  = bbox_available AND local_ipc AND not stale
```

- `online=True` 但 0 帧 ⇒ `tof_usable=False`（避免重蹈假绿）。
- bbox 有坐标但只在 WebRTC peer、无本地 RPC ⇒ 决策层拿不到 ⇒ `vision_usable=False`。
- stale（陈旧／超时）⇒ 通道剔除（Nav2 "not current"）。

## 3. 状态机（真值表）

```
HARD_LOCK        物理门关（torque off / 零位未重校 / 无 HOME）→ 全禁；与感知好坏无关
SAFE_STOP        物理门开 + 双通道均不可用 → 全禁（PX4 多故障取最高级）
DEGRADED_AVOID   物理门开 + ToF可用 + 视觉失效 → 仅几何避障（含双腿趋近）
DEGRADED_GAZE    物理门开 + ToF失效 + 视觉可用 → 仅注视跟随，禁双腿趋近（无距离避障）
FULL             物理门开 + 双通道可用 → 全能力
```

优先级：`物理门独立最高硬门 > 双失效 SAFE_STOP > 单通道分级降级 > FULL`。

能力允许集（allowed，是「能力允许」非「执行许可」）：
- `geometry_avoid`：ToF 8×8 几何避障（需距离）
- `gaze_follow`：bbox→头部注视跟随
- `head_motion`：`robot.look` 只动头颈
- `leg_motion`：双腿趋近（**仅 ToF 可用时放行**，纯视觉无距离不放行）

| phys_gate | tof_usable | vision_usable | level | allowed |
|---|---|---|---|---|
| 0 | * | * | HARD_LOCK | ∅ |
| 1 | 0 | 0 | SAFE_STOP | ∅ |
| 1 | 1 | 0 | DEGRADED_AVOID_ONLY | geometry_avoid, leg_motion |
| 1 | 0 | 1 | DEGRADED_GAZE_ONLY | gaze_follow, head_motion |
| 1 | 1 | 1 | FULL | 全部 |

## 4. 板级当前判决（据 12-13 一手证据，不臆测）

`BOARD_NOW`：tof_online=True、tof_frames=0、tof_stale=True；vision_bbox=True、
vision_local_ipc=False；phys_gate_ok=False（torque off + 零位未重校 + 无 HOME）。

⇒ `channels = {tof: False, vision: False}`，物理门关 ⇒ **`level = HARD_LOCK`**。
诚实不放绿：当前既无可用避障感知，物理门也未开，任何双腿动作都被硬门禁止。

## 5. 落地清单

- 判据工具：`.workbuddy/scripts/microduck-stable-motion/md_sensor_degradation_judge.py`
  - 自检 **10/10**（含 5 负对照：online≠可用、stale 剔除、无 IPC 不可用、双失效 SAFE_STOP、物理门 HARD_LOCK）
  - 真判 `SENSOR_DEGRADATION_JUDGE_OK`，板级映射 `HARD_LOCK`
- 证据：`.workbuddy/evidence/sensor-degradation-20261213.json`
- 门禁：`selftest_all.sh` §4.121（自检 10 + 真判 1 = 11 判据），工具数 79→80
- 台账：`tool-registry.json` 新增 `sensor-degradation`，判据合计 2797→2808

## 6. 诚实边界

- 纯离线状态机 + 官方文档锚核对；不连板、不发 intent、不驱动舵机、不写配置、不刷机。
- `allowed` 是能力允许集，**不是执行许可**；双腿动作仍需零位重校 + torque + HOME + 现场物理拍板。
- 阈值参数（`no_readings_timeout`、`source_timeout`）为工程初值，须现场标定，非一手定值。
- 真机按此状态机驱动避障/跟随的端到端效果未验证（物理门关 + 现场未测）。
- `ship_verdict = NOT_SHIPPABLE` 不变。
