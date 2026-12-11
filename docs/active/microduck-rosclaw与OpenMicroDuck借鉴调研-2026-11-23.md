# ros-claw/microduck 与 OpenMicroduck 借鉴调研（2026-11-23）

_用户给两个源：「ros-claw/microduck」+ makerobots OpenMicroduck 教程，问「有没有值得借鉴的」。_
_铁律：一手核验、仓库走 GitHub 官方 API 不信搜索结果、不编造、借鉴≠照抄、不改门禁/状态字段。_

## 0. 两个源的性质（先分清再谈借鉴）

| 源 | 真伪/规模（GitHub 官方 API 核） | 性质 | 与本整机关系 |
|---|---|---|---|
| `ros-claw/microduck` | ✅ 真实，8★，Apache-2.0，624 MB，main，11-01 push | **纯 MuJoCo 仿真游戏集**（README 明写 "simulation-only... hardware deployment not demonstrated"）：三/四鸭跳绳、四鸭马戏、Jev 生存 | 控制/证据方法论可借鉴；**无硬件线**，不能当装配/固件依据 |
| `JoyandAI/OpenMicroDuck`（教程 BOM 里的仓库） | ✅ 真实，298★，Apache-2.0+CC-BY-NC-SA，122 MB，11-18 push | **开源整机硬件**：从零件到走路，含 `cad/`(stl/stp)、`hardware_spec/servo/`(飞特规格书)、`docs/servo.md`/`architecture.md`、`policies/`(9 个 ONNX)、`motion-lab/` | **硬件同款**（HD-1910M ×15 + Radxa Zero 3W + HAT 含 IMU），直接对标我们的整机落地 |
| makerobots 教程 `makerobots.cn/tutorial/OpenMicroduck` | 卓研AI机器人极客，7 章 | 教程正文只 SSR 渲染第 1 章（BOM）；2 编号/5 中位校准/6 调试运行为 SPA 懒加载，本轮未取到正文 | BOM 与「结构页 ID 归属」已取到，可交叉验证 |

## 1. 🎯 最有用的发现：我们的 ID→关节映射被独立一手源交叉验证

教程 `/product/openmicroduck/structure` 页给出完整 15 关节归属，**与台账「参考关节名」列逐项一致**：

| ID | 开源整机结构页（HD-1910 改版） | 我们台账参考名（来自 `model.rs`） | 一致 |
|---|---|---|---|
| 10–12 | 右髋 偏航/滚转/俯仰（yaw→roll→pitch） | 右髋 yaw / roll / pitch | ✅ |
| 13 / 14 | 右膝 / 右踝 | 右膝 / 右踝 | ✅ |
| 20–22 | 左髋 偏航/滚转/俯仰 | 左髋 yaw / roll / pitch | ✅ |
| 23 / 24 | 左膝 / 左踝 | 左膝 / 左踝 | ✅ |
| 30 | 颈部俯仰（交到躯干） | 颈俯仰 | ✅ |
| 31–33 | 头部俯仰/偏航/滚转 | 头俯仰 / 头 yaw / 头 roll | ✅ |
| 34 | **嘴，第 15 个舵机，不进走路策略** | 嘴 | ✅ |
| 200 | 机身 IMU（挂舵机总线，走路策略读陀螺+重力方向） | ID200 留 IMU（台账注） | ✅ |

**意义**：SSOT 订正⑬未决项①（「官方镜像固化的 ID→关节映射须装机后 identify 实测，防作者改排位」）现在有**第二份独立一手源**（开源整机结构页，非同一仓库 fork）佐证 `model.rs` 参考值。仍不能替代装机实测，**但排位被作者暗改的风险显著降低**——装板后 `identify_joints.py` 逐关节扳一遍仍要做，只是从"完全未定"降为"高置信待确认"。

## 2. 舵机规格：几个可以直接补强台账的硬参数（来自 `docs/servo.md` 一手规格书）

