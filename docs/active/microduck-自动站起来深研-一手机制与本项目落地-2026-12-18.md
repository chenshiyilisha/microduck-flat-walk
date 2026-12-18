# MicroDuck 自动站起来 · 深研（一手机制 + 本项目落地）（2026-12-18 19:1x）

> 问题：板子带身体上线了，**机器人到底怎么自动站起来**？本项目现状、能借鉴什么、现场怎么验。
> 方法：本地官方一手源码（v0.15.1）+ 官方 RL 环境配置（commit 5cb94ac）+ 板上实际 manifest 读取 + 多路网络一手查证。
> 铁律：`UNVERIFIED != PASS`、`accepted != 物理成功`、`ship_verdict=NOT_SHIPPABLE`。本轮**零物理动作**。
> 一手证据：`.workbuddy/evidence/autonomous-getup-deep-dive-20261218.json`（8 条 finding + 4 条可落地 + 3 条破除误解）。

---

## 0. 一句话结论

**"自动站起来"在 MicroDuck 上不是一个"检测到摔倒→播放起身动作"的开关，而是强化学习策略本身的能力**：
板上 walk 槽加载的 `velstand` 一个网络同时管「走 / 零速站 / 倒地恢复」，靠 61D 共享观测契约让恢复随时接管；
`fallen` 判定默认只是**上报**，不触发也不拦截任何东西。想让起身更可靠，改的是**训练时的蒸馏时机与课程**，不是加一个"起身按钮"。

---

## 1. 板上现状（本轮一手读取，不是推断）

| 项 | 读数 |
|---|---|
| walk 槽 | `velstand` → 实为 **`velstand`**，`kind=perpetual`，描述"行走、零速度保持和倒地恢复"三合一 |
| stand 槽 | **none**（没有独立站立网络——官方 v5+ 起 velstand 已含站立） |
| 技能 | `stand_test`(9s) / `roller_stand`(5s) / sitstand / ground_pick / kick_* / roulade |
| 驱动 | `servos: hd1910`、`control_hz: 50`、`obs 61 / act 14`、`action_scale 1.0` |
| 当前姿态 | `policy=held fallen=true limp=true`，gravity `[-0.878,-0.478,0.009]`（侧躺未上力） |

---

## 2. 起身的真实链路（一手源码逐行核实）

### 2.1 摔倒检测 = 两层，彼此独立

**层 A `Safety.fallen`（终结判定，只报告）** — `safety.rs:22-23,72-73,241-274`
- `gravity[2] > -0.5`（约 60° 倾）持续 **200ms** 才置 fallen；一帧 upright 立刻清零。
- 源码原话："The fall verdict is a **report, not a rule** ... it preempts nothing"。
- 要在 `robotd.toml` 配 `[safety] fall_limp/fall_recover` 才会把 fall 变成 gate（本机默认没有）。
- ⚠️ 这正解释了项目之前踩的坑：`robot.healthy=true` 不代表姿态正常，`fallen=true` 时它照样 true。

**层 B `FallPredictor`（摔倒进行中预测，边沿触发）** — `fall.rs:21,73-76,110-136`
- 直接由陀螺仪算投影重力 z 的导数：`ġz = −(ωx·gy − ωy·gx)`（不微分四元数）。
- 三条件同时：已过 `tilt_z=-0.90`（约 26°）、仍在倒下 `ġz>0`、线性外推 `lookahead=300ms` 后 `predicted_z>-0.5`；再经 **60ms（3 tick）去抖**。
- 边沿信号：一次摔倒只触发一次，且需站稳 200ms 重新武装（防 `limp→pose→误判→limp` 死循环）。

### 2.2 起身 = velstand RL 网络（不是轨迹、不是技能）

- `policy.rs:will_stand`：`twist` 幅值 ≤ `DEFAULT_STANDING_THRESHOLD=0.05` 且未被 `standing_disabled` 时选 stand 网络；否则 walk。**切换靠速度指令，不是靠 fall 事件**。
- 官方 v5+ 默认 walk 槽 = velstand，把"平滑起身"训进同一个网络（manifest `task_id: Mjlab-VelStand-Rough-Backlash-MicroDuck`）。
- 61D 观测契约全策略共用 ⇒ **恢复策略可即时接管，无需等走路策略让位**（youduck.ai observation-contract 一手）。
- `stand_test`/`roller_stand` 是一次性技能（`robot do <skill>`，需先 `robot enable` 交策略），可用于 bench 测试，但**不是"自动起身"的默认机制**。

