# 陆吾 XGO-Duck「成熟产品」深挖：产品矩阵、工程外壳与可直接借的实践

_2026-11-11，Pass114。起因：用户「陆吾的已经是成熟的产品了，是不是还能深挖点什么」。_
_方法：走 GitHub 官方 API（`orgs/LuwuDynamics/repos` + 6 仓 `git/trees?recursive=1`，HTTP 200 全取）拉此前从未抓过的**组织级仓库全清单与源码文件树**，再定点 raw 抓 22 个一手文件；全程不 clone（代理 502）、不碰硬件、不改任何门禁/采购判决。_
_边界：**离线/源码/商品页 ≠ 实机验收**；陆吾硬件/几何/ID/执行器与我们路①不同，算法与工程手法可借、**权重/几何/板型不可移植**。所有新事实标出处与 sha256，查不到的不外推。_

---

## 0. 结论先行

1. **能深挖，而且此前挖的是"一个算法仓"，不是"一个成熟产品"。** 10-09 那份《开源复刻项目-参考价值》只深挖了 `xgoduck_runtime_arduino` 的**算法源码**（recovery/rl_core/calibrate/scs_bus/architecture 的时序结论），项目四源对照 §7 自己写着「**luwu 本地无源码…未抓其源码文件树**」。本轮第一次拿到 **LuwuDynamics 组织 25 个公开仓全清单 + 6 个高价值仓的完整文件树（845 条目，无截断）**，看到的是一条**产品矩阵**（鸭 / 骑行车 / 四足 / 机器狗 / 语音 AI / Robot OS / 社区平台），不是单个鸭项目。

2. **真正的新到货有 3 块**（全仓此前 0 命中或只字未提）：
   - **`xgoduck_runtime_mosaico`**：陆吾自己的**第二套 runtime**，跑 ESP32-S31（ESP-Mosaico V1.2），把行走策略导出成 **C 数组编进固件**、50 Hz 推理、UART 发关节角给下位机、**板载 BMI270 不进策略**。这是我们 10-23「只有一块 ESP32 够不够」讨论的**厂商级答案**：厂商自己也做了砍掉 Linux 的轻量线。
   - **消费级"工程/合规/售后"文档外壳**：`TROUBLESHOOTING.md` / `FAQ.md` / `BUILD_GUIDE.md` / `PRINTING.md` / `ROADMAP.md` / PCBA 生产工艺 + **反接防呆、舵机堵转测试视频**。10-09 完全没读这套"把 DIY 项目包装成可量产、可售后、可诚实声明边界的产品"的外壳——**这是本项目最该抄的一层**（我们要交付打印包 + 装配清单 + 上板验收）。
   - **`test_parity.py` + `export_policy.py`（mosaico）**：教科书级的「**编译产物与原 ONNX 逐位等价 + 坏输入必拒**」离线证明，几乎逐条命中本项目反复踩过的静默 bug（权重没接进计算路径、NaN 进舵机、IMU 无门控乱跳、流解析被污染）。可借手法、不借硬件。

3. **一条过时口径要修**：顶层 `README.md` §4 仍写「不用陆吾 `1910_m6.json`（`actuator: sts3215`）训练」——该禁用理由 2026-10-29 / 11-03 已自我更正为**误判**（`sts3215` 是 BAM 合法键；真正问题是 `max_velocity:100` 拆掉官方限速，且我们本就不用陆吾 m6 作主植物）。详见 §5。

4. **仍然不能宣布的东西一个没变**：陆吾 FAQ 自己明写**没有可购买套件**（约 US$400 是自搭估算、非报价）、「其它训练任务只是实验、未集成运行时 + 无重复硬件证据就不算能力」、「外观相似的舵机未必兼容执行器」。这些是**现成的、产品级的诚实边界措辞**，正好加固我们的 `UNVERIFIED ≠ PASS`；R3（500k 位宽）、5 条原始 `INCONCLUSIVE_*` + 第 7 条 roller 悬案仍全部 `UNVERIFIED`。

---

## 1. 产品矩阵全景（25 公开仓，本轮第一次列全）

来源：GitHub API `orgs/LuwuDynamics/repos?per_page=100&sort=pushed`，HTTP 200，25 条，抓取日 2026-11-11。按用途分组（★/许可/最后推送均为 API 一手读数）：

### 1.1 XGO-Duck 鸭线（本项目唯一相关线）
| 仓 | ★ | 许可 | 最后推送 | 本轮前认知 |
|---|---:|---|---|---|
| `xgoduck_hardware` | 1886 | 无 LICENSE（意图个人/教育、商用另授权） | 11-08 | 10-09 挖了装配/BOM 存在性，**未读 docs/ 工程外壳** |
| `xgoduck_runtime_arduino` | 145 | 无顶层许可（含 Apache/MPL 第三方） | 11-09 | 10-09 深挖算法源码（C2–C6），**未读 architecture.md 全文工程细节** |
| `xgoduck_rl` | 123 | **Apache-2.0** | 11-09 | 已知；13 个任务配方、`1910_m6.json` HLS1910 BAM、导出烤 normalizer |
| `xgoduck_runtime_mosaico` | 9 | 无 | 09-28 | 🆕 **本轮首次**，全仓此前 0 命中 |
| `xgoduck_community` | 0 | 无 | 11-07 | 仅 Studio 文档提过"是投稿站、不是控制台"，未读内容 |

### 1.2 其它产品线（与鸭线**不混**，只作"厂商工程能力"旁证）
| 仓 | ★ | 许可 | 定位（API 描述） |
|---|---:|---|---|
| `xgorider2_rl` | 1 | Apache-2.0 | 🆕「**跑在原生 ESP32 上的 RL 平衡控制器**」 |
| `xgorider2-firmware` | 0 | Apache-2.0 | XGO Rider 固件 |
| `RIG-Muse` | 4 | Apache-2.0 | 🆕 ESP32 原生固件：表情动作/动画眼/音效/摄像头/传感器 |
| `rig_omni` | 144 | 无 | 🆕 ESP32-S3 多形态固件：语音 AI / 情绪动画 / IMU 平衡 / MCP 远程工具 / OTA / 圆屏 |
| `rig_local` / `rig_local_web` | 3 / 1 | 无 | 本地烧录台（无服务器，配置后设备直连 LLM/ASR/TTS/VLM） |
| `luwu_os` | 10 | Apache-2.0 | Robot OS（CM4/CM5 桌面 OS，Qt Launcher + PySide6） |
| `luwu-ros` | 1 | MIT | XGO CM5 ROS Image |
| `luwu_mjlab` | 18 | Apache-2.0 | 🆕 陆吾**四足**训练栈（Mini2S/Mini2SW/Lite3），mjlab 1.2.0 |
| `xgo_doglib` / `xgo_android` / `xgo_ios` | 55 / 5 / 2 | 无 | 机器狗运动库 / 手机 App |
| `rdk-x3` / `RaspberryPi-CM4/CM5-*` / `xiaolu_mcp_ha` / `mcp-demo-browser` | — | 多 MIT | 边缘计算 / HomeAssistant MCP / 浏览器 MCP 示例 |

