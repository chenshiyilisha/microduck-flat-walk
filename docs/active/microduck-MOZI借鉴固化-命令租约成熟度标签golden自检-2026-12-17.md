# MicroDuck ← MOZI（ZhibanpandaRobot）借鉴固化

日期：2026-12-17
主题：一手核对 ZhibanpandaRobot（MOZI 桌面双足人形）3 仓后，把真增量适配落地到 MicroDuck 离线工具链。
铁律：**纯离线、零连板、零 intent/torque/刷机、不碰后台 #313 补训口径；ship_verdict 恒 NOT_SHIPPABLE。**

## 0. 一手来源与许可证边界

- 仓库：`ZhibanpandaRobot/mozi_runtime`（Arduino UNO Q 双处理器：Linux 决策层 + STM32 IMU/舵机总线）、`mozi_rl`、`mozi_hardware`（载板）。
- 一手文档：`mozi_runtime/docs/en/architecture.md`、`docs/en/policy-format.md`、`mozi_rl/README.md`（2026-12-17 逐字拉取）。
- **全部 GPL-3.0，3D 模型仅非商业** → 与 Rhoban（Apache-2.0）不同：**只借思路、独立实现，不抄代码、不抄文本**。本文与下述工具均为独立实现的概念落地。

## 1. 先纠正"最显眼的东西"——已等价，不重复造（同 Rhoban 教训）

逐一手核对本项目 0 hits 之外，概念相邻物已存在：

| MOZI 机制 | 本项目现状 | 决定 |
|---|---|---|
| 执行器 BAM 建模（pin HD1910M `62bd8ce1`） | `bam-mg-rl` pin `7aa9bb8` + 逐 env 摩擦 DR + 混合舵机 + 齿隙编码反馈，更深 | 不重复造 |
| ONNX 部署 | `check_onnx_parity.py`（ckpt↔ONNX 512 样本 tol 1e-4）+ `md_onnx_loadgate_judge.py`（静态 shape/metadata 门） | 已有离线数值对比，缺的是"随 bundle 走的 load-time 契约"（见 §4） |
| 跌倒门 / watchdog | `gravity_z` 判据、`md_estop_fault_domain_judge.py`、`md_watchdog_ramoops_judge.py` | 已有；缺的是"命令租约"这一 liveness 层（见 §3） |
| `unwrap_joints`（±180 回绕） | 0 hits | 记录为后续项，非本轮（需运行时接入，不写板） |
| 在线 DAgger 起身 / motion retarget | 起身仍离线准备 | IL 路线增量，记录不落地（需训练接入，不碰补训） |
| 发布与板上执行共用同一 loader | 我们 autod 编译 + sim eval 两条链 | 架构级长期参考，非低成本摘录 |

## 2. 真增量核对：7 项本项目 0 hits

`command lease` / `golden.npz` / `deployment_status` / `maturity×role` / `unwrap` / `fault_report 白话` / `joint direction 表防呆` —— 全项目 grep 0 hits，确认是真增量（不是同义改名）。

## 3. 借鉴落地（4 项，全部纯新增 + selftest，工具在 `.workbuddy/scripts/microduck-mozi-borrow/`）

### 3.1 命令租约 +  MCU 看门狗失联断链 —— `md_command_lease_judge.py`（selftest 13/13）
- 核心洞察：**"进程活着 ≠ 还在正确续租"**。这正是我们自动判决守望两次踩的坑——会话切换后进程存活但 `sleep` tick 挂起、停止推进。裸进程存在检查抓不住，租约（deadline + 续租节奏）能抓住。
- 双层独立：`lease`（上层按 20ms 节奏续、100ms deadline）+ `mcu watchdog`（250ms、独立喂狗）。上层卡在循环里仍续租但喂不了物理狗 → 看门狗独立停。
- fail-closed：非数值时间/非正 deadline/从未续租 → `MUST_STOP_UNKNOWN/BOTH`。
- 默认时间是工程初值（对齐 50Hz 控制宿主），**非一手硬件定值**，调用方注入。
- 证据：`mozi-command-lease-verdict.json`（健康序列 `LEASE_LIVENESS_OK`）。

