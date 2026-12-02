# MicroDuck 安卓 App：飞行仪表 C 风 + 监控大屏三要素落地（2026-12-02）

## 1. 本次范围

承接用户「整个 App 从零大改 → C 暗色飞行仪表风」与「监测参考现在流行的监控大屏」的选择。
本轮把用户选中的三项监控大屏元素按风险从低到高全部落地：

1. **数据新鲜度标注**
2. **迷你趋势线 + 真实历史缓冲**
3. **姿态仪（3D 鸭子从健康页移到主飞行页）**

同时完成此前已启动但未收尾的 C 风格基础项：色板 token、单行顶栏、飞行仪表告警灯条。

> 边界：这一轮**没有**把底部 4 tab 改成「飞行 / 菜单 / 遥控」三键，也**没有**把健康/设置/终端收进抽屉；那是后续架构重构任务。本文不把当前状态冒充成完整新架构已交付。

## 2. 设计依据

- Grafana Stat 面板一手说明：Stat = 一个大数 + optional graph sparkline，颜色由阈值控制。
  <https://grafana.com/grafana/plugins/stat/>（2026-12-02 核验）。
- Grafana dashboards 原则：dashboard 要讲故事、降低认知负担、只在症状上告警、颜色要有意义（前轮已核验）。
- 用户硬约束：顶部标题栏太高、太占空间；新界面不能这么设计。
- 项目铁律：`UNVERIFIED != PASS`、`COLLECTED != PASS`；缺字段显示「未读到/无历史/无帧」，绝不补 0。

## 3. 落地内容

### 3.1 C 风格基础

- `styles.xml`：近黑底 `#0B1013`，青绿正常态 `#4FD1B0`，琥珀 Mock/警告 `#E0B84A`，红告警 `#E24B4A`；圆角 token 6/8/12dp。
- `MainActivity.buildAppBar()`：旧四层约 96dp 压成单行约 44dp（MD 标识 + 页面小名 + 状态灯 + 来源 chip），`MaterialToolbar` 与 `contentDescription="MicroDuck 控制台"` 保留。
- 告警灯条：`LINK / BATT / SRV / IMU` 四灯，颜色只来自 `RobotParts.severityArgb(r.severityOf(part))`；无报告时灰，不默认绿。

### 3.2 数据新鲜度

- 新字段 `stateFreshnessText`，与「实机状态帧」来源行同排。
- 唯一数据源：`MainViewModel.UiState.lastStateMs` + 本机时钟；不用心跳数/本地遥测计数冒充实机帧。
- 阈值：`<2s` 青绿，`2–5s` 琥珀，`≥5s` 红；无帧/无时间戳显示灰色「新鲜度 · 无帧」。
- 时钟回拨/未来时间戳钳到 `0s`，不出现负数新鲜度。
- 实时帧停滞时来源行同步变色；无帧路径保持原有灰与「当前无状态帧」硬串。

### 3.3 迷你趋势线

- 新增 `core/.../MetricHistory.kt`：容量 30 的环形缓冲；`null / NaN / Infinity` 全部丢点；`values()` 返回副本；`clear()` 用于重连清场。
- `MainViewModel` 按 1s 采样两条真实序列：
  - 控制环 `loopHz`（`0 Hz` 是首窗未闭合，不入趋势）；
  - 电流峰值 `currentsMa.maxOrNull()`（null/empty 是未上报，不入趋势）。
- 新增 `app/.../ui/SparklineView.kt`：纯 Canvas 绘制大数下方的小趋势线；少于 2 点只画弱中心线，文本显示「— 无历史」，不画假平线。
- 颜色由调用方从 `md_*` token 传入；View 内不硬编码语义色。
- 采样窗口约 30s；每 1s 一帧，避免几十 Hz 状态帧把窗口瞬间填满。

### 3.4 姿态仪

- `DuckModelView` 从健康页迁到主飞行页（状态页），健康页不再重复同一模型。
- 主飞行页容器高度 160dp，文案明确：
  - 「机体姿态仪 · 部件状态着色（拖动旋转）」
  - 「姿态角未解算 · 不把自转当 IMU 读数」
- `showPage()` 旋转开关从 `i == 1` 改为 `i == 0`，1s tick 也只在该页推进模型。
- 诚实边界：现有 3D 模型是**部件健康状态可视化 + 可拖动旋转**，不是由 IMU 解算的姿态角。项目一手资料对重力角公式存在两种口径（`asin(gx/gy)` 与 `acos(-gz/|g|)`），未确认前不画假地平线、不把 6°/s 自转冒充真实姿态。

## 4. 门禁与验证

- `tools/check_ui_modernization.py`：新增新鲜度文案、渲染链、2s/5s 阈值、`MetricHistory`、`SparklineView`、两条历史字段、`— 无历史` 的静态判据；负对照 20/20。
- `tools/check_hardware_monitor.py`：旋转绑定从「健康页」改为「主飞行页」，新增「仍绑健康页必红」负对照；36/36。
- `CoreSelfTest`：新增 `testMetricHistory()` 8 条（空缓冲、NaN/Infinity/缺值、环形淘汰、副本隔离、clear、StateSnapshot 未上报不入趋势），最终 **744/744**。
  - 注：首轮曾出现一次既有 `pending 幂等重放` 时序抖动（743/1，失败项无文案）；复跑与全量门禁均为 744/0。该抖动未在本轮修复，记录在此不掩盖。
- 编译：`assembleDebug`、`assembleRelease`、`lintDebug` 分步全部 BUILD SUCCESSFUL。
  - release 的 R8 Kotlin metadata warning 是既有工具链版本告警，未导致失败。
- 统一门禁：`check_all_app_gates.py` → `VERDICT = ALL_PASS`，含 core JVM 744/744 与 debug/release 产物隔离确认。
- 真机：本轮**未验收**。此前无线 `192.168.0.17:5555` 与 `192.168.1.199:5555` 均不通，USB 设备也不在；顶栏压缩、新鲜度配色、趋势线与姿态仪位置仍需真机目视确认。

## 5. 变更文件

- `microduck-android-app/app/src/main/res/values/styles.xml`
- `microduck-android-app/app/src/main/kotlin/io/microduck/app/MainActivity.kt`
- `microduck-android-app/app/src/main/kotlin/io/microduck/app/MainViewModel.kt`
- `microduck-android-app/app/src/main/kotlin/io/microduck/app/ui/SparklineView.kt`（新增）
- `microduck-android-app/core/src/main/kotlin/io/microduck/app/core/MetricHistory.kt`（新增）
- `microduck-android-app/core/src/test/kotlin/io/microduck/app/core/CoreSelfTest.kt`
- `microduck-android-app/tools/check_ui_modernization.py`
- `microduck-android-app/tools/check_hardware_monitor.py`

## 6. 下一步

1. 真机目视：顶栏高度、告警灯条、新鲜度颜色、趋势线无历史态、姿态仪位置与拖动。
2. 完成新架构：底部 4 tab → 飞行/菜单/遥控三键；健康/设置/终端进抽屉；随架构重写 `device_ui_check.py`。
3. 若要姿态角成为真判据，先确认 IMU/重力角的一手口径，再在 core 加独立算法互算与负对照。
