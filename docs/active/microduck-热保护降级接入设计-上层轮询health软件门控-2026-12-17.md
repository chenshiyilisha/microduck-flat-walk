# MicroDuck 热保护降级接入设计：上层轮询 robot.health 的软件门控（2026-12-17）

> 承接「把能做的都做了」+ 上一轮《还能加什么功能》盘点出的头号软件真缺口 **ThermalGuard**。
> 已有判据 `md_thermal_guard_judge.py`（台账 `thermal-guard`、门禁 §4.79、14/14 自检、真判 `THERMAL_GAP_IDENTIFIED_NOT_IMPLEMENTED`）
> 坐实了「遥测有、保护无」。本文不重复造判据，只回答一个工程问题：**不改固件、不刷机，能否用板上现有只读 RPC 把保护补上？**
> 全程离线；板当前不在线；零 intent、零 torque、零写板；`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 结论先行

| 问题 | 结论 |
|---|---|
| 板上有没有温度数据？ | **有**。`robot.health.robot.motors{hottest,max_c,mean_c}` 只读方法实测有（12-06 blackbox preflight / 12-13 battery-swap 板证），固件 `motor_thermal()` 持续更新。 |
| 固件有没有热保护消费？ | **没有**。判据一手坐实：整棵 control.48 树无 `ThermalGuard`/`WalkBlocked`/`too_hot`，温度只上报。 |
| 能不改固件补保护吗？ | **能，且只能在上层做**。走 `robot.health` 轮询 + 软件门控走路 intent，不碰固件、不碰扭矩、不碰 E-Stop 边界。 |
| 能塞进 autod 的 state 流吗？ | **不能**。subscribe 流的 13 类字段（A6 判据）不含温度；autod 看不到 motors，只能在自己进程里独立轮询 health。 |
| 现在就上板吗？ | **不**。阈值须本机实测标定（上游 HL-2915 的 55/65°C 不可照搬），且板不在线。本文是设计 + 到场清单，不是执行。 |

## 1. 一手依据（可复核锚点）

| 事实 | 一手来源 |
|---|---|
| 温度遥测路径 | `firmware/duck-control/src/bus.rs:592-628`：寄存器 144(电压)/146(温度) 一次 `sync_read`，注释明写 "already in whole °C" |
| 遥测出口 | `firmware/robotd/src/main.rs:973 motor_thermal()` → `proto::MotorThermal{hottest,max_c,mean_c}`（`duck-ipc-proto/src/lib.rs:3691`） |
| 板上可读 | `robot.health` 只读 RPC 回包 `robot.motors`，实板证据 `.workbuddy/evidence/blackbox-install-preflight-20261206.json`（`max_c=23.0/hottest=left_hip_yaw`）与 `battery-swap-probe-20261214-2041.json` |
| 参考状态机 | `.upstream/DuckBuddy/duck-control/src/thermal.rs`：`ThermalEvent{Warn,WalkBlocked,WalkCleared,Sit}` + 滞回 + 0 阈值关断 + NaN 不改写；Python 复刻 7/7 单测已过（见热保护判据） |
| 流里无温度 | A6 判据 `REQUIRED_FIELDS` 13 项（policy/fallen/gravity/source/limited_by/hearing/autonomous/laser/soccer/odom/joints/t_ns/t）无 motors |
| 已知不可照搬 | 上游 HL-2915（3S）55/65/60°C、6–8°C/min、寄存器 13=80°C 过温锁存属该机；我方 HD-1910（2S）须实测另定 |

## 2. 降级接入架构（三层，全部上层软件）

```
┌───────────────────── 上层（主机 / autod 进程，可改） ─────────────────────┐
│                                                                            │
│  [T1 采样]  robot.health 只读轮询 (建议 1–2 Hz，非 50Hz 控制环)            │
│      └─> 取 robot.motors.max_c + hottest；NaN/缺字段 → 不改状态            │
│                          │                                                │
│  [T2 状态机] ThermalGuard 软件复刻（判据里已实现 7/7）                     │
│      warn / walk_blocked / sit 三级 + 滞回；阈值 config 可配；0=关断        │
│                          │                                                │
│  [T3 门控]  走路许可 = 上层自主决策的软开关                                │
│      walk_blocked=true → 自主侧不再下发新的 robot.move 速度（软件不发）    │
│      清障（max_c < warn - hysteresis）→ WalkCleared → 恢复下发            │
│                                                                            │
└────────────────────────────────────────────────────────────────────────────┘
              │ 只读                                    │ 自主 intent（已有通道）
              ▼                                        ▼
     robot.health (unix sock)                  robot.move / robot.stop / robot.do
     ── 板上固件，本设计不改 ──
