# Rhoban 仓库借鉴固化 — 适配落地与已借鉴项核对（2026-12-17）

## 背景与边界

用户提供 `https://github.com/Rhoban`（法国波尔多 LaBRI 机器人团队）询问可借鉴项。本轮对 4 个高相关仓库做了一手代码核对，并把**真正缺的**适配进我们自己的 mjlab_microduck 栈；**已经借鉴过的**确认后不重复造。

铁律保持不变：纯离线、零连板、零 intent、零 torque、零刷机；不改正在后台跑的 #313 对称性补训口径；`ship_verdict=NOT_SHIPPABLE`。

## 仓库相关度分级（一手核对）

| 仓库 | 许可证 | 相关度 | 结论 |
|---|---|---|---|
| `mjlab_microban` | Apache-2.0 | ★★★ | 同栈（MjLab）+ 同类 30cm 小人形 + velocity 抗扰；**核心借鉴源** |
| `bam` | Apache-2.0 | ★★★ | 舵机扩展摩擦模型（含 Feetech STS3215 / XL330）；**我们已深度接入** |
| `microban_sim` | GPL-3.0 | ★★★ | 三层观测 + 传感器延迟 + fast step API；**只借思路、独立实现** |
| `microban` | GPL-3.0 / CC-BY-NC-SA | ★★ | 硬件/主控；借鉴有限 |
| `onshape-to-robot` | MIT | ★ | CAD→URDF/MJCF；我们是手工 MJCF，非当前瓶颈 |
| `placo` | MIT | ★ | 规划控制库，与 RL 栈不同路线；不采纳 |

**许可证边界**：Apache-2.0 / MIT 可移植实现并保留声明；GPL-3.0 仓库（microban_sim / microban）只借鉴概念、独立重写，不复制代码。

## 已借鉴项核对（不重复造）

上一轮基于函数名初判"缺 3 项"，逐一手核实后修正如下：

| 初判 | 实际 | 证据 |
|---|---|---|
| 课程化推扰缺失 | **已有** | `mdp.py:3610 push_curriculum`（step 分级改 velocity_range）、`mdp.py:4814 event_param_curriculum`（任意 event 参数） |
| 禁踏惩罚缺失 | **已有** | `mdp.py:6150 no_stepping_penalty`，docstring 标注 "Ported from mjlab_microban" |
| 脚距惩罚缺失 | **已移植未接线** | `mdp.py:6175 feet_distance_penalty`，标注 "Ported from mjlab_microban. Not wired into velocity yet — pinned for later" |
| 自碰撞 sensor 缺失 | **已有** | `velocity_env_cfg.py:237 self_collision_cfg` + `:332 cfg.rewards["self_collisions"]`（上游 `mdp.self_collision_cost`，全 cfg 在用） |
| BAM 执行器模型 | **比上游更深** | `actuator/friction_dr_bam.py`（逐 env 摩擦 DR + 混合舵机）、`bam_servos.py`（金属/塑料齿轮逐舵机模型 + 统一电池）、`BacklashEncoderBamActuator`（齿隙编码器反馈）——原版用单一 XL330 |
| 坡度/障碍地形 | **我们更丰富** | 我们 `MICRODUCK_ROUGH_TERRAINS_CFG`；Rhoban 是 `terrain_type="plane", generator=None`（也不做坡度） |

## 本轮实际落地（真正缺的 2 项）

### 1. reward_based_staged_curriculum（训练栈，纯新增）

- 位置：`microduck-software/.upstream/mr65d-src/src/mjlab_microduck/tasks/mdp.py:7936` 起（文件末尾追加）。
- 来源：Rhoban `mjlab_microban/tasks/mdp.py:243 reward_based_staged_curriculum`，Apache-2.0，版权声明已写入注释。
- 适配：上游是 class 式；我们栈是函数式 curriculum（`func(env, env_ids, **params)`），改为函数式，阶段状态存 env 私有属性 `_md_reward_based_stage_state`（无需 callable class）。
- 能力：按 reward 阈值（而非固定 step）推进阶段；阶段可带 `set_weights`（改 live reward 权重）和 `set_event_params`（改 live push 事件参数），把"阈值达标→加难推扰"串起来；NaN/Inf episode sum 归零（对齐我们 Patch 1 策略）；推进后清 buffer 防一帧跨多级；终止阶段幂等。
- **未接入任何默认 cfg**（后台补训在跑），以 `CurriculumTermCfg(func=mdp.reward_based_staged_curriculum, params=...)` 可选挂载。
- 验证：`.workbuddy/scripts/microduck-training/md_reward_based_staged_curriculum_selftest.py`，10/10 PASS。selftest 抓到并修正了一个真实 bug：`first_step` 初始化为当前 step 会导致首次推进永远多等一段，已改为 0（对齐上游）。

### 2. 三层观测契约判据（离线工具，纯新增）

