# MicroDuck「把能落地的落地」执行报告（2026-12-12）

## 任务来源

用户："把能落地的落地"。

承接上一轮《十五轮技术深挖借鉴审计》与《候选功能举一反三审计》——那两轮是知识层清单（可借 10 / 候选 8 全 NEEDS_APPROVAL），本轮不再只做审计，而是把其中**零副作用、无需拍板**的部分真正做成可运行、可复核的工具并真机/离线落地。

## 「能落地」的三层界定（项目纪律）

| 层 | 判据 | 本轮动作 |
|---|---|---|
| ✅ 可直接落地 | 板级只读 / 纯离线；不 intent、不写寄存器、不发声、不刷机、不动电机 | 已做 2 项（见下） |
| ⛔ 需独立拍板 | 改固件/刷机加提示、接 intent、上力/HOME/0x0B/写寄存器、换内核、加硬件 | 未做，列清单待批 |
| ⛔ 需物理现场 | 低压听感、走路非 limp 录帧、0x0B 零位重校、ToF 带盖、摆码、DualSense 配对 | 未做，仍 BLOCKED |

铁律不变：`COLLECTED≠PASS`、`REPLICA_OK≠已上线`、`Absent≠证据`、`accepted≠物理动作`；`ship_verdict=NOT_SHIPPABLE`。

## 落地项 1：板级只读探针（真机已采）

工具 `md_landing_board_probe.py`（经 `md_board_runner.py` 上传板上执行，零副作用），真机结果见
`.workbuddy/evidence/landing-board-probe-20261212.json`：

- **板子在线**：hostname=microduck，`healthy=true`，控制环 49.97–50.04Hz，runner_rc=0，hostkey MATCH（指纹锚校验通过）。
- **候选依赖字段 10/10 在板真实可读**（`robot.health` 只读快照）：

  | 字段 | 真机值 | 对应候选 |
  |---|---|---|
  | `battery.volts` / `percent` | 7.56V / 60% | 低电（已落地） |
  | `motors.max_c` / `hottest` | 17.0°C / left_hip_yaw | F01 舵机过温 |
  | `imu.consecutive_stale_blocks` / `ready` | 0 / true | F02 IMU 冻结 |
  | `bus.consecutive_errors` / `startup_failures` | 0 / 0 | F04 总线启动 |
  | `cpu_temp_c` | 55.6°C | F06 SoC 过热 |
  | `control_loop.achieved_hz` | 49.97Hz | F03 控制环 |

- **bootcount 归因核查（诚实结论）**：本板 `fw_printenv` 不存在（rc=-1）、mmc 启动无 `/proc/mtd` 分区、无 `/boot/*env*` 或 `fw_env.config` ⇒ **counter 读不到**，归因显式标 `UNVERIFIED_COUNTER_UNREADABLE`。这正印证上一轮轮13 的一手警示——U-Boot 官方承认"读 0 无法区分新设备与真零"，所以 `NRestarts=0` 不能当作"从未重启"的铁证。本工具**不伪造一个 PASS**。
- **DualSense 未配对**：板上仅 4 个 input event（dw_hdmi / hdmi_cec_key / bt-powerkey / rk805 pwrkey），无 `054c:0ce6` ⇒ PS5 遥控配对仍 BLOCKED（诚实记录，不假装可读）。
- 自检 **11/11**，真判 `LANDING_BOARD_OK`。`side_effects` 字段明写：read-only health + /proc + /boot；no intent/no write/no sound/no flash。

**边界**：字段可读只证明"可监测"（`COLLECTED≠PASS`），不证明任何提示功能已实现；本探针不发声、不改固件。

## 落地项 2：F02 IMU 冻结提示·预备判据（离线，未实现）

工具 `md_imu_frozen_warn_judge.py`，真判见
`.workbuddy/evidence/imu-frozen-warn-prep-20261212.json`。把候选审计里一手源最完整的 F02 做成与已落地低电判据同构的**预备判据**：

