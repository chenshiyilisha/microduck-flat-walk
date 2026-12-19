# 站姿保持正解：解药已在板上（VelStand），不是重训 stand_test（2026-12-19）

## 0. 结论先行

10 次起身判决暴露"5/10 站起来又二次跌倒"，直觉反应是"缺一个站立保持策略"。**查证后这个直觉是错的**：板上 `walk` 槽装的就是官方 VelStand（`Mjlab-VelStand-Rough-Backlash-MicroDuck`），manifest 明确写 `kind:perpetual`、"行走、零速度保持和倒地恢复"、`teacher_only:false`、`entry_pose:standing`——它就是又起身又保持的那颗常驻策略。**问题不是没有解药，是它没被启用**（`policy_enabled=False`、`active_model=None`），刚才 10 次走的是 `stand_test` 一次性技能，VelStand 全程没参与。

**因此：不重训 stand_test、不新增保持策略、不改判据。** 正解是走 VelStand 的启用 + autod 接管流程，把"起身+保持"交给它，再现场复测验证。

## 1. 证据链（全是一手实读）

### 1.1 板上策略槽（robot.policies 实读）
- `walk` → `/opt/robot/.../models/1cbf8730.../policy.onnx`，`overridden:true`
- `stand` → **空**（path null, overridden false）
- `sitstand` → 1c94934...（SitStand 任务，head_pose 命令，`deployment_verified:false`）
- `ground_pick` / `kick_*` / `roulade` 各有策略

### 1.2 walk 槽 manifest（实读，关键字段）
```
name: velstand
kind: perpetual
description: 当前官方 walk 槽：行走、零速度保持和倒地恢复
entry_pose: standing
teacher_only: false
command: constant encoding, idle=[0,0,0]
task: Mjlab-VelStand-Rough-Backlash-MicroDuck
training: pollen-robotics/microduck_rl @8d0db74, checkpoint 9599
onnx_sha256: 1cbf8730eadd75a5704332c9f3c10f60bfa94...
deployment_verified: false
```
→ 零速保持是它的训练目标之一（idle command=[0,0,0]），不是我们缺的能力。

### 1.3 当前未启用（robot.busStatus 实读）
```
mode=motion, policy_enabled=False, active_model=None, homed=True, torque=True
```
autod.service active 但日志：`the duck on its own is off — idle`（自 12-18 起）。

### 1.4 上游 autod 机制（official-autod-main/src 实读）
- `standing(policy) = matches!(policy, "walk"|"stand")` —— 起身/保持只认这两个槽
- 跌倒后 `robotd` 把机器人交给 **standing policy 自己**站起来（`getup.rs` 注释原话："hands the robot to the standing policy"），autod 只旁观 `fallen` 标志
- 判定"起来了" = `fallen=false` 保持 `hold=1s`；超时 5s 就断电复位重试，两次失败 torque off 求救
- **autod 不做"起身策略→保持策略"的切换**——因为是同一颗 perpetual 策略从头管到尾
- 我们的 10 次测试是手动 `robot.do{skill:'stand_test'}`（LB recovery，teacher_only），完全绕开了 VelStand 这条正路

## 2. 为什么 5 次二次跌倒不等于"策略不行"

`stand_test` 是 12-17 装的独立 stand teacher（`teacher_only=true`），设计用途就是一次性倒地起身，**本来就不含零速保持语义**（准备包 §1 边界早有记录）。用它做"起身并保持"测试，二次跌倒 5 次是预期内的能力边界，不是它训练失败。真正该测的是 VelStand 的跌倒恢复（它 trained for it）。

## 3. 需澄清的口径（别混）

- 本次 10 次的 RTS 80% / 保持 30%：**stand_test 一次性技能的纯侧躺口径**，只说明"重校后起身动作修好了"。
- 12-17 四姿态混合 60.9%：另一口径。
- 三者不可直接比较，也不构成"VelStand 不如 stand_test"或反之的证据——VelStand 根本没进这场测试。

## 4. 正解路径（离线已备好，物理动作待现场人执行）

按总操作卡"决策大脑放行"分支 + 本次发现，顺序应是：

1. **启用 walk(VelStand)**：`robot.enable{on:true}` 让 policy 接管（当前 policy_enabled=false）。这是常驻策略，起来后自带 idle=[0,0,0] 零速保持。
2. **让 autod 接管恢复逻辑**：`robot.autonomous{active:true}` → autod 从 idle 转 watch，跌倒时由 VelStand 自己起身、autod 盯 fallen 做 1s hold 判定与超时重试。**注意 autod 当前报 robotd predates v60（api=0，pad takeover 不可见）——这是已知缺口，不影响自主模式，但手柄抢占场景要留意。**
3. **现场复测**：侧躺放倒 → 不手动触发 stand_test，看 VelStand 是否自主恢复到直立并保持 ≥1s。同样 N≥10 采 RTS/保持率，与本次 stand_test 口径分开记。
4. **stand 槽保持空**：不要往 stand 槽塞 stand_test（teacher_only 会误导 autod 的 `standing()` 判定）；VelStand 在 walk 槽就够了。

## 5. 明确不做

- 不重训 stand_test（它不是保持策略，训了也不会变 perpetual）
- 不把 sitstand 塞进 stand 槽（SitStand 任务、`deployment_verified:false`、命令接口 head_pose，语义不符）
- 不改判据真值翻绿、不事后设达标阈值
- 不在无现场扶机时刷板/enable/下发 autonomous（物理动作须现场人执行，AI 只准备）

## 6. `ship_verdict` 与下一步

`ship_verdict` 仍为 `NOT_SHIPPABLE`——本次是"找到正解路径"，还没现场验证 VelStand 自主起身+保持。

下一步（需用户现场配合）：按 §4 步骤 1–3 做一轮 VelStand 自主恢复复测。若 VelStand 现场能把侧躺恢复并保持 ≥1s，则"起身+保持"这条线的物理门才有依据考虑放行；否则按 autod 的降级路径记录 UNVERIFIED。

## 7. 证据索引

- 起身 10 次判决：`docs/active/microduck-起身重校后10次正式判决-2026-12-19.md`
- walk 槽 VelStand manifest：板上 `/opt/robot/feetech-ft5-r5/models/1cbf8730.../manifest.json`（本次实读，未落本地副本）
- autod 机制：`official-autod-main/src/main.rs:601`(standing)、`:921-975`(recovery)、`src/getup.rs:1-40`(Timing hold=1s)
- 决策大脑放行准备包：`microduck-决策大脑放行准备包-2026-12-19.md`