🔑 **矩阵读法**：陆吾不是"一个人做了个鸭"，而是**一家公司把 RL 训练（`xgoduck_rl`/`luwu_mjlab`）+ 双脑固件（`runtime_arduino`）+ 单 MCU 固件（`runtime_mosaico`/`xgorider2`）+ Robot OS + 语音 AI + 烧录台 + 社区平台 + 手机 App 全栈铺开**。这解释了为什么它的文档有量产级完成度。我们只借鸭线，其余作旁证，**不混进路①判决**。

---

## 2. 真正的新到货（本轮首次一手取到）

### 2.1 🆕 `xgoduck_runtime_mosaico`：单 MCU 砍掉 Linux 的厂商级答案

`main/policy_manifest.json`（sha256 `16e8b216…`）实读：

```json
{"model":"xgoduck_walk.onnx","sha256":"fcab16d7…","input":[1,61],"output":[1,14],
 "architecture":[61,512,256,128,14],"activation":"ELU alpha=1",
 "weight_floats":197896,"weight_bytes":791584}
```

- `README.md`（sha256 `c10b0bd6…`）原文要点：行走策略由 `xgoduck_rl` 训练，导出后**转成 C 数组编进固件**；ESP-IDF 6.1.0 / esp32s31；**50 Hz 推理**，网页摇杆遥控，UART 把关节角发给下位机；下位机先以 115200 要求对端切 **2,000,000 baud** 再收发；**板载 BMI270 不进策略**（策略吃下位机回传的 IMU/关节角/关节速度）。
- 网页默认端口 80（不同于 arduino runtime 的 9527）；连接断开/页面后台/反馈超时 → 推理停止回默认构型，重连需再点开始。

**对本项目的意义**：呼应 10-23 XGO-Duck 对照里"四个策略全吃 61 维本体感觉、不吃视觉"的判断，进一步给出**厂商自己也在做"去 Linux、单 MCU、策略固化进固件"**的成品形态。它证明"61→14 的小 MLP 能在单 MCU 上 50 Hz 跑"是产业现实，不是我们推的。但它是**另一套硬件生态**（ESP-Mosaico 板 + 下位机），**不能替我们路①的 Radxa + Rust robotd 链**；价值是"部署形态的可选谱系"与下面的 parity 工程手法。

### 2.2 🆕 消费级"工程/合规/售后"文档外壳（最可借鉴的一层）

10-09 只挖算法，这批 docs 全文是首次读。逐份给出**可借的具体条目**：

**`docs/TROUBLESHOOTING.md`**（sha256 `aa50bdec…`）—— 8 行故障表，每一行都是"症状 → 先查什么 → 下一步"：
- 两个舵机同时响应 → **重复 ID** → 断开共用总线逐颗配；
- 关节反向 → 查 ID 位置/左右装反/零位 → **对比 PDF 与运行时映射，不要靠改策略顺序补偿**；
- 运动中重启 → **带载电压不足/连接器容量** → 停下查整条供电路径，**不要换更热的电源反复重试**；
- 默认位姿卡滞 → 装配朝向/关节零位/线被夹 → 支撑下卸力、先修机械原因；
- 振荡/发热 → 标定/增益/机械阻力 → 停下来对照文档配置再调；
- 无 IMU 数据 → 板朝向/焊接/I²C → 对照原理图与运行时 IMU 诊断。
- 末尾**求助边界**：附硬件版本/舵机料号固件/电池参数/清晰接线照/运行时状态抓取，且**明确要求不要公开 Wi-Fi 凭据、IP 敏感日志、个人购买信息**。

> 映射：这张表几乎逐条对上本项目已踩过的坑（重复 ID、左右装反、零位、带载掉电、无关节限位）。可直接作为我们**上机故障排查清单的骨架**（B7 采集骨架已做只读采集，这张表补"症状→处置"侧）。

**`docs/FAQ.md`**（sha256 `00fa6bb3…`）—— 产品级诚实边界的范本：
- 「要不要先训模型？」→ **不用**，运行时自带 walk/getup/pick ONNX，但仍需匹配的硬件/舵机设置/标定；
- 「能不能无机器人探索？」→ 可以看代码/在 CUDA 机跑训练仓，但**没有经过验证的浏览器模拟器**；官方 Microduck 模拟器是**上游学习参考，不是 Uno Q 变体的仿真**；
- 「成品还是套件？」→ **明确无套件/库存/零售价/交期**，约 US$400 是**自搭估算非报价**；
- 「能不能直接用 Microduck 软件/策略？」→ **不要假设**，尺寸相同不证明动力学/命令语义相同；
- 「现在能做什么？」→ 只有 walk/getup/pick 控制路径，**其它训练任务是实验，直到有匹配的运行时集成 + 可重复的硬件证据**；摄像头/语音/skating 等**不是本版本已确立能力**；
- 「改外壳/执行器？」→ **改变质量/惯量/关节限位/足底接触的机械改动就是控制改动**，重查装配与标定、评估是否需重训，**外观相似的舵机未必是兼容执行器**。

> 映射：这几条可直接升格为我们文档边界的现成措辞——尤其「尺寸相同不证明动力学/语义相同」（对治"3mf 里有轮滑件≠轮滑版能走"）、「机械改动=控制改动」（对治"换金属件/换轮滑件就当能跑"）、「实验任务未集成运行时+无硬件证据不算能力」（正是 `INCONCLUSIVE_ROLLER_POLICY` 的产品级表述）。

**`docs/BUILD_GUIDE.md`**（sha256 `8bfda52a…`）—— 分级上电作业指导（和本项目 B1 上板验收逐条对齐，且多处更细）：
- **逐颗配 ID**：一次只接一颗，分配 `10–14/20–24/30–34`，**raw 2047 中位**，写增益后贴标签（重复 ID 会收到同一份写）；
- **装配检查点**：25 页 PDF 分阶段对照（先不装螺丝的页、线在关节封闭前先接、左右朝向不同、TPU 鞋底方向）；
- **上电前 5 项**：15 个唯一 ID 全部应答（嘴是 ID34）、装配与 PDF 一致且线不卡、极性/供电上限已确认、机器人有支撑且关节远离手、运行时报新鲜 MCU 反馈 + IMU 可用；
- **分级测试**：先 inference-only → 支撑下默认位姿 → 平地低指令行走 → 再测 pick/recovery；测 pick/recovery 前先确认**卸力行为**（会塌、要支撑）；遇方向异常/卡滞/发热/反馈不稳就停下诊断；
- **出厂零位不是你的零位**：「Factory zero values are a reference from another assembly, not a substitute for calibrating your robot」，且**逐关节机械零位照片集仍缺**、校准前要先拿到；`zero_pos.json` **私密备份**；
- **可复现台账**：记录打印机/材料/切片参数、板版本、舵机供应商/固件、电池、三仓 commit、策略 hash、标定日期、运动测试观察。