- **HD-1910 恒力/模式**：规格书写 **模式 2 恒流、默认模式 4 为 PD 位置（标注 Sim2Real）**；平替要求"具备编码恒力（电流环或电流限制位置）"，因为卸力、接触、BAM 都依赖它。→ 与我们上板裁决（v167 `open()` 不校验 mode、保持 mode 0）不冲突，但提示：**mode 0 是否等于 HD-1910 规格书的"模式2恒流"语义待查**（我们烧的是飞特编号 0，v167 源码对该字段无校验）。装板后 `check_registers` 应回读 reg33 与恒力行为一起看。
- **波特率**：官方 `/dev/ttyS2 · 1 Mbps · Dynamixel v2`，`baud_rate=3` 即 1M；启动校正写 `return_delay_time=0, baud=3, pwm_slope=255, shutdown=52`。→ 我们台架已固定 1M，但**`return_delay_time`/`pwm_slope`/`shutdown` 三个寄存器在我们台账里没有核对项**；装板前值得加一条只读回读（注意飞特与 Dynamixel 寄存器映射不同，不可照抄 XL330 地址）。
- **针序反了**：HD-1910 是 AMP2.0-3P **1=Signal / 2=Vcc / 3=GND**，与 XL330/RD05T 的 1=GND/3=Signal **相反**，不能按 XL330 线序直插。→ 与我们台架 SOP 记的"1=信号、2=V、3=G"一致，**我们是对的**；装 HAT 时接线仍要按这条核。
- **电压**：HD-1910 4–8.4 V，2S 锂电（7.4 V）可直接设计；过压阈 10 V。→ 与我们"别在满电 8.4 V 做堵转"一致（8.4 V 是上限零余量）。
- **扭矩**：HD-1910 @6V 堵转 12 kg·cm / 额定 3 kg·cm，是 XL330 的两倍量级；换执行器必须重训（BAM M6 按 XL330 电压控制律建模）。→ 解释了我们为什么必须走 kissqy/fanhao 的 HD-1910 固件线而非官方 XL330 ONNX 裸跑。

## 3. `ros-claw/microduck` 可借鉴的方法论（不是硬件，是证据纪律）

README 与 docs 体现的做法，与本项目"铁律"高度同源，可作为**外部对照佐证我们的方法不是自创**：

1. **证据分级显式化**：其 `docs/servo.md` 用「官方 / 源码还原 / 规划 / 未定」四档标注每个结论——与我们 `UNVERIFIED != PASS`、`COLLECTED != PASS`、`这是推的` 同构。可借鉴把"证据等级"列直接进台账表格。
2. **接触审计（contact audit）与保真度披露**：`PHYSICAL_FIDELITY_AUDIT.md` 明说"保守碰撞包络 ≠ 视觉三角精确"、给出最大穿透毫米数（如 1.64 mm / 23–37 mm）。→ 我们做全总线验收/步态时也该给"量级 + 局限"，而非只写 PASS。
3. **失败实验保留**：README 明写"contains code, weights, **methods, failed experiments and replay evidence**"，历史原型与失败实验不删。→ 我们的台账保留误接/失联/计数假警三次异常处置，方向一致，可继续坚持。
4. **replay 零状态误差**：选定结果用记录输入 + 轨迹 replay 验证（"replays with zero state error"）。→ 对应我们的"两个独立算法互算坐标/单位"与门禁负对照。
5. **不越界声明**：明写 "hardware deployment and autonomous evolution are not demonstrated"、"Practice imports are retrospective simulation records, not online learning"。→ 与我们 `ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed=false` 同构。

## 4. 不能借鉴 / 需警惕

- **`ros-claw` 是 sim-only**：其 rope-skipping/Jev/arena 战术层、Jev 决策、物理布景对**当前整机落地**无直接价值；别把它的仿真成功率（85.7% / 258/260）当我们的验收目标。
- **其 61D→14D@50Hz 与 torque-limited servo 描述**与我们的部署契约一致，但它用的是官方 XL330 ONNX + 自写 rope contract，**不是 HD-1910 实机**，不能当作我们的控制参数来源。
- **教程 2/5/6 章正文未取到**（SPA 懒加载；子域名 `openmicroduck.makerobots.cn` 不通）。中位校准/调试运行的**操作步骤**仍未见一手，不据标题臆测。**第二轮已从仓库 `policies/OpenMD_policy_settings_20261028.json` 补到中位姿态数值表 `home_deg`（见 §6.1）**——但那是"目标角度数据"，不是"怎么把舵机转到该角度并写 EEPROM"的操作流程，两者不能混为一谈。

