# MicroDuck Android App — 四页设计规格包（健康 / 设置 / 终端 / 横屏遥控）

日期：2026-12-02
前置：状态页 V2（`microduck-安卓App-状态页设计规格包V2-2026-12-02.md`）已落地，全量门禁 19/19。
本包覆盖剩余 4 页，延续同一视觉语言（克制专业控制台：深中性灰 + 单一冷蓝 + 等宽读数 + 1px 细边框 + 紧凑圆角 6/8/12dp）。

> 专家流程说明：本包把 4 页规格合并成一份文档以便统一评审，但**落地仍逐页独立**、每页单独编译验证；
> 不声称任何 PS / 蓝湖 / 切图交付——本项目是原生 Kotlin 手写 View，交付物是「代码可直接照填的 dp 标注 + 组件状态表」。

---

## 零、四页共同的不可动边界（门禁硬串 + 数据诚信）

以下逐条来自 `tools/device_ui_check.py` / `tools/check_ui_modernization.py` / `tools/check_hardware_monitor.py` / `tools/check_panel_decoupling.py` 实测断言，**改动一律绕开**：

| 页 | 门禁硬串 / 结构锚点 | 来源 |
|---|---|---|
| 健康 | 顶部两行断言文本 `healthSourceText` + `robot.health 真字段：缺失=未读到` 必须最前（uiautomator 只 dump 视口内节点） | check_hardware_monitor :268 / device_ui_check :487 |
| 健康 | `Mock 演示夹具` 或 `非实机读数` 来源标注；不删 `DuckModelView` 接入；`setRotating(i == 1)` 保留 | check_hardware_monitor :264-269 |
| 健康 | `state.monitorReport` UDF 消费链、`diagnosticsText` 字段存在 | check_hardware_monitor :362 / check_diagnostics_readonly :154 |
| 设置 | `已本地持久化`、`方向摇杆死区` 首屏可见；`反转前后` CheckBox 可定位且 checked 可读；冷启动恢复 | device_ui_check :502-532 |
| 设置 | `BLE 连接`、`扫描附近 BLE 设备`；`扫码导入配对码`/`手动输入配对码`/`AppDialogs.input`/`BlePairingStore.parsePairingUri` | device_ui_check :544 / check_ui_modernization :99-104 |
| 设置 | `ThresholdTrackDrawable` + `DANGER_FROM=0.7f` + `dangerTint` + `clipPath` 接入 SeekBar | check_ui_modernization :119-135 |
| 终端 | `SshPanel(this, sshRepository)` 构造注入；`SshRepository` 快照订阅；`TerminalEmulator`；凭据输入框 | check_panel_decoupling :92-130 |
| 终端 | 快捷命令按钮文案 `检查/负载/磁盘/服务`、`启动 updaterd`、`执行`；`AppDialogs.confirm` 二次确认 | SshPanel 注释 :101 / device_ui_check 未直接断言但手工回归依赖 |
| 横屏 | “方向摇杆”“头部摇杆”“退出遥控”“切回手动”“驾驶计数”“摄像头取景框占位” contentDescription | device_ui_check :380-389, :453, :473 |
| 横屏 | HUD 文本 `模式 / 连接`、`实际速度`、`命令→实际`、`头部 °`；MOCK/实机来源标签；`最后输入` | device_ui_check :391-397 |
| 横屏 | 自动页 `仅监测`/`未验证策略启停`/`无停车能力`；`setContentView` 后取景框铺底 | device_ui_check :471-475 |

**数据诚信铁律（贯穿四页）**：缺字段显示「未读到」不填 0；Mock 不冒充实机；只读页不伪造写操作结果。

---

## 一、健康页规格（P0-1）

### 1.1 现状问题（专家评审）
- 页名叫「健康」，首屏黄金位（顶部 216dp）被 3D 鸭子模型占据，5 项真实健康读数（电量/主板/舵机/总线/IMU）与 3 组硬件状态被挤到折叠线下——**诊断工具应读数优先、装饰其次**。
- 辅助说明文字多处 10–11sp；模型底座 12dp 圆角，视觉节奏与控制台不符。

### 1.2 信息架构（目标顺序）
```
① 顶部两行断言文本（healthSourceText + robot.health 真字段…）  ← 门禁锁定，最前不动
② 5 项子系统状态卡（电量/主板/舵机温度/总线/IMU）              ← NEW：前置，读数优先
③ 硬件状态 · robot.health 字段（颈/左/右 3 组徽章）             ← 前置
④ 3D 鸭子模型（216dp → 200dp）+「拖动旋转模型」                ← 下沉为视觉锚点
⑤ 15 舵机逐点网格
⑥ 头部 ToF 8×8 + 图例
⑦ 告警行 + 刷新/自动刷新
⑧ 原始读数 healthText
⑨ 系统诊断 · 只读（diagnosticsText + 刷新按钮）
```
**门禁兼容验证**：真机断言 `robot.health` 与 `Mock 演示夹具` 都在 ①（最前），② 前置不会把它们挤出视口；`check_hardware_monitor` 只查 `DuckModelView` 构造存在与 `setRotating(i==1)`，不查位置。

