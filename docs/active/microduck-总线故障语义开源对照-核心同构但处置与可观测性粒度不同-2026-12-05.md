# MicroDuck 总线故障语义开源对照：核心同构，差异在处置动作与可观测性粒度（2026-12-05）

_性质：离线一手源码 + 板证对照，零板写、零意图、零物理动作。门禁 §4.35，判据 1012→1030，rc=0。_

## 1 为什么做这次对照

第十轮做了低电量/PS5 重连/IMU/CBF-QP 对照，这一轮挑**不重复且对着当前板况**的方向：总线完全掉线（`healthy=false`、`degraded=true`、`startup_failures=5594`、15 ID 全 missing、`ticks=0`、padd FAILED）时，开源社区怎么做故障检测与处置，我们差在哪。

铁律先行：先查自己源码，不把已有当缺失（第十轮就差点把 `battery_empty_shutdown` 误判为缺失）。

## 2 查了什么（一手，带日期）

| 源 | 具体锚 |
|---|---|
| `dynamixel-community/dynamixel_hardware` issue #113（2026-12-05 查） | `read_error_tolerance=5` 连续读失败第 N 次→`ERROR`；`write_error_tolerance=5` 独立预算；`0`=never escalate 但仍计数告警；`on_error`=torque off + disconnect + controllers deactivated；`write()` 在 activation 后首次成功 read 前不发命令且 `reset_command()` 同步；NaN/inf 整批拒绝；重复 joint id 在 `on_init` 拒绝；per-joint torque tracking 只认 driver 确认 |
| `orcahand/orca_core` FeetechClient（main，2026-12-05 查） | `RLock` 串行整个 request+status；失败事务释放锁前 `_flush_input_buffer()`（迟到包不被后续事务误读）；`hardware_error_bits` 五位解码（input_voltage/angle_sensor/overheating/overcurrent/overload）；`STATUS_WARN_INTERVAL_S=5.0` 节流 + `take_hardware_alerts()`；`connect()` 不得让手变硬/移动/写 EEPROM |
| ROS2 官方 `design.ros2.org/articles/node_lifecycle.html`（2026-12-05 查） | 4 主状态 Unconfigured/Inactive/Active/Finalized + 6 过渡态（含 ErrorProcessing）；Inactive 不读不处理不应答；外部监督触发转换，错误转换本地发起 |
| control48 板上同源源码（build `replica-imu-verify-control.48`） | `deploy/robotd.toml [update_gate]`、`duck-control/src/feetech.rs`（SyncTrace/Decoder/accept_sync_status/for_startup/adopt_torque_state/verify_torque）、`robotd/src/main.rs`（unhealthy/degraded 双闭包、health 门） |

## 3 分层结论（关键：不是「缺功能」）

| 分类 | 项目 | 本地一手锚 | 开源对照 |
|---|---|---|---|
| SAME | 连续读失败升级 | `[update_gate] max_consecutive_errors=10` → `errors >= self.max_consecutive_errors` → `unhealthy("N consecutive bus read failures")` | `read_error_tolerance=5` → `ERROR`；阈值不同机制同构 |
| SAME | 迟到应答防护 | `SyncTrace.complete_but_late` / `accepted_complete_but_late` / `late_bytes`，只收 deadline 内完整帧 | `_flush_input_buffer()` 刷缓冲；语义同为不让迟到包被当当前应答 |
| SAME | 舵机错误位检测 | `Decoder` 取 `error: self.bytes[4]`，`accept_sync_status` 对 `status.error != 0` 整帧报错 | `hardware_error_bits` 五位解码（粒度不同，见下） |
| SAME | 首读前不写 + 扭矩实证 | `for_startup` "Construct without UART traffic, targets disabled until explicit"、`adopt_torque_state` 读 reg40、`verify_torque` 回读 | write guard + connect purity |
| SAME | 健康二维分离 | `let unhealthy` / `let degraded` 双闭包；`update_gate` 注释明写 battery/temperature/loop/bus 不得进入 verdict | ROS2 软件状态≠物理状态的同构约束 |
| DIFFERENT | 错误处置动作 | `unhealthy` → 更新系统回滚判定，**不直接断力** | `on_error` → torque off + disconnect + deactivate |
| ENHANCEMENT | 错误位可观测粒度 | `error!=0` 整帧失败，不区分欠压/过流/过载 | 五位解码 + `take_hardware_alerts()` + 5s 节流 |
| ENHANCEMENT/UNVERIFIED | 写方向独立预算 | 稀疏快照只见读方向 `consecutive_errors`，未见 `consecutive_write_errors` | `write_error_tolerance=5` 独立计数 |
| OUR_STRENGTH | 板级故障不污染发布判据 | `no robot on the motor bus after` 走 `degraded`；`a release must never be rolled back for the state of the board it landed on` | 可直接回馈上游 lifecycle 实践 |

## 4 诚实边界与订正

1. **不是缺失**：核心检测机制几乎全有——MicroDuck 与 Dynamixel/Feetech 开源栈是同源血统，差别在粒度和处置，不在有无。
2. **DIFFERENT 不等于更好/更差**：开源 `on_error` 自主断力是 fail-safe，但双足跌倒场景自主断力本身有代价；是否引入须单独评估 + 用户拍板，本次不改。
3. **UNVERIFIED 不等于缺失**：control48 本地是稀疏源码快照，未见写方向独立计数不能断言板上没有；按 `Absent fields are not evidence` 标 UNVERIFIED。
4. **board reason 与源码吻合**：板证 `reason=motor bus startup: bus transaction failed: torque readback at register 40: ... Sync Read timeout; missing IDs [...]` 正是 `main.rs` 的 `degraded("motor bus startup: {error}")` 分支——板级故障正确降级，不误触发 release 回滚。
5. **启动门组合不是矛盾读数**：`startup_failures=5594` + `consecutive_errors=0` + `ticks=0` 表示启动阶段失败累加但控制循环未启动；读失败计数只在 loop 里更新，所以为 0。已固化为判据 `board_startup_gate_combination_valid`，避免未来误判为矛盾。

## 5 固化交付

- 判定器 `md_bus_fault_semantics_judge.py`：13 真判据（SAME 5 / DIFFERENT 1 / ENHANCEMENT 2 / OUR_STRENGTH 1 / BOARD 3 / META 1），selftest 5/5（4 负对照全红）
- 证据 `bus-fault-semantics-audit.json`：`BUS_FAULT_SEMANTICS_AUDIT_OK`，13 PASS / 0 FAIL
- 门禁 §4.35，判据 **1012→1030**，全量 `ALL_SELFTESTS_PASS`，`GATE_RC=0`
- 踩坑：判据初版 `Audit.add()` 多传一个 `True`（9 处笔误）；板证 `startup_failures` 藏在 `health.out` 的 JSON-RPC 字符串里（`find` 找不到键）⇒ 加 `health_fields()` 解析；事实锚计数 15 写错（实际 13）；负对照构造漏 JSON 冒号后空格导致替换未生效（假负对照）。

## 6 未闭环（需物理/用户）

- 总线恢复：15 ID 全 missing、padd FAILED；这是硬件/供电/接线侧问题，软件审计不能替代
- DIFFERENT/ENHANCEMENT 项若落地需用户拍板，且须先恢复总线
- 物理门仍全关（零位样机指纹、homed/torque/policy 全 false）
- `ship_verdict=NOT_SHIPPABLE` 不变
