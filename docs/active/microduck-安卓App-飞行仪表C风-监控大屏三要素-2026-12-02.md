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

## 7. 真机目视补验（2026-12-02 16:36–16:40，USB `10CE3T12D40011F`）

设备：Android 16 / 1260×2800 / USB 连接成功（`adb devices` = `device`）；安装 `app-debug.apk`（16:25 编译）并重启 App。截图存于 `microduck-android-app/build/verify-01…11*.png`。

**通过项：**

- 顶栏：单行约 44dp，`MD 状态 手动 · READY` + 右侧 MOCK chip，1px 分隔线；不再占大空间（用户 2026-12-02 反馈「顶栏太高」已解）。
- 告警灯条：LINK 青绿、BATT/SRV/IMU 暗灰（Mock 无实机帧，按 `severityOf` 缺数据显示未读到）。
- 新鲜度：`新鲜度 · 无帧`，无实机帧时不伪造.elapsed；与「当前无状态帧」并列。
- 趋势线：`控制环趋势`/`电流峰值趋势` 均显示 `— 无历史` + 弱中心线，无假平线。
- 3D 鸭子：主飞行页渲染正常（青色线框 + 网格地面 + `机体姿态仪 · 部件状态着色（拖动旋转）` + `姿态角未解算 · 不把自转当 IMU 读数`），健康页已无重复模型。
- 健康页：5 项状态卡 + 硬件状态前置，15 舵机网格在下，无遮挡。
- 横屏页：HUD 无竖排/截断/重叠，取景框居中不被卡片覆盖，四角摇杆贴边。

**真机发现的两个 UX 问题（未修，非门禁失败）：**

1. **姿态仪被埋到第 3 屏**：状态页有 10 格指标（`STATE_LABELS`），鸭子在其后；驾驶舱视觉锚点需滚动两次才能看到，违背「姿态仪应常驻驾驶视野」的设计意图。建议上移权限至首屏（告警灯条后、指标前），或压缩指标格数。
2. **横屏 `READY` 接管时低对比度**：`DriveActivity.kt:744` 的 `centerBlock.alpha = if (state.heartbeatRunning) 0.22f else 1f` 属 FPV「中心留空」既有设计，但 C 风近黑底上 0.22 alpha 让 28sp 青绿 `READY` 与副标题几乎不可读（真机截图 `verify-10/11-drive`）。建议将淡化下限从 0.22 提到 ~0.45，或改为只淡副标题保留 `READY` 可读；同时补负对照门禁。

`ship_verdict=NOT_SHIPPABLE` 不变。以上两项均为视觉体验改进，不涉及数据诚信或门禁硬串。

## 8. 两个 UX 问题的修复与真机复验（2026-12-02 16:44–16:55）

用户确认「两个都修」后执行：

1. **姿态仪上移首屏**：`MainActivity.kt` 中鸭子块从 10 格指标之后移到 `buildAnnunciator()` 之后、连接区之前；高度 160→132dp；两行诚实标注保留。真机 `verify-12` 确认鸭子落在告警条正下方、首屏可见，`实机状态帧`/`新鲜度 · 无帧` 门禁硬串仍在首屏未被挤出。
2. **READY 对比度**：`DriveActivity.kt` 的 `0.22f` 提为已有 companion object 内的具名常量 `CENTER_DIM_ALPHA = 0.45f`，渲染链改引用该常量。真机 `verify-13` 两帧对比确认 READY 从不可读暗绿变为清晰青绿，副标题同步提亮。

**门禁加强**：`check_ui_modernization.py` FILES 新增 `drive`；新增 3 条正向断言（姿态仪源码顺序 `ann < duck < grid`、`CENTER_DIM_ALPHA = 0.45f`、渲染链引用常量）+ 2 条负对照（网格插到姿态仪之前必红、淡化改回 0.22 必红），自检 20→**22/22**。

**验证**：`assembleDebug`/`assembleRelease`/`lintDebug` 分步全绿（首轮编译曾因新建第二个 companion object 与已有冲突而红，已把常量并入已有 companion object 修复）；全量门禁首轮 core 743/1（既有 pending 幂等抖动），复跑 744/0、全量 `ALL_PASS`；`check_all_app_gates.py` 复跑 `ALL_PASS`。

编译期一次红 + 门禁一次抖动均为过程记录，未掩盖。

## 9. 姿态仪渲染层打磨（2026-12-02 17:00–17:11）

用户问「模型还能优化吗，比如用 AI 操控 Blender」。查一手管线后的结论：**不用 AI 重生成几何**。现模型是 Pollen Robotics 真实 MicroDuck 的 Onshape CAD（`microduck-hf/.../robot_walk.xml` + 38 STL，CC BY-NC-SA 4.0）经 `onshape-to-robot` → pymeshlab QEM 简化成 DMSH v2（11956 面 / 5729 顶点 / 21 部件标签）。每个三角形带 `uint8` 部件槽位，App 的「按部件状态着色」完全依赖它；AI 生成网格没有这套标签，换上等于废掉状态可视化且把虚构外形冒充真实机。检索资料也印证：Tripo/Blender 类管线 2026 年定位是「资产预处理层」，核心绑定资产不建议直接用 AI 生成。本机未装 Blender。

用户选择「① 渲染层打磨」。三项低风险改动（均不动 `duck_mesh.bin`）：

