# 动作观测闭环与安全门一手核：raw 反馈同源 + deadman 订正（2026-12-05 17:23）

_用户「继续研究，有问题就查资料」轮次。纯一手源码 + 复用板级真证据，未改板、未改寄存器/配置。_
_判据纪律：`UNVERIFIED≠PASS`；上游源码≠板上实现（板是 fanhao control48，与 pollen v0.15.1 非同套构建，凡板上不可配的一律标注不硬判）。`ship_verdict=NOT_SHIPPABLE` 不变。_

## 0 本轮要回答的问题

从 mozi_rl 一手学到的三条风险，逐条在 MicroDuck 核：
1. mozi_rl 2026-11-11 跑飞事故：策略观测自己的 **raw 上一步动作**，越限后正反馈每步涨 ~10% 到 1e10。MicroDuck obs 也有 previous action 通道，是否有同类风险？
2. 关节软限位 / 零位权威表（防 0x0B 不可逆）——本轮先确认源码层边界，物理重校仍需人摆姿。
3. AI 控制的 deadman 到底是什么语义（上轮 plan-only 网关写了「deadman」，但未核一手）。

## 1 一手源码结论（pollen-v0.15.1-full，逐文件可查）

### 1.1 obs 布局订正（重要）
`duck-control/src/obs.rs:14-20` 明确布局：
```
0..3    gyro      3..6    gravity
6..20   joint pos - home (14)
20..34  joint vel (14)
34..48  previous action (14)   ← policy 自己的输出
48..51  vx, vy, vyaw           ← command，不是 actions
```
**订正**：前几轮记忆/文档中「MicroDuck obs 含 actions 通道 obs[48:51]」写错——48:51 是 command 的 vx/vy/vyaw；actions（previous action）在 **34:48**。contract 也是 `input_dim=61` / `output_dim=14`，与此一致。

### 1.2 raw 反馈是同源的，不构成 mozi 式跑飞
关键赋值链（逐行一手）：
- `obs.rs:205`：`*previous_action = *last_action;` —— 直接拷贝，无 clamp、无 scale。
- `robotd/src/control.rs:551-553`：`let action = self.policy.infer(...)?; self.last_action = action;` —— `last_action` 存的是 **infer 原始输出**（scale/filter 之前）。
- `duck-control/src/policy.rs:478-508`：`Network::run()` 只检查 `obs` 全 finite、`actions.len()==14` 且全 finite、LSTM state shape/finite；**不做 tanh、不做 clamp**。raw action 是否有界完全取决于 ONNX 图本身。
- `robotd/src/control.rs:561-622`：scale/gain/head_lowpass/legs_lowpass 只作用于写舵机的 `targets`，**不回写 `last_action`**。

**训练侧 mjlab 一手实证（venv-mjlab，坐实同源）**：
- `mjlab/envs/mdp/observations.py:80-83`：`last_action()` 默认返回 `env.action_manager.action`（传 action_name 才返回 `term.raw_action`，两者都 raw）。
- `mjlab/managers/action_manager.py:169`：`self._action[:] = action.to(device)` —— 存的是 **raw policy 输出**，未 scale/clip。
- `mjlab/envs/mdp/actions/actions.py:156`：`_processed_actions = _raw_actions * scale + offset`，clip 只在 `_processed_actions` 分支（执行器用）。
- VelStand contract `observations.terms.actions` = `{func: last_action, params: {}, clip: null, scale: null}` ⇒ 走默认 `manager.action` 分支 ⇒ **训练观测的也是 raw（未 clip）**，与部署侧 `last_action=infer()` 原始输出严格同源。

结论：观测的 previous action 与训练时喂给策略的 `mjlab.envs.mdp.observations.last_action` 同源（contract `previous_action_observation=raw_policy_output_before_scaling_and_filtering`），不是 mozi 事故中「观测 raw、执行 clamp、两者分叉」的结构。真正兜底是 `safety.rs` 的每 tick clamp 与 NaN 拒写（见 1.3），以及 `control.rs:2904` 的 resume reset（停驶后清 stale previous action 与 filter 锚点）。