### 1.3 标注值表
| 元素 | 现状 | 目标 | 备注 |
|---|---|---|---|
| 状态卡数值 | 18sp BOLD 等宽 | 20sp BOLD 等宽 | 与状态页读数 20sp 对齐 |
| 状态卡标题 | 11sp dim | 12sp dim | 规范下限 12dp |
| 「拖动旋转模型」等提示 | 10sp | 12sp | 对比度用 md_text_dim |
| 模型底座高度 | 216dp | 200dp | 仍足够看清 15 舵机着色 |
| 分区标题 | 11sp | 13sp 等宽 | sectionTitle 已统一，健康页单独提 |

### 1.4 不动清单
`renderHealthText`/`renderDiagnostics`/`renderHealthCards`/`healthCardVals`/`healthCardDots`/`monitorAlertText`/`DuckModelView` 渲染器/`buildServoGrid`/`buildTofGrid`/所有监听器与文案一字不动。

---

## 二、设置页规格（P0-2）

### 2.1 现状问题
- 4 个分区用 13sp 标题 + 11sp supporting；作为「配置中心」层级偏弱，用户扫读时分不清分区边界。
- 下拉/滑块/复选框字号混用 14/11sp；危险阈值分段轨道已是亮点，应保留并突出。

### 2.2 信息架构
保持 ①遥控参数 → ②速度与死区 → ③连接 → ④更新 顺序不变（门禁首屏断言依赖 ① 的 `已本地持久化` 与 ② 的 `方向摇杆死区`）。只强化分区视觉层级与字号统一。

### 2.3 标注值表
| 元素 | 现状 | 目标 |
|---|---|---|
| 分区标题 settingsSectionHeader | 13sp BOLD | 14sp BOLD 等宽 |
| supporting | 11sp dim | 12sp dim |
| 复选框文字 | 14sp / 11sp 混用 | 统一 13sp |
| 滑块行标题 | 14sp | 14sp（不动） |
| 滑块行数值 | 13sp BOLD | 13sp BOLD（不动） |
| settingsGroup 内边距 | 16/14dp | 14/12dp（更紧凑） |

### 2.4 不动清单
所有 `buildDropdown`/`onProgressChanged` 监听器/`SettingsStore`/`SessionHolder` 读写/`ThresholdTrackDrawable`/BLE 面板/固件面板/`restoreSettingsUi` 一字不动。

---

## 三、终端页规格（P0-3）

### 3.1 现状问题
- 字号全页偏小：标题 12sp、说明 10.5sp、凭据 11sp、输出 10.5sp、按钮 10.5–12sp——SSH 终端是长时阅读区，可读性优先于密度。
- 圆角 16dp 与全局 6/8/12dp 不一致（SshPanel 自带 `roundedCard(fill, 16)`）。

### 3.2 信息架构
保持：标题 → 凭据 2×2 → 记住/连接断开 → 指纹/状态 → 快捷只读命令 → 写操作隔离 → 命令输入 → 输出区（权重 1，撑满）。**区分读/写操作](写操作警示描边)是安全设计，不动**。

### 3.3 标注值表
| 元素 | 现状 | 目标 |
|---|---|---|
| 标题 | 12sp BOLD | 13sp BOLD |
| 说明「指纹需核对…」 | 10.5sp | 12sp |
| 凭据输入框 | 11sp / 16dp 圆角 | 12sp / 8dp 圆角 |
| 指纹行 | 10sp | 11sp |
| 状态行 | 11sp | 12sp |
| 快捷按钮 | 10.5sp / 10dp 圆角 | 11sp / 6dp 圆角（2 字标签不截断） |
| 写操作说明 | 9.5sp | 11sp |
| 命令输入框 | 11sp | 12sp |
| 输出区 | 10.5sp / 16dp 圆角 | 11sp / 8dp 圆角 |
| 连接/断开按钮 | 12sp / 8dp | 12sp / 6dp |

### 3.4 不动清单
`quickCommands` 标签与命令全文、`START_UPDATERD_CMD`、`UPDATERD_NOTE`、所有 `contentDescription`、`connect`/`disconnect`/`runCommand`/`confirmStartUpdaterd`/`render`/`applyProvisionedIp` 一字不动。`roundedCard()` 保留函数签名（改内部半径值）。