### 3.2 部署成熟度标签 + role 矩阵 —— `md_deployment_maturity_judge.py`（selftest 12/12）
- `deployment_status` 阶梯：`candidate_not_hardware_validated` → `sim2sim_ready` → `hardware_validated`，**不跳级**。
- role 矩阵：playback/velocity 需 ≥ sim2sim；**recovery 默认拒绝，除非 hardware_validated**。
- 证据驱动且 fail-closed：`UNVERIFIED`、裸文件名字符串、空清单都**不升级**；`ship_verdict` 恒 NOT_SHIPPABLE。
- 对齐本项目口径：`SIM2REAL_DEPLOY_READY/_WITH_WARN/_NOT_READY`、`ship_verdict=NOT_SHIPPABLE`——未发明新词。
- 真判证据：`mozi-maturity-verdict.json` = 当前状态（仿真齐 + readiness WARN、物理门缺）→ `sim2sim_ready`、velocity allowed、ship NOT_SHIPPABLE。这正式标记了"我们的策略是 sim2sim 级、不是硬件验证级"。

### 3.3 load-time golden ONNX 自检契约 —— `md_golden_onnx_contract.py`（selftest 12/12）
- MOZI：bundle 带 ~32 样本 golden + tol 1e-4，板加载时用 golden obs 跑 ONNX、漂移超容差即拒绝 arm。补我们 `check_onnx_parity.py`（离线 ckpt↔ONNX）**没有的"随 bundle 走 + 加载即验"** 一环。
- 契约字段：`onnx_sha256`（绑字节）+ `tolerance` + 样本数/shape + 32 组 (obs, expected)。
- fail-closed 8 类：sha 不符（字节变）、超容差、样本数/shape 不符、NaN/Inf、空样本、非正容差、无效契约。
- **真 ONNX 闭环验证**（非 mock）：`walk.onnx` → `GOLDEN_PASS max_err=0.0`；字节尾加 1 byte → `GOLDEN_REFUSE sha256 mismatch`。证据 `mozi-golden-contract-walk.json`。
- 可选 `--make/--verify` 用 onnxruntime 跑真模型；核心纯函数不依赖 ORT。

### 3.4 方向表防呆 + fault 白话诊断 —— `md_direction_table_fault_report_judge.py`（selftest 12/12）
- 方向表：MOZI "全舵机 torque-off 才允许改方向表、无完整表不 arm" —— 直接对应我们踩过的**头颈舵机装反/direction 符号**坑。字段对齐真实 `hd1910-calibration.toml`（`id`/`zero_raw`/`direction∈{-1,+1}`，含头颈 id=30）。缺 id/非法 direction/越界 zero/重复 id/**未断电改表** → REFUSE。
- fault 白话：fault code → 人话诊断（overload/overheat/offline/bus_timeout/low_voltage），**未知码不臆断**（UNVERIFIED）。我们之前只有错误码语义、无人机可读诊断层。
- 全程零板 I/O，不写校准 toml、不改舵机。

## 4. 未采纳（诚实记录）

- `unwrap_joints` ±180 回绕：需运行时 obs 链接入，本轮不写板。
- 在线 DAgger 起身 / motion retarget：需训练/教学数据接入，且后台补训在跑，不动。
- "发布与板上执行共用 loader"：跨链架构改造，非低成本摘录。
- mozi_hardware 载板：硬件方案，与本项目板不符。

## 5. 固化与边界

- 工具目录 `.workbuddy/scripts/microduck-mozi-borrow/`（4 文件），按项目惯例 gitignored；本文 + Skill 入口进版本库。
- selftest 累计 **49/49**：13 + 12 + 12 + 12。四项抓到并修了 3 处真实一致性问题（默认 id 集漏 30、verify feed 缺 batch 维、契约返回缺 board_io 字段）。
- 全量门禁回归见本轮提交说明（139 工具 / 4595 判据锚点不变——纯新增工具按惯例不接门禁判据数）。
- **零连板、零 intent、零 torque、零刷机；ship_verdict=NOT_SHIPPABLE 不变。** 物理门（板离线/手柄配对/走路强推录帧）仍待用户到场。