## 5. 对当前状态的影响

- **不翻转任何字段**：`ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed=false` 不变；关卡 B（只有主板，HAT/电池/结构件未到）仍不过。
- **可立即吸收的**：①台账 ID→关节映射的置信度提升说明；②装板前只读回读清单加 `return_delay_time`/`pwm_slope`/`shutdown`；③HAT 接线按 1=Signal/2=Vcc/3=GND 复核。
- **待装板再定**：mode 0 与 HD-1910"模式2恒流"语义、position_kp 8/16。

## 6. 第二轮深挖（用户再给仓库直链；补上一轮缺口）

_方法：GitHub `git/trees/main?recursive=1` 拿全树（262 条、`truncated=false`），定位后 raw 抓 `policies/*.json` + `motion-lab/*` + `docs/*.md`。仍守一手、不臆测。_

### 6.1 🎯 补上「中位校准」缺口的一半：`home_deg` 15 关节中位角（来自部署 JSON，不是操作步骤）

`policies/OpenMD_policy_settings_20261028.json` 的 `policy.home_deg` 给出**每个关节的中位角度**（notes 原文："HOME: neck_pitch/head_pitch 20 deg, hip_roll -5/+5, hip_pitch -26.2/+26.2, ankle +26/-26, knee 0"）：

| index | joint | 中位 deg | 对应台账 ID | 参考名 |
|---:|---|---:|---:|---|
| 0 | left_hip_yaw | 0 | 20 | 左髋 yaw |
| 1 | left_hip_roll | -5 | 21 | 左髋 roll |
| 2 | left_hip_pitch | -26.2 | 22 | 左髋 pitch |
| 3 | left_knee | 0 | 23 | 左膝 |
| 4 | left_ankle | 26 | 24 | 左踝 |
| 5 | neck_pitch | 20 | 30 | 颈俯仰 |
| 6 | head_pitch | 20 | 31 | 头俯仰 |
| 7 | head_yaw | 0 | 32 | 头 yaw |
| 8 | head_roll | 0 | 33 | 头 roll |
| 9 | mouth | 0 | 34 | 嘴 |
| 10 | right_hip_yaw | 0 | 10 | 右髋 yaw |
| 11 | right_hip_roll | 5 | 11 | 右髋 roll |
| 12 | right_hip_pitch | 26.2 | 12 | 右髋 pitch |
| 13 | right_knee | 0 | 13 | 右膝 |
| 14 | right_ankle | -26 | 14 | 右踝 |

**又一份佐证，但注意同源**：这张表的 index 顺序与台账 ID 序列 `[20..24, 30..34, 10..14]` **逐项对应**，关节名全一致。这是继 `model.rs`、makerobots 结构页之后的**第三份材料**佐证 ID→关节映射。⚠️ 三份同属 pollen/OpenMD 生态（非完全独立的分叉源），且**仍不能替代装机 `identify_joints.py` 实测**——它佐证的是"官方 default pose 用这套排位"，不是"你手上这 15 颗物理件已按此装"。

**可直接用的一项**：`home_deg` 是装板后 `identify` 逐关节扳动时的**参考目标姿态**（站姿 home）。左右对称值清楚（髋 roll ∓5、髋 pitch ∓26.2、踝 ±26、膝 0、颈/头 pitch 20）。装板后拿它对比 `robotctl` 回读的实际角度，可发现装反/装错关节。

**仍是缺口**：怎么把舵机转到中位、怎么把该角度写成零位/EEPROM 的操作流程，仓库这几份文档**没有**（`docs/main_controller.md` 实际是主控选型、无校准内容）。`motion-lab/README.md` 只说 rollout 前"用 1 秒校准站姿"、home_deg 与 MJCF `STAND` 关键帧/ONNX default pose 对齐——属仿真侧，不是实机中位校准 SOP。**不臆测**，留待 HAT 到货后按一手固件/教程再取。

### 6.2 ✅ 澄清 position_kp 悬案：`gain` 是另一量纲，别把 6 套上去