> 映射：与本项目 `DEVICE_ZERO≠编码器零位`、HOME 对齐、EEPROM 时序、`link_evidence`/`board_capture` 骨架同向；**新增可借**：分级上电顺序、"出厂零位≠你的零位"的措辞、三仓 commit + 策略 hash 台账、求助时脱敏。

**`docs/PRINTING.md`**（sha256 `a1f8f8c4…`）—— 同款 XGO-Duck 的**独立打印物料清单**，可作我们 fanhao 11-02 版 3mf 的第二来源交叉核对：
- V5 音视频版 vs V2 原始版**头部件不能混**；一份背包外壳二选一（V1 / V1.1）；
- 命名规则 `2x_`/`4x_` = 份数、左右文件不同、保留原始文件名（含拼写 `mouth_buttom_tpu.stl`）以兼容链接；
- 30 个结构件 + TPU 件（脚印 `2x_foot_bottom_tpu`、嘴 `mouth_buttom_tpu`/`mouth_up_tpu`）；
- **轮滑可选件**：`2x_tire_support` + `4x_tire` + `4x_tire_axis`（另加 4×M2×6 沉头自攻 + 8×`10×15×3` 轴承）；
- **诚实边界**：打印参数（品牌/喷嘴/层高/壁/填充/支撑/朝向/缩放/公差、TPU 硬度、打印时长、耗材质量）**全部未实测**；大批量前先打**一个舵机座 + 一个轴承座**验配合、查左右朝向与走线间隙；**"别的 revision 的切片工程不是这套 STL 的已验证 profile"**。

> 映射：与本项目"受力件改金属 ¥45、TPU 未单列、跨仓只对照清单不混几何、ToF 孔距待卡尺"同向。**新增可借**："先打舵机座+轴承座验配合再整盘"的最小验证件策略；"别版切片工程≠本版验证 profile"（对治拿 fanhao 3mf 当唯一真值却未验配合）。

**`ROADMAP.md`**（sha256 `25885d46…`）—— 「每个里程碑**要有完成证据才算完成**」「proposed sequence, not a delivery schedule」「不因仿真里有任务就捧成能力，要逐条集成+评估」——**产品级的 `UNVERIFIED ≠ PASS` 措辞**。

**PCBA 量产旁证**：`docs/BOM.md`（sha256 `97a1d6f3…`）+ `PCBA/ProductionDocuments/生产工艺.txt` + 两张测试视频 `Reverse connection foolproof test.mp4` / `Servo Stall Test.mp4` + `SilkscreenLayout/*.pdf` + Gerber 文件。⇒ 一个"能卖成品"的项目会留下**防反接测试、堵转测试、生产工艺、丝印图**；我们做整机虽不自产 PCBA，但这提示**上板验收应有对应的"防反接/带载/堵转/散热"实测项**（当前 B1 清单以通信/识别为主）。

### 2.3 🆕 `xgoduck_community`（11-07 新建）：把鸭做成平台生态

`README.md`（sha256 `bbe8f701…`）：社区作品目录，四板块 = **结构 / 整机固件 / 动作模型 / 音视频交互**；有专门的**轮足改装**示例位（`examples/demo/duck-roller.md`）、RL 训练、视觉示例；站点用原生 HTML/CSS/JS、Node 22+ 零第三方依赖、GitHub Actions 自动部署 Pages；**给 AI Agent 准备了投稿提示词**（`docs/AGENT_SUBMISSION_PROMPT.md`）。

> 意义：陆吾在**主动外的"轮足改装"纳为官方社区板块**——我们 11-11 刚拍板"本项目也做轮滑版"，说明这不是孤例、有同行生态。但示例文件自己明写「**这是虚构演示，没有实际模型文件**」⇒ 社区目录**不构成任何轮滑策略/几何的可下载证据**，不可当 `INCONCLUSIVE_ROLLER_POLICY` 的闭合材料。

---

## 3. 可直接借的工程实践：`mosaico` 的 parity 手法（不绑硬件）

`tools/export_policy.py`（sha256 `cc8aa008…`）+ `tests/test_parity.py`（sha256 `ba6c6f75…`）是**离线证明"编进固件的 C 与原 ONNX 逐位等价"**的完整实现。手法层（非硬件）逐条可映射到本项目的部署链门禁：

| mosaico 做法（一手） | 命中本项目哪个坑 | 可借的工程手法 |
|---|---|---|
| 导出时**严格图结构白名单**：节点 op 序列必须 `['Sub','Div','Gemm','Elu'×3…]`、I/O 必须 `[1,61]→[1,14]` float32、Gemm 属性只许 transB=1/alpha=beta=1、Elu alpha=1，不符直接拒 | `deploy61` 分母差 1157×、normalizer 没烤进图 | **导出即结构校验**，把"支持哪一种图"写成正向白名单，不在推理期猜 |
| 输出 `policy_manifest.json` 带 `sha256`/`input`/`output`/`architecture`/`activation`/`weight_floats`/`weight_bytes` | manifest 契约矩阵、导出与 run 同放 | manifest 结构可直接对账；导出物与来源 ONNX 绑 sha |
| **150 组 ONNX↔C 随机向量**逐位比对（rtol/atol 2e-4），打印最大绝对误差 | 我们反复强调"验证问量动没动、量级对不对" | 部署产物必须有**数量化的一致性回归**，不是"导出成功"就算过 |
| **NaN/Inf 注入必被拒**（3 个索引 × 3 类坏值，`policy_run` 必须返回 false） | ONNX 空输出/非有限值进舵机 | 有限性守卫 + 负对照 |
| **权重重定位测试**：显式指针必须控制每层**包括输出 bias**（改最后 bias 输出恰好 +0.25）；**零除子的 normalizer divisor 不得到达舵机** | `deploy61` 那类"权重没真接进计算路径"的静默 bug；`rehearse_deploy.py` 写死 XL330/kp200 | **改一个权重→输出必须按预期变**的正向断言 + 负对照，专治"参数写了没生效" |
| **IMU 新鲜度门控**：时间戳未来/过期/samples=0/error/estimate_invalid 任一即 `fresh=false` | BNO085 `0x08` 走路跳 20–60°、我们 `bno08x.rs` 无跳变门控 | 数据新鲜度 + 有效性门控，是"别信内置融合/原始报告"的工程落地 |
| **流解析抗污染**：C 与 Python 解析器对坏 CRC / NaN 载荷 / 夹杂 `DUCK_IP=…` 字符串的字节流**逐字节同解** | 裸子串匹配被反义复合词反噬、半双工尾字节截断 | 解析器**双实现交叉验证** + 脏流负对照 |
| 姿态估计**额外线加速度不得把 gravity 拉向加速度轴**、恒定 roll 积分校验 | BNO08x `gravity` 跳=摔 | 融合算法的物理不变量单测（范数=1、线性加速度不污染姿态） |

> 📌 这一节是"取长补短"里**最不需移植、最该抄**的一层：它全是 Python/ctypes/ONNXRuntime 的离线测试，与具体舵机/板子无关。可评估并入我们 `microduck-software/tools/hd1910/` 的部署链门禁（作为**纯新增**工具，带负对照、不改既有计数口径），但本轮**只记录、不落地**，避免把新依赖/新工具塞进刚 CI 转绿的链。

