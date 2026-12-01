# MicroDuck 安卓 App 从零界面重构（控制台设计）· 2026-11-23

## 一、为什么重做，以及为什么不是 Material Design 3

用户原话：`从0开始重构app界面，不要被现在的界面布局设计限制，就当他不存在`，并在过程中追问 `为什么是Material Design 3`。

结论：M3 不是硬性要求，是前几轮的惯性（项目已依赖 Material 组件库 + 常被当成"现代通用"同义词）。但：
- 用户最早就反馈"UI 设计、颜色风格 AI 味太重"——M3 默认蓝紫渐变 + 大圆角 + 胶囊 pill 正是"一眼模板"的来源。
- 本 App 的定位是**机器人硬件调试控制台**（看实机状态/健康/配网/固件/SSH），不是消费级内容 App。

故本轮弃用 M3 消费观感，改走 **克制专业控制台风**。四张同内容效果图对比后，用户选定基调①。

设计基调（效果图①）：深中性灰底 + 单一冷蓝强调 + 等宽数字 + 1px 细边框 + 紧凑小圆角 + 高信息密度；层级靠亮度与边框建立，不靠色相和阴影。

## 二、一手依据与设计技能

- Material Design 3 官方导航规范（m3.material.io / developer.android.com）：3–5 个顶层目的地用底部导航；本 App 保留 4 个（状态/健康/设置/终端），每页是独立目的地。这是**结构性事实**，本轮沿用。
- 新装并加载 `design-ui`（UI 设计）技能，按其"保留不变项、可恢复旧版、覆盖完整状态、有预览条件时实际检查"的约束执行。
- 另装：`年轻化移动端UI灵感板`、`界面设计 前端还原 交互规范`、`UI/UX 设计助手`、`UI设计系统`（最接近用户所说 Native App Designer，覆盖 Material+HIG 双规范）。

## 三、可重做 vs 不可丢的边界（探索代理逐项核实）

**可重做（本轮全部改掉）**：所有共享视觉 token 与视觉原语——
- 色板 `styles.xml`（md_* 系列值，token 名不变）
- 圆角 `dimens.xml` + Kotlin `CORNER_*`（两处同源同步）
- 顶栏 `buildAppBar`、底部导航 `buildTabRow`、指标格 `metricCell`/`setMetric`、分区标题 `sectionTitle`、按钮 `outlineButton`/`primaryButton`/`launchButton`、分段 `styleSegment`、控制卡容器、模型底座 `modelContainer`、链路横幅 `renderLinkBanner`、ToF 色带。

**不可丢（本轮一字未动，门禁锚点）**：
- 所有 `renderXxx` 渲染链与 `renderAll` 的 UDF 订阅逻辑
- 所有 `contentDescription` / 门禁文案硬串（"标签页$label"、"手动模式"、"自动模式"、"进入遥控界面"、"实机状态帧"、"App 本地遥测（非实机数据"、"扫描附近 BLE 设备" 等）
- `MaterialToolbar`、`AppDialogs.confirm`、`ThresholdTrackDrawable` + `DANGER_FROM=0.7f` + `dangerTint`、`firmwarePanel.render`、`DuckModelView`/`advanceFrame`/`setTextIfChanged`
- 状态页元素**顺序**：控制→连接→状态帧→遥测。真机门禁 `device_ui_check.py` 的负对照"遥测组在首屏外（滚动前读不到）"依赖此顺序，故不重排，只收紧视觉密度。

## 四、具体改动

### 4.1 主界面（2026-11-23）

| 文件 | 改动 |
|---|---|
| `res/values/styles.xml` | 色板整体换成控制台风：bg `#13161B`、card `#1B1F26`、accent `#6E9BFF`、ok `#4DB6A0`、warn `#D9A441`、bad `#E5484D`（去旧蓝紫 `#4A8BFF`/荧光绿）；主题角色映射不变 |
| `res/values/dimens.xml` | 圆角 sm/large/xl：`12/16/24` → `6/8/12`dp |
| `MainActivity.kt` | 顶栏改等宽机打品牌+24sp 大标题+方硬状态标签+2px 强调线；底栏改顶部 2px 实线选中指示（去 pill 底）；指标格等宽读数（TypefaceSpan）；分段改冷蓝实底方硬选中；按钮/分区标题/控制卡/模型底座/横幅/ToF 色带同步换视觉；状态帧标题改强调色等宽；topScrim 与色带硬编码色同步新色板 |