1. `DuckModelGeometry.kt:83` `FOCAL_RATIO 0.26→0.30`：机体在 132dp 卡里占比偏小。HoloRenderer 内联投影仍引用同一常量（`min(sw, sh) * DuckModelGeometry.FOCAL_RATIO`），无第二份焦距。
2. `HoloRenderer.kt:62` 外轮廓 `kindRgb(1)` `(0.60,0.93,1.00)→(0.72,0.98,1.00)`；同步 `tools/MeshPreview.java:370` 的颜色副本，离线预览与真机一致。
3. `HoloRenderer.kt:528-541` 地面网格 6 横线/±6 扇形 → 4/±4：小卡里背景抢主体。

**更正一处中途误判**：曾提议 `CREASE_DOT 0.20→0.30`「减少碎线」，但渲染器注释明确 `0.20`≈78° 已是收紧值、`0.50` 才会把 QEM 细分棱画成乱线；真机截图也无碎线。故该项未改，避免回归。

**门禁**：`check_hardware_monitor.py` 新增 4 条正向断言（0.30 单一权威 / HoloRenderer 共用 FOCAL_RATIO / 提亮青 / 4-±4 网格）+ 3 条负对照（回退 0.26、回退暗青、回退 6/±6 必红），自检 36→**39/39**。全量 `ALL_PASS`、core 744/744；三构建全绿。

**真机 `verify-14`**：鸭子占比明显增大、线框更清晰、地面网格不再抢主体，无裁切/杂乱线条，`实机状态帧`/`新鲜度` 仍在首屏。

**变更文件**：`DuckModelGeometry.kt`、`HoloRenderer.kt`、`MeshPreview.java`、`check_hardware_monitor.py`（+本）。

## 10. 七仓借鉴落地：机制骨架参考模型（2026-12-18）

用户给出 7 个仓库问「有没有值得借鉴」，本地拉全量源码逐仓分析后分层（证据 `.workbuddy/evidence/seven-repos-review-20261218.json`）：
**只有 `Hiwonder/wonderduck` 同构深挖**（15-DOF 双足鸭 / robotd+duck-control / BAM / mjlab+rsl_rl / ONNX@50Hz），
lerobot/openpi/gr00t 只读思想，mujoco 已在用，Embodied-AI-Guide 是 Non-Commercial、skydive 是聚合站——均不引入。

用户「把能借鉴的都借鉴过来」后，按项目铁律落地为**机制骨架参考模型**（不是搬生产逻辑）：本项目无实体机器人、
部署侧只作契约参考（AGENTS.md:6），故只实现"理解了对手机型结构"的可验证骨架，**零代码拷贝、阈值不照搬**。

**4 个机制（一手 file:line 全部核对过，符号曾被初稿写反、读 fall.rs:63 后纠正）**：
1. `FallPredictor` —— 摔倒**预测**：ġz=−(ωx·gy−ωy·gx) 运动学恒等式；先安静直立 1s 才 arm（起身不算摔）；
   gz>tiltZ 且 ġz>0 且外推 gz>predictedZ 三条件 + 60ms debounce + 边沿触发。
   **符号约定**：直立 gz≈−1、侧躺≈0（向 0 爬升=倒下），故站立判据 gz<−0.9397、倒下判据 gz>tiltZ。
2. `ExecutionTiming` —— 墙钟 vs CPU(user+system) 比值判"被调度/阻塞"，但**必须有非自愿切换/缺页佐证**才归因，
   否则 UNKNOWN（`UNVERIFIED≠PASS`）；CPU 主导无需事件门槛。
3. `LowVoltage` —— 非有限/≤0 过滤、采样间隔>250ms 断链（不跨缺口累计）、warning 1s 先于 protection、
   triggered 后缺采样 warning 不消失（对照本项目 F02）。
4. `SafetyClamp` —— NaN/Inf 拒绝为 null（绝不 clamp 成边界）+ 相对限位（lerobot max_relative_target，与绝对限位两道独立闸门）。

**诚实标注**：`SOURCE="Hiwonder/wonderduck … 阈值=外部机型工程值/须现场标定"`；所有机型数值以 `REF_` 前缀或调用方传入，
判定式里不得写死 -0.90/-0.5；ResearchCriteria 新增 5 条借鉴判据**全部 SOURCE_ONLY**，不升格 ON_DEVICE。

**验证**：
- `check_borrowed_mechanisms.py` 新门禁：6 条结构链 + 9/9 自检（篡改现场标定/arm门控/NaN拒绝/断链/SOURCE_ONLY/写死阈值 → 必红）。
- `CoreSelfTest.testBorrowedMechanisms()` 真跑 40 条结构+负对照；core **908/908**（原 744 + 新 40 + 门禁相关）。
- 中途两处自纠：①初稿 ġz/站立符号写反，读一手 fall.rs 后纠正；②归因逻辑把"事件门槛"错卡在 COMPUTE 上，
  由单条测试变红暴露，按一手语义修正（不是改测试数据迁就）。两处都如实记录，未掩盖。

**边界**：`ship_verdict=NOT_SHIPPABLE` 不变；这些阈值是 wonderduck 机型工程值，换机须现场标定；
借思想零拷贝，AGPL-3.0 的 Studio 与 CC BY-NC-SA 的硬件/3D 一概未引入。编译：core:compileKotlin PASS；
dexing 阶段遇 `E:\WorkBuddy`(junction)→`E:\WorkBuddyData\WorkBuddy` 双根路径冲突（环境坑非代码），
改用真实路径重编中。