---

## 4. 与既有判决的交叉印证（不是新结论，是四源→五源）

- **"换 plant 必重训 / 几何质量惯量不适用"**：`xgoduck_rl` README（sha256 `d73b90c6…`）原文「geometry and inertia **differ from MicroDuck**」；`FAQ`「尺寸相同不证明动力学/语义相同」；`BUILD_GUIDE`「外观相似的舵机未必兼容执行器」。⇒ 与官方 MJCF=XL330、fanhao 清单全 XL330 仿真值三源**再加一源**，我们的"装机实称实量 + 换 plant 重训"是**五源互证**。
- **"离线≠实机验收"**：`ROADMAP`「里程碑要有完成证据」、`FAQ`「实验任务未集成+无硬件证据不算能力」、社区示例「虚构演示、无实际文件」⇒ 与官方「Absent fields are not evidence」、kissqy「源码公开不扩大验收范围」、fanhao「Board acceptance still required」同向。
- **"多 ONNX 技能切换"**：10-09 已记 arduino runtime 8 个 ONNX + 0.2s 预热；本轮 `architecture.md`（sha256 `f8cde5a3…`）全文补出工程细节：**准备期 0.2s 空闲预热、>0.5s 未成取消、跌倒/停止/切模式立即取消、恢复判断先于动作激活避免覆盖同周期跌倒、Roulade 1.7s / Kick 0.4s / Stand 1s 时序、逐帧翻滚记录走 `/api/roulade-timing` 而非实时写日志**、**500ms IMU 过期阈值 / 150ms 主机反馈超时 / Bridge 退避 250→2000ms / 恢复后回 `shadow` 需重新显式使能 / KP/KD 不在上电切换时自动覆盖（仅嘴 ID34 固定 KP10/KD20）**。⇒ 都是 10-09 未记的**非算法工程细节**，可作我们安全层/状态机的参考清单（阈值不照抄，按我们 plant 实测定）。

---

## 5. 自我纠错与过时口径（必须处理）

1. 🔴 **三处过时口径与本轮处理（结论/数值零改动，只盖订正指针）**：现行权威口径是 `tools/hd1910/plant_spec.py:89-93`（2026-10-29 纠正）＋ `workbuddy-history/memory/2026-10-29.md`：BAM `bam/actuators.py` 注册表里 Feetech 唯一合法键就是 `sts3215`，**"actuator 误标 sts3215"是误判**；陆吾 `1910_m6.json` 真正的问题是写了 `max_velocity=100`（≈5730°/s）**覆盖官方 ≈5.22 rad/s 内部限速**。「不用陆吾 m6 作训练主植物」（用台架 m5 / 目标飞特官方 m6）的**结论始终成立**。过时的是理由，且分散三处、彼此还会互相引用传播旧说法：
   - `README.md` §4「不用陆吾 `1910_m6.json`（`actuator: sts3215`）训练」→ 已加订正指针；
   - `tools/plant.py:54-55`「that file is an STS3215 rename…not an HD1910」→ 已加订正注释（**未动任何数值/训练行为**，该文件是训练权威源）；
   - `docs/active/microduck-HD1910软件方案.md` 行 83-87 的 11-03 注引用了上面那句旧注释、据此推"因名字误标"→ 已再加一条 2026-11-11 再订正，保留上段作史料。
   - ⚠️ **查真相链**：`plant_spec.py`（带日期纠正、是 BAM 注册表语义源头）> 引用它的 `plant.py` 旧注释 > 再引用旧注释的方案文档。三者矛盾时按 memory 准则 3「两来源互相矛盾⇒查真相、项集合绑单一权威源码」取 `plant_spec.py`。**本轮只订正理由，不改结论、不改数值、不碰采购域。**
2. 🔴 **本轮自身两个工具 bug（已当场修，记录在案）**：① `while read` 从 Windows CRLF 文件拼 URL 得 `master\r` → trees API 全 HTTP=000/rc=3，去 `\r` 后 200（**同型于 Pass112 `--names` CRLF 坑，再次命中**）；② `$REPO__$PATH1` 被 shell 当变量 `REPO__`（空）→ 5 个 README 互相覆盖，改 `${REPO}__${PATH1}` 重抓。**教训**：抓取脚本的 URL/文件名拼接必须带花括号与显式去 CR，且用 HTTP 状态码 + 逐文件 sha256 自证，不能只看"curl rc=0"。
3. ⚠️ **避免重复记功**：10-09 已深挖 `recovery.py` / `rl_core.py` / `standing_imu.py` / `calibrate.js` / `scs_bus.h` / architecture 时序总纲；本轮对这几项**不重新算贡献**，只补"全文级工程细节"与"此前未抓的仓/文档"。

---

## 6. Scope / 仍不闭合

- 本文是**产品与工程实践深挖**，不改采购判决、不改任何门禁计数/契约、不宣布任何策略能跑。SSOT / `build.py` / 两份手改 xlsx / `.ref/` 生成源一律未动（采购域零改动）。
- 一手来源均为**联网 raw / GitHub API**（抓取日 2026-11-11）；22 个关键文件落在 `out/_tmp_luwu_src/`（`**/out/*` gitignored，不入库），主文关键文件记 sha256 供复核；6 仓完整文件树 JSON 在 `out/_tmp_tree_*.json`（同样不入库）。
- **未取得/未验证**：`Assembly_Guide.pdf` 正文、PCBA  Gerber/生产工艺文本与两张测试视频内容（仅确认存在）、`luwu_os`/`rig_omni`/`xgorider2_rl` 源码未深读（只列定位）、陆吾任何整机/套件的可购买性与实机运行证据（FAQ 明说无套件、无验证模拟器）。⇒ 全部标 `UNVERIFIED`，`UNVERIFIED != PASS`。
- 陆吾硬件是 **Arduino Uno Q + STM32U585 / ESP32-S31 + HLS1910 BAM + QMI8658/BMI270 + 自有 ID**，与路① **Radxa Zero 3W + Rust robotd + HD-1910 + 官方 ID 20-34 + 总线 IMU200** 是**不同线**；本轮所有"可借"仅限算法/工程手法/文档边界，**不构成跨线可移植性**。
- R3（`INCONCLUSIVE_RATE_MISMATCH`，500k 位宽未消）、5 条原始 `INCONCLUSIVE_*`、第 7 条 `INCONCLUSIVE_ROLLER_POLICY` 状态一律不变；社区"轮足改装"板块不构成轮滑策略可下载的证据。

---

## 7. 一手出处清单（可复核）

