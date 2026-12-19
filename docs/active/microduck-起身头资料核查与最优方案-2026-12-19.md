# 起身头没抬：资料核查与最优方案（2026-12-19 晚）

_用户："查资料，按最优的来"。本文是一手资料核查结论 + 执行决策。禁止再凭直觉改板。_

## 0. 一句话结论

**我 12-19 白天刷的 `705189c7`（recovery 期发中性 head intent）方向错了**：它只证明稳态 goal=2276 是抬头位，改不动起身动态过程。
根因是官方 VelStand 训练设计的两条硬事实：① 起身阶段 `head_pose_bias` 被 gate 归零（tilt>40°），头不在优化目标里；② 头物理位 = `HOME + scale×action`，intent 只是 obs 请求，侧躺 OOD 起身时 action 优先起身。
**最优 = 复用板上已验证的 `stand_test` 专用起身技能**（之前 10 次头正常），让 autod 起身走 stand、而非 VelStand 自爬。零重训、零花钱。

## 1. 资料核查：四条一手证据

### 1.1 官方源码注释（CSDN 逐行拆解，2026-09）
- 治低头靠训练侧 `head_pose_bias`：**EMA 1s（分离直流下垂 vs 走路晃动）+ L1 惩罚（大误差梯度不衰减）+ 课程 0→3.0（iter600 后启用）**。
- **明令禁止收紧 `head_pose_tracking` std**：实验 `5yay13u4` fine_std=0.1 → iter300 air_time 1.01→0.02、peak foot height 15mm→2mm、entropy 10.9→1.9（鸭子彻底不走）。原因：280g 头占 38% 质量，走路必晃，收紧容差=给走路加 0.77/步永久税（腾空奖励才 1.01/步）。
- 结论：**低头是"可逃避的直流偏置"，只能靠 bias 项在训练里治；运行时改 intent/std 都无效且危险。**

### 1.2 板上 VelStand `1cbf8730` 训练配置（一手 deployment/training-config.json）
```
head_pose_tracking  w=2.0  std=0.5
head_pose_bias      w=3.0  tau_s=1.0
    gate_height_low=0.09  gate_height_high=0.11
    gate_tilt_full_deg=20.0  gate_tilt_zero_deg=40.0
```
- `gate_tilt_zero_deg=40`：倾斜 >40° 时 bias 权重线性归零。侧躺起身 tilt 86° → **抬头激励完全关闭**。
- 起身期真正的大权重奖励是 `height_progress w=30`、`upright_progress w=5`（把身体撑起来），头不在其中。
- 这解释了为什么 intent 无效：即使 obs 里 head_command 是抬头位，起身 OOD 姿态下策略优化的是"站起来"，头让位。

### 1.3 控制链（一手源码）
```
targets[joint] = home[joint] + scale * action[joint]   control.rs:737
head_lowpass=0.5 对 HEAD_JOINTS=5..9 平滑              control.rs:39,745-750
```
头物理位由策略 action 决定；autod 的 `RobotHead` intent 只进 obs.head_command，是"请求"不是"目标"。

### 1.4 对照：之前 10 次 stand_test 头正常
- 用的是 `/stand/policy.onnx`（`stand_test` 技能，9s，teacher-only LB recovery），**不是 VelStand**。
- 同一个机器人、同一套头舵机、同一 HOME 位 → 唯一变量是策略 → 头差异来自策略，不是硬件/intent/符号。

## 2. 我此前的三次误判（数据诚信）

| # | 说法 | 推翻证据 |
|---|---|---|
| 1 | "视觉误判、头颈线关闭"（19:13） | 用户连续目视起身动态头不抬；静止目视不覆盖动态 |
| 2 | "`--head-pitch-sign direct` 救起身头" | 起身期 brain 不发 intent，符号旗标不参与 |
| 3 | "刷 705189c7 发中性 intent 已闭环" | 直读 goal=2276 是**稳态**；起身动态窗口没测。且资料证明 bias 在起身被 gate，intent 改不动 action |

## 3. 现状证据（20:35 down→up watcher）
- 唯一一次推倒：DOWN(170.51s) → STILL(174.79s，5s 没起来) → cut → 回 init pose 被 HOME 门拒（关节误差>5°）→ `policy=held` → autod 放弃 → 最终 tilt 1.57° 是**用户手动扶正**的结果，不是策略起身。
- 证据：`down_up_watch-20261219.jsonl`（UP=0）。
- 判定：这次是**起身失败**；"头没抬"是侧躺 86° 时头贴地的观感，与起身失败同源。

## 4. 最优方案（按代价/风险/已验证排序）

### 方案 A（★推荐）：autod 起身改用 `stand_test` 专用技能
- 板上已有 `stand_test` 技能（`/stand/policy.onnx`，9s，`chain=false`），之前 10 次头正常。
- 改 autod：跌倒后调 `skill(commands, next_id, "stand_test")` 而非让 VelStand 自爬。
- 代价：改 autod 一处 + 重编译刷板（流程已跑通，产物链齐）。零训练、零花钱、复用已验证策略。
- 风险：stand_test 是 9s 一次性技能，需处理"技能期间 brain 挂起 + 完成后交回 VelStand"；需防 sitstand→VelStand 切换摔（已知独立问题）。

### 方案 B：改 VelStand 训练，放开起身期 head_pose_bias gate
- 让 tilt>40° 时 bias 不全关，起身也追头位。
- 代价：改奖励→从零重训（项目铁律），数天 + 4090D ¥1.88/h；且官方故意 gate 掉是有道理的（起身时应优先站起，头跟踪是噪声）。不优。

### 方案 C：物理抬 HOME 头位 / offset
- 稳态头已 +20° 抬头位，两次直读坐实。**不是根因，关闭。**

## 5. 执行决策
- 先落地方案 A 的 autod 改动（含单测），编译刷板，物理验证 10 次 down→up 头是否抬起。
- 保留回滚路径：`705189c7`（当前）、`2751127e`（仅 intent 版）、`5cdbaf25`（原始）。
- 起身瞬间摔（sitstand→VelStand 切换）是独立问题，本次一并观察但不混为一谈。

## 6. 一手依据索引
- CSDN 逐行拆解（故事三 head_pose_bias）：https://damodev.csdn.net/6aa3bab561de6467390e8d38.html
- DeepWiki VelStand：https://deepwiki.com/pollen-robotics/microduck_rl/5.1-velstand:-walking-with-fall-recovery
- 板上 `.upstream/control48-full/.../models/1cbf8730.../training-config.json`
- 源码 `control.rs:737/745`、`intents.rs:349`、`obs.rs:221`
- autod `main.rs:993-1074`（recovery 链）、`getup.rs`
- 证据 `down_up_watch-20261219.jsonl`
