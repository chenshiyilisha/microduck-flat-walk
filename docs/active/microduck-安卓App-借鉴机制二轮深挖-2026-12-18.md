# 安卓 App 借鉴机制 · 二轮深挖（2026-12-18）

> 上一轮从 7 仓借了 4 个机制（摔倒预测 / 执行时序归因 / 低电断链 / NaN 拒绝+相对限位）。
> 本轮换角度：① 把同构兄弟仓 wonderduck 里上一轮**没拉**的状态页相关源码拉全（16 个文件）；
> ② 补飞控地面站（PX4 / QGroundControl / Betaflight）与 ROS diagnostics 的成熟模式。
> 本轮 **只读调研，零 Kotlin 改动、零门禁改动、零板写**。

---

## 0. 结论先行

又找到 **14 条能落到 App 的新机制**（P0 六条、P1 八条），其中三条最值钱：

1. **固定 4 灯告警条会静默吞掉第 5 条以后的告警** —— 飞控 OSD 的老坑，必须加「+N」折叠提示，并用稳定 ID 而非文案做告警 key。
2. **`Severity` 只有 `OK/WARN/CRITICAL/UNKNOWN`，没有独立 STALE** —— 「曾读到但过期」和「从未读到」被混成一种，ROS diagnostics 把 STALE 当第四级、组内取最严，正好补这个洞。
3. **姿态仪缩放会「呼吸」** —— wonderduck 用包围球半径做固定缩放（所有姿态同一比例），再加一根前缘鼻标让朝向不用猜，渲染与 600Hz IMU 采样解耦到 30Hz。这三件事正好是之前姿态仪打磨时没覆盖的。

另外有一个**反直觉的坑**：wonderduck 的速率统计只在「有活动」的窗口内算，静止期不进窗口——否则人一停手，App 的 loopHz 趋势线就会显示假掉速。

---

## 1. 一手来源与许可

| 来源 | 许可 | 本轮取用方式 |
|---|---|---|
| `Hiwonder/wonderduck` | Apache-2.0 | contents API 精确拉 16 个源文件（逐文件 sha 见证据 JSON），只读 |
| `mavlink/qgroundcontrol` | Apache-2.0 | 官方文档 + `HealthAndArmingCheckReport.cc` / issue #15264 |
| `PX4/PX4-Autopilot` | BSD-3-Clause | `pre_flight_checks` / `FailsafeFlags` / failsafe 设计与 issue |
| `betaflight/betaflight` | **GPL-3.0** | **红线：只借设计思想，零代码拷贝** |
| `ros/diagnostics` | ROS Index 标 BSD-3-Clause（GitHub API 返 NOASSERTION） | changelog 4.0.7 / ROSCon 2024 演讲，零代码拷贝 |

证据文件：`.workbuddy/evidence/deep-borrow-review-20261218.json`（16 条带 file:line 的证据 + 16 个源码 sha）。
源码落点：`.upstream/review-20261218/wonderduck-deep/`。

---

## 2. P0 —— 建议优先落地的六条

| # | 机制（来源 file:line） | App 具体落点 | 边界 |
|---|---|---|---|
| W1 | 姿态图固定包围球缩放、前缘鼻标、33ms 渲染节流（wonderduck `imu_view.rs:44-56, 130-132`；`monitor.rs:84-88`） | `HoloRenderer` / `DuckModelGeometry` 换固定缩放；加前向标识；姿态重绘解耦到 ~30Hz | 不搬 pad 的毫米坐标与配色 |
| W2 | 传感器状态区分「没有」/「还没出帧」，且给原因；早订阅仍 accepted（wonderduck `tof/status.rs:29-32, 44-49, 56-58`） | 「未读到」拆成「尚未出帧 / 不可用(带原因) / 读到但过期」三态 | 文案自定义 |
| W3 | 快照过期发布侧直接丢弃；一轮扫描全字段新鲜才算完整帧；失败计数汇总（wonderduck `telemetry.rs:181, 73-79, 167-168`） | 新鲜度闸门从 UI 前移到数据生产层；一帧多字段同源同窗；重复失败汇总 | 2×control_period 是它机参数，用自己的窗口推导 |
| W4 | 主状态流结束才致命，副连接失败非致命但原因每次重试都上报（wonderduck `monitor.rs:275-309, 533-535`） | BLE 主链路 vs ToF/视频/健康轮询分离严重度；副链路原因驻留而非一次性 toast | 按 App 自身契约判定 |
| F1 | 三态就绪 + 可展开全量检查报告 + 每条修复建议；需求位×状态位算可用动作；稳定 ID 做 key（PX4 `pre_flight_checks` / QGC issue #15264） | 告警条加「就绪 / 受限 / 不可用」入口，点开列全部检查项；动作按钮按「任务需要×当前可用」灰掉并说明原因 | 区分 arm 前 / 运行中两套判定（QGC `canStartMission` 误用 `canArm` 是反面教材） |
| R1 | STALE 独立第四级；组内取最严，任一子项 stale 则组级 stale（ROS `DiagnosticLevel` = `status_item.h`；changelog 4.0.7 #593；ROSCon 2024） | `Severity` 增 `STALE`，与 `UNKNOWN`（从未读到）严格区分；分组卡片头显示组内最高级并标退化子项 | 不引入 ROS 消息类型 |

---

## 3. P1 —— 值得排期的八条