| # | 一手来源 | 本文用到 |
|---|---|---|
| 1 | `https://api.github.com/orgs/LuwuDynamics/repos?per_page=100&sort=pushed`（HTTP 200，25 条） | 产品矩阵全景、★/许可/推送日 |
| 2 | `.../git/trees/{master|main}?recursive=1` × 6 仓（HTTP 200，845 条目、无截断） | 首次拿到源码文件树，发现 mosaico/mjlab/community |
| 3 | `xgoduck_runtime_mosaico/README.md` `c10b0bd6…` | 单 MCU / C 数组固件 / 50Hz / 2Mbps / BMI270 不进策略 |
| 4 | `xgoduck_runtime_mosaico/main/policy_manifest.json` `16e8b216…` | 61→14 / `[61,512,256,128,14]` / ELU / 197896 权重 |
| 5 | `xgoduck_runtime_mosaico/tools/export_policy.py` `cc8aa008…` | 严格图白名单 + manifest 派生 |
| 6 | `xgoduck_runtime_mosaico/tests/test_parity.py` `ba6c6f75…` | 150 向量逐位比对 / NaN 拒绝 / 权重重定位 / IMU 门控 / 流解析交叉 |
| 7 | `xgoduck_hardware/docs/{TROUBLESHOOTING,FAQ,BUILD_GUIDE,PRINTING,BOM}.md` `aa50bdec…`/`00fa6bb3…`/`8bfda52a…`/`a1f8f8c4…`/`97a1d6f3…` | 故障表 / 诚实边界 / 分级上电 / 独立打印清单 |
| 8 | `xgoduck_hardware/ROADMAP.md` `25885d46…` + 文件树 PCBA 生产文档/测试视频 | 证据级里程碑 / 量产级验证旁证 |
| 9 | `xgoduck_runtime_arduino/docs/architecture.md` `f8cde5a3…` | 准备期/时序/500ms 阈值/退避/KP-KD 不覆盖（全文工程细节） |
| 10 | `xgoduck_community/README.md` `bbe8f701…` + `examples/demo/duck-roller.md` | 四板块平台 / 轮足改装纳为官方板块 / "虚构演示无模型" |
| 11 | `xgoduck_rl/README.md` `d73b90c6…` + `luwu_mjlab/README.md` `7397bc62…` | 几何惯量不同 / 13 任务 / 四足栈 mjlab 1.2.0 |
| 12 | 本仓 `docs/active/microduck-开源复刻项目-参考价值-2026-11-09.md` §2、四源对照 §7、`microduck-Studio借鉴…2026-11-11.md` §0 | 划清已挖(10-09)/本轮新挖边界、避免重复记功 |

---

## 8. 追加：完整源码本地 clone 复核（2026-12-15）

> 触发：用户"把 xgoduck 的项目拉到本地深入研究"。本轮从"联网 raw/API 抓 22 文件"升级到**完整浅 clone 三仓落地**，只读审计、零改动三仓源码、零板写、零 intent。本节只记**完整源码才拿得到、且修正/补充既有口径**的增量；§0–§7 结论不变。

### 8.1 落盘锚点（可复核）

| 仓 | commit sha | 分支 | 文件数 | 本地路径（gitignored，不入代码库） |
|---|---|---|---|---|
| `xgoduck_rl` | `a4c78aacd5eaa724cf246fe12d24bfe1e837fa50` | main | 294 | `.upstream/xgoduck_rl_src/` |
| `xgoduck_hardware` | `082243a2bc5dbabfc5103d01311c696b5ea846b4` | master | 190 | `.upstream/xgoduck_hardware_ssh/` |
| `xgoduck_runtime_arduino` | `6186a14d53d3c4631651c33c76942721df454c82` | master | 429 | `.upstream/xgoduck_runtime_arduino_ssh/` |

**通道教训**：HTTP `codeload` 被代理限速（rl 10 分钟仅 5MB 且 gzip 验真失败）+ 拒绝 byte-range（`curl -C -` 半截包必卡死）；**GitHub SSH（22 端口）`git clone --depth 1` 可用且快**（rl 11s 下完 294 文件）。此前记的"代理 502 不能 clone"是 HTTP 通道结论，SSH 通道翻案。已固化：`md_gh_fetch.py` 整仓下载改 gzip 验真重下（selftest 16/16，commit `0cb8617`）。

### 8.2 血缘订正：不是"完全不同线"，是"训练配方同源的 downstream"

`xgoduck_rl/README.md` 原文（一手，commit `a4c78aa`）：*"This repository is a **downstream project based on microduck_rl** by Pollen Robotics… **The task code follows the MicroDuck recipes, but the robot does not**"*。

⇒ 订正 §6 "陆吾与路①完全不同线、只借手法"的口径：**训练栈/任务配方同源**（同为 `mjlab_microduck` 包、`pollen-robotics/microduck_rl` downstream、mjlab+PPO+ONNX），**差异在植物与执行器**（XgoDuck MJCF/meshes；HLS1910 BAM `1910_m6.json` 而非 MicroDuck XL330）。硬件层（Arduino UNO Q + Feetech 1910 vs Radxa Zero 3W + HD1910）仍是不可移植的不同线——此结论不变。可借范围收窄为**同一训练栈内的工程实践**（任务 cfg、对称性接线、导出），比"只借泛化手法"更具体。

### 8.3 对称性：xgoduck 13 任务只有 roulade 启用，且路线与我们试点相反

完整 clone 全仓 grep `ENABLE_SYMMETRY` 真值（一手）：

| 任务 cfg | ENABLE_SYMMETRY |
|---|---|
| `microduck_roulade_env_cfg.py`（翻滚） | **True** |
| velocity / standup / ball_kick / ground_pick / sitstand / spin / roller_crouch / velocity_rollers 等其余 | 全部 **False** |

- xgoduck `symmetry.py`（sha `e3798038…`）是 **61-D 老布局**，`SYMMETRY_CFG={use_data_augmentation:False, use_mirror_loss:True, mirror_loss_coeff:0.5}`——**镜像损失**路线；仅翻滚任务开。
- 我们当前试点（`ab3s1215`）是官方 develop 的 **65-D**，`SYMMETRY_CFG={use_data_augmentation:True, use_mirror_loss:False}`——**数据增强**路线（`ENABLE_SYMMETRY=True` 的 sym 臂），依据 ICRA 2024 S5 + joy 第九版"mirror_loss 把左右平均成都不抬"的失败模式，见 `microduck-训练侧优化机会-对称增强可行性一手审计-2026-12-14.md`。
- **结论**：xgoduck 不是我们对称性试点的正面佐证（路线相反、且专业产品只在翻滚用、主流走站全关）。它只证明"成熟产品也把对称当**可选、按任务挑选**的增强，非默认全开"——支持我们"试点验证、不默认启用"的谨慎口径。对称性增益/判决仍以本地 ≥3 seed 试点为准，不引用 xgoduck 作效果证据。

### 8.4 蓝色半透明 ghost：完整源码复核归零，确认非 xgoduck 产物

对三仓全部 XML/PY 全仓 grep `rgba|material|transparen|color`：xgoduck 的 `scene.xml`/`robot_walk.xml`/`view.py` **无任何 geom rgba 半透明定义**（仅 `<rgba haze="0.15 0.25 0.35 1">` 场景雾 + 地面 checker 材质；`view.py` 只画 RGB 坐标轴/站点球）。⇒ 全文复核再次证实：截图里蓝色半透明 `(0.5,0.5,0.8,0.8)` 是 **SuperMimic**（HybridRobotics/CoRL）《世界模型想象 rollout 的预测体》（`viewers.py::create_wm_vis_model`，`add_ghost_entity(label="wm_prediction")`），**不是 xgoduck**，也不是"官方参考姿态"（此前口径已订正为"预测体"）。证据 `xgoduck-blue-ghost-find-20261215.json`。数字孪生借鉴仍按该证据的方案 A（改几个配色常量、低风险）待用户拍板，本轮未改 app。