### 1.3 safety 安全门（一手）
`duck-control/src/safety.rs`：
- `358-415`：targets 有非有限值 → **拒写**（hold 当前姿态），不是 clamp；有限值每 tick `clamp(ACTUATOR_MIN, ACTUATOR_MAX)` 到舵机行程并上报 `Limit::Range`（首报 + 每 N 次计数，防刷屏）。这是**舵机行程**钳制，不是解剖限位——源码与 `robotd-design.md:531` 明说不会阻止机械上不明智的位置。
- `300-328`：**deadman 只把 twist 归零**，head 目标保留（"stale head pose is harmless, stale velocity walks into a wall"）；默认 `deadman_ms=500`，`deploy/robotd.toml:215` 可配但注释掉；`deadman_is_news` 防止「从未有 driver 的 bench 机器人」误报刷屏。
- `docs/design/robotd-design.md:531`：**stop 不是 limp**——失联让双足站立（safe state），跌倒由独立的 `limp_fall` 处理；跌倒判定是 report 不 gate 任何调用。

### 1.4 对 AI 控制网关的订正
上轮 `md_ai_control_gateway.py` 用「deadman」表述安全网。按一手订正：deadman 是**速度意图的陈旧保护**（500ms 无 intent → twist=0，head 保留），**不是**整机急停/断电/卸力。LLM stall 时它会让机器人「站着不动」，不会自动 HOME 或 limp。plan→execute 若将来开启，仍须显式授权 + 安全门，不能把 deadman 当授权替代品。

## 2 板级真证据（复用已落盘，未重复上板）

| 证据 | 关键字段 | 判定 |
|---|---|---|
| `velstand-contract-full.json` | `previous_action_observation=raw_policy_output_before_scaling_and_filtering`；`actions.joint_pos.clip=null`；`observations.terms.actions.clip=null`；`required_policy_settings={action_scale:1.0,head_lowpass:1.0,legs_lowpass:1.0}`；`input_dim=61/output_dim=14` | 与 1.1/1.2 一手一致 |
| `robotd-toml-files.json` | `walk=1cbf8730…/policy.onnx`、`stand=none`、`custom_only=true`、`action_scale=0.7`，active/saved sha 一致 `9a00a14d…` | 与 12-05 policy 槽修复一致；`action_scale=0.7` 被 contract `runtime_execution_profile` 覆盖为 1.0（一手 `selftrained_profile.rs::configure`），**不判风险** |

**板上未核且不硬判**：fanhao control48 无 `[safety] deadman_ms` 配置接口（板上 toml 快照无此段），故 deadman 数值 500ms 只作为源码不变量审计，不代表板上实测触发时间。要真核须启 policy 后做断链实验——物理门未开，本轮不做。

## 3 固化工具

`md_action_obs_safety_audit.py`（离线只读）：
- A 契约侧 8 判据（prev_action raw / action_filter prev raw / 两处 clip null / 三个 scale=1.0 / 61-14 维度）
- B 板级 toml 侧 7 判据（active+saved 存在、sha 一致、custom_only、stand=none、walk 路径、action_scale 覆盖标注）
- C 源码不变量 7 判据（obs 拷贝、infer 原始赋值、run 无 clamp、deadman twist-only、500ms、NaN 拒写、每 tick clamp）
- D 训练侧 mjlab 同源 5 判据（last_action callable、无 action_name、manager._action=raw、clip 只在 processed、obs_last_action 默认分支）
- selftest 10/10 负对照（8 契约/toml 改坏 + 源码 deadman 行改坏 + mjlab last_action 改坏）全红；真证据 28 PASS / 0 FAIL / 0 SKIP。
- 证据 `action-obs-safety-audit.json`；门禁 §4.27 +38，判据 767→**805**。

## 4 边界与未闭环

- 本轮是**契约与源码一致性审计**，不是物理/真机行为验证：raw action 的 ONNX 图内界性、deadman 板上实测、每 tick clamp 的实际触发，都要 policy 启用后才有意义。
- 关节解剖限位 / 零位权威表：microduck 源码只有舵机行程 clamp，没有 Poppy 式上位机权威关节表；这坐实了「零位只写舵机、reg55=1 掉电丢」的风险仍在，0x0B 重校不可逆前三安全网不因本轮改变。
- 物理阻塞不变：policy_enabled=false / torque=false / homed=false / home_start_guard.ready=false / 零位仍样机指纹。回 HOME + 五项判据 + 重校仍需人摆 fold 姿。`ship_verdict=NOT_SHIPPABLE`。