---

## 四、横屏遥控页规格（P0-4）

### 4.1 现状问题
- HUD 数据来源标签/链路信号 9sp，在强光/户外场景可读性不足（FPV 场景）；其余 HUD 数值已走等宽。
- 右上角数据牌 8dp 圆角已对齐，但中央 READY 阴影 `Color.argb(180,0,0,0)` 是硬编码（非主题色，但属中性黑阴影，可保留）。

### 4.2 信息架构
FPV 角落法则（数据分角、中心清空）+ 退出键置顶 + 底部计数，**全部保留**——这是驾驶安全设计，不是可随意重排的消费 App 布局。只提升可读性。

### 4.3 标注值表
| 元素 | 现状 | 目标 |
|---|---|---|
| 数据来源标签 sourceRow | 9sp | 11sp |
| 链路信号 signalRow | 9sp | 11sp |
| HUD 数值 metricCell | 复用 setHudMetric | 标签/读数字号按规范提升（见 4.4） |
| 中央副标题 | 11sp | 12sp |

### 4.4 不动清单
`HUD_LABELS` 六项文案、`sourceRow`/`signalRow`/`armedPill`/`alertLine` 的 contentDescription、`buildExitButton`/`joystickOverlay`/`onSwitchToManual`/`DriveController`/`HeadController`/心跳/归零/触觉告警一字不动。

---

## 五、验证契约
- 逐页落地后 `compileDebugKotlin` 绿；四页完成后全量门禁 19/19 ALL_PASS、core 736/736、双 APK + lintDebug。
- 真机 `192.168.0.17`（或用户新给 IP）在线时补截图目视；离线标 `PRECONDITION_FAIL`，不据"连不上"推断界面问题。
- 所有改动仅视觉 + 布局顺序，业务逻辑/数据层/门禁硬串/数据诚信全部保留，功能等价。

---

## 六、实际落地记录（2026-12-02）

### 6.1 四页逐页落地 + 逐页编译
| 页 | 实际改动 | 逐页编译 |
|---|---|---|
| 健康 | 信息架构重排：5 项状态卡 + 3 组硬件状态前置到首屏，3D 模型下沉为视觉锚点（216→200dp）；状态卡数值 18→20sp、标题 11→12sp；「拖动旋转模型」「近暖远冷」10→12sp | ✅ |
| 设置 | 分区标题 13→14sp 等宽、supporting 11→12sp；复选框 14→13sp；settingsGroup 内边距 16/14→14/12dp | ✅ |
| 终端 | 标题 12→13sp、说明/状态/写操作说明 10.5/11/9.5→12/12/11sp、凭据 11→12sp、指纹 10→11sp、命令 11→12sp、输出 10.5→11sp；圆角 16→8dp（凭据框/输出区）、10→6dp（ghost/连接按钮） | ✅ |
| 横屏 | HUD 标签 9→10sp、读数 12→13sp；来源/信号/接管/告警 9-10→11sp；中央副标题 11→12sp | ✅ |

### 6.2 偏差与决策（如实）
1. **健康页门禁兼容**：真机断言 `robot.health` / `Mock 演示夹具` 在顶部两行（最前），前置读数在其后，不挤断视口断言；`check_hardware_monitor` 只查 `DuckModelView` 构造与 `setRotating(i==1)`，不查位置——重排后门禁 35/35 原样通过，一行测试未改。
2. **横屏 HUD 字号保守提升**：规格草稿曾想读数提到 14sp，实测右上角 5 格垂直排列，14sp 会挤压取景框；改为 13sp（标签 10sp），既达可读性目的又不破坏 FPV 中心留空。
3. **终端写操作隔离保留**：读/写按钮视觉分离是安全设计（启动 updaterd 警示描边），本轮只提字号不改描边语义。
4. **全部 contentDescription / 命令全文 / 监听器 / ViewModel / 数据诚信逻辑零改动**。

### 6.3 统一验证结果
- 全量门禁 **19/19 ALL_PASS**（core JVM 736/736、check_ui_modernization 13/13、check_hardware_monitor 35/35、check_panel_decoupling 10/10、check_firmware_ota 7/7、双 APK 隔离确认）
- `compileDebugKotlin` ✅（四页各一次）、`assembleDebug` ✅、`assembleRelease` ✅、`lintDebug` ✅
- `DriveActivity:VIBRATOR_SERVICE deprecated` 为既有 warning，非本轮引入
- 🔴 **真机目视未做**：`192.168.0.17` ping 2/2 丢包 + adb offline = `PRECONDITION_FAIL`。四页视觉效果目前只有离线编译/门禁证据，真机截图留待设备在线后补。
- `ship_verdict = NOT_SHIPPABLE` 不变。