### 8.5 本轮边界

完整源码仅本地只读审计；三仓均 gitignored 不入代码库；未改任何训练/硬件/采购判决；门禁与台账零改动（§9 另记）；`ship_verdict=NOT_SHIPPABLE` 不变。

---

## 9. 追加：XGO-Duck 量产唤醒词(KWS)方案对照（2026-12-15「继续查资料」）

> 触发：用户"继续查资料"。深入 `xgoduck_runtime_arduino@6186a14`（429 文件）里与本项目 wake-greet / KWS 空白直接对位的量产级实现。只读、零板写、零 intent。

### 9.1 可借 vs 不可借——许可证分层（核心结论）

| 资产 | 一手来源 | 许可证 | 对本项目 |
|---|---|---|---|
| 声音合成库 `microduck_voice` | `provenance/microduck_voice.json`：upstream=`pollen-robotics/microduck`@`d7560ef`，逐文件 sha256 | **Apache-2.0** | ✅ 可借（本项目 wake-greet 同源） |
| 唤醒权重 `hey_ducky.onnx`/`xiaoya.onnx` | `provenance/*-wakeword.json`：source=`esp-voice-1/wake_*_ours/models/*`（私有仓路径） | **无声明** | 🔴 UNVERIFIED 不可借 |
| 唤醒引擎 `wake_neon`（纯C NEON） | `python/vendor/luwu_os/libs/wake_neon/` | **无声明**（仓内 6 个 LICENSE 文件：luwu_os/microduck_voice/Arduino_RPClite/Arduino_RouterBridge/vl53l5cx/NOTICE，均不含唤醒资产） | 🔴 UNVERIFIED 不可借 |

一手核对：本地两个 ONNX 的 sha256 与 provenance 声明**逐字节一致**（`3da1728a…`/`87478467…`）——完整性 PASS，但**完整性 ≠ 可移植**。按本项目"权重许可证先于代码许可证"铁律，量产级 ≠ 可拿权重。

### 9.2 架构对照（可参考，实现不互通）

- **xgoduck**：三级管线 `melspectrogram.onnx → embedding_model.onnx → classifier`（输入 `float32[batch,16,96]` embeddings，输出 `[batch,1]` score）；双后端 = **纯 C NEON**（incremental FFT Mel + INT8 Conv2d，W8A8/W8A32，`wake_mel_step80`/`wake_embed_window`/`wake_classify`）+ ONNX Runtime 回退（`auto` 优先 NEON）；量产实测参数 16 kHz / 2 s 窗 / threshold 0.5（小鸭另有 playback_threshold 0.3）/ stride 0.08 s / cooldown 2 s；输入 `input_scale` 1（归一化）vs 32768（原 PCM16）**阈值 profile 不通用**（一手 note）。
- **共享麦克风**：xgoduck 走**应用层 PCM 旁路分发**（`WakeWordManager.feed_pcm` ← `audio.on_idle_audio`/`on_chat_wake_audio`，按 sequence/overflow 检测不连续、60 ms AEC 帧重组 stride、SPEAKING 态用 playback_threshold 降低打断门槛），**不是** ALSA dsnoop。本项目此前做的工作是 dsnoop 争用修复 + pet capture 共享——**不同技术路线**，架构可参考但不互通。
- **本项目现状**：wake-greet = 客户端静默 60 s 返回后播 `SoundTag::Greet`（**纯软件问候，非真听懂**）；KWS = sherpa-onnx v2.0.4 编译链可行（预编译 aarch64 静态库）、模型完整性 22/22、权重 Apache-2.0 已确认，但**部署到板 + 现场人声"听懂"验证仍未做**。

### 9.3 诚实边界

量产参数来自**另一硬件线**（Arduino UNO Q + ESP32-S31 + HLS1910），只作工程参考、非本项目定值；本地有权重 ≠ 可移植；"可编译"≠"听懂唤醒词"。本轮只读本地 clone，未部署、未上板、未做声学验证；`ship_verdict=NOT_SHIPPABLE` 不变。

### 9.4 固化

判据 `md_xgoduck_kws_contrast_judge.py`（8/8 自检含 6 负对照、真判 `XGODUCK_KWS_CONTRAST_OK`）+ 证据 `xgoduck-kws-contrast-20261215.json`，接门禁 §4.147。过程中抓到并修一个**假绿**：`wake_weights_reusable` 在空许可证命中时曾判 `True`（与 selfcheck fixture 语义相反），导致自检绿而真判红——已订正并加"空许可证必判不可借"负对照，与 `judge_battery_json` 那次同型教训（fixture 与真判语义必须一致）。

## 10. 追加：XGO-Duck 量产控制栈对照（2026-12-15「继续查资料」）

用户再令"继续查资料"。承接 §8/§9，本轮深挖 `xgoduck_rl@a4c78aa` + `xgoduck_runtime_arduino@6186a14` 的**控制栈一手源码**，对位本项目 PATH_3 执行器瓶颈与零位掉电痛点。核心纪律：**方向可参考、数值禁照搬、不声称本项目可走/可站**。四层分层判定如下（全部从本地 clone 文件文本真实提取，非硬编码结论）：

### 10.1 L1 分层控制 = DIFFERENT_NOT_MISSING

一手 `technical_reference.md` + `controller.py` + `rl_core.py`：Uno Q 是双机——**Host（Qualcomm Linux）50 Hz ONNX 策略 + MCU（STM32U585/Zephyr）100 Hz 舵机总线**，Bridge 2 Mbps。MCU 不等 Linux：以 100 Hz 发 240 字节 `duck_state` 快照，host 到达即滤波、50 Hz 线程读最新一帧，**late cycle skipped、no queued backlog**。分层常量 `CONTROL_PERIOD=1/50`、`FEEDBACK_PERIOD=0.01`。
**对本项目**：robotd 单进程 50 Hz + Safety clamp（`docs/design/architecture.md` 一手）是**不同的架构选择，不是缺功能**——不判 xgoduck 更优，也不判本项目缺 100 Hz 层。

### 10.2 L2 零位策略 = ENHANCEMENT_DIRECTION_ONLY

一手 `technical_reference.md` + `motion_calibration.py` + `wire.py` + `duck_config.h`：**硬件中心存在舵机**（`encoder_center=2047`），legacy `data/zero_pos.json` 不再应用（仅备份保留）；非默认旧软件零位在 `before arming` 前须 15 个硬件中心 acknowledged 才放行，只记录成功 MCU 应答到 `hardware-centers.json`。
**对本项目**：本项目零位是样机指纹 2281/2176/1372/1599、`reg55` 不保存、掉电丢风险（B23），重校需现场摆姿 + 0x0B。"零位存非易失/硬件"是**可借鉴的方向**；但 **2047 是另一舵机线定值，禁照搬**——本项目舵机型号不同（HD1910/XL330 线）。