`TypefaceSpan` 修过一个编译错误：`StyleSpan` 只收 style 常量（BOLD/ITALIC），字体族要用 `TypefaceSpan("monospace")`。

### 4.2 全局一致性补齐（2026-12-01）

主界面换肤后盘点发现**两个独立组件没有走共享视觉原语**，仍是旧消费 App 观感，属于「两页变了、两页没变」的不一致，本轮补齐：

| 文件 | 改动 |
|---|---|
| `DriveActivity.kt`（横屏遥控页） | ①新增 `tokenAlpha(id, alpha)`：颜色只从 `md_*` token 拆通道派生，彻底删掉硬编码旧色 `0x090A0C`/`0x14161A`/`0xFF453A`（项目铁律：不写幻影值）；②右上 HUD 数据牌白色高光描边 → 1px `md_outline` 中性描边；③中央 `READY` 改等宽机打（与状态页读数同一视觉语言）；④linkBanner/armedPill/alertLine/autoNotice 圆角 12/16 → `CORNER_LARGE_DP=8`/`CORNER_XL_DP=12`（与 `dimens` 同源同值）；⑤所有 `contentDescription` 与驾驶逻辑**一字未动** |
| `BleConnectPanel.kt`（设置页 BLE 面板） | 3 处旧 `dp(16)` 圆角 → 新增 `cornerLargePx` 直接读 `@dimen/m3_corner_large`（8dp），不再硬编码 |
| `.gitignore` | 忽略 `.kotlin/`（Kotlin 编译器 `*.salive` 会话标记，0 字节本机产物，非源码） |

一致性原则：**颜色/圆角都不再写死数值，全部从 `styles.xml` / `dimens.xml` 两处单一权威派生**，后续再换肤不会再漏组件。

## 五、验证结果

- 全量离线门禁：**ALL_PASS**（19 项，含 `check_ui_modernization.py` 13/13、`check_firmware_ota.py` 7/7、core JVM 725/725、`apk-debug-isolation` `DEBUG_ONLY_ISOLATION_CONFIRMED`）
- 三构建：`assembleDebug` / `lintDebug` / `assembleRelease` 全部 BUILD SUCCESSFUL。⚠️ `clean + 三构建` 串联时 `lintVitalAnalyzeRelease` 曾遇 Gradle daemon `EXCEPTION_ACCESS_VIOLATION`（既有 JVM 环境问题，非代码）；**分步单跑**（`assembleDebug` → `assembleRelease` → `lintDebug`）三项全绿，R8 kotlin-metadata warning 为既有版本兼容提示。
- `compileDebugKotlin` 绿

### 真机目视（2026-11-23，无线 adb `192.168.0.17`）

- ✅ **状态页截图目视通过**：`MICRODUCK/SYSTEM` 冷蓝机打小字 + 白色等宽大标题「状态」+ 状态副行 + 右侧方硬 MOCK 标签 + 2px 分隔线；控制卡深灰面板+蓝竖线分区标、手动模式冷蓝实底选中、蓝色主按钮；指标格等宽读数细边框；底栏顶部 2px 蓝线选中指示；**无文字重叠/截断/遮挡**，视觉基调符合控制台风。
- 🟡 设置页顺带截到（滚动位置残留），固件/版本卡片与方硬按钮同为新风，无截断。
- 🔴 健康页 / 终端页 / 横屏遥控页真机截图未完成（被用户中断）；2026-12-01 重连 `192.168.0.17` 得 ping 3/3 丢包 + ARP 无记录 = `PRECONDITION_FAIL`（手机离线/换网），不据"搜不到"推断任何界面问题。横屏页本轮改动仅有离线编译+门禁证据，真机目视留后。

## 六、边界（如实）

- `ship_verdict = NOT_SHIPPABLE` 不变（整机落地、Noise/PIN/IP 回填仍未全量真机闭环）。
- 本轮只换视觉语言，业务逻辑/数据层/门禁锚点/页面顺序全部保留，功能等价；横屏页补齐亦只改颜色/圆角/字体，驾驶逻辑与全部 `contentDescription` 未动。
- 拍摄截图位于 `/e/tmp/md_newui_state.png`、`/e/tmp/md_newui_health.png`（后者实为设置页滚动态）。