- 位置：`.workbuddy/scripts/microduck-stable-motion/md_observation_layers_judge.py`。
- 来源：microban_sim（GPL-3.0）的 `observation()`（带延迟）/ `imu_raw()`（原始）/ `site_positions()`（真值）三层分离**概念**；独立实现，未复制任何代码。
- 三层定义：L1 策略观测（我们已有：mjlab actor obs + `delay_min/max_lag`，2026-07 审计按真机 IMU 路径调过）、L2 板上原始帧（robot.subscribe state，A6 抓帧操作卡）、L3 仿真真值（site_positions，板帧不应有）。
- 能力：输入一帧 subscribe 帧，按字段判层、核 8 类 autod tick 字段齐全度（复用 A6 `FIELD_ALIASES` 口径，**字段存在即 True、不要求值非空**——`source=None`/`fallen=False` 是合法值）、L3 标记必须由真值层才允许；无帧时正确报 `OBS_LAYERS_NO_FRAME_UNVERIFIED`，不假判 PASS。
- 验证：8/8 PASS。selftest 抓到并修正了一个真实 bug：`None`/`False` 合法帧值被误判缺失，已对齐 A6 的存在性语义。
- 实判证据：`.workbuddy/evidence/deploy-prep-20261217/observation-layers-verdict.json`（无帧→UNVERIFIED）。

### 3. 阈值达标→加难推扰 完整可选课程 cfg 样例（16:25 续做）

- 位置：`microduck-software/tools/velocity_threshold_push_curriculum_example.py`（tools 下独立文件，纯新增）。
- 目的：把落地项 1 的 `reward_based_staged_curriculum` 与已有 `push_robot` event 串成一条**完整可直接挂载**的链——先干净步态、再按 `track_linear_velocity` reward 均值逐级加推扰，替代纯 step 计时加难。针对长期"轻推恢复只能事后判、不能训练中渐进加难"的缺口。
- 4 阶段：clean-walk(阈值0.20→装轻推±0.15) → push-light(0.28→中推±0.30) → push-medium(0.34→强推±0.45) → push-strong(终态，阈值9.9e9 不可达即停)。每级同时收紧 `action_rate_l2` 权重（-0.3/-0.5/-0.8）。阈值是示例值，需按自有 reward 曲线调。
- **stage schema 语义（易搞反）**：该函数比较**当前 stage** 的 threshold，达标时应用**当前 stage** 的 overrides 再 `stage+=1`；故 stage i 的 overrides = 升到 i+1 后的难度，threshold = 本关毕业线。样例注释已写明，避免误配。
- 挂载：显式 `attach(cfg)` 才生效，缺 `push_robot` event 或 reward term 抛 KeyError 快失败（不静默 no-op）；`cfg.events["push_robot"].params["velocity_range"]` 需调用方先置 (0,0) 才是真·clean-start。**未接默认 velocity cfg**，不改本轮 #313 补训口径。
- 验证：selftest 18/18 PASS（挂载接线/缺前置快失败/阈值推进/install 推扰/收紧权重/min_hold 拦截/NaN-Inf 不推进/终态幂等）；再在**真 mjlab cfg**（`make_microduck_velocity_env_cfg`）上验证 `attach` 挂出 `CurriculumTermCfg`、func 指向新类、缺前置抛 KeyError——非 mock 假绿。
- selftest 过程修正 2 处测试自身笔误（stage 语义理解反、`check()` 漏计 ok），实现本身无需改。
- **依赖与入库边界**：样例文件在 `microduck-software/tools/`（按项目惯例此目录**进版本库**），但它调用的 `reward_based_staged_curriculum` 在训练栈 `tasks/mdp.py`（**被 gitignore**）。干净 checkout 上若 mdp.py 未同步该追加，`attach()` 会抛 RuntimeError 快失败并指向本节 item 1（而非隐晦 AttributeError）。这是整个训练栈 gitignored 的项目惯例，非样例特例；下次开训用前先确认 mdp.py 含该函数。

## 未采纳项（诚实记录）

- `microban_sim` fast-step API：我们有 mjlab 并行 env eval，功能重叠，不重复造。
- "make sim 跑机器人自己的程序 / make deploy 发同一份" 的 sim-real 同源：我们的 autod + sim eval 是两条链，架构级差异，非本轮可低成本摘录；记为长期参考。
- `placo` / `onshape-to-robot` / `DXLBoard` / `vive_provider`：路线不符或非当前瓶颈。

## 门禁与状态

- 本轮新增的 3 项均为纯新增，不改任何默认 cfg、不动判据数口径（139 工具 / 4595 判据锚点不变）。
- 训练栈/脚本/证据按项目惯例 gitignored，不进版本库；本文件进版本库。
- 三份 selftest 各自 10/10、8/8、18/18 PASS；全量门禁回归见本轮提交说明。
- 零连板；#313 补训后台继续（GPU 90%，base s22 resume 中）；`ship_verdict=NOT_SHIPPABLE`。
- **自动判决守望的诚实限制**：守望 PID 存活但会话切换后 `sleep` 计时挂起（tick 停 15:57，已第二次出现）。训练剩余约 15h，注定跨多次会话，会话内守望等不到判决时刻——**不再反复重启**（重启只是心理安慰）。真正兜底：下次会话回来手动跑 `md_pilot_verdict_chain_judge --audit --evidence-dir ... --suffix ab3s1215`（SKILL 已登记），工具幂等、fail-safe、样本不足时仍 `CHAIN_CONTRACT_BAD_SKIP_VERDICT` 不假绿。本轮复核：FLAG/OUT 均未产生、进度 4/7、训练在跑，无半程误判风险。