### 10.3 L3 执行器模型 = ARCH_REFERENCE_NOT_PORTABLE

一手 `xgoduck_constants.py` + `README.md`：HLS1910 **BAM 模型**（速度来自电压 + 反电动势），`max_velocity=100` 关固件 goal-slew，`kp_fw=5` 匹配真实 Feetech P，`delay_min_lag=0`/`delay_max_lag=6` 步（5 ms 步 = 0–30 ms），±1.5° 齿轮游隙，README 明写 `not the MicroDuck XL330`。
**对本项目**：PATH_3 已证 kp8 软件调参到物理天花板、瓶颈在执行器层。"把执行器物理（电压/反电动势/齿轮游隙/延迟）纳入建模"是架构参考；**执行器型号 different，阈值与 delay 数值不可移植**。

### 10.4 L4 分级低电 + 超时降级 = SAME_IDEA_DIFFERENT_THRESHOLD

一手 `controller.py` 精确常量：`CHARGE_REMINDER_MV=6900`/确认 10 s、`LOW_BATTERY_MV=6600`/确认 5 s、`BATTERY_REARM_MV=7600`/确认 2 s；`FEEDBACK_HOLD_S=0.15`（反馈超时 **保扭矩、保持最后目标**，非断力）、`BRIDGE_STALL_S=1`；IMU 六轴连续 10 样本全零则释放扭矩并重初始化。
**对本项目**：低电 7.00/7.16 V + 60 s 冷却 + IMU 冻结 25 读/500 读冷却、deadman 500 ms 只零 twist（非 E-Stop）。分级滞回 + 超时保扭矩的**思路相同**，阈值属另一硬件线（UNO Q）一手值仅工程参考。

### 10.5 诚实边界与固化

xgoduck 真机表现是它那套硬件的证据，不是本项目可走/可站的证据；2047/低电阈值/delay 数值禁照搬；本项目 robotd 单进程 + Safety clamp 非缺功能。本轮只读本地 clone，零板写零 intent，`ship_verdict=NOT_SHIPPABLE` 不变。

固化：判据 `md_xgoduck_control_stack_judge.py`（13/13 自检含 10 负对照、真判 `XGODUCK_CONTROL_STACK_CONTRAST_OK`）+ 证据 `xgoduck-control-stack-20261215.json`，接门禁 §4.148。★踩坑：selfcheck fixture 简化措辞（`Microduck` 大小写、`before arming` 措辞）曾致自检绿真判红，改为逐字照抄真源后才全绿——与 `judge_battery_json`/§9 同型教训（fixture 必须与真判逐字语义一致）。

## 11. 追加：XGO-Duck 量产安全恢复/避障对照（2026-12-15「继续查资料」第二击）

用户再令"继续查资料"。承接 §10 控制栈，本轮深挖 `xgoduck_runtime_arduino@6186a14` 的**安全恢复与避障一手源码**，对位本项目物理安全待拍板项。核心纪律仍是：**方向可参考、数值禁照搬、不声称本项目可走/可站/可听懂**。五层判定如下（全部从本地 clone 文件文本真实提取，非硬编码结论）：

### 11.1 L1 跌倒恢复状态机 = ARCH_REFERENCE_NOT_PORTABLE

一手 `recovery.py`：pitch>55° 或 roll>35° 持续 0.15s → `getup`；angle<15° 持续 1.0s → `walk`；无效/非有限重力 `invalidate()`。分俯仰/侧倾双轴阈值 + 时间确认 + 状态机回读。
**对本项目**：训练侧摔倒口径是 70°（部署侧 55° 属另一硬件线一手值）；本项目 12s PASS/30s 跌倒 ⇒ NOT_SHIPPABLE。恢复策略可参考，55/35/0.15s 禁照搬。

### 11.2 L2 堵转/过流恢复 = SAFETY_DIRECTION_NOT_THRESHOLD

一手 `stall_recovery.py`：**三通道**——Channel A 锁转确认（overcurrent + 角误差>12° + 滤波速度≤9deg/s + 角度不漂移，持续 60s）、Channel B 累积过流热漏桶（65s，且能抓<12° 静态过载）、Channel C 硬件硬故障（过heat 0x04/电压 0x01，0.8s）；按活动分档（`walk/sit/pick/getup` 有 60s 阈值，`dynamic` 不触发纯0x08锁转，`roller` 仅热阈值）；漏桶 `cool_us=dt_us//2` 冷却；**嘴索引豁免**（"Mouth gripping an object must never unload the legs and collapse the duck"）。
**对本项目**：F02/F03 过温阈值带载实测未做、PATH_3 kp8 已到物理天花板/瓶颈在执行器层。"三通道 + 分档 + 关键索引豁免"是安全架构参考，60/65/0.8s 及 12°/9deg/s 禁照搬。

### 11.3 L3 桥接恢复 = DIAGNOSTIC_LADDER_REFERENCE

一手 `bridge_recovery.py` + `controller.py`：`bridge_stall()` 返回 `command echo` vs `state feedback` **双 lane**；恢复线程（daemon、控制环外）先 `probe_stm32()`——STM32 不通就等 MCU 路由；命令 stall **不重连**（等固件修路由）、只有 state feedback stall 才 `disconnect`+重连并 re-declare handlers；2s 去重。
**对本项目**：历史 218 条 reg40 SyncRead 超时（rx_bytes=0）物理根因 UNVERIFIED、socket `/run/{robotd,configd,media}.sock`。分层诊断阶梯可参考，不推断本项目超时根因。

### 11.4 L4 AEC 自唤醒防护 = DEPTH_NOT_AVAILABLE

一手 6 文件：`capture_channels.py` 顶端注释"Select a mono near-end signal before AEC; never sum uncalibrated microphones"；`audio_devices.py::aec_playback_transform` "Reserve speaker headroom only during real full-duplex AEC capture"；`voice_config.py` `enable_aec=True`/`aec_output_headroom_db=12`；`voice_process.py` `aec_ref_delay_ms=600`/`prebuffer_ms=360`/`wakeword interrupt_playback=True`；`application.py` DTLN 2.2s ring 跨 barge-in、端侧 AEC 后给服务端 `timestamp 恒为 0` 防重复消回声、库不可用退回播放期关麦、`wake_echo_cancel=False`；`wakeword_manager.py` 共享 codec 60ms after-AEC 帧经 `feed_pcm`；`dtln_aec.c` 纯 C DTLN-AEC 128。
**对本项目**：wake-greet 是纯软件问候（非真听懂）、ALSA dsnoop、sherpa-onnx 编译链可行但"听懂唤醒词"未验证。量产防护深度远高于本项目当前形态，但**不判本项目缺功能**——是不同落地阶段；12dB/600ms/2.2s 禁照搬。

### 11.5 L5 ToF 前向避障 = SAME_GUARD_DIFFERENT_SENSOR