### 2.3 训练侧靠课程 + 蒸馏，不靠硬编码轨迹

- `microduck_standup_env_cfg.py:704-718`：`set_random_ground_state` 四种姿态起步各 25%（face-down / face-up / sitting / standing）；**face-up 初始概率 0，由 `ground_state_mix` 课程后期引入**——"先易后难"是起身学会的关键。
- `distill.py`：PPO + fallen-gated 行为克隆。`gate_tilt_deg=35°` 的倒地帧由冻结的 stand expert 教，`anchor_tilt_deg=25°` 以下的站立帧由 walk anchor 教，避免专家污染正常走路。
- 本地官方代码 git `5cb94ac` — **注意这是未含 TurinTech 角速度门控的版本**（见 §4）。

### 2.4 可选的 LimpFall：把机体"搬回奖励域"

fall 预测边沿 → `Limp`（gain 200→50，命令=当前实际位置，软着陆）→ `Posing`（从**实际落地姿态**插值回站立约 1s）→ 结束时指令幅值 <0.05 自动切 stand 网络起身。
关键点：这一步不显式调用起身技能，只是把姿态搬回策略擅长的区域，起身仍交 RL。（robotd-design.md §2.4 + fall.rs 注释；枚举体细节为二手，标 `UNVERIFIED`）

---

## 3. 同行的成熟机制（横向印证，只借思想）

| 来源 | 机制 | 对本项目的意义 |
|---|---|---|
| **HoST**（上海 AI Lab，双足从零自学站起） | 四组奖励（任务/风格/约束/后任务）+ 多评论家分权；**辅助力课程**从大到零（像扶婴儿）；动作缩放系数随学习 1→0.25 抑制剧烈动作；L2C2 平滑；四种地形 + 域随机化 | "起身"要分阶段奖励+辅助，不是单一高度奖励 |
| **ANYmal**（ Science Robotics DOI:10.1126/scirobotics.aau5872） | 仿真 PPO → 真机，能从任意方向跌倒翻身站起 | 起身能力来自 sim2real 策略，非轨迹 |
| **Unitree G1 HUMANUP**（腾讯新闻转述，二手） | 两阶段：虚拟探索（1000+地形×500+冲击角）→ 现实优化（IMU 80ms 捕捉重心+匹配轨迹）；0.8s 起身 | "先建姿态库再在线匹配"的思路可参考；**二手，数字不作判据** |
| **TurinTech PR #54**（第三方 PR，**未合并**） | 倒地帧只在角速度 <3rad/s 时才克隆专家；翻滚中让 PPO 自己学 | 见 §4，最有价值但需自验 |
| **WonderDuck RL**（Hiwonder，Gitee 一手 README） | `Mjlab-StandUp-Flat-Wonderduck` / `Mjlab-SitStand` 与 Pollen 同源同构（mjlab+rsl_rl） | 兄弟仓的起身任务配置可继续挖 |

---

## 4. 最值钱的发现：起身差不是"奖励不够"，是"蒸馏时机错了"

TurinTech 在 microduck_rl 的开放 PR #54（**未合并、仅仿真**，一手博客 turintech.ai）指出：

- 症状：被推倒后仰面朝天时，机器人"抽搐"（convulse）而不是起身；face-up 发起起身成功率 58–77%，但从静止 face-up 醒过来几乎 100%。
- 根因：PPO 每轮学完恢复后，**行为克隆立刻用 stand expert 覆盖**——而克隆对每个 tilt>35° 的帧都生效，包括翻滚中（3.5–5.5 rad/s）的帧。stand expert 从没见过真实翻滚的腿部姿态，于是把 PPO 刚学到的恢复动作改坏了。**加奖励没用，因为问题在标签来源和时机。**
- 修法：只在角速度 **<3 rad/s**（翻滚基本停下）时才克隆；翻滚中让 PPO 和现有恢复奖励主导。被克隆的倒地帧占比 25%→6%。
- 数字（同种子、仿真）：侧/背摔恢复 Flat 4000 iter **0.78–0.79 → 0.92–0.94**，起身 2.5s→1.5–1.7s；Rough+Backlash 600 iter 0.74–0.76→0.85–0.86；**走路速度六种子在噪声内不变**。