1. **源码锚**：`bus.rs` sha `a3b7ea94…`、`duck-ipc-proto/lib.rs` sha `74479b7c…`，加 8 个精确片段（`STALE_RUN_WARN=25`、`FROZEN_RUN=25`、`frozen()` 用 `>=`、`orientation is frozen` 日志等），删/改任一必红。
2. **阈值派生**：从 50Hz × 0.5s 派生 25 读，与两处常量核对，拒绝比率/窗口被偷偷改动。
3. **行为复刻**：Python 复刻冻结提示状态机 12 行真值表（首次触发 / 一次性 / 恢复清除 / 500 读冷却重发 / 未知 no-op）。自检还**抓出并修复了一个负数 stale_run 落入 Clear 分支的健壮性缺口**，现按 no-op 处理。

自检 **8/8**，真判 `IMU_FROZEN_PREP_OK`（12/12 真值表）。

**边界（最重要）**：`kind=PREPARATORY_JUDGE_NOT_IMPLEMENTED`。上游 `bus.rs` 只记日志、不发声；发声是新增行为，改固件需独立拍板。本工具**没有改 main.rs、没有刷机、没有发声**；跑的是 SPEC 的 Python 复刻而非 Rust 二进制。真机冻结发声仍 UNVERIFIED（需拍板改固件 + 注入冻结样本）。

## 固化与门禁

- 门禁新增 **§4.104**（板级只读探针：selftest 11 + 真证据 1 = **12**）、**§4.105**（F02 预备判据：selftest 8 + 真判 1 = **9**）。
- §4.61 硬编码 **60→62**（新增 2 工具），台账 **60→62 工具**、**2383→2404 判据**。
- 一致性判据 `tools=62 criteria=2404 gate_anchor=62 findings=[]` 全绿。
- 门禁接入方式：两项都用"离线 selftest + 核对真证据 JSON 关键不变量"，**不现场连板**——保证全量门禁可离线重复跑。
- 全量门禁验证：**rc=0 / ALL_SELFTESTS_PASS**（10 解析 + 29 判据 + 15 接线 + 静态守卫 + **2404 工具判据** + 回填 12 文件），无 FAIL；§4.104 / §4.105 通过。一致性判据 `tools=62 criteria=2404 gate_anchor=62 findings=[]`。

## 诚实边界

- 本轮是真落地，但落地的是**只读探针 + 离线预备判据**，不是"功能上线"。板子健康、字段可读、代码自洽都属 `COLLECTED`/`REPLICA_OK` 层，不等于任何提示功能已在板运行。
- 物理三项（低压听感、走路非 limp 录帧、0x0B 零位重校）仍待现场；`ship_verdict=NOT_SHIPPABLE` 不变。
- 全程零 intent、零电机写、零固件改动、零刷机。

## 仍需拍板才能落地的清单

| 候选 | 为什么需拍板 | 前置 |
|---|---|---|
| F02 IMU 冻结**发声** | 上游只记日志；发声是新增行为，要改 main.rs + 刷机 | 预备判据已就绪；需批改固件 + 注入冻结样本 |
| F01 舵机过温提示 | 阈值不可照搬（我方 2S vs 上游 3S），须本机带载/热成像实测 | 阈值实测 + 改固件 |
| F05 过流堵转 / F06 SoC 过热 / F03 控制环 / F04 总线启动 | 误报代价或打扰；healthy 已含部分判据 | 逐项定阈值 + 决定不打扰策略 |
| F07 开机/网络提示音 / F08 电量分级 | 声音语义需人耳确认；xiaozhi 仅二手旁证 | 拍板声音方案 |
| PS5 DualSense 遥控 | 板上未配对（本轮实测无 054c:0ce6）；手柄→intent 是动作面 | 现场配对 + 拍板 intent 链 |
| 物理三项 | 需现场（可控电源/上力非 limp 录帧/带载零位） | 用户现场配合 |

以上任一项要推进，需用户明确授权改固件/刷机或安排现场；本轮均未执行。
