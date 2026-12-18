# PC 控制台开源项目对照 — 2026-12-18

> 证据：`.workbuddy/evidence/pc-console-opensource-reference-20261218.json`
> 方法：GitHub REST API 一手核元数据 + raw README 一手核功能；本地 `docs/` 查重；查证日期 2026-12-18。
> 本轮**纯调研，无代码改动/无克隆/无真机**；`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 用户问题与结论

用户 14:31 问"其他开源项目有 PC 版控制台，看看有没有值得借鉴参考的"。

**结论**：查到 4 个一手核过的项目，其中 **transAct**（PC web 控制台分区范式）和 **小栖 Xiaoqi**（同为 Zero 3W、web 控制台已可运行）最值得借鉴；Cockpit 的"Browser vs Desktop 能力差异矩阵"是可直接抄的呈现法；Lichtblick 的 layout JSON 可作长期选项。但**没有一个是可直接照搬的整栈**——协议（Noise BLE JSON-RPC，无 ROS）、安全铁律（松手即停）、部署约束（不上云/不配 API Key）都与本项目不同。

## 1. 四个项目一手核验表

| 项目 | ★ | 语言 | License(API) | 默认分支 | 最近 push | 最相关能力 |
|---|---|---|---|---|---|---|
| `transitiverobotics/transact` | 139 | TypeScript | **Apache-2.0** | main | 2026-12-10 | Remote Teleop / Terminal / ROS Tool(pose+battery) / Config Mgmt / Health Monitoring / Robot Lock |
| `bluerobotics/cockpit` | 204 | TS/Vue | NOASSERTION(含 GPL 二进制) | master | 2026-12-15 | WebRTC 多流/录制/快照、拖拽 widget、手柄映射、插件、Browser vs Desktop 能力差异表 |
| `daimaxiuligong/xiaoqi` | 1 | Python/TS | NOASSERTION | main | 2026-12-16 | 同 Zero 3W+舵机；web 控制台离线浏览 24 动作、中英文/深浅主题、动作外置 JSON、ROS2 action 反馈闭环 |
| `Lichtblick-Suite/lichtblick` | 1286 | TypeScript | NOASSERTION(聚合称 MPL-2.0，UNVERIFIED) | develop | 2026-12-16 | layout JSON 可分享、panel 模块化、State Transitions、URDF/TF 3D |

一手来源：各仓库 `api.github.com/repos/<full_name>` 与 `raw/<branch>/README.md`，2026-12-18 抓取。

## 2. 值得借鉴的点（与本项目 App 现状对照）

### 2.1 transAct — 功能分区几乎逐项对应
- 它的单设备详情页把 **实时视频 / 遥操作 / ROS 诊断(pose+battery) / 终端** 并置；本项目 App 已有 `DriveActivity`(视频+摇杆)、姿态仪、`SshPanel`、低电告警——**结构同构，无需重构，只可优化分区呈现**。
- **Robot Lock**（标记"我在用这台机器人"）本项目没有：多板/多人场景可加，但属 P3，需拍板。
- ⚠️ 它的 teleop/terminal/video 依赖 **Transitive 商业云 + JWT_SECRET**（README 明写注册 portal.transitiverobotics.com），本项目明确"不额外配 API Key/不上云"——**只借 UI 分区，不借链路**。许可证 Apache-2.0 干净。

### 2.2 小栖 Xiaoqi — 同硬件，最可比
- **未连接设备也能离线浏览 24 个动作预设**，中英文/深浅主题；本项目已有 Mock 会话（`ConnectInputParser` 的 `mock`），同构——可把动作库做成离线只读页，不冒充实机。
- **动作参数外置 `clients/shared/actions.json`**，而非硬编码在 UI；本项目动作/编舞若有硬编码可对照此模式（但 fanhao API40 无动作预设方法，暂不动）。
- **ROS2 action 反馈闭环** `ok:true` + `running:walk → idle`：对应本项目 `robot.do` 的 accepted≠物理动作——借它的"动作完成后状态归位"呈现，但**必须标清 accepted 不等于物理完成**（项目铁律）。
- ⚠️ 1★ 新仓（2026-12-07 建）、整机行走未实测、NOASSERTION 许可——只借 UI 组织，不借硬件结论。

### 2.3 Cockpit — 能力差异透明呈现（可直接抄的法子）
- README 有一张 **Browser vs Desktop 能力差异表**（摇杆失焦、视频落盘、串口直连、载具扫描仅桌面）——这是"不同客户端能力不同"的诚实呈现范式。
- 本项目 WebRTC 视频有"若板已刷 loopback-only 固件则 LAN 直连失败是预期行为"的边界（UNVERIFIED 是否已刷）——**可用同款能力矩阵在 UI 讲清，而不是让用户在失败时猜**。
- ⚠️ 许可证 NOASSERTION + 含 FFmpeg 等 GPL 二进制；MAVLink/ArduPilot 栈不同。**明确不采纳它"摇杆失焦后台仍控制"**——与本项目"松手即停/onStop 归零"安全铁律相反。

### 2.4 Lichtblick — 长期可选
- layout JSON 可分享 + State Transitions 面板：本项目有 16 状态门控，若未来做 PC 控制台可借"状态迁移可视化 + 布局可导出"。
- ⚠️ 以 ROS/MCAP 数据为中心，本项目无此数据；许可 UNVERIFIED。

## 3. 不采纳项（明确边界）

1. Cockpit 摇杆失焦后台控制 —— 违反松手即停安全铁律。
2. transAct 商业云 + JWT —— 违反"不额外配 API Key/不上云"。
3. 任何 ROS/MAVLink/MCAP 数据链路 —— 本项目是 Noise BLE JSON-RPC，无 ROS。
4. NOASSERTION 许可项目的代码 —— 只借设计思想，不照搬代码；商用前须逐项核 LICENSE。
5. 本地 11-12 已否决的"实时视频"（当时 WebRTC 属 P2 未实现）——本次状态已变（现有 `WebRtcVideoClient`，但固件 loopback-only 是否生效 UNVERIFIED），不因此翻案为"已可用"。

## 4. 查重说明

本地 `docs/active/microduck-安卓App-开源遥控App设计对照-2026-11-12.md` 已对照 QGroundControl(PC GCS)/LiveKit teleop/OpenBot/AndroidROS/ohho.apk；`microduck-开源参考索引-2026-11-09.md` 已对照同硬件/训练/官方生态 11+ 仓。本次四项目均为**新增**，无重复推荐。

## 5. 落地决定

本轮**只调研固化，不改 App 代码**。若要新增 PC 控制台或借鉴上述分区，需用户单独拍板（属新功能，非本轮"全改"范围——本轮"全改"仅指 App 板 IP 默认值纠错）。

## 6. 补充：用户追问"本地 .upstream 里没有可借鉴的吗"（2026-12-18 14:44）

> 证据：`.workbuddy/evidence/pc-console-local-upstream-20261218.json`
> 方法：只读本地 `.upstream/` 三仓源码+README+NOTICE，逐条带文件:行号。上一轮只搜网上四项目，**漏了本地一手层**，本轮补上。未编译/未运行/未接板。

**结论修正**：本地三仓的贴合度**高于**上一轮网上四项目——同为 Zero 3W/飞特舵机、同为 JSON-RPC over socket/SSH、同守"物理动作独立拍板 / stop≠limp / 写白名单 / 不擅自重试"铁律，且是**一手源码可直接读实现**（不只是借思想）。仍无整栈可照搬。

| 仓库 | 许可证 | 最相关实现 | 可直接借的点 |
|---|---|---|---|
| `Animan-AI/DuckBuddy`（同 Zero 3W + HL-2915/HD-1910） | Apache-2.0（NOTICE 按组件分类） | `tools/bringup/` 装机网页工作台、`tools/joint_align/` 零位标定网页、`tools/duckweb/`、`tools/duck-mcp/` | ①整机测试判据卡（每项通过/不通过+测量值+导出 JSON，README:70-82）②实机姿态→训练模型实时镜像（`server.py:1-14,320-393`，**正好服务头颈 0x0B 重校后的 0°中立可视化核对**）③状态展示层只问 lifed/visiond、从不碰 robotd（`duckweb.py:10-11`）④MCP 白名单"无上力/无 policy/无走路工具，拒绝要说原因"（`duck-mcp/README.md:3-10`） |
| `CanNyCat17/rdk-x5-microduck` | 新增代码 Apache-2.0；媒体 CC BY-NC-SA 4.0 | `software/app.py`+`web/`+`contract.py`/`confirm_write.py`/`bounded_read.py`/`parameters.py` | ①默认 DEMO·无硬件 + loopback 绑定 + SSH 转发 + 随机控制令牌 + 现场勾选才动（`app.py:1-5,84-123`）——与"板未上线先脱机准备/物理动作独立拍板"同构 ②PositionGuard 只放行已 arm 的那一帧、禁 EEPROM/PD/unload（`contract.py:25-45`）③写超时**只读回读确认、绝不重发**（`confirm_write.py:1-35`）④READ 有界重试(每拍1次/每轮3次/80ms)、**MOTION WRITE 绝不重试**（`bounded_read.py:1-63`）⑤stop=保持最后目标、不自动失能/猛拉 START（`README.md:103-110`，与本项目 stop≠limp 一字不差） |
| `RobotBase/OpenServoSim` | MIT | MuJoCo 舵机延迟/死区/滤波仿真、广播同步下发 | 对 PATH3"真杠杆在执行器层"提供仿真侧对照（`README.md:20-55`）；本项目已有更贴近的 mjlab 链，非必需 |

**最值得抄的三件**：
1. **DD-3 整机测试判据卡 + JSON 报告**——把本项目散落的 15 舵机 SyncRead 错误率、IMU 冻结/频率、低电听感、视频链路等判据收成"每项通过/不通过+测量值+导出报告"的体检页。
2. **DD-4 实机姿态→训练模型实时镜像**——零位核对的可视化，比读寄存器更直观，直接服务这两天做的头颈零位重校。
3. **RD-3+RD-4 写超时只回读不重发 / READ 有界重试而 MOTION WRITE 绝不重试**——把"负对照必红/不擅自重试"落到实现层，可借其事件结构。

**边界**：①未编译/未运行/未接板，借的是设计范式与已核实现，非可运行整栈；②DuckBuddy/rdk-x5 用各自 robotd/JSON-RPC+SSH，**不是 ROS**（OpenOstr/the-bimo 才有 ROS2），本项目 Noise BLE JSON-RPC 无 ROS；③DD-2 的 42..47 同写等硬件坑**须先一手核本项目舵机型号/固件再判适用，禁止直接套用**；④许可证仍需商用前逐项核；⑤本轮不改代码，`ship_verdict=NOT_SHIPPABLE` 不变。

## 7. 补充：用户"本地拉了十几个开源项目"（2026-12-18 14:48）

> 证据：`.workbuddy/evidence/pc-console-local-upstream-2-20261218.json`
> 方法：遍历 `.upstream/` 全部仓的 `index.html`/`app.js`/`*console*.py`，逐个读一手 README+源码头+LICENSE/NOTICE，带文件:行号；未编译/未运行/未接板。§6 只点了三仓，本节补齐**又 5 处**。

**结论**：又找到 5 处控制台/标定界面。贴合度最高的两处正好对上当前两个痛点——**起身**与**accepted≠物理动作**。

| 仓库 | 许可证 | 一手依据 | 最该借的点 |
|---|---|---|---|
| **Microduck Studio**（`studio-baseline/software/studio`，同 Zero 3W 第三方复刻） | 双许可 + 上游 3D 模型 CC BY-NC-SA | `README.md:27,8,10-15,266-276,183-193,38-40,233,262` | ①**卸力状态机 ready→pending→confirmed/unavailable，只认"回执之后才发出的"回读**；确认后别人再上力不自动补发（`:295`）→ 就是 accepted≠物理动作/stop≠limp ②"已卸力✓"要等 busStatus 扭矩确认，不是按过就算 → UNVERIFIED≠PASS ③`servo-session.json` 总线交接：退出不卸力、重启只读接管、会话期间 robotd 被手动起来就关总线 ④诊断包=日志+当时状态+robotd 原始回包+版本 ⑤假 robotd 回放真机录的 fixture，不接板也能跑测试 ⑥上手清单绑零位/IMU 指纹、指纹变就作废、原来锁着的要两次确认且第二下写后果 |
| **servo_gui**（`Robot-Project-Pixel-DIY-Humanoid-main`，STS3215/3250） | MIT | `README.md:142-180,98-116` | ①**跌倒起身：front(面朝下)/back(仰躺)各一个显式 demo，按重力判姿态，▶ get up now 播对应案例** ②auto get-up opt-in：仅无运行中 demo 且静止 hold_s 才触发、每次跌倒最多 max_attempts 次、demo 中跌倒不触发、STOP 取消 ③每次 run 结束释放扭矩、Stop 切全部扭矩(E-stop)。⚠️ 阈值 60°/35°/1.5s/30dps 是别人机型工程初值，本项目须现场标定 |
| **Microduck Training Studio R1.5.27**（kissqy 树 `training-console/`） | 作者自有授权，**非标准 OSI** | `README.md:43,66,48` | **入队即冻结该任务的加入时参数与标定，之后改页面不改写已入队任务** → 直接映射本项目"配置冻结必须可测量/历史证据不回写/改共用源码须同步判据"；SSH 服务器断开后训练继续（UI 不该假装停了） |
| **kissqy R17 V167 机器人中控**（同源板上 robotd 那棵树 `firmware/console/`） | 作者自有授权，非标准 OSI | `README.md:15-21,35,44,55` | 零位/方向/限位/IMU 四件套核对页 + 观测记录导出回看（对标黑匣子）；启动 1/4~4/4 新鲜度呈现；实体手柄接入时页面输入让位（控制源优先级） |
| **microduck-maker `tools/calibrator`** | 原创 MIT，但引用 kissqy **个人非商业**代码不可商用 | `README.md:3,16,20,21,49-55,78,80` | 逐关节摆正→稳定采样→保存且不自动使能；回 HOME 不改写 EEPROM；"网页断力不是硬件急停"的措辞；**明确"不是任意固件都能用/不同舵机型号不能套用"**的版本边界 |

**最该抄的三件（按当前痛点排序）**：
1. **Studio 卸力状态机 + 回读确认 + 别人上力不补发**——把 accepted≠物理动作从文档铁律变成可测的状态机与负对照。
2. **servo_gui 跌倒 front/back 显式起身 demo + 重力姿态判定 + opt-in 次数上限**——你这两天问"不能自动爬起来吗"，这就是同硬件生态里一个非 RL 的可对照实现（阈值须现场标定，非定值）。
3. **Training Studio 入队即冻结参数+标定**——直接映射本项目的配置冻结门禁与历史证据不回写规范。

**边界**：①都已读一手源码但未编译/未运行/未接板；②**许可证不可忽略**：kissqy 两款中控是作者自有授权（非标准 OSI），只借思想不拷代码；Studio 双许可且 3D 模型 CC BY-NC-SA；maker 引用个人非商业代码不可商用；servo_gui MIT；③servo_gui 是 STS3215/3250、setup 12V+跳线 B，阈值是别人机型的工程初值，**照搬即违反"一手定值 vs 工程初值"纪律**；④Studio 的 MediaPipe 10s 无输入与本项目 deadman 500ms 口径不同不可混用；⑤起身 demo 非 RL 策略，仅作门控/姿态判定结构参考；⑥本轮不改代码，`ship_verdict=NOT_SHIPPABLE` 不变。

## 8. 落地："把能借鉴的都借鉴过来"（2026-12-18，用户勾选判据固化 + 改 App）

> 证据：`pc-console-borrow-facts-20261218.json`（15 范式一手清单）、`app-console-borrow-landing-20261218.json`（App 落地）、`pc-console-borrow-20261218.json`（判据真判）
> 判据：`md_pc_console_borrow_judge.py`（13/13 自检含 11 负对照，真判 `PC_CONSOLE_BORROW_OK`）
> 门禁：§4.182；台账 146→147、CLI 92→94、MCP 58→59。

**采纳原则**：借思想与判据，**零代码拷贝**（许可边界 7 仓 `can_copy_code=false`）、零板写、零物理动作。§1–§7 的调研全部收敛为 15 条带一手 file:line 的范式 + 6 条明确不采纳项。

### 8.1 落地到判据/规范（12 条登记，不碰产品代码）
- B1 卸力状态机、B2 写超时只回读不重发、B3 PositionGuard 白名单、B4 stop≠limp、B5 判据卡、B6 能力矩阵、B7 动作状态归位、B8 入队即冻结、B9 指纹门控、B11 读写分离、B12 MCP 拒绝说原因、B13 诊断包——全部进 facts + 判据 A 维；许可边界与"阈值他机初值须现场标定"作为硬断言锁死。
- 6 条不采纳（N1–N6：摇杆失焦后台控制/商业云JWT/ROS链路/42..47同写/他机阈值/MediaPipe 10s）进 facts，删除任一即负对照必红。

### 8.2 落地到 App（3 处纯文案，静态锚定）
- **L1/L2**：`MainViewModel.onRest/onWake` 的 accepted 回显由"✓ 休息/恢复已被板端接受"改为"请求已被接受（accepted）·物理结果以状态帧 robot.state 回读为准"——借鉴 Studio 卸力状态机，消除 ✓ 被误读为物理完成。
- **L3**：`MainActivity.confirmWake` 确认框补物理后果告知（会上力+回 home、须确认周围无人无物、accepted≠物理完成）——借鉴 servo_gui STOP 门控 + kissqy"第二下写后果"。
- 4 处既有无需改（REST 白名单提示、驾驶页数据源诚实呈现、状态只读 robot.state、写操作统一二次确认）；4 处明确不落 App（起身物理门控/零位 MuJoCo 镜像/Robot Lock/写路径不重发实现）——理由见 landing facts `not_landed_in_app`。

### 8.3 边界与未决
- **App 三处改动编译 PASS（2026-12-18 补验）**：本机此前 Gradle 8.11.1 缓存整树 `metadata.bin` 损坏、且只有 JRE 无 JDK；用户提供完整 JDK17（`E:\软件工具\OpenJdk17`，javac 17）后，mv 备份损坏缓存让其重建，用 `JAVA_HOME` 指向该 JDK 真跑 `:app:compileDebugKotlin` → **BUILD SUCCESSFUL in 45s / BUILD_EXIT=0**（1 executed，仅 2 条既有兼容 warning）。证据 `app-compile-jdk17-20261218.json`。判据另有静态源码锚定；编译 PASS ≠ 真机行为验证，未连板、未跑真机 App，物理动作/零位人眼核对仍 UNVERIFIED。
- 起身 front/back 自动门控（B10）留现场：物理动作独立拍板 + 他机阈值须现场标定，本轮只登记不实现。
- **B14 零位核对可视化已落地（离线渲染工具）**：`md_zero_pose_mirror.py`——真 MuJoCo 渲染（DuckBuddy `robot_allcollisions.xml` + `rev-a/mjcf/assets` STL，mujoco 3.7 的 `meshdir` 必须绝对路径，实测编译 15 joint/38 mesh）。`--demo` 用 HOME 姿态、`--state <json>` 读真实 `robot.state` 帧（15 关节 + `safety.gravity`），出 front/side/iso 三视角 JPEG + 逐关节角 vs HOME 偏差表。一手依据：DuckBuddy `joint_align/server.py:1-14,320-393`（只读、先 relax、从不发 enable/move）、头颈翻案文档（fanhao 固件 `raw=zero_raw+sign·rad·4096/(2π)`、HOME neck/head_pitch=+0.3491、dir 已修正 +1）。证据 `zero-pose-mirror-demo-20261218.json` / `zero-pose-mirror-real-20261218.json` + 6 张对照图；8/8 自检（含抹关节/抹重力/mouth 错位/伪造实机/ship 假绿负对照）。**只读不连板、不发 enable/move/0x0B/寄存器写**；a6 真实首帧是躺倒态（`fallen=true/limp=true`）≠零位中立，真"手摆到 0°对照画面一致"需现场人手 + 人眼，UNVERIFIED。B14 并入 `md_pc_console_borrow_judge.py` 的 C 维（判据 13→14 自检，门禁 §4.182 计数 +15）。
- 许可：kissqy/Studio/maker 非标准 OSI 或个人非商业，只借思想；商用前仍须逐项核 LICENSE。
- **`ship_verdict=NOT_SHIPPABLE` 不变**，零物理动作、零板写。

## 9. Echo-RoboWorld 外部印证（2026-12-18 补，只借思想零代码拷贝）

用户给外部仓 `WayneJin0918/Echo-RoboWorld`（港大等，arXiv:2612.18985）——双臂机器人操作 + MiniMax-H3 动作条件视频世界模型。经 `gh api` 一手查（tarball 留档 `.upstream/Echo-RoboWorld`，git clone 走 schannel TLS 失败；逐条 grep -n 复核 file:line），结论：**赛道不同**（非舵机双足/行走/RL；文件树无 web/gui/console 上位机）、**LICENSE pending / NOASSERTION 不可拷代码**。因此只借方法论思想作外部印证，零代码拷贝。

### 9.1 七条范式（一手 file:line 已复核）
- **E1 显式默认拒绝审计门** `wam_hpack.py:40-42,54` + `wam_postgen.py:348`：放行须 `production_approved is not False` 且 `status=='complete'`，报告与索引分离发布——UNVERIFIED≠PASS 的工程化三态门。★唯一新意：比普通 pass/fail 更严的"显式默认拒绝"。
- **E2 拒非有限 JSON** `wam_postgen.py:31-32,193`：`parse_constant=reject_json_constant` 拒 NaN/Infinity——同构于本项目 NaN/inf refuse。
- **E3 版本契约 + sha256 + 只读张量头** `h3_posttrain_contracts.py:14,17,30-31,35-36,43-51`：`REFERENCE_VERSION`/`RNG_CONTRACT` 版本化、`file_sha256` 分块读、`validate_rgb01` finite[0,1] 有界、`adapter_header` 只读 safetensors 头不读张量——同构于 sha 锚定/有界只读。
- **E4 固定探针 + 离线复现** `probes.py:1-3,20,311` + `docs/TRAIN.md:58-60`：same 6 clips/same seed、in-loop+offline 双路、matched-seed counterfactual（`h3_dmd_probes.py`）——同构于固定 fixture + 负对照必红。
- **E5 帧对齐标定优先** `docs/INPUTS.md:31`："Uncalibrated trajectories or joint commands alone are not valid inputs"——同构于"一手定值 vs 工程初值/禁止推演"。
- **E6 契约名自带边界** `h3_posttrain_contracts.py:17`：`RNG_CONTRACT='rank_start_reseed_v1_not_exact_resume'` 名字本身声明"非精确续训"——同构于"标 UNVERIFIED 不猜"。
- **E7 报告与索引分离** `wam_hpack.py:42-44`："audit 完成但索引未发布则拒"——同构于 accepted≠物理 / COLLECTED≠PASS。

### 9.2 不采纳与边界
- 不采纳：任何源码拷贝（LICENSE pending/NOASSERTION）；PC 控制台（该仓无此面）；把 E1 落进现有门禁口径（会污染 4688 判据，只登记待单独拍板）；VSA 稀疏注意力/few-step 蒸馏/世界模型训练（赛道不同）。
- 判据：`md_echorw_borrow_judge.py` 12/12 自检（9 改坏负对照必红 + 7 本地镜像锚点真存在），真判 `ECHORW_BORROW_OK`，证据 `echorw-borrow-20261218.json`；接台账 147→148、CLI 94→96、MCP 59→60、门禁 §4.183（+13 工具判据）。
- **只借思想、零代码拷贝、零板写、零物理动作；`ship_verdict=NOT_SHIPPABLE` 不变。**