我们 A2 关卡问"部署 toml 的 `position_kp` 取 8 还是 16"。仓库给出关键澄清：

- 部署 JSON `policy.gain = null`（未设）、`policy.resolved.gain = 6`，notes 明写 "gain unset -> 6"。
- `motion-lab/README.md` 逐字段表明确：`gain` = **robotd 伺服环增益**，"和 MJCF 的 `actuator_gainprm`（本模型约 0.55）**不是同一量纲**，不能直接把 6 赋进去"，且 motion-lab 仿真端**不使用**它。

**结论**：这个 `gain=6` 既不是 MJCF 的 kp 0.55，也不能直接当作 SSOT 纠结的 `position_kp` 8/16 来用——它是 robotd 侧伺服环参数。A2 的 8/16 仍需装板读**我们这块板**实际部署 toml 才能定，不因这份仓库的 6 而翻转。⚠️ 版本差：仓库 policies README 写 `robotd 0.13.3`，我们板上是 `0.15.1-dev...g1fa8438` —— **默认值可能随版本变**，更不能跨版本照抄。

### 6.3 部署/运行的一手事实（可直接核我们准备单的命令）

- **部署命令**（`policies/README.md` 原文）：`sudo robotctl policy add walk <owner>/<repo>@policies/OpenMD_walk.onnx`。→ 我们准备单核 `robotctl` 子命令时，这是现成一手样例。
- **6 个 ONNX**：walk / stand / sitstand / ground_pick / kick_right / roulade，sha256 与原 JSON `models.*.onnx_sha256` 逐字节一致；形状固定 `[1,61] -> [1,14]`，观测归一化已烘进图里，**不要**手写脚本从 checkpoint 重导覆盖。
- **槽位配法**（非照抄官方）：walk 槽=OpenMD_walk（velocity m9999）、stand 槽=OpenMD_stand（velstand r3），配 `stand_on_zero_command=true`（零 twist 站立、非零行走）。
- **系统结构**（`docs/README.md`）：板载七个守护进程 + `robotctl`，**只有 `robotd` 能写电机**；IMU 从机 ID 200 挂舵机总线、读数供 50 Hz；头部 I²C IMU 不进平衡环；UART 与舵机均 **1 Mbps**，出厂非 1M 要在初始化改过去。
- **实机运维坑**：sitstand 出现"歪头但没坐下"多因重心靠前——给一点向后行走的惯性即可坐下。

### 6.4 对当前状态的影响

- **仍不翻转字段**：`ship_verdict=NOT_SHIPPABLE`、`live_hardware_accessed=false`；关卡 B（只有主板）不过，不装板。
- **可立即吸收**：①`home_deg` 作为装机 `identify` 的参考姿态表（写进验收准备单，标"参考/待实测"）；②`gain=6` 与 `position_kp` 不同量纲的澄清（避免误套）；③`robotctl policy add` 一手命令样例。
- **待装板再定**：`position_kp` 8/16（读本板 toml）、mode 0 真机 PD 表现、ID=10 mode 未确认、中位校准实际操作 SOP。

## 一手来源
- GitHub 官方 API：`repos/ros-claw/microduck`、`repos/JoyandAI/OpenMicroDuck`（元数据 + contents 列表）；`git/trees/main?recursive=1`（全树 262 条）。
- `https://raw.githubusercontent.com/JoyandAI/OpenMicroDuck/main/docs/servo.md`（全文核读）。
- `https://raw.githubusercontent.com/JoyandAI/OpenMicroDuck/main/policies/OpenMD_policy_settings_20261028.json`（`home_deg` 15 项 + `resolved` + notes 全文）。
- `https://raw.githubusercontent.com/JoyandAI/OpenMicroDuck/main/policies/README.md`、`motion-lab/README.md`、`motion-lab/EXAMPLE_TUNING.md`、`docs/README.md`、`docs/reference.md`、`docs/main_controller.md`、`docs/architecture.md`（关键词段核读）。
- `https://www.makerobots.cn/tutorial/OpenMicroduck`（BOM 段）、`/product/openmicroduck/structure`（15 关节 ID 归属）。
- 既有台账 `docs/active/microduck-舵机ID分配台账-2026-11-22.md`、SSOT 订正⑬。