```

**为什么只能这样**：固件无消费逻辑、A6 证实 state 流无温度 ⇒ 温度只能从 `robot.health` 拿；
保护动作只能落在"上层是否下发走路速度"这个**已经在的自主软件通道**上。这是唯一不用刷机的切入点。

## 3. 三级事件映射（思想借自 DuckBuddy，参数本机标定）

| 事件 | 触发（阈值本机标定，此处用占位符） | 上层动作 | 对应判据状态 |
|---|---|---|---|
| `Warn` | `max_c ≥ T_warn`（一次） | 记日志/告警，不阻断 | warn armed |
| `WalkBlocked` | `max_c ≥ T_walk`（滞回防冻） | 自主侧停止下发新 `robot.move`；可发 `robot.stop` | `walk_blocked()` |
| `WalkCleared` | `max_c < T_walk − H`（滞回） | 恢复自主下发走路速度 | cooled |
| `Sit` | `max_c ≥ T_sit`（**默认 0=关断**） | 上层发 `robot.do(sit)`；冷却后才重新 armed | `sit_hot()` + arm |

健壮性铁律（照搬思想，不照搬参数）：`0` 阈值 = 关断该级；`NaN/inf` 不改任何状态；
滞回防抖；sit 单次触发不重复。

## 4. 阈值标定计划（到场做，不在离线定死）

1. 板上只读 `robot.health`，静置 5 min 记录 `motors.max_c` 基线（HD-1910 2S 室温基线待测）。
2. 站立 + 短走循环（每次 4–8 s），记录最热单点温升曲线与峰值。
3. 由本机曲线反推 `T_warn/T_walk/T_sit/H`，**不用上游 55/65/60**。
4. 先只开 `Warn`（T_walk=T_sit=0 关断）跑观察期，确认无误报再逐级启用。
5. 全程硬件过温锁存（舵机寄存器 13=80°C）仍是最后防线——**软件保护不替代硬件断电**。

## 5. 边界与诚实声明

- 本设计**零改动落板**：不改固件、不刷机、不写寄存器、不改 E-Stop 边界。
- 门控只作用于**上层自主软件下发**；若人在用手柄直接开车，此软门控拦不住（手柄是独立 intent 源）——这是设计边界，非缺陷。
- 阈值未标定前，`T_*` 全是占位符；严禁把上游数字填进来当既有结论。
- `robot.health` 轮询频率须低于控制环（建议 1–2 Hz），避免给 board 增加负载。
- 板当前不在线；`Sit` 动作会改变物理姿态，启用属**现场拍板**，本设计默认关断。
- `ship_verdict=NOT_SHIPPABLE` 不变。

## 6. 到场执行清单（只读起步）

- [ ] 板在线后 `robot.health` 只读抓 20 帧，确认 `motors.max_c` 有值、非 NaN
- [ ] 静置 5 min 记基线温升
- [ ] 站立+短走循环记最热单点曲线（配合已固化的走路/强推执行单）
- [ ] 用本机曲线定 `T_warn/T_walk/H`，`T_sit=0` 先关断
- [ ] 只开 Warn 观察期 → 无误报 → 再评估开 WalkBlocked
- [ ] Sit/WalkBlocked 启用前单独拍板