**边界（必须讲清）**：
1. 本地官方 `official-microduck_rl-20261216`（git `5cb94ac`）的 `distill.py` 仍是老的 `gate_tilt_deg=35`，**没有角速度门控**——这个 PR 还没进主线。
2. 3 rad/s 是他机阈值，**搬到 HD1910/FT5 必须自行标定**，绝不照抄。
3. 全是仿真结果，**没有真机验证**，TurinTech 自己写明"下一步由 maintainer 判断"。

---

## 5. 破除三个常见误解

1. ❌"摔倒检测触发起身技能" → ✅ fallen 默认仅上报；起身是 velstand RL 自身能力，fall→起身没有硬编码链路。
2. ❌"加起身奖励就能改善" → ✅ 可能是蒸馏时机问题（PR#54），加奖励无效甚至更糟。
3. ❌"stand_test 是官方标准技能" → ✅ 官方 cheatsheet 与 `Net` 枚举都没有这个名字，板上存在但出处 `UNVERIFIED`（可能来自移植线）。

---

## 6. 对本项目的可落地建议（分优先级）

### P0 — 现在就该做（只读/判据，不需写板）

- **A1 跨 plant 诚实口径**：板上是 `hd1910` servos，官方 velstand 恢复率是 `xl330 + rough+backlash` 仿真数字。**不能直接宣称本板有 92% 恢复率**。现场起身测试要自己采数据。
- **A2 起身判据用"up-for-a-while"**：`fallen` 一帧清零不可信，按 autod `getup.rs` 的 `hold=1s` 口径——**`fallen=false` 连续 ≥1s** 才算起身成功；记录 `got_up_seconds`、`after_reset`。

### P1 — 现场/训练侧增强

- **A3 autod 自愈看门狗**：`getup.rs` 的 `Timing{timeout:5s, reset:2s, hold:1s}` + `Verdict{Waiting/GotUp/Reset/GaveUp}` 是 stress-test 验证过的"cut→归位→再试一次→放弃"模式。作为恢复失败兜底接入现场流程，阈值需现场标定。
- **A4 若自训起身策略**：四姿态 reset + `ground_state_mix` 课程渐进（face-up 后期引入）；蒸馏只在角速度低时启用（3 rad/s 是第三方值，须自验）；多评论家分奖励组 + 辅助力从大到零。

### 现场验证（配合准备卡，仍等你放行）

按 `microduck-带身体上线四项物理闭环准备卡-2026-12-18.md` §2：站立 SOP → `robot enable` → `robot do stand_test`，全程人扶。起身判定一律走 A2 的 1s hold 口径，且把 `gravity`/`fallen`/`limp` 逐帧录下来（用 `robotctl monitor` 或 `duck_rec_walk.py`）。

---

## 7. 诚实边界

- 本轮**只读**，零 intent / 零 torque / 零 HOME / 零 0x0B / 零写板，物理动作 0 次。
- CPU 推理通过（`getup-policy-infer-verdict.json` 61D→14D 契约）≠ 真机起身成功 ≠ 策略已部署本鸭。
- `stand_test` 官方出处、LimpFall 枚举体、TurinTech 数字适用本板——三项均 `UNVERIFIED`。
- `ship_verdict=NOT_SHIPPABLE` 不变。

---

## 关联一手文档
- `microduck-带身体上线四项物理闭环准备卡-2026-12-18.md`（现场照做命令）
- `microduck-头颈重校与首次走路成功-证据链归纳-2026-12-18.md`（0x0B applied + 走路成功证据）
- `.workbuddy/evidence/autonomous-getup-deep-dive-20261218.json`（本轮 8 条 finding + 一手路径）
- `.workbuddy/evidence/autod-build-20261216/getup-policy-infer-verdict.json`（CPU 推理契约验证）
