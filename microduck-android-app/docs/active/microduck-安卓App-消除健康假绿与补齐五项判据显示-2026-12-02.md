# MicroDuck 安卓 App 消除健康假绿与补齐五项判据显示 · 2026-12-02

## 一、来源：从 `docs/active` 新文档里筛出的真缺口

用户问「docs/active 加了很多新文档，有没有值得借鉴的用于 app 完善」。通读 12-01/12-02 那批文档并逐条对照 App 代码后，真正值得落的不是"多加几个状态显示"，而是**两条假绿**和**五项验收判据里缺的两项**：

| # | 缺口 | 一手依据 |
|---|---|---|
| 1 | 健康页主板卡只写 `HEALTHY/DEGRADED`，但 `robot.healthy=true` 盖不住 `updaterd.service=inactive` | 板载 health 快照实证 H5/H6：`microduck-板载行为深挖-health快照实证-2026-12-02.md:38-39` —— "`/run/updaterd.sock` 不存在 … 不拉起它，`update apply` 的签名校验与健康门禁无从谈起"；"healthy 盖不住 updaterd inactive + socket error" |
| 2 | 健康页 IMU 卡 `ready=true` 就显示"就绪"，但停融合后 ready 仍 true | `duck-ipc-proto/src/lib.rs:3588-3593`，见 `microduck-最后一次深挖-gate运行时报告与安全键名纠偏-2026-12-02.md:32-35`：`FROZEN_RUN=25`，`frozen() = consecutive_stale_blocks >= 25`；且 `ImuHealth` 带 `#[serde(default)]`，**缺字段 ≠ 健康** |
| 3 | 五项验收里的 `gain` / `gz` 从未解析，App 只显示 fallen/policy | `microduck-最后一次深挖-…安全键名纠偏-2026-12-02.md:90`："验收：`fallen=false`、`gz≈-1`、`policy` 脱离 `held`、**`gain` 非空**、`max|joints−targets|≤0.07 rad`"；一手实证 `microduck-站立-全自动尝试与阻断报告-2026-12-01.md`：196/196 帧 `gain=null`、`gz` 范围 −0.073…+0.280（改 mount 后 → −1.0） |

明确**没有**照文档去改的：`limp_fall` 是 `robotd.toml` 配置键，与 App 消费的 wire 字段 `safety.limp` 不是一层——看到"键名纠偏"就改 App 解析会引入真 bug。

## 二、改动

原则：**判据放 core 单一真源，UI 只渲染；缺字段一律 UNVERIFIED，不填 0**。

| 文件 | 改动 |
|---|---|
| `core/.../HardwareMonitor.kt` | ①IMU 段：`ready=true` 时按 `imuConsecutiveStaleBlocks` 分三态——缺字段保持 UNKNOWN（原 `?: 0L` 会把缺字段判成 OK）、`0` 才 OK、`>0` WARN；②新增 `evaluateWithDiagnostics()`：在原 `evaluate()` 之上叠加 `system.services` 的 updaterd 前置。**原函数一字未动**，既有 35/35 门禁判据不受影响 |
| `core/.../RobotRepository.kt` | `refreshHealth()` 与 `refreshDiagnostics()` 都改调 `evaluateWithDiagnostics()`——诊断一到就立刻重算健康报告，不用等下一次 health 轮询 |
| `core/.../StateSnapshot.kt` | 加 `gain: Int?`（`Option<u16>`，null = 首次写入前）与 `gravity: List<Double>?`；新增 `gainText()` / `gravityText()`、接进 `summary()` / `hasAny()` |
| `MainActivity.kt` | 状态页 `STATE_LABELS` 加「增益 gain」「重力 gz」两格（实机数据，放在**状态帧区**而非 App 本地遥测区）；健康页主板卡/IMU 卡文字与 core 判据对齐——`HEALTHY · 服务不全` / `HEALTHY · 服务未核` / `就绪 · 陈旧 N 块` / `就绪 · 陈旧块未读到` |
| `core/src/test/.../CoreSelfTest.kt` | 新增 11 条带负对照的断言（736 = 原 725 + 11） |

## 三、🔴 一手查证救回的两个 bug（用户提醒「有问题记得查资料」后补查）

先按文档归纳写了一版，查一手源码发现两处会静默出错，已修：

1. **`UnitState` 是 snake_case 枚举，不是自由字符串**。`duck-ipc-proto/src/lib.rs:4249-4268` 明写 `active / restarting / failed / inactive / absent / unknown`，**没有 `running` 这个值**。我原写 `state == "active" || state == "running"` 会漏掉 `restarting`（重启中，OTA 同样不可用）；且源码注释特意区分 `unknown` =「问不到」与 `failed/inactive` =「确实没跑」。改为：`active`→OK、`unknown`→UNVERIFIED 不告警、其余非 active→WARN。
2. **`gravity` 带 `#[serde(default)]` ⇒ 旧版缺字段会变成 `[0,0,0]`**（`lib.rs:4004`）。原实现会把这个假值显示成 `gz=0.000 · |g|=0.000`，违反"缺字段不填 0"。改为：`|g| < 0.5` 视为未上报，显示「— 未读到（未上报）」；一手直立值 `[0,0,-1]` 模长≈1 不受影响。倾角口径在两份文档里分别是 `asin(gx/gy)` 与 `acos(-gz/|g|)`，**App 不做未确认推导**，只显示原始 `gz` 与模长。

## 四、验证

- core JVM 自检 **736/736**（新增 11 条均为负对照：缺 stale 字段不判 OK、stale=0 才 OK、updaterd inactive/restarting→WARN、unknown→UNVERIFIED、services 缺失→UNVERIFIED、原 evaluate 不被污染、空帧 gain=null、gravity 全零假值不显示）。
- 全量离线门禁 **19/19 ALL_PASS**（core 736、ui_modernization 13/13、firmware_ota 7/7、hardware_monitor 35/35、`apk-debug-isolation=DEBUG_ONLY_ISOLATION_CONFIRMED`）。
- 分步单跑（不 clean，规避 `lintVitalAnalyzeRelease` 的 daemon JVM 崩溃）：`assembleDebug` / `assembleRelease` / `lintDebug` 三项全绿。

## 五、边界（如实）

- 🔴 **真机目视未做**：`192.168.0.17` ping 2/2 丢包 + adb `offline` = `PRECONDITION_FAIL`，不据"搜不到"推断界面问题。新增两格与卡片文字只在离线编译/自检层验证。
- 🔴 `robot.busStatus` 站立门槛卡（原评估 Top #4）**未落地**：它是否经 BLE/TCP JSON-RPC 路由放行仍 UNVERIFIED，文档与代码都没有证据，盲接会造出永远"未读到"的卡片。
- 全部为只读展示改动，未执行任何写操作（init/enable/OTA apply）；`ship_verdict = NOT_SHIPPABLE` 不变。