一手 `forward_avoidance.py` + `docs/forward-avoidance.md`：缓存只读（"No hardware I/O in policy/control calls"）、`enabled=False` 默认关、`stop_mm=100`/`slow_mm=150`/`clear_margin_mm=50`/`max_age_ms=600`/`min_valid_zones=3`；文档明写"工具接受/排队成功不等于实际姿态或位移已经完成"、ToF 5Hz 双缓存带帧号/帧龄"不冒充同步采样或新触发测量"、语音 MCP 独立低上限 0.1 最高 0.15 m/s。
**对本项目**：i2c-3 0x29 ToF 在位、`accepted≠物理动作` 铁律、部署下限 0.15 m/s。门控思路一致，传感器与阈值不同。

### 11.6 诚实边界与固化

xgoduck 真机表现是它那套硬件的证据，不是本项目可走/可站/可听懂的证据；55/35°/0.15s、60/65/0.8s、12dB、100/150/600mm 均为另一硬件线一手值，禁照搬；wake-greet 是纯软件问候非真听懂，可编译≠听懂。本轮只读本地 clone，零板写零 intent 零 torque，`ship_verdict=NOT_SHIPPABLE` 不变。

固化：判据 `md_xgoduck_safety_recovery_judge.py`（39/39 自检含 31 负对照 + 真源逐字锚在位 + 阈值解析、真判 `XGODUCK_SAFETY_RECOVERY_CONTRAST_OK`）+ 证据 `xgoduck-safety-recovery-20261215.json`，接门禁 §4.149。★抗假绿加固：所有锚 = 真源码逐字子串，selfcheck 直接读真文件逐条断言在位（措辞漂移立红），不再用简化 fixture 喂 verdict——这是继 `judge_battery_json`/§9 wake_weights/§10 control_stack 后第三次同型教训后的结构性加固。

## 12. 追加：XGO-Duck 量产站立IMU/反馈就绪/增益只读对照（2026-12-15「继续查资料」第三击）

用户再令"继续查资料"。承接 §10 控制栈、§11 安全恢复，本轮深挖 `xgoduck_runtime_arduino@6186a14` 的**站立平衡/IMU 标定/反馈就绪/增益只读一手源码**，对位本项目站立不稳、IMU 冻结、15 舵机超时根因、写寄存器需拍板四个痛点。核心纪律不变：**方向可参考、数值禁照搬、不声称本项目可走/可站**。

### 12.1 L1 站立IMU标定 = DIRECTION_REFERENCE_NOT_THRESHOLD

一手 `standing_imu.py` + `docs/imu-calibration.md`：加速度用**固定加性偏置** `[0,0,-9.8]-mean(raw_acc)`（m/s²）、陀螺减同一段静止均值；数据带 `version=2` + `frame='qmi-policy-body-offset-v2'`，旧版旋转记录须重标；每次静置 0.5s + 采集 1.5s + 至少 90 个不同样本，运动门控 `MOTION_LIMITS`(acc_std .30 / gyro_std 3.0 / acc_peak 1.0 / gyro_peak 10.0)，超限丢弃整段最多自动重试 10 次；**原子写 + previous 备份 + 保存后立即生效/重启自动加载**。
**对本项目**：IMU 冻结 25 读/500 读冷却、零位未本机校准、reg55 不保存。"标定持久化 + 版本化 + 运动门控"是可借鉴方向；-9.8/90/1.5 是另一硬件线（QMI8658）一手值，**禁照搬**。

### 12.2 L2 重力融合 = ARCH_REFERENCE_NOT_PORTABLE

一手 `rl_core.py:100` "Body-frame gravity: gyro prediction plus accel-magnitude-weighted correction. **No bias estimate**"、`GRAVITY_TAU=0.3`；`proc.py` 标定修正 `correction.apply(acc, gyro)` **先于** ImuFilter 融合；`controller.py` 用 `SignalFilter(ImuCorrection(record))` 构造。
**对本项目**：方向=标定修正前置、融合阶段不重估偏置（不是运行时反复估 bias）；tau=0.3 属另一线值禁照搬。

### 12.3 L3 反馈就绪 = SAME_DISCPLINE_DIFFERENT_BUS

一手 `motion_feedback.py`：按**动作所需关节**判就绪（无关缺席舵机不拖垮健康关节）；反馈龄 `>=150ms` 拒绝；`feedback_problem()` 明写"Describe observed faults without inventing a physical root cause"、中文提示"号舵机无有效位置反馈，**具体原因尚未确认**"。
**对本项目**：历史 218 条 reg40 SyncRead 超时（rx_bytes=0）物理根因 UNVERIFIED。这条一手证据印证"读数缺失 ≠ 臆造根因"的纪律，**不推断本项目超时根因**。

### 12.4 L4 增益只读 = PRINCIPLE_CONFIRMED_VALUES_NOT_PORTABLE

一手 `runtime_gains.py` + `docs/ai-validation.md:77-82`：模块注释"Read servo parameters on request without overriding user-selected values"、`status()` 返回 `state='manual', auto_apply=False`；`RECOMMENDED_GAINS=(5,10)` **仅供对照**；2026-11-02 **主动撤销** 5/10 自动配置（语音首启/子进程重启/STM32 开机/使能/校准/Servo setup/独占超时均不再自动改增益），旧操作 11 保留编号但拒绝执行、操作 12 只读诊断保留、"不再把不同用户的参数当作故障"、"本次修改不重置任何舵机的 EEPROM 或现有参数"；`OVERCURRENT_WARN_BELOW_A=1.6` 只读检查过流阈值。
**对本项目**：kp8 软件调参已到物理天花板、PATH_3 瓶颈在执行器层，写寄存器/0x0B/上力需独立拍板。量产产品主动撤销自动增益覆盖，是本项目"写寄存器需拍板"铁律的**量产级印证**；但 5/10 是另一线参数，**不等于本项目应取 5/10**。

### 12.5 诚实边界与固化

xgoduck 是另一硬件线与另一软件栈的一手证据，不是本项目可走/可站/可听懂的证据；-9.8/90/1.5/150ms/0.3/5-10/1.6A 禁照搬；固定偏置标定、标定后融合、按关节就绪、不臆造根因、增益只读是架构/纪律参考，本项目 robotd 单进程 + Safety clamp 非缺功能。本轮只读本地 clone，零板写零 intent 零 torque，`ship_verdict=NOT_SHIPPABLE` 不变。

固化：判据 `md_xgoduck_stance_imu_judge.py`（29/29 自检含 21 负对照 + 真源逐字锚在位 + 阈值解析、真判 `XGODUCK_STANCE_IMU_CONTRAST_OK`）+ 证据 `xgoduck-stance-imu-20261215.json`，接门禁 §4.150。★本轮新坑：CLI/MCP 的 find 用例用连写词"写寄存器拍板"/"IMU标定"导致 0 命中（台账触发词是分词形式"写寄存器 拍板"/"IMU 标定 对照"），改为分词后 56/56、35/35 全绿——多词 AND 检索须与台账触发词分词一致。