| # | 机制（来源） | App 具体落点 |
|---|---|---|
| F2 | 动作严重度全序、多触发取更严、可取消 hold 倒计时；`delay`≠`defer`（PX4 failsafe / issue #27639）；链路超时三层分离、任意有效消息重置、高延迟豁免（QGC `VehicleLinkManager.h:84-85`） | 安全动作定义全序与冲突裁决；危险动作前可取消倒计时；连接判定拆连接级/会话级/动作级——项目已有的 `--defer-by` 多变量教训正好印证 delay≠defer |
| F3 | 单告警槽优先级瀑布首中即停，但必须给「还有 N 条」；闪烁/颜色由**当前显示的那条**决定（Betaflight docs + commit `38c940c`） | 活跃告警 >4 必须显示 `+N`；灯的颜色按该灯当前项，不按全局状态推导（GPL-3.0 只借思想） |
| W5 | 模式切换 settle 滞回：命令归零后连续 200ms 稳定才放行，非零立刻回退，4s 超时兜底（wonderduck `status_stop.rs:5, 19-29, 36-46`） | 手动/自动切换与「启用策略」按钮加稳定窗与兜底，防误触抖动 |
| W6 | 完成态三值 `Verified / Pending / Unverified`，掉线 waiter 不取消已发起请求（wonderduck `emergency_relax.rs:19-20, 44-57`） | 急停/释放按钮不用单个 bool，改三态并写后回读；未验证不得显示成功 |
| W7 | 故障带结构化线证据 + `signature()` 去重 key；原因分 timeout/response/status（wonderduck `read_diagnostic.rs:5-10, 19-46`） | 连接失败面板给帧计数/序号等可得证据；告警按签名去重不按文案 |
| W8 | 速率只在有活动窗口内算；静默分 Notable/PastTheDeadman/Idle/Arriving 四级（wonderduck `monitor.rs:1205-1232`） | `loopHz` 趋势线排除暂停/空闲窗口，避免假掉速；新鲜度两级扩到四级语义 |
| W9 | 未知告警 token 原样透传；多行原因在一行槽位只取首行（wonderduck `monitor.rs:3101-3112`） | 未知告警码原样显示并标「未知来源」；告警条摘要取首行，详情在展开区 |
| R2 | 每组件指标 <10、最好 2-3；WARN=可继续、ERROR=不可继续；诊断与日志分开，关键诊断本身要被测（ROSCon 2024） | 状态页每组件指标收敛；文案统一写「能否继续操作」；关键诊断纳入 CoreSelfTest |

---

## 4. P2 —— 只作参照，不作 App 落点

- **W10** 未完成事务留 journal + boot_id 校验、配置 staged+rename+fsync 幂等升级、控制线程 nice 提权并 `SCHED_RESET_ON_FORK`（wonderduck `status_bus.rs` / `device_version.rs` / `control_scheduling.rs`）：项目无实体机器人、无 daemon 路径，只借「未完成留标记、幂等升级」思想。
- **F4** 摄像头 2Hz 轮询而非 30Hz、心跳频率与丢包容忍由信道决定、故障组件不该继续广播心跳（wonderduck `monitor.rs:110-115` + MAVLink heartbeat docs）：等 WebRTC 视频接入时再参考节流。

---

## 5. App 已落地、明确不重复（7 项）

1. 1s Handler tick 让 age 在无新帧时继续增长（等价于 wonderduck `IDLE_REDRAW=250ms`）
2. `HardwareMonitor.HwThresholds.HEALTH_STALE_MS = 6000`（与 wonderduck 一致）
3. 固定 4 灯告警槽 + core `severityOf` 单一真源，布局不位移
4. `STATE_FRESH_WARN_MS=2000 / STATE_FRESH_BAD_MS=5000` 新鲜度着色
5. `MetricHistory` 30 点环形缓冲 + 缺值/NaN/Infinity 丢点 + `SparklineView` 无历史弱中心线
6. `UNVERIFIED != PASS` / Mock 不冒充实机 / 缺字段显示「未读到」——上轮已锁门禁
7. NaN 拒绝 + 相对限位 / 摔倒预测 / 断连续性 / 执行时序归因——上轮 `BorrowedMechanisms`

> 注：第 3 项「固定 4 灯」本身是优点（布局不位移），但**容量只有 4** 是洞，F3 补的就是这个洞，不算重复。

---

## 6. 如果决定落地，建议的门禁方式

沿用上一轮的「参考模型 + 负对照 + SOURCE_ONLY」三段式，不另起炉灶：

- 新机制进 `BorrowedMechanisms.kt` 的新 object，阈值全部 `REF_` 前缀 + 调用方传入，标注来源机型与「须现场标定」。
- `ResearchCriteria.kt` 新增判据一律 `Verifiability.SOURCE_ONLY`，不冒充 `ON_DEVICE`。
- `check_borrowed_mechanisms.py` 增加结构锚点与篡改负对照（改坏必红），`CoreSelfTest` 真跑 selftest。
- 每条正向断言配负对照（项目铁律：只见过绿的判据不是证据）。
- 改完跑全量门禁 + assembleDebug/lintDebug；部署侧以 `dance_to_timeline.py` 数据为准的规则与本 App 无关，不适用。

---

## 7. 边界

- 本轮**没有改任何代码**，因此 `ship_verdict = NOT_SHIPPABLE` 不变。
- 所有外部阈值（200ms / 6s / 3.5s / 30% / 2Hz 等）都是**他机工程值**，不是本项目定值；落地时必须由调用方传入并现场标定。
- Betaflight 是 GPL-3.0：只借设计思想，零代码拷贝。
- 同源 ≠ 同机：wonderduck 的舵机（HX-08LCM 磁编）、IMU、固件代与本项目不同，禁止直接替换数值。
